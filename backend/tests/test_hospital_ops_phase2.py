"""Phase 2 Hospital Ops tests: Billing/Pre-Auth, Discharge Summary, Timeline, BP/Output Vitals, and Language."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.tests.helpers import assign_admin_to_circle, auth_headers, issue_staff_invite, verify_clinician_registration


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "pass1234", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_billing_smart_card_insurance_preauth_and_isolation(client: TestClient) -> None:
    adm = _reg_role(client, "bill_adm", "Billing Admin", "hospital_admin")
    pat = _reg_role(client, "bill_pat", "Kiran Rao", "patient")
    fam = _reg_role(client, "bill_fam", "Family Guest", "family")

    c_res = client.post(
        "/api/care-circles",
        headers=auth_headers(pat["access_token"]),
        json={"cancer_type": "Colon Cancer", "stage": "Stage III"},
    )
    assert c_res.status_code == 201
    cid = c_res.json()["id"]
    assign_admin_to_circle(client, cid, adm["user"]["id"])

    assert (
        client.post(
            f"/api/care-circles/{cid}/members",
            headers=auth_headers(pat["access_token"]),
            json={"user_id": fam["user"]["id"], "circle_role": "family"},
        ).status_code
        == 200
    )

    # Family strictly blocked from billing/preauth
    assert client.get(f"/api/care-circles/{cid}/billing", headers=auth_headers(fam["access_token"])).status_code == 403
    # Patient cannot post hospital billing items directly
    assert (
        client.post(
            f"/api/care-circles/{cid}/billing/items",
            headers=auth_headers(pat["access_token"]),
            json={"item_type": "invoice", "title": "Cycle 1", "amount": 45000},
        ).status_code
        == 403
    )

    # Admin adds estimate, smart-card deposit, and invoice
    est = client.post(
        f"/api/care-circles/{cid}/billing/items",
        headers=auth_headers(adm["access_token"]),
        json={"item_type": "estimate", "title": "6-Cycle FOLFOX Estimate", "category": "chemo", "amount": 240000},
    )
    assert est.status_code == 201

    dep = client.post(
        f"/api/care-circles/{cid}/billing/items",
        headers=auth_headers(adm["access_token"]),
        json={"item_type": "deposit", "title": "Hospital Smart Card Top-Up (UPI)", "category": "other", "amount": 20000},
    )
    assert dep.status_code == 201
    assert dep.json()["receipt_number"].startswith("RCPT-")

    inv = client.post(
        f"/api/care-circles/{cid}/billing/items",
        headers=auth_headers(adm["access_token"]),
        json={"item_type": "invoice", "title": "Cycle 1 Daycare Infusion", "category": "chemo", "amount": 45000},
    )
    assert inv.status_code == 201

    # Patient submits insurance card -> Admin approves cashless Pre-Auth of 25000
    pa = client.post(
        f"/api/care-circles/{cid}/preauth",
        headers=auth_headers(pat["access_token"]),
        json={
            "insurer_name": "Star Health Oncology",
            "policy_number": "POL-88291",
            "tpa_name": "MediAssist TPA",
            "requested_amount": 45000,
        },
    )
    assert pa.status_code == 201
    pa_id = pa.json()["id"]

    pa_upd = client.patch(
        f"/api/preauth/{pa_id}",
        headers=auth_headers(adm["access_token"]),
        json={"status": "approved", "approved_amount": 25000, "reference_no": "TPA-OK-77"},
    )
    assert pa_upd.status_code == 200
    assert pa_upd.json()["approved_amount"] == 25000

    # Patient checks billing overview math: billed 45000 - deposit 20000 - approved 25000 = 0 outstanding!
    ov = client.get(f"/api/care-circles/{cid}/billing", headers=auth_headers(pat["access_token"]))
    assert ov.status_code == 200
    summary = ov.json()["summary"]
    assert summary["total_estimated"] == 240000
    assert summary["total_billed"] == 45000
    assert summary["smart_card_balance"] == 20000
    assert summary["insurance_approved"] == 25000
    assert summary["outstanding_due"] == 0.0


def test_discharge_summary_timeline_vitals_bsa_flow_and_language(client: TestClient) -> None:
    adm = _reg_role(client, "tl_adm", "Intake Coord", "hospital_admin")
    doc = _reg_role(client, "tl_doc", "Dr. Nair", "clinician")
    pat = _reg_role(client, "tl_pat", "Meenakshi", "patient")

    c_res = client.post(
        "/api/care-circles",
        headers=auth_headers(pat["access_token"]),
        json={"cancer_type": "Ovarian Cancer", "stage": "Stage II", "height_cm": 162},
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

    # Update preferred_language -> Telugu ('te')
    lang_res = client.patch(
        "/api/users/me",
        headers=auth_headers(pat["access_token"]),
        json={"preferred_language": "te"},
    )
    assert lang_res.status_code == 200
    assert lang_res.json()["preferred_language"] == "te"

    # Log vitals with Weight + Hypotension BP (85/55) -> RED triage
    sym_res = client.post(
        "/api/symptoms",
        headers=auth_headers(pat["access_token"]),
        json={
            "care_circle_id": cid,
            "temperature_c": 37.0,
            "systolic_bp": 85,
            "diastolic_bp": 55,
            "heart_rate": 102,
            "spo2": 96,
            "weight_kg": 61.5,
            "urine_output_ml": 320,
            "pain_score": 3,
        },
    )
    assert sym_res.status_code == 201, sym_res.text
    sym = sym_res.json()
    assert sym["triage_level"] == "red"
    assert any("Blood Pressure" in r for r in sym["triage_reasons"])

    # Log a second check-in without weight_kg + low urine output -> AMBER triage + Clinician workspace still finds 61.5 kg
    sym2 = client.post(
        "/api/symptoms",
        headers=auth_headers(pat["access_token"]),
        json={"care_circle_id": cid, "temperature_c": 36.8, "urine_output_ml": 320, "pain_score": 2},
    )
    assert sym2.status_code == 201
    assert sym2.json()["triage_level"] == "amber"
    assert any("urine output" in r.lower() for r in sym2.json()["triage_reasons"])

    ws_res = client.get(f"/api/clinician/patients/{cid}/workspace", headers=auth_headers(doc["access_token"]))
    assert ws_res.status_code == 200, ws_res.text
    bio = ws_res.json()["biometrics"]
    assert bio["weight_kg"] == 61.5
    assert bio["systolic_bp"] == 85
    assert bio["diastolic_bp"] == 55
    assert bio["urine_output_ml"] == 320

    # Doctor creates Discharge Summary + printable HTML
    now = datetime.now(timezone.utc)
    ds_res = client.post(
        f"/api/care-circles/{cid}/discharge-summaries",
        headers=auth_headers(doc["access_token"]),
        json={
            "admission_type": "daycare_chemo",
            "admitted_at": (now - timedelta(hours=6)).isoformat(),
            "discharged_at": now.isoformat(),
            "final_diagnosis": "Ovarian Carcinoma Stage II — Cycle 1 Tolerated",
            "procedures_done": "IV Carboplatin + Paclitaxel infusion via Right Chest Port",
            "hospital_course": "Pre-medicated, infusion completed uneventfully without hypersensitivity.",
            "discharge_vitals": "BP 116/74, HR 78, SpO2 98%, Temp 36.7 C",
            "home_care_instructions": "Drink 2.5L fluids daily; keep port dressing dry for 48 hours.",
            "red_flag_warnings": "Return to ER immediately for fever >= 38.0 C or BP < 90 systolic.",
        },
    )
    assert ds_res.status_code == 201, ds_res.text
    ds_id = ds_res.json()["id"]

    print_ds = client.get(f"/api/discharge-summaries/{ds_id}/printable", headers=auth_headers(pat["access_token"]))
    assert print_ds.status_code == 200
    assert "Hospital Discharge Summary" in print_ds.text
    assert "Right Chest Port" in print_ds.text

    # Add e-Rx and verify unified chronological Treatment Timeline
    verify_clinician_registration(client, doc["user"]["id"], "KMC-20201")
    assert (
        client.post(
            f"/api/care-circles/{cid}/prescriptions",
            headers=auth_headers(doc["access_token"]),
            json={"items": [{"drug_name": "Dexamethasone", "strength": "4mg", "frequency_code": "1-0-0"}]},
        ).status_code
        == 201
    )

    tl_res = client.get(f"/api/care-circles/{cid}/timeline", headers=auth_headers(adm["access_token"]))
    assert tl_res.status_code == 200
    event_types = {ev["event_type"] for ev in tl_res.json()}
    assert {"diagnosis", "discharge", "prescription"}.issubset(event_types)
