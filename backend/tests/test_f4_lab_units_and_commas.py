"""Regression tests for F-4: lab unit conversion, comma-grouped counts, missing/unknown units, and raw text preservation."""

from backend.app.services.medical.report_service import ReportService


def test_parse_biomarkers_converts_units_and_handles_commas() -> None:
    """Parser must extract value+unit together with commas and convert /cumm, cells/uL, and lakhs accurately."""
    text = (
        "WBC: 4,500 /cumm\n"
        "ANC: 300 /cumm\n"
        "Platelets: 1.5 lakhs/cumm\n"
        "Hemoglobin: 104 g/L\n"
        "Creatinine: 132.6 umol/L\n"
        "ALT: 42 U/L\n"
        "AST / ALT: 48 / 52 U/L\n"
        "SpO2: 97%\n"
    )
    items = {b.name: b for b in ReportService.parse_biomarkers(text)}

    wbc = items["WBC"]
    assert wbc.value == 4.5, f"Expected WBC 4.5 x10^9/L, got {wbc}"
    assert wbc.unit == "x10^9/L"
    assert wbc.flag == "normal"
    assert not wbc.needs_review
    assert "4,500" in (wbc.raw_text or "")

    anc = items["ANC"]
    assert anc.value == 0.3, f"Expected ANC 0.3 x10^9/L, got {anc}"
    assert anc.unit == "x10^9/L"
    assert anc.flag == "critical"
    assert not anc.needs_review
    assert "300" in (anc.raw_text or "")
    assert "/cumm" in (anc.raw_text or "").lower()

    plt = items["Platelets"]
    assert plt.value == 150.0, f"Expected Platelets 150.0 x10^9/L, got {plt}"
    assert plt.unit == "x10^9/L"
    assert plt.flag == "normal"
    assert "lakh" in (plt.raw_text or "").lower()

    hb = items["Hemoglobin"]
    assert hb.value == 10.4, f"Expected Hb 10.4 g/dL, got {hb}"
    assert hb.unit == "g/dL"
    assert hb.flag == "low"

    cr = items["Creatinine"]
    assert abs(cr.value - 1.5) < 0.05, f"Expected Creatinine ~1.5 mg/dL, got {cr}"
    assert cr.unit == "mg/dL"
    assert cr.flag == "high"

    alt = items["ALT"]
    assert alt.value == 42.0
    assert alt.flag == "normal"

    ast = items["AST"]
    assert ast.value == 48.0
    assert ast.flag == "high"
    assert not ast.needs_review

    spo2 = items["SpO2"]
    assert spo2.value == 97.0
    assert spo2.flag == "normal"


def test_parse_biomarkers_flags_missing_or_unknown_units_for_human_review() -> None:
    """Missing or unknown units must never be labeled normal/high/low/critical — mark needs_review."""
    text = (
        "ANC: 0.8\n"
        "WBC: 12.4 mystery_units\n"
        "Platelets: 88\n"
    )
    items = {b.name: b for b in ReportService.parse_biomarkers(text)}

    for marker in ("ANC", "WBC", "Platelets"):
        b = items[marker]
        assert b.needs_review is True, f"Expected {marker} to require human review: {b}"
        assert b.flag == "needs_review", f"Expected flag='needs_review' for {marker}, got {b.flag}"
        assert b.raw_text, f"Expected raw_text preserved for {marker}"
