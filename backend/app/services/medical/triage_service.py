"""Deterministic clinical red-flag triage engine, symptom logging, and Emergency SOS service."""

from typing import Any, Literal, Optional

from beanie import PydanticObjectId
from fastapi import HTTPException, status

from backend.app.models.medical.symptom_log import BodyMapEntry, SymptomLog
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.medical import (
    AlertResolveRequest,
    BodyMapEntrySchema,
    SosTriggerRequest,
    SymptomLogCreateRequest,
    SymptomLogOut,
    TriageAlertOut,
)
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager

CRITICAL_RED_FLAGS = {
    "fever",
    "shortness_of_breath",
    "chest_pain",
    "bleeding",
    "fainting",
    "confusion",
    "uncontrolled_vomiting",
}


class TriageService:
    """Evaluates patient symptoms deterministically and dispatches real-time SOS/triage alerts."""

    def __init__(self) -> None:
        self.circle_service = CareCircleService()
        self.user_repo = UserRepository()

    @staticmethod
    def evaluate_ctcae(payload: SymptomLogCreateRequest) -> dict[str, int]:
        """Deterministic NCI CTCAE v5 toxicity grading (0-4) incorporating ADL/functional impact."""
        grades: dict[str, int] = {}

        if payload.temperature_c is not None:
            if payload.temperature_c > 40.0:
                grades["fever"] = 3
            elif payload.temperature_c >= 39.1:
                grades["fever"] = 2
            elif payload.temperature_c >= 38.0:
                grades["fever"] = 1

        if payload.pain_score > 0:
            if (
                payload.pain_score >= 8
                or (payload.pain_score >= 4 and payload.adl_impact in ("self_care_limited", "urgent"))
            ):
                grades["pain"] = 3
            elif payload.pain_score >= 4 or payload.adl_impact == "mild_iadl":
                grades["pain"] = 2
            else:
                grades["pain"] = 1

        if payload.nausea_score > 0 or payload.oral_intake in ("reduced", "liquids_only", "unable"):
            if payload.oral_intake == "unable" or payload.nausea_score >= 9:
                grades["nausea_oral_intake"] = 3
            elif payload.oral_intake in ("reduced", "liquids_only") or payload.nausea_score >= 5:
                grades["nausea_oral_intake"] = 2
            else:
                grades["nausea_oral_intake"] = 1

        if payload.stools_per_day is not None and payload.stools_per_day > 0:
            if payload.stools_per_day >= 7:
                grades["diarrhea"] = 3
            elif payload.stools_per_day >= 4:
                grades["diarrhea"] = 2
            else:
                grades["diarrhea"] = 1

        if payload.neuropathy_score > 0:
            if (
                payload.neuropathy_score >= 8
                or (payload.neuropathy_score >= 4 and payload.adl_impact in ("self_care_limited", "urgent"))
            ):
                grades["neuropathy"] = 3
            elif payload.neuropathy_score >= 4 or payload.adl_impact == "mild_iadl":
                grades["neuropathy"] = 2
            else:
                grades["neuropathy"] = 1

        if payload.adl_impact == "urgent":
            grades["functional_adl"] = 3
        elif payload.adl_impact == "self_care_limited":
            grades["functional_adl"] = 3
        elif payload.adl_impact == "mild_iadl":
            grades["functional_adl"] = 2

        return grades

    @staticmethod
    def evaluate_triage(
        payload: SymptomLogCreateRequest,
    ) -> tuple[Literal["green", "amber", "red"], list[str], Optional[str]]:
        """Deterministic clinical triage & CTCAE v5 rules executed prior to any LLM interaction."""
        red_reasons: list[str] = []
        amber_reasons: list[str] = []
        ctcae_grades = TriageService.evaluate_ctcae(payload)

        if payload.temperature_c is not None:
            if payload.temperature_c >= 38.0:
                red_reasons.append(f"Fever {payload.temperature_c:.1f}°C (>= 38.0°C neutropenic fever threshold)")
            elif payload.temperature_c >= 37.5:
                amber_reasons.append(f"Elevated temperature {payload.temperature_c:.1f}°C (monitor closely)")

        if payload.spo2 is not None:
            if payload.spo2 < 92:
                red_reasons.append(f"Low SpO2 ({payload.spo2}% < 92%)")
            elif payload.spo2 < 95:
                amber_reasons.append(f"Borderline SpO2 ({payload.spo2}% < 95%)")

        if payload.heart_rate is not None:
            if payload.heart_rate >= 130 or payload.heart_rate < 45:
                red_reasons.append(f"Heart rate {payload.heart_rate} bpm outside safe range")

        if payload.systolic_bp is not None:
            bp_txt = f"{payload.systolic_bp}/{payload.diastolic_bp}" if payload.diastolic_bp else f"{payload.systolic_bp}"
            if payload.systolic_bp < 90 or payload.systolic_bp >= 180:
                red_reasons.append(f"Critical Blood Pressure ({bp_txt} mmHg)")
            elif payload.systolic_bp < 100 or payload.systolic_bp >= 160:
                amber_reasons.append(f"Abnormal Blood Pressure ({bp_txt} mmHg)")

        if payload.urine_output_ml is not None and payload.urine_output_ml < 400:
            amber_reasons.append(f"Low 24h urine output ({payload.urine_output_ml} ml < 400 ml)")

        if getattr(payload, "distress_score", None) is not None and payload.distress_score >= 7:
            amber_reasons.append(
                f"Elevated Psycho-Oncology Distress (Distress Thermometer {payload.distress_score}/10 — support check-in recommended)"
            )

        if payload.pain_score >= 9:
            red_reasons.append(f"Severe pain ({payload.pain_score}/10)")
        elif payload.pain_score >= 7:
            amber_reasons.append(f"High pain score ({payload.pain_score}/10)")

        if payload.nausea_score >= 8:
            amber_reasons.append(f"Severe nausea ({payload.nausea_score}/10)")
        if payload.neuropathy_score >= 7:
            amber_reasons.append(f"Escalating peripheral neuropathy ({payload.neuropathy_score}/10)")
        if payload.hydration_ml is not None and payload.hydration_ml < 500:
            amber_reasons.append(f"Low hydration intake ({payload.hydration_ml} ml)")

        for domain, grade in ctcae_grades.items():
            if grade >= 3:
                red_reasons.append(f"CTCAE Grade {grade} {domain.replace('_', ' ')} — Hold / Modify Dose evaluation advised")

        normalized_flags = {f.strip().lower() for f in payload.red_flags if f.strip()}
        matched_crit = sorted(normalized_flags & CRITICAL_RED_FLAGS)
        if matched_crit:
            red_reasons.append(f"Reported urgent symptoms: {', '.join(matched_crit).replace('_', ' ')}")

        if red_reasons:
            guidance = (
                "URGENT CLINICAL GUIDANCE: Your logged symptoms cross a red-flag safety threshold. "
                "Your Care Circle has been alerted. Please contact your oncology triage hotline or emergency desk right away."
            )
            return "red", red_reasons, guidance
        if amber_reasons:
            guidance = (
                "Same-Day Clinical Review Recommended: Elevated symptoms logged. "
                "Rest, hydrate as advised, and consider messaging or calling your oncology nurse today."
            )
            return "amber", amber_reasons, guidance
        return "green", [], None

    async def _to_symptom_out(
        self, log: SymptomLog, logger_name: str, guidance: Optional[str] = None
    ) -> SymptomLogOut:
        return SymptomLogOut(
            id=str(log.id),
            care_circle_id=str(log.care_circle_id),
            patient_id=str(log.patient_id),
            logged_by_id=str(log.logged_by_id),
            logged_by_name=logger_name,
            recorded_at=ensure_utc(log.recorded_at) or utc_now(),
            temperature_c=log.temperature_c,
            spo2=log.spo2,
            heart_rate=log.heart_rate,
            systolic_bp=getattr(log, "systolic_bp", None),
            diastolic_bp=getattr(log, "diastolic_bp", None),
            weight_kg=log.weight_kg,
            urine_output_ml=getattr(log, "urine_output_ml", None),
            pain_score=log.pain_score,
            nausea_score=log.nausea_score,
            fatigue_score=log.fatigue_score,
            neuropathy_score=log.neuropathy_score,
            appetite_score=log.appetite_score,
            mood_score=log.mood_score,
            distress_score=getattr(log, "distress_score", None),
            distress_factors=list(getattr(log, "distress_factors", []) or []),
            hydration_ml=log.hydration_ml,
            red_flags=log.red_flags,
            stools_per_day=getattr(log, "stools_per_day", None),
            oral_intake=getattr(log, "oral_intake", None),
            adl_impact=getattr(log, "adl_impact", None),
            body_map_entries=[BodyMapEntrySchema(**b.model_dump()) for b in getattr(log, "body_map_entries", [])],
            ctcae_grades=dict(getattr(log, "ctcae_grades", {}) or {}),
            notes=log.notes,
            triage_level=log.triage_level,
            triage_reasons=log.triage_reasons,
            urgent_guidance=guidance,
        )

    async def _to_alert_out(self, alert: TriageAlert, patient_name: str) -> TriageAlertOut:
        return TriageAlertOut(
            id=str(alert.id),
            care_circle_id=str(alert.care_circle_id),
            patient_id=str(alert.patient_id),
            patient_name=patient_name,
            triggered_by_id=str(alert.triggered_by_id),
            source_type=alert.source_type,
            severity=alert.severity,
            title=alert.title,
            details=alert.details,
            snapshot=alert.snapshot,
            status=alert.status,
            acknowledged_by=str(alert.acknowledged_by) if alert.acknowledged_by else None,
            acknowledged_at=ensure_utc(alert.acknowledged_at),
            resolved_by=str(alert.resolved_by) if alert.resolved_by else None,
            resolved_by_name=getattr(alert, "resolved_by_name", None),
            resolved_at=ensure_utc(alert.resolved_at),
            resolution_note=alert.resolution_note,
            pinned_for_oncologist=bool(getattr(alert, "pinned_for_oncologist", False)),
            handoff_note=getattr(alert, "handoff_note", None),
            handoff_by_name=getattr(alert, "handoff_by_name", None),
            handoff_at=ensure_utc(getattr(alert, "handoff_at", None)),
            created_at=ensure_utc(alert.created_at) or utc_now(),
        )

    async def log_symptom(
        self, current_user: User, payload: SymptomLogCreateRequest, *, ip_address: Optional[str] = None
    ) -> SymptomLogOut:
        circle = await self.circle_service.require_access(
            current_user,
            payload.care_circle_id,
            scope="symptoms",
            audit_action="log_symptom",
            ip_address=ip_address,
        )
        level, reasons, guidance = self.evaluate_triage(payload)
        ctcae_grades = self.evaluate_ctcae(payload)
        voice_oid = parse_object_id(payload.voice_attachment_id, "voice_attachment_id") if payload.voice_attachment_id else None
        log = SymptomLog(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            logged_by_id=current_user.id,
            recorded_at=utc_now(),
            temperature_c=payload.temperature_c,
            spo2=payload.spo2,
            heart_rate=payload.heart_rate,
            systolic_bp=payload.systolic_bp,
            diastolic_bp=payload.diastolic_bp,
            weight_kg=payload.weight_kg,
            urine_output_ml=payload.urine_output_ml,
            pain_score=payload.pain_score,
            nausea_score=payload.nausea_score,
            fatigue_score=payload.fatigue_score,
            neuropathy_score=payload.neuropathy_score,
            appetite_score=payload.appetite_score,
            mood_score=payload.mood_score,
            distress_score=getattr(payload, "distress_score", None),
            distress_factors=[f.strip() for f in (getattr(payload, "distress_factors", []) or []) if f.strip()][:12],
            hydration_ml=payload.hydration_ml,
            red_flags=[f.strip() for f in payload.red_flags if f.strip()][:15],
            stools_per_day=payload.stools_per_day,
            oral_intake=payload.oral_intake,
            adl_impact=payload.adl_impact,
            body_map_entries=[BodyMapEntry(**b.model_dump()) for b in payload.body_map_entries[:20]],
            ctcae_grades=ctcae_grades,
            notes=payload.notes.strip() if payload.notes else None,
            voice_attachment_id=voice_oid,
            triage_level=level,
            triage_reasons=reasons,
        )
        await log.insert()

        has_hold_symptom = (
            level == "red"
            or (log.temperature_c is not None and log.temperature_c >= 38.0)
            or "fever" in (log.red_flags or [])
            or any(gr >= 3 for gr in (ctcae_grades or {}).values())
        )
        if has_hold_symptom:
            from backend.app.services.medical.clinician_service import ClinicianService

            await ClinicianService.revoke_cleared_cycles(circle.id)

        if level in ("red", "amber"):
            patient = await self.user_repo.get_by_id(circle.patient_id)
            patient_name = patient.display_name if patient else "Patient"
            alert = TriageAlert(
                care_circle_id=circle.id,
                patient_id=circle.patient_id,
                triggered_by_id=current_user.id,
                source_type="symptom",
                source_id=log.id,
                severity=level,
                title=f"{level.upper()} Triage Alert · {patient_name}",
                details="; ".join(reasons),
                snapshot={
                    "temperature_c": log.temperature_c,
                    "spo2": log.spo2,
                    "heart_rate": log.heart_rate,
                    "pain_score": log.pain_score,
                    "nausea_score": log.nausea_score,
                    "fatigue_score": log.fatigue_score,
                    "conversation_id": str(circle.primary_conversation_id) if circle.primary_conversation_id else None,
                },
                created_at=utc_now(),
            )
            await alert.insert()
            from backend.app.services.medical.clinician_service import ClinicianService

            await ClinicianService.invalidate_roster_cache_for_circle(circle)
            alert_out = await self._to_alert_out(alert, patient_name)
            cg_ids = circle.caregiver_ids if circle.consent_settings.caregiver_symptoms else []
            recipient_ids = [str(uid) for uid in {circle.patient_id, *cg_ids, *circle.clinician_ids}]
            await ws_manager.broadcast_to_users(
                recipient_ids,
                WSEventType.TRIAGE_ALERT,
                alert_out.model_dump(mode="json"),
            )

        return await self._to_symptom_out(log, current_user.display_name, guidance=guidance)

    async def list_symptoms(
        self, current_user: User, circle_id: str, *, limit: int = 30, ip_address: Optional[str] = None
    ) -> list[SymptomLogOut]:
        circle = await self.circle_service.require_access(
            current_user,
            circle_id,
            scope="symptoms",
            audit_action="view_symptoms",
            ip_address=ip_address,
        )
        rows = (
            await SymptomLog.find(SymptomLog.care_circle_id == circle.id)
            .sort("-recorded_at")
            .limit(min(max(limit, 1), 100))
            .to_list()
        )
        uid_set = list({r.logged_by_id for r in rows})
        users = await self.user_repo.get_by_ids(uid_set)
        umap = {u.id: u.display_name for u in users}
        return [await self._to_symptom_out(r, umap.get(r.logged_by_id, "Care Member")) for r in rows]

    async def trigger_sos(
        self, current_user: User, payload: SosTriggerRequest, *, ip_address: Optional[str] = None
    ) -> TriageAlertOut:
        circle = await self.circle_service.require_access(
            current_user,
            payload.care_circle_id,
            scope="general",
            audit_action="trigger_sos",
            ip_address=ip_address,
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        patient_name = patient.display_name if patient else current_user.display_name
        latest = await SymptomLog.find(SymptomLog.care_circle_id == circle.id).sort("-recorded_at").limit(1).to_list()
        snap: dict[str, Any] = {
            "tags": payload.tags[:8],
            "cancer_type": circle.cancer_type,
            "allergies": circle.allergies,
            "conversation_id": str(circle.primary_conversation_id) if circle.primary_conversation_id else None,
        }
        if latest:
            snap["latest_vitals"] = {
                "temperature_c": latest[0].temperature_c,
                "spo2": latest[0].spo2,
                "pain_score": latest[0].pain_score,
                "triage_level": latest[0].triage_level,
            }

        alert = TriageAlert(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            triggered_by_id=current_user.id,
            source_type="sos",
            severity="red",
            title=f"EMERGENCY SOS · {patient_name}",
            details=payload.reason.strip(),
            snapshot=snap,
            created_at=utc_now(),
        )
        await alert.insert()
        from backend.app.services.medical.clinician_service import ClinicianService

        await ClinicianService.revoke_cleared_cycles(circle.id)
        await ClinicianService.invalidate_roster_cache_for_circle(circle)
        out = await self._to_alert_out(alert, patient_name)
        recipient_ids = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(recipient_ids, WSEventType.SOS_TRIGGERED, out.model_dump(mode="json"))
        return out

    @staticmethod
    async def get_held_report_ids(circle_ids: list[PydanticObjectId]) -> set[str]:
        """Return string IDs of reports currently held for clinician review."""
        if not circle_ids:
            return set()
        from backend.app.models.medical.medical_report import MedicalReport

        rows = await MedicalReport.get_pymongo_collection().find(
            {
                "care_circle_id": {"$in": circle_ids},
                "hold_for_clinician_review": True,
                "released_to_patient_at": None,
            },
            {"_id": 1},
        ).to_list(length=200)
        return {str(r["_id"]) for r in rows if r.get("_id") is not None}

    @staticmethod
    async def get_parsing_review_report_ids(circle_ids: list[PydanticObjectId]) -> set[str]:
        """Return string IDs of reports excluded from clinical summaries (needs_parsing_review, dismissed, or superseded)."""
        if not circle_ids:
            return set()
        from backend.app.models.medical.medical_report import MedicalReport

        rows = await MedicalReport.get_pymongo_collection().find(
            {
                "care_circle_id": {"$in": circle_ids},
                "$or": [
                    {"needs_parsing_review": True},
                    {"record_status": {"$in": ["dismissed", "superseded"]}},
                ],
            },
            {"_id": 1},
        ).to_list(length=200)
        return {str(r["_id"]) for r in rows if r.get("_id") is not None}

    @staticmethod
    def is_alert_from_held_report(alert: TriageAlert, held_report_ids: set[str]) -> bool:
        snap = getattr(alert, "snapshot", None) or {}
        if not isinstance(snap, dict):
            return False
        rid = str(snap.get("report_id") or "")
        if rid and rid in held_report_ids:
            return True
        if snap.get("held_for_clinician_review") and not rid:
            return True
        return False

    @staticmethod
    def is_alert_from_excluded_report(alert: TriageAlert, excluded_report_ids: set[str]) -> bool:
        if TriageService.is_alert_from_held_report(alert, excluded_report_ids):
            return True
        snap = getattr(alert, "snapshot", None) or {}
        rid = str(snap.get("report_id") or "") if isinstance(snap, dict) else ""
        return bool(rid and rid in excluded_report_ids)

    async def list_alerts_for_user(self, current_user: User, *, only_open: bool = False) -> list[TriageAlertOut]:
        if (current_user.role or "patient") == "family":
            return []
        circles = await self.circle_service.list_accessible_circles(current_user)
        if not circles:
            return []
        # Never expose clinical alerts to users whose sole link to a circle is family_ids
        clinical_circles = [
            c
            for c in circles
            if current_user.id == c.patient_id
            or current_user.id in c.caregiver_ids
            or current_user.id in c.clinician_ids
        ]
        if not clinical_circles:
            return []
        circle_map = {c.id: c for c in clinical_circles}
        circle_ids = list(circle_map.keys())
        parse_rev_ids = await self.get_parsing_review_report_ids(circle_ids)
        held_report_ids = (
            await self.get_held_report_ids(circle_ids)
            if (current_user.role or "patient") in ("patient", "caregiver")
            else set()
        )
        excluded_ids = parse_rev_ids | held_report_ids
        query = TriageAlert.find({"care_circle_id": {"$in": circle_ids}})
        if only_open:
            query = TriageAlert.find({"care_circle_id": {"$in": circle_ids}, "status": {"$in": ["open", "acknowledged"]}})
        rows = await query.sort([("status", 1), ("severity", -1), ("created_at", -1)]).limit(60).to_list()
        is_pat_or_cg = (current_user.role or "patient") in ("patient", "caregiver")
        visible_rows: list[tuple[TriageAlert, bool]] = []
        for r in rows:
            circle = circle_map.get(r.care_circle_id)
            if circle and current_user.id != circle.patient_id and current_user.id in circle.caregiver_ids and current_user.id not in circle.clinician_ids:
                if r.source_type == "symptom" and not circle.consent_settings.caregiver_symptoms:
                    continue
                if r.source_type == "missed_med" and not circle.consent_settings.caregiver_meds:
                    continue
            if self.is_alert_from_excluded_report(r, parse_rev_ids):
                continue
            if is_pat_or_cg and self.is_alert_from_held_report(r, held_report_ids):
                snap = getattr(r, "snapshot", None) or {}
                if isinstance(snap, dict) and snap.get("flags"):
                    visible_rows.append((r, True))
                continue
            visible_rows.append((r, False))
        pids = list({r.patient_id for r, _ in visible_rows})
        users = await self.user_repo.get_by_ids(pids)
        pmap = {u.id: u.display_name for u in users}
        out_list: list[TriageAlertOut] = []
        from backend.app.services.medical.report_service import ReportService

        for r, redact_alert in visible_rows:
            item = await self._to_alert_out(r, pmap.get(r.patient_id, "Patient"))
            circle = circle_map.get(r.care_circle_id)
            is_cg_no_diag = bool(
                circle
                and current_user.id != circle.patient_id
                and current_user.id in circle.caregiver_ids
                and current_user.id not in circle.clinician_ids
                and not bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
            )
            if redact_alert:
                item = item.model_copy(
                    update={
                        "severity": "red",
                        "title": ReportService.HELD_URGENT_CALL_TITLE,
                        "details": ReportService.HELD_URGENT_CALL_DETAILS,
                        "snapshot": {"call_clinic": True, "held_for_clinician_review": True},
                    }
                )
            elif is_cg_no_diag and isinstance(item.snapshot, dict) and "cancer_type" in item.snapshot:
                clean_snap = {k: v for k, v in item.snapshot.items() if k != "cancer_type"}
                item = item.model_copy(update={"snapshot": clean_snap})
            out_list.append(item)
        return out_list

    async def acknowledge_alert(self, current_user: User, alert_id: str) -> TriageAlertOut:
        if (current_user.role or "patient") == "family":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Extended family cannot access or acknowledge clinical alerts",
            )
        oid = parse_object_id(alert_id, "alert_id")
        alert = await TriageAlert.get(oid)
        if alert is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
        scope = "symptoms" if alert.source_type == "symptom" else ("meds" if alert.source_type == "missed_med" else "general")
        circle = await self.circle_service.require_access(current_user, str(alert.care_circle_id), scope=scope)
        if alert.status == "open":
            alert.status = "acknowledged"
            alert.acknowledged_by = current_user.id
            alert.acknowledged_at = utc_now()
            await alert.save()
        patient = await self.user_repo.get_by_id(circle.patient_id)
        out = await self._to_alert_out(alert, patient.display_name if patient else "Patient")
        cg_allowed = (
            circle.consent_settings.caregiver_symptoms
            if alert.source_type == "symptom"
            else (circle.consent_settings.caregiver_meds if alert.source_type == "missed_med" else True)
        )
        cg_ids = circle.caregiver_ids if cg_allowed else []
        recipient_ids = [str(uid) for uid in {circle.patient_id, *cg_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipient_ids,
            WSEventType.SOS_ACKNOWLEDGED,
            {**out.model_dump(mode="json"), "responder_name": current_user.display_name},
        )
        return out

    async def resolve_alert(self, current_user: User, alert_id: str, payload: AlertResolveRequest) -> TriageAlertOut:
        if (current_user.role or "patient") == "family":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Extended family cannot access or resolve clinical alerts",
            )
        oid = parse_object_id(alert_id, "alert_id")
        alert = await TriageAlert.get(oid)
        if alert is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
        scope = "symptoms" if alert.source_type == "symptom" else ("meds" if alert.source_type == "missed_med" else "general")
        circle = await self.circle_service.require_access(current_user, str(alert.care_circle_id), scope=scope)
        if alert.severity == "red" and (
            current_user.role != "clinician" or current_user.id not in circle.clinician_ids
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician may resolve a RED alert affecting treatment clearance.",
            )
        note = (payload.note or "").strip()
        if len(note) < 3:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A resolution note (at least 3 characters) is required to resolve an alert.",
            )
        if alert.status == "resolved":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Alert already resolved")
        alert.status = "resolved"
        alert.resolved_by = current_user.id
        alert.resolved_by_name = current_user.display_name
        alert.resolved_at = utc_now()
        alert.resolution_note = note[:500]
        await alert.save()
        from backend.app.services.medical.audit_service import AuditService

        await AuditService().record(
            actor_id=current_user.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="resolve_triage_alert",
            resource_type="triage_alert",
            resource_id=str(alert.id),
            reason=note[:500],
            details={"severity": alert.severity, "title": alert.title},
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        out = await self._to_alert_out(alert, patient.display_name if patient else "Patient")
        from backend.app.services.medical.clinician_service import ClinicianService

        await ClinicianService.invalidate_roster_cache_for_circle(circle)
        cg_allowed = (
            circle.consent_settings.caregiver_symptoms
            if alert.source_type == "symptom"
            else (circle.consent_settings.caregiver_meds if alert.source_type == "missed_med" else True)
        )
        cg_ids = circle.caregiver_ids if cg_allowed else []
        recipient_ids = [str(uid) for uid in {circle.patient_id, *cg_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipient_ids,
            WSEventType.SOS_RESOLVED,
            {**out.model_dump(mode="json"), "responder_name": current_user.display_name},
        )
        return out

    @staticmethod
    def _has_possible_fever_text(lower: str) -> bool:
        """Detect fever numbers safely: ignore explicit 'room 101' etc., alert on everything uncertain."""
        import re

        if any(k in lower for k in ("100.4", "38.0", "38.2", "38.5", "39.", "40.", "high fever")):
            return True
        if re.search(r"\b(?:3[89]\.\d|4[0-2]\.\d|10[0-5]\.\d)\b", lower):
            return True
        non_temp_prefix_re = re.compile(
            r"(?:\b(?:room|rm|apt|apartment|suite|ste|ward|bus|flat|bed|floor|flr|hwy|highway|route|rte|ext|extension|call|dial|page|chapter|ch|unit|block|gate|pin|class|course|oncology|chemo|no|number)\.?|#)\s*$"
        )
        temp_suffix_re = re.compile(r"^\s*(?:°|º|deg(?:ree|rees)?\b|f\b|fahrenheit\b)")
        for m in re.finditer(r"(?<!\d)(10[1-5])(?!\d)", lower):
            after = lower[m.end():m.end() + 14]
            if temp_suffix_re.match(after):
                return True
            if after and after[0].isalpha():
                # e.g. "101f", "101c" already caught above; reject non-temp alphanumeric codes like "101a" after "room"
                before = lower[max(0, m.start() - 28):m.start()]
                if non_temp_prefix_re.search(before):
                    continue
                return True
            before = lower[max(0, m.start() - 28):m.start()]
            if non_temp_prefix_re.search(before):
                continue
            return True
        return False

    async def inspect_chat_red_flags(
        self, care_circle_id: PydanticObjectId, sender: User, conversation_id: PydanticObjectId, text: str
    ) -> Optional[TriageAlertOut]:
        """Auto-detect dangerous symptoms typed directly inside Clinical or Family chat rooms."""
        lower = text.lower()
        hits: list[str] = []
        if any(k in lower for k in ("chest pain", "trouble breathing", "can't breathe", "cant breathe", "shortness of breath")):
            hits.append("Breathing / Chest pain emergency symptom")
        if any(k in lower for k in ("heavy bleeding", "vomiting blood", "fainted", "passed out")):
            hits.append("Bleeding / Fainting red-flag symptom")
        if self._has_possible_fever_text(lower):
            hits.append("Possible fever >= 38.0°C / 100.4°F")
        if not hits:
            return None

        from backend.app.models.medical.care_circle import CareCircle

        circle = await CareCircle.get(care_circle_id)
        if circle is None:
            return None
        patient = await self.user_repo.get_by_id(circle.patient_id)
        patient_name = patient.display_name if patient else sender.display_name
        alert = TriageAlert(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            triggered_by_id=sender.id,
            source_type="symptom",
            severity="red",
            title=f"RED Chat Safety Alert · {patient_name}",
            details=f"{'; '.join(hits)} detected in chat: \"{text[:140]}\"",
            snapshot={"conversation_id": str(conversation_id), "detected_in_chat": True},
            created_at=utc_now(),
        )
        await alert.insert()
        from backend.app.services.medical.clinician_service import ClinicianService

        await ClinicianService.revoke_cleared_cycles(circle.id)
        await ClinicianService.invalidate_roster_cache_for_circle(circle)
        out = await self._to_alert_out(alert, patient_name)
        cg_ids = circle.caregiver_ids if circle.consent_settings.caregiver_symptoms else []
        recipients = [str(uid) for uid in {circle.patient_id, *cg_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(recipients, WSEventType.TRIAGE_ALERT, out.model_dump(mode="json"))
        return out
