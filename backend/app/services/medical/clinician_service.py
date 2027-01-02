"""Clinician Workspace service (Waves 1-3): Urgency roster, clearance, CTCAE, calculators, SOAP AI, photos, cumulative doses, survivorship."""

import math
import re
from datetime import timedelta
from typing import Optional

from beanie import PydanticObjectId
from fastapi import HTTPException, status

from backend.app.config import get_settings
from backend.app.models.attachment import Attachment
from backend.app.models.medical.care_circle import CareCircle
from backend.app.models.medical.clinical_note import (
    ChemoDoseLog,
    ClinicalNote,
    ClinicalOrder,
    ClinicalPhoto,
    PainPin,
    SurveillanceItem,
)
from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.medical.symptom_log import SymptomLog
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.clinician import (
    AlertHandoffRequest,
    ChemoDoseCreateRequest,
    ChemoDoseLogOut,
    ClearanceAssessmentOut,
    LabFallbackWarningOut,
    ClinicalNoteCreateRequest,
    ClinicalNoteOut,
    ClinicalNoteUpdateRequest,
    ClinicalOrderCreateRequest,
    ClinicalOrderOut,
    ClinicalOrderUpdateRequest,
    ClinicalPhotoCreateRequest,
    ClinicalPhotoOut,
    ClinicianPatientDetailOut,
    CumulativeDrugSummaryOut,
    CycleClearRequest,
    CycleDeferRequest,
    DeterministicCalcOut,
    DeterministicCalcRequest,
    LabDeltaWarningOut,
    PainPinOut,
    PendingHeldReportOut,
    SoapDraftOut,
    SurveillanceCreateRequest,
    SurveillanceItemOut,
    SurveillanceUpdateRequest,
    UrgencyRosterItemOut,
    VitalsPointOut,
)
from backend.app.schemas.message import SendMessageRequest
from backend.app.services.agent.model_router import ModelRouter
from backend.app.services.medical.anatomy_localization import localization_to_out
from backend.app.services.medical.audit_service import AuditService
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.services.medical.medication_service import MedicationService
from backend.app.services.medical.report_service import ReportService
from backend.app.services.medical.triage_service import TriageService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager

CHEMO_CEILINGS: dict[str, tuple[float, float, str]] = {
    "doxorubicin": (450.0, 550.0, "mg/m2"),
    "epirubicin": (750.0, 900.0, "mg/m2"),
    "daunorubicin": (450.0, 600.0, "mg/m2"),
    "cisplatin": (300.0, 400.0, "mg/m2"),
    "oxaliplatin": (700.0, 850.0, "mg/m2"),
    "bleomycin": (300.0, 400.0, "U"),
}

# Known brand, salt, and formulation aliases mapped to canonical CHEMO_CEILINGS keys
CHEMO_DRUG_ALIASES: dict[str, str] = {
    "doxorubicin": "doxorubicin",
    "adriamycin": "doxorubicin",
    "rubex": "doxorubicin",
    "doxil": "doxorubicin",
    "caelyx": "doxorubicin",
    "myocet": "doxorubicin",
    "pld": "doxorubicin",
    "liposomal doxorubicin": "doxorubicin",
    "pegylated liposomal doxorubicin": "doxorubicin",
    "epirubicin": "epirubicin",
    "ellence": "epirubicin",
    "pharmorubicin": "epirubicin",
    "daunorubicin": "daunorubicin",
    "cerubidine": "daunorubicin",
    "daunoxome": "daunorubicin",
    "cisplatin": "cisplatin",
    "platinol": "cisplatin",
    "platinol aq": "cisplatin",
    "cddp": "cisplatin",
    "cis diamminedichloroplatinum": "cisplatin",
    "oxaliplatin": "oxaliplatin",
    "eloxatin": "oxaliplatin",
    "l ohp": "oxaliplatin",
    "bleomycin": "bleomycin",
    "blenoxane": "bleomycin",
}

_CHEMO_SALT_SUFFIX_RE = re.compile(
    r"\b(?:hcl|hydrochloride|sulfate|sulphate|sodium|mesylate|injectable|injection|infusion|iv|aqueous|aq)\b$",
    re.IGNORECASE,
)


def normalize_chemo_drug_name(raw_name: str) -> Optional[str]:
    """Return canonical CHEMO_CEILINGS key for known generic, brand, salt, or formulation names."""
    cleaned = re.sub(r"\([^)]*\)", " ", raw_name or "")
    cleaned = re.sub(r"[^a-zA-Z0-9\s]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    if not cleaned:
        return None
    if cleaned in CHEMO_DRUG_ALIASES:
        return CHEMO_DRUG_ALIASES[cleaned]
    stripped = cleaned
    while True:
        nxt = _CHEMO_SALT_SUFFIX_RE.sub("", stripped).strip()
        if nxt == stripped:
            break
        stripped = nxt
        if stripped in CHEMO_DRUG_ALIASES:
            return CHEMO_DRUG_ALIASES[stripped]
    return None


class ClinicianService:
    """Clinician-scoped multi-patient triage roster, clinical charts, calculators, and oncology trackers."""

    def __init__(self) -> None:
        self.user_repo = UserRepository()
        self.circle_service = CareCircleService()
        self.audit = AuditService()
        self.med_service = MedicationService()
        self.report_service = ReportService()
        self.triage_service = TriageService()
        self.model_router = ModelRouter()

    @staticmethod
    def _require_clinician_role(user: User) -> None:
        if user.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Clinician account role is required to access the Clinician Desk",
            )

    async def _require_assigned_circle(self, clinician: User, circle_id_str: str) -> CareCircle:
        self._require_clinician_role(clinician)
        cid = parse_object_id(circle_id_str, "care_circle_id")
        circle = await CareCircle.get(cid)
        if circle is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Care circle not found")
        if clinician.id not in circle.clinician_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not an assigned clinician for this Care Circle",
            )
        return circle

    def _cycle_day_info(self, cycle: Optional[TreatmentCycle]) -> tuple[Optional[str], Optional[int], Optional[int], bool]:
        if cycle is None or cycle.status != "active":
            return (cycle.regimen_name if cycle else None), None, (cycle.cycle_length_days if cycle else None), False
        cycle_out = self.med_service._to_cycle_out(cycle)
        in_nadir = cycle.modality == "chemotherapy" and (7 <= cycle_out.cycle_day <= 14)
        return cycle_out.regimen_name, cycle_out.cycle_day, cycle_out.cycle_length_days, in_nadir

    def _build_roster_item(
        self,
        circle: CareCircle,
        patient_name: str,
        *,
        patient_avatar: Optional[str] = None,
        open_alerts: list[TriageAlert],
        pending_reports: int,
        open_orders: int,
        latest_symptom: Optional[SymptomLog],
        active_cycle: Optional[TreatmentCycle],
    ) -> UrgencyRosterItemOut:
        open_red = sum(1 for a in open_alerts if a.severity == "red")
        open_amber = sum(1 for a in open_alerts if a.severity == "amber")
        handoff_count = sum(1 for a in open_alerts if getattr(a, "pinned_for_oncologist", False))
        regimen, cycle_day, cycle_len, in_nadir = self._cycle_day_info(active_cycle)
        latest_lvl = latest_symptom.triage_level if latest_symptom else None
        latest_ctcae = max((getattr(latest_symptom, "ctcae_grades", {}) or {}).values(), default=0) if latest_symptom else 0

        if open_red > 0 or latest_lvl == "red" or handoff_count > 0 or latest_ctcae >= 3:
            tier = "red"
        elif open_amber > 0 or pending_reports > 0 or in_nadir or latest_lvl == "amber":
            tier = "amber"
        else:
            tier = "green"

        score = (
            open_red * 100
            + handoff_count * 75
            + (20 if latest_ctcae >= 3 else 0)
            + (15 if latest_lvl == "red" else 0)
            + open_amber * 25
            + pending_reports * 10
            + (8 if in_nadir else 0)
            + open_orders
        )
        return UrgencyRosterItemOut(
            care_circle_id=str(circle.id),
            patient_id=str(circle.patient_id),
            patient_name=patient_name,
            patient_avatar=patient_avatar,
            cancer_type=circle.cancer_type,
            biological_sex=getattr(circle, "biological_sex", None),
            cancer_localization=localization_to_out(getattr(circle, "cancer_localization", None)),
            stage=circle.stage,
            urgency_tier=tier,
            urgency_score=score,
            open_red_alerts=open_red,
            open_amber_alerts=open_amber,
            handoff_alerts_count=handoff_count,
            pending_reports_count=pending_reports,
            open_orders_count=open_orders,
            max_ctcae_grade=latest_ctcae,
            latest_temp_c=latest_symptom.temperature_c if latest_symptom else None,
            latest_pain_score=latest_symptom.pain_score if latest_symptom else None,
            latest_spo2=latest_symptom.spo2 if latest_symptom else None,
            latest_triage_level=latest_lvl,
            latest_checkin_at=ensure_utc(latest_symptom.recorded_at) if latest_symptom else None,
            active_regimen=regimen,
            cycle_day=cycle_day,
            cycle_length_days=cycle_len,
            in_nadir_window=in_nadir,
            clinical_conversation_id=str(circle.clinical_conversation_id) if circle.clinical_conversation_id else None,
        )

    @staticmethod
    def _to_order_out(order: ClinicalOrder, ordered_by_name: str) -> ClinicalOrderOut:
        return ClinicalOrderOut(
            id=str(order.id),
            care_circle_id=str(order.care_circle_id),
            patient_id=str(order.patient_id),
            ordered_by_id=str(order.ordered_by_id),
            ordered_by_name=ordered_by_name,
            order_type=order.order_type,
            title=order.title,
            instructions=order.instructions,
            priority=order.priority,
            status=order.status,
            sample_mode=getattr(order, "sample_mode", "hospital_lab") or "hospital_lab",
            tracking_stage=getattr(order, "tracking_stage", "ordered") or "ordered",
            collection_slot_at=ensure_utc(getattr(order, "collection_slot_at", None)),
            collection_address=getattr(order, "collection_address", None),
            linked_report_id=str(order.linked_report_id) if getattr(order, "linked_report_id", None) else None,
            due_at=ensure_utc(order.due_at),
            completed_at=ensure_utc(order.completed_at),
            created_at=ensure_utc(order.created_at) or utc_now(),
            updated_at=ensure_utc(order.updated_at) or utc_now(),
        )

    @staticmethod
    def _to_note_out(note: ClinicalNote, author_name: str) -> ClinicalNoteOut:
        return ClinicalNoteOut(
            id=str(note.id),
            care_circle_id=str(note.care_circle_id),
            patient_id=str(note.patient_id),
            author_id=str(note.author_id),
            author_name=author_name,
            subjective=note.subjective,
            objective=note.objective,
            assessment=note.assessment,
            plan=note.plan,
            is_private=note.is_private,
            created_at=ensure_utc(note.created_at) or utc_now(),
            updated_at=ensure_utc(note.updated_at) or utc_now(),
        )

    @staticmethod
    def _latest_trusted_biomarker_entry(
        reports_desc: list[MedicalReport], biomarker_name: str
    ) -> tuple[Optional[float], Optional[str], Optional[bool]]:
        """Return (value, report_date_iso, is_stale) for newest mention; returns (None, None, None) if flagged for review."""
        limit_hours = int(get_settings().lab_max_age_hours)
        now = utc_now()
        for rep in reports_desc:
            if getattr(rep, "record_status", "active") in ("dismissed", "superseded"):
                continue
            mention = next((b for b in rep.biomarkers if b.name == biomarker_name), None)
            if mention is None:
                continue
            if getattr(rep, "needs_parsing_review", False):
                return None, None, None
            val = getattr(mention, "value", None)
            if (
                getattr(mention, "needs_review", False)
                or mention.flag == "needs_review"
                or val is None
                or not math.isfinite(float(val))
            ):
                return None, None, None
            rep_dt = ensure_utc(getattr(rep, "report_date", None)) or ensure_utc(getattr(rep, "created_at", None)) or now
            is_stale = ((now - rep_dt).total_seconds() / 3600.0) > limit_hours
            return float(val), rep_dt.isoformat(), is_stale
        return None, None, None

    @staticmethod
    def _latest_trusted_biomarker_value(
        reports_desc: list[MedicalReport], biomarker_name: str
    ) -> Optional[float]:
        """Return newest readable biomarker value; returns None if the newest mention is flagged for review (no older fallback)."""
        val, _dt, _stale = ClinicianService._latest_trusted_biomarker_entry(reports_desc, biomarker_name)
        return val

    @staticmethod
    def _collect_clearance_labs_detailed(
        reports_desc: list[MedicalReport],
        *,
        max_age_hours: Optional[int] = None,
        clinician_ids: Optional[set] = None,
    ) -> tuple[list[str], Optional[float], Optional[float], Optional[float], dict[str, object], int, list[LabFallbackWarningOut]]:
        """Return (blockers, anc_val, plt_val, creat_val, lab_dates, limit_hours, fallback_warnings).
        Only reports uploaded or verified by an assigned clinician can satisfy clearance.
        Unverified patient/caregiver/admin reports may ADD holds/warnings, never remove or shadow one.
        """
        from backend.app.services.medical.report_service import ReportService

        limit_hours = int(max_age_hours if max_age_hours is not None else get_settings().lab_max_age_hours)
        now = utc_now()
        blockers: list[str] = []
        unverified_holds: list[str] = []
        anc_val: Optional[float] = None
        plt_val: Optional[float] = None
        creat_val: Optional[float] = None
        lab_dates: dict[str, object] = {}
        lab_sources: dict[str, tuple[Optional[PydanticObjectId], str, object, float, str]] = {}
        skipped_reports: list[tuple[str, object, str, Optional[str], set[str]]] = []
        blocked_markers: set[str] = set()
        for rep in reports_desc:
            rep_dt = ensure_utc(getattr(rep, "report_date", None)) or ensure_utc(getattr(rep, "created_at", None)) or now
            rec_status = getattr(rep, "record_status", "active") or "active"
            if rec_status in ("dismissed", "superseded"):
                skip_markers = {
                    b.name for b in (rep.biomarkers or []) if b.name in ("ANC", "Platelets", "Creatinine")
                }
                if not skip_markers:
                    if rep.category == "cbc":
                        skip_markers = {"ANC", "Platelets"}
                    elif rep.category == "cmp":
                        skip_markers = {"Creatinine"}
                sup_by = getattr(rep, "superseded_by_report_id", None)
                skipped_reports.append((rep.title, rep_dt, rec_status, str(sup_by) if sup_by else None, skip_markers))
                continue
            is_verified = ReportService.is_verified_by_clinician(rep, clinician_ids)
            if not is_verified:
                # Unverified reports can NEVER satisfy clearance — they can only ADD holds/warnings
                if getattr(rep, "needs_parsing_review", False):
                    unverified_holds.append(
                        f"Unverified report '{rep.title}' is flagged for parsing/unit review — verify original PDF"
                    )
                    continue
                for b in rep.biomarkers:
                    val = getattr(b, "value", None)
                    unreadable = (
                        getattr(b, "needs_review", False)
                        or b.flag == "needs_review"
                        or val is None
                        or not math.isfinite(float(val))
                    )
                    if unreadable:
                        unverified_holds.append(
                            f"Unverified report '{rep.title}': {b.name} is unreadable or missing/unknown unit"
                        )
                    elif b.name == "ANC" and float(val) < 1.5:
                        unverified_holds.append(
                            f"Unverified report '{rep.title}' flags Low ANC {float(val)} x10^9/L (< 1.5 threshold) — awaiting clinician verification"
                        )
                    elif b.name == "Platelets" and float(val) < 75.0:
                        unverified_holds.append(
                            f"Unverified report '{rep.title}' flags Low Platelets {float(val)} x10^9/L (< 75 threshold) — awaiting clinician verification"
                        )
                continue
            if getattr(rep, "needs_parsing_review", False):
                blockers.append(
                    f"Report '{rep.title}' is flagged for parsing/unit review — excluded until verified"
                )
                if rep.biomarkers:
                    for b in rep.biomarkers:
                        if b.name == "ANC" and anc_val is None:
                            blocked_markers.add("ANC")
                        elif b.name == "Platelets" and plt_val is None:
                            blocked_markers.add("Platelets")
                        elif b.name == "Creatinine" and creat_val is None:
                            blocked_markers.add("Creatinine")
                        else:
                            blocked_markers.add(b.name)
                else:
                    if rep.category == "cbc":
                        if anc_val is None:
                            blocked_markers.add("ANC")
                        if plt_val is None:
                            blocked_markers.add("Platelets")
                    elif rep.category == "cmp" and creat_val is None:
                        blocked_markers.add("Creatinine")
                continue
            for b in rep.biomarkers:
                val = getattr(b, "value", None)
                unreadable = (
                    getattr(b, "needs_review", False)
                    or b.flag == "needs_review"
                    or val is None
                    or not math.isfinite(float(val))
                )
                if unreadable:
                    blockers.append(
                        f"{b.name} is unreadable or missing/unknown unit ({getattr(b, 'raw_text', None) or val})"
                    )
                    if b.name == "ANC" and anc_val is None:
                        blocked_markers.add("ANC")
                    elif b.name == "Platelets" and plt_val is None:
                        blocked_markers.add("Platelets")
                    elif b.name == "Creatinine" and creat_val is None:
                        blocked_markers.add("Creatinine")
                    continue
                if b.name == "ANC" and anc_val is None and "ANC" not in blocked_markers:
                    anc_val = float(val)
                    lab_dates["ANC"] = rep_dt
                    lab_sources["ANC"] = (rep.id, rep.title, rep_dt, float(val), b.unit or "x10^9/L")
                elif b.name == "Platelets" and plt_val is None and "Platelets" not in blocked_markers:
                    plt_val = float(val)
                    lab_dates["Platelets"] = rep_dt
                    lab_sources["Platelets"] = (rep.id, rep.title, rep_dt, float(val), b.unit or "x10^9/L")
                elif b.name == "Creatinine" and creat_val is None and "Creatinine" not in blocked_markers:
                    creat_val = float(val)
                    lab_dates["Creatinine"] = rep_dt
                    lab_sources["Creatinine"] = (rep.id, rep.title, rep_dt, float(val), b.unit or "mg/dL")
        blockers.extend(unverified_holds)
        if anc_val is None and "ANC" not in blocked_markers:
            blockers.append("Missing clinician-verified readable ANC value")
        if plt_val is None and "Platelets" not in blocked_markers:
            blockers.append("Missing clinician-verified readable Platelets value")
        if creat_val is None and "Creatinine" not in blocked_markers:
            blockers.append("Missing clinician-verified readable Creatinine value")
        for marker, m_val in (("ANC", anc_val), ("Platelets", plt_val), ("Creatinine", creat_val)):
            if m_val is None:
                continue
            m_dt = lab_dates.get(marker)
            if m_dt is None:
                continue
            age_hours = (now - m_dt).total_seconds() / 3600.0
            if age_hours > limit_hours:
                blockers.append(
                    f"{marker} is stale ({age_hours / 24.0:.1f}d / {int(round(age_hours))}h old, max {limit_hours}h — PENDING ONCOLOGIST APPROVAL)"
                )
        fallback_warnings: list[LabFallbackWarningOut] = []
        for marker in ("ANC", "Platelets", "Creatinine"):
            src = lab_sources.get(marker)
            if src is None:
                continue
            cur_id, cur_title, cur_dt, cur_val, cur_unit = src
            cur_id_str = str(cur_id) if cur_id else ""
            for skip_title, skip_dt, skip_status, skip_by_id, skip_markers in skipped_reports:
                if marker not in skip_markers:
                    continue
                is_newer_dismissed = skip_status == "dismissed" and skip_dt >= cur_dt
                is_newer_superseded_other = (
                    skip_status == "superseded" and skip_by_id != cur_id_str and skip_dt > cur_dt
                )
                if is_newer_dismissed or is_newer_superseded_other:
                    cur_dt_str = cur_dt.strftime("%Y-%m-%d")
                    skip_dt_str = skip_dt.strftime("%Y-%m-%d")
                    fallback_warnings.append(
                        LabFallbackWarningOut(
                            biomarker=marker,
                            current_value=cur_val,
                            current_unit=cur_unit,
                            current_report_title=cur_title,
                            current_report_date=cur_dt,
                            bypassed_report_title=skip_title,
                            bypassed_report_date=skip_dt,
                            bypassed_status=skip_status,  # type: ignore[arg-type]
                            message=(
                                f"Older {marker} lab is now current ({cur_val} {cur_unit} from '{cur_title}', {cur_dt_str}) "
                                f"because newer report '{skip_title}' ({skip_dt_str}) was {skip_status}. Verify before sign-off."
                            ),
                        )
                    )
                    break
        return blockers, anc_val, plt_val, creat_val, lab_dates, limit_hours, fallback_warnings

    @staticmethod
    def _collect_clearance_labs(
        reports_desc: list[MedicalReport],
        *,
        max_age_hours: Optional[int] = None,
    ) -> tuple[list[str], Optional[float], Optional[float], Optional[float], dict[str, object], int]:
        """Return (blockers, anc_val, plt_val, creat_val, lab_dates, limit_hours) checking readability, no-fallback, and per-lab max age."""
        blockers, anc_val, plt_val, creat_val, lab_dates, limit_hours, _fw = (
            ClinicianService._collect_clearance_labs_detailed(reports_desc, max_age_hours=max_age_hours)
        )
        return blockers, anc_val, plt_val, creat_val, lab_dates, limit_hours

    @staticmethod
    def _clearance_blocking_reasons(
        reports_desc: list[MedicalReport],
    ) -> tuple[list[str], Optional[float], Optional[float], Optional[float]]:
        """Return (blocking_reasons, anc_val, plt_val, creat_val) enforcing ANC/Platelets/Creatinine readability, no fallback, and max age."""
        blockers, anc_val, plt_val, creat_val, _lab_dates, _limit_hours = ClinicianService._collect_clearance_labs(reports_desc)
        return blockers, anc_val, plt_val, creat_val

    @staticmethod
    async def revoke_cleared_cycles(circle_id: PydanticObjectId) -> list[str]:
        """Revert any active cycle with clearance_status='cleared' back to 'pending' when a new hold condition arrives."""
        now = utc_now()
        active_cycles = await TreatmentCycle.find(
            TreatmentCycle.care_circle_id == circle_id,
            TreatmentCycle.status == "active",
            TreatmentCycle.clearance_status == "cleared",
        ).to_list()
        reverted: list[str] = []
        for cyc in active_cycles:
            cyc.clearance_status = "pending"
            cyc.cleared_by_id = None
            cyc.cleared_by_name = None
            cyc.cleared_at = None
            cyc.updated_at = now
            await cyc.save()
            reverted.append(cyc.regimen_name)
        return reverted

    @staticmethod
    def _evaluate_clearance_holds(
        reports_desc: list[MedicalReport],
        sym_docs: list[SymptomLog],
        open_alerts: list[TriageAlert],
        *,
        clinician_ids: Optional[set] = None,
    ) -> tuple[list[str], list[str], Optional[float], Optional[float], Optional[float], dict[str, object], int, bool, list[str], list[LabFallbackWarningOut]]:
        """Single source of truth computing hold_flags, review reasons, and fallback warnings (no thresholds altered)."""
        from backend.app.services.medical.report_service import ReportService

        reasons: list[str] = []
        hold_flags: list[str] = []
        blockers, anc_val, plt_val, creat_val, lab_dates, limit_hours, fallback_warnings = (
            ClinicianService._collect_clearance_labs_detailed(reports_desc, clinician_ids=clinician_ids)
        )
        hold_flags.extend(blockers)
        for fw in fallback_warnings:
            reasons.append(fw.message)

        trusted_reports = [
            r
            for r in reports_desc
            if getattr(r, "record_status", "active") == "active"
            and not getattr(r, "needs_parsing_review", False)
            and ReportService.is_verified_by_clinician(r, clinician_ids)
        ]
        if trusted_reports:
            if anc_val is not None and anc_val < 1.5:
                hold_flags.append(f"Low ANC {anc_val} x10^9/L (< 1.5 threshold)")
            if plt_val is not None and plt_val < 75.0:
                hold_flags.append(f"Low Platelets {plt_val} x10^9/L (< 75 threshold)")
            if creat_val is not None and creat_val > 1.3:
                reasons.append(f"Renal Check: Creatinine: {creat_val} mg/dL (high)")
            seen_labs: set[str] = {"ANC", "Platelets", "Creatinine"}
            for rep in trusted_reports:
                for b in rep.biomarkers:
                    if getattr(b, "needs_review", False) or b.flag == "needs_review":
                        continue
                    if b.name not in seen_labs and b.flag in ("critical", "high", "low"):
                        seen_labs.add(b.name)
                        reasons.append(f"{b.name}: {b.value} {b.unit} ({b.flag})")
            latest_rep = trusted_reports[0]
            from backend.app.services.medical.report_service import ReportService

            rep_text = getattr(latest_rep, "extracted_text", None) or getattr(latest_rep, "extracted_text_preview", "") or ""
            _, img_flags, _ = ReportService.extract_radiology_insights(
                f"{rep_text} {latest_rep.ai_plain_summary or ''}"
            )
            for fl in img_flags:
                if fl not in reasons:
                    reasons.append(fl)
            if latest_rep.reviewed_at is None:
                reasons.append(f"Latest lab/scan '{latest_rep.title}' awaits doctor review")
        elif not reports_desc:
            reasons.append("No recent CBC/CMP lab report uploaded yet")

        # PENDING ONCOLOGIST APPROVAL: Fever >= 38.0°C and CTCAE Grade >= 3 symptoms both hold for 48 hours from recorded_at.
        cutoff_48h = utc_now() - timedelta(hours=48)
        recent_syms = [s for s in sym_docs if (ensure_utc(s.recorded_at) or utc_now()) >= cutoff_48h]
        recent_fever = any(
            (s.temperature_c is not None and s.temperature_c >= 38.0) or "fever" in (s.red_flags or [])
            for s in recent_syms
        )
        if recent_fever:
            hold_flags.append("Fever >= 38.0°C reported within last 48h")

        g3_domains: list[str] = []
        for s in recent_syms:
            for dom, gr in (getattr(s, "ctcae_grades", {}) or {}).items():
                if gr >= 3 and f"{dom} (G{gr})" not in g3_domains:
                    g3_domains.append(f"{dom} (G{gr})")
        if g3_domains:
            hold_flags.append(f"CTCAE Grade >= 3 symptom(s): {', '.join(g3_domains)}")

        if any(a.severity == "red" for a in open_alerts):
            hold_flags.append("Active RED triage/SOS alert unresolved")

        return hold_flags, reasons, anc_val, plt_val, creat_val, lab_dates, limit_hours, recent_fever, g3_domains, fallback_warnings

    @staticmethod
    def _build_clearance_assessment(
        cycle: Optional[TreatmentCycle],
        reports_desc: list[MedicalReport],
        sym_docs: list[SymptomLog],
        open_alerts: list[TriageAlert],
        *,
        clinician_ids: Optional[set] = None,
    ) -> Optional[ClearanceAssessmentOut]:
        if cycle is None:
            return None
        (
            hold_flags,
            reasons,
            anc_val,
            plt_val,
            _creat_val,
            lab_dates,
            limit_hours,
            recent_fever,
            g3_domains,
            fallback_warnings,
        ) = ClinicianService._evaluate_clearance_holds(
            reports_desc, sym_docs, open_alerts, clinician_ids=clinician_ids
        )

        if hold_flags:
            advisory = "Hold Recommended"
            all_reasons = [*hold_flags, *reasons]
        elif reasons:
            advisory = "Review Needed"
            all_reasons = reasons
        else:
            advisory = "Ready for Doctor Sign-Off"
            all_reasons = ["All safety thresholds clear — awaiting explicit clinician sign-off"]

        raw_status = getattr(cycle, "clearance_status", "pending")
        safe_status = "pending" if (hold_flags and raw_status == "cleared") else raw_status

        return ClearanceAssessmentOut(
            cycle_id=str(cycle.id),
            regimen_name=cycle.regimen_name,
            cycle_number=cycle.cycle_number,
            status=cycle.status,
            clearance_status=safe_status,
            advisory_status=advisory,
            advisory_reasons=all_reasons,
            fallback_warnings=fallback_warnings,
            anc_value=anc_val,
            platelets_value=plt_val,
            lab_max_age_hours=limit_hours,
            lab_dates=lab_dates,
            recent_fever_48h=recent_fever,
            ctcae_grade_3_plus=g3_domains,
            cleared_by_name=(getattr(cycle, "cleared_by_name", None) if safe_status == "cleared" else None),
            cleared_at=(ensure_utc(getattr(cycle, "cleared_at", None)) if safe_status == "cleared" else None),
            defer_reason=getattr(cycle, "defer_reason", None),
        )

    @staticmethod
    def _summarize_cumulative_doses(logs: list[ChemoDoseLog]) -> list[CumulativeDrugSummaryOut]:
        # Key by (canonical_or_raw_key, unit) so mismatched units never silently sum into a ceiling
        totals: dict[tuple[str, str], dict] = {}
        for lg in logs:
            raw_name = lg.drug_name.strip()
            canon = normalize_chemo_drug_name(raw_name)
            unit = lg.unit
            if canon is not None:
                caut, max_c, std_unit = CHEMO_CEILINGS[canon]
                unit_mismatch = (unit != std_unit)
                group_key = (canon, unit)
                display = canon.capitalize()
            else:
                caut = max_c = None
                std_unit = unit
                unit_mismatch = False
                group_key = (raw_name.lower(), unit)
                display = raw_name
            bucket = totals.setdefault(
                group_key,
                {
                    "display_name": display,
                    "canonical": canon,
                    "unit": unit,
                    "std_unit": std_unit,
                    "caut": caut,
                    "max_c": max_c,
                    "unit_mismatch": unit_mismatch,
                    "total": 0.0,
                    "aliases": [],
                },
            )
            bucket["total"] += float(lg.actual_dose_mg_m2)
            if raw_name not in bucket["aliases"]:
                bucket["aliases"].append(raw_name)

        out: list[CumulativeDrugSummaryOut] = []
        for (_k, _u), b in sorted(totals.items(), key=lambda kv: (kv[1]["display_name"].lower(), kv[0][1])):
            total = b["total"]
            canon = b["canonical"]
            warning: Optional[str] = None
            pct: Optional[float] = None
            caut = b["caut"]
            max_c = b["max_c"]
            if canon is None:
                st = "unknown_drug"
                warning = "Unrecognized drug — no lifetime organ ceiling configured. Verify drug name/spelling or check limits manually."
            elif b["unit_mismatch"]:
                st = "unknown_drug"
                caut = max_c = None
                warning = (
                    f"Unit mismatch for {b['display_name']}: logged in '{b['unit']}', expected '{b['std_unit']}'. "
                    "Excluded from lifetime ceiling sum — verify and re-enter."
                )
            else:
                pct = round((total / max_c) * 100.0, 1) if max_c and max_c > 0 else None
                if max_c is not None and total >= max_c:
                    st = "ceiling_reached"
                elif caut is not None and total >= caut:
                    st = "caution"
                else:
                    st = "ok"
            out.append(
                CumulativeDrugSummaryOut(
                    drug_name=b["display_name"],
                    unit=b["unit"],
                    total_administered=round(total, 2),
                    caution_ceiling=caut,
                    max_ceiling=max_c,
                    pct_of_max=pct,
                    status=st,  # type: ignore[arg-type]
                    canonical_drug=canon,
                    warning=warning,
                    matched_aliases=sorted(b["aliases"]),
                )
            )
        return out

    @staticmethod
    def _to_surveillance_out(item: SurveillanceItem) -> SurveillanceItemOut:
        due = ensure_utc(item.due_at) or utc_now()
        st = item.status
        if st != "completed":
            now = utc_now()
            if due < now:
                st = "overdue"
            elif (due - now).days <= 14:
                st = "due"
        return SurveillanceItemOut(
            id=str(item.id),
            care_circle_id=str(item.care_circle_id),
            patient_id=str(item.patient_id),
            title=item.title,
            modality=item.modality,
            interval_months=item.interval_months,
            marker_name=item.marker_name,
            due_at=due,
            last_completed_at=ensure_utc(item.last_completed_at),
            status=st,
            notes=item.notes,
            created_at=ensure_utc(item.created_at) or utc_now(),
        )

    @staticmethod
    async def seed_default_surveillance_if_empty(
        circle_id: PydanticObjectId, patient_id: PydanticObjectId, actor_id: PydanticObjectId
    ) -> None:
        existing = await SurveillanceItem.find(SurveillanceItem.care_circle_id == circle_id).count()
        if existing > 0:
            return
        now = utc_now()
        defaults = [
            ("3-Month Post-Treatment CT / Restaging Scan", "scan", 3, None, now + timedelta(days=90)),
            ("3-Month Oncology Tumor Marker & CBC Draw", "blood_draw", 3, "CEA", now + timedelta(days=90)),
            ("6-Month Survivorship Follow-Up Exam", "exam", 6, None, now + timedelta(days=180)),
        ]
        for title, mod, months, marker, due_dt in defaults:
            await SurveillanceItem(
                care_circle_id=circle_id,
                patient_id=patient_id,
                created_by_id=actor_id,
                title=title,
                modality=mod,  # type: ignore[arg-type]
                interval_months=months,
                marker_name=marker,
                due_at=due_dt,
                status="upcoming",
                created_at=now,
                updated_at=now,
            ).insert()

    @staticmethod
    async def invalidate_roster_cache_for_circle(circle: CareCircle) -> None:
        from backend.app.database.redis_store import redis_store

        keys = [f"oncocircle:roster:{cid}" for cid in (circle.clinician_ids or [])]
        if keys:
            await redis_store.delete(*keys)

    async def get_urgency_roster(self, clinician: User) -> list[UrgencyRosterItemOut]:
        from backend.app.database.redis_store import redis_store

        self._require_clinician_role(clinician)
        cache_key = f"oncocircle:roster:{clinician.id}"
        cached = await redis_store.get_json(cache_key)
        if isinstance(cached, list):
            return [UrgencyRosterItemOut(**row) for row in cached]

        circles = await CareCircle.find(CareCircle.clinician_ids == clinician.id).to_list()
        if not circles:
            return []

        circle_ids = [c.id for c in circles]
        pmap = await self.user_repo.get_display_names([c.patient_id for c in circles])
        amap = await self.user_repo.get_display_avatars([c.patient_id for c in circles])

        alerts = await TriageAlert.find(
            {"care_circle_id": {"$in": circle_ids}, "status": {"$in": ["open", "acknowledged"]}}
        ).to_list()
        report_rows = await MedicalReport.get_pymongo_collection().find(
            {
                "care_circle_id": {"$in": circle_ids},
                "reviewed_at": None,
                "record_status": {"$nin": ["dismissed", "superseded"]},
            },
            {"care_circle_id": 1},
        ).to_list(length=None)
        order_rows = await ClinicalOrder.get_pymongo_collection().find(
            {"care_circle_id": {"$in": circle_ids}, "status": {"$in": ["ordered", "in_progress"]}},
            {"care_circle_id": 1},
        ).to_list(length=None)
        cycles = await TreatmentCycle.find(
            {"care_circle_id": {"$in": circle_ids}, "status": {"$in": ["active", "paused"]}}
        ).sort("-created_at").to_list()

        alerts_by_c: dict = {}
        for a in alerts:
            alerts_by_c.setdefault(a.care_circle_id, []).append(a)
        rep_count: dict = {}
        for r in report_rows:
            cid = r.get("care_circle_id")
            if cid is not None:
                rep_count[cid] = rep_count.get(cid, 0) + 1
        ord_count: dict = {}
        for o in order_rows:
            cid = o.get("care_circle_id")
            if cid is not None:
                ord_count[cid] = ord_count.get(cid, 0) + 1
        cycle_by_c: dict = {}
        for cy in cycles:
            if cy.care_circle_id not in cycle_by_c:
                cycle_by_c[cy.care_circle_id] = cy

        circle_ids = [c.id for c in circles if c.id is not None]
        latest_sym_by_c: dict[PydanticObjectId, SymptomLog] = {}
        if circle_ids:
            cursor = await SymptomLog.get_pymongo_collection().aggregate(
                [
                    {"$match": {"care_circle_id": {"$in": circle_ids}}},
                    {"$sort": {"recorded_at": -1}},
                    {"$group": {"_id": "$care_circle_id", "latest_id": {"$first": "$_id"}}},
                ]
            )
            agg_rows = await cursor.to_list(length=len(circle_ids))
            latest_ids = [r["latest_id"] for r in agg_rows if r.get("latest_id") is not None]
            if latest_ids:
                for sym in await SymptomLog.find({"_id": {"$in": latest_ids}}).to_list():
                    latest_sym_by_c[sym.care_circle_id] = sym

        items: list[UrgencyRosterItemOut] = []
        for c in circles:
            latest_sym = latest_sym_by_c.get(c.id)
            items.append(
                self._build_roster_item(
                    c,
                    pmap.get(c.patient_id, "Patient"),
                    patient_avatar=amap.get(c.patient_id),
                    open_alerts=alerts_by_c.get(c.id, []),
                    pending_reports=rep_count.get(c.id, 0),
                    open_orders=ord_count.get(c.id, 0),
                    latest_symptom=latest_sym,
                    active_cycle=cycle_by_c.get(c.id),
                )
            )

        items.sort(key=lambda x: (-x.urgency_score, x.patient_name.lower()))
        await redis_store.set_json(cache_key, [it.model_dump(mode="json") for it in items], ttl_seconds=15)
        return items

    async def list_pending_held_reports(self, clinician: User) -> list[PendingHeldReportOut]:
        """List active held reports awaiting clinician release across assigned patients (oldest first)."""
        self._require_clinician_role(clinician)
        circles = await CareCircle.find(CareCircle.clinician_ids == clinician.id).to_list()
        if not circles:
            return []
        circle_ids = [c.id for c in circles]
        pmap = await self.user_repo.get_display_names([c.patient_id for c in circles])
        rows = await MedicalReport.find(
            {
                "care_circle_id": {"$in": circle_ids},
                "record_status": {"$nin": ["dismissed", "superseded"]},
                "hold_for_clinician_review": True,
                "released_to_patient_at": None,
            }
        ).sort("+created_at").to_list()
        open_alerts = await TriageAlert.find(
            {"care_circle_id": {"$in": circle_ids}, "status": {"$in": ["open", "acknowledged"]}}
        ).to_list()
        urgent_rep_ids = {
            str((getattr(a, "snapshot", None) or {}).get("report_id"))
            for a in open_alerts
            if isinstance(getattr(a, "snapshot", None), dict) and (a.snapshot or {}).get("report_id")
        }
        now = utc_now()
        out: list[PendingHeldReportOut] = []
        for r in rows:
            created = ensure_utc(getattr(r, "created_at", None)) or now
            rep_dt = ensure_utc(getattr(r, "report_date", None)) or created
            hours = round(max(0.0, (now - created).total_seconds() / 3600.0), 1)
            out.append(
                PendingHeldReportOut(
                    id=str(r.id),
                    care_circle_id=str(r.care_circle_id),
                    patient_id=str(r.patient_id),
                    patient_name=pmap.get(r.patient_id, "Patient"),
                    title=r.title,
                    category=r.category,
                    report_date=rep_dt,
                    created_at=created,
                    uploaded_by_role=getattr(r, "uploaded_by_role", None),
                    hours_waiting=hours,
                    needs_parsing_review=bool(getattr(r, "needs_parsing_review", False)),
                    has_urgent_alert=str(r.id) in urgent_rep_ids,
                )
            )
        return out

    async def get_patient_workspace(
        self, clinician: User, circle_id: str, *, ip_address: Optional[str] = None
    ) -> ClinicianPatientDetailOut:
        circle = await self._require_assigned_circle(clinician, circle_id)
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="view_clinician_workspace",
            resource_type="care_circle",
            resource_id=str(circle.id),
            ip_address=ip_address,
        )

        patient = await self.user_repo.get_by_id(circle.patient_id)
        patient_name = patient.display_name if patient else "Patient"

        open_alerts_docs = await TriageAlert.find(
            {"care_circle_id": circle.id, "status": {"$in": ["open", "acknowledged"]}}
        ).sort([("pinned_for_oncologist", -1), ("severity", -1), ("created_at", -1)]).to_list()
        sym_docs = await SymptomLog.find(SymptomLog.care_circle_id == circle.id).sort("-recorded_at").limit(20).to_list()
        rep_docs = await MedicalReport.find(MedicalReport.care_circle_id == circle.id).sort("-report_date").limit(50).to_list()
        excluded_rep_ids = await TriageService.get_parsing_review_report_ids([circle.id])
        if excluded_rep_ids:
            open_alerts_docs = [
                a for a in open_alerts_docs if not TriageService.is_alert_from_excluded_report(a, excluded_rep_ids)
            ]
        order_docs = await ClinicalOrder.find(ClinicalOrder.care_circle_id == circle.id).sort("-created_at").limit(40).to_list()
        note_docs = await ClinicalNote.find(ClinicalNote.care_circle_id == circle.id).sort("-created_at").limit(40).to_list()
        photo_docs = await ClinicalPhoto.find(ClinicalPhoto.care_circle_id == circle.id).sort("-captured_at").limit(30).to_list()
        pin_docs = await PainPin.find(PainPin.care_circle_id == circle.id).sort("-created_at").limit(60).to_list()
        dose_docs = await ChemoDoseLog.find(ChemoDoseLog.care_circle_id == circle.id).sort("-administered_at").limit(60).to_list()
        surv_docs = await SurveillanceItem.find(SurveillanceItem.care_circle_id == circle.id).sort("+due_at").limit(30).to_list()
        active_cycle = await TreatmentCycle.find(
            {"care_circle_id": circle.id, "status": {"$in": ["active", "paused"]}}
        ).sort("-created_at").first_or_none()
        active_meds = await self.med_service.list_medications(clinician, str(circle.id))

        pending_reports = sum(
            1
            for r in rep_docs
            if r.reviewed_at is None and getattr(r, "record_status", "active") == "active"
        )
        open_orders = sum(1 for o in order_docs if o.status in ("ordered", "in_progress"))
        roster_item = self._build_roster_item(
            circle,
            patient_name,
            patient_avatar=patient.avatar if patient else None,
            open_alerts=open_alerts_docs,
            pending_reports=pending_reports,
            open_orders=open_orders,
            latest_symptom=sym_docs[0] if sym_docs else None,
            active_cycle=active_cycle,
        )

        vitals_series = [
            VitalsPointOut(
                recorded_at=ensure_utc(s.recorded_at) or utc_now(),
                temperature_c=s.temperature_c,
                pain_score=s.pain_score,
                nausea_score=s.nausea_score,
                fatigue_score=s.fatigue_score,
                spo2=s.spo2,
                heart_rate=s.heart_rate,
                systolic_bp=getattr(s, "systolic_bp", None),
                diastolic_bp=getattr(s, "diastolic_bp", None),
                weight_kg=s.weight_kg,
                urine_output_ml=getattr(s, "urine_output_ml", None),
                hydration_ml=s.hydration_ml,
                triage_level=s.triage_level,
            )
            for s in reversed(sym_docs)
        ]

        actor_ids = list({
            *{o.ordered_by_id for o in order_docs},
            *{n.author_id for n in note_docs},
            *{ph.uploaded_by_id for ph in photo_docs},
            *{dl.recorded_by_id for dl in dose_docs},
        })
        actor_users = await self.user_repo.get_by_ids(actor_ids) if actor_ids else []
        umap = {u.id: u.display_name for u in actor_users}

        clin_id_set = set(circle.clinician_ids or [])
        hide_clr = bool(get_settings().demo_mode)
        clearance = (
            None
            if hide_clr
            else self._build_clearance_assessment(active_cycle, rep_docs, sym_docs, open_alerts_docs, clinician_ids=clin_id_set)
        )
        lab_deltas = [LabDeltaWarningOut(**w) for w in self.report_service.compute_lab_deltas(rep_docs, clinician_ids=clin_id_set)]

        # Latest CTCAE v5 summary combining latest symptom grades + latest active trusted lab biomarker grades
        ctcae_summary: dict[str, int] = dict(getattr(sym_docs[0], "ctcae_grades", {}) or {}) if sym_docs else {}
        latest_active_rep = next(
            (
                r
                for r in rep_docs
                if getattr(r, "record_status", "active") == "active"
                and not getattr(r, "needs_parsing_review", False)
            ),
            None,
        )
        if latest_active_rep is not None:
            for b in latest_active_rep.biomarkers:
                if getattr(b, "needs_review", False) or b.flag == "needs_review":
                    continue
                g = self.report_service.grade_biomarker_ctcae(b.name, b.value)
                if g is not None and g > 0:
                    ctcae_summary[f"lab_{b.name.lower()}"] = g

        body_map_latest = (
            [e.model_dump() for e in getattr(sym_docs[0], "body_map_entries", [])] if sym_docs else []
        )

        cr_val, cr_date, cr_stale = ClinicianService._latest_trusted_biomarker_entry(rep_docs, "Creatinine")
        return ClinicianPatientDetailOut(
            roster_item=roster_item,
            vitals_series=vitals_series,
            open_alerts=[await self.triage_service._to_alert_out(a, patient_name) for a in open_alerts_docs],
            recent_reports=[self.report_service.to_out(r) for r in rep_docs],
            active_meds=active_meds,
            orders=[self._to_order_out(o, umap.get(o.ordered_by_id, "Clinician")) for o in order_docs],
            notes=[self._to_note_out(n, umap.get(n.author_id, "Clinician")) for n in note_docs],
            er_allergies=list(circle.allergies or []),
            clearance=clearance,
            lab_deltas=lab_deltas,
            ctcae_summary=ctcae_summary,
            body_map_latest=body_map_latest,
            pain_pins=[
                PainPinOut(
                    id=str(pn.id),
                    care_circle_id=str(pn.care_circle_id),
                    patient_id=str(pn.patient_id),
                    mesh_zone=pn.mesh_zone,
                    mesh_label=pn.mesh_label,
                    coordinates=pn.coordinates,
                    severity=pn.severity,
                    sensation=pn.sensation,
                    duration=pn.duration,
                    notes=pn.notes,
                    cycle_number=pn.cycle_number,
                    cycle_day=pn.cycle_day,
                    ctcae_grade=pn.ctcae_grade,
                    triage_level=pn.triage_level,
                    red_flag_reason=pn.red_flag_reason,
                    patient_summary=pn.patient_summary,
                    clinician_clinical_note=pn.clinician_clinical_note,
                    created_at=ensure_utc(pn.created_at) or utc_now(),
                )
                for pn in pin_docs
            ],
            photos=[
                ClinicalPhotoOut(
                    id=str(ph.id),
                    care_circle_id=str(ph.care_circle_id),
                    patient_id=str(ph.patient_id),
                    attachment_id=str(ph.attachment_id),
                    download_url=f"/api/attachments/{ph.attachment_id}",
                    body_site=ph.body_site,
                    lesion_category=ph.lesion_category,
                    notes=ph.notes,
                    captured_at=ensure_utc(ph.captured_at) or utc_now(),
                    uploaded_by_name=umap.get(ph.uploaded_by_id, "Care Member"),
                )
                for ph in photo_docs
            ],
            cumulative_doses=self._summarize_cumulative_doses(dose_docs),
            dose_logs=[
                ChemoDoseLogOut(
                    id=str(dl.id),
                    care_circle_id=str(dl.care_circle_id),
                    drug_name=dl.drug_name,
                    actual_dose_mg_m2=dl.actual_dose_mg_m2,
                    unit=dl.unit,
                    cycle_number=dl.cycle_number,
                    administered_at=ensure_utc(dl.administered_at) or utc_now(),
                    recorded_by_name=umap.get(dl.recorded_by_id, "Clinician"),
                    notes=dl.notes,
                )
                for dl in dose_docs
            ],
            surveillance=[self._to_surveillance_out(sv) for sv in surv_docs],
            biometrics={
                "weight_kg": next((s.weight_kg for s in sym_docs if s.weight_kg is not None), None),
                "systolic_bp": next((getattr(s, "systolic_bp", None) for s in sym_docs if getattr(s, "systolic_bp", None) is not None), None),
                "diastolic_bp": next((getattr(s, "diastolic_bp", None) for s in sym_docs if getattr(s, "diastolic_bp", None) is not None), None),
                "heart_rate": next((s.heart_rate for s in sym_docs if s.heart_rate is not None), None),
                "spo2": next((s.spo2 for s in sym_docs if s.spo2 is not None), None),
                "urine_output_ml": next((getattr(s, "urine_output_ml", None) for s in sym_docs if getattr(s, "urine_output_ml", None) is not None), None),
                "hydration_ml": next((s.hydration_ml for s in sym_docs if s.hydration_ml is not None), None),
                "height_cm": getattr(circle, "height_cm", None),
                "age_years": getattr(circle, "age_years", None),
                "biological_sex": getattr(circle, "biological_sex", None),
                "creatinine_mg_dl": cr_val,
                "creatinine_report_date": cr_date,
                "creatinine_is_stale": cr_stale,
            },
        )

    async def defer_cycle(
        self, clinician: User, cycle_id: str, payload: CycleDeferRequest, *, ip_address: Optional[str] = None
    ) -> ClearanceAssessmentOut:
        if get_settings().demo_mode:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Pre-chemo clearance is disabled in demo mode.",
            )
        coid = parse_object_id(cycle_id, "cycle_id")
        cycle = await TreatmentCycle.get(coid)
        if cycle is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Treatment cycle not found")
        circle = await self._require_assigned_circle(clinician, str(cycle.care_circle_id))
        cycle.status = "paused"
        cycle.clearance_status = "deferred"
        cycle.defer_reason = payload.reason.strip()
        cycle.cleared_by_id = None
        cycle.cleared_by_name = None
        cycle.cleared_at = None
        cycle.updated_at = utc_now()
        shift_days = int(getattr(payload, "shift_days", 0) or 0)
        shifted_count = 0
        if shift_days > 0:
            base_start = ensure_utc(cycle.start_date) or utc_now()
            cycle.start_date = base_start + timedelta(days=shift_days)
            base_inf = ensure_utc(cycle.next_infusion_at) or utc_now()
            cycle.next_infusion_at = base_inf + timedelta(days=shift_days)
            from backend.app.models.medical.appointment import CareAppointment

            cutoff = utc_now() - timedelta(hours=12)
            upcoming = await CareAppointment.find(
                {
                    "care_circle_id": circle.id,
                    "status": {"$in": ["scheduled", "requested", "rescheduled"]},
                    "scheduled_at": {"$gte": cutoff},
                    "appointment_type": {"$in": ["chemo_infusion", "lab_draw"]},
                }
            ).to_list()
            for ap in upcoming:
                cur_dt = ensure_utc(ap.scheduled_at) or utc_now()
                ap.scheduled_at = cur_dt + timedelta(days=shift_days)
                if ap.requested_slot_at:
                    ap.requested_slot_at = (ensure_utc(ap.requested_slot_at) or cur_dt) + timedelta(days=shift_days)
                note_tag = f"[Shifted +{shift_days}d after cycle deferral]"
                ap.prep_notes = f"{ap.prep_notes} · {note_tag}".strip(" ·") if ap.prep_notes else note_tag
                await ap.save()
                shifted_count += 1
        await cycle.save()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="defer_chemo_cycle",
            resource_type="treatment_cycle",
            resource_id=str(cycle.id),
            ip_address=ip_address,
        )
        if circle.clinical_conversation_id:
            from backend.app.services.message_service import MessageService

            shift_note = (
                f" Calendar updated (+{shift_days}d across {shifted_count} upcoming visit(s))."
                if shift_days > 0
                else ""
            )
            await MessageService().send_message(
                str(circle.clinical_conversation_id),
                clinician,
                SendMessageRequest(
                    content=f"[CHEMO DEFERRED] {cycle.regimen_name} Cycle #{cycle.cycle_number} paused by {clinician.display_name}: {cycle.defer_reason}{shift_note}"
                ),
                override_message_type="system",
                skip_red_flag_scan=True,
            )
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await self.invalidate_roster_cache_for_circle(circle)
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "clearance"},
        )
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CALENDAR_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "cycle_deferred", "shift_days": shift_days},
        )
        rep_docs = await MedicalReport.find(MedicalReport.care_circle_id == circle.id).sort("-report_date").limit(50).to_list()
        sym_docs = await SymptomLog.find(SymptomLog.care_circle_id == circle.id).sort("-recorded_at").limit(20).to_list()
        open_alerts = await TriageAlert.find({"care_circle_id": circle.id, "status": {"$in": ["open", "acknowledged"]}}).to_list()
        excluded_rep_ids = await TriageService.get_parsing_review_report_ids([circle.id])
        if excluded_rep_ids:
            open_alerts = [
                a for a in open_alerts if not TriageService.is_alert_from_excluded_report(a, excluded_rep_ids)
            ]
        res = self._build_clearance_assessment(cycle, rep_docs, sym_docs, open_alerts, clinician_ids=set(circle.clinician_ids or []))
        assert res is not None
        return res

    async def clear_cycle(
        self, clinician: User, cycle_id: str, payload: CycleClearRequest, *, ip_address: Optional[str] = None
    ) -> ClearanceAssessmentOut:
        if get_settings().demo_mode:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Pre-chemo clearance is disabled in demo mode.",
            )
        coid = parse_object_id(cycle_id, "cycle_id")
        cycle = await TreatmentCycle.get(coid)
        if cycle is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Treatment cycle not found")
        circle = await self._require_assigned_circle(clinician, str(cycle.care_circle_id))
        rep_docs_pre = await MedicalReport.find(MedicalReport.care_circle_id == circle.id).sort("-report_date").limit(50).to_list()
        sym_docs_pre = await SymptomLog.find(SymptomLog.care_circle_id == circle.id).sort("-recorded_at").limit(20).to_list()
        open_alerts_pre = await TriageAlert.find({"care_circle_id": circle.id, "status": {"$in": ["open", "acknowledged"]}}).to_list()
        excluded_rep_ids = await TriageService.get_parsing_review_report_ids([circle.id])
        if excluded_rep_ids:
            open_alerts_pre = [
                a for a in open_alerts_pre if not TriageService.is_alert_from_excluded_report(a, excluded_rep_ids)
            ]
        clin_id_set = set(circle.clinician_ids or [])
        hold_flags, *_rest = self._evaluate_clearance_holds(
            rep_docs_pre, sym_docs_pre, open_alerts_pre, clinician_ids=clin_id_set
        )
        if hold_flags:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot clear cycle — hold reasons must be resolved first: " + "; ".join(hold_flags[:6]),
            )
        now = utc_now()
        cycle.status = "active"
        cycle.clearance_status = "cleared"
        cycle.cleared_by_id = clinician.id
        cycle.cleared_by_name = clinician.display_name
        cycle.cleared_at = now
        cycle.defer_reason = None
        cycle.updated_at = now
        await cycle.save()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="clear_chemo_cycle",
            resource_type="treatment_cycle",
            resource_id=str(cycle.id),
            ip_address=ip_address,
        )
        if circle.clinical_conversation_id:
            from backend.app.services.message_service import MessageService

            note_txt = f" — {payload.note.strip()}" if payload.note and payload.note.strip() else ""
            await MessageService().send_message(
                str(circle.clinical_conversation_id),
                clinician,
                SendMessageRequest(
                    content=f"[FIT-FOR-TREATMENT SIGNED OFF] {cycle.regimen_name} Cycle #{cycle.cycle_number} cleared by {clinician.display_name}{note_txt}"
                ),
                override_message_type="system",
                skip_red_flag_scan=True,
            )
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await self.invalidate_roster_cache_for_circle(circle)
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "clearance"},
        )
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CALENDAR_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "cycle_cleared"},
        )
        res = self._build_clearance_assessment(cycle, rep_docs_pre, sym_docs_pre, open_alerts_pre, clinician_ids=clin_id_set)
        assert res is not None
        return res

    async def handoff_alert(
        self, clinician: User, alert_id: str, payload: AlertHandoffRequest, *, ip_address: Optional[str] = None
    ):
        oid = parse_object_id(alert_id, "alert_id")
        alert = await TriageAlert.get(oid)
        if alert is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
        circle = await self._require_assigned_circle(clinician, str(alert.care_circle_id))
        alert.pinned_for_oncologist = payload.pinned_for_oncologist
        alert.handoff_note = payload.handoff_note.strip()
        alert.handoff_by_id = clinician.id
        alert.handoff_by_name = clinician.display_name
        alert.handoff_at = utc_now()
        await alert.save()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="handoff_alert",
            resource_type="triage_alert",
            resource_id=str(alert.id),
            ip_address=ip_address,
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        await ws_manager.broadcast_to_users(
            [str(uid) for uid in circle.clinician_ids],
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "handoff"},
        )
        return await self.triage_service._to_alert_out(alert, patient.display_name if patient else "Patient")

    async def compute_calculators(
        self, clinician: User, circle_id: str, payload: DeterministicCalcRequest, *, ip_address: Optional[str] = None
    ) -> DeterministicCalcOut:
        circle = await self._require_assigned_circle(clinician, circle_id)
        # Pure deterministic Mosteller BSA & adult-only (18+) Cockcroft-Gault CrCl (locked kg/cm/years/mg_dL)
        bsa = round(math.sqrt((payload.height_cm * payload.weight_kg) / 3600.0), 3)
        crcl: Optional[float] = None
        crcl_formula = "Cockcroft-Gault: ((140 - age) * weight_kg / (72 * SCr)) * sex_factor"
        crcl_warning: Optional[str] = None
        if payload.age_years < 18:
            crcl_formula = "Not calculated — Cockcroft-Gault is validated for adults (18+) only (use pediatric Schwartz equation)."
            crcl_warning = "Patient is under 18 years old: Cockcroft-Gault CrCl is not calculated. Use bedside Schwartz formula with clinician verification."
        else:
            sex_factor = 0.85 if payload.biological_sex == "female" else 1.0
            crcl = round(((140 - payload.age_years) * payload.weight_kg / (72.0 * payload.serum_creatinine_mg_dl)) * sex_factor, 1)

        if payload.save_biometrics:
            circle.height_cm = payload.height_cm
            circle.age_years = payload.age_years
            circle.biological_sex = payload.biological_sex
            circle.updated_at = utc_now()
            await circle.save()
            pat = await User.get(circle.patient_id)
            if pat is not None and getattr(pat, "biological_sex", None) != payload.biological_sex:
                pat.biological_sex = payload.biological_sex
                await pat.save()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="run_bsa_crcl_calc",
            resource_type="care_circle",
            resource_id=str(circle.id),
            ip_address=ip_address,
        )
        return DeterministicCalcOut(
            bsa_m2=bsa,
            crcl_ml_min=crcl,
            crcl_formula=crcl_formula,
            crcl_warning=crcl_warning,
        )

    async def draft_soap_note(
        self, clinician: User, circle_id: str, *, ip_address: Optional[str] = None
    ) -> SoapDraftOut:
        detail = await self.get_patient_workspace(clinician, circle_id, ip_address=ip_address)
        p = detail.roster_item
        latest = detail.vitals_series[-1] if detail.vitals_series else None
        if latest is None:
            subj = (
                f"{p.patient_name}: No recent symptom check-in recorded. "
                f"Open alerts: {len(detail.open_alerts)}."
                if not detail.open_alerts
                else f"{p.patient_name}: No recent symptom check-in recorded. Flagged {len(detail.open_alerts)} open alert(s): {detail.open_alerts[0].title}."
            )
        elif not detail.open_alerts:
            triage_txt = p.latest_triage_level or "ungraded"
            subj = f"{p.patient_name} reports recent check-in ({triage_txt}). Open alerts: 0."
        else:
            subj = f"{p.patient_name} flagged {len(detail.open_alerts)} open alert(s): {detail.open_alerts[0].title}."
        obj_parts = []
        if latest:
            t_str = f"{latest.temperature_c:.1f}" if latest.temperature_c is not None else "--"
            spo2_str = str(latest.spo2) if latest.spo2 is not None else "--"
            obj_parts.append(
                f"Temp {t_str}°C, Pain {latest.pain_score}/10, Nausea {latest.nausea_score}/10, SpO2 {spo2_str}%"
            )
        if p.active_regimen:
            obj_parts.append(f"Regimen {p.active_regimen} Day {p.cycle_day or 1}/{p.cycle_length_days or 21}")
        if detail.recent_reports:
            from backend.app.services.medical.report_service import ReportService

            active_reps = [r for r in detail.recent_reports if getattr(r, "record_status", "active") == "active"]
            trusted_reps = [r for r in active_reps if not getattr(r, "needs_parsing_review", False)]
            flagged_reps = [r for r in active_reps if getattr(r, "needs_parsing_review", False)]
            verified_reps = [r for r in trusted_reps if getattr(r, "is_verified_for_clearance", False)]
            unverified_reps = [r for r in trusted_reps if not getattr(r, "is_verified_for_clearance", False)]
            if flagged_reps:
                obj_parts.append(
                    f"Parsing Review Required (values excluded): {', '.join(r.title for r in flagged_reps[:2])}"
                )
            if verified_reps:
                latest_rep = verified_reps[0]
                rep_is_held = bool(getattr(latest_rep, "hold_for_clinician_review", False)) and not getattr(latest_rep, "released_to_patient_at", None)
                held_tag = " [HELD / UNRELEASED — verify before sharing with patient]" if rep_is_held else ""
                ver_tag = f" [verified by {latest_rep.verified_by_name}]" if getattr(latest_rep, "verified_by_name", None) else " [clinician-verified]"
                lab_parts = [
                    f"{b.name} {b.value} {b.unit}"
                    for b in latest_rep.biomarkers[:5]
                    if not (getattr(b, "needs_review", False) or b.flag == "needs_review")
                ]
                if lab_parts:
                    obj_parts.append(f"Latest Verified Labs ({latest_rep.title}{ver_tag}{held_tag}): {', '.join(lab_parts)}")
                elif rep_is_held:
                    obj_parts.append(f"Latest Report ({latest_rep.title}{held_tag})")
                rep_text = getattr(latest_rep, "extracted_text", None) or getattr(latest_rep, "extracted_text_preview", "") or ""
                _, img_flags, _ = ReportService.extract_radiology_insights(
                    f"{rep_text} {latest_rep.ai_plain_summary or ''}"
                )
                if img_flags:
                    obj_parts.append(f"Imaging: {'; '.join(img_flags)}")
            if unverified_reps:
                obj_parts.append(
                    f"Unverified upload(s) awaiting clinician verification (do NOT replace verified labs): {', '.join(r.title for r in unverified_reps[:2])}"
                )
        if detail.pain_pins:
            pin_bits = [f"{pp.mesh_label} ({pp.severity}/10, G{pp.ctcae_grade})" for pp in detail.pain_pins[:4]]
            subj += f" 3D Symptom Pins: {', '.join(pin_bits)}."
            obj_parts.append(f"3D Localization: {'; '.join(pp.clinician_clinical_note[:110] for pp in detail.pain_pins[:2])}")
        obj = "; ".join(obj_parts) or "Awaiting recent vitals and laboratory uploads."
        if get_settings().demo_mode:
            assess = f"{p.cancer_type or 'Oncology'} ({p.stage or 'stage unspecified'}) — Urgency {p.urgency_tier.upper()}."
        else:
            assess = (
                f"{p.cancer_type or 'Oncology'} ({p.stage or 'stage unspecified'}) — Urgency {p.urgency_tier.upper()}. "
                f"Clearance status: {detail.clearance.advisory_status if detail.clearance else 'No active cycle'}."
            )
        if detail.clearance and detail.clearance.advisory_reasons:
            fw_list = getattr(detail.clearance, "fallback_warnings", None) or []
            fw_msgs = {fw.message for fw in fw_list}
            soap_factors = [r for r in detail.clearance.advisory_reasons if r not in fw_msgs]
            for fw in fw_list:
                soap_factors.append(
                    f"Earlier {fw.biomarker} lab in use ({fw.current_value} {fw.current_unit} from "
                    f"'{fw.current_report_title}', {fw.current_report_date.strftime('%Y-%m-%d')}) — verify before sign-off"
                )
            if soap_factors:
                assess += f" Factors: {'; '.join(soap_factors[:3])}."
        active_orders = [o for o in (detail.orders or []) if o.status in ("ordered", "in_progress")][:3]
        if active_orders:
            plan = "Active orders & modifications: " + "; ".join(f"{o.title}" for o in active_orders) + ". Confirm next infusion clearance prior to dosing."
        else:
            plan = (
                "Continue routine symptom surveillance and hydration target."
                if p.urgency_tier == "green"
                else "Review flagged alerts/labs, confirm symptom stability, and verify next infusion clearance prior to dosing."
            )

        if self.model_router.is_llm_configured():
            prompt = (
                "Draft a concise, structured clinical oncology SOAP note (4 fields labeled S:, O:, A:, P:) from these verified facts ONLY:\n"
                f"Subjective context: {subj}\nObjective vitals/labs: {obj}\nAssessment context: {assess}\n"
                "Do NOT invent medications or doses."
            )
            try:
                reply = await self.model_router.complete([{"role": "user", "content": prompt}], tools=None)
                if reply.content and not reply.content.startswith("LLM request failed"):
                    lines = {k: "" for k in ("S", "O", "A", "P")}
                    for ln in reply.content.splitlines():
                        s_ln = ln.strip()
                        for prefix in ("S", "O", "A", "P"):
                            if s_ln.upper().startswith(f"{prefix}:"):
                                lines[prefix] = s_ln[2:].strip()
                    if any(lines.values()):
                        subj = lines["S"] or subj
                        obj = lines["O"] or obj
                        assess = lines["A"] or assess
                        plan = lines["P"] or plan
            except Exception:
                # Fall back to deterministic SOAP draft on provider rate limits/timeouts
                pass

        return SoapDraftOut(subjective=subj, objective=obj, assessment=assess, plan=plan)

    async def log_chemo_dose(
        self, clinician: User, circle_id: str, payload: ChemoDoseCreateRequest, *, ip_address: Optional[str] = None
    ) -> ChemoDoseLogOut:
        circle = await self._require_assigned_circle(clinician, circle_id)
        now = utc_now()
        entry = ChemoDoseLog(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            recorded_by_id=clinician.id,
            drug_name=payload.drug_name.strip(),
            actual_dose_mg_m2=payload.actual_dose_mg_m2,
            unit=payload.unit,
            cycle_number=payload.cycle_number,
            administered_at=ensure_utc(payload.administered_at) or now,
            notes=payload.notes.strip() if payload.notes else None,
            created_at=now,
        )
        await entry.insert()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="log_cumulative_dose",
            resource_type="chemo_dose_log",
            resource_id=str(entry.id),
            ip_address=ip_address,
        )
        await ws_manager.broadcast_to_users(
            [str(uid) for uid in circle.clinician_ids],
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "cumulative_dose"},
        )
        return ChemoDoseLogOut(
            id=str(entry.id),
            care_circle_id=str(entry.care_circle_id),
            drug_name=entry.drug_name,
            actual_dose_mg_m2=entry.actual_dose_mg_m2,
            unit=entry.unit,
            cycle_number=entry.cycle_number,
            administered_at=entry.administered_at,
            recorded_by_name=clinician.display_name,
            notes=entry.notes,
        )

    async def create_order(
        self,
        clinician: User,
        circle_id: str,
        payload: ClinicalOrderCreateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> ClinicalOrderOut:
        circle = await self._require_assigned_circle(clinician, circle_id)
        now = utc_now()
        order = ClinicalOrder(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            ordered_by_id=clinician.id,
            order_type=payload.order_type,
            title=payload.title.strip(),
            instructions=payload.instructions.strip() if payload.instructions else None,
            priority=payload.priority,
            status="ordered",
            sample_mode=payload.sample_mode if payload.order_type == "lab" else "not_applicable",
            tracking_stage="scheduled" if (payload.order_type == "lab" and payload.collection_slot_at) else "ordered",
            collection_slot_at=ensure_utc(payload.collection_slot_at),
            collection_address=payload.collection_address.strip() if payload.collection_address else None,
            due_at=ensure_utc(payload.due_at),
            created_at=now,
            updated_at=now,
        )
        await order.insert()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="create_clinical_order",
            resource_type="clinical_order",
            resource_id=str(order.id),
            ip_address=ip_address,
        )

        out = self._to_order_out(order, clinician.display_name)
        if payload.notify_clinical_room and circle.clinical_conversation_id:
            from backend.app.services.message_service import MessageService

            summary = f"[{payload.priority.upper()} {payload.order_type.replace('_', ' ').upper()} ORDER] {order.title}"
            if order.instructions:
                summary += f" — {order.instructions}"
            await MessageService().send_message(
                str(circle.clinical_conversation_id),
                clinician,
                SendMessageRequest(content=summary),
                override_message_type="system",
                skip_red_flag_scan=True,
            )

        recipients = [str(uid) for uid in {circle.patient_id, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "order", "order_id": out.id},
        )
        return out

    async def update_order(
        self,
        clinician: User,
        order_id: str,
        payload: ClinicalOrderUpdateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> ClinicalOrderOut:
        oid = parse_object_id(order_id, "order_id")
        order = await ClinicalOrder.get(oid)
        if order is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinical order not found")
        if getattr(clinician, "role", "") == "hospital_admin" and order.order_type == "lab":
            circle = await self.circle_service.require_access(clinician, str(order.care_circle_id), scope="hospital_ops")
        else:
            circle = await self._require_assigned_circle(clinician, str(order.care_circle_id))

        now = utc_now()
        if payload.sample_mode is not None:
            order.sample_mode = payload.sample_mode
        if payload.tracking_stage is not None:
            order.tracking_stage = payload.tracking_stage
            if payload.tracking_stage in ("scheduled", "sample_collected", "processing") and (payload.status is None):
                order.status = "in_progress"
            elif payload.tracking_stage == "report_ready" and (payload.status is None):
                order.status = "completed"
        if payload.collection_slot_at is not None:
            order.collection_slot_at = ensure_utc(payload.collection_slot_at)
        if payload.collection_address is not None:
            order.collection_address = payload.collection_address.strip() or None
        if payload.linked_report_id is not None:
            order.linked_report_id = parse_object_id(payload.linked_report_id, "linked_report_id") if payload.linked_report_id else None
        if payload.status is not None:
            order.status = payload.status
        if payload.instructions is not None:
            order.instructions = payload.instructions.strip() or None
        order.completed_at = now if order.status == "completed" else None
        order.updated_at = now
        await order.save()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="update_clinical_order",
            resource_type="clinical_order",
            resource_id=str(order.id),
            ip_address=ip_address,
        )
        owner = await self.user_repo.get_by_id(order.ordered_by_id)
        out = self._to_order_out(order, owner.display_name if owner else clinician.display_name)
        recipients = [str(uid) for uid in {circle.patient_id, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "order", "order_id": out.id},
        )
        return out

    async def create_note(
        self,
        clinician: User,
        circle_id: str,
        payload: ClinicalNoteCreateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> ClinicalNoteOut:
        circle = await self._require_assigned_circle(clinician, circle_id)
        s = payload.subjective.strip()
        o = payload.objective.strip()
        a = payload.assessment.strip()
        p = payload.plan.strip()
        if not any((s, o, a, p)):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="SOAP note must contain at least one section",
            )
        now = utc_now()
        note = ClinicalNote(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            author_id=clinician.id,
            subjective=s,
            objective=o,
            assessment=a,
            plan=p,
            is_private=True,
            created_at=now,
            updated_at=now,
        )
        await note.insert()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="create_soap_note",
            resource_type="clinical_note",
            resource_id=str(note.id),
            ip_address=ip_address,
        )
        return self._to_note_out(note, clinician.display_name)

    async def update_note(
        self,
        clinician: User,
        note_id: str,
        payload: ClinicalNoteUpdateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> ClinicalNoteOut:
        nid = parse_object_id(note_id, "note_id")
        note = await ClinicalNote.get(nid)
        if note is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinical note not found")
        circle = await self._require_assigned_circle(clinician, str(note.care_circle_id))
        if note.author_id != clinician.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the authoring clinician may edit this SOAP note")

        if payload.subjective is not None:
            note.subjective = payload.subjective.strip()
        if payload.objective is not None:
            note.objective = payload.objective.strip()
        if payload.assessment is not None:
            note.assessment = payload.assessment.strip()
        if payload.plan is not None:
            note.plan = payload.plan.strip()
        if not any((note.subjective, note.objective, note.assessment, note.plan)):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="SOAP note cannot be completely empty")
        note.updated_at = utc_now()
        await note.save()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="update_soap_note",
            resource_type="clinical_note",
            resource_id=str(note.id),
            ip_address=ip_address,
        )
        return self._to_note_out(note, clinician.display_name)

    async def delete_note(
        self,
        clinician: User,
        note_id: str,
        *,
        ip_address: Optional[str] = None,
    ) -> dict[str, str]:
        nid = parse_object_id(note_id, "note_id")
        note = await ClinicalNote.get(nid)
        if note is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinical note not found")
        circle = await self._require_assigned_circle(clinician, str(note.care_circle_id))
        if note.author_id != clinician.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the authoring clinician may delete this SOAP note")
        await note.delete()
        await self.audit.record(
            actor_id=clinician.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="delete_soap_note",
            resource_type="clinical_note",
            resource_id=note_id,
            ip_address=ip_address,
        )
        return {"status": "deleted"}

    # --- Shared Patient + Clinician Extensions: Longitudinal Body-Site Photos & Survivorship Surveillance ---

    async def add_clinical_photo(
        self,
        current_user: User,
        circle_id: str,
        payload: ClinicalPhotoCreateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> ClinicalPhotoOut:
        circle = await self.circle_service.require_access(
            current_user, circle_id, scope="reports", audit_action="add_clinical_photo", ip_address=ip_address
        )
        att_oid = parse_object_id(payload.attachment_id, "attachment_id")
        att = await Attachment.get(att_oid)
        if att is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")
        if att.uploaded_by != current_user.id and current_user.id not in (circle.patient_id, *circle.clinician_ids):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted to tag this attachment")
        if not att.mime_type.startswith("image/"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Clinical comparison photos must be image files")
        now = utc_now()
        photo = ClinicalPhoto(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            uploaded_by_id=current_user.id,
            attachment_id=att.id,
            body_site=payload.body_site.strip(),
            lesion_category=payload.lesion_category,
            notes=payload.notes.strip() if payload.notes else None,
            captured_at=ensure_utc(payload.captured_at) or now,
            created_at=now,
        )
        await photo.insert()
        await ws_manager.broadcast_to_users(
            [str(uid) for uid in {circle.patient_id, *circle.clinician_ids}],
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "photo"},
        )
        return ClinicalPhotoOut(
            id=str(photo.id),
            care_circle_id=str(photo.care_circle_id),
            patient_id=str(photo.patient_id),
            attachment_id=str(photo.attachment_id),
            download_url=f"/api/attachments/{photo.attachment_id}",
            body_site=photo.body_site,
            lesion_category=photo.lesion_category,
            notes=photo.notes,
            captured_at=photo.captured_at,
            uploaded_by_name=current_user.display_name,
        )

    async def list_clinical_photos(
        self, current_user: User, circle_id: str, *, ip_address: Optional[str] = None
    ) -> list[ClinicalPhotoOut]:
        circle = await self.circle_service.require_access(
            current_user, circle_id, scope="reports", audit_action="list_clinical_photos", ip_address=ip_address
        )
        rows = await ClinicalPhoto.find(ClinicalPhoto.care_circle_id == circle.id).sort("-captured_at").limit(50).to_list()
        users = await self.user_repo.get_by_ids({r.uploaded_by_id for r in rows}) if rows else []
        umap = {u.id: u.display_name for u in users}
        return [
            ClinicalPhotoOut(
                id=str(r.id),
                care_circle_id=str(r.care_circle_id),
                patient_id=str(r.patient_id),
                attachment_id=str(r.attachment_id),
                download_url=f"/api/attachments/{r.attachment_id}",
                body_site=r.body_site,
                lesion_category=r.lesion_category,
                notes=r.notes,
                captured_at=ensure_utc(r.captured_at) or utc_now(),
                uploaded_by_name=umap.get(r.uploaded_by_id, "Member"),
            )
            for r in rows
        ]

    async def list_surveillance(self, current_user: User, circle_id: str) -> list[SurveillanceItemOut]:
        circle = await self.circle_service.require_access(current_user, circle_id, scope="general")
        rows = await SurveillanceItem.find(SurveillanceItem.care_circle_id == circle.id).sort("+due_at").to_list()
        return [self._to_surveillance_out(r) for r in rows]

    async def create_surveillance(
        self, current_user: User, circle_id: str, payload: SurveillanceCreateRequest
    ) -> SurveillanceItemOut:
        circle = await self.circle_service.require_access(current_user, circle_id, scope="general")
        if current_user.id != circle.patient_id and current_user.id not in circle.clinician_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only patient or assigned clinician can add surveillance milestones")
        now = utc_now()
        item = SurveillanceItem(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            created_by_id=current_user.id,
            title=payload.title.strip(),
            modality=payload.modality,
            interval_months=payload.interval_months,
            marker_name=payload.marker_name.strip() if payload.marker_name else None,
            due_at=ensure_utc(payload.due_at) or now,
            status="upcoming",
            notes=payload.notes.strip() if payload.notes else None,
            created_at=now,
            updated_at=now,
        )
        await item.insert()
        return self._to_surveillance_out(item)

    async def update_surveillance(
        self, current_user: User, item_id: str, payload: SurveillanceUpdateRequest
    ) -> SurveillanceItemOut:
        oid = parse_object_id(item_id, "surveillance_id")
        item = await SurveillanceItem.get(oid)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Surveillance milestone not found")
        circle = await self.circle_service.require_access(current_user, str(item.care_circle_id), scope="general")
        now = utc_now()
        item.status = payload.status
        if payload.notes is not None:
            item.notes = payload.notes.strip() or None
        if payload.status == "completed":
            item.last_completed_at = now
        item.updated_at = now
        await item.save()
        await ws_manager.broadcast_to_users(
            [str(uid) for uid in {circle.patient_id, *circle.clinician_ids}],
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "surveillance"},
        )
        return self._to_surveillance_out(item)

    async def process_overdue_surveillance(self) -> int:
        """Mark overdue post-treatment surveillance items and notify Care Circle once."""
        now = utc_now()
        due_rows = await SurveillanceItem.find(
            {
                "status": {"$in": ["upcoming", "due"]},
                "due_at": {"$lt": now},
                "notified_overdue_at": None,
            }
        ).limit(30).to_list()
        circle_ids = list({row.care_circle_id for row in due_rows if row.care_circle_id is not None})
        circle_map = (
            {c.id: c for c in await CareCircle.find({"_id": {"$in": circle_ids}}).to_list()}
            if circle_ids
            else {}
        )
        sent = 0
        for item in due_rows:
            item.status = "overdue"
            item.notified_overdue_at = now
            item.updated_at = now
            await item.save()
            circle = circle_map.get(item.care_circle_id)
            if circle:
                await ws_manager.broadcast_to_users(
                    [str(uid) for uid in {circle.patient_id, *circle.clinician_ids}],
                    WSEventType.CLINICAL_UPDATED,
                    {"care_circle_id": str(circle.id), "kind": "surveillance_overdue", "title": item.title},
                )
            sent += 1
        return sent
