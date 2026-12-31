"""Regression tests for Pre-Stage-3 Gate: clearance blocks and needs_parsing_review isolation across all surfaces."""

import io

from fastapi.testclient import TestClient

from backend.tests.helpers import auth_headers, issue_staff_invite, register_user


def _reg_role(client: TestClient, username: str, display_name: str, role: str) -> dict:
    payload = {"username": username, "display_name": display_name, "password": "Password123!", "role": role}
    if role in ("clinician", "hospital_admin"):
        payload["invite_code"] = issue_staff_invite(client, role)
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _setup_patient_with_cycle_and_doc(client: TestClient, prefix: str):
    pat = register_user(client, f"pat_{prefix}", f"Patient {prefix}")
    doc = _reg_role(client, f"doc_{prefix}", f"Dr. {prefix}", "clinician")
    pat_hdr = auth_headers(pat["access_token"])
    doc_hdr = auth_headers(doc["access_token"])
    circle = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=pat_hdr).json()
    cid = circle["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=pat_hdr,
    ).status_code == 200
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "FOLFOX", "cycle_number": 1, "total_cycles": 6},
        headers=doc_hdr,
    )
    assert cyc.status_code == 201, cyc.text
    return pat, doc, pat_hdr, doc_hdr, cid, cyc.json()["id"]


def test_clearance_never_cleared_when_anc_platelets_or_creatinine_missing_or_needs_review(client: TestClient) -> None:
    """Req 1 & 3: Missing, needs_review, or unreadable ANC/Platelets/Creatinine — even alongside good values — blocks clearance."""
    _pat, _doc, pat_hdr, doc_hdr, cid, cyc_id = _setup_patient_with_cycle_and_doc(client, "g1")

    # 1. No labs uploaded yet -> blocked
    ws0 = client.get(f"/api/clinician/patients/{cid}/workspace", headers=doc_hdr).json()
    assert ws0["clearance"]["clearance_status"] != "cleared"
    assert ws0["clearance"]["advisory_status"] != "Ready for Doctor Sign-Off"
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=doc_hdr).status_code == 409

    # 2. One good value (ANC 2.5 x10^9/L) + one missing-unit value (Platelets: 180) + valid Creatinine -> STILL blocked!
    up_mix = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Mixed Unit CBC", "category": "cbc"},
        files={"file": ("mix.txt", io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelets: 180\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=doc_hdr,
    )
    assert up_mix.status_code == 201, up_mix.text
    assert up_mix.json()["needs_parsing_review"] is True
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=doc_hdr).status_code == 409
    ws_mix = client.get(f"/api/clinician/patients/{cid}/workspace", headers=doc_hdr).json()
    assert ws_mix["clearance"]["clearance_status"] != "cleared"
    assert ws_mix["clearance"]["advisory_status"] != "Ready for Doctor Sign-Off"


def test_one_good_and_one_unreadable_value_blocks_clearance_even_after_good_baseline(client: TestClient) -> None:
    """Req 3: A newer report with one good value and one unreadable value still blocks clearance."""
    _pat, _doc, _pat_hdr, doc_hdr, cid, cyc_id = _setup_patient_with_cycle_and_doc(client, "g3")

    # Good baseline
    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Clean Baseline", "category": "cbc"},
        files={"file": ("base.txt", io.BytesIO(b"ANC: 2.4 x10^9/L\nPlatelets: 220 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=doc_hdr,
    ).status_code == 201

    # Newer report: good ANC, unreadable Creatinine
    bad = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Followup Partial Unreadable", "category": "cbc"},
        files={"file": ("part.txt", io.BytesIO(b"ANC: 2.6 x10^9/L\nCreatinine: unreadable\n"), "text/plain")},
        headers=doc_hdr,
    )
    assert bad.status_code == 201, bad.text
    assert bad.json()["needs_parsing_review"] is True
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=doc_hdr).status_code == 409
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=doc_hdr).json()
    assert ws["clearance"]["advisory_status"] != "Ready for Doctor Sign-Off"


def test_needs_parsing_review_report_excluded_from_all_clinical_and_ai_surfaces(client: TestClient) -> None:
    """Req 2: A report with needs_parsing_review=true hides old flags and is excluded from clearance, trends, SOAP, ER card, share, FHIR, and AI."""
    from beanie import PydanticObjectId
    from backend.app.agent_tools.medical_tools import (
        CircleToolArgs,
        tool_explain_medical_reports,
        tool_prepare_doctor_visit_brief,
    )
    from backend.app.models.medical.medical_report import BiomarkerItem, MedicalReport
    from backend.app.models.medical.triage_alert import TriageAlert
    from backend.app.models.user import User
    from backend.app.utils import utc_now

    pat, doc, pat_hdr, doc_hdr, cid, cyc_id = _setup_patient_with_cycle_and_doc(client, "g2")

    # Insert a clean older report so trends would otherwise compare against the bad report
    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Clean Older Panel", "category": "cbc"},
        files={"file": ("old.txt", io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelets: 210 x10^9/L\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=doc_hdr,
    ).status_code == 201

    # Simulate legacy misparsed saved report (like live DB 6b2367cd58a0d38920365d74: ANC 900.0 high!)
    async def _seed_bad_report() -> str:
        rep = MedicalReport(
            care_circle_id=PydanticObjectId(cid),
            patient_id=PydanticObjectId(pat["user"]["id"]),
            uploaded_by_id=PydanticObjectId(doc["user"]["id"]),
            title="Legacy Misparsed CBC",
            category="cbc",
            original_filename="legacy.pdf",
            stored_filename="legacy.pdf",
            mime_type="application/pdf",
            size=123,
            storage_path="reports/legacy.pdf",
            extracted_text="ANC: 900 cells/uL\nCreatinine: 3.7 mg/dL",
            biomarkers=[
                BiomarkerItem(name="ANC", value=900.0, unit="x10^9/L", ref_range="1.5 - 8.0", flag="high"),
                BiomarkerItem(name="Creatinine", value=3.7, unit="mg/dL", ref_range="0.6 - 1.3", flag="critical"),
            ],
            ai_plain_summary="Legacy bad summary: ANC 900.0 HIGH, Creatinine 3.7 CRITICAL",
            needs_parsing_review=True,
            parsing_review_note="F-4 audit flagged: ANC saved 900.0 instead of 0.9",
            created_at=utc_now(),
        )
        await rep.insert()
        alert = TriageAlert(
            care_circle_id=PydanticObjectId(cid),
            patient_id=PydanticObjectId(pat["user"]["id"]),
            triggered_by_id=PydanticObjectId(doc["user"]["id"]),
            source_type="symptom",
            severity="amber",
            title="Pre-Chemo Lab Alert: Low ANC 900.0",
            details="From legacy misparsed report",
            snapshot={"report_id": str(rep.id), "flags": ["900.0"]},
            created_at=utc_now(),
        )
        await alert.insert()
        return str(rep.id)

    bad_id = client.portal.call(_seed_bad_report)

    def _no_bad_values(blob: str, surface: str) -> None:
        for bad in ("900.0", "3.7 mg/dL", "3.7,", "'value': 3.7", '"value":3.7', '"value": 3.7', "Legacy bad summary"):
            assert bad not in blob, f"needs_parsing_review leaked '{bad}' in {surface}: {blob}"

    # 1. Reports endpoint shows warning & hides old flags (`high` / `critical`)
    reps = client.get(f"/api/care-circles/{cid}/reports", headers=doc_hdr).json()
    bad_rep = next(r for r in reps if r["id"] == bad_id)
    assert bad_rep["needs_parsing_review"] is True
    assert bad_rep["parsing_review_note"]
    assert all(b["flag"] == "needs_review" and b["ctcae_grade"] is None for b in bad_rep["biomarkers"])
    assert "900.0" not in (bad_rep["ai_plain_summary"] or "")

    # 2. Clearance blocked & trends exclude bad report
    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=doc_hdr).json()
    assert ws["clearance"]["advisory_status"] != "Ready for Doctor Sign-Off"
    assert ws["clearance"]["anc_value"] != 900.0
    assert all("900.0" not in d["message"] and "3.7" not in d["message"] for d in ws["lab_deltas"])
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=doc_hdr).status_code == 409

    # 3. SOAP draft excludes bad values
    soap = client.post(f"/api/clinician/patients/{cid}/soap-draft", headers=doc_hdr)
    assert soap.status_code == 200
    _no_bad_values(soap.text, "soap-draft")

    # 4. ER card excludes bad report alert
    er = client.get(f"/api/care-circles/{cid}/er-card", headers=pat_hdr)
    assert er.status_code == 200
    _no_bad_values(er.text, "er-card")

    # 5. QR share link excludes bad report values/flags
    share = client.post(f"/api/care-circles/{cid}/share-link", json={"ttl_hours": 24}, headers=pat_hdr).json()
    qr = client.get(f"/api/share/{share['token']}")
    assert qr.status_code == 200
    _no_bad_values(qr.text, "qr-share")

    # 6. FHIR export excludes bad report observations
    fhir_doc = client.get(f"/api/care-circles/{cid}/fhir-export", headers=doc_hdr)
    assert fhir_doc.status_code == 200
    _no_bad_values(fhir_doc.text, "fhir-export")

    # 7. AI tools exclude bad report values & summary for both clinician and patient
    async def _ai_check() -> tuple[str, str]:
        doc_user = await User.get(PydanticObjectId(doc["user"]["id"]))
        assert doc_user is not None
        r1, _ = await tool_explain_medical_reports(doc_user, CircleToolArgs(care_circle_id=cid))
        r2, _ = await tool_prepare_doctor_visit_brief(doc_user, CircleToolArgs(care_circle_id=cid))
        return str(r1), str(r2)

    ex_txt, br_txt = client.portal.call(_ai_check)
    _no_bad_values(ex_txt, "AI tool_explain_medical_reports")
    _no_bad_values(br_txt, "AI tool_prepare_doctor_visit_brief")
