"""TDD tests for Pre-Case-9 fixes + Case 9 diagnosis/reports privacy:
1. Release modal shows inline validation/server errors inside the popup (`#rel-err`).
2. Urgent warnings include a configurable tap-to-call hospital number (`HOSPITAL_EMERGENCY_PHONE`)
   with NO invented default; clearly states when not configured.
3. Caregiver access to diagnosis AND reports is OFF by default, enforced on server, ER card,
   visit summary, digital twin, timeline, share link, FHIR, and AI answers; patient choice
   is recorded in PhiAuditLog; Add dropdown (`GET /api/users`) never exposes unrelated users.
"""

import io
from pathlib import Path

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.agent_tools.medical_tools import (
    CircleToolArgs,
    tool_explain_medical_reports,
    tool_prepare_doctor_visit_brief,
)
from backend.app.config import get_settings
from backend.app.models.medical.audit_log import PhiAuditLog
from backend.app.models.user import User
from backend.tests.helpers import auth_headers, issue_staff_invite, register_user

ROOT = Path(__file__).resolve().parents[2]


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_popup_inline_error_and_configurable_hospital_phone(client: TestClient, monkeypatch) -> None:
    clin_js = (ROOT / "frontend/js/clinician.js").read_text(encoding="utf-8")
    med_js = (ROOT / "frontend/js/medical.js").read_text(encoding="utf-8")
    assert 'id="rel-err"' in clin_js and 'role="alert"' in clin_js
    assert "tel:" in med_js
    assert "HOSPITAL_EMERGENCY_PHONE" in med_js or "not configured" in med_js.lower()

    # Unset -> None (NEVER an invented number)
    monkeypatch.delenv("HOSPITAL_EMERGENCY_PHONE", raising=False)
    get_settings.cache_clear()
    try:
        from backend.app.api.auth import _portal_info_payload

        _portal_info_payload.cache_clear()
        info_unset = client.get("/api/auth/portal-info").json()
        assert "hospital_emergency_phone" in info_unset
        assert info_unset["hospital_emergency_phone"] is None

        # Set -> exact configured value returned (no alteration/invention)
        monkeypatch.setenv("HOSPITAL_EMERGENCY_PHONE", "+91-40-5550199")
        get_settings.cache_clear()
        _portal_info_payload.cache_clear()
        info_set = client.get("/api/auth/portal-info").json()
        assert info_set["hospital_emergency_phone"] == "+91-40-5550199"
    finally:
        monkeypatch.delenv("HOSPITAL_EMERGENCY_PHONE", raising=False)
        get_settings.cache_clear()
        from backend.app.api.auth import _portal_info_payload

        _portal_info_payload.cache_clear()


def test_case9_caregiver_diagnosis_and_reports_off_by_default_and_recorded(client: TestClient) -> None:
    pat = register_user(client, "pat_c9_mom", "Mother C9")
    cg = _reg_role(client, "cg_c9_son", "Son C9", "caregiver")
    fam = _reg_role(client, "fam_c9_cousin", "Cousin C9", "family")
    doc = _reg_role(client, "doc_c9_md", "Dr. C9", "clinician")

    # Unrelated patient & caregiver/family that must NEVER appear in pat's Add dropdown
    other_pat = register_user(client, "pat_c9_other", "Other Patient C9")
    other_cg = _reg_role(client, "cg_c9_other", "Other Son C9", "caregiver")
    other_fam = _reg_role(client, "fam_c9_other", "Other Cousin C9", "family")

    p_hdr = auth_headers(pat["access_token"])
    cg_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    op_hdr = auth_headers(other_pat["access_token"])

    c_other_id = client.post("/api/care-circles", json={"cancer_type": "Melanoma"}, headers=op_hdr).json()["id"]
    client.post(f"/api/care-circles/{c_other_id}/members", json={"user_id": other_cg["user"]["id"], "circle_role": "caregiver"}, headers=op_hdr)
    client.post(f"/api/care-circles/{c_other_id}/members", json={"user_id": other_fam["user"]["id"], "circle_role": "family"}, headers=op_hdr)

    circle = client.post(
        "/api/care-circles",
        json={"cancer_type": "Ovarian Cancer", "stage": "Stage II", "diagnosis_summary": "High-grade serous carcinoma"},
        headers=p_hdr,
    ).json()
    cid = circle["id"]
    # Defaults MUST be OFF for BOTH diagnosis AND reports
    assert circle["consent_settings"]["caregiver_diagnosis"] is False
    assert circle["consent_settings"]["caregiver_reports"] is False

    for u, r in [(cg, "caregiver"), (fam, "family"), (doc, "clinician")]:
        assert client.post(
            f"/api/care-circles/{cid}/members",
            json={"user_id": u["user"]["id"], "circle_role": r},
            headers=p_hdr,
        ).status_code == 200

    # Add dropdown (`GET /api/users`) must NEVER expose unrelated patients, caregivers, or family
    visible_ids = {u["id"] for u in client.get("/api/users", headers=p_hdr).json()}
    assert doc["user"]["id"] in visible_ids
    assert other_pat["user"]["id"] not in visible_ids
    assert other_cg["user"]["id"] not in visible_ids
    assert other_fam["user"]["id"] not in visible_ids

    # Seed & release a lab report so downstream leak tests prove report + diagnosis stay blocked
    rep = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Ovarian Staging CBC", "category": "cbc"},
        files={"file": ("ov.txt", io.BytesIO(b"ANC: 2.3 x10^9/L\nPlatelets: 195 x10^9/L\nCA-125: 145 U/mL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert rep.status_code == 201
    rid = rep.json()["id"]
    assert client.post(
        f"/api/reports/{rid}/release",
        json={
            "what_we_found": "Blood counts are steady and CA-125 is 145.",
            "what_it_means": "We will continue monitoring treatment response.",
            "what_happens_next": "Repeat CA-125 next cycle.",
            "when_to_call": "Call for fever 38C+ or severe pain.",
        },
        headers=d_hdr,
    ).status_code == 200

    # With default OFF settings, caregiver sees NO diagnosis and NO reports anywhere
    cg_me = client.get("/api/care-circles/me", headers=cg_hdr).json()[0]
    cg_det = client.get(f"/api/care-circles/{cid}", headers=cg_hdr).json()
    for obj in (cg_me, cg_det):
        assert obj["cancer_type"] is None, obj
        assert obj["stage"] is None, obj
        assert obj["diagnosis_summary"] is None, obj
        assert obj["cancer_localization"] is None, obj

    for path in ("reports", "discharge-summaries", "tumor-board", "timeline", "fhir-export"):
        res = client.get(f"/api/care-circles/{cid}/{path}", headers=cg_hdr)
        assert res.status_code == 403, f"caregiver GET {path} got {res.status_code}: {res.text}"

    er = client.get(f"/api/care-circles/{cid}/er-card", headers=cg_hdr).json()
    assert er["cancer_type"] is None and er["stage"] is None and er["diagnosis_summary"] is None, er
    vs = client.get(f"/api/care-circles/{cid}/visit-summary", headers=cg_hdr).json()
    assert vs["cancer_type"] is None and vs["flagged_biomarkers"] == [], vs
    assert "Ovarian Cancer" not in str(vs) and "CA-125" not in str(vs)
    dt = client.get(f"/api/care-circles/{cid}/digital-twin", headers=cg_hdr).json()
    assert dt["target_organ_label"] is None and dt["latest_anc"] is None, dt
    assert "Ovarian Cancer" not in str(dt)

    share_tok = client.post(f"/api/care-circles/{cid}/share-link", json={"ttl_hours": 24}, headers=p_hdr).json()["token"]
    qr = client.get(f"/api/share/{share_tok}").json()
    assert qr["cancer_type"] is None and qr["stage"] is None and qr["diagnosis_summary"] is None and qr["recent_reports"] == [], qr
    assert "Ovarian Cancer" not in str(qr) and "CA-125" not in str(qr)

    # AI tools & orchestrator snapshot for caregiver must not leak diagnosis or reports
    from backend.app.services.agent.orchestrator import AIOrchestrator

    # Seed discharge summary, tumor board, lab order, and SOS alert to verify every downstream surface
    ds = client.post(
        f"/api/care-circles/{cid}/discharge-summaries",
        json={
            "admission_type": "daycare_chemo",
            "admitted_at": "2026-12-20T09:00:00Z",
            "discharged_at": "2026-12-20T16:00:00Z",
            "final_diagnosis": "Ovarian Cancer Stage II",
            "procedures_done": "Carboplatin infusion",
            "hospital_course": "Uneventful daycare stay",
            "home_care_instructions": "Hydrate 2L daily",
        },
        headers=d_hdr,
    )
    assert ds.status_code == 201, ds.text
    ds_id = ds.json()["id"]
    tb = client.post(
        f"/api/care-circles/{cid}/tumor-board",
        json={"board_title": "Ovarian MDT Review", "consensus_plan": "Proceed with paclitaxel-carboplatin"},
        headers=d_hdr,
    )
    assert tb.status_code == 201, tb.text
    assert client.post(
        "/api/sos",
        json={"care_circle_id": cid, "reason": "Testing emergency contact alert", "tags": ["fever"]},
        headers=p_hdr,
    ).status_code == 201

    vs_export = client.get(f"/api/care-circles/{cid}/visit-summary/export", headers=cg_hdr)
    assert vs_export.status_code == 200
    assert "Ovarian Cancer" not in vs_export.text and "CA-125" not in vs_export.text

    cg_cal = client.get(f"/api/care-circles/{cid}/calendar", headers=cg_hdr)
    assert cg_cal.status_code == 200, cg_cal.text
    assert cg_cal.json()["tumor_boards"] == [] and cg_cal.json()["lab_deadlines"] == []

    cg_alerts = client.get("/api/triage-alerts", headers=cg_hdr)
    assert cg_alerts.status_code == 200, cg_alerts.text
    assert all("Ovarian Cancer" not in str(a.get("snapshot") or {}) for a in cg_alerts.json())

    async def _check_cg_ai():
        cgu = await User.get(PydanticObjectId(cg["user"]["id"]))
        assert cgu is not None
        rep_err = None
        try:
            await tool_explain_medical_reports(cgu, CircleToolArgs(care_circle_id=cid))
        except Exception as exc:
            rep_err = str(exc)
        brief_out, _ = await tool_prepare_doctor_visit_brief(cgu, CircleToolArgs(care_circle_id=cid))
        snap = await AIOrchestrator()._get_care_progress_snapshot(cgu)
        return rep_err, str(brief_out), snap

    rep_err, brief_txt, ai_snap = client.portal.call(_check_cg_ai)
    assert rep_err is not None, "Expected caregiver tool_explain_medical_reports to be denied"
    assert "Ovarian Cancer" not in brief_txt and "CA-125" not in brief_txt and "145" not in brief_txt
    assert ai_snap["cancer_type"] is None

    # Caregiver CANNOT change consent (403)
    assert client.patch(f"/api/care-circles/{cid}/consent", json={"caregiver_diagnosis": True}, headers=cg_hdr).status_code == 403

    # Patient chooses to allow reports ONLY (NOT diagnosis) -> recorded in PhiAuditLog
    upd = client.patch(f"/api/care-circles/{cid}/consent", json={"caregiver_reports": True}, headers=p_hdr)
    assert upd.status_code == 200
    assert upd.json()["consent_settings"]["caregiver_reports"] is True
    assert upd.json()["consent_settings"]["caregiver_diagnosis"] is False

    async def _fetch_consent_audit():
        return await PhiAuditLog.find(
            PhiAuditLog.care_circle_id == PydanticObjectId(cid),
            PhiAuditLog.action == "update_consent_settings",
        ).to_list()

    auds = client.portal.call(_fetch_consent_audit)
    assert len(auds) == 1
    assert auds[0].actor_id == PydanticObjectId(pat["user"]["id"])
    assert "caregiver_reports" in str(auds[0].details)

    # With reports ON but diagnosis OFF: reports allowed, FHIR/timeline/printable discharge/tumor-board diagnosis still redacted/blocked
    assert client.get(f"/api/care-circles/{cid}/reports", headers=cg_hdr).status_code == 200
    assert client.get(f"/api/care-circles/{cid}/tumor-board", headers=cg_hdr).status_code == 403
    ds_print = client.get(f"/api/discharge-summaries/{ds_id}/printable", headers=cg_hdr)
    assert ds_print.status_code == 200
    assert "Ovarian Cancer" not in ds_print.text and "Carboplatin infusion" not in ds_print.text
    fhir_cg = client.get(f"/api/care-circles/{cid}/fhir-export", headers=cg_hdr).text
    assert "Ovarian Cancer" not in fhir_cg and "Stage II" not in fhir_cg
    tl_cg = client.get(f"/api/care-circles/{cid}/timeline", headers=cg_hdr).text
    assert "Ovarian Cancer" not in tl_cg and "Stage II" not in tl_cg and "Ovarian MDT Review" not in tl_cg

    # Patient chooses to allow diagnosis ONLY (reports OFF) -> caregiver sees diagnosis, NEVER report title or lesion size
    assert client.patch(
        f"/api/care-circles/{cid}/consent",
        json={"caregiver_diagnosis": True, "caregiver_reports": False},
        headers=p_hdr,
    ).status_code == 200
    cg_after = client.get(f"/api/care-circles/{cid}", headers=cg_hdr).json()
    assert cg_after["cancer_type"] == "Ovarian Cancer" and cg_after["stage"] == "Stage II"
    assert "Ovarian Staging CBC" not in str(cg_after.get("cancer_localization") or {})
    assert "CA-125" not in str(cg_after.get("cancer_localization") or {})
    if cg_after.get("cancer_localization"):
        assert cg_after["cancer_localization"]["source_report_title"] is None
        assert cg_after["cancer_localization"]["baseline_cm"] is None
        assert cg_after["cancer_localization"]["current_cm"] is None
    qr_diag_only = client.get(f"/api/share/{share_tok}").json()
    assert qr_diag_only["cancer_type"] == "Ovarian Cancer"
    assert qr_diag_only["recent_reports"] == []
    if qr_diag_only.get("localization"):
        assert qr_diag_only["localization"]["baseline_cm"] is None
        assert qr_diag_only["localization"]["current_cm"] is None

    # UI modal includes the diagnosis consent toggle
    med_js = (ROOT / "frontend/js/medical.js").read_text(encoding="utf-8")
    assert 'data-key="caregiver_diagnosis"' in med_js
