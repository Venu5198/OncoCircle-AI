"""TDD tests for: (1) RED alert resolve restricted to assigned clinicians with required note & audit record,
(2) resolving alert never removes separate fever/symptom/lab holds,
(3) clearance hold time windows documented as PENDING ONCOLOGIST APPROVAL (values unchanged),
(4) Case 3 Correct & Dismiss UI buttons present, original kept, and no auto-clearance."""

import io
from datetime import timedelta
from pathlib import Path

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.models.medical.audit_log import PhiAuditLog
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.utils import utc_now
from backend.tests.helpers import auth_headers, issue_staff_invite, register_user


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _setup_circle(client: TestClient, prefix: str):
    pat = register_user(client, f"pat_ar_{prefix}", f"Pat {prefix}")
    cg = _reg_role(client, f"cg_ar_{prefix}", f"CG {prefix}", "caregiver")
    doc = _reg_role(client, f"doc_ar_{prefix}", f"Dr. {prefix}", "clinician")
    odoc = _reg_role(client, f"odoc_ar_{prefix}", f"Dr. Other {prefix}", "clinician")
    p_hdr = auth_headers(pat["access_token"])
    cg_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    od_hdr = auth_headers(odoc["access_token"])
    cid = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=p_hdr).json()["id"]
    for uid, role in ((cg["user"]["id"], "caregiver"), (doc["user"]["id"], "clinician")):
        assert client.post(
            f"/api/care-circles/{cid}/members",
            json={"user_id": uid, "circle_role": role},
            headers=p_hdr,
        ).status_code == 200
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "FOLFOX-6", "cycle_number": 1, "total_cycles": 6},
        headers=d_hdr,
    )
    assert cyc.status_code == 201, cyc.text
    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Fresh Baseline", "category": "cbc", "report_date": (utc_now() - timedelta(hours=2)).isoformat()},
        files={"file": ("ok.txt", io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelet Count: 220000 /cumm\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    ).status_code == 201
    return pat, cg, doc, p_hdr, cg_hdr, d_hdr, od_hdr, cid, cyc.json()["id"]


def test_only_assigned_clinician_can_resolve_red_alert_with_note_and_audit(client: TestClient) -> None:
    _pat, _cg, doc, p_hdr, cg_hdr, d_hdr, od_hdr, cid, _cyc_id = _setup_circle(client, "rbac")

    sos = client.post("/api/sos", json={"care_circle_id": cid, "reason": "Acute chest pain"}, headers=p_hdr)
    assert sos.status_code == 201, sos.text
    alert_id = sos.json()["id"]

    # Patient, caregiver, and unassigned clinician MUST get 403
    for hdr in (p_hdr, cg_hdr, od_hdr):
        r = client.post(f"/api/alerts/{alert_id}/resolve", json={"note": "Attempted resolve"}, headers=hdr)
        assert r.status_code == 403, f"Expected 403 resolving RED alert, got {r.status_code}: {r.text}"

    # Assigned clinician with missing/empty/too-short note MUST be rejected
    for bad_body in ({}, {"note": ""}, {"note": "   "}, {"note": "ok"}):
        rb = client.post(f"/api/alerts/{alert_id}/resolve", json=bad_body, headers=d_hdr)
        assert rb.status_code in (400, 422), f"Expected 400/422 for {bad_body}, got {rb.status_code}: {rb.text}"

    # Assigned clinician with valid note succeeds, records resolved_by_name + PhiAuditLog
    note = "Evaluated bedside; ECG normal and oncologist reviewed"
    ok = client.post(f"/api/alerts/{alert_id}/resolve", json={"note": note}, headers=d_hdr)
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["status"] == "resolved"
    assert body["resolved_by"] == doc["user"]["id"]
    assert body["resolved_by_name"] == doc["user"]["display_name"]
    assert body["resolution_note"] == note
    assert body["resolved_at"] is not None

    async def _fetch_audit():
        return await PhiAuditLog.find(
            PhiAuditLog.care_circle_id == PydanticObjectId(cid),
            PhiAuditLog.action == "resolve_triage_alert",
        ).to_list()

    audits = client.portal.call(_fetch_audit)
    assert len(audits) == 1
    assert audits[0].resource_id == alert_id
    assert audits[0].reason == note


def test_resolving_red_alert_never_removes_separate_holds(client: TestClient) -> None:
    # A. Fever >= 38.0°C within 48h
    _p, _cg, _d, p_hdr, _cg_hdr, d_hdr, _od, cid, cyc_id = _setup_circle(client, "holdfev")
    assert client.post("/api/symptoms", json={"care_circle_id": cid, "temperature_c": 38.6, "pain_score": 1}, headers=p_hdr).status_code == 201
    for al in client.get("/api/triage-alerts?only_open=true", headers=d_hdr).json():
        assert client.post(f"/api/alerts/{al['id']}/resolve", json={"note": "Antipyretic given and monitored"}, headers=d_hdr).status_code == 200
    r_fev = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr)
    assert r_fev.status_code == 409 and "fever" in r_fev.json()["detail"].lower()

    # B. Grade 3+ symptom within 48h (no fever)
    _p2, _cg2, _d2, p_hdr2, _cg_hdr2, d_hdr2, _od2, cid2, cyc_id2 = _setup_circle(client, "holdg3")
    assert client.post("/api/symptoms", json={"care_circle_id": cid2, "temperature_c": 36.8, "pain_score": 1, "stools_per_day": 8}, headers=p_hdr2).status_code == 201
    for al in client.get("/api/triage-alerts?only_open=true", headers=d_hdr2).json():
        assert client.post(f"/api/alerts/{al['id']}/resolve", json={"note": "Fluids started for diarrhea"}, headers=d_hdr2).status_code == 200
    r_g3 = client.post(f"/api/clinician/cycles/{cyc_id2}/clear", json={}, headers=d_hdr2)
    assert r_g3.status_code == 409 and "ctcae" in r_g3.json()["detail"].lower()

    # C. Critical low platelets lab (20k /cumm) alongside resolved RED SOS alert
    _p3, _cg3, _d3, p_hdr3, _cg_hdr3, d_hdr3, _od3, cid3, cyc_id3 = _setup_circle(client, "holdlab")
    assert client.post(
        f"/api/care-circles/{cid3}/reports",
        data={"title": "Low Platelets", "category": "cbc"},
        files={"file": ("lp.txt", io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelet Count: 20000 /cumm\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr3,
    ).status_code == 201
    sos3 = client.post("/api/sos", json={"care_circle_id": cid3, "reason": "Nosebleed check"}, headers=p_hdr3).json()
    assert client.post(f"/api/alerts/{sos3['id']}/resolve", json={"note": "Bleeding stopped, hematology paged"}, headers=d_hdr3).status_code == 200
    r_lab = client.post(f"/api/clinician/cycles/{cyc_id3}/clear", json={}, headers=d_hdr3)
    assert r_lab.status_code == 409 and "platelet" in r_lab.json()["detail"].lower()


def test_time_windows_documented_pending_approval_and_case3_never_auto_clears(client: TestClient) -> None:
    doc_src = Path("docs/F5_CLINICAL_THRESHOLDS_DRAFT.md").read_text(encoding="utf-8")
    assert "48 hours" in doc_src or "48h" in doc_src
    assert "72 hours" in doc_src or "72h" in doc_src
    assert "Grade 3" in doc_src or "grade 3" in doc_src.lower()
    assert "PENDING ONCOLOGIST APPROVAL" in doc_src

    clin_js = Path("frontend/js/clinician.js").read_text(encoding="utf-8")
    med_js = Path("frontend/js/medical.js").read_text(encoding="utf-8")
    assert "clin-correct-rep" in clin_js and "clin-dismiss-rep" in clin_js
    assert "report-correct-btn" in med_js and "report-dismiss-btn" in med_js

    # Dismissing a bad report must NOT auto-clear the cycle even when baseline is fresh & valid
    _p, _cg, _d, _p_hdr, _cg_hdr, d_hdr, _od, cid, cyc_id = _setup_circle(client, "noautoclr")
    bad = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Bad Clotted CBC", "category": "cbc"},
        files={"file": ("bad.txt", io.BytesIO(b"Platelet Count: clotted\n"), "text/plain")},
        headers=d_hdr,
    )
    assert bad.status_code == 201
    dis = client.post(
        f"/api/reports/{bad.json()['id']}/dismiss",
        json={"reason": "Wrong specimen clotted — repeat pending"},
        headers=d_hdr,
    )
    assert dis.status_code == 200
    async def _db_cyc_status() -> str:
        c = await TreatmentCycle.get(PydanticObjectId(cyc_id))
        assert c is not None
        return c.clearance_status
    assert client.portal.call(_db_cyc_status) == "pending"
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws["clearance"]["clearance_status"] == "pending"
