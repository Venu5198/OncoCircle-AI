"""Tests for Automated Document Data Extraction: preview, fill-if-empty chart sync, lab advance, Pre-Chemo flags, and Rx sync."""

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


def test_document_preview_and_fill_if_empty_chart_sync(client: TestClient) -> None:
    admin = _reg(client, "docauto_adm1", "Intake Ops", "hospital_admin", "Intake")
    doc = _reg(client, "docauto_doc1", "Dr. Iyer", "clinician", "Thoracic Oncology")
    a_hdr = auth_headers(admin["access_token"])
    d_hdr = auth_headers(doc["access_token"])

    created = client.post(
        "/api/admin/patients",
        json={"username": "docauto_pat1", "display_name": "Ramesh Kumar", "clinician_id": doc["user"]["id"]},
        headers=a_hdr,
    )
    assert created.status_code == 201, created.text
    cid = created.json()["care_circle_id"]

    path_bytes = (
        b"SURGICAL PATHOLOGY REPORT\n"
        b"Diagnosis: Invasive Lung Adenocarcinoma involving the left upper lobe (5.5 cm mass).\n"
        b"Pathologic Stage: pT2b pN2\n"
        b"Regimen: Paclitaxel + Carboplatin\n"
        b"Allergies: Sulfa, Latex\n"
        b"Emergency Contact: Meera Kumar\n"
        b"Emergency Phone: +91-9876543210\n"
    )

    # 1. Stateless preview returns extracted chart metadata BEFORE upload
    prev = client.post(
        "/api/admin/reports/preview-extract",
        files={"file": ("TCGA_Left_Upper_Lobe_Pathology.txt", path_bytes, "text/plain")},
        headers=a_hdr,
    )
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert pdata["suggested_category"] == "pathology"
    assert pdata["cancer_type"] == "Non-Small Cell Lung Cancer"
    assert pdata["stage"] == "pT2b pN2"
    assert pdata["regimen_name"] == "Paclitaxel + Carboplatin"
    assert pdata["cancer_localization"]["cancer_subsite"] == "left_upper_lobe"

    # 2. Upload fills ONLY blank CareCircle fields + creates initial TreatmentCycle
    up1 = client.post(
        f"/api/admin/patients/{cid}/reports",
        data={"title": "Left Upper Lobe Surgical Pathology", "category": "pathology"},
        files={"file": ("TCGA_Left_Upper_Lobe_Pathology.txt", path_bytes, "text/plain")},
        headers=a_hdr,
    )
    assert up1.status_code == 201, up1.text
    r1 = up1.json()
    assert r1["auto_filled_fields"].get("cancer_type") == "Non-Small Cell Lung Cancer"
    assert r1["auto_filled_fields"].get("stage") == "pT2b pN2"
    assert r1["auto_filled_fields"].get("regimen_name") == "Paclitaxel + Carboplatin"

    ov = client.get("/api/admin/overview", headers=a_hdr).json()
    row = next(p for p in ov["patients"] if p["care_circle_id"] == cid)
    assert row["cancer_type"] == "Non-Small Cell Lung Cancer"
    assert row["stage"] == "pT2b pN2"
    assert row["active_regimen"] == "Paclitaxel + Carboplatin"

    # 3. Uploading a conflicting report MUST NOT overwrite confirmed diagnosis/stage
    up2 = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Colonoscopy Rule Out", "category": "pathology"},
        files={"file": ("colon.txt", b"Colorectal adenocarcinoma Stage IV noted as comparison", "text/plain")},
        headers=d_hdr,
    )
    assert up2.status_code == 201, up2.text
    assert "cancer_type" not in up2.json()["auto_filled_fields"]
    assert "stage" not in up2.json()["auto_filled_fields"]


def test_lab_upload_advances_pending_booking_and_flags_pre_chemo(client: TestClient) -> None:
    admin = _reg(client, "docauto_adm2", "Lab Ops", "hospital_admin", "Intake")
    doc = _reg(client, "docauto_doc2", "Dr. Rao", "clinician", "Medical Oncology")
    a_hdr = auth_headers(admin["access_token"])
    d_hdr = auth_headers(doc["access_token"])

    created = client.post(
        "/api/admin/patients",
        json={
            "username": "docauto_pat2",
            "display_name": "Sita Devi",
            "cancer_type": "Breast Cancer",
            "stage": "Stage IIIA",
            "regimen_name": "AC-T",
            "clinician_id": doc["user"]["id"],
        },
        headers=a_hdr,
    )
    assert created.status_code == 201, created.text
    c_body = created.json()
    cid = c_body["care_circle_id"]
    pat = client.post(
        "/api/auth/claim",
        json={"username": "docauto_pat2", "claim_code": c_body["claim_code"], "new_password": "Password123!"},
    )
    assert pat.status_code == 200, pat.text
    p_hdr = auth_headers(pat.json()["access_token"])

    # Upload clean baseline labs and verify via assigned clinician so initial clearance succeeds legitimately
    base_up = client.post(
        f"/api/admin/patients/{cid}/reports",
        data={"title": "Baseline Pre-Chemo CBC & RFT", "category": "cbc"},
        files={"file": ("base_cbc.txt", b"WBC: 5.4 x10^9/L\nANC: 2.5 x10^9/L\nCreatinine: 0.9 mg/dL\nPlatelets: 220 x10^9/L", "text/plain")},
        headers=a_hdr,
    )
    assert base_up.status_code == 201, base_up.text
    assert client.post(
        f"/api/reports/{base_up.json()['id']}/verify-for-clearance",
        json={"confirm": True, "acknowledge_conflicts": False, "note": "Verified baseline CBC & RFT"},
        headers=d_hdr,
    ).status_code == 200

    # Clear active cycle initially and queue a home blood draw booking
    ws0 = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    cyc_id = ws0["clearance"]["cycle_id"]
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Initial clear"}, headers=d_hdr).status_code == 200

    lab_ord = client.post(
        f"/api/care-circles/{cid}/lab-bookings",
        json={"title": "Pre-Cycle 2 CBC + RFT", "sample_mode": "home_collection"},
        headers=p_hdr,
    )
    assert lab_ord.status_code == 201, lab_ord.text
    ord_id = lab_ord.json()["id"]
    assert client.patch(
        f"/api/clinician/orders/{ord_id}",
        json={"tracking_stage": "sample_collected"},
        headers=a_hdr,
    ).status_code == 200

    # Upload CBC showing ANC < 1.5 and Creatinine > 1.3
    up = client.post(
        f"/api/admin/patients/{cid}/reports",
        data={"title": "Cycle 2 Pre-Chemo CBC & RFT", "category": "cbc"},
        files={"file": ("cbc.txt", b"WBC: 1.9 x10^9/L\nANC: 0.9 x10^9/L\nCreatinine: 1.48 mg/dL\nPlatelets: 112 x10^9/L", "text/plain")},
        headers=a_hdr,
    )
    assert up.status_code == 201, up.text
    actions = " | ".join(up.json()["auto_actions"])
    assert "Lab/Order Ready: Pre-Cycle 2 CBC + RFT" in actions
    assert "Low ANC 0.9" in actions
    assert "Elevated Creatinine 1.48" in actions

    # Order automatically reached report_ready, cleared cycle reverted to pending, AMBER alert added
    ws1 = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws1["clearance"]["clearance_status"] == "pending"
    assert ws1["clearance"]["advisory_status"] == "Hold Recommended"
    matched_order = next(o for o in ws1["orders"] if o["id"] == ord_id)
    assert matched_order["tracking_stage"] == "report_ready"
    assert matched_order["status"] == "completed"
    assert any("Pre-Chemo Lab Alert" in a["title"] for a in ws1["open_alerts"])


def test_prescription_extraction_and_one_click_medication_sync(client: TestClient) -> None:
    admin = _reg(client, "docauto_adm3", "Rx Ops", "hospital_admin", "Pharmacy")
    doc = _reg(client, "docauto_doc3", "Dr. Sen", "clinician", "Medical Oncology")
    a_hdr = auth_headers(admin["access_token"])

    created = client.post(
        "/api/admin/patients",
        json={"username": "docauto_pat3", "display_name": "Mohan Lal", "clinician_id": doc["user"]["id"]},
        headers=a_hdr,
    )
    assert created.status_code == 201, created.text
    c_body = created.json()
    cid = c_body["care_circle_id"]
    pat = client.post(
        "/api/auth/claim",
        json={"username": "docauto_pat3", "claim_code": c_body["claim_code"], "new_password": "Password123!"},
    )
    p_hdr = auth_headers(pat.json()["access_token"])

    rx_text = (
        b"ONCOLOGY OUTPATIENT PRESCRIPTION\n"
        b"- Ondansetron 8 mg (1-0-1) 30 mins before meals\n"
        b"- Gabapentin 300 mg (0-0-1) Bedtime for neuropathy\n"
    )
    up = client.post(
        f"/api/admin/patients/{cid}/reports",
        data={"title": "Daycare Post-Chemo Rx", "category": "prescription"},
        files={"file": ("rx.txt", rx_text, "text/plain")},
        headers=a_hdr,
    )
    assert up.status_code == 201, up.text
    rep = up.json()
    assert len(rep["suggested_medications"]) == 2
    assert rep["suggested_medications"][0]["name"] == "Ondansetron"
    assert rep["suggested_medications"][0]["schedule_times"] == ["08:00", "20:00"]

    sync1 = client.post(f"/api/reports/{rep['id']}/sync-medications", json={}, headers=a_hdr)
    assert sync1.status_code == 200, sync1.text
    assert sync1.json()["created_count"] == 2

    # Second click skips duplicates cleanly
    sync2 = client.post(f"/api/reports/{rep['id']}/sync-medications", json={}, headers=a_hdr)
    assert sync2.status_code == 200, sync2.text
    assert sync2.json()["created_count"] == 0

    meds = client.get(f"/api/care-circles/{cid}/medications", headers=p_hdr).json()
    assert {m["name"] for m in meds} >= {"Ondansetron", "Gabapentin"}
