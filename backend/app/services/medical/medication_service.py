"""Oncology treatment cycle, medication schedule, and adherence reminder service."""

from datetime import timedelta
from typing import Optional

from beanie import PydanticObjectId
from fastapi import HTTPException, status

from backend.app.models.medical.medication import Medication, MedicationLog
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.medical import (
    MedicationCreateRequest,
    MedicationLogCreateRequest,
    MedicationLogOut,
    MedicationOut,
    TreatmentCycleCreateRequest,
    TreatmentCycleOut,
    TreatmentCycleUpdateRequest,
)
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager


class MedicationService:
    """Manages treatment cycles, medications, dose logs, and background dose reminders."""

    def __init__(self) -> None:
        self.circle_service = CareCircleService()
        self.user_repo = UserRepository()

    @staticmethod
    def _to_cycle_out(cycle: TreatmentCycle) -> TreatmentCycleOut:
        now = utc_now()
        start = ensure_utc(cycle.start_date) or now
        elapsed_days = max(0, (now - start).days)
        cycle_day = (elapsed_days % max(1, cycle.cycle_length_days)) + 1
        from backend.app.config import get_settings

        hide_clr = bool(get_settings().demo_mode)
        return TreatmentCycleOut(
            id=str(cycle.id),
            care_circle_id=str(cycle.care_circle_id),
            patient_id=str(cycle.patient_id),
            modality=cycle.modality,
            regimen_name=cycle.regimen_name,
            cycle_number=cycle.cycle_number,
            total_cycles=cycle.total_cycles,
            cycle_day=cycle_day,
            cycle_length_days=cycle.cycle_length_days,
            start_date=start,
            next_infusion_at=ensure_utc(cycle.next_infusion_at),
            location=cycle.location,
            notes=cycle.notes,
            status=cycle.status,
            clearance_status=(None if hide_clr else getattr(cycle, "clearance_status", "pending")),
            cleared_by_name=(None if hide_clr else getattr(cycle, "cleared_by_name", None)),
            cleared_at=(None if hide_clr else ensure_utc(getattr(cycle, "cleared_at", None))),
            defer_reason=(None if hide_clr else getattr(cycle, "defer_reason", None)),
        )

    async def create_cycle(
        self, current_user: User, circle_id: str, payload: TreatmentCycleCreateRequest
    ) -> TreatmentCycleOut:
        circle = await self.circle_service.require_access(current_user, circle_id, scope="general")
        if current_user.role != "clinician" or current_user.id not in circle.clinician_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician can create or modify treatment cycles.",
            )
        now = utc_now()
        cycle = TreatmentCycle(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            created_by_id=current_user.id,
            modality=payload.modality,
            regimen_name=payload.regimen_name.strip(),
            cycle_number=payload.cycle_number,
            total_cycles=payload.total_cycles,
            start_date=ensure_utc(payload.start_date) or now,
            cycle_length_days=payload.cycle_length_days,
            next_infusion_at=ensure_utc(payload.next_infusion_at),
            location=payload.location.strip() if payload.location else None,
            notes=payload.notes.strip() if payload.notes else None,
            created_at=now,
            updated_at=now,
        )
        await cycle.insert()
        return self._to_cycle_out(cycle)

    async def list_cycles(self, current_user: User, circle_id: str) -> list[TreatmentCycleOut]:
        circle = await self.circle_service.require_access(current_user, circle_id, scope="general")
        rows = await TreatmentCycle.find(TreatmentCycle.care_circle_id == circle.id).sort("-created_at").to_list()
        return [self._to_cycle_out(c) for c in rows]

    async def update_cycle(
        self, current_user: User, cycle_id: str, payload: TreatmentCycleUpdateRequest
    ) -> TreatmentCycleOut:
        oid = parse_object_id(cycle_id, "cycle_id")
        cycle = await TreatmentCycle.get(oid)
        if cycle is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Treatment cycle not found")
        circle = await self.circle_service.require_access(current_user, str(cycle.care_circle_id))
        if current_user.role != "clinician" or current_user.id not in circle.clinician_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an assigned clinician can create or modify treatment cycles.",
            )
        if payload.cycle_number is not None:
            cycle.cycle_number = payload.cycle_number
        if payload.total_cycles is not None:
            cycle.total_cycles = payload.total_cycles
        if payload.next_infusion_at is not None:
            cycle.next_infusion_at = ensure_utc(payload.next_infusion_at)
        if payload.location is not None:
            cycle.location = payload.location.strip() or None
        if payload.notes is not None:
            cycle.notes = payload.notes.strip() or None
        prev_status = cycle.status
        if payload.status is not None:
            cycle.status = payload.status
        cycle.updated_at = utc_now()
        await cycle.save()
        if prev_status != "completed" and cycle.status == "completed":
            from backend.app.services.medical.clinician_service import ClinicianService

            await ClinicianService.seed_default_surveillance_if_empty(cycle.care_circle_id, cycle.patient_id, current_user.id)
        return self._to_cycle_out(cycle)

    async def _to_med_out(self, med: Medication, today_logs: list[MedicationLog]) -> MedicationOut:
        logs_out = [
            MedicationLogOut(
                id=str(l.id),
                medication_id=str(l.medication_id),
                medication_name=l.medication_name,
                slot_key=l.slot_key,
                status=l.status,
                acted_at=ensure_utc(l.acted_at) or utc_now(),
                skip_reason=l.skip_reason,
            )
            for l in today_logs
        ]
        taken_today = any(l.status == "taken" for l in today_logs)
        return MedicationOut(
            id=str(med.id),
            care_circle_id=str(med.care_circle_id),
            patient_id=str(med.patient_id),
            name=med.name,
            dosage=med.dosage,
            schedule_times=med.schedule_times,
            frequency_type=med.frequency_type,
            instructions=med.instructions,
            is_critical=med.is_critical,
            active=med.active,
            taken_today=taken_today,
            today_logs=logs_out,
        )

    async def create_medication(
        self, current_user: User, circle_id: str, payload: MedicationCreateRequest
    ) -> MedicationOut:
        circle = await self.circle_service.require_access(current_user, circle_id, scope="meds")
        times = [t.strip() for t in payload.schedule_times if t.strip()] or ["08:00"]
        now = utc_now()
        med = Medication(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            created_by_id=current_user.id,
            name=payload.name.strip(),
            dosage=payload.dosage.strip(),
            schedule_times=times[:8],
            frequency_type=payload.frequency_type,
            instructions=payload.instructions.strip() if payload.instructions else None,
            is_critical=payload.is_critical,
            active=True,
            created_at=now,
            updated_at=now,
        )
        await med.insert()
        return await self._to_med_out(med, [])

    async def list_medications(self, current_user: User, circle_id: str) -> list[MedicationOut]:
        circle = await self.circle_service.require_access(current_user, circle_id, scope="meds")
        meds = await Medication.find(
            Medication.care_circle_id == circle.id,
            Medication.active == True,  # noqa: E712
        ).sort("name").to_list()
        start_of_day = utc_now().replace(hour=0, minute=0, second=0, microsecond=0)
        logs = await MedicationLog.find(
            MedicationLog.care_circle_id == circle.id,
            MedicationLog.acted_at >= start_of_day,
        ).sort("-acted_at").to_list()
        by_med: dict[PydanticObjectId, list[MedicationLog]] = {}
        for lg in logs:
            by_med.setdefault(lg.medication_id, []).append(lg)
        return [await self._to_med_out(m, by_med.get(m.id, [])) for m in meds]

    async def log_dose(
        self, current_user: User, med_id: str, payload: MedicationLogCreateRequest
    ) -> MedicationLogOut:
        oid = parse_object_id(med_id, "medication_id")
        med = await Medication.get(oid)
        if med is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Medication not found")
        await self.circle_service.require_access(
            current_user, str(med.care_circle_id), scope="meds", audit_action="log_medication"
        )
        now = utc_now()
        slot_key = payload.slot_key or f"{now.strftime('%Y-%m-%d')}_{now.strftime('%H:%M')}"
        entry = MedicationLog(
            medication_id=med.id,
            care_circle_id=med.care_circle_id,
            patient_id=med.patient_id,
            medication_name=med.name,
            slot_key=slot_key,
            scheduled_for=now,
            status=payload.status,
            acted_at=now,
            acted_by_id=current_user.id,
            skip_reason=payload.skip_reason.strip() if payload.skip_reason else None,
        )
        await entry.insert()
        return MedicationLogOut(
            id=str(entry.id),
            medication_id=str(entry.medication_id),
            medication_name=entry.medication_name,
            slot_key=entry.slot_key,
            status=entry.status,
            acted_at=now,
            skip_reason=entry.skip_reason,
        )

    async def deactivate_medication(self, current_user: User, med_id: str) -> dict[str, str]:
        oid = parse_object_id(med_id, "medication_id")
        med = await Medication.get(oid)
        if med is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Medication not found")
        await self.circle_service.require_access(current_user, str(med.care_circle_id), scope="meds")
        med.active = False
        med.updated_at = utc_now()
        await med.save()
        return {"status": "archived"}

    async def process_due_medication_reminders(self) -> int:
        """Send WebSocket dose reminders and escalate missed critical doses."""
        now = utc_now()
        today_str = now.strftime("%Y-%m-%d")
        hhmm_now = now.strftime("%H:%M")
        sent = 0
        meds = await Medication.find(Medication.active == True).to_list()  # noqa: E712
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        crit_meds = [m for m in meds if m.is_critical and m.frequency_type != "prn"]
        logged_med_ids: set[PydanticObjectId] = set()
        circle_map: dict[PydanticObjectId, object] = {}
        if crit_meds:
            from backend.app.models.medical.care_circle import CareCircle

            crit_med_ids = [m.id for m in crit_meds if m.id is not None]
            crit_circle_ids = list({m.care_circle_id for m in crit_meds if m.care_circle_id is not None})
            if crit_med_ids:
                today_logs = await MedicationLog.find(
                    {"medication_id": {"$in": crit_med_ids}, "acted_at": {"$gte": day_start}}
                ).to_list()
                logged_med_ids = {lg.medication_id for lg in today_logs}
            if crit_circle_ids:
                circles = await CareCircle.find({"_id": {"$in": crit_circle_ids}}).to_list()
                circle_map = {c.id: c for c in circles}

        for med in meds:
            if med.frequency_type == "prn":
                continue
            for tm in med.schedule_times:
                try:
                    hh, mm = (int(part) for part in tm.split(":", 1))
                    sched_dt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                except (ValueError, TypeError):
                    continue
                slot = f"{today_str}_{tm}"
                if tm == hhmm_now and med.last_reminded_slot != slot:
                    await ws_manager.send_to_user(
                        str(med.patient_id),
                        WSEventType.MED_REMINDER_DUE,
                        {
                            "medication_id": str(med.id),
                            "name": med.name,
                            "dosage": med.dosage,
                            "time": tm,
                            "instructions": med.instructions,
                            "is_critical": med.is_critical,
                        },
                    )
                    med.last_reminded_slot = slot
                    await med.save()
                    sent += 1

                if (
                    med.is_critical
                    and (now - sched_dt) >= timedelta(minutes=60)
                    and med.last_escalated_slot != slot
                ):
                    if med.id not in logged_med_ids:
                        circle = circle_map.get(med.care_circle_id)
                        if circle and circle.caregiver_ids:
                            await ws_manager.broadcast_to_users(
                                [str(cid) for cid in circle.caregiver_ids],
                                WSEventType.MED_MISSED_ESCALATED,
                                {
                                    "care_circle_id": str(circle.id),
                                    "medication_id": str(med.id),
                                    "name": med.name,
                                    "dosage": med.dosage,
                                    "scheduled_time": tm,
                                },
                            )
                            alert = TriageAlert(
                                care_circle_id=circle.id,
                                patient_id=circle.patient_id,
                                triggered_by_id=circle.patient_id,
                                source_type="missed_med",
                                source_id=med.id,
                                severity="amber",
                                title=f"Missed Critical Dose: {med.name}",
                                details=f"{med.name} ({med.dosage}) scheduled at {tm} has not been logged.",
                                created_at=now,
                            )
                            await alert.insert()
                        med.last_escalated_slot = slot
                        await med.save()
        return sent
