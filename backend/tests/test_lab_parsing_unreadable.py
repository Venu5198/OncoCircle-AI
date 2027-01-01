"""TDD tests for Req 1: Platelet Count / Total Leucocyte Count parsing, unreadable labs -> needs_review, no stale fallback."""

import io
from datetime import timedelta

from beanie import PydanticObjectId
from fastapi.testclient import TestClient

from backend.app.models.medical.medical_report import BiomarkerItem, MedicalReport
from backend.app.services.medical.report_service import ReportService
from backend.app.utils import utc_now
from backend.tests.helpers import auth_headers, issue_staff_invite, register_user


def _reg_clinician(client: TestClient, username: str, display_name: str) -> dict:
    payload = {
        "username": username,
        "display_name": display_name,
        "password": "Password123!",
        "role": "clinician",
        "invite_code": issue_staff_invite(client, "clinician"),
    }
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _setup_circle(client: TestClient, prefix: str):
    pat = register_user(client, f"pat_lp_{prefix}", f"Pat {prefix}")
    doc = _reg_clinician(client, f"doc_lp_{prefix}", f"Dr. {prefix}")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
    cid = client.post("/api/care-circles", json={"cancer_type": "Lung Cancer"}, headers=p_hdr).json()["id"]
    assert client.post(
        f"/api/care-circles/{cid}/members",
        json={"user_id": doc["user"]["id"], "circle_role": "clinician"},
        headers=p_hdr,
    ).status_code == 200
    cyc = client.post(
        f"/api/care-circles/{cid}/cycles",
        json={"modality": "chemotherapy", "regimen_name": "FOLFOX", "cycle_number": 1, "total_cycles": 6},
        headers=d_hdr,
    )
    assert cyc.status_code == 201, cyc.text
    return pat, doc, p_hdr, d_hdr, cid, cyc.json()["id"]


def test_platelet_count_and_total_leucocyte_count_parsed_with_units() -> None:
    text = (
        "Total Leucocyte Count: 4,500 /cumm\n"
        "Platelet Count: 20000 /cumm\n"
    )
    items = {b.name: b for b in ReportService.parse_biomarkers(text)}

    assert "Platelets" in items, f"Platelet Count not parsed: {items}"
    plt = items["Platelets"]
    assert plt.value == 20.0
    assert plt.unit == "x10^9/L"
    assert plt.flag == "critical"
    assert plt.needs_review is False
    assert "20000" in (plt.raw_text or "")

    assert "WBC" in items, f"Total Leucocyte Count not parsed: {items}"
    wbc = items["WBC"]
    assert wbc.value == 4.5
    assert wbc.unit == "x10^9/L"
    assert wbc.flag == "normal"
    assert wbc.needs_review is False
    assert "4,500" in (wbc.raw_text or "")

    alt_text = (
        "Total Leukocyte Count (TLC): 1,800 /cumm\n"
        "Platelet Count (PLT): 20,000 /cumm\n"
    )
    alt_items = {b.name: b for b in ReportService.parse_biomarkers(alt_text)}
    assert alt_items["WBC"].value == 1.8
    assert alt_items["WBC"].flag == "low"
    assert alt_items["Platelets"].value == 20.0
    assert alt_items["Platelets"].flag == "critical"


def test_any_recognised_lab_with_unreadable_value_marked_needs_review_never_skipped() -> None:
    cases = [
        ("WBC", "Total Leucocyte Count: ---"),
        ("Platelets", "Platelet Count: clotted"),
        ("ANC", "ANC: seen in clumps"),
        ("Hemoglobin", "Hemoglobin: ***"),
        ("Creatinine", "Creatinine: not done"),
        ("AST", "AST: pending verification"),
        ("ALT", "ALT: N/A"),
        ("Bilirubin", "Total Bilirubin: "),
        ("SpO2", "SpO2: error"),
        ("CEA", "CEA: unreadable"),
        ("CA-125", "CA-125: ???"),
        ("PSA", "PSA: sample lysed"),
        ("Platelets", "Platelet Count: < 20000 /cumm"),
        ("WBC", "Total Leucocyte Count: 4.5"),
        ("Platelets", "Platelet Count: 20000"),
        ("Creatinine", "Creatinine: 1.O mg/dL"),
    ]
    for expected_name, line in cases:
        items = {b.name: b for b in ReportService.parse_biomarkers(line)}
        assert expected_name in items, f"Silently skipped '{line}' — got {items}"
        b = items[expected_name]
        assert b.needs_review is True, f"Expected needs_review=True for '{line}', got {b}"
        assert b.flag == "needs_review", f"Expected flag='needs_review' for '{line}', got {b}"
        assert b.raw_text, f"Expected raw_text preserved for '{line}', got {b}"

    # Ordinary prose without a lab separator/unreadable marker must not create false positives
    prose = "Patient asked about WBC count and platelet transfusion scheduled next week."
    assert ReportService.parse_biomarkers(prose) == []


def test_clearance_does_not_fall_back_to_older_value_when_newer_report_unreadable(client: TestClient) -> None:
    pat, doc, _p_hdr, d_hdr, cid, cyc_id = _setup_circle(client, "nofallback")
    yesterday = (utc_now() - timedelta(hours=20)).isoformat()

    # Clean older report (within max age window)
    r_old = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Yesterday Clean Panel", "category": "cbc", "report_date": yesterday},
        files={
            "file": (
                "old.txt",
                io.BytesIO(b"ANC: 2.5 x10^9/L\nPlatelet Count: 220000 /cumm\nCreatinine: 0.9 mg/dL\n"),
                "text/plain",
            )
        },
        headers=d_hdr,
    )
    assert r_old.status_code == 201, r_old.text

    # Newer report where Platelet Count is unreadable
    r_new = client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Today Clotted CBC", "category": "cbc", "report_date": utc_now().isoformat()},
        files={
            "file": (
                "new.txt",
                io.BytesIO(b"ANC: 2.6 x10^9/L\nPlatelet Count: clotted\nCreatinine: 0.9 mg/dL\n"),
                "text/plain",
            )
        },
        headers=d_hdr,
    )
    assert r_new.status_code == 201, r_new.text
    assert r_new.json()["needs_parsing_review"] is True

    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws["clearance"]["platelets_value"] is None, f"Fell back to older Platelets! {ws['clearance']}"
    assert ws["clearance"]["advisory_status"] != "Ready for Doctor Sign-Off"
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr).status_code == 409

    # Defense-in-depth: newer DB doc with needs_parsing_review=False but Creatinine marked needs_review
    async def _insert_partial_review_creatinine() -> None:
        rep = MedicalReport(
            care_circle_id=PydanticObjectId(cid),
            patient_id=PydanticObjectId(pat["user"]["id"]),
            uploaded_by_id=PydanticObjectId(doc["user"]["id"]),
            title="Newer Unverified Creatinine",
            category="cmp",
            report_date=utc_now() + timedelta(minutes=5),
            original_filename="cmp.txt",
            stored_filename="cmp.txt",
            mime_type="text/plain",
            size=20,
            storage_path="reports/cmp.txt",
            extracted_text="Creatinine: not done",
            biomarkers=[
                BiomarkerItem(
                    name="Creatinine",
                    value=0.0,
                    unit="unreadable",
                    ref_range="0.6 - 1.3",
                    flag="needs_review",
                    raw_text="Creatinine: not done",
                    needs_review=True,
                )
            ],
            needs_parsing_review=False,
        )
        await rep.insert()

    client.portal.call(_insert_partial_review_creatinine)
    ws2 = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    assert ws2["biometrics"]["creatinine_mg_dl"] is None, f"Fell back to older Creatinine! {ws2['biometrics']}"
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr).status_code == 409
