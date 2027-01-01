"""Cancer-specific daily check-in packs, ER Emergency Wallet Card, and 2-4 week Doctor Visit Summary."""

from datetime import timedelta
from functools import lru_cache
from typing import Any, Optional

from fastapi import HTTPException, status

from backend.app.models.medical.activity_log import ActivityLog
from backend.app.models.medical.care_circle import CareCircle
from backend.app.models.medical.clinical_note import ClinicalOrder, PainPin
from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.medical.medication import Medication, MedicationLog
from backend.app.models.medical.symptom_log import SymptomLog
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.message import Message
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.medical import (
    ActivityLogCreate,
    DailyCheckinRequest,
    ErEmergencyCardOut,
    QuestionPackOut,
    SymptomLogCreateRequest,
    VisitSummaryOut,
)
from backend.app.services.medical.activity_service import ActivityService
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.services.medical.comfort_service import ComfortService
from backend.app.services.medical.report_service import NON_DIAGNOSTIC_DISCLAIMER
from backend.app.services.medical.triage_service import TriageService
from backend.app.utils import ensure_utc, utc_now


class CarePackService:
    """Provides adaptive oncology check-ins, ER cards, and longitudinal visit briefs."""

    def __init__(self) -> None:
        self.circle_service = CareCircleService()
        self.user_repo = UserRepository()

    @staticmethod
    @lru_cache(maxsize=64)
    def _detect_cancer_profile(cancer_type: Optional[str]) -> tuple[str, list[dict[str, Any]]]:
        raw = (cancer_type or "").strip().lower()
        if any(k in raw for k in ("lung", "thorac", "mesotheli")):
            return "lung", [
                {"id": "breathing", "prompt": "Any shortness of breath or trouble breathing at rest or walking?", "flag": "shortness_of_breath"},
                {"id": "cough", "prompt": "Any new chest pain or worsening cough?", "flag": "chest_pain"},
            ]
        if any(k in raw for k in ("throat", "oral", "head", "neck", "stomach", "gastric", "esophag")):
            return "gi_oral", [
                {"id": "swallow", "prompt": "Are you having painful mouth sores or trouble swallowing liquids?", "flag": "uncontrolled_vomiting"},
                {"id": "bleed", "prompt": "Any unusual bleeding or dark stools?", "flag": "bleeding"},
            ]
        if any(k in raw for k in ("leukemia", "lymphoma", "myeloma", "blood")):
            return "hematologic", [
                {"id": "bruising", "prompt": "Any unusual bleeding, nosebleeds, or new bruising?", "flag": "bleeding"},
                {"id": "dizzy", "prompt": "Any severe dizziness, fainting, or chills?", "flag": "fainting"},
            ]
        if any(k in raw for k in ("breast", "colon", "colorectal", "ovarian", "prostate")):
            return "solid_tumor", [
                {"id": "neuro", "prompt": "Any new numbness or tingling in fingers/toes?", "flag": "neuropathy_note"},
                {"id": "vomit", "prompt": "Unable to keep liquids or pills down today?", "flag": "uncontrolled_vomiting"},
            ]
        return "general", [
            {"id": "breathing", "prompt": "Any chest pain or trouble breathing?", "flag": "shortness_of_breath"},
            {"id": "vomit", "prompt": "Any difficulty keeping food or water down today?", "flag": "uncontrolled_vomiting"},
        ]

    async def get_question_pack(self, current_user: User, circle_id: str) -> QuestionPackOut:
        circle = await self.circle_service.require_access(current_user, circle_id)
        pack_key, extra_questions = self._detect_cancer_profile(circle.cancer_type)
        base_questions = [
            {"id": "energy", "prompt": "How is your energy today (1 low - 10 great)?", "type": "scale"},
            {"id": "fever", "prompt": "Any fever (38.0°C / 100.4°F+) or chills right now?", "type": "boolean", "flag": "fever"},
            {"id": "fluids", "prompt": "Are you keeping water and food down comfortably?", "type": "nutrition"},
            {"id": "pain", "prompt": "Current pain level (0 none - 10 severe)?", "type": "scale"},
        ]
        return QuestionPackOut(
            care_circle_id=str(circle.id),
            cancer_type=circle.cancer_type,
            pack_key=pack_key,
            questions=[*base_questions, *extra_questions],
        )

    async def submit_daily_checkin(
        self, current_user: User, circle_id: str, payload: DailyCheckinRequest
    ) -> dict[str, object]:
        circle = await self.circle_service.require_access(current_user, circle_id)
        red_flags = list(payload.red_flags)
        if payload.fever_or_chills and "fever" not in red_flags:
            red_flags.append("fever")

        symptom_out = await TriageService().log_symptom(
            current_user,
            SymptomLogCreateRequest(
                care_circle_id=str(circle.id),
                temperature_c=payload.temperature_c,
                spo2=payload.spo2,
                heart_rate=payload.heart_rate,
                systolic_bp=payload.systolic_bp,
                diastolic_bp=payload.diastolic_bp,
                weight_kg=payload.weight_kg,
                urine_output_ml=payload.urine_output_ml,
                distress_score=payload.distress_score,
                distress_factors=payload.distress_factors,
                pain_score=payload.pain_score,
                nausea_score=payload.nausea_score,
                fatigue_score=max(0, 10 - payload.energy_score),
                neuropathy_score=payload.neuropathy_score,
                red_flags=red_flags,
                stools_per_day=payload.stools_per_day,
                oral_intake=payload.oral_intake,
                adl_impact=payload.adl_impact,
                body_map_entries=payload.body_map_entries,
                notes=payload.notes,
            ),
        )
        activity_out = await ActivityService().log_activity(
            current_user,
            str(circle.id),
            ActivityLogCreate(
                water_ml=payload.water_ml,
                nutrition_status=payload.nutrition_status,
                energy_score=payload.energy_score,
                sleep_hours=payload.sleep_hours,
                notes=payload.notes,
            ),
        )
        topic = "general"
        if payload.nausea_score >= 4:
            topic = "nausea"
        elif payload.neuropathy_score >= 4:
            topic = "neuropathy"
        elif payload.energy_score <= 4:
            topic = "fatigue"
        elif payload.pain_score >= 4:
            topic = "pain"
        return {
            "symptom": symptom_out.model_dump(mode="json"),
            "activity": activity_out.model_dump(mode="json"),
            "comfort_tips": ComfortService.get_tips(topic),
            "disclaimer": NON_DIAGNOSTIC_DISCLAIMER,
        }

    async def compose_er_card(
        self,
        circle: CareCircle,
        *,
        redact_diagnosis: bool = False,
        redact_reports: bool = False,
    ) -> ErEmergencyCardOut:
        """Assemble non-audited ER Emergency Card payload for a CareCircle."""
        patient = await self.user_repo.get_by_id(circle.patient_id)
        clinicians = await self.user_repo.get_by_ids(circle.clinician_ids)
        cycles = await TreatmentCycle.find(TreatmentCycle.care_circle_id == circle.id).to_list()
        phase = ActivityService.compute_cycle_phase(cycles)
        meds = await Medication.find(
            Medication.care_circle_id == circle.id,
            Medication.active == True,  # noqa: E712
        ).to_list()
        open_alerts = await TriageAlert.find(
            TriageAlert.care_circle_id == circle.id,
            TriageAlert.status != "resolved",
        ).sort("-created_at").limit(12).to_list()
        recent_orders = await ClinicalOrder.find(
            ClinicalOrder.care_circle_id == circle.id,
            ClinicalOrder.status != "cancelled",
        ).sort("-created_at").limit(12).to_list()

        held_report_ids = await TriageService.get_held_report_ids([circle.id])
        parse_rev_ids = await TriageService.get_parsing_review_report_ids([circle.id])
        excluded_alert_report_ids = held_report_ids | parse_rev_ids
        seen_alerts = set()
        extra_notes = []
        for a in open_alerts:
            if TriageService.is_alert_from_excluded_report(a, excluded_alert_report_ids):
                continue
            if redact_reports and a.source_type == "symptom" and isinstance(getattr(a, "snapshot", None), dict) and a.snapshot.get("report_id"):
                continue
            key = ((a.severity or "").lower(), (a.title or "").strip().lower())
            if key in seen_alerts:
                continue
            seen_alerts.add(key)
            extra_notes.append(f"Active Alert [{a.severity.upper()}]: {a.title}")
            if len(extra_notes) >= 4:
                break

        seen_orders = set()
        order_notes = []
        for o in recent_orders:
            key = (o.title or "").strip().lower()
            if key in seen_orders:
                continue
            seen_orders.add(key)
            order_notes.append(f"Clinical Order: {o.title}")
            if len(order_notes) >= 4:
                break
        extra_notes.extend(order_notes)
        precaution = (
            "ONCOLOGY EMERGENCY NOTE: Evaluate promptly for febrile neutropenia if temperature >= 38.0°C (100.4°F)."
            + (" | " + " ; ".join(extra_notes[:4]) if extra_notes else "")
        )

        return ErEmergencyCardOut(
            care_circle_id=str(circle.id),
            patient_name=patient.display_name if patient else "Patient",
            cancer_type=None if redact_diagnosis else circle.cancer_type,
            stage=None if redact_diagnosis else circle.stage,
            diagnosis_summary=None if redact_diagnosis else circle.diagnosis_summary,
            allergies=circle.allergies,
            active_regimen=phase.regimen_name,
            cycle_status=(
                f"Cycle {phase.cycle_number}/{phase.total_cycles} · Day {phase.cycle_day} ({phase.phase_label})"
                if phase.has_active_cycle
                else "No active cycle recorded"
            ),
            is_nadir_window=phase.is_nadir_window,
            active_medications=[
                f"{m.name} ({m.dosage})" + (" [CRITICAL]" if m.is_critical else "") for m in meds
            ],
            emergency_contact_name=circle.emergency_contact_name,
            emergency_contact_phone=circle.emergency_contact_phone,
            oncologists=[
                f"{u.display_name}" + (f" ({u.specialty})" if u.specialty else "") for u in clinicians
            ],
            precaution_note=precaution,
            generated_at=utc_now(),
        )

    async def get_er_emergency_card(
        self, current_user: User, circle_id: str, *, ip_address: Optional[str] = None
    ) -> ErEmergencyCardOut:
        circle = await self.circle_service.require_access(
            current_user, circle_id, scope="general", audit_action="view_er_card", ip_address=ip_address
        )
        is_cg_only = (
            current_user.id != circle.patient_id
            and current_user.id in circle.caregiver_ids
            and current_user.id not in circle.clinician_ids
        )
        return await self.compose_er_card(
            circle,
            redact_diagnosis=is_cg_only and not bool(getattr(circle.consent_settings, "caregiver_diagnosis", False)),
            redact_reports=is_cg_only and not bool(getattr(circle.consent_settings, "caregiver_reports", False)),
        )

    async def build_visit_summary(
        self, current_user: User, circle_id: str, *, days: int = 28, ip_address: Optional[str] = None
    ) -> VisitSummaryOut:
        circle = await self.circle_service.require_access(
            current_user, circle_id, scope="ai_briefs", audit_action="generate_visit_summary", ip_address=ip_address
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        window_days = min(max(days, 7), 60)
        since = utc_now() - timedelta(days=window_days)

        syms = await SymptomLog.find(
            SymptomLog.care_circle_id == circle.id,
            SymptomLog.recorded_at >= since,
        ).sort("-recorded_at").to_list()
        acts = await ActivityLog.find(
            ActivityLog.care_circle_id == circle.id,
            ActivityLog.recorded_at >= since,
        ).to_list()
        alerts = await TriageAlert.find(
            TriageAlert.care_circle_id == circle.id,
            TriageAlert.created_at >= since,
        ).to_list()
        meds = await Medication.find(
            Medication.care_circle_id == circle.id,
            Medication.active == True,  # noqa: E712
        ).to_list()
        med_logs = await MedicationLog.find(
            MedicationLog.care_circle_id == circle.id,
            MedicationLog.acted_at >= since,
        ).to_list()
        reps = await MedicalReport.find(
            {
                "care_circle_id": circle.id,
                "report_date": {"$gte": since},
                "record_status": {"$nin": ["dismissed", "superseded"]},
            }
        ).sort("-report_date").limit(5).to_list()
        held_report_ids = await TriageService.get_held_report_ids([circle.id])
        parse_rev_ids = await TriageService.get_parsing_review_report_ids([circle.id])
        excluded_alert_report_ids = parse_rev_ids | (
            held_report_ids if (current_user.role or "patient") in ("patient", "caregiver") else set()
        )
        alerts = [
            a for a in alerts if not TriageService.is_alert_from_excluded_report(a, excluded_alert_report_ids)
        ]
        orders = await ClinicalOrder.find(
            ClinicalOrder.care_circle_id == circle.id,
            ClinicalOrder.status != "cancelled",
        ).sort("-created_at").limit(6).to_list()
        pins = await PainPin.find(
            PainPin.care_circle_id == circle.id,
        ).sort("-created_at").limit(6).to_list()

        n_sym = len(syms)
        avg_pain = round(sum(s.pain_score for s in syms) / n_sym, 1) if n_sym else 0.0
        avg_nausea = round(sum(s.nausea_score for s in syms) / n_sym, 1) if n_sym else 0.0
        avg_fatigue = round(sum(s.fatigue_score for s in syms) / n_sym, 1) if n_sym else 0.0
        avg_neuro = round(sum(s.neuropathy_score for s in syms) / n_sym, 1) if n_sym else 0.0
        temps = [s.temperature_c for s in syms if s.temperature_c is not None]
        max_temp = max(temps) if temps else None

        taken_cnt = sum(1 for l in med_logs if l.status == "taken")
        adherence_pct = round((taken_cnt / len(med_logs)) * 100) if med_logs else 100

        by_day_water: dict[str, int] = {}
        for a in acts:
            by_day_water[a.date_key] = by_day_water.get(a.date_key, 0) + a.water_ml
        avg_water_ml = round(sum(by_day_water.values()) / len(by_day_water)) if by_day_water else 0

        chat_highlights: list[str] = []
        clin_cid = circle.clinical_conversation_id or circle.primary_conversation_id
        if clin_cid:
            recent_msgs = await Message.find(
                Message.conversation_id == clin_cid,
                Message.created_at >= since,
                Message.deleted_at == None,  # noqa: E711
            ).sort("-created_at").limit(8).to_list()
            chat_highlights = [m.content[:140] for m in recent_msgs if m.content.strip()]

        smart_questions: list[str] = []
        if max_temp is not None and max_temp >= 38.0:
            smart_questions.append(
                f"I recorded a fever reaching {max_temp:.1f}°C in the last {window_days} days — does my WBC/ANC need checking before next chemo?"
            )
        if avg_neuro >= 4.0:
            smart_questions.append(
                f"My average neuropathy/tingling score was {avg_neuro}/10 — should my dose or supportive care be adjusted?"
            )
        if avg_nausea >= 4.0 or (avg_water_ml and avg_water_ml < 1200):
            smart_questions.append(
                "With nausea or lower daily fluids, can we review my anti-nausea timing or IV hydration options?"
            )
        if avg_pain >= 5.0:
            smart_questions.append(
                f"My average pain rating was {avg_pain}/10 — what is the safest pain relief plan between infusions?"
            )
        smart_questions.append("Are my latest lab counts and recovery trends on track for my next scheduled cycle?")

        is_cg_only = (
            current_user.id != circle.patient_id
            and current_user.id in circle.caregiver_ids
            and current_user.id not in circle.clinician_ids
        )
        allow_cg_diag = (not is_cg_only) or bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
        allow_cg_reps = (not is_cg_only) or bool(getattr(circle.consent_settings, "caregiver_reports", False))
        flagged_labs = []
        if allow_cg_reps:
            for r in reps:
                if getattr(r, "record_status", "active") != "active":
                    continue
                is_held = bool(getattr(r, "hold_for_clinician_review", False)) and not getattr(r, "released_to_patient_at", None)
                if is_held and current_user.role in ("patient", "caregiver"):
                    flagged_labs.append("Report pending doctor review: Your doctor will explain this")
                    continue
                if getattr(r, "needs_parsing_review", False):
                    flagged_labs.append(f"{r.title}: Flagged for parsing/unit review (excluded)")
                    continue
                for b in r.biomarkers:
                    if getattr(b, "needs_review", False) or b.flag == "needs_review":
                        continue
                    if b.flag != "normal":
                        flagged_labs.append(f"{r.title}: {b.name} {b.value} {b.unit} ({b.flag})")

        cycles = await TreatmentCycle.find(TreatmentCycle.care_circle_id == circle.id).to_list()
        phase = ActivityService.compute_cycle_phase(cycles)

        order_lines = [f"- [{o.priority.upper()}] {o.title}" + (f" ({o.instructions})" if o.instructions else "") for o in orders]
        pin_lines = [f"- {pp.mesh_label}: {pp.severity}/10 (CTCAE G{pp.ctcae_grade})" for pp in pins]
        diag_label = (circle.cancer_type or "Not set") if allow_cg_diag else "Private (patient choice)"

        md_lines = [
            f"# Oncology Visit Summary ({window_days} Days)",
            f"**Patient:** {patient.display_name if patient else 'Patient'} | **Diagnosis:** {diag_label}",
            f"**Cycle Status:** {phase.phase_label} ({phase.regimen_name or 'N/A'})",
            f"**Symptoms ({n_sym} check-ins):** Avg Pain {avg_pain}/10 · Nausea {avg_nausea}/10 · Fatigue {avg_fatigue}/10 · Neuropathy {avg_neuro}/10",
            f"**Triage Alerts:** {sum(1 for a in alerts if a.severity == 'red')} RED · {sum(1 for a in alerts if a.severity == 'amber')} AMBER | **Peak Temp:** {f'{max_temp:.1f}°C' if max_temp else 'None logged'}",
            f"**Medications ({len(meds)} active):** {adherence_pct}% logged adherence | **Avg Daily Hydration:** {avg_water_ml} ml",
            *(["", "## Active Clinical Orders & Dose Adjustments", *order_lines] if order_lines else []),
            *(["", "## 3D Symptom Body Map Pins", *pin_lines] if pin_lines else []),
            *(["", "## Flagged Lab & Scan Markers", *[f"- {fl}" for fl in flagged_labs[:8]]] if flagged_labs else []),
            "",
            "## Suggested Questions for Your Oncologist",
            *[f"- {q}" for q in smart_questions[:5]],
            "",
            f"_{NON_DIAGNOSTIC_DISCLAIMER}_",
        ]

        return VisitSummaryOut(
            care_circle_id=str(circle.id),
            patient_name=patient.display_name if patient else "Patient",
            cancer_type=(circle.cancer_type if allow_cg_diag else None),
            window_days=window_days,
            symptom_checkins=n_sym,
            avg_pain=avg_pain,
            avg_nausea=avg_nausea,
            avg_fatigue=avg_fatigue,
            avg_neuropathy=avg_neuro,
            max_temp_c=max_temp,
            red_alerts_count=sum(1 for a in alerts if a.severity == "red"),
            amber_alerts_count=sum(1 for a in alerts if a.severity == "amber"),
            medication_adherence_pct=adherence_pct,
            avg_daily_water_ml=avg_water_ml,
            flagged_biomarkers=flagged_labs[:8],
            chat_highlights=chat_highlights[:6],
            suggested_questions=smart_questions[:5],
            printable_markdown="\n".join(md_lines),
            disclaimer=NON_DIAGNOSTIC_DISCLAIMER,
            generated_at=utc_now(),
        )
