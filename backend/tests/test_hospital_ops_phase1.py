"""Phase 1 Hospital Ops tests: e-Rx + allergy checks + refills, OPD queue tokens, and lab sample tracking."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.tests.helpers import assign_admin_to_circle, auth_headers, issue_staff_invite


def _reg_role(client: TestClient, username: str, display_name: str, role: str, specialty: str | None = None) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "pass1234", "role": role}
    if specialty:
        payload["specialty"] = specialty
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _setup_circle_team(client: TestClient):
    adm = _reg_role(client, "ops_admin", "Hospital Admin", role="hospital_admin")
    doc = _reg_role(client, "ops_doc", "Dr. Rao", role="clinician", specialty="Medical Oncology")
    fam = _reg_role(client, "ops_fam", "Family Cousin", role="family")

    # Patient registers with Penicillin allergy
    pat = _reg_role(client, "ops_pat", "Ananya Verma", role="patient")
    circle_res = client.post(
        "/api/care-circles",
        headers=auth_headers(pat["access_token"]),
        json={
            "cancer_type": "Breast Cancer",
            "stage": "Stage II",
            "allergies": ["Penicillin"],
        },
    )
    assert circle_res.status_code == 201, circle_res.text
    cid = circle_res.json()["id"]
    assign_admin_to_circle(client, cid, adm["user"]["id"])

    # Link clinician & family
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
    return adm, doc, fam, pat, cid


def test_eprescription_allergy_check_printable_and_refill_lifecycle(client: TestClient) -> None:
    adm, doc, fam, pat, cid = _setup_circle_team(client)
    assert (
        client.patch(
            f"/api/admin/clinicians/{doc['user']['id']}/verify-registration",
            headers=auth_headers(adm["access_token"]),
            json={"medical_reg_number": "KMC-98765"},
        ).status_code
        == 200
    )

    # Non-clinician cannot issue e-Rx
    forbad = client.post(
        f"/api/care-circles/{cid}/prescriptions",
        headers=auth_headers(pat["access_token"]),
        json={"items": [{"drug_name": "Ondansetron", "strength": "8mg"}]},
    )
    assert forbad.status_code == 403

    # Clinician issues e-Rx with Amoxicillin (cross-reactive with Penicillin allergy!) + Ondansetron
    rx_res = client.post(
        f"/api/care-circles/{cid}/prescriptions",
        headers=auth_headers(doc["access_token"]),
        json={
            "doctor_reg_no": "KMC-98765",
            "notes": "Take after meals; report rash immediately.",
            "sync_to_meds": True,
            "items": [
                {
                    "drug_name": "Amoxicillin",
                    "strength": "500mg",
                    "frequency_code": "1-0-1",
                    "timing": "After Food",
                    "duration_days": 5,
                },
                {
                    "drug_name": "Ondansetron",
                    "strength": "8mg",
                    "frequency_code": "1-0-1",
                    "timing": "Before Chemo / PRN",
                    "duration_days": 7,
                },
            ],
        },
    )
    assert rx_res.status_code == 201, rx_res.text
    rx = rx_res.json()
    assert rx["rx_number"].startswith("RX-")
    assert len(rx["allergy_warnings"]) == 1
    assert "penicillin" in rx["allergy_warnings"][0].lower()

    # Medications auto-synced to patient schedule
    meds_res = client.get(f"/api/care-circles/{cid}/medications", headers=auth_headers(pat["access_token"]))
    assert meds_res.status_code == 200
    med_names = [m["name"] for m in meds_res.json()]
    assert any("Ondansetron" in n for n in med_names)

    # Family member is blocked from viewing prescriptions or printable HTML
    assert client.get(f"/api/care-circles/{cid}/prescriptions", headers=auth_headers(fam["access_token"])).status_code == 403
    assert client.get(f"/api/prescriptions/{rx['id']}/printable", headers=auth_headers(fam["access_token"])).status_code == 403

    # Patient downloads printable e-Rx HTML
    html_res = client.get(f"/api/prescriptions/{rx['id']}/printable", headers=auth_headers(pat["access_token"]))
    assert html_res.status_code == 200
    assert rx["rx_number"] in html_res.text
    assert "KMC-98765" in html_res.text
    assert "Allergy Safety Notices" in html_res.text
    assert "Pharmacy Verification QR" in html_res.text
    assert f"Pharmacy barcode {rx['rx_number']}" in html_res.text
    assert "CEA-KA-BLR-2026-0419" not in html_res.text
    assert "NMC-VERIFIED" not in html_res.text
    assert "Facility Reg:" in html_res.text

    # Patient requests refill -> Hospital Admin sees pending -> fulfills as dispensed
    req_refill = client.post(
        f"/api/prescriptions/{rx['id']}/refill",
        headers=auth_headers(pat["access_token"]),
        json={"note": "Running low on Ondansetron before Friday cycle"},
    )
    assert req_refill.status_code == 200
    assert req_refill.json()["refill_status"] == "requested"

    pending = client.get("/api/prescriptions/refills/pending", headers=auth_headers(adm["access_token"]))
    assert pending.status_code == 200
    assert any(r["id"] == rx["id"] for r in pending.json())

    dispensed = client.patch(
        f"/api/prescriptions/{rx['id']}/refill",
        headers=auth_headers(adm["access_token"]),
        json={"refill_status": "dispensed", "note": "Packed for pickup at Pharmacy Counter 2"},
    )
    assert dispensed.status_code == 200
    assert dispensed.json()["refill_status"] == "dispensed"


def test_appointment_reschedule_opd_queue_and_lab_sample_pipeline(client: TestClient) -> None:
    adm, doc, fam, pat, cid = _setup_circle_team(client)

    slot = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    appt_res = client.post(
        f"/api/care-circles/{cid}/appointments",
        headers=auth_headers(pat["access_token"]),
        json={
            "title": "Cycle 2 Paclitaxel Infusion",
            "appointment_type": "chemo_infusion",
            "scheduled_at": slot,
            "is_request": True,
        },
    )
    assert appt_res.status_code == 201, appt_res.text
    appt = appt_res.json()
    assert appt["status"] == "requested"

    # Patient requests reschedule
    new_slot = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    resched = client.post(
        f"/api/appointments/{appt['id']}/reschedule",
        headers=auth_headers(pat["access_token"]),
        json={"requested_slot_at": new_slot, "reason": "Morning blood draw first"},
    )
    assert resched.status_code == 200
    assert resched.json()["status"] == "rescheduled"

    # Patient cannot manage queue tokens directly
    assert (
        client.patch(
            f"/api/appointments/{appt['id']}/queue",
            headers=auth_headers(pat["access_token"]),
            json={"queue_stage": "checked_in"},
        ).status_code
        == 403
    )

    # Hospital Admin confirms and assigns Chemo Infusion Chair token
    q_res = client.patch(
        f"/api/appointments/{appt['id']}/queue",
        headers=auth_headers(adm["access_token"]),
        json={
            "scheduled_at": new_slot,
            "status": "scheduled",
            "queue_stage": "in_chair",
            "chair_or_room": "Infusion Bay 4",
            "estimated_wait_min": 10,
        },
    )
    assert q_res.status_code == 200, q_res.text
    q = q_res.json()
    assert q["queue_token"].startswith("INF-")
    assert q["queue_stage"] == "in_chair"
    assert q["chair_or_room"] == "Infusion Bay 4"

    admin_q = client.get("/api/admin/queue", headers=auth_headers(adm["access_token"]))
    assert admin_q.status_code == 200
    assert any(item["queue_token"] == q["queue_token"] for item in admin_q.json())

    # Patient books home phlebotomy blood draw -> Admin tracks stages to report_ready
    lab_res = client.post(
        f"/api/care-circles/{cid}/lab-bookings",
        headers=auth_headers(pat["access_token"]),
        json={
            "title": "Pre-Chemo CBC + LFT + RFT",
            "sample_mode": "home_collection",
            "collection_slot_at": slot,
            "collection_address": "Apt 4B, Indiranagar",
        },
    )
    assert lab_res.status_code == 201, lab_res.text
    lab_order = lab_res.json()
    assert lab_order["sample_mode"] == "home_collection"
    assert lab_order["tracking_stage"] == "scheduled"

    collected = client.patch(
        f"/api/clinician/orders/{lab_order['id']}",
        headers=auth_headers(adm["access_token"]),
        json={"tracking_stage": "sample_collected"},
    )
    assert collected.status_code == 200
    assert collected.json()["tracking_stage"] == "sample_collected"
    assert collected.json()["status"] == "in_progress"

    ready = client.patch(
        f"/api/clinician/orders/{lab_order['id']}",
        headers=auth_headers(adm["access_token"]),
        json={"tracking_stage": "report_ready"},
    )
    assert ready.status_code == 200
    assert ready.json()["tracking_stage"] == "report_ready"
    assert ready.json()["status"] == "completed"

    # Second patient in waiting queue + Live serving board + Call Next Token
    appt2_res = client.post(
        f"/api/care-circles/{cid}/appointments",
        headers=auth_headers(pat["access_token"]),
        json={"title": "Cycle 2 Follow-up OPD", "appointment_type": "oncologist_visit", "scheduled_at": slot},
    )
    assert appt2_res.status_code == 201
    appt2_id = appt2_res.json()["id"]
    q2_res = client.patch(
        f"/api/appointments/{appt2_id}/queue",
        headers=auth_headers(adm["access_token"]),
        json={"queue_stage": "checked_in", "estimated_wait_min": 15},
    )
    assert q2_res.status_code == 200
    q2_tok = q2_res.json()["queue_token"]

    live_board = client.get("/api/queue/live", headers=auth_headers(pat["access_token"]))
    assert live_board.status_code == 200
    assert live_board.json()["currently_serving_token"] == q["queue_token"]
    assert q2_tok in live_board.json()["waiting_tokens"]

    # Patient cannot call next token
    assert client.post("/api/admin/queue/call-next", headers=auth_headers(pat["access_token"])).status_code == 403

    # Admin calls next token -> completes q and moves q2 into with_doctor
    next_res = client.post("/api/admin/queue/call-next", headers=auth_headers(adm["access_token"]))
    assert next_res.status_code == 200
    assert next_res.json()["currently_serving_token"] == q2_tok
