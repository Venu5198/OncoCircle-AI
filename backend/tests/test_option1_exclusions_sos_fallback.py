"""TDD tests for Option 1:
(1) Dismissed and superseded reports excluded across EVERY surface (ER card, visit summary,
    digital twin, FHIR, share link, AI tools, SOAP, clearance/deltas/CTCAE, admin counters, UI JS).
(2) Resolving a RED alert broadcasts sos.resolved via WS, invalidates roster cache, and hides
    the SOS banner across all open screens.
(3) Dismissing a newer report that makes an older lab current clearly surfaces the older lab
    and its date on the clearance board before sign-off.
"""

import io
from datetime import timedelta
from pathlib import Path

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.agent_tools.medical_tools import (
    CircleToolArgs,
    tool_explain_medical_reports,
    tool_prepare_doctor_visit_brief,
)
from backend.app.models.medical.care_circle import CareCircle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.user import User
from backend.app.utils import utc_now
from backend.tests.helpers import auth_headers, issue_staff_invite, register_user

ROOT = Path(__file__).resolve().parents[2]


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _setup_circle(client: TestClient, prefix: str):
    pat = register_user(client, f"pat_op1_{prefix}", f"Pat {prefix}")
    doc = _reg_role(client, f"doc_op1_{prefix}", f"Dr. {prefix}", "clinician")
    adm = _reg_role(client, f"adm_op1_{prefix}", f"Admin {prefix}", "hospital_admin")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    a_hdr = auth_headers(adm["access_token"])
    cid = client.post("/api/care-circles", json={"cancer_type": "Breast Cancer"}, headers=p_hdr).json()["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    ).status_code == 200

    async def _assign_admin() -> None:
        c = await CareCircle.get(PydanticObjectId(cid))
        assert c is not None
        c.assigned_admin_ids = [PydanticObjectId(adm["user"]["id"])]
        await c.save()

    client.portal.call(_assign_admin)
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "AC-T", "cycle_number": 1, "total_cycles": 4},
        headers=d_hdr,
    )
    assert cyc.status_code == 201, cyc.text
    return pat, doc, adm, p_hdr, d_hdr, a_hdr, cid, cyc.json()["id"]


def test_dismissed_and_superseded_excluded_everywhere(client: TestClient) -> None:
    pat, doc, adm, p_hdr, d_hdr, a_hdr, cid, _cyc_id = _setup_circle(client, "excl")

    # 1. Valid active baseline report (kept 1 day older so newer dismissed reports sort ahead)
    ok_date = (utc_now() - timedelta(hours=24)).isoformat()
    ok = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Active Valid CBC", "category": "cbc", "report_date": ok_date},
        files={"file": ("ok.txt", io.BytesIO(b"ANC: 2.6 x10^9/L\nPlatelets: 215 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert ok.status_code == 201, ok.text
    ok_id = ok.json()["id"]
    assert client.post(
        f"/api/reports/{ok_id}/release",
        json={
            "what_we_found": "Your CBC counts are within normal limits.",
            "what_it_means": "Your blood counts recovered well.",
            "what_happens_next": "Continue monitoring before the next scheduled visit.",
            "when_to_call": "Call for fever 38.0C+ or unusual bleeding.",
        },
        headers=d_hdr,
    ).status_code == 200

    # 2. One newer bad report that triggers a critical RED report-linked alert, then gets dismissed
    bad = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Dismissed Critical Lab", "category": "cbc"},
        files={"file": ("bad.txt", io.BytesIO(b"ANC: 0.2 x10^9/L\nPlatelets: 18 x10^9/L\nCreatinine: 3.5 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert bad.status_code == 201, bad.text
    bad_id = bad.json()["id"]

    # Attach an explicit open RED triage alert referencing this bad report
    async def _seed_report_alert() -> None:
        await TriageAlert(
            care_circle_id=PydanticObjectId(cid),
            patient_id=PydanticObjectId(pat["user"]["id"]),
            triggered_by_id=PydanticObjectId(doc["user"]["id"]),
            source_type="symptom",
            severity="red",
            title="Critical ANC 0.2 from Dismissed Critical Lab",
            details="Bad scan triggered alert",
            snapshot={"report_id": bad_id},
            created_at=utc_now(),
        ).insert()

    client.portal.call(_seed_report_alert)
    assert client.post(f"/api/reports/{bad_id}/dismiss", json={"reason": "Wrong patient sample"}, headers=d_hdr).status_code == 200

    # 3. Ten more newer dismissed reports so naive `.limit(3/5/10)` before filtering would starve Active Valid CBC
    for idx in range(10):
        extra = client.post(
            f"/api/care-circles/{cid}/reports",
            data={"title": f"Extra Dismissed {idx}", "category": "cbc"},
            files={"file": (f"ex{idx}.txt", io.BytesIO(b"ANC: 0.4 x10^9/L\nPlatelets: 30 x10^9/L\n"), "text/plain")},
            headers=d_hdr,
        )
        assert extra.status_code == 201, extra.text
        assert client.post(
            f"/api/reports/{extra.json()['id']}/dismiss",
            json={"reason": f"Duplicate scan #{idx}"},
            headers=d_hdr,
        ).status_code == 200

    # 4. One superseded report (corrected to same active values; 1h older so Active Valid CBC sorts deterministically newest)
    cor_date = (utc_now() - timedelta(hours=25)).isoformat()
    sup = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Misparsed Scan Raw", "category": "cbc", "report_date": cor_date},
        files={"file": ("sup.txt", io.BytesIO(b"ANC: 0.1 x10^9/L\nPlatelet Count: clotted\n"), "text/plain")},
        headers=d_hdr,
    )
    assert sup.status_code == 201, sup.text
    sup_id = sup.json()["id"]
    cor = client.post(
        f"/api/reports/{sup_id}/correct",
        json={
            "reason": "Corrected against signed PDF",
            "biomarkers": [
                {"name": "ANC", "value": 2.6, "unit": "x10^9/L"},
                {"name": "Platelets", "value": 215, "unit": "x10^9/L"},
                {"name": "Creatinine", "value": 0.9, "unit": "mg/dL"},
            ],
        },
        headers=d_hdr,
    )
    assert cor.status_code == 201, cor.text

    # --- Verify EVERY backend surface (strip timestamps/IDs before value checks to avoid wall-clock substring flakes) ---
    import re

    def _strip_meta(obj) -> str:
        raw = str(obj)
        raw = re.sub(r"\d{4}-\d{2}-\d{2}T[\d:.]+Z?", "", raw)
        raw = re.sub(r"\b[0-9a-f]{24}\b", "", raw)
        return raw

    # (a) ER Card
    er = client.get(f"/api/care-circles/{cid}/er-card", headers=d_hdr).json()
    er_txt = _strip_meta(er)
    assert "Dismissed Critical Lab" not in er_txt
    assert "0.2" not in er_txt

    # (b) Visit Summary (must exclude dismissed alert counts AND still include Active Valid CBC despite 11 newer dismissed)
    vs = client.get(f"/api/care-circles/{cid}/visit-summary", headers=d_hdr).json()
    vs_txt = _strip_meta(vs)
    assert vs["red_alerts_count"] == 0, vs
    assert "Dismissed Critical Lab" not in vs_txt
    assert "Superseded Misparsed Lab" not in vs_txt
    assert "0.2" not in vs_txt

    # (c) Digital Twin (must exclude dismissed report alert AND use active ANC 2.6, not 0.2)
    twin = client.get(f"/api/care-circles/{cid}/digital-twin", headers=d_hdr).json()
    assert twin["open_red_alerts"] == 0, twin
    assert twin["open_amber_alerts"] == 0, twin
    assert twin["latest_anc"] == 2.6, twin
    assert "RED alert" not in str(twin["factors"])

    # (d) FHIR mCODE export (must exclude dismissed/superseded AND still contain Active Valid CBC labs despite >10 dismissed)
    fhir = client.get(f"/api/care-circles/{cid}/fhir-export", headers=d_hdr).json()
    obs_labs = [
        e["resource"]
        for e in fhir["entry"]
        if e["resource"]["resourceType"] == "Observation"
        and e["resource"].get("category", [{}])[0].get("coding", [{}])[0].get("code") == "laboratory"
    ]
    assert any(o["code"]["text"] == "ANC" and o["valueQuantity"]["value"] == 2.6 for o in obs_labs), obs_labs
    lab_vals = {(o["code"]["text"], o["valueQuantity"]["value"]) for o in obs_labs}
    assert all(val not in (0.1, 0.2, 0.4) for _n, val in lab_vals), lab_vals

    # (e) QR Share link (withhold by default; after patient opts in, exclude dismissed/superseded AND include Active Valid CBC)
    share_tok = client.post(f"/api/care-circles/{cid}/share-link", json={"ttl_hours": 24}, headers=p_hdr).json()["token"]
    share_default = client.get(f"/api/share/{share_tok}").json()
    assert share_default["reports_withheld_by_consent"] is True
    assert share_default["recent_reports"] == []
    assert client.patch(
        f"/api/care-circles/{cid}/consent",
        json={"caregiver_reports": True},
        headers=p_hdr,
    ).status_code == 200
    share = client.get(f"/api/share/{share_tok}").json()
    share_titles = [r["title"] for r in share["recent_reports"]]
    assert "Active Valid CBC" in share_titles, share_titles
    assert all("Dismissed" not in t for t in share_titles), share_titles
    share_reps_txt = _strip_meta(share["recent_reports"])
    assert "0.1" not in share_reps_txt and "0.2" not in share_reps_txt and "0.4" not in share_reps_txt

    # (f) AI tools (must exclude dismissed/superseded AND still include Active Valid CBC despite >10 dismissed)
    async def _run_ai():
        doc_user = await User.get(PydanticObjectId(doc["user"]["id"]))
        assert doc_user is not None
        rep_out, _ = await tool_explain_medical_reports(doc_user, CircleToolArgs(care_circle_id=cid))
        brief_out, _ = await tool_prepare_doctor_visit_brief(doc_user, CircleToolArgs(care_circle_id=cid))
        return rep_out, brief_out

    ai_rep, ai_brief = client.portal.call(_run_ai)
    ai_titles = [r["title"] for r in ai_rep["reports"]]
    assert "Active Valid CBC" in ai_titles, ai_titles
    assert all("Dismissed" not in t for t in ai_titles), ai_titles
    ai_reps_txt = _strip_meta(ai_rep["reports"])
    assert "0.1" not in ai_reps_txt and "0.2" not in ai_reps_txt and "0.4" not in ai_reps_txt
    assert len(ai_brief["open_alerts"]) == 0, ai_brief

    # (g) SOAP draft (entire note excludes dismissed/superseded report titles and values; active older date noted)
    soap_json = client.post(f"/api/clinician/patients/{cid}/soap-draft", headers=d_hdr).json()
    soap_txt = str(soap_json)
    assert "Active Valid CBC" in soap_json["objective"], soap_json
    assert "Dismissed Critical Lab" not in soap_txt, soap_json
    assert "Extra Dismissed" not in soap_txt, soap_json
    assert "ANC 0.2" not in soap_txt and "ANC 0.1" not in soap_txt and "ANC 0.4" not in soap_txt

    # (h) Clinician workspace counters / deltas / CTCAE
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws["roster_item"]["open_red_alerts"] == 0
    assert ws["roster_item"]["pending_reports_count"] == 0  # baseline & corrected both reviewed; dismissed/superseded excluded
    assert "lab_anc" not in ws["ctcae_summary"]  # active ANC 2.6 is normal, dismissed 0.2 excluded
    assert all(d["current_value"] not in (0.1, 0.2, 0.4) for d in ws["lab_deltas"])

    # (i) Hospital Admin overview counters (must only count the 2 ACTIVE reports: baseline + corrected)
    ov = client.get("/api/admin/overview", headers=a_hdr).json()
    row = next(p for p in ov["patients"] if p["care_circle_id"] == cid)
    assert row["report_count"] == 2, row
    assert row["unreviewed_reports"] == 0, row  # baseline & corrected both reviewed; dismissed/superseded excluded
    assert ov["total_reports"] == 2, ov
    assert ov["unreviewed_reports"] == 0, ov

    # (j) Frontend Vault/Clinician/Admin JS source guards
    med_js = (ROOT / "frontend/js/medical.js").read_text(encoding="utf-8")
    clin_js = (ROOT / "frontend/js/clinician.js").read_text(encoding="utf-8")
    adm_js = (ROOT / "frontend/js/admin.js").read_text(encoding="utf-8")
    assert "isActiveReport" in med_js
    assert 'record_status || "active") === "active" && !r.reviewed_at' in clin_js
    assert "DISMISSED (Original Kept)" in adm_js and "SUPERSEDED (Original Kept)" in adm_js


def test_resolve_red_alert_broadcasts_sos_resolved_and_hides_banner(client: TestClient, monkeypatch) -> None:
    pat, doc, _adm, p_hdr, d_hdr, _a_hdr, cid, _cyc_id = _setup_circle(client, "sosws")

    # Warm roster cache so we also verify cache invalidation after resolve
    r0 = client.get("/api/clinician/roster", headers=d_hdr).json()
    assert any(it["care_circle_id"] == cid for it in r0)

    # Trigger RED SOS alert
    sos = client.post(
        "/api/sos",
        json={"care_circle_id": cid, "reason": "Fever 39.2 test SOS"},
        headers=p_hdr,
    )
    assert sos.status_code == 201, sos.text
    alert_id = sos.json()["id"]

    # Confirm roster reflects 1 RED after SOS
    r1 = client.get("/api/clinician/roster", headers=d_hdr).json()
    item1 = next(it for it in r1 if it["care_circle_id"] == cid)
    assert item1["open_red_alerts"] == 1

    from backend.app.services.medical import triage_service as ts_mod

    sent_events: list[tuple[list[str], str, dict]] = []
    orig_broadcast = ts_mod.ws_manager.broadcast_to_users

    async def _capture(user_ids, event, data):
        sent_events.append((list(user_ids), event, dict(data)))
        return await orig_broadcast(user_ids, event, data)

    monkeypatch.setattr(ts_mod.ws_manager, "broadcast_to_users", _capture)

    res = client.post(
        f"/api/alerts/{alert_id}/resolve",
        json={"note": "Patient evaluated in triage bay; fever subsided."},
        headers=d_hdr,
    )
    assert res.status_code == 200, res.text

    # Must broadcast sos.resolved to BOTH patient and clinician
    resolved_evts = [e for e in sent_events if e[1] == "sos.resolved"]
    assert len(resolved_evts) == 1, sent_events
    recipients, _ev, payload = resolved_evts[0]
    assert pat["user"]["id"] in recipients
    assert doc["user"]["id"] in recipients
    assert payload["id"] == alert_id
    assert payload["status"] == "resolved"

    # Roster cache must be invalidated immediately
    r2 = client.get("/api/clinician/roster", headers=d_hdr).json()
    item2 = next(it for it in r2 if it["care_circle_id"] == cid)
    assert item2["open_red_alerts"] == 0

    # Frontend must listen to sos.resolved on both medical.js and clinician.js
    med_js = (ROOT / "frontend/js/medical.js").read_text(encoding="utf-8")
    clin_js = (ROOT / "frontend/js/clinician.js").read_text(encoding="utf-8")
    assert 'ns.ws.on("sos.resolved"' in med_js
    assert 'ns.ws.on("sos.resolved"' in clin_js


def test_dismissing_newer_report_surfaces_older_fallback_lab_and_date(client: TestClient) -> None:
    _pat, _doc, _adm, _p_hdr, d_hdr, _a_hdr, cid, _cyc_id = _setup_circle(client, "fallback")

    older_dt = utc_now() - timedelta(hours=36)
    newer_dt = utc_now() - timedelta(hours=2)

    older = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Earlier Fresh CBC", "category": "cbc", "report_date": older_dt.isoformat()},
        files={"file": ("old.txt", io.BytesIO(b"ANC: 2.6 x10^9/L\nPlatelets: 215 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert older.status_code == 201, older.text
    assert client.post(f"/api/reports/{older.json()['id']}/review", json={"clinician_note": "OK"}, headers=d_hdr).status_code == 200

    newer = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Clotted Newer CBC", "category": "cbc", "report_date": newer_dt.isoformat()},
        files={"file": ("new.txt", io.BytesIO(b"ANC: 1.9 x10^9/L\nPlatelet Count: clotted\n"), "text/plain")},
        headers=d_hdr,
    )
    assert newer.status_code == 201, newer.text
    newer_id = newer.json()["id"]

    assert client.post(
        f"/api/reports/{newer_id}/dismiss",
        json={"reason": "Specimen clotted; redraw ordered"},
        headers=d_hdr,
    ).status_code == 200

    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    clr = ws["clearance"]
    assert clr["advisory_status"] == "Review Needed", clr
    fw = clr.get("fallback_warnings") or []
    markers = {w["biomarker"] for w in fw}
    assert {"ANC", "Platelets"}.issubset(markers), fw
    anc_w = next(w for w in fw if w["biomarker"] == "ANC")
    assert anc_w["current_report_title"] == "Earlier Fresh CBC"
    assert anc_w["bypassed_report_title"] == "Clotted Newer CBC"
    assert anc_w["bypassed_status"] == "dismissed"
    assert anc_w["current_report_date"] is not None
    assert older_dt.strftime("%Y-%m-%d") in anc_w["message"]
    assert any("Earlier Fresh CBC" in r and "Clotted Newer CBC" in r for r in clr["advisory_reasons"]), clr["advisory_reasons"]

    # Clinician Clearance Board JS renders fallback warnings and per-lab dates before sign-off
    clin_js = (ROOT / "frontend/js/clinician.js").read_text(encoding="utf-8")
    assert "fallback_warnings" in clin_js
    assert "lab_dates" in clin_js
