"""
Deterministic & report-driven cancer localization mapper.

Maps intake diagnoses (`cancer_type`, `diagnosis_summary`) and radiology/pathology
report text to the unified 3D multi-organ atlas (`anatomy_atlas.glb`) organ groups
and exact anatomical sub-meshes.
"""

from __future__ import annotations

import re
from typing import Optional

from backend.app.models.medical.care_circle import CancerLocalization
from backend.app.schemas.medical import CancerLocalizationOut
from backend.app.utils import ensure_utc, utc_now

# Ordered specific subsite rules: (target_organ, cancer_subsite, phrases, priority_weight)
SUBSITE_RULES: list[tuple[str, str, tuple[str, ...], int]] = [
    # 1. Lungs & Airways (`lungs`)
    ("lungs", "right_upper_lobe", ("right upper lobe", "right apical", "rul mass", "rul nodule", "apical right lung"), 10),
    ("lungs", "right_middle_lobe", ("right middle lobe", "right mid-zone", "right mid zone", "rml "), 10),
    ("lungs", "right_lower_lobe", ("right lower lobe", "right lung base", "right basal lung", "rll "), 10),
    ("lungs", "left_upper_lobe", ("left upper lobe", "left apical", "lingula", "lul "), 10),
    ("lungs", "left_lower_lobe", ("left lower lobe", "left lung base", "left basal lung", "lll "), 10),
    ("lungs", "trachea_bronchi", ("trachea", "mainstem bronchus", "endobronchial", "carina", "bronchial mass"), 9),
    # 2. Breast & Axilla (`breast`)
    ("breast", "left_breast_uoq", ("left breast upper outer", "left breast uoq", "left uoq", "left outer breast", "left axillary tail"), 10),
    ("breast", "left_breast_inner", ("left breast inner", "left upper inner", "left lower inner", "left medial breast"), 10),
    ("breast", "right_breast_uoq", ("right breast upper outer", "right breast uoq", "right uoq", "right outer breast", "right axillary tail"), 10),
    ("breast", "right_breast_inner", ("right breast inner", "right upper inner", "right lower inner", "right medial breast"), 10),
    ("breast", "axillary_lymph_nodes", ("axillary lymph", "axillary node", "sentinel lymph", "axillary adenopathy", "axilla"), 9),
    ("breast", "chest_port", ("port-a-cath", "port infection", "port site erythema", "subclavian port pocket", "venous port"), 4),
    # 3. Liver & Biliary (`liver`)
    ("liver", "right_hepatic_lobe", ("right hepatic lobe", "right lobe of the liver", "right lobe of liver", "right liver lobe", "segment v", "segment vi", "segment vii", "segment viii"), 10),
    ("liver", "left_hepatic_lobe", ("left hepatic lobe", "left lobe of the liver", "left lobe of liver", "left liver lobe", "segment ii", "segment iii", "segment iv"), 10),
    ("liver", "gallbladder_biliary", ("gallbladder", "cholangiocarcinoma", "biliary tract", "bile duct", "klatskin", "common hepatic duct"), 10),
    # 4. Stomach & Pancreas (`gi_upper`)
    ("gi_upper", "stomach_fundus_body", ("gastric fundus", "gastric body", "stomach body", "gastroesophageal", "ge junction", "gastric cardia"), 10),
    ("gi_upper", "stomach_antrum", ("gastric antrum", "pylorus", "pyloric", "antrum"), 10),
    ("gi_upper", "pancreas_head", ("pancreatic head", "head of pancreas", "head of the pancreas", "uncinate process", "ampullary"), 10),
    ("gi_upper", "pancreas_body_tail", ("pancreatic tail", "pancreatic body", "body of pancreas", "tail of pancreas", "distal pancreas"), 10),
    # 5. Colorectal (`colon`)
    ("colon", "ascending_colon", ("ascending colon", "cecum", "caecal", "cecal mass", "right hemicolon", "hepatic flexure"), 10),
    ("colon", "transverse_colon", ("transverse colon", "splenic flexure"), 10),
    ("colon", "descending_colon", ("descending colon", "left hemicolon"), 10),
    ("colon", "sigmoid_colon", ("sigmoid colon", "sigmoid", "rectosigmoid"), 10),
    ("colon", "rectum", ("rectum", "rectal mass", "rectal adenocarcinoma", "anal canal", "low anterior"), 10),
    # 6. Kidneys & Pelvic (`pelvic_gu`)
    ("pelvic_gu", "kidney_left", ("left kidney", "left renal mass", "left renal cell"), 10),
    ("pelvic_gu", "kidney_right", ("right kidney", "right renal mass", "right renal cell"), 10),
    ("pelvic_gu", "bladder", ("bladder", "urothelial carcinoma"), 10),
    ("pelvic_gu", "prostate", ("prostate", "prostatic", "gleason score"), 10),
    ("pelvic_gu", "uterus_ovaries", ("uterus", "uterine", "endometri", "cervical cancer", "cervix", "ovarian", "ovary", "adnexal mass", "fallopian"), 10),
    # 7. Brain & Head/Neck (`neuro_hn`)
    ("neuro_hn", "brain_frontal", ("frontal lobe", "prefrontal"), 10),
    ("neuro_hn", "brain_temporal", ("temporal lobe",), 10),
    ("neuro_hn", "brain_parietal", ("parietal lobe",), 10),
    ("neuro_hn", "brain_occipital", ("occipital lobe",), 10),
    ("neuro_hn", "cerebellum", ("cerebell", "posterior fossa", "brainstem"), 10),
    ("neuro_hn", "thyroid", ("thyroid", "papillary thyroid", "follicular thyroid"), 10),
    ("neuro_hn", "cervical_lymph_nodes", ("cervical lymph", "neck node", "supraclavicular", "larynx", "oropharyn", "nasopharyn", "hypopharyn", "tongue", "tonsil", "head and neck"), 9),
    # 8. Hematologic (`hematologic`)
    ("hematologic", "spleen", ("splenomegaly", "splenic lesion", "spleen"), 8),
    ("hematologic", "lymphatic_chain", ("hodgkin", "non-hodgkin", "lymphoma", "lymphadenopathy", "mediastinal nodal", "leukemia", "myeloma", "hematologic", "bone marrow"), 8),
]

# Fallback broad organ keywords when no exact lobe/segment was stated
ORGAN_DEFAULT_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    ("lungs", "right_upper_lobe", ("nsclc", "sclc", "lung", "pulmonary", "thoracic", "mesothelioma", "bronchogenic")),
    ("breast", "left_breast_uoq", ("left breast",)),
    ("breast", "right_breast_uoq", ("right breast",)),
    ("breast", "left_breast_uoq", ("breast", "ductal", "lobular", "tnbc", "her2")),
    ("liver", "right_hepatic_lobe", ("hepatocellular", "hcc", "hepatic", "liver")),
    ("gi_upper", "stomach_fundus_body", ("gastric", "stomach", "esophageal", "esophagus")),
    ("gi_upper", "pancreas_head", ("pancrea", "pdac")),
    ("colon", "sigmoid_colon", ("colorectal", "colon", "crc", "bowel")),
    ("pelvic_gu", "kidney_right", ("renal", "kidney")),
    ("pelvic_gu", "uterus_ovaries", ("gynecologic", "ovarian", "endometrial", "cervical")),
    ("neuro_hn", "brain_frontal", ("glioblastoma", "glioma", "astrocytoma", "meningioma", "brain", "cns")),
    ("hematologic", "lymphatic_chain", ("leukemia", "lymphoma", "myeloma", "cml", "aml", "cll", "all", "blood cancer")),
]

PATHOLOGY_CONTEXT_WORDS = (
    "mass",
    "tumor",
    "tumour",
    "lesion",
    "carcinoma",
    "adenocarcinoma",
    "nodule",
    "opacity",
    "opacities",
    "malignan",
    "metastas",
    "regression",
    "biopsy",
    "diagnosis",
    "primary",
    "cancer",
    "neoplasm",
    "cm",
    "mm",
)

NEGATED_LINE_PREFIXES = ("no ", "without ", "negative for ", "absence of ", "unremarkable ")


def _extract_lesion_summary(text: str, diagnosis_hint: Optional[str] = None) -> Optional[str]:
    """Extract a concise clinical measurement or lesion summary sentence."""
    if text:
        lines = [re.sub(r"^(?:[\-\*\u2022]+\s*|\d{1,2}[\.\)]\s+)", "", ln).strip() for ln in re.split(r"[\r\n]+", text)]
        # Also split long single-line paragraphs into sentences
        candidates: list[str] = []
        for ln in lines:
            if not ln:
                continue
            if len(ln) > 180:
                candidates.extend(s.strip() for s in re.split(r"(?<=[\.\;])\s+", ln) if s.strip())
            else:
                candidates.append(ln)

        best_line: Optional[str] = None
        best_score = -1
        for cand in candidates:
            low = cand.lower()
            if any(low.startswith(neg) for neg in NEGATED_LINE_PREFIXES):
                continue
            score = 0
            if re.search(r"\b\d+(?:\.\d+)?\s*(?:cm|mm)\b", low):
                score += 6
            if any(w in low for w in ("mass", "lesion", "tumor", "tumour", "nodule", "carcinoma", "adenocarcinoma")):
                score += 5
            if any(w in low for w in ("regression", "decreased", "increased", "enlarged", "primary", "biopsy")):
                score += 3
            if "port" in low and "well-positioned" in low:
                score -= 6
            if score > best_score and score >= 5:
                best_score = score
                best_line = cand
        if best_line:
            return best_line[:220]

    if diagnosis_hint and diagnosis_hint.strip():
        return diagnosis_hint.strip()[:220]
    return None


def _to_cm(val_str: str, unit: str) -> Optional[float]:
    try:
        val = float(val_str)
    except ValueError:
        return None
    if unit.lower() == "mm":
        val = val / 10.0
    if val < 0.1 or val > 40.0:
        return None
    return round(val, 2)


def _extract_tumor_sizes(text: str) -> tuple[Optional[float], Optional[float]]:
    """Extract (baseline_cm, current_cm) from radiology comparison sentences (e.g. '4.2 cm to 2.8 cm')."""
    if not text:
        return None, None
    # Pair pattern: "from 4.2 cm to 2.8 cm" / "4.2 cm -> 2.8 cm" / "35 mm to 22 mm"
    pair_re = re.compile(
        r"(?:from\s+)?(\d+(?:\.\d+)?)\s*(cm|mm)\s*(?:to|->|→)\s*(\d+(?:\.\d+)?)\s*(cm|mm)",
        re.IGNORECASE,
    )
    m = pair_re.search(text)
    if m:
        b = _to_cm(m.group(1), m.group(2))
        c = _to_cm(m.group(3), m.group(4))
        if b and c:
            return b, c

    # Fallback: single tumor/mass/lesion size mention
    single_re = re.compile(
        r"(\d+(?:\.\d+)?)\s*(cm|mm)\s+(?:[a-z]+\s+){0,4}(?:mass|lesion|tumor|tumour|nodule|carcinoma)",
        re.IGNORECASE,
    )
    sm = single_re.search(text)
    if sm:
        c = _to_cm(sm.group(1), sm.group(2))
        return None, c
    return None, None


def extract_cancer_localization(
    text: str = "",
    *,
    diagnosis_hint: Optional[str] = None,
    cancer_type_hint: Optional[str] = None,
    report_title: Optional[str] = None,
) -> Optional[CancerLocalization]:
    """Infer standardized target_organ + cancer_subsite + lesion_summary from report text or intake profile."""
    combined_parts = [p.strip() for p in (text or "", diagnosis_hint or "", cancer_type_hint or "", report_title or "") if p and p.strip()]
    if not combined_parts:
        return None

    body_lower = (text or "").lower()
    title_lower = (report_title or "").lower()
    circle_hint_lower = f"{cancer_type_hint or ''} {diagnosis_hint or ''}".lower()
    doc_lower = f"{title_lower} {body_lower}"

    # Split text into sentences/lines so uploaded imaging/pathology findings dominate generic circle hints
    segments = [s.strip().lower() for s in re.split(r"[\r\n\.;]+", text or "") if s.strip()]

    best_match: Optional[tuple[int, str, str]] = None
    for organ, subsite, phrases, base_weight in SUBSITE_RULES:
        score = 0
        for phrase in phrases:
            for seg in segments:
                if phrase in seg:
                    seg_score = base_weight + 4
                    if any(pw in seg for pw in PATHOLOGY_CONTEXT_WORDS):
                        seg_score += 5
                    if "well-positioned" in seg or "no large" in seg:
                        seg_score -= 8
                    score = max(score, seg_score)
            if phrase in title_lower:
                score = max(score, base_weight + 4)
            if phrase in circle_hint_lower and score == 0:
                score = base_weight
        if score > 0:
            if best_match is None or score > best_match[0]:
                best_match = (score, organ, subsite)

    target_organ: Optional[str] = None
    cancer_subsite: Optional[str] = None
    if best_match is not None and best_match[0] >= 5:
        _, target_organ, cancer_subsite = best_match
    else:
        for corpus in (doc_lower, circle_hint_lower):
            if not corpus.strip():
                continue
            for organ, default_sub, keywords in ORGAN_DEFAULT_RULES:
                if any(kw in corpus for kw in keywords):
                    target_organ = organ
                    cancer_subsite = default_sub
                    break
            if target_organ:
                break

    if not target_organ:
        return None

    lesion_summary = _extract_lesion_summary(text or "", diagnosis_hint or cancer_type_hint)
    baseline_cm, current_cm = _extract_tumor_sizes(text or lesion_summary or "")
    return CancerLocalization(
        target_organ=target_organ,
        cancer_subsite=cancer_subsite,
        lesion_summary=lesion_summary,
        baseline_cm=baseline_cm,
        current_cm=current_cm,
        source_report_title=(report_title.strip()[:160] if report_title and report_title.strip() else None),
        updated_at=utc_now(),
    )


def maybe_refresh_circle_localization(circle, report_title: str = "Care Profile") -> None:
    """Update circle.cancer_localization from intake/diagnosis hints if no specific scan owns it or organ changed."""
    loc = extract_cancer_localization(
        diagnosis_hint=getattr(circle, "diagnosis_summary", None),
        cancer_type_hint=getattr(circle, "cancer_type", None),
        report_title=report_title,
    )
    if loc is None:
        return
    cur = getattr(circle, "cancer_localization", None)
    if (
        cur is None
        or not getattr(cur, "target_organ", None)
        or getattr(cur, "source_report_title", None) in (None, "Care Profile", "Hospital Intake")
        or getattr(cur, "target_organ", None) != loc.target_organ
    ):
        circle.cancer_localization = loc


def localization_to_out(loc: Optional[CancerLocalization]) -> Optional[CancerLocalizationOut]:
    """Convert embedded CancerLocalization model to API response schema."""
    if loc is None or not getattr(loc, "target_organ", None):
        return None
    return CancerLocalizationOut(
        target_organ=loc.target_organ,
        cancer_subsite=loc.cancer_subsite,
        lesion_summary=loc.lesion_summary,
        baseline_cm=getattr(loc, "baseline_cm", None),
        current_cm=getattr(loc, "current_cm", None),
        source_report_title=loc.source_report_title,
        updated_at=ensure_utc(loc.updated_at),
    )
