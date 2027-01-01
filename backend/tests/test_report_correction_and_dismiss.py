"""TDD tests for Req 3: assigned clinician report correction/dismissal with reason, audit record, and preserved original."""

import io
from datetime import timedelta

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.agent_tools.medical_tools import CircleToolArgs, tool_explain_medical_reports
from backend.app.models.medical.audit_log import PhiAuditLog
from backend.app.models.user import User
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
    pat = register_user(client, f"pat_rc_{prefix}", f"Pat {prefix}")
    doc = _reg_role(client, f"doc_rc_{prefix}", f"Dr. {prefix}", "clinician")
    other_doc = _reg_role(client, f"odoc_rc_{prefix}", f"Dr. Other {prefix}", "clinician")
    adm = _reg_role(client, f"adm_rc_{prefix}", f"Admin {prefix}", "hospital_admin")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    od_hdr = auth_headers(other_doc["access_token"])
    a_hdr = auth_headers(adm["access_token"])
    cid = client.post("/api/care-circles", json={"cancer_type": "Breast Cancer"}, headers=p_hdr).json()["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    ).status_code == 200
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "AC-T", "cycle_number": 1, "total_cycles": 4},
        headers=d_hdr,
    )
    assert cyc.status_code == 201, cyc.text
    return pat, doc, p_hdr, d_hdr, od_hdr, a_hdr, cid, cyc.json()["id"]


def test_only_assigned_clinician_can_correct_or_dismiss_and_reason_required(client: TestClient) -> None:
    _pat, _doc, p_hdr, d_hdr, od_hdr, a_hdr, cid, _cyc_id = _setup_circle(client, "auth")
    up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Bad CBC", "category": "cbc"},
        files={"file": ("bad.txt", io.BytesIO(b"ANC: 2.0\nPlatelets: 180 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert up.status_code == 201
    rid = up.json()["id"]

    dismiss_body = {"reason": "Wrong patient uploaded"}
    correct_body = {
        "reason": "Verified unit against PDF",
        "biomarkers": [{"name": "ANC", "value": 2.0, "unit": "x10^9/L"}],
    }
    for hdr in (p_hdr, od_hdr, a_hdr):
        assert client.post(f"/api/reports/{rid}/dismiss", json=dismiss_body, headers=hdr).status_code == 403
        assert client.post(f"/api/reports/{rid}/correct", json=correct_body, headers=hdr).status_code == 403

    assert client.post(f"/api/reports/{rid}/dismiss", json={"reason": "   "}, headers=d_hdr).status_code in (400, 422)
    assert client.post(
        f"/api/reports/{rid}/correct",
        json={"reason": "  ", "biomarkers": [{"name": "ANC", "value": 2.0, "unit": "x10^9/L"}]},
        headers=d_hdr,
    ).status_code in (400, 422)


def test_dismiss_bad_report_keeps_original_records_audit_and_excludes_from_downstream(client: TestClient) -> None:
    _pat, doc, p_hdr, d_hdr, _od_hdr, _a_hdr, cid, cyc_id = _setup_circle(client, "dismiss")

    # Good fresh baseline
    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Valid Fresh Baseline", "category": "cbc"},
        files={"file": ("ok.txt", io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelets: 220 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    ).status_code == 201

    # Bad duplicate/corrupt report blocks clearance until dismissed
    bad = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Corrupt Scan CBC", "category": "cbc"},
        files={"file": ("corrupt.txt", io.BytesIO(b"Platelet Count: clotted\nANC: 0.2 x10^9/L\n"), "text/plain")},
        headers=d_hdr,
    )
    assert bad.status_code == 201
    bad_id = bad.json()["id"]
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr).status_code == 409

    reason = "Uploaded wrong patient PDF — confirmed with lab"
    dis = client.post(f"/api/reports/{bad_id}/dismiss", json={"reason": reason}, headers=d_hdr)
    assert dis.status_code == 200, dis.text
    d_body = dis.json()
    assert d_body["record_status"] == "dismissed"
    assert d_body["dismiss_reason"] == reason
    assert d_body["dismissed_by_name"] == doc["user"]["display_name"]
    assert d_body["dismissed_at"] is not None

    # Original record + encrypted file still preserved and downloadable
    reps = client.get(f"/api/care-circles/{cid}/reports", headers=d_hdr).json()
    orig = next(r for r in reps if r["id"] == bad_id)
    assert orig["record_status"] == "dismissed"
    assert client.get(f"/api/reports/{bad_id}/download", headers=d_hdr).status_code == 200
    assert client.delete(f"/api/reports/{bad_id}", headers=d_hdr).status_code == 409
    assert client.post(f"/api/reports/{bad_id}/dismiss", json={"reason": "Again"}, headers=d_hdr).status_code == 409

    # Audit log recorded with reason
    async def _fetch_audit():
        return await PhiAuditLog.find(
            PhiAuditLog.care_circle_id == PydanticObjectId(cid),
            PhiAuditLog.action == "dismiss_report",
        ).to_list()

    audits = client.portal.call(_fetch_audit)
    assert len(audits) == 1
    assert audits[0].resource_id == bad_id
    assert audits[0].reason == reason

    # Downstream surfaces exclude the dismissed report & clearance now works from valid baseline
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Baseline valid"}, headers=d_hdr).status_code == 200
    soap = client.post(f"/api/clinician/patients/{cid}/soap-draft", headers=d_hdr).text
    assert "Corrupt Scan CBC" not in soap
    assert "0.2" not in soap
    fhir_json = client.get(f"/api/care-circles/{cid}/fhir-export", headers=d_hdr).json()
    fhir_labs = [
        e["resource"]
        for e in fhir_json.get("entry", [])
        if e["resource"].get("resourceType") == "Observation"
        and e["resource"].get("category", [{}])[0].get("coding", [{}])[0].get("code") == "laboratory"
    ]
    assert all(o.get("valueQuantity", {}).get("value") != 0.2 for o in fhir_labs), fhir_labs
    assert any(o.get("code", {}).get("text") == "ANC" and o.get("valueQuantity", {}).get("value") == 2.5 for o in fhir_labs), fhir_labs
    share = client.post(f"/api/care-circles/{cid}/share-link", json={"ttl_hours": 24}, headers=p_hdr).json()
    assert "Corrupt Scan CBC" not in client.get(f"/api/share/{share['token']}").text

    async def _ai_check() -> str:
        doc_user = await User.get(PydanticObjectId(doc["user"]["id"]))
        assert doc_user is not None
        out, _ = await tool_explain_medical_reports(doc_user, CircleToolArgs(care_circle_id=cid))
        return str(out)

    ai_txt = client.portal.call(_ai_check)
    assert "Corrupt Scan CBC" not in ai_txt


def test_correct_bad_report_creates_linked_version_preserves_original_and_rechecks_age(client: TestClient) -> None:
    _pat, doc, _p_hdr, d_hdr, _od_hdr, _a_hdr, cid, cyc_id = _setup_circle(client, "correct")
    five_days_ago = (utc_now() - timedelta(days=5)).isoformat()

    up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Misparsed Old CBC", "category": "cbc", "report_date": five_days_ago},
        files={"file": ("mis.txt", io.BytesIO(b"ANC: 900\nPlatelet Count: 200000 /cumm\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert up.status_code == 201
    orig_id = up.json()["id"]
    assert up.json()["needs_parsing_review"] is True

    # Reject unknown unit on correction
    bad_unit = client.post(
        f"/api/reports/{orig_id}/correct",
        json={"reason": "Bad unit test", "biomarkers": [{"name": "ANC", "value": 900, "unit": "mystery_u"}]},
        headers=d_hdr,
    )
    assert bad_unit.status_code in (400, 422)

    reason = "Verified ANC unit is cells/uL on scanned PDF"
    cor = client.post(
        f"/api/reports/{orig_id}/correct",
        json={
            "reason": reason,
            "biomarkers": [{"name": "ANC", "value": 900, "unit": "cells/uL"}],
        },
        headers=d_hdr,
    )
    assert cor.status_code == 201, cor.text
    c_body = cor.json()
    new_id = c_body["id"]
    assert new_id != orig_id
    assert c_body["record_status"] == "active"
    assert c_body["supersedes_report_id"] == orig_id
    assert c_body["needs_parsing_review"] is False
    assert c_body["correction_reason"] == reason
    # Canonical conversion + server-computed flag (ANC 0.9 -> low)
    anc = next(b for b in c_body["biomarkers"] if b["name"] == "ANC")
    assert anc["value"] == 0.9
    assert anc["unit"] == "x10^9/L"
    assert anc["flag"] == "low"
    # Merged untouched valid markers preserved
    names = {b["name"] for b in c_body["biomarkers"]}
    assert {"ANC", "Platelets", "Creatinine"}.issubset(names)

    # Original report stays intact, marked superseded, still downloadable, cannot be deleted or re-corrected
    reps = client.get(f"/api/care-circles/{cid}/reports", headers=d_hdr).json()
    orig = next(r for r in reps if r["id"] == orig_id)
    assert orig["record_status"] == "superseded"
    assert orig["superseded_by_report_id"] == new_id
    assert orig["needs_parsing_review"] is True
    assert client.get(f"/api/reports/{orig_id}/download", headers=d_hdr).status_code == 200
    assert client.get(f"/api/reports/{new_id}/download", headers=d_hdr).status_code == 200
    assert client.delete(f"/api/reports/{orig_id}", headers=d_hdr).status_code == 409
    assert client.post(
        f"/api/reports/{orig_id}/correct",
        json={"reason": "Second try", "biomarkers": [{"name": "ANC", "value": 1.5, "unit": "x10^9/L"}]},
        headers=d_hdr,
    ).status_code == 409

    # Original 5-day-old report_date preserved so stale clearance still blocks!
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr).status_code == 409

    # Audit log recorded with reason + link IDs
    async def _fetch_audit():
        return await PhiAuditLog.find(
            PhiAuditLog.care_circle_id == PydanticObjectId(cid),
            PhiAuditLog.action == "correct_report",
        ).to_list()

    audits = client.portal.call(_fetch_audit)
    assert len(audits) == 1
    assert audits[0].resource_id == orig_id
    assert audits[0].reason == reason
    assert audits[0].details and audits[0].details.get("corrected_report_id") == new_id


def test_correct_partial_leaves_other_unverified_markers_needs_review(client: TestClient) -> None:
    _pat, _doc, _p_hdr, d_hdr, _od_hdr, _a_hdr, cid, cyc_id = _setup_circle(client, "partialcor")
    up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Two Bad Units CBC", "category": "cbc"},
        files={"file": ("two.txt", io.BytesIO(b"ANC: 2.2\nPlatelet Count: 180\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert up.status_code == 201
    orig_id = up.json()["id"]

    # Correct ONLY ANC — Platelets is still missing unit so corrected version must stay needs_parsing_review=True
    cor = client.post(
        f"/api/reports/{orig_id}/correct",
        json={"reason": "Verified ANC only", "biomarkers": [{"name": "ANC", "value": 2.2, "unit": "x10^9/L"}]},
        headers=d_hdr,
    )
    assert cor.status_code == 201, cor.text
    assert cor.json()["needs_parsing_review"] is True
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr).status_code == 409
