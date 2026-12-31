"""Structural verification for F-5 draft clinical threshold table (no live threshold edits)."""

from pathlib import Path

from backend.app.services.medical.clinician_service import CHEMO_CEILINGS
from backend.app.services.medical.report_service import BIOMARKER_RULES


DOC_PATH = Path("docs/F5_CLINICAL_THRESHOLDS_DRAFT.md")


def test_f5_draft_threshold_table_exists_and_is_marked_pending() -> None:
    assert DOC_PATH.is_file(), "F-5 draft threshold table markdown file must exist"
    text = DOC_PATH.read_text(encoding="utf-8")
    assert "PENDING ONCOLOGIST APPROVAL" in text
    assert "Live thresholds in code have NOT been changed" in text
    for col in ("Rule ID", "Guideline Citation Needed", "Oncologist Decision", "Approved By / Date"):
        assert col in text, f"Missing required approval column '{col}'"


def test_f5_draft_table_covers_all_live_biomarkers_and_chemo_ceilings() -> None:
    text = DOC_PATH.read_text(encoding="utf-8")
    for rule in BIOMARKER_RULES:
        name = rule[0]
        assert f"`{name}`" in text, f"Missing biomarker '{name}' in F-5 draft table"
    for drug, (caution, max_val, unit) in CHEMO_CEILINGS.items():
        assert f"`{drug}`" in text, f"Missing chemo ceiling drug '{drug}'"
        assert f"`{caution}`" in text and f"`{max_val}`" in text and f"`{unit}`" in text


def test_f5_live_thresholds_remain_unchanged_pending_approval() -> None:
    """Guardrail confirming live constants match pre-approval baseline verbatim."""
    bm_map = {r[0]: (r[2], r[4], r[5], r[6]) for r in BIOMARKER_RULES}
    assert bm_map["ANC"] == ("x10^9/L", 1.5, 8.0, 0.5)
    assert bm_map["Platelets"] == ("x10^9/L", 150.0, 450.0, 30.0)
    assert bm_map["Creatinine"] == ("mg/dL", 0.6, 1.3, 3.0)
    assert CHEMO_CEILINGS["doxorubicin"] == (450.0, 550.0, "mg/m2")
    assert CHEMO_CEILINGS["bleomycin"] == (300.0, 400.0, "U")
