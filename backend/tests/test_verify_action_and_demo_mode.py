"""TDD tests for:
1. 'Reviewed' must NOT mean 'verified for clearance'. Separate Verify for Clearance preview +
   confirm action showing lab values and conflicting results before confirming.
2. Demo mode (`DEMO_MODE=true`) hides chemo clearance in both APIs and UI code.
"""

import io
from pathlib import Path

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.config import get_settings
from backend.app.models.medical.audit_log import PhiAuditLog
from backend.tests.helpers import assign_admin_to_circle, auth_headers, issue_staff_invite, register_user

ROOT = Path(__file__).resolve().parents[2]


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _setup(client: TestClient, tag: str):
    pat = register_user(client, f"pat_vd_{tag}", f"Pat {tag}")
    doc = _reg_role(client, f"doc_vd_{tag}", f"Dr. {tag}", "clinician")
    odoc = _reg_role(client, f"odoc_vd_{tag}", f"Dr. Other {tag}", "clinician")
    adm = _reg_role(client, f"adm_vd_{tag}", f"Admin {tag}", "hospital_admin")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    od_hdr = auth_headers(odoc["access_token"])
    a_hdr = auth_headers(adm["access_token"])

    cid = client.post("/api/care-circles", json={"cancer_type": "Breast Cancer"}, headers=p_hdr).json()["id"]
    assign_admin_to_circle(client, cid, adm["user"]["id"])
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
    return {
        "pat": pat, "doc": doc, "odoc": odoc, "adm": adm,
        "p_hdr": p_hdr, "d_hdr": d_hdr, "od_hdr": od_hdr, "a_hdr": a_hdr,
        "cid": cid, "cyc_id": cyc.json()["id"],
    }


def test_reviewed_is_not_verified_and_separate_verify_action_shows_conflicts(client: TestClient) -> None:
    ctx = _setup(client, "sep")
    cid, cyc_id = ctx["cid"], ctx["cyc_id"]
    p_hdr, d_hdr, od_hdr, a_hdr = ctx["p_hdr"], ctx["d_hdr"], ctx["od_hdr"], ctx["a_hdr"]

    # Seed an older verified LOW staff CBC (ANC 0.6) so verifying a newer normal CBC creates a conflict!
    low_rep = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Staff Low CBC", "category": "cbc", "report_date": "2027-01-01T08:00:00Z"},
        files={"file": ("low.txt", io.BytesIO(b"ANC: 0.6 x10^9/L\nPlatelets: 60 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert low_rep.status_code == 201, low_rep.text

    # Patient uploads a newer normal CBC (unverified)
    pat_up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Patient Normal CBC", "category": "cbc", "report_date": "2027-01-01T14:00:00Z"},
        files={"file": ("norm.txt", io.BytesIO(b"ANC: 3.1 x10^9/L\nPlatelets: 220 x10^9/L\nCreatinine: 0.8 mg/dL\n"), "text/plain")},
        headers=p_hdr,
    )
    assert pat_up.status_code == 201, pat_up.text
    pat_rid = pat_up.json()["id"]

    # 1. Marking Reviewed MUST NOT set verified_at / is_verified_for_clearance!
    rev = client.post(
        f"/api/reports/{pat_rid}/review",
        json={"clinician_note": "Glanced at upload"},
        headers=d_hdr,
    )
    assert rev.status_code == 200, rev.text
    assert rev.json()["reviewed_at"] is not None
    assert rev.json()["verified_at"] is None
    assert rev.json()["is_verified_for_clearance"] is False

    # Releasing to patient ALSO must NOT verify for clearance
    rel = client.post(
        f"/api/reports/{pat_rid}/release",
        json={
            "what_we_found": "Uploaded CBC shows normal counts.",
            "what_it_means": "We still need to verify against the signed lab report.",
            "what_happens_next": "Your team will confirm before chemo.",
            "when_to_call": "Call for fever 38.0C+.",
        },
        headers=d_hdr,
    )
    assert rel.status_code == 200, rel.text
    assert rel.json()["verified_at"] is None
    assert rel.json()["is_verified_for_clearance"] is False

    # Clearance must STILL see verified low ANC 0.6 / Platelets 60 (NOT patient's reviewed normal 3.1/220!)
    clr_still_hold = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Try after review only"}, headers=d_hdr)
    assert clr_still_hold.status_code == 409, clr_still_hold.text
    assert "0.6" in clr_still_hold.text and "60" in clr_still_hold.text

    # 2. Only assigned clinician can access verification-preview or verify-for-clearance
    for hdr in (p_hdr, a_hdr, od_hdr):
        assert client.get(f"/api/reports/{pat_rid}/verification-preview", headers=hdr).status_code == 403
        assert client.post(
            f"/api/reports/{pat_rid}/verify-for-clearance",
            json={"confirm": True, "acknowledge_conflicts": True, "note": "Unauthorized try"},
            headers=hdr,
        ).status_code == 403

    # 3. Preview returns extracted values AND conflicting results from Staff Low CBC
    prev = client.get(f"/api/reports/{pat_rid}/verification-preview", headers=d_hdr)
    assert prev.status_code == 200, prev.text
    pdata = prev.json()
    assert any(b["name"] == "ANC" and b["value"] == 3.1 for b in pdata["biomarkers"]), pdata
    assert len(pdata["conflicts"]) >= 2, pdata
    assert any(c["biomarker"] == "ANC" and c["other_value"] == 0.6 for c in pdata["conflicts"]), pdata

    # 4. Submitting without confirm OR without acknowledging conflicts + note is rejected
    assert client.post(
        f"/api/reports/{pat_rid}/verify-for-clearance",
        json={"confirm": False},
        headers=d_hdr,
    ).status_code == 400
    assert client.post(
        f"/api/reports/{pat_rid}/verify-for-clearance",
        json={"confirm": True, "acknowledge_conflicts": False},
        headers=d_hdr,
    ).status_code == 409
    assert client.post(
        f"/api/reports/{pat_rid}/verify-for-clearance",
        json={"confirm": True, "acknowledge_conflicts": True, "note": " "},
        headers=d_hdr,
    ).status_code == 409

    # 5. Explicit confirmation WITH conflict acknowledgement + note succeeds and records audit
    ver = client.post(
        f"/api/reports/{pat_rid}/verify-for-clearance",
        json={"confirm": True, "acknowledge_conflicts": True, "note": "Confirmed signed repeat hospital lab PDF matches 3.1/220"},
        headers=d_hdr,
    )
    assert ver.status_code == 200, ver.text
    vdata = ver.json()
    assert vdata["verified_by_id"] == ctx["doc"]["user"]["id"]
    assert vdata["verified_by_name"] == ctx["doc"]["user"]["display_name"]
    assert vdata["verified_at"] is not None
    assert vdata["is_verified_for_clearance"] is True

    async def _fetch_audit():
        return await PhiAuditLog.find(
            PhiAuditLog.care_circle_id == PydanticObjectId(cid),
            PhiAuditLog.action == "verify_report_for_clearance",
        ).to_list()

    auds = client.portal.call(_fetch_audit)
    assert len(auds) == 1
    assert auds[0].actor_id == PydanticObjectId(ctx["doc"]["user"]["id"])

    # UI includes separate Verify for Clearance flow
    clin_js = (ROOT / "frontend/js/clinician.js").read_text(encoding="utf-8")
    med_js = (ROOT / "frontend/js/medical.js").read_text(encoding="utf-8")
    assert "openVerifyClearanceModal" in clin_js and "verify-for-clearance" in clin_js
    assert "Verify for Clearance" in med_js


def test_demo_mode_hides_chemo_clearance_in_apis_and_screens(client: TestClient, monkeypatch) -> None:
    ctx = _setup(client, "demo")
    cid, cyc_id = ctx["cid"], ctx["cyc_id"]
    d_hdr = ctx["d_hdr"]

    rep = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Demo CBC", "category": "cbc"},
        files={"file": ("d.txt", io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelets: 200 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert rep.status_code == 201
    rid = rep.json()["id"]

    monkeypatch.setenv("DEMO_MODE", "true")
    get_settings.cache_clear()
    from backend.app.api.auth import _portal_info_payload

    _portal_info_payload.cache_clear()
    try:
        info = client.get("/api/auth/portal-info").json()
        assert info["demo_mode"] is True

        # Clearance mutation & verification endpoints blocked in demo mode
        assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Demo"}, headers=d_hdr).status_code == 403
        assert client.post(f"/api/clinician/cycles/{cyc_id}/defer", json={"reason": "Demo"}, headers=d_hdr).status_code == 403
        assert client.get(f"/api/reports/{rid}/verification-preview", headers=d_hdr).status_code == 403
        assert client.post(f"/api/reports/{rid}/verify-for-clearance", json={"confirm": True}, headers=d_hdr).status_code == 403

        # Workspace, cycles, calendar & SOAP omit clearance data in demo mode
        ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
        assert ws["clearance"] is None

        cycs = client.get(f"/api/care-circles/{cid}/cycles", headers=d_hdr).json()
        assert all(c["clearance_status"] is None for c in cycs), cycs

        sched = client.get("/api/clinician/calendar", headers=d_hdr).json()
        assert all(s["clearance_status"] is None for s in sched), sched

        soap = client.post(f"/api/clinician/patients/{cid}/soap-draft", headers=d_hdr).json()
        assert "Clearance status" not in soap["assessment"], soap

        # Frontend checks demoMode flag before rendering clearance board, verify buttons, or calendar clearance badges
        clin_js = (ROOT / "frontend/js/clinician.js").read_text(encoding="utf-8")
        med_js = (ROOT / "frontend/js/medical.js").read_text(encoding="utf-8")
        cal_js = (ROOT / "frontend/js/calendar.js").read_text(encoding="utf-8")
        assert "isDemoMode" in clin_js and "Demo mode" in clin_js
        assert "isDemoMode" in med_js and "demo_mode" in med_js
        assert "isDemoMode" in cal_js
    finally:
        monkeypatch.delenv("DEMO_MODE", raising=False)
        get_settings.cache_clear()
        _portal_info_payload.cache_clear()
