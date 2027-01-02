"""Tests for futuristic worldwide oncology capabilities: HL7 FHIR mCODE, Release-Hold, Distress Thermometer, Tumor Board & Digital Twin."""

from fastapi.testclient import TestClient

from backend.tests.helpers import assign_admin_to_circle, auth_headers, issue_staff_invite, verify_clinician_registration


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "pass1234", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_release_hold_distress_tumor_board_digital_twin_and_fhir_mcode(client: TestClient) -> None:
    adm = _reg_role(client, "fut_adm", "Intake Admin", "hospital_admin")
    doc = _reg_role(client, "fut_doc", "Dr. Menon", "clinician")
    pat = _reg_role(client, "fut_pat", "Rohan Kapoor", "patient")
    fam = _reg_role(client, "fut_fam", "Family Sister", "family")

    c_res = client.post(
        "/api/care-circles",
        headers=auth_headers(pat["access_token"]),
        json={"cancer_type": "Non-Small Cell Lung Cancer", "stage": "Stage IIIA", "height_cm": 175},
    )
    assert c_res.status_code == 201
    cid = c_res.json()["id"]
    assign_admin_to_circle(client, cid, adm["user"]["id"])

    assert (
        client.post(
            f"/api/care-circles/{cid}/members",
            headers=auth_headers(pat["access_token"]),
            json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/care-circles/{cid}/members",
            headers=auth_headers(pat["access_token"]),
            json={"user_id": fam["user"]["id"], "circle_role": "family"},
        ).status_code
        == 200
    )

    # 1. UK NHS "Breaking News" Release Hold: Admin uploads sensitive pathology with hold_for_clinician_review=true
    up_res = client.post(
        f"/api/admin/patients/{cid}/reports",
        headers=auth_headers(adm["access_token"]),
        files={"file": ("biopsy_pathology.txt", b"PATHOLOGY: Right upper lobe biopsy; ANC: 0.9 x10^9/L; Creatinine: 1.4 mg/dL", "text/plain")},
        data={"title": "RUL Biopsy & Blood Panel", "category": "pathology", "hold_for_clinician_review": "true"},
    )
    assert up_res.status_code == 201, up_res.text
    rep_id = up_res.json()["id"]

    # Clinician sees full report biomarkers while Patient sees redacted summary and is blocked from downloading
    doc_reps = client.get(f"/api/care-circles/{cid}/reports", headers=auth_headers(doc["access_token"])).json()
    assert doc_reps[0]["hold_for_clinician_review"] is True
    assert len(doc_reps[0]["biomarkers"]) >= 1

    pat_reps = client.get(f"/api/care-circles/{cid}/reports", headers=auth_headers(pat["access_token"])).json()
    assert pat_reps[0]["hold_for_clinician_review"] is True
    assert pat_reps[0]["biomarkers"] == []
    assert pat_reps[0]["ai_plain_summary"] == "Your doctor will explain this"
    assert "RUL Biopsy" not in pat_reps[0]["title"]
    assert client.get(f"/api/reports/{rep_id}/download", headers=auth_headers(pat["access_token"])).status_code == 403
    vs_res = client.get(f"/api/care-circles/{cid}/visit-summary?days=28", headers=auth_headers(pat["access_token"]))
    assert vs_res.status_code == 200, vs_res.text
    pat_vs = vs_res.json()
    assert pat_vs["flagged_biomarkers"] == ["Report pending doctor review: Your doctor will explain this"]

    # Clinician releases report with all 4 required plain-language fields -> unlocks for patient
    rel_res = client.post(
        f"/api/reports/{rep_id}/release",
        headers=auth_headers(doc["access_token"]),
        json={
            "what_we_found": "The biopsy confirms right upper lobe tissue changes and ANC is 0.9.",
            "what_it_means": "We need to protect you against infection while finalizing the treatment plan.",
            "what_happens_next": "Follow up with our oncology team tomorrow to start the supportive plan.",
            "when_to_call": "Call immediately for fever 38.0C+ or shortness of breath.",
        },
    )
    assert rel_res.status_code == 200
    pat_reps_after = client.get(f"/api/care-circles/{cid}/reports", headers=auth_headers(pat["access_token"])).json()
    assert pat_reps_after[0]["hold_for_clinician_review"] is False
    assert len(pat_reps_after[0]["biomarkers"]) >= 1
    assert client.get(f"/api/reports/{rep_id}/download", headers=auth_headers(pat["access_token"])).status_code == 200

    # 2. Psycho-Oncology Distress Thermometer >= 7 -> AMBER alert
    sym_res = client.post(
        "/api/symptoms",
        headers=auth_headers(pat["access_token"]),
        json={
            "care_circle_id": cid,
            "temperature_c": 36.9,
            "pain_score": 2,
            "distress_score": 8,
            "distress_factors": ["worry", "sleep"],
        },
    )
    assert sym_res.status_code == 201
    assert sym_res.json()["triage_level"] == "amber"
    assert any("Distress Thermometer" in r for r in sym_res.json()["triage_reasons"])

    # 3. TMC-Navya Virtual Tumor Board Consensus -> feeds into Treatment Timeline
    tb_res = client.post(
        f"/api/care-circles/{cid}/tumor-board",
        headers=auth_headers(doc["access_token"]),
        json={
            "board_title": "Thoracic Multidisciplinary Board #14",
            "medical_oncology_view": "Proceed with concurrent Carboplatin-Paclitaxel",
            "radiation_oncology_view": "IMRT 60 Gy in 30 fractions",
            "consensus_plan": "Concurrent chemoradiation respecting outpatient preference",
            "patient_constraints": "Avoid inpatient admission if feasible",
        },
    )
    assert tb_res.status_code == 201
    tl = client.get(f"/api/care-circles/{cid}/timeline", headers=auth_headers(pat["access_token"]))
    assert tl.status_code == 200
    assert {"tumor_board", "report", "diagnosis"}.issubset({e["event_type"] for e in tl.json()})

    # 4. Futuristic Digital Twin Readiness Telemetry (explicitly verify admin upload for clearance/twin)
    assert client.post(
        f"/api/reports/{rep_id}/verify-for-clearance",
        headers=auth_headers(doc["access_token"]),
        json={"confirm": True, "acknowledge_conflicts": False, "note": "Verified RUL biopsy lab panel ANC 0.9"},
    ).status_code == 200
    twin = client.get(f"/api/care-circles/{cid}/digital-twin", headers=auth_headers(pat["access_token"]))
    assert twin.status_code == 200, twin.text
    tdata = twin.json()
    assert tdata["latest_anc"] == 0.9
    assert tdata["latest_distress_score"] == 8
    assert tdata["readiness_band"] == "hold_review"
    assert tdata["chemo_readiness_score"] < 60

    # 5. Global HL7 FHIR R4 mCODE Bundle Export (family blocked 403)
    verify_clinician_registration(client, doc["user"]["id"], "KMC-30301")
    assert (
        client.post(
            f"/api/care-circles/{cid}/prescriptions",
            headers=auth_headers(doc["access_token"]),
            json={"items": [{"drug_name": "Ondansetron", "strength": "8mg", "frequency_code": "1-0-1"}]},
        ).status_code
        == 201
    )
    assert client.get(f"/api/care-circles/{cid}/fhir-export", headers=auth_headers(fam["access_token"])).status_code == 403
    fhir = client.get(f"/api/care-circles/{cid}/fhir-export", headers=auth_headers(pat["access_token"]))
    assert fhir.status_code == 200, fhir.text
    bundle = fhir.json()
    assert bundle["resourceType"] == "Bundle"
    rtypes = {e["resource"]["resourceType"] for e in bundle["entry"]}
    assert {"Patient", "Condition", "Observation", "MedicationRequest"}.issubset(rtypes)
