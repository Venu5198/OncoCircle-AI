"""Tests for Central Role-Aware Oncology Care Calendar, 48h Pre-Chemo Markers, Family Redaction, Tumor Board & ICS Sync."""

from datetime import datetime, timedelta, timezone


def _reg(client, username: str, role: str = "patient") -> tuple[str, dict]:
    from backend.tests.helpers import issue_staff_invite

    payload = {
        "username": username,
        "password": "Password123!",
        "display_name": username.replace("_", " ").title(),
        "role": role,
    }
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()["access_token"], res.json()["user"]


def _next_monday() -> datetime:
    now = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    days_ahead = (7 - now.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return now + timedelta(days=days_ahead)


def test_cycle_aware_calendar_slots_booking_ics_schedule_and_defer_shift(client):
    pat_tok, _ = _reg(client, "cal_patient", "patient")
    doc_tok, doc_user = _reg(client, "cal_oncologist", "clinician")
    fam_tok, fam_user = _reg(client, "cal_family", "family")
    stranger_tok, _ = _reg(client, "cal_stranger", "patient")

    # Patient updates diagnosis & invites clinician + family
    circles_res = client.get("/api/care-circles/me", headers={"Authorization": f"Bearer {pat_tok}"})
    assert circles_res.status_code == 200
    circle_id = circles_res.json()[0]["id"]
    client.post(
        "/api/care-circles",
        json={"cancer_type": "Stage IIIA Secret Lung Adenocarcinoma"},
        headers={"Authorization": f"Bearer {pat_tok}"},
    )

    assert (
        client.post(
            f"/api/care-circles/{circle_id}/members",
            json={"user_id": doc_user["id"], "circle_role": "clinician"},
            headers={"Authorization": f"Bearer {pat_tok}"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/care-circles/{circle_id}/members",
            json={"user_id": fam_user["id"], "circle_role": "family"},
            headers={"Authorization": f"Bearer {pat_tok}"},
        ).status_code
        == 200
    )

    # Non-clinician cannot change clinic hours
    forb = client.put(
        "/api/clinician/availability",
        json={"weekdays": [0, 2, 4], "start_hour": 9, "end_hour": 13, "slot_minutes": 30},
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert forb.status_code == 403

    # Clinician configures Mon/Wed/Fri 09:00-13:00 (30 min slots) and blocks Wednesday
    next_mon = _next_monday()
    blocked_day = (next_mon + timedelta(days=2)).strftime("%Y-%m-%d")
    av_res = client.put(
        "/api/clinician/availability",
        json={
            "weekdays": [0, 2, 4],
            "start_hour": 9,
            "end_hour": 13,
            "slot_minutes": 30,
            "location": "Thoracic Oncology OPD 2",
            "consultation_modes": ["in_person", "telehealth"],
            "blocked_dates": [blocked_day],
        },
        headers={"Authorization": f"Bearer {doc_tok}"},
    )
    assert av_res.status_code == 200, av_res.text

    # Active cycle starting 8 days before Monday -> target Monday falls inside Nadir Days 7-14
    cycle_start = next_mon - timedelta(days=8)
    next_inf = next_mon + timedelta(days=13)
    cyc_res = client.post(
        f"/api/care-circles/{circle_id}/cycles",
        json={
            "modality": "chemotherapy",
            "regimen_name": "Paclitaxel + Carboplatin",
            "cycle_number": 3,
            "total_cycles": 6,
            "start_date": cycle_start.isoformat(),
            "cycle_length_days": 21,
            "next_infusion_at": next_inf.isoformat(),
        },
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert cyc_res.status_code == 201, cyc_res.text
    cycle_id = cyc_res.json()["id"]

    # Add Check-in, 3D PainPin, Tumor Board, Lab Order & Family Ride Request
    assert (
        client.post(
            "/api/symptoms",
            json={"care_circle_id": circle_id, "energy_score": 6, "pain_score": 3, "nausea_score": 1, "neuropathy_score": 2, "temperature_c": 37.0},
            headers={"Authorization": f"Bearer {pat_tok}"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/care-circles/{circle_id}/pain-pins",
            json={
                "mesh_zone": "foot_left_distal",
                "mesh_label": "Left Foot Toes",
                "coordinates": {"x": 0.1, "y": -0.9, "z": 0.1},
                "severity": 4,
                "sensation": "tingling_numb",
                "duration": "few_days",
            },
            headers={"Authorization": f"Bearer {pat_tok}"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/care-circles/{circle_id}/tumor-board",
            json={
                "board_title": "Thoracic Multidisciplinary Review",
                "consensus_plan": "Proceed Cycle 3 with weekly CBC",
            },
            headers={"Authorization": f"Bearer {doc_tok}"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/clinician/patients/{circle_id}/orders",
            json={
                "order_type": "lab",
                "title": "Pre-Chemo CBC + Renal Panel",
                "sample_mode": "home_collection",
                "due_at": (next_mon - timedelta(days=2)).isoformat(),
                "collection_slot_at": (next_mon - timedelta(days=2)).isoformat(),
            },
            headers={"Authorization": f"Bearer {doc_tok}"},
        ).status_code
        == 201
    )
    help_res = client.post(
        f"/api/care-circles/{circle_id}/help-requests",
        json={
            "category": "ride",
            "title": "Clinic ride needed on Monday",
            "needed_at": next_mon.replace(hour=9).isoformat(),
        },
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert help_res.status_code == 201

    # Open slots on Monday show Nadir warning + 8 slots; Wednesday blocked
    mon_str = next_mon.strftime("%Y-%m-%d")
    slots_res = client.get(
        f"/api/care-circles/{circle_id}/calendar/slots?date={mon_str}&clinician_id={doc_user['id']}",
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert slots_res.status_code == 200, slots_res.text
    slots = slots_res.json()
    assert len(slots) == 8
    assert all(s["available"] is True and s["in_nadir_warning"] is True for s in slots)
    assert (
        client.get(
            f"/api/care-circles/{circle_id}/calendar/slots?date={blocked_day}&clinician_id={doc_user['id']}",
            headers={"Authorization": f"Bearer {pat_tok}"},
        ).json()
        == []
    )

    # Patient books Chemo Infusion slot with auto 48h Pre-Chemo Lab
    chosen_slot = slots[1]["start_at"]
    book_res = client.post(
        f"/api/care-circles/{circle_id}/calendar/book",
        json={
            "appointment_type": "chemo_infusion",
            "slot_start_at": chosen_slot,
            "clinician_id": doc_user["id"],
            "consultation_mode": "in_person",
            "auto_book_pre_chemo_lab": True,
        },
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert book_res.status_code == 201, book_res.text
    booked = book_res.json()
    appt_id = booked["appointment"]["id"]
    assert booked["in_nadir_warning"] is True
    assert booked["paired_lab_appointment"]["appointment_type"] == "lab_draw"

    # Conflict check (409) & slot unavailable
    assert (
        client.post(
            f"/api/care-circles/{circle_id}/calendar/book",
            json={"appointment_type": "oncologist_visit", "slot_start_at": chosen_slot, "clinician_id": doc_user["id"]},
            headers={"Authorization": f"Bearer {pat_tok}"},
        ).status_code
        == 409
    )

    # Patient Calendar aggregates 48h lab marker, lab order, Tumor Board, help request, and day indicators
    month_key = next_mon.strftime("%Y-%m")
    cal_data = client.get(
        f"/api/care-circles/{circle_id}/calendar?month={month_key}",
        headers={"Authorization": f"Bearer {pat_tok}"},
    ).json()
    assert cal_data["cycle_windows"][0]["recommended_lab_date"] == (next_inf.date() - timedelta(days=2)).isoformat()
    due_48_key = (next_mon - timedelta(days=2)).strftime("%Y-%m-%d")
    assert any(x["kind"] == "pre_chemo_lab_48h" for x in cal_data["items_by_date"].get(due_48_key, []))
    assert len(cal_data["lab_deadlines"]) >= 1
    assert len(cal_data["tumor_boards"]) >= 1
    assert len(cal_data["day_indicators"]) >= 1 and cal_data["day_indicators"][0]["pain_pin_count"] >= 1

    # Strict Family Redaction (:8003): sees ONLY help_requests, zero clinical/Nadir/lab/tumor data, blocked from slots & .ics
    fam_cal = client.get(
        f"/api/care-circles/{circle_id}/calendar?month={month_key}",
        headers={"Authorization": f"Bearer {fam_tok}"},
    )
    assert fam_cal.status_code == 200, fam_cal.text
    fam_json = fam_cal.json()
    assert fam_json["viewer_role"] == "family"
    assert len(fam_json["help_requests"]) == 1
    assert fam_json["events"] == []
    assert fam_json["cycle_windows"] == []
    assert fam_json["lab_deadlines"] == []
    assert fam_json["tumor_boards"] == []
    assert fam_json["day_indicators"] == []
    assert client.get(f"/api/care-circles/{circle_id}/calendar/slots?date={mon_str}", headers={"Authorization": f"Bearer {fam_tok}"}).status_code == 403
    assert client.get(f"/api/care-circles/{circle_id}/calendar.ics", headers={"Authorization": f"Bearer {fam_tok}"}).status_code == 403

    # Full circle .ics sync & single-appointment .ics keep privacy-masked summary (no cancer diagnosis leaked)
    circle_ics = client.get(f"/api/care-circles/{circle_id}/calendar.ics", headers={"Authorization": f"Bearer {pat_tok}"})
    assert circle_ics.status_code == 200 and "BEGIN:VCALENDAR" in circle_ics.text
    assert "Secret Lung Adenocarcinoma" not in circle_ics.text
    assert "Pre-Visit Lab Bloodwork Reminder (48h Check)" in circle_ics.text
    assert client.get(f"/api/appointments/{appt_id}/ics", headers={"Authorization": f"Bearer {pat_tok}"}).status_code == 200
    assert client.get(f"/api/care-circles/{circle_id}/calendar", headers={"Authorization": f"Bearer {stranger_tok}"}).status_code == 403

    # Doctor upcoming calendar returns clearance badges & Tumor Board dates
    doc_cal = client.get(f"/api/clinician/calendar?date={mon_str}", headers={"Authorization": f"Bearer {doc_tok}"})
    assert doc_cal.status_code == 200
    doc_rows = doc_cal.json()
    assert any(r["appointment_id"] == appt_id and r["clearance_status"] == "pending" for r in doc_rows)
    assert any(r["kind"] == "tumor_board" for r in doc_rows)

    # Deferring cycle with default shift_days=7 cascades Nadir Watch window AND chemo appointment by +7 days
    old_nadir = cal_data["cycle_windows"][0]["nadir_start_date"]
    old_when = datetime.fromisoformat(booked["appointment"]["scheduled_at"].replace("Z", "+00:00"))
    defer_res = client.post(
        f"/api/clinician/cycles/{cycle_id}/defer",
        json={"reason": "Low ANC 0.9 - extend recovery window"},
        headers={"Authorization": f"Bearer {doc_tok}"},
    )
    assert defer_res.status_code == 200, defer_res.text

    cal_after_defer = client.get(
        f"/api/care-circles/{circle_id}/calendar?month={month_key}",
        headers={"Authorization": f"Bearer {pat_tok}"},
    ).json()
    new_nadir = cal_after_defer["cycle_windows"][0]["nadir_start_date"]
    assert (datetime.strptime(new_nadir, "%Y-%m-%d") - datetime.strptime(old_nadir, "%Y-%m-%d")).days == 7
    shifted_chemo = next(a for a in cal_after_defer["events"] if a["id"] == appt_id)
    new_when = datetime.fromisoformat(shifted_chemo["scheduled_at"].replace("Z", "+00:00"))
    assert round((new_when - old_when).total_seconds() / 86400) == 7
