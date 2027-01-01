"""TDD tests for: (1) no default creatinine + lab date, (2) no Cockcroft-Gault under 18,
(3) chemo brand/salt normalization & unknown_drug flagging, (4) platelet variants + stale Digital Twin ANC."""

import io
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.services.medical.report_service import ReportService
from backend.app.utils import utc_now
from backend.tests.helpers import auth_headers, issue_staff_invite, register_user


def _reg_clinician(client: TestClient, username: str, display_name: str) -> dict:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "display_name": display_name,
            "password": "Password123!",
            "role": "clinician",
            "invite_code": issue_staff_invite(client, "clinician"),
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def _setup_circle(client: TestClient, prefix: str):
    pat = register_user(client, f"pat_cs_{prefix}", f"Pat {prefix}")
    doc = _reg_clinician(client, f"doc_cs_{prefix}", f"Dr. {prefix}")
    p_hdr = auth_headers(pat["access_token"])
    d_hdr = auth_headers(doc["access_token"])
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
    return p_hdr, d_hdr, cid, cyc.json()["id"]


def test_no_default_creatinine_prefill_and_shows_lab_date(client: TestClient) -> None:
    _p_hdr, d_hdr, cid, _cyc_id = _setup_circle(client, "scr")

    # No labs uploaded yet -> no default creatinine and no lab date
    ws0 = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    bio0 = ws0["biometrics"]
    assert bio0["creatinine_mg_dl"] is None
    assert "creatinine_report_date" in bio0 and bio0["creatinine_report_date"] is None
    assert "creatinine_is_stale" in bio0 and bio0["creatinine_is_stale"] is None

    # Stale 5-day-old lab -> value returned WITH date and stale flag
    five_days_ago = (utc_now() - timedelta(days=5)).isoformat()
    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Old Renal Panel", "category": "cmp", "report_date": five_days_ago},
        files={"file": ("old.txt", io.BytesIO(b"Creatinine: 1.1 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    ).status_code == 201
    ws1 = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    bio1 = ws1["biometrics"]
    assert bio1["creatinine_mg_dl"] == 1.1
    assert bio1["creatinine_report_date"] is not None
    assert bio1["creatinine_is_stale"] is True

    # Fresh 2-hour-old lab -> not stale
    two_h_ago = (utc_now() - timedelta(hours=2)).isoformat()
    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Fresh Renal Panel", "category": "cmp", "report_date": two_h_ago},
        files={"file": ("new.txt", io.BytesIO(b"Creatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    ).status_code == 201
    ws2 = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    bio2 = ws2["biometrics"]
    assert bio2["creatinine_mg_dl"] == 0.9
    assert bio2["creatinine_report_date"] is not None
    assert bio2["creatinine_is_stale"] is False

    # Frontend must never hardcode "0.90" as default SCr value and must display lab date
    js_src = Path("frontend/js/clinician.js").read_text(encoding="utf-8")
    assert ': "0.90"' not in js_src, "clinician.js still pre-fills default 0.90 creatinine"
    assert "creatinine_report_date" in js_src, "clinician.js does not show creatinine lab date"


def test_cockcroft_gault_not_calculated_under_18(client: TestClient) -> None:
    _p_hdr, d_hdr, cid, _cyc_id = _setup_circle(client, "cg18")

    # Age 17 -> BSA calculated, Cockcroft-Gault CrCl MUST NOT be calculated
    r17 = client.post(
        f"/api/clinician/patients/{cid}/calculators",
        json={"weight_kg": 60.0, "height_cm": 165.0, "age_years": 17, "biological_sex": "male", "serum_creatinine_mg_dl": 0.8},
        headers=d_hdr,
    )
    assert r17.status_code == 200, r17.text
    b17 = r17.json()
    assert b17["bsa_m2"] > 0
    assert b17["crcl_ml_min"] is None, f"Cockcroft-Gault ran for 17yo: {b17}"
    assert b17.get("crcl_warning") and "18" in b17["crcl_warning"]

    # Age 8 -> CrCl MUST NOT be calculated
    r8 = client.post(
        f"/api/clinician/patients/{cid}/calculators",
        json={"weight_kg": 25.0, "height_cm": 125.0, "age_years": 8, "biological_sex": "female", "serum_creatinine_mg_dl": 0.5},
        headers=d_hdr,
    )
    assert r8.status_code == 200, r8.text
    assert r8.json()["crcl_ml_min"] is None

    # Age 18 -> adult Cockcroft-Gault calculated normally
    r18 = client.post(
        f"/api/clinician/patients/{cid}/calculators",
        json={"weight_kg": 60.0, "height_cm": 165.0, "age_years": 18, "biological_sex": "male", "serum_creatinine_mg_dl": 0.9},
        headers=d_hdr,
    )
    assert r18.status_code == 200, r18.text
    expected = round(((140 - 18) * 60.0) / (72.0 * 0.9), 1)
    assert r18.json()["crcl_ml_min"] == expected


def test_cumulative_doses_normalize_brands_and_salts_and_flag_unknown(client: TestClient) -> None:
    _p_hdr, d_hdr, cid, _cyc_id = _setup_circle(client, "chemo")

    logs = [
        ("Adriamycin", 200.0, "mg/m2", 1),
        ("Doxorubicin HCl", 180.0, "mg/m2", 2),
        ("Doxil", 100.0, "mg/m2", 3),
        ("Eloxatin", 400.0, "mg/m2", 1),
        ("Oxaliplatin", 460.0, "mg/m2", 2),
        ("Blenoxane", 180.0, "U", 1),
        ("Bleomycin Sulfate", 140.0, "U", 2),
        ("Platinol-AQ", 150.0, "mg/m2", 1),
        ("Cisplatin", 160.0, "mg/m2", 2),
        ("Ellence", 400.0, "mg/m2", 1),
        ("Epirubicin Hydrochloride", 400.0, "mg/m2", 2),
        ("Cerubidine", 300.0, "mg/m2", 1),
        ("Daunorubicin HCl", 320.0, "mg/m2", 2),
        ("MysteryDrugZ", 100.0, "mg/m2", 1),
    ]
    for drug_name, amt, unit, cyc_n in logs:
        res = client.post(
            f"/api/clinician/patients/{cid}/cumulative-doses",
            json={"drug_name": drug_name, "actual_dose_mg_m2": amt, "unit": unit, "cycle_number": cyc_n},
            headers=d_hdr,
        )
        assert res.status_code == 201, res.text

    ws = client.get(f"/api/clinician/patients/{cid}/workspace", headers=d_hdr).json()
    by_name = {d["drug_name"].lower(): d for d in ws["cumulative_doses"]}

    assert by_name["doxorubicin"]["total_administered"] == 480.0
    assert by_name["doxorubicin"]["status"] == "caution"
    assert by_name["doxorubicin"]["max_ceiling"] == 550.0

    assert by_name["oxaliplatin"]["total_administered"] == 860.0
    assert by_name["oxaliplatin"]["status"] == "ceiling_reached"

    assert by_name["bleomycin"]["total_administered"] == 320.0
    assert by_name["bleomycin"]["unit"] == "U"
    assert by_name["bleomycin"]["status"] == "caution"

    assert by_name["cisplatin"]["total_administered"] == 310.0
    assert by_name["cisplatin"]["status"] == "caution"

    assert by_name["epirubicin"]["total_administered"] == 800.0
    assert by_name["epirubicin"]["status"] == "caution"

    assert by_name["daunorubicin"]["total_administered"] == 620.0
    assert by_name["daunorubicin"]["status"] == "ceiling_reached"

    unk = by_name["mysterydrugz"]
    assert unk["status"] == "unknown_drug", f"Unknown drug shown as {unk['status']}: {unk}"
    assert unk["status"] != "ok"
    assert unk["max_ceiling"] is None
    assert unk.get("warning")

    # Wrong unit on known drug (Blenoxane logged in mg/m2 instead of U) must not silently sum with U or show ok
    _p2, d2, cid2, _c2 = _setup_circle(client, "chemounit")
    assert client.post(
        f"/api/clinician/patients/{cid2}/cumulative-doses",
        json={"drug_name": "Blenoxane", "actual_dose_mg_m2": 50.0, "unit": "mg/m2", "cycle_number": 1},
        headers=d2,
    ).status_code == 201
    ws2 = client.get(f"/api/clinician/patients/{cid2}/workspace", headers=d2).json()
    b_bad = ws2["cumulative_doses"][0]
    assert b_bad["status"] != "ok", f"Unit-mismatched Bleomycin shown as ok: {b_bad}"
    assert b_bad.get("warning")

    js_src = Path("frontend/js/clinician.js").read_text(encoding="utf-8")
    assert "unknown_drug" in js_src, "clinician.js does not render unknown_drug warning"


def test_platelet_count_variants_and_stale_digital_twin_anc(client: TestClient) -> None:
    variants = [
        "Platelet Count: 20000 /cumm",
        "Total Platelet Count: 20,000 /cumm",
        "Platelet Count\n20000 /cumm",
        "PLT Count: 20000 /cu mm",
        "Platelet Count: 0.2 lakhs/cumm",
        "Platelet Count: 20 k/uL",
        "Platelet Count: 20000 per cumm",
    ]
    for sample in variants:
        parsed = {b.name: b for b in ReportService.parse_biomarkers(sample)}
        assert "Platelets" in parsed, f"Skipped platelet sample: {sample!r}"
        p = parsed["Platelets"]
        assert p.value == 20.0 and p.unit == "x10^9/L" and p.flag == "critical" and not p.needs_review, f"Bad parse for {sample!r}: {p}"

    _p_hdr, d_hdr, cid, cyc_id = _setup_circle(client, "staleanc")
    five_days_ago = (utc_now() - timedelta(days=5)).isoformat()
    assert client.post(
        f"/api/care-circles/{cid}/reports",
        data={"title": "Old CBC", "category": "cbc", "report_date": five_days_ago},
        files={"file": ("old.txt", io.BytesIO(b"ANC: 2.3 x10^9/L\nPlatelet Count: 210000 /cumm\nCreatinine: 0.9 mg/dL\n"), "text/plain")},
        headers=d_hdr,
    ).status_code == 201

    twin = client.get(f"/api/care-circles/{cid}/digital-twin", headers=d_hdr).json()
    assert twin["latest_anc"] is None, f"Digital twin displayed stale 5-day-old ANC: {twin}"
    assert any("stale" in f.lower() for f in twin["factors"]), f"Missing stale ANC factor: {twin['factors']}"
    assert client.post(f"/api/clinician/cycles/{cyc_id}/clear", json={}, headers=d_hdr).status_code == 409

    # Vault & ER frontend must never show literal "0 unreadable"
    med_src = Path("frontend/js/medical.js").read_text(encoding="utf-8")
    assert 'b.unit === "unreadable"' in med_src or "unreadable" in med_src.lower()
