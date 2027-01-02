"""TDD tests for Case 10: held-by-default reports, 4-field clinician release,
zero leaks across surfaces, urgent call-clinic warning without result leak, and staff pending list."""

import io
import re
from pathlib import Path

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.agent_tools.medical_tools import (
    CircleToolArgs,
    SymptomTrendsArgs,
    tool_explain_medical_reports,
    tool_get_symptom_trends,
    tool_prepare_doctor_visit_brief,
)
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


def _setup(client: TestClient, prefix: str):
    pat = register_user(client, f"pat_c10_{prefix}", f"Pat C10 {prefix}")
    cg = _reg_role(client, f"cg_c10_{prefix}", f"CG C10 {prefix}", "caregiver")
    fam = _reg_role(client, f"fam_c10_{prefix}", f"Fam C10 {prefix}", "family")
    doc = _reg_role(client, f"doc_c10_{prefix}", f"Dr. C10 {prefix}", "clinician")
    odoc = _reg_role(client, f"odoc_c10_{prefix}", f"Dr. Unassigned {prefix}", "clinician")
    adm = _reg_role(client, f"adm_c10_{prefix}", f"Admin C10 {prefix}", "hospital_admin")
    p_hdr = auth_headers(pat["access_token"])
    cg_hdr = auth_headers(cg["access_token"])
    fam_hdr = auth_headers(fam["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    od_hdr = auth_headers(odoc["access_token"])
    a_hdr = auth_headers(adm["access_token"])
    cid = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=p_hdr).json()["id"]
    for u, r in [(cg, "caregiver"), (fam, "family"), (doc, "clinician")]:
        assert client.post(
            f"/api/care-circles/{cid}/members",
            json={"user_id": u["user"]["id"], "circle_role": r},
            headers=p_hdr,
        ).status_code == 200
    from backend.tests.helpers import assign_admin_to_circle

    assign_admin_to_circle(client, cid, adm["user"]["id"])
    return pat, cg, fam, doc, odoc, adm, p_hdr, cg_hdr, fam_hdr, d_hdr, od_hdr, a_hdr, cid


def test_default_hold_staff_vs_own_upload_and_zero_leaks(client: TestClient, monkeypatch) -> None:
    pat, cg, _fam, doc, _odoc, adm, p_hdr, cg_hdr, _fam_hdr, d_hdr, _od_hdr, a_hdr, cid = _setup(client, "hold")

    from backend.app.services.medical import report_service as rs_mod

    ws_events: list[tuple[list[str], str, dict]] = []
    orig_bc = rs_mod.ws_manager.broadcast_to_users

    async def _cap(uids, event, data):
        ws_events.append((list(uids), event, dict(data)))
        return await orig_bc(uids, event, data)

    monkeypatch.setattr(rs_mod.ws_manager, "broadcast_to_users", _cap)

    # 1. Staff upload OMITTING hold_for_clinician_review -> held by default
    staff_up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Secret PET-CT Liver Metastasis", "category": "imaging"},
        files={"file": ("secret_pet.txt", io.BytesIO(b"ANC: 0.3 x10^9/L\nCreatinine: 3.8 mg/dL\nRight upper lobe 4.2 cm mass, liver metastasis.\n"), "text/plain")},
        headers=a_hdr,
    )
    assert staff_up.status_code == 201, staff_up.text
    assert staff_up.json()["hold_for_clinician_review"] is True
    staff_rep_id = staff_up.json()["id"]

    # Check WS notifications sent to patient/caregiver never leak title/filename/values
    pat_evts = [e for e in ws_events if pat["user"]["id"] in e[0] and e[1] in ("report.analyzed", "clinical.updated")]
    assert pat_evts, ws_events
    for _uids, _evt, data in pat_evts:
        if isinstance(data, dict):
            scrubbed = {k: v for k, v in data.items() if k not in ("id", "care_circle_id", "patient_id", "uploaded_by_id", "report_date", "created_at")}
            txt = str(scrubbed)
        else:
            txt = str(data)
        for secret in ("Secret PET-CT", "Liver Metastasis", "secret_pet", "0.3", "3.8", "4.2"):
            assert secret not in txt, f"WS leaked '{secret}': {txt}"

    # Staff upload viewed by patient: ONLY "Your doctor will explain this" + download 403
    pat_reps = client.get(f"/api/care-circles/{cid}/reports", headers=p_hdr).json()
    p_staff = next(r for r in pat_reps if r["id"] == staff_rep_id)
    assert p_staff["hold_for_clinician_review"] is True
    assert p_staff["ai_plain_summary"] == "Your doctor will explain this"
    assert "Secret PET-CT" not in p_staff["title"]
    assert p_staff["biomarkers"] == []
    assert p_staff["extracted_text_preview"] == ""
    assert p_staff["doctor_questions"] == []
    assert p_staff["cancer_localization"] is None
    assert p_staff["auto_actions"] == []
    assert client.get(f"/api/reports/{staff_rep_id}/download", headers=p_hdr).status_code == 403
    assert client.get(f"/api/reports/{staff_rep_id}/download", headers=cg_hdr).status_code == 403

    # Patient's own upload: held by default, can download own file, NO app interpretation until release
    own_up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "My Outside Lab Sheet", "category": "cbc"},
        files={"file": ("my_own.txt", io.BytesIO(b"ANC: 0.4 x10^9/L\nPlatelets: 28 x10^9/L\n"), "text/plain")},
        headers=p_hdr,
    )
    assert own_up.status_code == 201, own_up.text
    own_id = own_up.json()["id"]
    assert own_up.json()["hold_for_clinician_review"] is True
    assert own_up.json()["title"] == "My Outside Lab Sheet"
    assert own_up.json()["biomarkers"] == []
    assert own_up.json()["ai_plain_summary"] == "Your doctor will explain this"
    assert own_up.json()["doctor_questions"] == []
    assert own_up.json()["extracted_text_preview"] == ""
    assert client.get(f"/api/reports/{own_id}/download", headers=p_hdr).status_code == 200
    assert client.get(f"/api/reports/{own_id}/download", headers=cg_hdr).status_code == 403

    # Zero leaks across ALL patient surfaces (summaries, timeline, share link, FHIR, AI)
    secrets = ("Secret PET-CT", "Liver Metastasis", "0.3", "3.8", "ANC: 0.4", "Platelets: 28", "Low ANC", "Low Platelets", "Elevated Creatinine")
    vs = client.get(f"/api/care-circles/{cid}/visit-summary", headers=p_hdr).text
    er = client.get(f"/api/care-circles/{cid}/er-card", headers=p_hdr).text
    tl = client.get(f"/api/care-circles/{cid}/timeline", headers=p_hdr).text
    dt = client.get(f"/api/care-circles/{cid}/digital-twin", headers=p_hdr).text
    fhir = client.get(f"/api/care-circles/{cid}/fhir-export", headers=p_hdr).text
    tok = client.post(f"/api/care-circles/{cid}/share-link", json={"ttl_hours": 24}, headers=p_hdr).json()["token"]
    qr = client.get(f"/api/share/{tok}").text
    for name, blob in [("visit-summary", vs), ("er-card", er), ("timeline", tl), ("digital-twin", dt), ("fhir", fhir), ("qr", qr)]:
        for sec in secrets:
            assert sec not in blob, f"Leaked '{sec}' in {name}: {blob[:600]}"

    async def _check_ai():
        pu = await User.get(PydanticObjectId(pat["user"]["id"]))
        assert pu is not None
        r1, _ = await tool_explain_medical_reports(pu, CircleToolArgs(care_circle_id=cid))
        r2, _ = await tool_prepare_doctor_visit_brief(pu, CircleToolArgs(care_circle_id=cid))
        r3, _ = await tool_get_symptom_trends(pu, SymptomTrendsArgs(care_circle_id=cid))
        return str(r1), str(r2), str(r3)

    for idx, blob in enumerate(client.portal.call(_check_ai)):
        for sec in secrets:
            assert sec not in blob, f"Leaked '{sec}' in AI tool #{idx}: {blob[:500]}"


def test_release_requires_assigned_clinician_and_four_nonblank_fields(client: TestClient) -> None:
    _pat, _cg, _fam, _doc, _odoc, _adm, p_hdr, cg_hdr, fam_hdr, d_hdr, od_hdr, a_hdr, cid = _setup(client, "rel4")

    up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Biopsy Pathology Sensitive", "category": "pathology"},
        files={"file": ("bx.txt", io.BytesIO(b"High-grade adenocarcinoma, PD-L1 60%.\n"), "text/plain")},
        headers=d_hdr,
    )
    assert up.status_code == 201
    rid = up.json()["id"]

    # Unauthorized callers get 403 even with empty payload (RBAC before validation)
    for label, hdr in [("patient", p_hdr), ("caregiver", cg_hdr), ("family", fam_hdr), ("admin", a_hdr), ("unassigned_doc", od_hdr)]:
        res = client.post(f"/api/reports/{rid}/release", json={}, headers=hdr)
        assert res.status_code == 403, f"{label} got {res.status_code}: {res.text}"

    # Default /review does NOT auto-release a held report
    rev = client.post(f"/api/reports/{rid}/review", json={"clinician_note": "Noted"}, headers=d_hdr)
    assert rev.status_code == 200
    assert rev.json()["hold_for_clinician_review"] is True

    # /review with explicit release_to_patient=True without 4 fields -> 400
    assert client.post(
        f"/api/reports/{rid}/review",
        json={"clinician_note": "Release now", "release_to_patient": True},
        headers=d_hdr,
    ).status_code == 400

    # Empty, legacy clinician_note-only, or whitespace-only in any of the 4 fields -> 400
    bad_payloads = [
        {},
        {"clinician_note": "Legacy note only"},
        {"what_we_found": " ", "what_it_means": "a", "what_happens_next": "b", "when_to_call": "c"},
        {"what_we_found": "a", "what_it_means": "\t\n", "what_happens_next": "b", "when_to_call": "c"},
        {"what_we_found": "a", "what_it_means": "b", "what_happens_next": "", "when_to_call": "c"},
        {"what_we_found": "a", "what_it_means": "b", "what_happens_next": "c", "when_to_call": "   "},
    ]
    for bp in bad_payloads:
        r = client.post(f"/api/reports/{rid}/release", json=bp, headers=d_hdr)
        assert r.status_code == 400, f"Expected 400 for {bp}, got {r.status_code}: {r.text}"

    # Valid 4-field release succeeds and exposes all 4 fields to patient
    valid = {
        "what_we_found": "The biopsy found lung tissue changes that need targeted treatment.",
        "what_it_means": "We have a clear plan and good options to discuss together.",
        "what_happens_next": "Come to Oncology Room 4 on Tuesday at 10 AM to start therapy.",
        "when_to_call": "Call the 24h oncology desk right away for fever 38.0C+ or breathlessness.",
    }
    ok = client.post(f"/api/reports/{rid}/release", json=valid, headers=d_hdr)
    assert ok.status_code == 200, ok.text
    p_rep = next(r for r in client.get(f"/api/care-circles/{cid}/reports", headers=p_hdr).json() if r["id"] == rid)
    assert p_rep["hold_for_clinician_review"] is False
    assert p_rep["title"] == "Biopsy Pathology Sensitive"
    assert p_rep["release_what_we_found"] == valid["what_we_found"]
    assert p_rep["release_what_it_means"] == valid["what_it_means"]
    assert p_rep["release_what_happens_next"] == valid["what_happens_next"]
    assert p_rep["release_when_to_call"] == valid["when_to_call"]
    assert client.get(f"/api/reports/{rid}/download", headers=p_hdr).status_code == 200


def test_held_urgent_report_alerts_staff_and_tells_patient_to_call_without_leaking_result(client: TestClient, monkeypatch) -> None:
    pat, _cg, _fam, doc, _odoc, _adm, p_hdr, _cg_hdr, _fam_hdr, d_hdr, _od_hdr, _a_hdr, cid = _setup(client, "urgent")

    from backend.app.services.medical import report_service as rs_mod

    ws_events: list[tuple[list[str], str, dict]] = []
    orig_bc = rs_mod.ws_manager.broadcast_to_users

    async def _cap(uids, event, data):
        ws_events.append((list(uids), event, dict(data)))
        return await orig_bc(uids, event, data)

    monkeypatch.setattr(rs_mod.ws_manager, "broadcast_to_users", _cap)

    up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Urgent Nadir CBC", "category": "cbc"},
        files={"file": ("nadir.txt", io.BytesIO(b"ANC: 0.3 x10^9/L\nPlatelet Count: 22000 /cumm\n"), "text/plain")},
        headers=d_hdr,
    )
    assert up.status_code == 201
    assert up.json()["hold_for_clinician_review"] is True

    # Staff alerted with full clinical details
    doc_alerts = client.get("/api/triage-alerts?only_open=true", headers=d_hdr).json()
    assert len(doc_alerts) == 1
    assert "0.3" in doc_alerts[0]["title"] or "0.3" in doc_alerts[0]["details"]
    doc_ws = [e for e in ws_events if doc["user"]["id"] in e[0] and e[1] == "triage.alert"]
    assert doc_ws, ws_events

    # Patient receives urgent "call your clinic" warning via BOTH WS and /api/triage-alerts, with ZERO result leaks
    pat_ws = [e for e in ws_events if pat["user"]["id"] in e[0] and e[1] == "triage.alert"]
    assert pat_ws, ws_events
    pat_alerts = client.get("/api/triage-alerts?only_open=true", headers=p_hdr).json()
    assert len(pat_alerts) == 1, pat_alerts
    for raw_blob in [str(pat_ws[0][2]), str(pat_alerts[0])]:
        blob = re.sub(r"\d{4}-\d{2}-\d{2}T[\d:.]+Z?", "<ts>", raw_blob)
        blob = re.sub(r"\b[0-9a-f]{24}\b", "<id>", blob)
        assert "call" in blob.lower(), blob
        for secret in ("0.3", "Low Platelets", "Platelet", "ANC", "Urgent Nadir CBC", "22000", "22 x10"):
            assert secret not in blob, f"Urgent patient alert leaked '{secret}': {raw_blob}"


def test_staff_pending_held_reports_list_and_ui_contracts(client: TestClient) -> None:
    _pat, _cg, _fam, _doc, _odoc, _adm, p_hdr, cg_hdr, _fam_hdr, d_hdr, od_hdr, _a_hdr, cid = _setup(client, "pend")

    up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Pending Biopsy Review", "category": "pathology"},
        files={"file": ("p.txt", io.BytesIO(b"ANC: 0.9 x10^9/L\n"), "text/plain")},
        headers=d_hdr,
    )
    assert up.status_code == 201
    rid = up.json()["id"]

    assert client.get("/api/clinician/pending-reports", headers=p_hdr).status_code == 403
    assert client.get("/api/clinician/pending-reports", headers=cg_hdr).status_code == 403
    assert client.get("/api/clinician/pending-reports", headers=od_hdr).json() == []

    pend = client.get("/api/clinician/pending-reports", headers=d_hdr).json()
    assert len(pend) == 1
    assert pend[0]["id"] == rid
    assert pend[0]["title"] == "Pending Biopsy Review"
    assert pend[0]["has_urgent_alert"] is True
    assert "hours_waiting" in pend[0]

    # Frontend contracts: pending list, 4 empty fields (no boilerplate), Vault Release button, Admin held badge
    clin_js = (ROOT / "frontend/js/clinician.js").read_text(encoding="utf-8")
    med_js = (ROOT / "frontend/js/medical.js").read_text(encoding="utf-8")
    adm_js = (ROOT / "frontend/js/admin.js").read_text(encoding="utf-8")
    assert "/api/clinician/pending-reports" in clin_js
    assert "Reviewed together during consultation — clear to read in full." not in clin_js
    for field_id in ("rel-found", "rel-means", "rel-next", "rel-call"):
        assert field_id in clin_js
    assert "report-release-btn" in med_js
    assert "Held from Patient" in adm_js
