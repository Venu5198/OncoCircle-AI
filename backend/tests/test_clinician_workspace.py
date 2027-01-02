"""Wave 1 Clinician Workspace tests: urgency roster ranking, vitals series, orders, private SOAP notes, and authorization."""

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


def test_clinician_workspace_role_isolation_roster_orders_and_soap(client: TestClient) -> None:
    pat_a = _reg(client, "cw_pata", "Alice Red", "patient")
    pat_b = _reg(client, "cw_patb", "Bob Stable", "patient")
    cg = _reg(client, "cw_cg", "Caregiver Carl", "caregiver", "Spouse")
    doc1 = _reg(client, "cw_doc1", "Dr. Rao", "clinician", "Medical Oncology")
    doc2 = _reg(client, "cw_doc2", "Dr. Kim", "clinician", "Radiation Oncology")

    a_hdr = auth_headers(pat_a["access_token"])
    b_hdr = auth_headers(pat_b["access_token"])
    c_hdr = auth_headers(cg["access_token"])
    d1_hdr = auth_headers(doc1["access_token"])
    d2_hdr = auth_headers(doc2["access_token"])

    circle_a = client.get("/api/care-circles/me", headers=a_hdr).json()[0]
    circle_b = client.get("/api/care-circles/me", headers=b_hdr).json()[0]
    cid_a = circle_a["id"]
    cid_b = circle_b["id"]

    # Link doc1 to both patients + caregiver to pat_a; doc2 is unassigned to pat_a
    client.post(f"/api/care-circles/{cid_a}/members", json={"user_id": cg["user"]["id"], "circle_role": "caregiver"}, headers=a_hdr)
    client.post(f"/api/care-circles/{cid_a}/members", json={"user_id": doc1["user"]["id"], "circle_role": "clinician"}, headers=a_hdr)
    client.post(f"/api/care-circles/{cid_b}/members", json={"user_id": doc1["user"]["id"], "circle_role": "clinician"}, headers=b_hdr)

    # Role guard: patient, caregiver, and unassigned clinician must be forbidden (403)
    assert client.get("/api/clinician/roster", headers=a_hdr).status_code == 403
    assert client.get("/api/clinician/roster", headers=c_hdr).status_code == 403
    assert client.get(f"/api/clinician/patients/{cid_a}/workspace", headers=a_hdr).status_code == 403
    assert client.get(f"/api/clinician/patients/{cid_a}/workspace", headers=d2_hdr).status_code == 403

    # Populate Patient A with fever red-flag check-in, cycle (Day 10 Nadir), and unreviewed CBC report
    from datetime import timedelta
    from backend.app.utils import utc_now

    client.post(
        f"/api/care-circles/{cid_a}/cycles",
        json={
            "modality": "chemotherapy",
            "regimen_name": "AC-T",
            "cycle_number": 2,
            "total_cycles": 4,
            "cycle_length_days": 21,
            "start_date": (utc_now() - timedelta(days=9)).isoformat(),
        },
        headers=d1_hdr,
    )
    client.post(
        "/api/symptoms",
        json={"care_circle_id": cid_a, "temperature_c": 37.0, "pain_score": 2, "spo2": 98},
        headers=a_hdr,
    )
    client.post(
        "/api/symptoms",
        json={"care_circle_id": cid_a, "temperature_c": 38.6, "pain_score": 7, "spo2": 91},
        headers=a_hdr,
    )
    client.post(
        f"/api/care-circles/{cid_a}/reports",
        data={"title": "Day 10 CBC", "category": "cbc"},
        files={"file": ("cbc.txt", b"WBC: 1.8\nANC: 0.8\nPlatelets: 110", "text/plain")},
        headers=a_hdr,
    )
    # Patient B has steady green vitals
    client.post(
        "/api/symptoms",
        json={"care_circle_id": cid_b, "temperature_c": 36.7, "pain_score": 1, "spo2": 99},
        headers=b_hdr,
    )

    # Urgency Roster ranks Alice Red first (red) and Bob Stable second (green)
    roster_res = client.get("/api/clinician/roster", headers=d1_hdr)
    assert roster_res.status_code == 200, roster_res.text
    roster = roster_res.json()
    assert len(roster) == 2
    assert roster[0]["care_circle_id"] == cid_a
    assert roster[0]["urgency_tier"] == "red"
    assert roster[0]["open_red_alerts"] >= 1
    assert roster[0]["pending_reports_count"] == 1
    assert roster[0]["in_nadir_window"] is True
    assert roster[1]["care_circle_id"] == cid_b
    assert roster[1]["urgency_tier"] == "green"

    # Workspace detail returns chronological vitals sparkline series
    ws_res = client.get(f"/api/clinician/patients/{cid_a}/workspace", headers=d1_hdr)
    assert ws_res.status_code == 200, ws_res.text
    ws_data = ws_res.json()
    assert len(ws_data["vitals_series"]) == 2
    assert ws_data["vitals_series"][0]["temperature_c"] == 37.0
    assert ws_data["vitals_series"][1]["temperature_c"] == 38.6

    # Quick clinical order with Clinical Room notification (must not trigger false chat red-flag)
    ord_res = client.post(
        f"/api/clinician/patients/{cid_a}/orders",
        json={
            "order_type": "imaging",
            "title": "STAT Chest CT & Blood Culture",
            "instructions": "Evaluate neutropenic fever and SpO2 91%",
            "priority": "stat",
            "notify_clinical_room": True,
        },
        headers=d1_hdr,
    )
    assert ord_res.status_code == 201, ord_res.text
    ord_id = ord_res.json()["id"]
    assert ord_res.json()["status"] == "ordered"

    # Clinical room received the system order message cleanly
    msgs = client.get(f"/api/conversations/{circle_a['clinical_conversation_id']}/messages", headers=a_hdr).json()["items"]
    assert any("STAT IMAGING ORDER" in m["content"] and m["message_type"] == "system" for m in msgs)

    # Order transition to completed
    ord_upd = client.patch(f"/api/clinician/orders/{ord_id}", json={"status": "completed"}, headers=d1_hdr)
    assert ord_upd.status_code == 200
    assert ord_upd.json()["status"] == "completed"
    assert ord_upd.json()["completed_at"] is not None

    # Private SOAP notes: reject empty payload, create, enforce author-only edit/delete
    empty_note = client.post(f"/api/clinician/patients/{cid_a}/notes", json={}, headers=d1_hdr)
    assert empty_note.status_code == 400

    note_res = client.post(
        f"/api/clinician/patients/{cid_a}/notes",
        json={
            "subjective": "Patient reports fever 38.6C and shortness of breath.",
            "objective": "ANC 0.8, SpO2 91%, Cycle 2 Day 10 AC-T.",
            "assessment": "Febrile neutropenia suspect (Grade 3).",
            "plan": "ED evaluation ordered, blood cultures + empiric antibiotics.",
        },
        headers=d1_hdr,
    )
    assert note_res.status_code == 201, note_res.text
    note_id = note_res.json()["id"]
    assert note_res.json()["is_private"] is True

    # Invite doc2 so doc2 is assigned to circle_a, verify doc2 can read note in workspace but CANNOT edit/delete doc1's note
    client.post(f"/api/care-circles/{cid_a}/members", json={"user_id": doc2["user"]["id"], "circle_role": "clinician"}, headers=a_hdr)
    assert client.patch(f"/api/clinician/notes/{note_id}", json={"plan": "Overwrite"}, headers=d2_hdr).status_code == 403
    assert client.delete(f"/api/clinician/notes/{note_id}", headers=d2_hdr).status_code == 403

    # Author doc1 CAN update and delete their own SOAP note
    upd_note = client.patch(f"/api/clinician/notes/{note_id}", json={"plan": "Confirmed ED admission"}, headers=d1_hdr)
    assert upd_note.status_code == 200
    assert upd_note.json()["plan"] == "Confirmed ED admission"
    assert client.delete(f"/api/clinician/notes/{note_id}", headers=d1_hdr).status_code == 200

    # Audit logs recorded clinician workspace & note activity
    audits = client.get(f"/api/care-circles/{cid_a}/audit-logs", headers=a_hdr).json()
    actions = {a["action"] for a in audits}
    assert "view_clinician_workspace" in actions
    assert "create_clinical_order" in actions
    assert "create_soap_note" in actions


def test_waves2_3_clearance_ctcae_copilot_photos_cumulative_and_surveillance(client: TestClient) -> None:
    import math
    from datetime import timedelta

    from backend.app.services.medical.clinician_service import ClinicianService
    from backend.app.utils import utc_now

    pat = _reg(client, "w23_pat", "Maya Wave", "patient")
    doc = _reg(client, "w23_doc", "Dr. Rao", "clinician", "Medical Oncology")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    clin_conv_id = circle["clinical_conversation_id"]
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": doc["user"]["id"], "circle_role": "clinician"}, headers=p_hdr)

    # Create active chemo cycle (assigned clinician only)
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "AC-T", "cycle_number": 3, "total_cycles": 4},
        headers=d_hdr,
    ).json()
    cyc_id = cyc["id"]

    # 1. Deterministic CTCAE v5 Grade >= 3 with functional ADL + body map
    sym = client.post(
        "/api/symptoms",
        json={
            "care_circle_id": cid,
            "temperature_c": 38.2,
            "pain_score": 6,
            "nausea_score": 6,
            "neuropathy_score": 5,
            "stools_per_day": 8,
            "oral_intake": "unable",
            "adl_impact": "self_care_limited",
            "body_map_entries": [
                {"region_code": "hands", "region_label": "Hands / Fingers", "symptom_type": "neuropathy", "severity": 7}
            ],
        },
        headers=p_hdr,
    )
    assert sym.status_code == 201, sym.text
    s_body = sym.json()
    assert s_body["triage_level"] == "red"
    assert s_body["ctcae_grades"]["diarrhea"] == 3
    assert s_body["ctcae_grades"]["nausea_oral_intake"] == 3
    assert s_body["ctcae_grades"]["functional_adl"] == 3
    assert len(s_body["body_map_entries"]) == 1
    assert any("Hold / Modify Dose" in r for r in s_body["triage_reasons"])

    # 2. Lab deltas within normal reference range (Creatinine 0.8->1.1, ALT 30->48) + Tumor markers + low ANC
    r1_date = (utc_now() - timedelta(days=7)).isoformat()
    r2_date = utc_now().isoformat()
    rep1 = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Baseline Pre-C3 Labs", "category": "cmp", "report_date": r1_date},
        files={"file": ("lab1.txt", b"WBC: 4.5 x10^9/L\nANC: 2.2 x10^9/L\nPlatelets: 180 x10^9/L\nCreatinine: 0.8 mg/dL\nAST: 22 U/L\nALT: 30 U/L\nBilirubin: 0.6 mg/dL", "text/plain")},
        headers=p_hdr,
    ).json()
    assert client.post(f"/api/reports/{rep1['id']}/verify-for-clearance", json={"confirm": True, "acknowledge_conflicts": False, "note": "Verified baseline labs"}, headers=d_hdr).status_code == 200
    rep2 = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Current Pre-C3 Labs", "category": "cbc", "report_date": r2_date},
        files={"file": ("lab2.txt", b"WBC: 2.1 x10^9/L\nANC: 0.9 x10^9/L\nPlatelets: 120 x10^9/L\nCreatinine: 1.1 mg/dL\nAST: 32 U/L\nALT: 48 U/L\nBilirubin: 0.8 mg/dL\nCEA: 4.5 ng/mL", "text/plain")},
        headers=p_hdr,
    ).json()
    # Held by default for patient; clinician still sees full parsed biomarkers
    assert rep2["biomarkers"] == []
    assert client.post(f"/api/reports/{rep2['id']}/verify-for-clearance", json={"confirm": True, "acknowledge_conflicts": True, "note": "Verified current labs"}, headers=d_hdr).status_code == 200
    doc_rep2 = next(r for r in client.get(f"/api/care-circles/{cid}/reports", headers=d_hdr).json() if r["id"] == rep2["id"])
    anc_bio = next(b for b in doc_rep2["biomarkers"] if b["name"] == "ANC")
    assert anc_bio["ctcae_grade"] == 3
    assert any(b["name"] == "CEA" and b["flag"] == "high" for b in doc_rep2["biomarkers"])

    # 3. Pre-Chemo Clearance Advisory + Defer / Clear authorization + Lab deltas
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws["clearance"]["advisory_status"] == "Hold Recommended"
    assert ws["clearance"]["anc_value"] == 0.9
    delta_names = {w["biomarker"] for w in ws["lab_deltas"]}
    assert "Creatinine" in delta_names
    assert "ALT" in delta_names

    # Patient cannot defer/clear (403)
    assert client.post(f"/api/clinician/cycles/{cyc_id}/defer", json={"reason": "Test"}, headers=p_hdr).status_code == 403
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=p_hdr).status_code == 403

    deferred = client.post(f"/api/clinician/cycles/{cyc_id}/defer", json={"reason": "ANC 0.9 + diarrhea G3"}, headers=d_hdr)
    assert deferred.status_code == 200
    assert deferred.json()["status"] == "paused"
    assert deferred.json()["clearance_status"] == "deferred"

    # Clearance MUST be refused (409) while ANC 0.9, G3 symptoms, or open RED alerts remain
    blocked = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Attempted early clear"}, headers=d_hdr)
    assert blocked.status_code == 409, blocked.text

    # Simulate true clinical recovery: upload recovered labs, resolve open alerts, and age old G3 symptom past 48h
    r3_date = (utc_now() + timedelta(minutes=1)).isoformat()
    rep3 = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Recovered Pre-C3 Labs", "category": "cbc", "report_date": r3_date},
        files={"file": ("lab3.txt", b"WBC: 4.8 x10^9/L\nANC: 2.1 x10^9/L\nPlatelets: 165 x10^9/L\nCreatinine: 0.9 mg/dL", "text/plain")},
        headers=p_hdr,
    )
    assert rep3.status_code == 201
    assert client.post(f"/api/reports/{rep3.json()['id']}/verify-for-clearance", json={"confirm": True, "acknowledge_conflicts": True, "note": "Verified recovery CBC"}, headers=d_hdr).status_code == 200
    for al in client.get("/api/triage-alerts?only_open=true", headers=d_hdr).json():
        assert client.post(f"/api/alerts/{al['id']}/resolve", json={"note": "Resolved"}, headers=d_hdr).status_code == 200
    async def _age_symptoms() -> None:
        from backend.app.models.medical.symptom_log import SymptomLog
        for s in await SymptomLog.find_all().to_list():
            s.recorded_at = utc_now() - timedelta(hours=60)
            await s.save()
    client.portal.call(_age_symptoms)

    cleared = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Recovered ANC > 1.5"}, headers=d_hdr)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["clearance_status"] == "cleared"
    assert cleared.json()["cleared_by_name"] == "Dr. Rao"

    # Trigger a fresh open alert for the nurse-to-doctor handoff check below
    assert client.post(
        "/api/symptoms",
        json={"care_circle_id": cid, "temperature_c": 38.2, "pain_score": 3},
        headers=p_hdr,
    ).status_code == 201

    # 4. Deterministic Mosteller BSA + Cockcroft-Gault CrCl & AI SOAP Draft + Nurse Handoff
    calc = client.post(
        f"/api/clinician/patients/{cid}/calculators",
        json={"weight_kg": 70.0, "height_cm": 175.0, "age_years": 50, "biological_sex": "female", "serum_creatinine_mg_dl": 1.0},
        headers=d_hdr,
    )
    assert calc.status_code == 200, calc.text
    assert calc.json()["bsa_m2"] == round(math.sqrt(175.0 * 70.0 / 3600.0), 3)
    assert calc.json()["crcl_ml_min"] == round(((140 - 50) * 70.0 / 72.0) * 0.85, 1)

    cc_after = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    assert cc_after["height_cm"] == 175.0
    assert cc_after["biological_sex"] == "female"

    draft = client.post(f"/api/clinician/patients/{cid}/soap-draft", headers=d_hdr)
    assert draft.status_code == 200
    assert "verify" in draft.json()["verification_banner"].lower()
    assert draft.json()["objective"]

    alerts = client.get("/api/triage-alerts?only_open=true", headers=d_hdr).json()
    assert len(alerts) >= 1
    ho = client.post(
        f"/api/clinician/alerts/{alerts[0]['id']}/handoff",
        json={"handoff_note": "On-call RN verified fever 38.2C; awaiting blood cultures", "pinned_for_oncologist": True},
        headers=d_hdr,
    )
    assert ho.status_code == 200
    assert ho.json()["pinned_for_oncologist"] is True

    # 5. Body-Site Photo Comparison Timeline
    png_1x1 = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
        b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    up_att = client.post(
        "/api/attachments",
        data={"conversation_id": clin_conv_id, "kind": "attachment"},
        files={"file": ("port.png", png_1x1, "image/png")},
        headers=p_hdr,
    )
    assert up_att.status_code == 201, up_att.text
    ph_res = client.post(
        f"/api/care-circles/{cid}/photos",
        json={"attachment_id": up_att.json()["id"], "body_site": "Right Chest Port", "lesion_category": "port_site"},
        headers=p_hdr,
    )
    assert ph_res.status_code == 201, ph_res.text
    assert len(client.get(f"/api/care-circles/{cid}/photos", headers=d_hdr).json()) == 1

    # 6. Cumulative Toxicity Actual Administered mg/m^2 Ceiling
    assert client.post(
        f"/api/clinician/patients/{cid}/cumulative-doses",
        json={"drug_name": "Doxorubicin", "actual_dose_mg_m2": 240.0, "cycle_number": 1},
        headers=d_hdr,
    ).status_code == 201
    assert client.post(
        f"/api/clinician/patients/{cid}/cumulative-doses",
        json={"drug_name": "Doxorubicin", "actual_dose_mg_m2": 240.0, "cycle_number": 2},
        headers=d_hdr,
    ).status_code == 201
    ws_cum = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    dox = next(d for d in ws_cum["cumulative_doses"] if d["drug_name"] == "Doxorubicin")
    assert dox["total_administered"] == 480.0
    assert dox["status"] == "caution"

    # 7. Survivorship Surveillance Auto-Seed on Cycle Completion & Overdue Worker
    assert client.patch(f"/api/cycles/{cyc_id}", json={"status": "completed"}, headers=d_hdr).status_code == 200
    surv_list = client.get(f"/api/care-circles/{cid}/surveillance", headers=p_hdr).json()
    assert len(surv_list) == 3

    overdue_item = client.post(
        f"/api/care-circles/{cid}/surveillance",
        json={
            "title": "Overdue Follow-Up Mammogram",
            "modality": "mammogram",
            "interval_months": 12,
            "due_at": (utc_now() - timedelta(days=2)).isoformat(),
        },
        headers=d_hdr,
    ).json()
    assert client.portal is not None
    marked = client.portal.call(ClinicianService().process_overdue_surveillance)
    assert marked >= 1
    surv_after = client.get(f"/api/care-circles/{cid}/surveillance", headers=p_hdr).json()
    assert any(s["id"] == overdue_item["id"] and s["status"] == "overdue" for s in surv_after)


def test_3d_pain_pins_dual_output_and_red_flag_zones(client: TestClient) -> None:
    pat = _reg(client, "pin3d_p", "Maya Pin", "patient")
    cg = _reg(client, "pin3d_cg", "Mark Pin", "caregiver", "Spouse")
    doc = _reg(client, "pin3d_doc", "Dr. Pin", "clinician", "Medical Oncology")

    p_hdr = auth_headers(pat["access_token"])
    c_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": cg["user"]["id"], "circle_role": "caregiver"}, headers=p_hdr)
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": doc["user"]["id"], "circle_role": "clinician"}, headers=p_hdr)
    client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "FOLFOX", "cycle_number": 2, "total_cycles": 6},
        headers=d_hdr,
    )

    # 1. Moderate finger tingling -> calm Patient View + deep anatomical Doctor View
    hand_pin = client.post(
        f"/api/care-circles/{cid}/pain-pins",
        json={
            "mesh_zone": "hand_left_distal",
            "coordinates": {"x": 0.45, "y": 0.5, "z": 0.05},
            "severity": 5,
            "sensation": "tingling_numb",
            "duration": "few_days",
        },
        headers=p_hdr,
    )
    assert hand_pin.status_code == 201, hand_pin.text
    hb = hand_pin.json()
    assert hb["ctcae_grade"] == 2
    assert hb["triage_level"] == "green"
    assert hb["cycle_number"] == 2
    assert "extreme cold" in hb["patient_summary"].lower()
    assert "digits 1–5" in hb["clinician_clinical_note"].lower()
    assert "not an independent diagnosis" in hb["clinician_clinical_note"].lower()

    # 2. Red-Flag Zone Guardrail even with low pain (2/10) -> unilateral warm/swollen calf triggers DVT RED alert
    dvt_pin = client.post(
        f"/api/care-circles/{cid}/pain-pins",
        json={
            "mesh_zone": "calf_left",
            "coordinates": {"x": 0.16, "y": -0.52, "z": -0.02},
            "severity": 2,
            "sensation": "swelling_hot",
            "duration": "just_started",
        },
        headers=p_hdr,
    )
    assert dvt_pin.status_code == 201, dvt_pin.text
    db = dvt_pin.json()
    assert db["triage_level"] == "red"
    assert "dvt" in db["red_flag_reason"].lower()

    alerts = client.get("/api/triage-alerts?only_open=true", headers=d_hdr).json()
    assert any("3D Body-Pin Alert" in a["title"] and a["severity"] == "red" for a in alerts)

    # 3. Consent guardrail + Clinician Desk workspace integration + Cycle filtering
    assert client.patch(f"/api/care-circles/{cid}/consent", json={"caregiver_symptoms": False}, headers=p_hdr).status_code == 200
    assert client.get(f"/api/care-circles/{cid}/pain-pins", headers=c_hdr).status_code == 403

    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert len(ws["pain_pins"]) == 2
    cyc2_pins = client.get(f"/api/care-circles/{cid}/pain-pins?cycle_number=2", headers=d_hdr).json()
    assert len(cyc2_pins) == 2

    # Clean delete pin
    assert client.delete(f"/api/pain-pins/{hb['id']}", headers=p_hdr).status_code == 200
    assert len(client.get(f"/api/care-circles/{cid}/pain-pins", headers=p_hdr).json()) == 1

    # Parser strips markdown/prefix leaks regardless of block order
    from backend.app.services.medical.pain_pin_service import PainPinService

    p_clean, d_clean = PainPinService.parse_dual_llm_reply(
        "**DOCTOR:** Distal sensory changes in digits 1-5.\n**PATIENT:** Protect hands from extreme cold temperatures."
    )
    assert p_clean is not None and not p_clean.upper().startswith("PATIENT") and "DOCTOR:" not in p_clean
    assert d_clean is not None and not d_clean.upper().startswith("DOCTOR") and "PATIENT:" not in d_clean


def test_human_body_glb_served_locally(client: TestClient) -> None:
    res = client.get("/static/models/human_body.glb")
    assert res.status_code == 200
    assert res.content[:4] == b"glTF"
    assert len(res.content) > 500_000


def test_thoracic_lung_scenario_end_to_end(client: TestClient) -> None:
    pat = _reg(client, "rajesh_lung", "Rajesh Kumar", "patient")
    cg = _reg(client, "priya_cg", "Priya Kumar", "caregiver", "Spouse")
    doc = _reg(client, "mehta_onc", "Dr. Mehta", "clinician", "Thoracic Oncology")
    p_hdr = auth_headers(pat["access_token"])
    c_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    client.patch(
        f"/api/care-circles/{cid}",
        json={
            "cancer_type": "Stage IIIA Non-Small Cell Lung Cancer",
            "stage": "Stage IIIA",
            "diagnosis_summary": "Right Upper Lobe NSCLC · Concurrent Chemoradiation",
        },
        headers=p_hdr,
    )
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": cg["user"]["id"], "circle_role": "caregiver"}, headers=p_hdr)
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": doc["user"]["id"], "circle_role": "clinician"}, headers=p_hdr)
    cyc_res = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "Paclitaxel + Carboplatin", "cycle_number": 3, "total_cycles": 6},
        headers=d_hdr,
    )
    assert cyc_res.status_code == 201, cyc_res.text

    sample_ct = (
        "REGIONAL CANCER CENTRE - RADIOLOGY & PATHOLOGY REPORT\n"
        "IMAGING FINDINGS (HRCT CHEST):\n"
        "- Partial interval regression of primary right upper lobe mass (decreased from 4.2 cm to 2.8 cm).\n"
        "- New patchy ground-glass opacities in the right mid-zone consistent with early Grade 2 radiation pneumonitis.\n"
        "- Right subclavian chemo port tip well-positioned in the superior vena cava; mild surrounding soft-tissue edema noted.\n"
        "PATHOLOGY / BIOCHEMISTRY:\n"
        "- ANC: 2.5 x10^9/L\n"
        "- Platelets: 210 x10^9/L\n"
        "- Serum Creatinine: 1.45 mg/dL\n"
        "- AST / ALT: 48 / 52 U/L\n"
        "- SpO2 at rest: 94% on room air\n"
    )
    rep = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Thoracic_CT_Scan_Report", "category": "imaging"},
        files={"file": ("Thoracic_CT_Scan_Report.txt", sample_ct.encode("utf-8"), "text/plain")},
        headers=p_hdr,
    )
    assert rep.status_code == 201, rep.text
    rj = rep.json()
    assert rj["biomarkers"] == []
    assert rj["ai_plain_summary"] == "Your doctor will explain this"
    doc_rj = next(r for r in client.get(f"/api/care-circles/{cid}/reports", headers=d_hdr).json() if r["id"] == rj["id"])
    bnames = {b["name"]: b for b in doc_rj["biomarkers"]}
    assert bnames["Creatinine"]["value"] == 1.45 and bnames["Creatinine"]["flag"] == "high"
    assert bnames["AST"]["value"] == 48.0 and bnames["ALT"]["value"] == 52.0
    assert bnames["SpO2"]["value"] == 94.0 and bnames["SpO2"]["flag"] == "low"
    assert "shrunk" in doc_rj["ai_plain_summary"].lower() or "regression" in doc_rj["ai_plain_summary"].lower()

    assert client.post(f"/api/reports/{rj['id']}/verify-for-clearance", json={"confirm": True, "acknowledge_conflicts": False, "note": "Verified CT & labs"}, headers=d_hdr).status_code == 200
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws["clearance"]["advisory_status"] == "Review Needed"
    joined_reasons = " | ".join(ws["clearance"]["advisory_reasons"]).lower()
    assert "pneumonitis" in joined_reasons and "creatinine" in joined_reasons

    pin_port = client.post(
        f"/api/care-circles/{cid}/pain-pins",
        json={
            "mesh_zone": "chest_port_right",
            "mesh_label": "Right Upper Chest / Port Site",
            "coordinates": {"x": -0.1, "y": 0.56, "z": 0.11},
            "severity": 6,
            "sensation": "swelling_hot",
            "duration": "getting_worse",
        },
        headers=p_hdr,
    )
    assert pin_port.status_code == 201
    assert "phlebitis" in pin_port.json()["clinician_clinical_note"].lower()

    pin_foot = client.post(
        f"/api/care-circles/{cid}/pain-pins",
        json={
            "mesh_zone": "foot_left_distal",
            "mesh_label": "Left Foot & Toes",
            "coordinates": {"x": 0.1, "y": -0.94, "z": 0.09},
            "severity": 5,
            "sensation": "tingling_numb",
            "duration": "few_days",
        },
        headers=p_hdr,
    )
    assert pin_foot.status_code == 201
    assert pin_foot.json()["ctcae_grade"] == 2
    assert "paclitaxel" in pin_foot.json()["clinician_clinical_note"].lower()

    # Step 3: Caregiver multi-action OncoGuide AI approval gates (comfort + hydration + status)
    ag_res = client.post(
        "/api/agent/chat",
        json={
            "message": "Log 500ml of water, check comfort tips for radiation throat irritation, and add a status update that Rajesh is resting."
        },
        headers=c_hdr,
    )
    assert ag_res.status_code == 200, ag_res.text
    ag_body = ag_res.json()
    assert "throat" in ag_body["reply"].lower()
    pending_tools = {pa["tool_name"]: pa["id"] for pa in ag_body["pending_approvals"]}
    assert "log_hydration" in pending_tools and "update_status" in pending_tools

    assert client.post(f"/api/agent/executions/{pending_tools['log_hydration']}/approve", json={}, headers=c_hdr).status_code == 200
    assert client.post(f"/api/agent/executions/{pending_tools['update_status']}/approve", json={}, headers=c_hdr).status_code == 200
    act_sum = client.get(f"/api/care-circles/{cid}/activities/summary", headers=p_hdr).json()
    assert act_sum["water_ml_today"] >= 500
    circle_now = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    assert "resting" in (circle_now["status_broadcast"] or "").lower()

    # Step 4: Clinician order (-20% dose reduction) + SOAP draft + Visit Summary & ER Card
    ord_res = client.post(
        f"/api/clinician/patients/{cid}/orders",
        json={
            "order_type": "medication",
            "priority": "urgent",
            "title": "Reduce Paclitaxel Dose 20% + Renal Panel & Chest X-Ray",
            "instructions": "Grade 2 peripheral sensory neuropathy + elevated Creatinine 1.45",
            "notify_clinical_room": True,
        },
        headers=d_hdr,
    )
    assert ord_res.status_code == 201

    soap = client.post(f"/api/clinician/patients/{cid}/soap-draft", json={}, headers=d_hdr).json()
    assert "pneumonitis" in soap["objective"].lower() or "creatinine" in soap["objective"].lower()
    assert "reduce paclitaxel dose 20%" in soap["plan"].lower()

    visit = client.get(f"/api/care-circles/{cid}/visit-summary?days=28", headers=p_hdr).json()
    assert "Reduce Paclitaxel Dose 20%" in visit["printable_markdown"]
    assert "Right Upper Chest / Port Site" in visit["printable_markdown"]

    er_card = client.get(f"/api/care-circles/{cid}/er-card", headers=p_hdr).json()
    assert "Reduce Paclitaxel Dose 20%" in er_card["precaution_note"]





