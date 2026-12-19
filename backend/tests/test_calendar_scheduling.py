"""Tests for Cycle-Aware Oncology Care Calendar, Doctor Availability Slots, Defer Shift & ICS Export."""

from datetime import datetime, timedelta, timezone


def _reg(client, username: str, role: str = "patient") -> tuple[str, dict]:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "Password123!",
            "display_name": username.replace("_", " ").title(),
            "role": role,
        },
    )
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
    stranger_tok, _ = _reg(client, "cal_stranger", "patient")

    # Patient gets personal care circle & invites clinician
    circles_res = client.get("/api/care-circles/me", headers={"Authorization": f"Bearer {pat_tok}"})
    assert circles_res.status_code == 200
    circle_id = circles_res.json()[0]["id"]

    inv_res = client.post(
        f"/api/care-circles/{circle_id}/members",
        json={"user_id": doc_user["id"], "circle_role": "clinician"},
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert inv_res.status_code == 200, inv_res.text

    # Non-clinician cannot change clinic hours
    forb = client.put(
        "/api/clinician/availability",
        json={"weekdays": [0, 2, 4], "start_hour": 9, "end_hour": 13, "slot_minutes": 30},
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert forb.status_code == 403

    # Clinician configures Mon/Wed/Fri 09:00-13:00 (30 min slots) and blocks one future date
    next_mon = _next_monday()
    blocked_day = (next_mon + timedelta(days=2)).strftime("%Y-%m-%d")  # Wednesday blocked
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
    assert av_res.json()["location"] == "Thoracic Oncology OPD 2"

    # Active treatment cycle starting 8 days before target Monday -> target Monday falls inside Nadir Days 7-14
    cycle_start = next_mon - timedelta(days=8)
    cyc_res = client.post(
        f"/api/care-circles/{circle_id}/cycles",
        json={
            "modality": "chemotherapy",
            "regimen_name": "Paclitaxel + Carboplatin",
            "cycle_number": 3,
            "total_cycles": 6,
            "start_date": cycle_start.isoformat(),
            "cycle_length_days": 21,
            "next_infusion_at": (next_mon + timedelta(days=13)).isoformat(),
        },
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert cyc_res.status_code == 201, cyc_res.text
    cycle_id = cyc_res.json()["id"]

    # Unified calendar endpoint returns Nadir window + clinician metadata
    month_key = next_mon.strftime("%Y-%m")
    cal_res = client.get(
        f"/api/care-circles/{circle_id}/calendar?month={month_key}",
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert cal_res.status_code == 200, cal_res.text
    cal_data = cal_res.json()
    assert len(cal_data["cycle_windows"]) == 1
    assert cal_data["clinicians"][0]["id"] == doc_user["id"]

    # Open slots on target Monday show Nadir warning + 8 open 30-min slots
    mon_str = next_mon.strftime("%Y-%m-%d")
    slots_res = client.get(
        f"/api/care-circles/{circle_id}/calendar/slots?date={mon_str}&clinician_id={doc_user['id']}",
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert slots_res.status_code == 200, slots_res.text
    slots = slots_res.json()
    assert len(slots) == 8
    assert all(s["available"] is True and s["in_nadir_warning"] is True for s in slots)

    # Blocked Wednesday returns 0 slots
    blocked_slots = client.get(
        f"/api/care-circles/{circle_id}/calendar/slots?date={blocked_day}&clinician_id={doc_user['id']}",
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert blocked_slots.status_code == 200
    assert blocked_slots.json() == []

    # Book Chemo Infusion slot with auto_book_pre_chemo_lab=True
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
    assert booked["in_nadir_warning"] is True
    assert booked["appointment"]["status"] == "requested"
    assert booked["paired_lab_appointment"] is not None
    assert booked["paired_lab_appointment"]["appointment_type"] == "lab_draw"
    appt_id = booked["appointment"]["id"]

    # Double-booking same clinician slot returns 409 Conflict
    dup_res = client.post(
        f"/api/care-circles/{circle_id}/calendar/book",
        json={
            "appointment_type": "oncologist_visit",
            "slot_start_at": chosen_slot,
            "clinician_id": doc_user["id"],
        },
        headers={"Authorization": f"Bearer {pat_tok}"},
    )
    assert dup_res.status_code == 409

    # That booked slot now marks available=False
    slots_after = client.get(
        f"/api/care-circles/{circle_id}/calendar/slots?date={mon_str}&clinician_id={doc_user['id']}",
        headers={"Authorization": f"Bearer {pat_tok}"},
    ).json()
    assert slots_after[1]["available"] is False

    # Download .ics calendar file cleanly
    ics_res = client.get(f"/api/appointments/{appt_id}/ics", headers={"Authorization": f"Bearer {pat_tok}"})
    assert ics_res.status_code == 200
    assert "text/calendar" in ics_res.headers.get("content-type", "")
    assert "BEGIN:VCALENDAR" in ics_res.text and "BEGIN:VEVENT" in ics_res.text

    # Stranger blocked from patient's calendar & .ics
    assert client.get(f"/api/care-circles/{circle_id}/calendar", headers={"Authorization": f"Bearer {stranger_tok}"}).status_code == 403
    assert client.get(f"/api/appointments/{appt_id}/ics", headers={"Authorization": f"Bearer {stranger_tok}"}).status_code == 403

    # Doctor daily schedule shows the booked visit
    sched_res = client.get(f"/api/clinician/schedule?date={mon_str}", headers={"Authorization": f"Bearer {doc_tok}"})
    assert sched_res.status_code == 200
    sched = sched_res.json()
    assert len(sched) == 1 and sched[0]["appointment_id"] == appt_id and sched[0]["in_nadir_window"] is True

    # Deferring cycle with shift_days=7 cascades upcoming chemo & paired lab by +7 days
    old_when = datetime.fromisoformat(booked["appointment"]["scheduled_at"].replace("Z", "+00:00"))
    defer_res = client.post(
        f"/api/clinician/cycles/{cycle_id}/defer",
        json={"reason": "Low ANC 0.9 - extend recovery window", "shift_days": 7},
        headers={"Authorization": f"Bearer {doc_tok}"},
    )
    assert defer_res.status_code == 200, defer_res.text

    appts_after_defer = client.get(
        f"/api/care-circles/{circle_id}/appointments",
        headers={"Authorization": f"Bearer {pat_tok}"},
    ).json()
    shifted_chemo = next(a for a in appts_after_defer if a["id"] == appt_id)
    new_when = datetime.fromisoformat(shifted_chemo["scheduled_at"].replace("Z", "+00:00"))
    assert round((new_when - old_when).total_seconds() / 86400) == 7
    assert "[Shifted +7d" in (shifted_chemo.get("prep_notes") or "")
