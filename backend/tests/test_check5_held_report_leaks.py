"""Regression tests for Check 5: ensure held reports never leak across visit summary, ER card, FHIR, AI assistant, alerts, or QR."""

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


def test_held_report_does_not_leak_across_all_patient_surfaces(client: TestClient) -> None:
    """Held report values/alerts must not leak to patient/caregiver/QR via ER card, visit summary, FHIR, AI tools, or alerts."""
    from backend.app.agent_tools.medical_tools import (
        CircleToolArgs,
        tool_explain_medical_reports,
        tool_prepare_doctor_visit_brief,
    )
    from backend.app.models.user import User
    from beanie import PydanticObjectId

    pat = register_user(client, "pat_chk5", "Patient Chk5")
    cg = _reg_role(client, "cg_chk5", "Caregiver Chk5", "caregiver")
    doc = _reg_role(client, "doc_chk5", "Dr. Chk5", "clinician")

    pat_hdr = auth_headers(pat["access_token"])
    cg_hdr = auth_headers(cg["access_token"])
    doc_hdr = auth_headers(doc["access_token"])

    circle = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=pat_hdr).json()
    cid = circle["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=pat_hdr,
    ).status_code == 200
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": cg["user"]["id"], "circle_role": "caregiver"},
        headers=pat_hdr,
    ).status_code == 200

    # Clinician uploads a HELD critical CBC report
    rep_res = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Held Critical CBC", "category": "cbc", "hold_for_clinician_review": "true"},
        files={"file": ("held_cbc.txt", io.BytesIO(b"ANC: 0.3 x10^9/L\nWBC: 1.1 x10^9/L\nCreatinine: 3.4 mg/dL\n"), "text/plain")},
        headers=doc_hdr,
    )
    assert rep_res.status_code == 201, rep_res.text

    def _assert_no_secret_values(blob: str, surface: str) -> None:
        for secret in ("0.3", "3.4", "Low ANC", "Elevated Creatinine"):
            assert secret not in blob, f"Held report leaked '{secret}' in {surface}: {blob}"

    # 1. Patient & Caregiver Visit Summary
    vs_pat = client.get(f"/api/care-circles/{cid}/visit-summary?days=28", headers=pat_hdr)
    assert vs_pat.status_code == 200
    _assert_no_secret_values(vs_pat.text, "patient visit-summary")

    # 2. Patient & Caregiver ER Emergency Card
    er_pat = client.get(f"/api/care-circles/{cid}/er-card", headers=pat_hdr)
    assert er_pat.status_code == 200
    _assert_no_secret_values(er_pat.text, "patient er-card")

    # 3. QR Share link (calls compose_er_card too!)
    share = client.post(f"/api/care-circles/{cid}/share-link", json={"ttl_hours": 24}, headers=pat_hdr).json()
    qr = client.get(f"/api/share/{share['token']}")
    assert qr.status_code == 200
    _assert_no_secret_values(qr.text, "qr-share")

    # 4. Patient & Caregiver Alerts list
    alerts_pat = client.get("/api/triage-alerts", headers=pat_hdr)
    assert alerts_pat.status_code == 200
    _assert_no_secret_values(alerts_pat.text, "patient /api/triage-alerts")
    alerts_cg = client.get("/api/triage-alerts", headers=cg_hdr)
    assert alerts_cg.status_code == 200
    _assert_no_secret_values(alerts_cg.text, "caregiver /api/triage-alerts")

    # 5. FHIR mCODE Export (patient & caregiver)
    fhir_pat = client.get(f"/api/care-circles/{cid}/fhir-export", headers=pat_hdr)
    assert fhir_pat.status_code == 200
    _assert_no_secret_values(fhir_pat.text, "patient fhir-export")

    # 6. Digital Twin (patient)
    dt_pat = client.get(f"/api/care-circles/{cid}/digital-twin", headers=pat_hdr)
    assert dt_pat.status_code == 200
    _assert_no_secret_values(dt_pat.text, "patient digital-twin")

    # 7. AI Assistant tools (`tool_explain_medical_reports` & `tool_prepare_doctor_visit_brief`)
    async def _check_ai_tools() -> tuple[str, str]:
        pat_user = await User.get(PydanticObjectId(pat["user"]["id"]))
        assert pat_user is not None
        r1, _ = await tool_explain_medical_reports(pat_user, CircleToolArgs(care_circle_id=cid))
        r2, _ = await tool_prepare_doctor_visit_brief(pat_user, CircleToolArgs(care_circle_id=cid))
        return str(r1), str(r2)

    explain_out, brief_out = client.portal.call(_check_ai_tools)
    _assert_no_secret_values(explain_out, "AI tool_explain_medical_reports")
    _assert_no_secret_values(brief_out, "AI tool_prepare_doctor_visit_brief")

    # 8. Clinician SOAP draft SHOULD still see clinical facts AND clearly tag held status
    soap = client.post(f"/api/clinician/patients/{cid}/soap-draft", headers=doc_hdr)
    assert soap.status_code == 200, soap.text
    assert "HELD" in soap.text.upper() or "UNRELEASED" in soap.text.upper(), (
        f"SOAP draft did not label held report clearly: {soap.text}"
    )
