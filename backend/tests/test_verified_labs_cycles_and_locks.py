"""TDD tests for:
1. Only lab results uploaded or verified by an assigned clinician can satisfy clearance.
   Unverified patient/caregiver/admin results may ADD holds/warnings, never remove one.
   Record verified_by_id, verified_by_name, verified_at.
2. A newer unverified normal result must NOT silently replace a staff/verified low result
   in clearance, lab trends, Digital Twin, SOAP draft, or AI answers.
3. Only assigned clinicians can create or change treatment cycles (403 for patient/caregiver/admin/unassigned).
4. Patients cannot delete pain pins linked to an alert or remove their only clinician while a RED alert
   is open; both provide a request endpoint recorded in PhiAuditLog.
"""

import io

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.agent_tools.medical_tools import (
    CircleToolArgs,
    tool_explain_medical_reports,
    tool_prepare_doctor_visit_brief,
)
from backend.app.models.medical.audit_log import PhiAuditLog
from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.user import User
from backend.tests.helpers import assign_admin_to_circle, auth_headers, issue_staff_invite, register_user


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _setup(client: TestClient, tag: str):
    pat = register_user(client, f"pat_vlc_{tag}", f"Pat {tag}")
    cg = _reg_role(client, f"cg_vlc_{tag}", f"CG {tag}", "caregiver")
    doc = _reg_role(client, f"doc_vlc_{tag}", f"Dr. {tag}", "clinician")
    odoc = _reg_role(client, f"odoc_vlc_{tag}", f"Dr. Other {tag}", "clinician")
    adm = _reg_role(client, f"adm_vlc_{tag}", f"Admin {tag}", "hospital_admin")

    p_hdr = auth_headers(pat["access_token"])
    cg_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    od_hdr = auth_headers(odoc["access_token"])
    a_hdr = auth_headers(adm["access_token"])

    cid = client.post("/api/care-circles", json={"cancer_type": "Colon Cancer"}, headers=p_hdr).json()["id"]
    assign_admin_to_circle(client, cid, adm["user"]["id"])
    assert client.post(f"/api/care-circles/{cid}/members", json={"user_id": doc["user"]["id"], "circle_role": "clinician"}, headers=p_hdr).status_code == 200
    assert client.post(f"/api/care-circles/{cid}/members", json={"user_id": cg["user"]["id"], "circle_role": "caregiver"}, headers=p_hdr).status_code == 200
    assert client.patch(f"/api/care-circles/{cid}/consent", json={"caregiver_reports": True, "caregiver_symptoms": True}, headers=p_hdr).status_code == 200
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "FOLFOX", "cycle_number": 1, "total_cycles": 6},
        headers=d_hdr,
    )
    assert cyc.status_code == 201, cyc.text
    return {
        "pat": pat, "cg": cg, "doc": doc, "odoc": odoc, "adm": adm,
        "p_hdr": p_hdr, "cg_hdr": cg_hdr, "d_hdr": d_hdr, "od_hdr": od_hdr, "a_hdr": a_hdr,
        "cid": cid, "cyc_id": cyc.json()["id"],
    }


def test_only_clinician_verified_labs_satisfy_clearance_and_record_verifier(client: TestClient) -> None:
    ctx = _setup(client, "ver")
    cid, cyc_id = ctx["cid"], ctx["cyc_id"]
    p_hdr, cg_hdr, d_hdr = ctx["p_hdr"], ctx["cg_hdr"], ctx["d_hdr"]

    # 1. Patient uploads normal CBC (unverified) -> CANNOT satisfy clearance
    pat_norm = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Patient Normal CBC", "category": "cbc"},
        files={"file": ("p_norm.txt", io.BytesIO(b"ANC: 2.8 x10^9/L\nPlatelets: 220 x10^9/L\nCreatinine: 0.8 mg/dL\n"), "text/plain")},
        headers=p_hdr,
    )
    assert pat_norm.status_code == 201, pat_norm.text
    pat_norm_id = pat_norm.json()["id"]

    clr1 = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Try unverified"}, headers=d_hdr)
    assert clr1.status_code == 409, clr1.text
    assert "verif" in clr1.text.lower() or "missing" in clr1.text.lower()

    # 2. Marking reviewed alone must NOT verify for clearance; explicit verify-for-clearance records verifier
    rev_only = client.post(
        f"/api/reports/{pat_norm_id}/review",
        json={"clinician_note": "Glanced at upload"},
        headers=d_hdr,
    )
    assert rev_only.status_code == 200, rev_only.text
    assert rev_only.json()["verified_by_id"] is None
    assert rev_only.json()["is_verified_for_clearance"] is False

    ver = client.post(
        f"/api/reports/{pat_norm_id}/verify-for-clearance",
        json={"confirm": True, "acknowledge_conflicts": False, "note": "Checked original signed hospital PDF"},
        headers=d_hdr,
    )
    assert ver.status_code == 200, ver.text
    rv = ver.json()
    assert rv["verified_by_id"] == ctx["doc"]["user"]["id"]
    assert rv["verified_by_name"] == ctx["doc"]["user"]["display_name"]
    assert rv["verified_at"] is not None

    # 3. Caregiver uploads newer UNVERIFIED low Platelets -> MUST ADD hold and block clearance!
    cg_low = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Caregiver Low Platelet Photo", "category": "cbc"},
        files={"file": ("cg_low.txt", io.BytesIO(b"Platelet Count: 25000 /cumm\n"), "text/plain")},
        headers=cg_hdr,
    )
    assert cg_low.status_code == 201, cg_low.text
    clr2 = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Try with cg low"}, headers=d_hdr)
    assert clr2.status_code == 409, clr2.text
    assert "25" in clr2.text and "unverified" in clr2.text.lower()

    # Dismissing the bad caregiver upload allows clearing using the verified normal CBC
    assert client.post(f"/api/reports/{cg_low.json()['id']}/dismiss", json={"reason": "Wrong patient photo"}, headers=d_hdr).status_code == 200
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Verified normal CBC"}, headers=d_hdr).status_code == 200


def test_newer_unverified_normal_never_replaces_verified_low_in_clearance_trends_soap_twin_or_ai(client: TestClient) -> None:
    ctx = _setup(client, "rep")
    cid, cyc_id = ctx["cid"], ctx["cyc_id"]
    p_hdr, d_hdr = ctx["p_hdr"], ctx["d_hdr"]

    # Staff/clinician uploads verified LOW ANC (0.6) & Platelets (60)
    low_dt = "2027-01-01T08:00:00Z"
    staff_low = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Verified Low Marrow CBC", "category": "cbc", "report_date": low_dt},
        files={"file": ("low.txt", io.BytesIO(b"ANC: 0.6 x10^9/L\nPlatelets: 60 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert staff_low.status_code == 201, staff_low.text
    assert staff_low.json()["verified_at"] is not None

    # Patient uploads NEWER unverified NORMAL values (3.8 ANC, 240 Platelets)
    newer_dt = "2027-01-01T14:00:00Z"
    pat_hi = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Unverified Newer Normal CBC", "category": "cbc", "report_date": newer_dt},
        files={"file": ("norm.txt", io.BytesIO(b"ANC: 3.8 x10^9/L\nPlatelets: 240 x10^9/L\nCreatinine: 0.8 mg/dL\n"), "text/plain")},
        headers=p_hdr,
    )
    assert pat_hi.status_code == 201, pat_hi.text

    # Add 2 more newer unverified normal uploads to verify AI tool limit(3) never starves verified low report
    for idx in range(2):
        client.post(
            f"/api/care-circles/{cid}/reports",
            data={"title": f"Extra Unverified Normal {idx}", "category": "cbc", "report_date": f"2027-01-01T15:0{idx}:00Z"},
            files={"file": (f"ex{idx}.txt", io.BytesIO(b"ANC: 4.0 x10^9/L\nPlatelets: 250 x10^9/L\n"), "text/plain")},
            headers=p_hdr,
        )

    # Clearance MUST still see verified low ANC 0.6 & Platelets 60 (NOT replaced by 3.8/240/4.0!)
    clr = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Try bypass"}, headers=d_hdr)
    assert clr.status_code == 409, clr.text
    assert "0.6" in clr.text and "60" in clr.text

    # Digital Twin latest_anc MUST stay 0.6 (NOT 3.8 or 4.0)
    twin = client.get(f"/api/care-circles/{cid}/digital-twin", headers=d_hdr).json()
    assert twin["latest_anc"] == 0.6, twin

    # SOAP Draft objective MUST report Verified Low Marrow CBC (0.6) and NOT silently replace it with 3.8/4.0
    soap = client.post(f"/api/clinician/patients/{cid}/soap-draft", headers=d_hdr).json()
    assert "0.6" in soap["objective"], soap
    assert "Verified Low Marrow CBC" in soap["objective"], soap

    # Clinician Workspace lab_deltas must NOT treat unverified normal as replacing verified low silently
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws["clearance"]["anc_value"] == 0.6, ws["clearance"]
    assert ws["clearance"]["platelets_value"] == 60.0, ws["clearance"]
    assert any("unverified" in d["message"].lower() for d in ws["lab_deltas"]), ws["lab_deltas"]

    # AI answers for clinician must still include Verified Low Marrow CBC (0.6) and flag unverified normal
    async def _check_ai():
        du = await User.get(PydanticObjectId(ctx["doc"]["user"]["id"]))
        assert du is not None
        rep_out, _ = await tool_explain_medical_reports(du, CircleToolArgs(care_circle_id=cid))
        brief_out, _ = await tool_prepare_doctor_visit_brief(du, CircleToolArgs(care_circle_id=cid))
        return rep_out, brief_out

    ai_rep, ai_brief = client.portal.call(_check_ai)
    titles = [r["title"] for r in ai_rep["reports"]]
    assert "Verified Low Marrow CBC" in titles, ai_rep
    assert ai_rep.get("unverified_notice"), ai_rep
    assert "Verified Low Marrow CBC" in str(ai_brief)


def test_only_assigned_clinician_can_create_or_change_cycles(client: TestClient) -> None:
    ctx = _setup(client, "cyc")
    cid, cyc_id = ctx["cid"], ctx["cyc_id"]
    p_hdr, cg_hdr, od_hdr, a_hdr, d_hdr = ctx["p_hdr"], ctx["cg_hdr"], ctx["od_hdr"], ctx["a_hdr"], ctx["d_hdr"]

    cyc_payload = {"modality": "chemotherapy", "regimen_name": "FOLFOX", "cycle_number": 2, "total_cycles": 6}
    for hdr in (p_hdr, cg_hdr, od_hdr, a_hdr):
        assert client.post(f"/api/care-circles/{cid}/cycles", json=cyc_payload, headers=hdr).status_code == 403
        assert client.patch(f"/api/cycles/{cyc_id}", json={"status": "paused"}, headers=hdr).status_code == 403

    # Assigned clinician CAN create and update
    c2 = client.post(f"/api/care-circles/{cid}/cycles", json=cyc_payload, headers=d_hdr)
    assert c2.status_code == 201, c2.text
    assert client.patch(f"/api/cycles/{cyc_id}", json={"notes": "Updated by MD"}, headers=d_hdr).status_code == 200


def test_alert_linked_pain_pin_and_only_clinician_red_alert_locks_with_request_endpoints(client: TestClient) -> None:
    ctx = _setup(client, "lck")
    cid = ctx["cid"]
    p_hdr, cg_hdr, d_hdr, a_hdr = ctx["p_hdr"], ctx["cg_hdr"], ctx["d_hdr"], ctx["a_hdr"]

    # High-severity pain pin creates an alert linked via source_id=pin.id
    pin = client.post(
        f"/api/care-circles/{cid}/pain-pins",
        json={"mesh_zone": "chest", "mesh_label": "Chest", "coordinates": {"x": 0.0, "y": 1.2, "z": 0.1}, "severity": 9, "sensation": "sharp"},
        headers=p_hdr,
    )
    assert pin.status_code == 201, pin.text
    pin_id = pin.json()["id"]

    # Patient CANNOT delete alert-linked pain pin (409), MUST use request-removal
    assert client.delete(f"/api/pain-pins/{pin_id}", headers=p_hdr).status_code == 409
    req_pin = client.post(
        f"/api/pain-pins/{pin_id}/request-removal",
        json={"reason": "Tapped wrong chest area"},
        headers=p_hdr,
    )
    assert req_pin.status_code == 200, req_pin.text
    assert req_pin.json()["removal_requested_at"] is not None

    # Non-alert-linked low-severity pin CAN still be deleted by patient
    low_pin = client.post(
        f"/api/care-circles/{cid}/pain-pins",
        json={"mesh_zone": "left_hand", "mesh_label": "Left Hand", "coordinates": {"x": 0.2, "y": 0.9, "z": 0.0}, "severity": 2, "sensation": "dull_ache"},
        headers=p_hdr,
    )
    assert low_pin.status_code == 201, low_pin.text
    assert client.delete(f"/api/pain-pins/{low_pin.json()['id']}", headers=p_hdr).status_code == 200

    # Patient CANNOT remove their only clinician while a RED alert is open (both patient & admin routes)
    doc_id = ctx["doc"]["user"]["id"]
    assert client.delete(f"/api/care-circles/{cid}/members/{doc_id}", headers=p_hdr).status_code == 409
    assert client.delete(f"/api/admin/patients/{cid}/members/{doc_id}", headers=a_hdr).status_code == 409

    # Request clinician change endpoint records request in PhiAuditLog while keeping clinician assigned
    chg = client.post(
        f"/api/care-circles/{cid}/clinician-change-request",
        json={"reason": "Prefer oncologist closer to home"},
        headers=p_hdr,
    )
    assert chg.status_code == 200, chg.text
    assert chg.json()["status"] == "request_recorded"

    async def _check_audits():
        acts = await PhiAuditLog.find(PhiAuditLog.care_circle_id == PydanticObjectId(cid)).to_list()
        return {a.action for a in acts}

    actions = client.portal.call(_check_audits)
    assert "request_pain_pin_removal" in actions
    assert "request_clinician_change" in actions

    # Adding a second clinician allows removing the first even during open RED alert
    doc2 = _reg_role(client, "doc2_vlc_lck", "Dr. Second", "clinician")
    assert client.post(f"/api/care-circles/{cid}/members", json={"user_id": doc2["user"]["id"], "circle_role": "clinician"}, headers=p_hdr).status_code == 200
    assert client.delete(f"/api/care-circles/{cid}/members/{doc_id}", headers=p_hdr).status_code == 200
