"""End-to-end tests for OncoCircle AI oncology CareCircles, triage, SOS, meds, reports, and AI tools."""

from fastapi.testclient import TestClient

from backend.tests.helpers import auth_headers, issue_staff_invite


def _reg_with_role(client: TestClient, username: str, display_name: str, role: str, specialty: str | None = None) -> dict:
    payload = {
        "username": username,
        "display_name": display_name,
        "password": "Password123!",
        "role": role,
        "specialty": specialty,
    }
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_care_circle_rbac_consent_and_audit(client: TestClient) -> None:
    pat = _reg_with_role(client, "maya_pat", "Maya", "patient")
    cg = _reg_with_role(client, "sam_cg", "Sam", "caregiver", "Spouse")
    doc = _reg_with_role(client, "dr_rao", "Dr. Rao", "clinician", "Medical Oncologist")
    stranger = _reg_with_role(client, "eve_out", "Eve", "patient")

    p_hdr = auth_headers(pat["access_token"])
    c_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    e_hdr = auth_headers(stranger["access_token"])

    circles = client.get("/api/care-circles/me", headers=p_hdr).json()
    assert len(circles) == 1
    cid = circles[0]["id"]
    assert circles[0]["primary_conversation_id"] is not None

    # Link caregiver and clinician
    assert (
        client.post(
            f"/api/care-circles/{cid}/members",
            json={"user_id": cg["user"]["id"], "circle_role": "caregiver"},
            headers=p_hdr,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/care-circles/{cid}/members",
            json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
            headers=p_hdr,
        ).status_code
        == 200
    )

    # Stranger is blocked from circle
    assert client.get(f"/api/care-circles/{cid}", headers=e_hdr).status_code == 403

    # Restrict caregiver access to reports -> 403 for caregiver, 200 for clinician
    assert (
        client.patch(
            f"/api/care-circles/{cid}/consent",
            json={"caregiver_reports": False},
            headers=p_hdr,
        ).status_code
        == 200
    )
    assert client.get(f"/api/care-circles/{cid}/reports", headers=c_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid}/reports", headers=d_hdr).status_code == 200

    # PHI audit trail captured clinician report read
    audits = client.get(f"/api/care-circles/{cid}/audit-logs", headers=p_hdr).json()
    assert any(a["actor_id"] == doc["user"]["id"] and a["action"] == "list_reports" for a in audits)


def test_deterministic_symptom_triage_and_sos_realtime(client: TestClient) -> None:
    pat = _reg_with_role(client, "arjun_p", "Arjun", "patient")
    doc = _reg_with_role(client, "dr_lin", "Dr. Lin", "clinician", "Oncology")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])

    cid = client.get("/api/care-circles/me", headers=p_hdr).json()[0]["id"]
    client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    )

    with client.websocket_connect(f"/ws?token={doc['access_token']}") as ws_doc:
        while ws_doc.receive_json()["event"] != "sync.complete":
            pass

        # Mild symptom -> GREEN
        green = client.post(
            "/api/symptoms",
            json={"care_circle_id": cid, "temperature_c": 36.7, "pain_score": 2, "fatigue_score": 3},
            headers=p_hdr,
        )
        assert green.status_code == 201
        assert green.json()["triage_level"] == "green"

        # High fever (>= 38.0C) -> RED + WS triage.alert to clinician
        red = client.post(
            "/api/symptoms",
            json={"care_circle_id": cid, "temperature_c": 38.4, "pain_score": 6, "red_flags": ["fever"]},
            headers=p_hdr,
        )
        assert red.status_code == 201
        assert red.json()["triage_level"] == "red"
        assert "URGENT" in red.json()["urgent_guidance"]

        triage_evt = None
        for _ in range(5):
            e = ws_doc.receive_json()
            if e["event"] == "triage.alert":
                triage_evt = e
                break
        assert triage_evt is not None
        assert triage_evt["data"]["severity"] == "red"

        # Trigger Emergency SOS + Clinician Acknowledge
        sos = client.post(
            "/api/sos",
            json={"care_circle_id": cid, "reason": "Chills and fever spiking", "tags": ["High Fever"]},
            headers=p_hdr,
        )
        assert sos.status_code == 201
        sos_id = sos.json()["id"]
        sos_evt = None
        for _ in range(5):
            e = ws_doc.receive_json()
            if e["event"] == "sos.triggered":
                sos_evt = e
                break
        assert sos_evt is not None
        assert sos_evt["data"]["id"] == sos_id

        ack = client.post(f"/api/alerts/{sos_id}/acknowledge", headers=d_hdr)
        assert ack.status_code == 200
        assert ack.json()["status"] == "acknowledged"


def test_cycles_medications_reports_and_oncoguide_ai(client: TestClient) -> None:
    pat = _reg_with_role(client, "nina_p", "Nina", "patient")
    doc = _reg_with_role(client, "nina_doc", "Dr. Nina", "clinician")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    cid = client.get("/api/care-circles/me", headers=p_hdr).json()[0]["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    ).status_code == 200

    # Create treatment cycle (assigned clinician only) & medication
    assert client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "FOLFOX", "cycle_number": 2, "total_cycles": 6, "cycle_length_days": 14},
        headers=p_hdr,
    ).status_code == 403
    cy = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "FOLFOX", "cycle_number": 2, "total_cycles": 6, "cycle_length_days": 14},
        headers=d_hdr,
    )
    assert cy.status_code == 201
    assert cy.json()["cycle_day"] >= 1

    med = client.post(
        f"/api/care-circles/{cid}/medications",
        json={"name": "Ondansetron", "dosage": "8 mg", "schedule_times": ["08:00", "20:00"], "is_critical": True},
        headers=p_hdr,
    )
    assert med.status_code == 201
    med_id = med.json()["id"]

    assert client.post(f"/api/medications/{med_id}/log", json={"status": "taken"}, headers=p_hdr).status_code == 201
    meds_list = client.get(f"/api/care-circles/{cid}/medications", headers=p_hdr).json()
    assert meds_list[0]["taken_today"] is True

    # Upload CBC text lab report -> auto-parses ANC critical low & Hemoglobin low
    cbc_text = b"CBC PANEL\nWBC: 2.1 x10^9/L\nANC: 0.4 x10^9/L\nHemoglobin: 9.8 g/dL\nPlatelets: 165 x10^9/L\n"
    rep = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Cycle 2 CBC Panel", "category": "cbc"},
        files={"file": ("cbc.txt", cbc_text, "text/plain")},
        headers=p_hdr,
    )
    assert rep.status_code == 201, rep.text
    rep_json = rep.json()
    # Held by default: patient keeps download of own file, zero app interpretation until release
    assert rep_json["hold_for_clinician_review"] is True
    assert rep_json["biomarkers"] == []
    assert rep_json["ai_plain_summary"] == "Your doctor will explain this"
    assert "not a medical diagnosis" in rep_json["disclaimer"].lower()
    # Still verify underlying parsing flagged ANC critical & Hemoglobin low (no weakened check)
    from beanie import PydanticObjectId
    from backend.app.models.medical.medical_report import MedicalReport

    async def _fetch_bm():
        saved = await MedicalReport.get(PydanticObjectId(rep_json["id"]))
        assert saved is not None
        return {b.name: b.flag for b in saved.biomarkers}

    bm_flags = client.portal.call(_fetch_bm)
    assert bm_flags["ANC"] == "critical"
    assert bm_flags["Hemoglobin"] == "low"

    dl = client.get(f"/api/reports/{rep_json['id']}/download", headers=p_hdr)
    assert dl.status_code == 200
    assert dl.content == cbc_text

    # OncoGuide AI visit brief tool
    ai_res = client.post(
        "/api/agent/chat",
        json={"message": "Prepare my oncology doctor visit brief"},
        headers=p_hdr,
    )
    assert ai_res.status_code == 200, ai_res.text
    assert "Visit Preparation Brief" in ai_res.json()["reply"] or "Cycle 2" in ai_res.json()["reply"]
    assert "not a medical diagnosis" in ai_res.json()["reply"].lower()
