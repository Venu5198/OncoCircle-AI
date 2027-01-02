"""Medical PDF/image report vault, biomarker extraction, and plain-language AI explainer."""

import io
import math
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

import aiofiles
from fastapi import HTTPException, UploadFile, status
from fastapi.responses import Response
from pypdf import PdfReader
from urllib.parse import quote

from backend.app.config import get_settings
from backend.app.services.crypto_service import decrypt_bytes, encrypt_bytes
from backend.app.models.medical.clinical_note import ClinicalOrder
from backend.app.models.medical.medical_report import BiomarkerItem, MedicalReport, SuggestedMedicationItem
from backend.app.models.medical.medication import Medication
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.user import User
from backend.app.schemas.medical import (
    BiomarkerCorrectionItem,
    BiomarkerOut,
    DocumentPreviewOut,
    MedicalReportOut,
    ReportCorrectRequest,
    ReportDismissRequest,
    ReportReleaseRequest,
    ReportReviewRequest,
    ReportVerificationConflictOut,
    ReportVerificationPreviewOut,
    ReportVerifyClearanceRequest,
    SuggestedMedicationOut,
)
from backend.app.services.agent.model_router import ModelRouter
from backend.app.services.medical.anatomy_localization import extract_cancer_localization, localization_to_out
from backend.app.services.medical.audit_service import AuditService
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.services.medical.document_extractor import (
    ExtractedChartData,
    extract_chart_fields_from_text,
    extract_from_document_async,
)
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager

ALLOWED_REPORT_MIMES = {
    "application/pdf",
    "text/plain",
    "text/csv",
    "text/markdown",
    "image/jpeg",
    "image/png",
    "image/webp",
}

# Deterministic biomarker patterns & adult oncology screening reference bands
# (name, label_regex, canonical_unit, ref_range, low, high, crit, unit_family)
_NUM_PAT = r"((?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)"
_UNIT_TAIL_PAT = r"(?:[ \t]*([^\r\n,;|()\[\]]{1,28}))?"
_OPT_ALIAS_PAT = r"(?:\s*\([A-Za-z0-9\s/.\-]{1,16}\))?"

BIOMARKER_SPECS = [
    ("WBC", r"(?:total\s+leu[ck]ocytes?(?:\s+count)?|tlc|wbc(?:\s+count)?|white\s+blood\s+cells?(?:\s+count)?)", "x10^9/L", "4.0 - 11.0", 4.0, 11.0, 1.5, "cell_count"),
    ("ANC", r"(?:anc|absolute\s+neutrophils?(?:\s+count)?)", "x10^9/L", "1.5 - 8.0", 1.5, 8.0, 0.5, "cell_count"),
    ("Hemoglobin", r"(?:h(?:ae|e)moglobin|hgb|hb)", "g/dL", "12.0 - 16.5", 12.0, 16.5, 7.5, "hgb"),
    ("Platelets", r"(?:platelets?(?:\s+count)?|plt(?:\s+count)?|thrombocytes?(?:\s+count)?)", "x10^9/L", "150 - 450", 150.0, 450.0, 30.0, "cell_count"),
    ("Creatinine", r"(?:serum\s+creatinine|s\.?\s*creatinine|creatinine|cr)", "mg/dL", "0.6 - 1.3", 0.6, 1.3, 3.0, "creatinine"),
    ("AST", r"(?:ast|sgot)(?:\s*/\s*alt)?", "U/L", "10 - 40", 10.0, 40.0, 200.0, "enzyme"),
    ("ALT", r"(?:alt|sgpt)", "U/L", "7 - 56", 7.0, 56.0, 200.0, "enzyme"),
    ("SpO2", r"(?:spo2|o2\s*sat|oxygen\s*saturation)", "%", "95 - 100", 95.0, 100.0, 90.0, "percent"),
    ("Bilirubin", r"(?:total\s+bilirubin|bilirubin|tbil)", "mg/dL", "0.1 - 1.2", 0.1, 1.2, 3.0, "bilirubin"),
    ("CEA", r"(?:cea)", "ng/mL", "0.0 - 3.0", 0.0, 3.0, 20.0, "ng_ml"),
    ("CA-125", r"(?:ca[\s\-]?125)", "U/mL", "0 - 35", 0.0, 35.0, 200.0, "u_ml"),
    ("PSA", r"(?:psa)", "ng/mL", "0.0 - 4.0", 0.0, 4.0, 20.0, "ng_ml"),
]


def _build_biomarker_pattern(name: str, label_re: str) -> str:
    if name == "AST":
        return rf"\b{label_re}{_OPT_ALIAS_PAT}\s*[:=\-]?\s*{_NUM_PAT}(?:[ \t]*/[ \t]*(?:(?:\d{{1,3}}(?:,\d{{2,3}})+|\d+)(?:\.\d+)?))?{_UNIT_TAIL_PAT}"
    if name == "ALT":
        return rf"\b{label_re}{_OPT_ALIAS_PAT}\s*[:=\-]?\s*(?:(?:\d{{1,3}}(?:,\d{{2,3}})+|\d+)(?:\.\d+)?\s*/\s*)?{_NUM_PAT}{_UNIT_TAIL_PAT}"
    if name == "SpO2":
        return rf"\b{label_re}{_OPT_ALIAS_PAT}[^0-9\n]{{0,20}}(\d{{2,3}}(?:\.\d+)?)[ \t]*(%|percent)?"
    return rf"\b{label_re}{_OPT_ALIAS_PAT}\s*[:=\-]?\s*{_NUM_PAT}{_UNIT_TAIL_PAT}"


BIOMARKER_RULES = [
    (name, _build_biomarker_pattern(name, label_re), canonical_unit, ref_range, low, high, crit, family)
    for name, label_re, canonical_unit, ref_range, low, high, crit, family in BIOMARKER_SPECS
]

_KNOWN_UNREADABLE_TOK = (
    r"(?:n/?a|pending(?:\s+verification)?|unreadable|illegible|invalid|err(?:or)?|qns|"
    r"hemolyz\w*|haemolyz\w*|clotted|sample\s+lysed|lysed|not\s+done|seen\s+in\s+clumps|"
    r"blurred|rejected|\-{2,}|\?+|\*{2,})"
)

_BIOMARKER_FALLBACK_PATTERNS = [
    (
        name,
        re.compile(
            rf"\b{label_re}{_OPT_ALIAS_PAT}(?:[ \t]*[:=][ \t]*([^\r\n]{{0,48}})|[ \t]+-[ \t]+([^\r\n]{{0,48}})|[ \t]+({_KNOWN_UNREADABLE_TOK})\b)",
            re.IGNORECASE,
        ),
        ref_range,
    )
    for name, label_re, _canonical_unit, ref_range, _low, _high, _crit, _family in BIOMARKER_SPECS
]

# Known unit patterns mapped to (canonical_multiplier, normalized_label) ordered longest/most-specific first
_UNIT_CONVERSIONS: dict[str, list[tuple[re.Pattern[str], float]]] = {
    "cell_count": [
        (re.compile(r"^(?:lakhs?|lacs?)\s*(?:/\s*(?:cu\.?\s*mm|cumm|mm\^?3|[µμu]l))?\b", re.I), 100.0),
        (re.compile(r"^(?:thousand|k)\s*/\s*(?:cu\.?\s*mm|cumm|mm\^?3|[µμu]l|nl)\b", re.I), 1.0),
        (re.compile(r"^(?:x\s*)?10\^?3\s*/\s*(?:[µμu]l|cu\.?\s*mm|cumm|mm\^?3)\b", re.I), 1.0),
        (re.compile(r"^(?:x\s*)?1000\s*/\s*(?:cu\.?\s*mm|cumm|mm\^?3|[µμu]l)\b", re.I), 1.0),
        (re.compile(r"^(?:x\s*)?10\^?9\s*/\s*l\b", re.I), 1.0),
        (re.compile(r"^(?:×\s*)?10⁹\s*/\s*l\b", re.I), 1.0),
        (re.compile(r"^(?:x\s*)?10\^?6\s*/\s*l\b", re.I), 0.001),
        (re.compile(r"^cells?\s*/\s*(?:cu\.?\s*mm|cumm|mm\^?3|[µμu]l)\b", re.I), 0.001),
        (re.compile(r"^(?:per\s+)?(?:/\s*)?(?:cu\.?\s*mm|cumm|mm\^?3|[µμu]l)\b", re.I), 0.001),
        (re.compile(r"^/\s*nl\b", re.I), 1.0),
    ],
    "hgb": [
        (re.compile(r"^(?:gm?|grams?)\s*/\s*dl\b|^gm?\s*%", re.I), 1.0),
        (re.compile(r"^g\s*/\s*l\b", re.I), 0.1),
    ],
    "creatinine": [
        (re.compile(r"^mg\s*/\s*dl\b|^mg\s*%", re.I), 1.0),
        (re.compile(r"^(?:[µμu]|mc)mol\s*/\s*l\b", re.I), 1.0 / 88.4),
    ],
    "bilirubin": [
        (re.compile(r"^mg\s*/\s*dl\b|^mg\s*%", re.I), 1.0),
        (re.compile(r"^(?:[µμu]|mc)mol\s*/\s*l\b", re.I), 1.0 / 17.1),
    ],
    "enzyme": [
        (re.compile(r"^(?:i?u)\s*/\s*l\b", re.I), 1.0),
    ],
    "percent": [
        (re.compile(r"^(?:%|percent\b)", re.I), 1.0),
    ],
    "ng_ml": [
        (re.compile(r"^(?:ng\s*/\s*ml|[µμu]g\s*/\s*l)\b", re.I), 1.0),
    ],
    "u_ml": [
        (re.compile(r"^(?:i?u\s*/\s*ml|ku\s*/\s*l)\b", re.I), 1.0),
    ],
}

_NON_UNIT_WORDS = {
    "low", "high", "normal", "critical", "severe", "mild", "moderate", "borderline",
    "elevated", "decreased", "increased", "stable", "ref", "range", "nadir", "watch",
    "is", "was", "are", "at", "on", "in", "for", "and", "or", "the", "to", "from",
    "of", "with", "baseline", "pending", "held", "check", "flagged", "mildly",
}

HIGH_IS_ABNORMAL_BIOMARKERS = {"Creatinine", "AST", "ALT", "Bilirubin", "CEA", "CA-125", "PSA"}

NON_DIAGNOSTIC_DISCLAIMER = (
    "Informational support only — not a medical diagnosis. Always review lab results and treatment changes with your oncology team."
)


class ReportService:
    """Stores lab/pathology reports securely, extracts biomarkers, and explains findings safely."""

    def __init__(self) -> None:
        self.circle_service = CareCircleService()
        self.settings = get_settings()
        self.model_router = ModelRouter()

    @staticmethod
    def extract_text_from_bytes(raw_bytes: bytes, mime_type: str) -> str:
        if mime_type == "application/pdf":
            try:
                reader = PdfReader(io.BytesIO(raw_bytes))
                chunks = [page.extract_text() or "" for page in reader.pages[:20]]
                return "\n".join(chunks).strip()[:20000]
            except Exception:
                return ""
        if mime_type.startswith("text/"):
            return raw_bytes.decode("utf-8", errors="replace").strip()[:20000]
        if mime_type.startswith("image/"):
            try:
                from PIL import Image  # type: ignore[import-not-found]
                import pytesseract  # type: ignore[import-not-found]

                with Image.open(io.BytesIO(raw_bytes)) as img:
                    return (pytesseract.image_to_string(img) or "").strip()[:20000]
            except Exception:
                return ""
        return ""

    @staticmethod
    def _match_unit_conversion(family: str, tail: str) -> tuple[Optional[float], Optional[str], bool]:
        """Return (multiplier, raw_unit_str, is_unknown_unit) for the text immediately following a lab number."""
        cleaned = (tail or "").strip()
        if not cleaned:
            return None, None, False
        for pat, factor in _UNIT_CONVERSIONS.get(family, []):
            um = pat.match(cleaned)
            if um:
                return factor, um.group(0).strip(), False
        # Inspect first token to differentiate prose words ("low", "normal") from unrecognized units ("mystery_units")
        tok_m = re.match(r"^([A-Za-zµμ0-9^/%.\-_]+)", cleaned)
        if not tok_m:
            return None, None, False
        first_tok = tok_m.group(1)
        if first_tok.lower().strip(".:") in _NON_UNIT_WORDS:
            return None, None, False
        return None, first_tok, True

    @staticmethod
    def build_verified_biomarker(item: BiomarkerCorrectionItem) -> BiomarkerItem:
        """Convert and flag a clinician-corrected biomarker using the canonical spec table (never trusts caller flags)."""
        raw_name = (item.name or "").strip().lower()
        spec = next((s for s in BIOMARKER_SPECS if s[0].lower() == raw_name), None)
        if spec is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown biomarker name '{item.name}'.",
            )
        canon_name, _label_re, canonical_unit, ref_range, low, high, crit, family = spec
        if not math.isfinite(item.value) or item.value < 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid numeric value for {canon_name}.",
            )
        unit_clean = (item.unit or "").strip()
        factor, matched_unit, _is_unknown = ReportService._match_unit_conversion(family, unit_clean)
        if factor is None or not matched_unit:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Missing or unrecognized unit '{unit_clean}' for {canon_name}. Expected convertible unit for {canonical_unit}.",
            )
        val = round(item.value * factor, 3) if abs(factor - 1.0) > 1e-9 else item.value
        val = round(val, 2) if val >= 1.0 else round(val, 3)
        converted_from = matched_unit if abs(factor - 1.0) > 1e-9 else None
        flag = "normal"
        if canon_name in HIGH_IS_ABNORMAL_BIOMARKERS:
            if val >= crit:
                flag = "critical"
            elif val > high:
                flag = "high"
            elif low > 0 and val < low:
                flag = "low"
        else:
            if val <= crit:
                flag = "critical"
            elif val < low:
                flag = "low"
            elif val > high:
                flag = "high"
        return BiomarkerItem(
            name=canon_name,
            value=val,
            unit=canonical_unit,
            ref_range=ref_range,
            flag=flag,
            raw_text=f"{canon_name}: {item.value} {unit_clean} (clinician-verified)",
            raw_unit=matched_unit,
            converted_from_unit=converted_from,
            needs_review=False,
        )

    @staticmethod
    def parse_biomarkers(text: str) -> list[BiomarkerItem]:
        if not text:
            return []
        found: list[BiomarkerItem] = []
        for name, pattern, canonical_unit, ref_range, low, high, crit, family in BIOMARKER_RULES:
            m = re.search(pattern, text, flags=re.IGNORECASE)
            if not m:
                continue
            raw_num = (m.group(1) or "").replace(",", "")
            try:
                raw_val = float(raw_num)
            except ValueError:
                continue
            tail = m.group(2) if m.lastindex and m.lastindex >= 2 else ""
            factor, raw_unit, is_unknown = ReportService._match_unit_conversion(family, tail or "")
            # Build concise raw_text spanning label, raw number, and matched unit only
            num_end = m.end(1)
            if raw_unit:
                tail_start = m.start(2) if m.lastindex and m.lastindex >= 2 else num_end
                unit_pos = text.find(raw_unit, tail_start)
                raw_end = (unit_pos + len(raw_unit)) if unit_pos >= 0 else num_end
            else:
                raw_end = num_end
            raw_text = re.sub(r"\s+", " ", text[m.start():raw_end]).strip()

            if factor is None:
                found.append(
                    BiomarkerItem(
                        name=name,
                        value=raw_val,
                        unit=raw_unit or "unit missing",
                        ref_range=ref_range,
                        flag="needs_review",
                        raw_text=raw_text,
                        raw_unit=raw_unit,
                        converted_from_unit=None,
                        needs_review=True,
                    )
                )
                continue

            val = round(raw_val * factor, 3) if abs(factor - 1.0) > 1e-9 else raw_val
            # Clean trailing tiny float artifacts (e.g. 4.500 -> 4.5, 132.6/88.4 -> 1.5)
            val = round(val, 2) if val >= 1.0 else round(val, 3)
            converted_from = raw_unit if (raw_unit and abs(factor - 1.0) > 1e-9) else None

            flag = "normal"
            if name in HIGH_IS_ABNORMAL_BIOMARKERS:
                if val >= crit:
                    flag = "critical"
                elif val > high:
                    flag = "high"
                elif low > 0 and val < low:
                    flag = "low"
            else:
                if val <= crit:
                    flag = "critical"
                elif val < low:
                    flag = "low"
                elif val > high:
                    flag = "high"
            found.append(
                BiomarkerItem(
                    name=name,
                    value=val,
                    unit=canonical_unit,
                    ref_range=ref_range,
                    flag=flag,
                    raw_text=raw_text,
                    raw_unit=raw_unit,
                    converted_from_unit=converted_from,
                    needs_review=False,
                )
            )
        seen_names = {b.name for b in found}
        for cname, fb_pat, cref in _BIOMARKER_FALLBACK_PATTERNS:
            if cname in seen_names:
                continue
            um = fb_pat.search(text)
            if not um:
                continue
            seen_names.add(cname)
            raw_snippet = re.sub(r"\s+", " ", um.group(0)).strip()
            found.append(
                BiomarkerItem(
                    name=cname,
                    value=0.0,
                    unit="unreadable",
                    ref_range=cref,
                    flag="needs_review",
                    raw_text=raw_snippet,
                    raw_unit=None,
                    converted_from_unit=None,
                    needs_review=True,
                )
            )
        return found

    @staticmethod
    def grade_biomarker_ctcae(name: str, val: float) -> Optional[int]:
        """NCI CTCAE v5 deterministic grading (1-4) for core oncology hematology/organ labs."""
        if name == "ANC":
            if val < 0.5:
                return 4
            if val < 1.0:
                return 3
            if val < 1.5:
                return 2
            if val < 2.0:
                return 1
            return 0
        if name == "Platelets":
            if val < 25.0:
                return 4
            if val < 50.0:
                return 3
            if val < 75.0:
                return 2
            if val < 150.0:
                return 1
            return 0
        if name == "Hemoglobin":
            if val < 8.0:
                return 3
            if val < 10.0:
                return 2
            if val < 12.0:
                return 1
            return 0
        if name == "WBC":
            if val < 1.0:
                return 4
            if val < 2.0:
                return 3
            if val < 3.0:
                return 2
            if val < 4.0:
                return 1
            return 0
        if name in ("AST", "ALT"):
            # Upper limits of normal ~40-56 U/L -> G1 (>1-3x), G2 (>3-5x), G3 (>5-20x)
            uln = 40.0 if name == "AST" else 56.0
            if val > uln * 20:
                return 4
            if val > uln * 5:
                return 3
            if val > uln * 3:
                return 2
            if val > uln:
                return 1
            return 0
        if name == "Creatinine":
            if val > 3.9:
                return 3
            if val > 1.95:
                return 2
            if val > 1.3:
                return 1
            return 0
        if name == "SpO2":
            if val < 90.0:
                return 3
            if val < 95.0:
                return 1
            return 0
        if name == "Bilirubin":
            if val > 3.6:
                return 3
            if val > 1.8:
                return 2
            if val > 1.2:
                return 1
            return 0
        return None

    @staticmethod
    def compute_lab_deltas(
        reports_desc: list[MedicalReport],
        clinician_ids: Optional[set] = None,
    ) -> list[dict]:
        """Detect organ-safety upward trends / marrow drops across verified active trusted reports.
        Unverified patient/caregiver/admin uploads NEVER silently replace a verified low/abnormal value.
        """
        trusted = [
            r
            for r in reports_desc
            if getattr(r, "record_status", "active") == "active"
            and not getattr(r, "needs_parsing_review", False)
        ]
        verified = [r for r in trusted if ReportService.is_verified_by_clinician(r, clinician_ids)]
        unverified = [r for r in trusted if not ReportService.is_verified_by_clinician(r, clinician_ids)]
        warnings: list[dict] = []
        if len(verified) >= 2:
            ordered = sorted(verified, key=lambda r: ensure_utc(r.report_date) or utc_now())
            latest = ordered[-1]
            prev = ordered[-2]
            prev_map = {b.name: b for b in prev.biomarkers}
            for cur in latest.biomarkers:
                if getattr(cur, "needs_review", False) or cur.flag == "needs_review":
                    continue
                p = prev_map.get(cur.name)
                if p is None or p.value <= 0 or getattr(p, "needs_review", False) or p.flag == "needs_review":
                    continue
                pct = round(((cur.value - p.value) / p.value) * 100.0, 1)
                if cur.name in HIGH_IS_ABNORMAL_BIOMARKERS and pct >= 25.0:
                    warnings.append({
                        "biomarker": cur.name,
                        "previous_value": p.value,
                        "current_value": cur.value,
                        "unit": cur.unit,
                        "pct_change": pct,
                        "direction": "up",
                        "message": f"{cur.name} rose +{pct}% ({p.value} → {cur.value} {cur.unit})",
                    })
                elif cur.name in ("ANC", "Platelets", "WBC", "Hemoglobin") and pct <= -25.0:
                    warnings.append({
                        "biomarker": cur.name,
                        "previous_value": p.value,
                        "current_value": cur.value,
                        "unit": cur.unit,
                        "pct_change": pct,
                        "direction": "down",
                        "message": f"{cur.name} dropped {pct}% ({p.value} → {cur.value} {cur.unit})",
                    })
        # Surface warnings when a newer unverified normal result would mask a verified abnormal result
        if verified and unverified:
            ver_sorted = sorted(verified, key=lambda r: ensure_utc(r.report_date) or utc_now(), reverse=True)
            ver_latest = ver_sorted[0]
            ver_dt = ensure_utc(ver_latest.report_date) or utc_now()
            ver_map = {
                b.name: b
                for b in ver_latest.biomarkers
                if not (getattr(b, "needs_review", False) or b.flag == "needs_review")
            }
            for urep in sorted(unverified, key=lambda r: ensure_utc(r.report_date) or utc_now(), reverse=True):
                udt = ensure_utc(urep.report_date) or utc_now()
                if udt < ver_dt:
                    continue
                for ub in urep.biomarkers:
                    if getattr(ub, "needs_review", False) or ub.flag == "needs_review":
                        continue
                    vb = ver_map.get(ub.name)
                    if vb is not None and vb.flag in ("low", "critical", "high") and ub.flag == "normal":
                        pct = round(((ub.value - vb.value) / vb.value) * 100.0, 1) if vb.value > 0 else 0.0
                        warnings.append({
                            "biomarker": ub.name,
                            "previous_value": vb.value,
                            "current_value": ub.value,
                            "unit": ub.unit or vb.unit,
                            "pct_change": pct,
                            "direction": "up" if ub.value >= vb.value else "down",
                            "message": (
                                f"Unverified normal {ub.name} ({ub.value} {ub.unit or vb.unit}) from '{urep.title}' "
                                f"does not replace verified {vb.flag} {vb.value} {vb.unit} ('{ver_latest.title}')."
                            ),
                        })
        return warnings

    @staticmethod
    def extract_radiology_insights(text: str) -> tuple[list[str], list[str], list[str]]:
        """Extract calm patient-friendly imaging explanations, clinician alerts, and questions."""
        low = (text or "").lower()
        patient_notes: list[str] = []
        clinician_flags: list[str] = []
        extra_questions: list[str] = []

        if "partial interval regression" in low or ("decreased from" in low and "mass" in low) or "shrink" in low:
            patient_notes.append(
                "Good news on scan response: 'partial interval regression' means the treated area has shrunk compared with the earlier scan."
            )
        if "ground-glass" in low or "radiation pneumonitis" in low or "pneumonitis" in low:
            patient_notes.append(
                "Mild patchy lung inflammation ('ground-glass opacities' / early radiation pneumonitis) was noted — this can happen during chest radiation and is important for your care team to monitor."
            )
            clinician_flags.append("Pulmonary Check: Early radiation pneumonitis / ground-glass opacities noted on chest imaging")
            extra_questions.append(
                "My scan mentions patchy lung inflammation (early radiation pneumonitis) — what breathing or cough signs should I report right away?"
            )
        if "port tip" in low or "soft-tissue edema" in low or "subclavian" in low:
            patient_notes.append(
                "Your port catheter tip is positioned properly, with mild surrounding tissue swelling ('soft-tissue edema') that a nurse can inspect gently."
            )
            if "edema" in low:
                clinician_flags.append("Port Check: Mild soft-tissue edema noted around chest port pocket")
        if "no large pleural effusion" in low or "no pericardial" in low:
            patient_notes.append(
                "Reassuringly, no large fluid buildup was seen around the lungs or heart."
            )
        return patient_notes, clinician_flags, extra_questions

    async def generate_plain_summary(
        self, title: str, category: str, text: str, biomarkers: list[BiomarkerItem]
    ) -> tuple[str, list[str]]:
        questions: list[str] = [
            "Are these numbers in a safe range to proceed with my next scheduled treatment cycle?",
            "Do any flagged counts require preventive precautions against infection or fatigue?",
            "Should any supportive medications or dietary hydration habits be adjusted based on this report?",
        ]
        rad_patient_notes, _, rad_questions = self.extract_radiology_insights(text)
        for q in reversed(rad_questions):
            if q not in questions:
                questions.insert(0, q)
        if any(b.name == "Creatinine" and b.flag in ("high", "critical") for b in biomarkers):
            questions.insert(0, "My kidney lab (Creatinine) is mildly elevated — do we need extra hydration or a chemotherapy dose adjustment?")
        if any(b.name == "ANC" and b.flag in ("low", "critical") for b in biomarkers):
            questions.insert(0, "My neutrophil count (ANC) appears low — what fever or infection precautions should I follow right now?")

        if not text and not biomarkers:
            return (
                f"Stored {category.upper()} report '{title}'. This uploaded file is saved securely for your care team; "
                "no embedded text was detected to summarize automatically.",
                questions,
            )

        if self.model_router.is_llm_configured():
            biomarker_lines = "\n".join(
                f"- {b.name}: {b.value} {b.unit} (ref {b.ref_range}, status={b.flag})" for b in biomarkers
            )
            prompt = (
                "You are OncoGuide AI explaining a cancer patient's report in calm, empathetic, plain language.\n"
                "STRICT CLINICAL RULES:\n"
                "1. NEVER diagnose cancer progression or prescribe/change medication doses.\n"
                "2. Translate medical phrasing (such as 'partial interval regression' -> tumor shrinkage, 'ground-glass opacities' -> mild lung inflammation) into reassuring everyday language.\n"
                "3. Keep the summary concise (3-5 short sentences) and note to review findings with the oncology team.\n\n"
                f"Report Title: {title}\nCategory: {category}\n"
                f"Extracted Biomarkers:\n{biomarker_lines or 'None automatically parsed'}\n\n"
                f"Excerpt:\n{text[:3000]}"
            )
            try:
                reply = await self.model_router.complete(
                    [{"role": "user", "content": prompt}], tools=None
                )
                if reply.content and not reply.content.startswith("LLM request failed"):
                    return reply.content.strip(), questions
            except Exception:
                # Fall back cleanly to deterministic radiology/biomarker translation
                pass

        summary_sections: list[str] = []
        if rad_patient_notes:
            summary_sections.extend(rad_patient_notes)
        if biomarkers:
            trusted_bm = [b for b in biomarkers if not (getattr(b, "needs_review", False) or b.flag == "needs_review")]
            review_bm = [b for b in biomarkers if (getattr(b, "needs_review", False) or b.flag == "needs_review")]
            if trusted_bm:
                parts = [f"{b.name} is {b.value} {b.unit} ({b.flag}, ref {b.ref_range})" for b in trusted_bm]
                summary_sections.append("Lab values: " + "; ".join(parts) + ".")
            if review_bm:
                summary_sections.append(
                    "Needs human review (missing/unknown unit or unreadable): "
                    + ", ".join(b.raw_text or b.name for b in review_bm)
                    + "."
                )
        if summary_sections:
            summary = " ".join(summary_sections) + " Informational support only — confirm all findings with your oncology team."
        else:
            snippet = " ".join(text.split())[:260]
            summary = f"Extracted preview from '{title}': {snippet}"
        return summary, questions

    HELD_PATIENT_MESSAGE = "Your doctor will explain this"
    HELD_TITLE_PLACEHOLDER = "Report pending doctor review"
    HELD_URGENT_CALL_TITLE = "Urgent update — please call your oncology care team"
    HELD_URGENT_CALL_DETAILS = (
        "Your care team received an important update and wants to speak with you right away. "
        "Please call your clinic now. Your doctor will explain this result."
    )

    @staticmethod
    def _is_report_held(rep: MedicalReport) -> bool:
        return bool(getattr(rep, "hold_for_clinician_review", False)) and not getattr(rep, "released_to_patient_at", None)

    @staticmethod
    def is_verified_by_clinician(rep: MedicalReport, clinician_ids: Optional[set] = None) -> bool:
        ver_at = getattr(rep, "verified_at", None)
        ver_by = getattr(rep, "verified_by_id", None)
        if ver_at is not None and ver_by is not None:
            return True if clinician_ids is None else (ver_by in clinician_ids)
        up_role = getattr(rep, "uploaded_by_role", None)
        up_by = getattr(rep, "uploaded_by_id", None)
        if up_role == "clinician" and up_by is not None:
            return True if clinician_ids is None else (up_by in clinician_ids)
        return False

    @staticmethod
    def _is_patient_own_upload(rep: MedicalReport, viewer_user_id=None) -> bool:
        if viewer_user_id is None:
            return False
        return rep.uploaded_by_id == viewer_user_id and rep.uploaded_by_id == rep.patient_id

    @staticmethod
    def to_out(
        rep: MedicalReport,
        *,
        redact_for_patient: bool = False,
        viewer_user_id=None,
    ) -> MedicalReportOut:
        is_held = ReportService._is_report_held(rep)
        needs_parse_rev = bool(getattr(rep, "needs_parsing_review", False))
        should_redact = redact_for_patient and is_held
        own_upload = ReportService._is_patient_own_upload(rep, viewer_user_id)
        hide_identity = should_redact and not own_upload
        if should_redact:
            out_biomarkers = []
            out_summary = ReportService.HELD_PATIENT_MESSAGE
            out_questions = []
            out_loc = None
        elif needs_parse_rev:
            out_biomarkers = [
                BiomarkerOut(
                    name=b.name,
                    value=b.value,
                    unit=b.unit,
                    ref_range=b.ref_range,
                    flag="needs_review",
                    ctcae_grade=None,
                    raw_text=getattr(b, "raw_text", None),
                    raw_unit=getattr(b, "raw_unit", None),
                    converted_from_unit=getattr(b, "converted_from_unit", None),
                    needs_review=True,
                )
                for b in rep.biomarkers
            ]
            out_summary = (
                "Parsing review required — verify units and values against the original report before acting. "
                "Automated flags and summaries are withheld."
            )
            out_questions = []
            out_loc = None
        else:
            out_biomarkers = [
                BiomarkerOut(
                    **b.model_dump(),
                    ctcae_grade=(
                        None
                        if (getattr(b, "needs_review", False) or b.flag == "needs_review")
                        else ReportService.grade_biomarker_ctcae(b.name, b.value)
                    ),
                )
                for b in rep.biomarkers
            ]
            out_summary = rep.ai_plain_summary
            out_questions = rep.doctor_questions
            out_loc = localization_to_out(getattr(rep, "cancer_localization", None))
        return MedicalReportOut(
            id=str(rep.id),
            care_circle_id=str(rep.care_circle_id),
            patient_id=str(rep.patient_id),
            uploaded_by_id=str(rep.uploaded_by_id),
            title=ReportService.HELD_TITLE_PLACEHOLDER if hide_identity else rep.title,
            category="other" if hide_identity else rep.category,
            report_date=ensure_utc(rep.report_date) or utc_now(),
            original_filename="held-report" if hide_identity else rep.original_filename,
            mime_type="application/octet-stream" if hide_identity else rep.mime_type,
            size=0 if hide_identity else rep.size,
            extracted_text_preview="" if should_redact else rep.extracted_text[:400],
            biomarkers=out_biomarkers,
            ai_plain_summary=out_summary,
            doctor_questions=out_questions,
            cancer_localization=out_loc,
            auto_filled_fields={} if should_redact else dict(getattr(rep, "auto_filled_fields", None) or {}),
            suggested_medications=[] if should_redact else [
                SuggestedMedicationOut(**m.model_dump())
                for m in (getattr(rep, "suggested_medications", None) or [])
            ],
            suggested_discharge=None if should_redact else getattr(rep, "suggested_discharge", None),
            auto_actions=[] if should_redact else list(getattr(rep, "auto_actions", None) or []),
            reviewed_by_id=None if should_redact else (str(rep.reviewed_by_id) if rep.reviewed_by_id else None),
            reviewed_by_name=None if should_redact else rep.reviewed_by_name,
            reviewed_at=None if should_redact else (ensure_utc(rep.reviewed_at) if rep.reviewed_at else None),
            verified_by_id=None if should_redact else (str(rep.verified_by_id) if getattr(rep, "verified_by_id", None) else None),
            verified_by_name=None if should_redact else getattr(rep, "verified_by_name", None),
            verified_at=None if should_redact else ensure_utc(getattr(rep, "verified_at", None)),
            verification_note=None if should_redact else getattr(rep, "verification_note", None),
            is_verified_for_clearance=(False if should_redact else ReportService.is_verified_by_clinician(rep)),
            clinician_note=None if should_redact else rep.clinician_note,
            hold_for_clinician_review=is_held,
            is_own_upload=bool(own_upload),
            uploaded_by_role=None if hide_identity else getattr(rep, "uploaded_by_role", None),
            released_to_patient_at=ensure_utc(getattr(rep, "released_to_patient_at", None)),
            released_by_name=getattr(rep, "released_by_name", None),
            release_what_we_found=None if should_redact else getattr(rep, "release_what_we_found", None),
            release_what_it_means=None if should_redact else getattr(rep, "release_what_it_means", None),
            release_what_happens_next=None if should_redact else getattr(rep, "release_what_happens_next", None),
            release_when_to_call=None if should_redact else getattr(rep, "release_when_to_call", None),
            needs_parsing_review=False if should_redact else needs_parse_rev,
            parsing_review_note=None if should_redact else getattr(rep, "parsing_review_note", None),
            record_status=getattr(rep, "record_status", "active") or "active",
            dismissed_by_id=str(rep.dismissed_by_id) if getattr(rep, "dismissed_by_id", None) else None,
            dismissed_by_name=getattr(rep, "dismissed_by_name", None),
            dismissed_at=ensure_utc(getattr(rep, "dismissed_at", None)),
            dismiss_reason=None if should_redact else getattr(rep, "dismiss_reason", None),
            supersedes_report_id=str(rep.supersedes_report_id) if getattr(rep, "supersedes_report_id", None) else None,
            superseded_by_report_id=str(rep.superseded_by_report_id) if getattr(rep, "superseded_by_report_id", None) else None,
            corrected_by_id=str(rep.corrected_by_id) if getattr(rep, "corrected_by_id", None) else None,
            corrected_by_name=getattr(rep, "corrected_by_name", None),
            corrected_at=ensure_utc(getattr(rep, "corrected_at", None)),
            correction_reason=None if should_redact else getattr(rep, "correction_reason", None),
            patient_withdrawn_at=ensure_utc(getattr(rep, "patient_withdrawn_at", None)),
            patient_withdrawal_reason=None if hide_identity else getattr(rep, "patient_withdrawal_reason", None),
            disclaimer=rep.disclaimer,
            created_at=ensure_utc(rep.created_at) or utc_now(),
        )

    @staticmethod
    def suggest_title_and_category(filename: str) -> tuple[str, str]:
        """Derive a clean Document Title and best-guess category from an uploaded filename."""
        stem = Path(filename or "Clinical Report").stem
        clean_title = re.sub(r"[_\s]+", " ", stem).strip()[:160] or "Clinical Report"
        low = clean_title.lower()
        if any(k in low for k in ("path", "biops", "histo", "luad", "ebus", "cytol")):
            cat = "pathology"
        elif any(k in low for k in ("ct", "mri", "pet", "xray", "x-ray", "scan", "ultrasound", "usg", "imaging", "hrct")):
            cat = "imaging"
        elif any(k in low for k in ("cmp", "lft", "rft", "renal", "liver", "metabolic", "biochem")):
            cat = "cmp"
        elif any(k in low for k in ("disch", "summary", "daycare")):
            cat = "discharge"
        elif any(k in low for k in ("rx", "presc", "medic")):
            cat = "prescription"
        elif any(k in low for k in ("cbc", "hemat", "blood", "anc", "wbc")):
            cat = "cbc"
        else:
            cat = "other"
        return clean_title, cat

    async def preview_document(
        self,
        upload: UploadFile,
        *,
        notes: Optional[str] = None,
        current_user: Optional[User] = None,
    ) -> DocumentPreviewOut:
        """Parse file bytes in memory so staff sees extracted fields before saving (staff only)."""
        if current_user is not None and current_user.role not in ("clinician", "hospital_admin"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only clinicians or hospital staff may preview automated report extraction.",
            )
        mime = (upload.content_type or "application/octet-stream").split(";")[0].strip().lower()
        if mime not in ALLOWED_REPORT_MIMES:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Report must be PDF, text, CSV, JPEG, PNG, or WEBP",
            )
        raw = await upload.read(self.settings.max_upload_size + 1)
        await upload.close()
        if not raw:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")
        if len(raw) > self.settings.max_upload_size:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="Report exceeds max upload size")

        sug_title, sug_cat = self.suggest_title_and_category(upload.filename or "report.pdf")
        text = self.extract_text_from_bytes(raw, mime)
        if notes and notes.strip():
            text = f"{text}\n{notes.strip()[:4000]}".strip()
        biomarkers = self.parse_biomarkers(text)
        extracted = extract_chart_fields_from_text(text, report_title=sug_title, category=sug_cat)
        localization = extract_cancer_localization(
            text,
            diagnosis_hint=extracted.diagnosis_summary,
            cancer_type_hint=extracted.cancer_type,
            report_title=sug_title,
        )
        return DocumentPreviewOut(
            suggested_title=sug_title,
            suggested_category=sug_cat,
            cancer_type=extracted.cancer_type,
            stage=extracted.stage,
            diagnosis_summary=extracted.diagnosis_summary,
            regimen_name=extracted.regimen_name,
            allergies=extracted.allergies,
            biomarkers=[
                BiomarkerOut(
                    **b.model_dump(),
                    ctcae_grade=(
                        None
                        if (getattr(b, "needs_review", False) or b.flag == "needs_review")
                        else self.grade_biomarker_ctcae(b.name, b.value)
                    ),
                )
                for b in biomarkers
            ],
            cancer_localization=localization_to_out(localization),
            suggested_medications=[
                SuggestedMedicationOut(
                    name=m.name,
                    dosage=m.dosage,
                    frequency_code=m.frequency_code,
                    schedule_times=m.schedule_times,
                    instructions=m.instructions,
                )
                for m in extracted.suggested_medications
            ],
            extracted_chars=len(text),
        )

    @staticmethod
    async def _apply_chart_auto_fill(
        circle,
        extracted: ExtractedChartData,
        current_user: User,
    ) -> dict[str, str]:
        """Fill ONLY blank CareCircle intake fields (never overwrites confirmed chart values)."""
        filled: dict[str, str] = {}
        scalar_updates = {
            "cancer_type": extracted.cancer_type,
            "stage": extracted.stage,
            "diagnosis_summary": extracted.diagnosis_summary,
            "emergency_contact_name": extracted.emergency_contact_name,
            "emergency_contact_phone": extracted.emergency_contact_phone,
        }
        dirty = False
        for field_name, candidate in scalar_updates.items():
            current_val = getattr(circle, field_name, None)
            if (not current_val or not str(current_val).strip()) and candidate:
                setattr(circle, field_name, candidate)
                filled[field_name] = candidate
                dirty = True

        if not getattr(circle, "allergies", None) and extracted.allergies:
            circle.allergies = extracted.allergies[:10]
            filled["allergies"] = ", ".join(circle.allergies)
            dirty = True

        if extracted.regimen_name:
            active_cycle_count = await TreatmentCycle.find(
                TreatmentCycle.care_circle_id == circle.id,
                TreatmentCycle.status == "active",
            ).count()
            if active_cycle_count == 0:
                cyc = TreatmentCycle(
                    care_circle_id=circle.id,
                    patient_id=circle.patient_id,
                    created_by_id=current_user.id,
                    modality="chemotherapy",
                    regimen_name=extracted.regimen_name[:120],
                    cycle_number=1,
                    total_cycles=6,
                )
                await cyc.insert()
                filled["regimen_name"] = extracted.regimen_name

        if dirty:
            circle.updated_at = utc_now()
        return filled

    @staticmethod
    async def _advance_matching_orders(circle_id, rep_id, category: str) -> list[str]:
        """Advance matching pending lab/imaging bookings to report_ready when their report lands."""
        if category == "imaging":
            target_types = ("imaging",)
        elif category in ("cbc", "cmp", "pathology"):
            target_types = ("lab",)
        else:
            return []
        pending = await ClinicalOrder.find(
            ClinicalOrder.care_circle_id == circle_id,
            {"order_type": {"$in": list(target_types)}},
            {"tracking_stage": {"$in": ["ordered", "scheduled", "sample_collected", "processing"]}},
        ).to_list()
        if not pending:
            return []
        now = utc_now()
        actions: list[str] = []
        for order in pending:
            order.tracking_stage = "report_ready"
            order.status = "completed"
            order.linked_report_id = rep_id
            order.completed_at = now
            order.updated_at = now
            await order.save()
            actions.append(f"Lab/Order Ready: {order.title}")
        return actions

    @staticmethod
    async def _handle_pre_chemo_safety_flags(
        circle,
        rep: MedicalReport,
        biomarkers: list[BiomarkerItem],
        hold_for_clinician_review: bool,
    ) -> list[str]:
        """Flag Creatinine > 1.3 or ANC < 1.5 / Platelets < 75 on pre-chemo clearance and alert clinicians."""
        flagged_labels: list[str] = []
        review_labels: list[str] = []
        for b in biomarkers:
            if getattr(b, "needs_review", False) or b.flag == "needs_review":
                review_labels.append(f"{b.name} ({b.raw_text or b.value})")
                continue
            if b.name == "ANC" and b.value < 1.5:
                flagged_labels.append(f"Low ANC {b.value} {b.unit}".strip())
            elif b.name == "Creatinine" and b.value > 1.3:
                flagged_labels.append(f"Elevated Creatinine {b.value} {b.unit}".strip())
            elif b.name == "Platelets" and b.value < 75.0:
                flagged_labels.append(f"Low Platelets {b.value} {b.unit}".strip())
            elif b.name == "WBC" and b.value < 2.0:
                flagged_labels.append(f"Low WBC {b.value} {b.unit}".strip())
        actions: list[str] = []
        if flagged_labels or review_labels:
            from backend.app.services.medical.clinician_service import ClinicianService

            for reg_name in await ClinicianService.revoke_cleared_cycles(circle.id):
                actions.append(f"Pre-Chemo Clearance reverted to PENDING ({reg_name})")

        if not flagged_labels:
            return [*actions, *[f"Needs human review (missing/unknown unit): {lbl}" for lbl in review_labels]]

        now = utc_now()
        actions.extend(f"Pre-Chemo Safety Flag ({rep.title}): {lbl}" for lbl in flagged_labels)

        title = f"Pre-Chemo Lab Alert: {', '.join(flagged_labels[:2])}"[:140]
        existing = await TriageAlert.find_one(
            TriageAlert.care_circle_id == circle.id,
            TriageAlert.status == "open",
            TriageAlert.title == title,
        )
        if existing is None:
            patient = await User.get(circle.patient_id)
            pat_name = patient.display_name if patient else "Patient"
            alert = TriageAlert(
                care_circle_id=circle.id,
                patient_id=circle.patient_id,
                patient_name=pat_name,
                triggered_by_id=rep.uploaded_by_id,
                source_type="symptom",
                severity="amber",
                title=title,
                details=f"Automated lab check on '{rep.title}': {'; '.join(flagged_labels)}.",
                snapshot={
                    "report_id": str(rep.id),
                    "flags": flagged_labels,
                    "held_for_clinician_review": bool(hold_for_clinician_review),
                },
                created_at=now,
            )
            await alert.insert()
            from backend.app.services.medical.clinician_service import ClinicianService

            await ClinicianService.invalidate_roster_cache_for_circle(circle)
            staff_recipients = [str(uid) for uid in circle.clinician_ids]
            if staff_recipients:
                await ws_manager.broadcast_to_users(
                    staff_recipients,
                    WSEventType.TRIAGE_ALERT,
                    {
                        "id": str(alert.id),
                        "care_circle_id": str(circle.id),
                        "patient_id": str(circle.patient_id),
                        "patient_name": pat_name,
                        "severity": "amber",
                        "title": title,
                        "details": alert.details,
                        "status": "open",
                        "created_at": alert.created_at.isoformat(),
                    },
                )
            pat_cg_recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids}]
            if pat_cg_recipients:
                if hold_for_clinician_review:
                    await ws_manager.broadcast_to_users(
                        pat_cg_recipients,
                        WSEventType.TRIAGE_ALERT,
                        {
                            "id": str(alert.id),
                            "care_circle_id": str(circle.id),
                            "patient_id": str(circle.patient_id),
                            "patient_name": pat_name,
                            "severity": "red",
                            "title": ReportService.HELD_URGENT_CALL_TITLE,
                            "details": ReportService.HELD_URGENT_CALL_DETAILS,
                            "snapshot": {"call_clinic": True, "held_for_clinician_review": True},
                            "status": "open",
                            "created_at": alert.created_at.isoformat(),
                        },
                    )
                else:
                    await ws_manager.broadcast_to_users(
                        pat_cg_recipients,
                        WSEventType.TRIAGE_ALERT,
                        {
                            "id": str(alert.id),
                            "care_circle_id": str(circle.id),
                            "patient_id": str(circle.patient_id),
                            "patient_name": pat_name,
                            "severity": "amber",
                            "title": title,
                            "details": alert.details,
                            "status": "open",
                            "created_at": alert.created_at.isoformat(),
                        },
                    )
        return actions

    async def sync_suggested_medications(
        self,
        current_user: User,
        report_id: str,
        *,
        ip_address: Optional[str] = None,
    ) -> dict[str, object]:
        """Convert extracted prescription/discharge medication suggestions into active schedule cards."""
        oid = parse_object_id(report_id, "report_id")
        rep = await MedicalReport.get(oid)
        if rep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        scope = "admin_intake" if current_user.role == "hospital_admin" else "meds"
        circle = await self.circle_service.require_access(
            current_user, str(rep.care_circle_id), scope=scope, audit_action="sync_report_meds", ip_address=ip_address
        )
        if ReportService._is_report_held(rep) and current_user.role in ("patient", "caregiver"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your doctor will explain this report before medications can be synced.",
            )
        suggestions = getattr(rep, "suggested_medications", None) or []
        if not suggestions:
            return {"status": "none", "created_count": 0, "created_names": []}
        existing = await Medication.find(
            Medication.care_circle_id == circle.id,
            Medication.active == True,  # noqa: E712
        ).to_list()
        existing_names = {m.name.strip().lower() for m in existing}
        created_names: list[str] = []
        for item in suggestions:
            if item.name.strip().lower() in existing_names:
                continue
            med = Medication(
                care_circle_id=circle.id,
                patient_id=circle.patient_id,
                created_by_id=current_user.id,
                name=item.name[:120],
                dosage=(item.dosage or "As directed")[:80],
                schedule_times=list(item.schedule_times or ["08:00"]),
                frequency_type="daily",
                instructions=(item.instructions or f"Synced from '{rep.title}'")[:300],
            )
            await med.insert()
            existing_names.add(item.name.strip().lower())
            created_names.append(med.name)
        if created_names:
            recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
            await ws_manager.broadcast_to_users(
                recipients,
                WSEventType.CLINICAL_UPDATED,
                {"care_circle_id": str(circle.id), "kind": "medications", "report_id": report_id},
            )
        return {"status": "synced", "created_count": len(created_names), "created_names": created_names}

    async def upload_report(
        self,
        current_user: User,
        circle_id: str,
        *,
        upload: UploadFile,
        title: str,
        category: str = "cbc",
        report_date: Optional[datetime] = None,
        notes: Optional[str] = None,
        hold_for_clinician_review: bool = True,
        ip_address: Optional[str] = None,
    ) -> MedicalReportOut:
        circle = await self.circle_service.require_access(
            current_user, circle_id, scope="reports", audit_action="upload_report", ip_address=ip_address
        )
        mime = (upload.content_type or "application/octet-stream").split(";")[0].strip().lower()
        if mime not in ALLOWED_REPORT_MIMES:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Report must be PDF, text, CSV, JPEG, PNG, or WEBP",
            )

        self.settings.reports_dir.mkdir(parents=True, exist_ok=True)
        orig_name = Path(upload.filename or "report.pdf").name[:180]
        ext = Path(orig_name).suffix.lower() or (".pdf" if mime == "application/pdf" else ".bin")
        stored_name = f"{uuid.uuid4().hex}{ext}"
        rel_path = f"reports/{stored_name}"
        root = self.settings.resolved_storage_path.resolve()
        disk_path = (root / rel_path).resolve()
        if not disk_path.is_relative_to(root):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path")

        buf = bytearray()
        try:
            while True:
                chunk = await upload.read(65536)
                if not chunk:
                    break
                if len(buf) + len(chunk) > self.settings.max_upload_size:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail="Report exceeds max upload size",
                    )
                buf.extend(chunk)
        finally:
            await upload.close()

        if len(buf) == 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded report file is empty")

        raw_plain = bytes(buf)
        encrypted_blob = encrypt_bytes(raw_plain, self.settings)
        try:
            async with aiofiles.open(disk_path, "wb") as f:
                await f.write(encrypted_blob)
        except Exception as exc:
            disk_path.unlink(missing_ok=True)
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed storing encrypted report") from exc

        extracted_text = self.extract_text_from_bytes(raw_plain, mime)
        if notes and notes.strip():
            clean_notes = notes.strip()[:10000]
            extracted_text = f"{extracted_text}\n{clean_notes}".strip()[:20000]
        biomarkers = self.parse_biomarkers(extracted_text)
        extracted_chart = await extract_from_document_async(
            self.model_router, title=title.strip(), category=category, text=extracted_text
        )
        auto_filled = await self._apply_chart_auto_fill(circle, extracted_chart, current_user)
        summary, questions = await self.generate_plain_summary(title.strip(), category, extracted_text, biomarkers)
        localization = extract_cancer_localization(
            extracted_text,
            diagnosis_hint=circle.diagnosis_summary or extracted_chart.diagnosis_summary,
            cancer_type_hint=circle.cancer_type or extracted_chart.cancer_type,
            report_title=title.strip(),
        )

        # Always enforce hold on upload regardless of caller supplying hold_for_clinician_review=false;
        # only an assigned clinician may release via /release using the 4 required fields.
        hold_requested_false = not bool(hold_for_clinician_review)
        hold_for_clinician_review = True
        now = utc_now()
        med_items = [
            SuggestedMedicationItem(
                name=m.name,
                dosage=m.dosage,
                frequency_code=m.frequency_code,
                schedule_times=m.schedule_times,
                instructions=m.instructions,
            )
            for m in extracted_chart.suggested_medications
        ]
        auto_actions: list[str] = []
        if hold_requested_false:
            auto_actions.append(
                "Hold enforced: uploaded reports remain held until an assigned clinician releases them with all four fields."
            )
        if auto_filled:
            auto_actions.append(f"Auto-filled blank chart fields: {', '.join(auto_filled.keys())}")
        if med_items:
            auto_actions.append(f"Extracted {len(med_items)} medication schedule(s) ready for 1-click sync")
        if extracted_chart.suggested_discharge:
            auto_actions.append("Extracted discharge summary highlights")

        review_items = [b for b in biomarkers if getattr(b, "needs_review", False) or b.flag == "needs_review"]
        needs_parsing_review = bool(review_items)
        parsing_review_note = (
            "Unit missing or unrecognized for: " + ", ".join(f"{b.name} ('{b.raw_text or b.value}')" for b in review_items) + ". Verify original PDF before acting."
            if review_items
            else None
        )
        if needs_parsing_review:
            auto_actions.append("Needs human review: one or more lab values had missing/unknown units")

        is_assigned_clin_upload = (
            getattr(current_user, "role", None) == "clinician" and current_user.id in circle.clinician_ids
        )
        rep = MedicalReport(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            uploaded_by_id=current_user.id,
            title=title.strip()[:160],
            category=category,  # type: ignore[arg-type]
            report_date=ensure_utc(report_date) or now,
            original_filename=orig_name,
            stored_filename=stored_name,
            mime_type=mime,
            size=len(buf),
            storage_path=rel_path,
            extracted_text=extracted_text,
            biomarkers=biomarkers,
            ai_plain_summary=summary,
            doctor_questions=questions,
            cancer_localization=localization,
            auto_filled_fields=auto_filled,
            suggested_medications=med_items,
            suggested_discharge=extracted_chart.suggested_discharge,
            auto_actions=auto_actions,
            verified_by_id=(current_user.id if is_assigned_clin_upload else None),
            verified_by_name=(current_user.display_name if is_assigned_clin_upload else None),
            verified_at=(now if is_assigned_clin_upload else None),
            hold_for_clinician_review=bool(hold_for_clinician_review),
            uploaded_by_role=getattr(current_user, "role", None),
            needs_parsing_review=needs_parsing_review,
            parsing_review_note=parsing_review_note,
            disclaimer=NON_DIAGNOSTIC_DISCLAIMER,
            created_at=now,
        )
        await rep.insert()

        order_actions = await self._advance_matching_orders(circle.id, rep.id, category)
        safety_actions = await self._handle_pre_chemo_safety_flags(
            circle, rep, biomarkers, bool(hold_for_clinician_review)
        )
        if order_actions or safety_actions:
            rep.auto_actions = [*auto_actions, *order_actions, *safety_actions]
            await rep.save()

        if not hold_for_clinician_review and (localization is not None or auto_filled):
            if localization is not None:
                circle.cancer_localization = localization
            circle.updated_at = now
            await circle.save()
        elif auto_filled:
            circle.updated_at = now
            await circle.save()
        out = self.to_out(rep)
        staff_recipients = [str(uid) for uid in circle.clinician_ids]
        patient_recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids}]
        if hold_for_clinician_review:
            if staff_recipients:
                await ws_manager.broadcast_to_users(staff_recipients, WSEventType.REPORT_ANALYZED, out.model_dump(mode="json"))
                await ws_manager.broadcast_to_users(
                    staff_recipients,
                    WSEventType.CLINICAL_UPDATED,
                    {"care_circle_id": str(circle.id), "kind": "report", "report_id": out.id},
                )
            redacted = self.to_out(rep, redact_for_patient=True, viewer_user_id=None)
            await ws_manager.broadcast_to_users(patient_recipients, WSEventType.REPORT_ANALYZED, redacted.model_dump(mode="json"))
        else:
            recipients = [*staff_recipients, *patient_recipients]
            await ws_manager.broadcast_to_users(recipients, WSEventType.REPORT_ANALYZED, out.model_dump(mode="json"))
            await ws_manager.broadcast_to_users(
                recipients,
                WSEventType.CLINICAL_UPDATED,
                {
                    "care_circle_id": str(circle.id),
                    "kind": "report",
                    "report_id": out.id,
                    "cancer_localization": out.cancer_localization.model_dump(mode="json") if out.cancer_localization else None,
                },
            )
        return self.to_out(
            rep,
            redact_for_patient=(current_user.role in ("patient", "caregiver")),
            viewer_user_id=current_user.id,
        )

    async def list_reports(
        self, current_user: User, circle_id: str, *, ip_address: Optional[str] = None
    ) -> list[MedicalReportOut]:
        circle = await self.circle_service.require_access(
            current_user, circle_id, scope="reports", audit_action="list_reports", ip_address=ip_address
        )
        rows = await MedicalReport.find(MedicalReport.care_circle_id == circle.id).sort("-report_date").to_list()
        redact = current_user.role in ("patient", "caregiver")
        return [self.to_out(r, redact_for_patient=redact, viewer_user_id=current_user.id) for r in rows]

    async def get_report_file(
        self, current_user: User, report_id: str, *, ip_address: Optional[str] = None
    ) -> tuple[Path, str, str]:
        oid = parse_object_id(report_id, "report_id")
        rep = await MedicalReport.get(oid)
        if rep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        await self.circle_service.require_access(
            current_user, str(rep.care_circle_id), scope="reports", audit_action="download_report", ip_address=ip_address
        )
        is_held = ReportService._is_report_held(rep)
        is_own_pat_upload = ReportService._is_patient_own_upload(rep, current_user.id)
        if is_held and current_user.role in ("patient", "caregiver") and not (
            current_user.role == "patient" and is_own_pat_upload
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your doctor will explain this report before it can be downloaded.",
            )
        root = self.settings.resolved_storage_path.resolve()
        disk_path = (root / rep.storage_path).resolve()
        if not disk_path.is_relative_to(root) or not disk_path.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report file missing")
        return disk_path, rep.mime_type, rep.original_filename

    async def get_report_file_bytes(
        self, current_user: User, report_id: str, *, ip_address: Optional[str] = None
    ) -> tuple[bytes, str, str]:
        disk_path, mime, orig_name = await self.get_report_file(current_user, report_id, ip_address=ip_address)
        plain = decrypt_bytes(disk_path.read_bytes(), self.settings)
        return plain, mime, orig_name

    @staticmethod
    def build_download_response(content: bytes, mime: str, filename: str) -> Response:
        safe_ascii = re.sub(r'[^A-Za-z0-9._ -]+', "_", filename or "report.pdf").strip() or "report.pdf"
        headers = {
            "Content-Disposition": f'inline; filename="{safe_ascii}"; filename*=UTF-8\'\'{quote(filename or safe_ascii)}',
            "X-Content-Type-Options": "nosniff",
        }
        return Response(content=content, media_type=mime, headers=headers)

    async def withdraw_report(
        self,
        current_user: User,
        report_id: str,
        *,
        reason: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> dict[str, str]:
        """Mark a patient's own upload as withdrawal-requested without removing it from safety checks."""
        oid = parse_object_id(report_id, "report_id")
        rep = await MedicalReport.get(oid)
        if rep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        circle = await self.circle_service.require_access(
            current_user, str(rep.care_circle_id), scope="reports", audit_action="request_withdraw_report", ip_address=ip_address
        )
        if current_user.role != "patient" or current_user.id != circle.patient_id or rep.uploaded_by_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patients and caregivers cannot delete or withdraw staff-uploaded or other users' reports.",
            )
        rec_status = getattr(rep, "record_status", "active") or "active"
        if (
            rec_status in ("dismissed", "superseded")
            or getattr(rep, "superseded_by_report_id", None) is not None
            or getattr(rep, "supersedes_report_id", None) is not None
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Dismissed, superseded, or corrected reports are retained for clinical audit and cannot be deleted or withdrawn.",
            )
        already_withdrawn = getattr(rep, "patient_withdrawn_at", None) is not None
        if not already_withdrawn:
            now = utc_now()
            rep.patient_withdrawn_at = now
            clean_reason = (reason or "").strip()[:500] or None
            rep.patient_withdrawal_reason = clean_reason
            await rep.save()
            await AuditService().record(
                actor_id=current_user.id,
                patient_id=circle.patient_id,
                care_circle_id=circle.id,
                action="patient_withdraw_report",
                resource_type="medical_report",
                resource_id=str(rep.id),
                reason=clean_reason,
                details={
                    "note": "Withdrawal requested by patient; report retained and remains active in clearance checks until clinician review.",
                },
                ip_address=ip_address,
            )
            from backend.app.services.medical.clinician_service import ClinicianService

            await ClinicianService.invalidate_roster_cache_for_circle(circle)
            recipients = [str(uid) for uid in {circle.patient_id, *circle.clinician_ids}]
            await ws_manager.broadcast_to_users(
                recipients,
                WSEventType.CLINICAL_UPDATED,
                {"care_circle_id": str(circle.id), "kind": "report_withdrawal_requested", "report_id": str(rep.id)},
            )
        return {
            "status": "withdrawal_requested",
            "report_id": report_id,
            "message": "Withdrawal requested — report stays in clinical safety checks until your doctor reviews or dismisses it.",
        }

    async def delete_report(
        self, current_user: User, report_id: str, *, ip_address: Optional[str] = None
    ) -> dict[str, str]:
        """Never permanently delete clinical reports.
        - Patients/caregivers get 403 on staff-uploaded or other users' reports (and caregivers on all reports).
        - Clinicians/staff get 409 directing them to Dismiss with a reason (record kept).
        - Patients calling DELETE on their own upload record a withdrawal request (record & clearance hold kept).
        """
        oid = parse_object_id(report_id, "report_id")
        rep = await MedicalReport.get(oid)
        if rep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        circle = await self.circle_service.require_access(
            current_user, str(rep.care_circle_id), scope="reports", audit_action="delete_report_attempt", ip_address=ip_address
        )
        role = current_user.role or "patient"
        if role in ("patient", "caregiver", "family"):
            if role == "patient" and current_user.id == circle.patient_id and rep.uploaded_by_id == current_user.id:
                return await self.withdraw_report(current_user, report_id, ip_address=ip_address)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patients and caregivers cannot delete or withdraw staff-uploaded or other users' reports.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Clinical reports cannot be permanently deleted. Use Dismiss with a reason to retain the record for audit.",
        )

    @staticmethod
    def _validate_release_fields(payload) -> tuple[str, str, str, str]:
        vals = {
            "What did we find?": (getattr(payload, "what_we_found", None) or "").strip(),
            "What does it mean for me?": (getattr(payload, "what_it_means", None) or "").strip(),
            "What happens next?": (getattr(payload, "what_happens_next", None) or "").strip(),
            "When should I call?": (getattr(payload, "when_to_call", None) or "").strip(),
        }
        missing = [label for label, v in vals.items() if not v]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="All four plain-language release fields are required: " + "; ".join(missing),
            )
        return (
            vals["What did we find?"][:1500],
            vals["What does it mean for me?"][:1500],
            vals["What happens next?"][:1500],
            vals["When should I call?"][:1500],
        )

    async def review_report(
        self,
        current_user: User,
        report_id: str,
        payload: ReportReviewRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> MedicalReportOut:
        oid = parse_object_id(report_id, "report_id")
        rep = await MedicalReport.get(oid)
        if rep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        if current_user.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician can mark a report reviewed",
            )
        circle = await self.circle_service.require_access(
            current_user, str(rep.care_circle_id), scope="reports", audit_action="review_report", ip_address=ip_address
        )
        if current_user.id not in circle.clinician_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician can mark a report reviewed",
            )
        if getattr(payload, "release_to_patient", False) and self._is_report_held(rep):
            return await self.release_report_to_patient(
                current_user,
                report_id,
                ReportReleaseRequest(
                    what_we_found=payload.what_we_found,
                    what_it_means=payload.what_it_means,
                    what_happens_next=payload.what_happens_next,
                    when_to_call=payload.when_to_call,
                    clinician_note=payload.clinician_note,
                ),
                ip_address=ip_address,
            )
        now = utc_now()
        rep.reviewed_by_id = current_user.id
        rep.reviewed_by_name = current_user.display_name
        rep.reviewed_at = now
        # NOTE: Marking a report "reviewed" does NOT verify it for pre-chemo clearance;
        # clinicians must use the separate /verify-for-clearance action after inspecting values & conflicts.
        if payload.clinician_note is not None:
            rep.clinician_note = payload.clinician_note.strip()[:1000] or None
        await rep.save()
        from backend.app.services.medical.clinician_service import ClinicianService

        await ClinicianService.invalidate_roster_cache_for_circle(circle)
        out = self.to_out(rep)
        staff_recipients = [str(uid) for uid in circle.clinician_ids]
        if staff_recipients:
            await ws_manager.broadcast_to_users(staff_recipients, WSEventType.REPORT_REVIEWED, out.model_dump(mode="json"))
        if not self._is_report_held(rep):
            pat_recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids}]
            if pat_recipients:
                await ws_manager.broadcast_to_users(pat_recipients, WSEventType.REPORT_REVIEWED, out.model_dump(mode="json"))
        return out

    @staticmethod
    async def _find_verification_conflicts(
        rep: MedicalReport, clinician_ids: set
    ) -> list[ReportVerificationConflictOut]:
        """Compare active biomarkers in `rep` against other active reports in the same circle."""
        others = await MedicalReport.find(
            {
                "care_circle_id": rep.care_circle_id,
                "_id": {"$ne": rep.id},
                "record_status": {"$nin": ["dismissed", "superseded"]},
            }
        ).sort("-report_date").limit(40).to_list()
        this_map = {
            b.name: b
            for b in (rep.biomarkers or [])
            if not (getattr(b, "needs_review", False) or b.flag == "needs_review")
        }
        conflicts: list[ReportVerificationConflictOut] = []
        for other in others:
            other_ver = ReportService.is_verified_by_clinician(other, clinician_ids)
            other_dt = ensure_utc(getattr(other, "report_date", None)) or ensure_utc(getattr(other, "created_at", None)) or utc_now()
            for ob in (other.biomarkers or []):
                tb = this_map.get(ob.name)
                if tb is None:
                    continue
                if getattr(ob, "needs_review", False) or ob.flag == "needs_review":
                    conflicts.append(
                        ReportVerificationConflictOut(
                            biomarker=ob.name,
                            this_value=float(tb.value),
                            this_unit=tb.unit or "",
                            this_flag=tb.flag,
                            other_report_id=str(other.id),
                            other_report_title=other.title,
                            other_report_date=other_dt,
                            other_verified=other_ver,
                            other_value=float(ob.value or 0.0),
                            other_unit=ob.unit or "",
                            other_flag="needs_review",
                            message=(
                                f"{ob.name}: other active report '{other.title}' ({other_dt.strftime('%Y-%m-%d')}) "
                                "is unreadable/needs parsing review."
                            ),
                        )
                    )
                    continue
                flag_diff = (tb.flag == "normal") != (ob.flag == "normal")
                critical_diff = (tb.flag in ("low", "critical") and ob.flag in ("high",)) or (
                    ob.flag in ("low", "critical") and tb.flag in ("high",)
                )
                if flag_diff or critical_diff:
                    ver_lbl = "verified" if other_ver else "unverified"
                    conflicts.append(
                        ReportVerificationConflictOut(
                            biomarker=ob.name,
                            this_value=float(tb.value),
                            this_unit=tb.unit or "",
                            this_flag=tb.flag,
                            other_report_id=str(other.id),
                            other_report_title=other.title,
                            other_report_date=other_dt,
                            other_verified=other_ver,
                            other_value=float(ob.value),
                            other_unit=ob.unit or "",
                            other_flag=ob.flag,
                            message=(
                                f"{ob.name}: this report is {tb.value} {tb.unit} ({tb.flag}) vs {ver_lbl} "
                                f"'{other.title}' ({other_dt.strftime('%Y-%m-%d')}): {ob.value} {ob.unit} ({ob.flag})."
                            ),
                        )
                    )
        return conflicts

    async def get_verification_preview(
        self,
        current_user: User,
        report_id: str,
        *,
        ip_address: Optional[str] = None,
    ) -> ReportVerificationPreviewOut:
        if get_settings().demo_mode:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Clearance verification is disabled in demo mode.",
            )
        if current_user.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may verify reports for clearance.",
            )
        oid = parse_object_id(report_id, "report_id")
        rep = await MedicalReport.get(oid)
        if rep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        circle = await self.circle_service.require_access(
            current_user, str(rep.care_circle_id), scope="reports", audit_action="preview_report_verification", ip_address=ip_address
        )
        if current_user.id not in circle.clinician_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may verify reports for clearance.",
            )
        clin_ids = set(circle.clinician_ids or [])
        conflicts = await self._find_verification_conflicts(rep, clin_ids)
        bms = [
            BiomarkerOut(
                **b.model_dump(),
                ctcae_grade=(
                    None
                    if (getattr(b, "needs_review", False) or b.flag == "needs_review")
                    else self.grade_biomarker_ctcae(b.name, b.value)
                ),
            )
            for b in (rep.biomarkers or [])
        ]
        return ReportVerificationPreviewOut(
            report_id=str(rep.id),
            title=rep.title,
            category=rep.category,
            report_date=ensure_utc(rep.report_date) or utc_now(),
            record_status=getattr(rep, "record_status", "active") or "active",
            needs_parsing_review=bool(getattr(rep, "needs_parsing_review", False)),
            parsing_review_note=getattr(rep, "parsing_review_note", None),
            patient_withdrawn_at=ensure_utc(getattr(rep, "patient_withdrawn_at", None)),
            is_verified_for_clearance=self.is_verified_by_clinician(rep, clin_ids),
            biomarkers=bms,
            conflicts=conflicts,
        )

    async def verify_report_for_clearance(
        self,
        current_user: User,
        report_id: str,
        payload: ReportVerifyClearanceRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> MedicalReportOut:
        if get_settings().demo_mode:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Clearance verification is disabled in demo mode.",
            )
        if current_user.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may verify reports for clearance.",
            )
        oid = parse_object_id(report_id, "report_id")
        rep = await MedicalReport.get(oid)
        if rep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        circle = await self.circle_service.require_access(
            current_user, str(rep.care_circle_id), scope="reports", audit_action="view_report_for_verification", ip_address=ip_address
        )
        if current_user.id not in circle.clinician_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may verify reports for clearance.",
            )
        if not payload.confirm:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Explicit confirmation is required to verify lab values for clearance.",
            )
        rec_status = getattr(rep, "record_status", "active") or "active"
        if rec_status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot verify a {rec_status} report for clearance.",
            )
        if getattr(rep, "needs_parsing_review", False):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot verify a report flagged for parsing/unit review — correct it against the original report first.",
            )
        if any(getattr(b, "needs_review", False) or b.flag == "needs_review" for b in (rep.biomarkers or [])):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot verify a report containing unreadable or unknown-unit biomarkers — correct it first.",
            )
        clin_ids = set(circle.clinician_ids or [])
        conflicts = await self._find_verification_conflicts(rep, clin_ids)
        clean_note = (payload.note or "").strip()[:1000]
        if conflicts and (not payload.acknowledge_conflicts or len(clean_note) < 3):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Conflicting lab results exist. Acknowledge conflicts and enter a verification note "
                    f"(>=3 chars) before confirming. Conflicts: {'; '.join(c.message for c in conflicts[:4])}"
                ),
            )
        now = utc_now()
        rep.verified_by_id = current_user.id
        rep.verified_by_name = current_user.display_name
        rep.verified_at = now
        rep.verification_note = clean_note or None
        await rep.save()
        await AuditService().record(
            actor_id=current_user.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="verify_report_for_clearance",
            resource_type="medical_report",
            resource_id=str(rep.id),
            reason=clean_note or None,
            details={
                "biomarkers": [{"name": b.name, "value": b.value, "unit": b.unit, "flag": b.flag} for b in (rep.biomarkers or [])],
                "conflicts_count": len(conflicts),
                "acknowledged_conflicts": bool(payload.acknowledge_conflicts),
            },
            ip_address=ip_address,
        )
        from backend.app.services.medical.clinician_service import ClinicianService

        await ClinicianService.invalidate_roster_cache_for_circle(circle)
        recipients = [str(uid) for uid in circle.clinician_ids]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "report_verified_for_clearance", "report_id": str(rep.id)},
        )
        return self.to_out(rep)

    async def release_report_to_patient(
        self,
        current_user: User,
        report_id: str,
        payload: ReportReleaseRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> MedicalReportOut:
        oid = parse_object_id(report_id, "report_id")
        rep = await MedicalReport.get(oid)
        if rep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        if current_user.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may release a report to the patient.",
            )
        circle = await self.circle_service.require_access(
            current_user, str(rep.care_circle_id), scope="reports", audit_action="view_report_for_release", ip_address=ip_address
        )
        if current_user.id not in circle.clinician_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may release a report to the patient.",
            )
        found, means, next_step, when_call = self._validate_release_fields(payload)
        now = utc_now()
        rep.release_what_we_found = found
        rep.release_what_it_means = means
        rep.release_what_happens_next = next_step
        rep.release_when_to_call = when_call
        rep.hold_for_clinician_review = False
        rep.released_to_patient_at = now
        rep.released_by_name = current_user.display_name
        rep.reviewed_by_id = current_user.id
        rep.reviewed_by_name = current_user.display_name
        rep.reviewed_at = now
        # NOTE: Releasing an explanation to the patient does NOT verify raw lab values for clearance.
        composed_note = (
            f"What we found: {found}\n"
            f"What it means: {means}\n"
            f"Next steps: {next_step}\n"
            f"When to call: {when_call}"
        )
        rep.clinician_note = (payload.clinician_note.strip()[:1000] if payload.clinician_note and payload.clinician_note.strip() else composed_note[:1000])
        if getattr(rep, "cancer_localization", None) is not None:
            circle.cancer_localization = rep.cancer_localization
            circle.updated_at = now
            await circle.save()
        await rep.save()
        await AuditService().record(
            actor_id=current_user.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="release_report",
            resource_type="medical_report",
            resource_id=str(rep.id),
            details={"fields_completed": ["what_we_found", "what_it_means", "what_happens_next", "when_to_call"]},
            ip_address=ip_address,
        )
        from backend.app.services.medical.clinician_service import ClinicianService

        await ClinicianService.invalidate_roster_cache_for_circle(circle)
        out = self.to_out(rep)
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(recipients, WSEventType.REPORT_REVIEWED, out.model_dump(mode="json"))
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "report_released", "report_id": out.id},
        )
        return out

    async def dismiss_report(
        self,
        current_user: User,
        report_id: str,
        payload: ReportDismissRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> MedicalReportOut:
        reason = (payload.reason or "").strip()
        if len(reason) < 3:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A reason (at least 3 characters) is required to dismiss a report.",
            )
        oid = parse_object_id(report_id, "report_id")
        rep = await MedicalReport.get(oid)
        if rep is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        if current_user.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may dismiss a report.",
            )
        circle = await self.circle_service.require_access(
            current_user, str(rep.care_circle_id), scope="reports", audit_action="view_report_for_dismiss", ip_address=ip_address
        )
        if current_user.id not in circle.clinician_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may dismiss a report.",
            )
        if (getattr(rep, "record_status", "active") or "active") != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Report is already {getattr(rep, 'record_status', 'inactive')} and cannot be dismissed again.",
            )
        now = utc_now()
        rep.record_status = "dismissed"
        rep.dismissed_by_id = current_user.id
        rep.dismissed_by_name = current_user.display_name
        rep.dismissed_at = now
        rep.dismiss_reason = reason[:1000]
        await rep.save()
        await AuditService().record(
            actor_id=current_user.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="dismiss_report",
            resource_type="medical_report",
            resource_id=str(rep.id),
            reason=reason[:1000],
            details={
                "original_title": rep.title,
                "previous_status": "active",
                "new_status": "dismissed",
            },
            ip_address=ip_address,
        )
        from backend.app.services.medical.clinician_service import ClinicianService

        await ClinicianService.invalidate_roster_cache_for_circle(circle)
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "report_dismissed", "report_id": str(rep.id)},
        )
        return self.to_out(rep)

    async def correct_report(
        self,
        current_user: User,
        report_id: str,
        payload: ReportCorrectRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> MedicalReportOut:
        reason = (payload.reason or "").strip()
        if len(reason) < 3:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A reason (at least 3 characters) is required to correct a report.",
            )
        oid = parse_object_id(report_id, "report_id")
        orig = await MedicalReport.get(oid)
        if orig is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
        if current_user.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may correct a report.",
            )
        circle = await self.circle_service.require_access(
            current_user, str(orig.care_circle_id), scope="reports", audit_action="view_report_for_correct", ip_address=ip_address
        )
        if current_user.id not in circle.clinician_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may correct a report.",
            )
        if (getattr(orig, "record_status", "active") or "active") != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Report is already {getattr(orig, 'record_status', 'inactive')} and cannot be corrected again.",
            )
        verified_items = [self.build_verified_biomarker(it) for it in payload.biomarkers]
        if payload.replace_all:
            merged = list(verified_items)
        else:
            verified_by_name = {b.name: b for b in verified_items}
            merged = []
            seen: set[str] = set()
            for old_b in orig.biomarkers:
                if old_b.name in verified_by_name:
                    merged.append(verified_by_name[old_b.name])
                    seen.add(old_b.name)
                else:
                    merged.append(old_b.model_copy())
                    seen.add(old_b.name)
            for new_b in verified_items:
                if new_b.name not in seen:
                    merged.append(new_b)
                    seen.add(new_b.name)

        still_review = [b for b in merged if getattr(b, "needs_review", False) or b.flag == "needs_review"]
        needs_parsing_review = bool(still_review)
        parsing_review_note = (
            "Unit missing or unrecognized for: "
            + ", ".join(f"{b.name} ('{b.raw_text or b.value}')" for b in still_review)
            + ". Verify original PDF before acting."
            if still_review
            else None
        )
        now = utc_now()
        orig_was_held = bool(getattr(orig, "hold_for_clinician_review", False)) and not getattr(orig, "released_to_patient_at", None)
        keep_held = orig_was_held
        trusted_bm = [b for b in merged if not (getattr(b, "needs_review", False) or b.flag == "needs_review")]
        summary_parts = [f"Clinician-verified correction of '{orig.title}' ({reason})."]
        if trusted_bm:
            summary_parts.append(
                "Lab values: " + "; ".join(f"{b.name} is {b.value} {b.unit} ({b.flag}, ref {b.ref_range})" for b in trusted_bm) + "."
            )
        if still_review:
            summary_parts.append(
                "Still awaiting verification: " + ", ".join(b.raw_text or b.name for b in still_review) + "."
            )
        summary = " ".join(summary_parts) + " " + NON_DIAGNOSTIC_DISCLAIMER
        preserved_date = ensure_utc(payload.report_date) or ensure_utc(orig.report_date) or now

        corrected = MedicalReport(
            care_circle_id=orig.care_circle_id,
            patient_id=orig.patient_id,
            uploaded_by_id=orig.uploaded_by_id,
            title=orig.title,
            category=orig.category,
            report_date=preserved_date,
            original_filename=orig.original_filename,
            stored_filename=orig.stored_filename,
            mime_type=orig.mime_type,
            size=orig.size,
            storage_path=orig.storage_path,
            extracted_text=orig.extracted_text,
            biomarkers=merged,
            ai_plain_summary=summary,
            doctor_questions=list(orig.doctor_questions or []),
            cancer_localization=orig.cancer_localization,
            auto_filled_fields=dict(getattr(orig, "auto_filled_fields", None) or {}),
            suggested_medications=list(getattr(orig, "suggested_medications", None) or []),
            suggested_discharge=getattr(orig, "suggested_discharge", None),
            auto_actions=[f"Clinician-verified correction by {current_user.display_name}: {reason}"],
            reviewed_by_id=current_user.id,
            reviewed_by_name=current_user.display_name,
            reviewed_at=now,
            verified_by_id=current_user.id,
            verified_by_name=current_user.display_name,
            verified_at=now,
            clinician_note=(payload.clinician_note.strip()[:1000] if payload.clinician_note and payload.clinician_note.strip() else reason[:1000]),
            hold_for_clinician_review=keep_held,
            uploaded_by_role=getattr(orig, "uploaded_by_role", None),
            released_to_patient_at=(None if keep_held else getattr(orig, "released_to_patient_at", None)),
            released_by_name=(None if keep_held else getattr(orig, "released_by_name", None)),
            needs_parsing_review=needs_parsing_review,
            parsing_review_note=parsing_review_note,
            record_status="active",
            supersedes_report_id=orig.id,
            corrected_by_id=current_user.id,
            corrected_by_name=current_user.display_name,
            corrected_at=now,
            correction_reason=reason[:1000],
            disclaimer=NON_DIAGNOSTIC_DISCLAIMER,
            created_at=now,
        )
        await corrected.insert()

        # Preserve original fields verbatim; only link supersession metadata
        orig.record_status = "superseded"
        orig.superseded_by_report_id = corrected.id
        orig.corrected_by_id = current_user.id
        orig.corrected_by_name = current_user.display_name
        orig.corrected_at = now
        orig.correction_reason = reason[:1000]
        await orig.save()

        safety_actions = await self._handle_pre_chemo_safety_flags(circle, corrected, merged, keep_held)
        if safety_actions:
            corrected.auto_actions = [*corrected.auto_actions, *safety_actions]
            await corrected.save()

        await AuditService().record(
            actor_id=current_user.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="correct_report",
            resource_type="medical_report",
            resource_id=str(orig.id),
            reason=reason[:1000],
            details={
                "original_report_id": str(orig.id),
                "corrected_report_id": str(corrected.id),
                "original_biomarkers": [b.model_dump() for b in orig.biomarkers],
                "corrected_biomarkers": [b.model_dump() for b in merged],
            },
            ip_address=ip_address,
        )
        from backend.app.services.medical.clinician_service import ClinicianService

        await ClinicianService.invalidate_roster_cache_for_circle(circle)
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {
                "care_circle_id": str(circle.id),
                "kind": "report_corrected",
                "original_report_id": str(orig.id),
                "report_id": str(corrected.id),
            },
        )
        return self.to_out(corrected)
