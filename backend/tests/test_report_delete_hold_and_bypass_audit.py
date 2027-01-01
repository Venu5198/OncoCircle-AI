"""TDD tests for:
1. Report deletion/withdrawal safety (no permanent delete; patient/caregiver cannot delete staff reports;
   patient withdrawing own upload stays active in clearance until clinician dismisses/reviews).
2. Server enforces hold=true regardless of hold_for_clinician_review=false across all upload routes
   and blocks non-staff preview-extract; only assigned clinician releases with 4 required fields.
3. Audit checks of other ways to remove/mask a hold reason (symptoms, pain pins, medications,
   removing clinician, changing/creating cycles).
"""

import io
from datetime import timedelta
from pathlib import Path

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.config import get_settings
from backend.app.models.medical.audit_log import PhiAuditLog
from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.medical.medication import Medication
from backend.app.utils import utc_now
from backend.tests.helpers import assign_admin_to_circle, auth_headers, issue_staff_invite, register_user


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _setup_circle(client: TestClient, suffix: str):
    pat = register_user(client, f"pat_rdh_{suffix}", f"Patient {suffix}")
    cg = _reg_role(client, f"cg_rdh_{suffix}", f"Caregiver {suffix}", "caregiver")
    doc = _reg_role(client, f"doc_rdh_{suffix}", f"Dr. {suffix}", "clinician")
    other_doc = _reg_role(client, f"odoc_rdh_{suffix}", f"Dr. Unassigned {suffix}", "clinician")
    adm = _reg_role(client, f"adm_rdh_{suffix}", f"Admin {suffix}", "hospital_admin")

    p_hdr = auth_headers(pat["access_token"])
    cg_hdr = auth_headers(cg["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    od_hdr = auth_headers(other_doc["access_token"])
    a_hdr = auth_headers(adm["access_token"])

    cid = client.post("/api/care-circles", json={"cancer_type": "Breast Cancer"}, headers=p_hdr).json()["id"]
    assign_admin_to_circle(client, cid, adm["user"]["id"])
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    ).status_code == 200
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": cg["user"]["id"], "circle_role": "caregiver"},
        headers=p_hdr,
    ).status_code == 200
    # Enable caregiver reports so we verify hold redaction independently of Case 9 report consent
    assert client.patch(
        f"/api/care-circles/{cid}/consent",
        json={"caregiver_reports": True, "caregiver_symptoms": True, "caregiver_meds": True},
        headers=p_hdr,
    ).status_code == 200
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "AC-T", "cycle_number": 1, "total_cycles": 4},
        headers=d_hdr,
    )
    assert cyc.status_code == 201, cyc.text
    cyc_id = cyc.json()["id"]
    return {
        "pat": pat,
        "cg": cg,
        "doc": doc,
        "other_doc": other_doc,
        "adm": adm,
        "p_hdr": p_hdr,
        "cg_hdr": cg_hdr,
        "d_hdr": d_hdr,
        "od_hdr": od_hdr,
        "a_hdr": a_hdr,
        "cid": cid,
        "cyc_id": cyc_id,
    }


def _report_doc_and_file_exist(client: TestClient, rep_id: str) -> tuple[bool, bool, object]:
    async def _fetch():
        rep = await MedicalReport.get(PydanticObjectId(rep_id))
        if rep is None:
            return False, False, None
        root = get_settings().resolved_storage_path.resolve()
        disk = (root / rep.storage_path).resolve()
        return True, (disk.is_relative_to(root) and disk.is_file()), rep

    return client.portal.call(_fetch)


def test_no_permanent_report_delete_and_patient_withdraw_keeps_clearance_hold(client: TestClient) -> None:
    ctx = _setup_circle(client, "del")
    cid, cyc_id = ctx["cid"], ctx["cyc_id"]
    p_hdr, cg_hdr, d_hdr, a_hdr = ctx["p_hdr"], ctx["cg_hdr"], ctx["d_hdr"], ctx["a_hdr"]

    # Staff uploads a critical CBC (admin route)
    staff_up = client.post(
        f"/api/admin/patients/{cid}/reports",
        data={"title": "Hospital Low Platelet CBC", "category": "cbc"},
        files={"file": ("staff_cbc.txt", io.BytesIO(b"ANC: 2.2 x10^9/L\nPlatelet Count: 35000 /cumm\n"), "text/plain")},
        headers=a_hdr,
    )
    assert staff_up.status_code == 201, staff_up.text
    staff_rid = staff_up.json()["id"]

    # Patient and caregiver must NEVER delete or withdraw staff-uploaded report
    assert client.delete(f"/api/reports/{staff_rid}", headers=p_hdr).status_code == 403
    assert client.delete(f"/api/reports/{staff_rid}", headers=cg_hdr).status_code == 403
    assert client.post(f"/api/reports/{staff_rid}/withdraw", headers=p_hdr).status_code == 403
    exists, file_ok, _ = _report_doc_and_file_exist(client, staff_rid)
    assert exists and file_ok

    # Even clinician CANNOT permanently delete an active clinical report (must dismiss with reason)
    assert client.delete(f"/api/reports/{staff_rid}", headers=d_hdr).status_code == 409
    exists, file_ok, _ = _report_doc_and_file_exist(client, staff_rid)
    assert exists and file_ok

    # Caregiver uploads own report -> caregiver cannot delete/remove it permanently
    cg_up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Caregiver Upload CBC", "category": "cbc"},
        files={"file": ("cg_cbc.txt", io.BytesIO(b"ANC: 2.1 x10^9/L\nPlatelets: 180 x10^9/L\n"), "text/plain")},
        headers=cg_hdr,
    )
    assert cg_up.status_code == 201, cg_up.text
    cg_rid = cg_up.json()["id"]
    assert client.delete(f"/api/reports/{cg_rid}", headers=cg_hdr).status_code == 403
    exists, file_ok, _ = _report_doc_and_file_exist(client, cg_rid)
    assert exists and file_ok

    # Clinician dismisses staff report with reason -> kept on disk and in DB
    dis = client.post(f"/api/reports/{staff_rid}/dismiss", json={"reason": "Drawn from wrong tube"}, headers=d_hdr)
    assert dis.status_code == 200, dis.text
    assert dis.json()["record_status"] == "dismissed"
    exists, file_ok, saved_staff = _report_doc_and_file_exist(client, staff_rid)
    assert exists and file_ok and saved_staff.record_status == "dismissed"

    # Patient uploads own report with critical platelets (20 x10^9/L), then withdraws it
    pat_up = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Outside Low Platelet Lab", "category": "cbc"},
        files={"file": ("pat_cbc.txt", io.BytesIO(b"ANC: 2.4 x10^9/L\nPlatelet Count: 20000 /cumm\n"), "text/plain")},
        headers=p_hdr,
    )
    assert pat_up.status_code == 201, pat_up.text
    pat_rid = pat_up.json()["id"]

    wd = client.delete(f"/api/reports/{pat_rid}", headers=p_hdr)
    assert wd.status_code == 200, wd.text
    assert wd.json()["status"] == "withdrawal_requested"

    # DB record & encrypted file MUST still exist, record_status stays active, patient_withdrawn_at set
    exists, file_ok, saved_pat = _report_doc_and_file_exist(client, pat_rid)
    assert exists and file_ok
    assert saved_pat.record_status == "active"
    assert saved_pat.patient_withdrawn_at is not None

    # Audit log recorded withdrawal request
    async def _get_wd_audit():
        return await PhiAuditLog.find(
            PhiAuditLog.care_circle_id == PydanticObjectId(cid),
            PhiAuditLog.action == "patient_withdraw_report",
        ).to_list()

    assert len(client.portal.call(_get_wd_audit)) == 1

    # Withdrawing MUST NOT remove the report from clearance checks until clinician reviews/dismisses!
    clr_blocked = client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Try clear"}, headers=d_hdr)
    assert clr_blocked.status_code == 409, clr_blocked.text
    assert "Platelets" in clr_blocked.text

    # Clinician can see patient_withdrawn_at flag on report list
    doc_reps = client.get(f"/api/care-circles/{cid}/reports", headers=d_hdr).json()
    pat_doc_view = next(r for r in doc_reps if r["id"] == pat_rid)
    assert pat_doc_view["patient_withdrawn_at"] is not None

    # Only after assigned clinician explicitly dismisses with reason is the record resolved (still kept!)
    assert client.post(
        f"/api/reports/{pat_rid}/dismiss",
        json={"reason": "Patient uploaded wrong page; verified repeat labs pending"},
        headers=d_hdr,
    ).status_code == 200
    exists, file_ok, saved_after = _report_doc_and_file_exist(client, pat_rid)
    assert exists and file_ok and saved_after.record_status == "dismissed"


def test_hold_false_ignored_on_all_upload_routes_and_only_assigned_clinician_releases(client: TestClient) -> None:
    ctx = _setup_circle(client, "hold")
    cid = ctx["cid"]
    p_hdr, cg_hdr, d_hdr, od_hdr, a_hdr = ctx["p_hdr"], ctx["cg_hdr"], ctx["d_hdr"], ctx["od_hdr"], ctx["a_hdr"]

    cases = [
        ("patient", f"/api/care-circles/{cid}/reports", p_hdr),
        ("caregiver", f"/api/care-circles/{cid}/reports", cg_hdr),
        ("admin", f"/api/admin/patients/{cid}/reports", a_hdr),
        ("clinician", f"/api/care-circles/{cid}/reports", d_hdr),
    ]
    uploaded_ids = []
    for label, url, hdr in cases:
        res = client.post(
            url,
            data={
                "title": f"Bypass Attempt {label}",
                "category": "cbc",
                "hold_for_clinician_review": "false",
            },
            files={"file": (f"{label}.txt", io.BytesIO(b"ANC: 0.4 x10^9/L\nCreatinine: 3.6 mg/dL\n"), "text/plain")},
            headers=hdr,
        )
        assert res.status_code == 201, f"{label}: {res.text}"
        body = res.json()
        assert body["hold_for_clinician_review"] is True, f"{label} bypassed hold: {body}"
        rid = body["id"]
        uploaded_ids.append((label, rid))
        _, _, db_rep = _report_doc_and_file_exist(client, rid)
        assert db_rep.hold_for_clinician_review is True, f"{label} DB doc not held"
        if label in ("patient", "caregiver"):
            assert body["biomarkers"] == []
            assert body["ai_plain_summary"] == "Your doctor will explain this"

    # Patient & caregiver cannot call preview-extract to bypass hold on raw files
    for hdr in (p_hdr, cg_hdr):
        prev = client.post(
            "/api/reports/preview-extract",
            files={"file": ("raw.txt", io.BytesIO(b"ANC: 0.4 x10^9/L\n"), "text/plain")},
            headers=hdr,
        )
        assert prev.status_code == 403, prev.text

    # Only assigned clinician can release using all 4 non-blank fields
    target_rid = uploaded_ids[0][1]
    full_payload = {
        "what_we_found": "Your neutrophil count is low at 0.4.",
        "what_it_means": "Infection risk is elevated right now.",
        "what_happens_next": "Hold chemo and review in clinic today.",
        "when_to_call": "Call immediately for fever 38.0C+.",
    }
    for bad_hdr in (p_hdr, cg_hdr, a_hdr, od_hdr):
        assert client.post(f"/api/reports/{target_rid}/release", json=full_payload, headers=bad_hdr).status_code == 403
        assert client.post(
            f"/api/reports/{target_rid}/review",
            json={**full_payload, "release_to_patient": True},
            headers=bad_hdr,
        ).status_code == 403

    # Assigned clinician missing one field -> 400
    assert client.post(
        f"/api/reports/{target_rid}/release",
        json={**full_payload, "when_to_call": "   "},
        headers=d_hdr,
    ).status_code == 400
    # Assigned clinician with all 4 fields -> 200 and unlocked
    ok = client.post(f"/api/reports/{target_rid}/release", json=full_payload, headers=d_hdr)
    assert ok.status_code == 200, ok.text
    assert ok.json()["hold_for_clinician_review"] is False


def test_audit_other_paths_to_remove_or_mask_hold_reasons(client: TestClient) -> None:
    """Document exact live behavior of symptoms, pain pins, meds, removing clinician, and cycles."""
    ctx = _setup_circle(client, "aud")
    cid, cyc_id = ctx["cid"], ctx["cyc_id"]
    p_hdr, cg_hdr, d_hdr = ctx["p_hdr"], ctx["cg_hdr"], ctx["d_hdr"]

    # Seed a valid baseline lab report + fever symptom (creates 48h fever hold + RED alert)
    rep = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Normal CBC", "category": "cbc"},
        files={"file": ("ok.txt", io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelets: 210 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    )
    assert rep.status_code == 201
    sym = client.post(
        "/api/symptoms",
        json={"care_circle_id": cid, "temperature_c": 38.6, "pain_score": 8, "red_flags": ["fever"]},
        headers=p_hdr,
    )
    assert sym.status_code == 201, sym.text
    sym_id = sym.json()["id"]

    # 1. Symptoms: no edit/delete route exists
    assert client.patch(f"/api/symptoms/{sym_id}", json={"temperature_c": 36.5}, headers=p_hdr).status_code in (404, 405)
    assert client.delete(f"/api/symptoms/{sym_id}", headers=p_hdr).status_code in (404, 405)

    # 2. Pain pins: patient CAN permanently delete pin, but symptom/alert hold stays active
    pin = client.post(
        f"/api/care-circles/{cid}/pain-pins",
        json={"mesh_zone": "chest", "mesh_label": "Chest", "coordinates": {"x": 0.0, "y": 1.2, "z": 0.1}, "severity": 9, "sensation": "sharp"},
        headers=p_hdr,
    )
    assert pin.status_code == 201, pin.text
    assert client.delete(f"/api/pain-pins/{pin.json()['id']}", headers=p_hdr).status_code == 200
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Check after pin delete"}, headers=d_hdr).status_code == 409

    # 3. Medications: DELETE soft-archives (active=False), does NOT clear symptom/alert hold
    med = client.post(
        f"/api/care-circles/{cid}/medications",
        json={"name": "Capecitabine", "dosage": "500 mg", "schedule_times": ["08:00"], "is_critical": True},
        headers=d_hdr,
    )
    assert med.status_code == 201, med.text
    med_id = med.json()["id"]
    assert client.delete(f"/api/medications/{med_id}", headers=p_hdr).status_code == 200
    async def _get_med():
        return await Medication.get(PydanticObjectId(med_id))
    saved_med = client.portal.call(_get_med)
    assert saved_med is not None and saved_med.active is False
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={"note": "Check after med archive"}, headers=d_hdr).status_code == 409

    # 4. Defer cycle, then test changing cycle / creating new cycle as patient & caregiver
    assert client.post(
        f"/api/clinician/cycles/{cyc_id}/defer",
        json={"reason": "Neutropenic fever hold", "shift_days": 0},
        headers=d_hdr,
    ).status_code == 200
    patch_cyc = client.patch(f"/api/cycles/{cyc_id}", json={"status": "active"}, headers=p_hdr)
    assert patch_cyc.status_code == 200
    assert patch_cyc.json()["status"] == "active"  # Gap observed: patient can un-pause status; clearance_status stays deferred
    assert patch_cyc.json()["clearance_status"] == "deferred"

    new_cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "AC-T", "cycle_number": 2, "total_cycles": 4},
        headers=cg_hdr,
    )
    assert new_cyc.status_code == 201  # Gap observed: caregiver can create new cycle with clearance_status="pending"
    new_cyc_id = new_cyc.json()["id"]
    assert new_cyc.json()["clearance_status"] == "pending"
    # Hold reasons STILL block clearing the new cycle
    assert client.post(f"/api/clinician/cycles/{new_cyc_id}/clear", json={"note": "Try new cycle"}, headers=d_hdr).status_code == 409

    # 5. Removing the clinician: patient CAN unlink clinician mid-hold; blocks clinician access & clearing
    rm = client.delete(f"/api/care-circles/{cid}/members/{ctx['doc']['user']['id']}", headers=p_hdr)
    assert rm.status_code == 200
    assert client.post(f"/api/clinician/cycles/{new_cyc_id}/clear", json={"note": "Removed doc"}, headers=d_hdr).status_code == 403
