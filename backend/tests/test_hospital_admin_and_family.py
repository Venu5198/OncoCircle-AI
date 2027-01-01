"""Option 2 tests: Hospital Management (hospital_admin) onboarding/claim/batch docs & strict Family isolation."""

from fastapi.testclient import TestClient

from backend.tests.helpers import auth_headers, issue_staff_invite


def _reg(client: TestClient, username: str, display_name: str, role: str, specialty: str | None = None) -> dict:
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


def test_hospital_admin_onboarding_claim_documents_dropbox_and_family_isolation(client: TestClient) -> None:
    admin = _reg(client, "hosp_admin1", "City Oncology Intake", "hospital_admin", "Admissions")
    doc = _reg(client, "onc_doc1", "Dr. Nair", "clinician", "Medical Oncology")
    cg = _reg(client, "caregiver1", "Kiran Spouse", "caregiver", "Spouse")
    fam = _reg(client, "family1", "Uncle Ravi", "family", "Uncle")

    a_hdr = auth_headers(admin["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    f_hdr = auth_headers(fam["access_token"])

    # Non-admins cannot reach /api/admin/*
    assert client.get("/api/admin/overview", headers=d_hdr).status_code == 403
    assert client.get("/api/admin/overview", headers=f_hdr).status_code == 403

    # 1. Admin creates unclaimed patient profile + initial regimen + linked team
    created = client.post(
        "/api/admin/patients",
        json={
            "username": "anita_pat",
            "display_name": "Anita Rao",
            "cancer_type": "Breast Cancer",
            "stage": "Stage II",
            "allergies": ["Penicillin"],
            "emergency_contact_name": "Kiran Spouse",
            "emergency_contact_phone": "+1-555-0199",
            "regimen_name": "AC-T",
            "clinician_id": doc["user"]["id"],
            "caregiver_id": cg["user"]["id"],
            "family_id": fam["user"]["id"],
        },
        headers=a_hdr,
    )
    assert created.status_code == 201, created.text
    claim_info = created.json()
    cid = claim_info["care_circle_id"]
    claim_code = claim_info["claim_code"]
    assert len(claim_code) == 8

    # Unclaimed user cannot log in with random password before claiming
    pre_login = client.post("/api/auth/login", json={"username": "anita_pat", "password": "Password123!"})
    assert pre_login.status_code == 403

    # 2. Admin uploads CT & Lab report -> AI extracts & syncs to Doctor Clearance
    sample_txt = b"COMPLETE BLOOD COUNT\nWBC: 2.3 x10^9/L\nANC: 1.1 x10^9/L\nCreatinine: 1.4 mg/dL\n"
    up_res = client.post(
        f"/api/admin/patients/{cid}/reports",
        data={"title": "Hospital Intake CBC", "category": "cbc"},
        files={"file": ("intake_cbc.txt", sample_txt, "text/plain")},
        headers=a_hdr,
    )
    assert up_res.status_code == 201, up_res.text
    assert len(up_res.json()["biomarkers"]) >= 2

    # Clinician sees patient + uploaded report immediately on Clinician Desk
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws["roster_item"]["patient_name"] == "Anita Rao"
    assert ws["clearance"]["advisory_status"] == "Hold Recommended"

    # Admin strictly blocked from Clinician private SOAP notes, cycle signoff, and patient Care Rooms
    assert client.post(f"/api/clinician/patients/{cid}/notes", json={"subjective": "x"}, headers=a_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid}", headers=a_hdr).status_code == 403
    assert client.get("/api/conversations", headers=a_hdr).json() == []

    # 3. Patient claims account with 1-time Claim Code -> sets private password & lands in populated Care Circle
    bad_claim = client.post(
        "/api/auth/claim",
        json={"username": "anita_pat", "claim_code": "WRONGCOD", "new_password": "MyNewPassword99!"},
    )
    assert bad_claim.status_code == 401

    good_claim = client.post(
        "/api/auth/claim",
        json={"username": "anita_pat", "claim_code": claim_code, "new_password": "MyNewPassword99!"},
    )
    assert good_claim.status_code == 200, good_claim.text
    p_hdr = auth_headers(good_claim.json()["access_token"])
    assert good_claim.json()["user"]["is_claimed"] is True

    # Patient Vault contains the held placeholder (no title leak until clinician release)
    p_reps = client.get(f"/api/care-circles/{cid}/reports", headers=p_hdr).json()
    assert len(p_reps) == 1
    assert p_reps[0]["hold_for_clinician_review"] is True
    assert p_reps[0]["title"] == "Report pending doctor review"
    assert p_reps[0]["ai_plain_summary"] == "Your doctor will explain this"

    # 4. Patient enables Hospital Drop-Box Only consent -> Admin can upload, CANNOT list/read existing summaries
    assert client.patch(
        f"/api/care-circles/{cid}/consent",
        json={"hospital_admin_dropbox_only": True},
        headers=p_hdr,
    ).status_code == 200
    assert client.get(f"/api/admin/patients/{cid}/reports", headers=a_hdr).status_code == 403
    up2 = client.post(
        f"/api/admin/patients/{cid}/reports",
        data={"title": "Followup CMP", "category": "cmp"},
        files={"file": ("cmp.txt", b"Creatinine: 1.0 mg/dL\n", "text/plain")},
        headers=a_hdr,
    )
    assert up2.status_code == 201

    # 5. Strict Family & Friends isolation:
    # - Family sees redacted circle (no cancer_type, no clinical_conversation_id) & ONLY Family Room in conversations
    fam_circles = client.get("/api/care-circles/me", headers=f_hdr).json()
    assert len(fam_circles) == 1
    assert fam_circles[0]["cancer_type"] is None
    assert fam_circles[0]["clinical_conversation_id"] is None
    assert fam_circles[0]["family_conversation_id"] is not None

    fam_convs = client.get("/api/conversations", headers=f_hdr).json()
    assert len(fam_convs) == 1 and fam_convs[0]["room_type"] == "family"

    # - Family CAN use Help Request Board
    hr = client.post(f"/api/care-circles/{cid}/help-requests", json={"title": "Thursday meal dropoff", "category": "meal"}, headers=p_hdr).json()
    assert client.post(f"/api/help-requests/{hr['id']}/claim", headers=f_hdr).status_code == 200

    # - Family is BLOCKED (403) from clinical vault, symptoms, ER card, visit brief, meds, pain pins, audit logs
    assert client.get(f"/api/care-circles/{cid}/reports", headers=f_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid}/symptoms", headers=f_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid}/medications", headers=f_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid}/er-card", headers=f_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid}/visit-summary", headers=f_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid}/pain-pins", headers=f_hdr).status_code == 403
    assert client.get(f"/api/care-circles/{cid}/audit-logs", headers=f_hdr).status_code == 403
