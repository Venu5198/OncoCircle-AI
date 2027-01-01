"""Cancer-Care 2.0 tests across structured rooms, proxy posting, help board, peer buddy, and cache headers."""

import io
import math
import struct
import wave
from datetime import timedelta

from fastapi.testclient import TestClient

from backend.app.utils import utc_now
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


def test_phase1_cache_headers_and_structured_care_rooms(client: TestClient) -> None:
    html_res = client.get("/")
    assert html_res.status_code == 200
    assert "no-store" in html_res.headers.get("cache-control", "")

    css_res = client.get("/css/style.css")
    assert css_res.status_code == 200
    assert "no-store" in css_res.headers.get("cache-control", "")

    pat = _reg(client, "claire_p", "Claire", "patient")
    cg = _reg(client, "mark_cg", "Mark", "caregiver", "Spouse")
    doc = _reg(client, "dr_kim", "Dr. Kim", "clinician", "Medical Oncology")
    peer = _reg(client, "sara_p", "Sara", "patient")

    p_hdr = auth_headers(pat["access_token"])
    c_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    s_hdr = auth_headers(peer["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    clin_conv_id = circle["clinical_conversation_id"]
    fam_conv_id = circle["family_conversation_id"]
    assert clin_conv_id and fam_conv_id and clin_conv_id != fam_conv_id

    # Set same cancer type for Claire and Sara -> Peer Buddy matching
    client.patch(f"/api/care-circles/{cid}", json={"cancer_type": "Breast Cancer"}, headers=p_hdr)
    peer_cid = client.get("/api/care-circles/me", headers=s_hdr).json()[0]["id"]
    client.patch(f"/api/care-circles/{peer_cid}", json={"cancer_type": "Breast Cancer"}, headers=s_hdr)

    # Add Caregiver and Clinician
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": cg["user"]["id"], "circle_role": "caregiver"}, headers=p_hdr)
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": doc["user"]["id"], "circle_role": "clinician"}, headers=p_hdr)

    # Clinician is in Clinical Room, NOT in Family & Friends Room!
    assert client.get(f"/api/conversations/{clin_conv_id}", headers=d_hdr).status_code == 200
    assert client.get(f"/api/conversations/{clin_conv_id}", headers=d_hdr).json()["room_type"] == "clinical"
    assert client.get(f"/api/conversations/{fam_conv_id}", headers=d_hdr).status_code == 403
    assert client.get(f"/api/conversations/{fam_conv_id}", headers=c_hdr).json()["room_type"] == "family"

    # Peer Buddy discovery + 1:1 room
    buddies = client.get("/api/care-circles/peer-buddies", headers=p_hdr).json()
    matched = [b for b in buddies if b["user"]["id"] == peer["user"]["id"]]
    assert len(matched) == 1 and matched[0]["same_cancer_match"] is True
    buddy_conv = client.post(f"/api/care-circles/peer-buddy/{peer['user']['id']}", headers=p_hdr)
    assert buddy_conv.status_code == 200
    assert buddy_conv.json()["room_type"] == "peer_buddy"


def test_phase1_proxy_posting_status_broadcast_and_help_board(client: TestClient) -> None:
    pat = _reg(client, "leo_p", "Leo", "patient")
    cg = _reg(client, "ana_cg", "Ana", "caregiver", "Sister")
    doc = _reg(client, "dr_patel", "Dr. Patel", "clinician")

    p_hdr = auth_headers(pat["access_token"])
    c_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    clin_conv_id = circle["clinical_conversation_id"]

    client.post(f"/api/care-circles/{cid}/members", json={"user_id": cg["user"]["id"], "circle_role": "caregiver"}, headers=p_hdr)
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": doc["user"]["id"], "circle_role": "clinician"}, headers=p_hdr)

    # Status broadcast banner
    st = client.patch(
        f"/api/care-circles/{cid}/status",
        json={"status_broadcast": "Resting after chemo today — texts welcome, no calls."},
        headers=p_hdr,
    )
    assert st.status_code == 200
    assert "Resting after chemo" in st.json()["status_broadcast"]

    # Caregiver Proxy Posting succeeds; Clinician Proxy Posting denied (403)
    proxy_msg = client.post(
        f"/api/conversations/{clin_conv_id}/messages",
        json={"content": "Leo slept 7 hours, slight nausea this morning.", "on_behalf_of_id": pat["user"]["id"]},
        headers=c_hdr,
    )
    assert proxy_msg.status_code == 201, proxy_msg.text
    assert proxy_msg.json()["on_behalf_of_id"] == pat["user"]["id"]
    assert proxy_msg.json()["on_behalf_of_name"] == "Leo"

    bad_proxy = client.post(
        f"/api/conversations/{clin_conv_id}/messages",
        json={"content": "Trying proxy", "on_behalf_of_id": pat["user"]["id"]},
        headers=d_hdr,
    )
    assert bad_proxy.status_code == 403

    # Help Request Board create -> claim -> complete
    hr = client.post(
        f"/api/care-circles/{cid}/help-requests",
        json={"title": "Need ride to Tuesday 9 AM scan", "category": "ride", "notes": "Gate 3 oncology entrance"},
        headers=p_hdr,
    )
    assert hr.status_code == 201
    hr_id = hr.json()["id"]
    claimed = client.post(f"/api/help-requests/{hr_id}/claim", headers=c_hdr).json()
    assert claimed["status"] == "claimed"
    assert claimed["claimed_by_name"] == "Ana"
    done = client.post(f"/api/help-requests/{hr_id}/complete", headers=p_hdr).json()
    assert done["status"] == "completed"


def test_phase2_activity_monitoring_nadir_watch_and_inline_quick_logs(client: TestClient) -> None:
    pat = _reg(client, "ravi_p", "Ravi", "patient")
    doc = _reg(client, "ravi_doc", "Dr. Ravi", "clinician")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    clin_conv_id = circle["clinical_conversation_id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    ).status_code == 200

    # Create cycle started 9 days ago -> Day 10 -> Nadir / Low-Immunity Watch (Days 7-14)
    start_9_days_ago = (utc_now() - timedelta(days=9)).isoformat()
    cy = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={
            "modality": "chemotherapy",
            "regimen_name": "AC-T",
            "cycle_number": 2,
            "total_cycles": 4,
            "cycle_length_days": 21,
            "start_date": start_9_days_ago,
        },
        headers=d_hdr,
    )
    assert cy.status_code == 201
    assert cy.json()["cycle_day"] == 10

    # Add medication so inline med_taken quick log can claim it
    med = client.post(
        f"/api/care-circles/{cid}/medications",
        json={"name": "Dexamethasone", "dosage": "4 mg", "schedule_times": ["08:00"], "is_critical": True},
        headers=p_hdr,
    )
    assert med.status_code == 201

    # Log movement, nutrition, and sleep
    act = client.post(
        f"/api/care-circles/{cid}/activities",
        json={
            "water_ml": 500,
            "steps": 1800,
            "movement_minutes": 15,
            "nutrition_status": "small_snack",
            "sleep_hours": 7.5,
            "energy_score": 6,
        },
        headers=p_hdr,
    )
    assert act.status_code == 201

    # Inline Quick-Logs (+Water, +Med Taken, +Pain=7 -> AMBER + Comfort Tips)
    ql_w = client.post(
        f"/api/care-circles/{cid}/quick-log",
        json={"action": "water", "water_ml": 250, "conversation_id": clin_conv_id},
        headers=p_hdr,
    )
    assert ql_w.status_code == 200
    assert ql_w.json()["summary"]["water_ml_today"] == 750
    assert "750 / 2000 ml" in ql_w.json()["message"]["content"]

    ql_m = client.post(
        f"/api/care-circles/{cid}/quick-log",
        json={"action": "med_taken", "conversation_id": clin_conv_id},
        headers=p_hdr,
    )
    assert ql_m.status_code == 200
    assert "Dexamethasone" in ql_m.json()["message"]["content"]

    ql_p = client.post(
        f"/api/care-circles/{cid}/quick-log",
        json={"action": "pain", "pain_score": 7, "conversation_id": clin_conv_id},
        headers=p_hdr,
    )
    assert ql_p.status_code == 200
    assert "Triage: AMBER" in ql_p.json()["message"]["content"]
    assert ql_p.json()["comfort_tips"]["topic"] == "pain"

    # Daily Summary verifies Nadir watch, activity totals, and Verified Comfort Tips
    summary = client.get(f"/api/care-circles/{cid}/activities/summary", headers=p_hdr).json()
    assert summary["water_ml_today"] == 750
    assert summary["steps_today"] == 1800
    assert summary["movement_minutes_today"] == 15
    assert summary["sleep_hours_latest"] == 7.5
    assert summary["meals_logged_today"] == 1
    assert summary["cycle_phase"]["is_nadir_window"] is True
    assert "Nadir" in summary["cycle_phase"]["phase_label"]

    tips = client.get("/api/comfort-tips?topic=nausea", headers=p_hdr).json()
    assert tips["topic"] == "nausea" and len(tips["tips"]) >= 2


def test_phase3_question_packs_daily_checkin_er_card_visit_summary_and_chat_alert(client: TestClient) -> None:
    pat = _reg(client, "mei_p", "Mei", "patient")
    doc = _reg(client, "dr_chen", "Dr. Chen", "clinician", "Thoracic Oncology")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    clin_conv_id = circle["clinical_conversation_id"]

    client.patch(
        f"/api/care-circles/{cid}",
        json={
            "cancer_type": "Lung Cancer",
            "stage": "Stage III",
            "allergies": ["Penicillin"],
            "emergency_contact_name": "David Lin",
            "emergency_contact_phone": "+1-555-0199",
        },
        headers=p_hdr,
    )
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": doc["user"]["id"], "circle_role": "clinician"}, headers=p_hdr)

    # Lung-specific question pack adapts automatically
    pack = client.get(f"/api/care-circles/{cid}/question-pack", headers=p_hdr).json()
    assert pack["pack_key"] == "lung"
    assert any("breathing" in q["prompt"].lower() for q in pack["questions"])

    # 1-min daily conversational check-in -> triggers symptom + activity + comfort tips
    checkin = client.post(
        f"/api/care-circles/{cid}/daily-checkin",
        json={
            "energy_score": 4,
            "fever_or_chills": False,
            "temperature_c": 37.1,
            "pain_score": 5,
            "nausea_score": 6,
            "neuropathy_score": 4,
            "nutrition_status": "small_snack",
            "water_ml": 400,
            "sleep_hours": 6.5,
        },
        headers=p_hdr,
    )
    assert checkin.status_code == 200
    assert checkin.json()["comfort_tips"]["topic"] == "nausea"

    # Typing chest pain in Clinical Room auto-creates RED Chat Safety Alert
    with client.websocket_connect(f"/ws?token={doc['access_token']}") as ws_doc:
        while ws_doc.receive_json()["event"] != "sync.complete":
            pass
        client.post(
            f"/api/conversations/{clin_conv_id}/messages",
            json={"content": "Having chest pain and trouble breathing since noon"},
            headers=p_hdr,
        )
        triage_evt = None
        for _ in range(6):
            e = ws_doc.receive_json()
            if e["event"] == "triage.alert":
                triage_evt = e
                break
        assert triage_evt is not None
        assert triage_evt["data"]["severity"] == "red"
        assert "Chat Safety Alert" in triage_evt["data"]["title"]

    # Digital ER Emergency Wallet Card
    er = client.get(f"/api/care-circles/{cid}/er-card", headers=p_hdr).json()
    assert er["cancer_type"] == "Lung Cancer"
    assert "Penicillin" in er["allergies"]
    assert er["emergency_contact_phone"] == "+1-555-0199"
    assert any("Dr. Chen" in c for c in er["oncologists"])

    # 28-day Doctor Visit Summary + Smart Questions
    vs = client.get(f"/api/care-circles/{cid}/visit-summary?days=28", headers=d_hdr).json()
    assert vs["symptom_checkins"] >= 1
    assert vs["red_alerts_count"] >= 1
    assert len(vs["suggested_questions"]) >= 3
    assert "Oncology Visit Summary" in vs["printable_markdown"]


def test_accessibility_onboarding_reports_export_appointments_and_waveforms(client: TestClient) -> None:
    pat = _reg(client, "maya_sync", "Maya Sync", "patient")
    cg = _reg(client, "ravi_sync", "Ravi Sync", "caregiver", "Son")
    stranger = _reg(client, "outsider_s", "Outsider", "patient")

    p_hdr = auth_headers(pat["access_token"])
    c_hdr = auth_headers(cg["access_token"])
    s_hdr = auth_headers(stranger["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]

    # Add caregiver to circle
    add_cg = client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": cg["user"]["id"], "circle_role": "caregiver"},
        headers=p_hdr,
    )
    assert add_cg.status_code == 200, add_cg.text

    # 1. Accessibility modes persist on user profile
    patch_me = client.patch(
        "/api/users/me",
        json={"easy_read_mode": True, "neuropathy_mode": True},
        headers=p_hdr,
    )
    assert patch_me.status_code == 200
    assert patch_me.json()["easy_read_mode"] is True
    assert patch_me.json()["neuropathy_mode"] is True

    me_again = client.get("/api/auth/me", headers=p_hdr)
    assert me_again.status_code == 200
    assert me_again.json()["easy_read_mode"] is True
    assert me_again.json()["neuropathy_mode"] is True

    # Onboarding checklist sync + non-member 403
    ob_forbid = client.patch(
        f"/api/care-circles/{cid}/onboarding",
        json={"onboarding_dismissed": True, "onboarding_completed_keys": ["profile"]},
        headers=s_hdr,
    )
    assert ob_forbid.status_code == 403

    ob_ok = client.patch(
        f"/api/care-circles/{cid}/onboarding",
        json={"onboarding_dismissed": False, "onboarding_completed_keys": ["profile", "cycle"]},
        headers=p_hdr,
    )
    assert ob_ok.status_code == 200
    assert ob_ok.json()["onboarding_completed_keys"] == ["profile", "cycle"]

    # 2. Lab photo upload with manual notes + biomarker extraction + delete report
    tiny_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
        b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    up_rep = client.post(
        f"/api/care-circles/{cid}/reports",
        data={
            "title": "Photo CBC Panel",
            "category": "cbc",
            "notes": "WBC: 1.8 k/uL ANC: 0.7 Platelets: 120",
        },
        files={"file": ("lab_photo.png", tiny_png, "image/png")},
        headers=p_hdr,
    )
    assert up_rep.status_code == 201, up_rep.text
    rep_id = up_rep.json()["id"]
    assert up_rep.json()["uploaded_by_id"] == pat["user"]["id"]
    # Case 10: patient upload is held by default — no app interpretation shown to patient until clinician release
    assert up_rep.json()["hold_for_clinician_review"] is True
    assert up_rep.json()["biomarkers"] == []
    assert up_rep.json()["ai_plain_summary"] == "Your doctor will explain this"
    assert client.get(f"/api/reports/{rep_id}/download", headers=p_hdr).status_code == 200
    # Still verify server parsed WBC & ANC on the stored report (no weakened check)
    from beanie import PydanticObjectId
    from backend.app.models.medical.medical_report import MedicalReport

    async def _fetch_names():
        saved = await MedicalReport.get(PydanticObjectId(rep_id))
        assert saved is not None
        return {b.name for b in saved.biomarkers}

    names = client.portal.call(_fetch_names)
    assert "WBC" in names and "ANC" in names

    # Outsider cannot delete; patient withdrawing own upload keeps report active until clinician review (no permanent delete)
    del_forbid = client.delete(f"/api/reports/{rep_id}", headers=s_hdr)
    assert del_forbid.status_code == 403
    del_ok = client.delete(f"/api/reports/{rep_id}", headers=p_hdr)
    assert del_ok.status_code == 200
    assert del_ok.json()["status"] == "withdrawal_requested"
    remaining = client.get(f"/api/care-circles/{cid}/reports", headers=p_hdr).json()
    assert len(remaining) == 1 and remaining[0]["id"] == rep_id
    assert remaining[0]["patient_withdrawn_at"] is not None

    # 3. 28-day Visit Summary Markdown export
    exp = client.get(f"/api/care-circles/{cid}/visit-summary/export?days=28", headers=c_hdr)
    assert exp.status_code == 200
    assert "text/markdown" in exp.headers.get("content-type", "")
    assert "attachment" in exp.headers.get("content-disposition", "")
    assert "Oncology Visit Summary" in exp.text

    # 4. Appointments CRUD + access control
    when = (utc_now() + timedelta(days=2)).isoformat()
    ap_create = client.post(
        f"/api/care-circles/{cid}/appointments",
        json={
            "title": "Cycle 4 Chemo Infusion",
            "appointment_type": "chemo_infusion",
            "scheduled_at": when,
            "location": "Day Care Suite 2",
            "doctor_name": "Dr. Mehta",
            "prep_notes": "Bring ER card",
        },
        headers=p_hdr,
    )
    assert ap_create.status_code == 201, ap_create.text
    appt_id = ap_create.json()["id"]
    assert len(client.get(f"/api/care-circles/{cid}/appointments", headers=c_hdr).json()) == 1

    ap_patch = client.patch(
        f"/api/appointments/{appt_id}",
        json={"status": "completed"},
        headers=c_hdr,
    )
    assert ap_patch.status_code == 200
    assert ap_patch.json()["status"] == "completed"

    assert client.delete(f"/api/appointments/{appt_id}", headers=s_hdr).status_code == 403
    assert client.delete(f"/api/appointments/{appt_id}", headers=p_hdr).status_code == 200
    assert client.get(f"/api/care-circles/{cid}/appointments", headers=p_hdr).json() == []

    # 5. Server-side WAV waveform peak extraction
    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        frames = bytearray()
        for i in range(4000):
            amp = int(28000 * (0.3 + 0.7 * (i / 4000)) * math.sin(2 * math.pi * 440 * i / 8000))
            frames.extend(struct.pack("<h", amp))
        wf.writeframes(bytes(frames))

    up_voice = client.post(
        "/api/attachments",
        data={"conversation_id": circle["clinical_conversation_id"], "kind": "voice", "duration_seconds": "0.5"},
        files={"file": ("check_voice.wav", wav_buf.getvalue(), "audio/wav")},
        headers=p_hdr,
    )
    assert up_voice.status_code == 201, up_voice.text
    peaks = up_voice.json()["waveform_peaks"]
    assert len(peaks) == 28
    assert all(0.1 <= p <= 1.0 for p in peaks)
    assert max(peaks) > min(peaks)


def test_agent_missed_medication_guidance_and_reminder_priority(client: TestClient) -> None:
    pat = _reg(client, "lina_care", "Lina Care", "patient")
    doc = _reg(client, "lina_doc", "Dr. Lina", "clinician")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    ).status_code == 200

    # Log hydration + add active cycle in Nadir window (assigned clinician) + add critical medication
    client.post(f"/api/care-circles/{cid}/activities", json={"water_ml": 500, "steps": 900}, headers=p_hdr)
    assert client.post(
        f"/api/care-circles/{cid}/cycles",
        json={
            "modality": "chemotherapy",
            "regimen_name": "AC-T",
            "cycle_number": 2,
            "total_cycles": 4,
            "cycle_length_days": 21,
            "start_date": (utc_now() - timedelta(days=9)).isoformat(),
        },
        headers=d_hdr,
    ).status_code == 201
    client.post(
        f"/api/care-circles/{cid}/medications",
        json={"name": "Ondansetron", "dosage": "8 mg", "schedule_times": ["08:00"], "is_critical": True},
        headers=p_hdr,
    )

    # 1. Asking about missed dose returns progress, safety warnings, and reminder offer
    res = client.post(
        "/api/agent/chat",
        json={"message": "I missed taking my Ondansetron medicine dose — what should I do?"},
        headers=p_hdr,
    )
    assert res.status_code == 200, res.text
    reply = res.json()["reply"]
    assert "500/" in reply and "Ondansetron" in reply
    assert "Do not double up" in reply
    assert "Nadir" in reply
    assert "reminder" in reply.lower()

    # 2. Asking to schedule a daily medication reminder invokes create_reminder (not hijacked by med keyword)
    rem = client.post(
        "/api/agent/chat",
        json={"message": "Remind me daily at 8 PM to take Ondansetron medications"},
        headers=p_hdr,
    )
    assert rem.status_code == 200, rem.text
    exec_tools = [ex["tool_name"] for ex in rem.json()["executions"]]
    assert "create_reminder" in exec_tools
    assert "Ondansetron" in rem.json()["reply"]

    tasks = client.get("/api/agent/tasks", headers=p_hdr).json()
    assert any("Ondansetron" in t["description"] for t in tasks)


def test_clinician_report_review_and_audit(client: TestClient) -> None:
    pat = _reg(client, "vault_p", "Vault Patient", "patient")
    cg = _reg(client, "vault_cg", "Vault Caregiver", "caregiver", "Spouse")
    doc = _reg(client, "vault_doc", "Dr. Nair", "clinician", "Oncology")

    p_hdr = auth_headers(pat["access_token"])
    c_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": cg["user"]["id"], "circle_role": "caregiver"}, headers=p_hdr)
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": doc["user"]["id"], "circle_role": "clinician"}, headers=p_hdr)

    up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Cycle 3 Pre-Chemo CBC", "category": "cbc"},
        files={"file": ("cbc.txt", b"WBC: 2.0 k/uL\nANC: 0.9 k/uL\nPlatelets: 130", "text/plain")},
        headers=p_hdr,
    )
    assert up.status_code == 201
    rep_id = up.json()["id"]
    assert up.json()["reviewed_at"] is None

    # Patient & Caregiver cannot mark a report clinically reviewed (403)
    assert client.post(f"/api/reports/{rep_id}/review", json={"clinician_note": "Self note"}, headers=p_hdr).status_code == 403
    assert client.post(f"/api/reports/{rep_id}/review", json={"clinician_note": "CG note"}, headers=c_hdr).status_code == 403

    # Clinician marks reviewed + adds clinical guidance; patient receives WS event & sees note
    with client.websocket_connect(f"/ws?token={pat['access_token']}") as ws_pat:
        while ws_pat.receive_json()["event"] != "sync.complete":
            pass
        rev = client.post(
            f"/api/reports/{rep_id}/review",
            json={"clinician_note": "ANC 0.9 noted — keep temp checks active; retest CBC Dec 19."},
            headers=d_hdr,
        )
        assert rev.status_code == 200, rev.text
        body = rev.json()
        assert body["reviewed_by_name"] == "Dr. Nair"
        assert "ANC 0.9" in body["clinician_note"]
        assert body["reviewed_at"] is not None
        assert body["hold_for_clinician_review"] is True

        # Release with all 4 required fields -> patient receives report.reviewed WS event
        rel = client.post(
            f"/api/reports/{rep_id}/release",
            json={
                "what_we_found": "Your white blood cell count (ANC 0.9) is lower than usual.",
                "what_it_means": "Your immunity is temporarily lower, so we watch closely for fever.",
                "what_happens_next": "Keep temperature checks active and retest CBC on Dec 19.",
                "when_to_call": "Call the oncology desk right away if temperature reaches 38.0C.",
            },
            headers=d_hdr,
        )
        assert rel.status_code == 200, rel.text

        evt = None
        for _ in range(5):
            e = ws_pat.receive_json()
            if e["event"] == "report.reviewed":
                evt = e
                break
        assert evt is not None and evt["data"]["reviewed_by_name"] == "Dr. Nair"

    audits = client.get(f"/api/care-circles/{cid}/audit-logs", headers=p_hdr).json()
    assert any(a["action"] == "review_report" for a in audits)


def test_medication_missed_escalation_no_midnight_wraparound(client: TestClient) -> None:
    from datetime import datetime, timezone
    from unittest.mock import patch

    from backend.app.services.medical.medication_service import MedicationService

    pat = _reg(client, "midnight_p", "Midnight Patient", "patient")
    cg = _reg(client, "midnight_cg", "Midnight Caregiver", "caregiver", "Spouse")
    p_hdr = auth_headers(pat["access_token"])
    c_hdr = auth_headers(cg["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": cg["user"]["id"], "circle_role": "caregiver"}, headers=p_hdr)

    med_res = client.post(
        f"/api/care-circles/{cid}/medications",
        json={
            "name": "Ondansetron",
            "dosage": "8 mg",
            "schedule_times": ["08:00"],
            "is_critical": True,
        },
        headers=p_hdr,
    )
    assert med_res.status_code == 201, med_res.text

    assert client.portal is not None
    # 00:30 UTC is BEFORE 08:00 UTC — must NOT falsely trigger Missed Critical Dose due to string wraparound ("23:30")
    early_now = datetime(2026, 12, 16, 0, 30, 0, tzinfo=timezone.utc)
    with patch("backend.app.services.medical.medication_service.utc_now", return_value=early_now):
        client.portal.call(MedicationService().process_due_medication_reminders)

    alerts_early = client.get("/api/triage-alerts", headers=c_hdr).json()
    assert not any(a["source_type"] == "missed_med" for a in alerts_early)

    # 09:15 UTC is > 60 min past 08:00 UTC — SHOULD escalate critical unlogged medication
    late_now = datetime(2026, 12, 16, 9, 15, 0, tzinfo=timezone.utc)
    with patch("backend.app.services.medical.medication_service.utc_now", return_value=late_now):
        client.portal.call(MedicationService().process_due_medication_reminders)

    alerts_late = client.get("/api/triage-alerts", headers=c_hdr).json()
    assert any(a["source_type"] == "missed_med" and "Ondansetron" in a["title"] for a in alerts_late)


def test_care_room_guard_triage_consent_and_message_safety_fixes(client: TestClient) -> None:
    from bson import ObjectId
    from pymongo import MongoClient

    from backend.app.config import get_settings
    from backend.app.services.message_service import MessageService

    pat = _reg(client, "safe_p", "Safe Patient", "patient")
    cg = _reg(client, "safe_cg", "Safe Caregiver", "caregiver", "Sibling")
    outsider = _reg(client, "safe_out", "Safe Outsider", "patient")

    p_hdr = auth_headers(pat["access_token"])
    c_hdr = auth_headers(cg["access_token"])

    circle = client.get("/api/care-circles/me", headers=p_hdr).json()[0]
    cid = circle["id"]
    clin_conv_id = circle["clinical_conversation_id"]
    client.post(f"/api/care-circles/{cid}/members", json={"user_id": cg["user"]["id"], "circle_role": "caregiver"}, headers=p_hdr)

    # Generic group add/remove endpoints must not mutate managed Clinical / Family rooms
    add_res = client.post(
        f"/api/conversations/{clin_conv_id}/members",
        json={"user_id": outsider["user"]["id"]},
        headers=p_hdr,
    )
    assert add_res.status_code == 400
    rem_res = client.delete(f"/api/conversations/{clin_conv_id}/members/{pat['user']['id']}", headers=p_hdr)
    assert rem_res.status_code == 400

    # Caregiver with caregiver_symptoms=False must not view or acknowledge symptom triage alerts
    consent = client.patch(f"/api/care-circles/{cid}/consent", json={"caregiver_symptoms": False}, headers=p_hdr)
    assert consent.status_code == 200
    sym = client.post(
        "/api/symptoms",
        json={"care_circle_id": cid, "temperature_c": 38.6, "pain_score": 6, "nausea_score": 2, "fatigue_score": 3},
        headers=p_hdr,
    )
    assert sym.status_code == 201
    pat_alerts = client.get("/api/triage-alerts", headers=p_hdr).json()
    sym_alert = next(a for a in pat_alerts if a["source_type"] == "symptom")
    assert all(a["source_type"] != "symptom" for a in client.get("/api/triage-alerts", headers=c_hdr).json())
    assert client.post(f"/api/alerts/{sym_alert['id']}/acknowledge", headers=c_hdr).status_code == 403

    # Manual SOS remains visible to caregiver even when caregiver_symptoms is False
    sos = client.post("/api/sos", json={"care_circle_id": cid, "reason": "Need urgent ride"}, headers=p_hdr)
    assert sos.status_code == 201
    assert any(a["source_type"] == "sos" for a in client.get("/api/triage-alerts", headers=c_hdr).json())

    # Non-text poll messages cannot be edited directly
    poll = client.post(
        f"/api/conversations/{clin_conv_id}/polls",
        json={"question": "Best time for check-in?", "options": ["Morning", "Evening"]},
        headers=p_hdr,
    )
    assert poll.status_code == 201
    edit_poll = client.patch(f"/api/messages/{poll.json()['id']}", json={"content": "Hacked"}, headers=p_hdr)
    assert edit_poll.status_code == 400

    # Expired disappearing message cleanup refreshes conversation last_message_preview
    priv = client.post(
        "/api/conversations",
        json={"type": "private", "member_ids": [outsider["user"]["id"]]},
        headers=p_hdr,
    ).json()
    keep_msg = client.post(f"/api/conversations/{priv['id']}/messages", json={"content": "Keep visible"}, headers=p_hdr).json()
    exp_msg = client.post(f"/api/conversations/{priv['id']}/messages", json={"content": "Secret ephemeral"}, headers=p_hdr).json()

    s = get_settings()
    mc = MongoClient(s.mongodb_url)
    mc[s.mongodb_database]["messages"].update_one(
        {"_id": ObjectId(exp_msg["id"])},
        {"$set": {"expires_at": utc_now() - timedelta(seconds=5)}},
    )
    mc.close()

    assert client.portal is not None
    client.portal.call(MessageService().cleanup_expired_messages)
    convs = client.get("/api/conversations", headers=p_hdr).json()
    priv_after = next(c for c in convs if c["id"] == priv["id"])
    assert priv_after["last_message_preview"] == keep_msg["content"]
