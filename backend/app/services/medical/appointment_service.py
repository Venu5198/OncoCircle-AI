"""Scheduled clinic visit and infusion appointment tracking service."""

from fastapi import HTTPException, status

from backend.app.models.medical.appointment import CareAppointment
from backend.app.models.user import User
from backend.app.schemas.medical import (
    AppointmentCreateRequest,
    AppointmentOut,
    AppointmentUpdateRequest,
)
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager


class AppointmentService:
    """Manages oncology appointments within authorized CareCircles."""

    def __init__(self) -> None:
        self.circle_service = CareCircleService()

    @staticmethod
    async def _broadcast_calendar(circle, appt_id: str, kind: str) -> None:
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CALENDAR_UPDATED,
            {"care_circle_id": str(circle.id), "kind": kind, "appointment_id": appt_id},
        )

    @staticmethod
    def _to_out(appt: CareAppointment) -> AppointmentOut:
        return AppointmentOut(
            id=str(appt.id),
            care_circle_id=str(appt.care_circle_id),
            patient_id=str(appt.patient_id),
            clinician_id=str(appt.clinician_id) if getattr(appt, "clinician_id", None) else None,
            title=appt.title,
            appointment_type=appt.appointment_type,
            scheduled_at=ensure_utc(appt.scheduled_at) or utc_now(),
            slot_duration_min=int(getattr(appt, "slot_duration_min", 30) or 30),
            consultation_mode=getattr(appt, "consultation_mode", "in_person") or "in_person",
            cycle_number=getattr(appt, "cycle_number", None),
            location=appt.location,
            doctor_name=appt.doctor_name,
            prep_notes=appt.prep_notes,
            status=appt.status,
            requested_slot_at=ensure_utc(getattr(appt, "requested_slot_at", None)),
            reschedule_reason=getattr(appt, "reschedule_reason", None),
            queue_token=getattr(appt, "queue_token", None),
            queue_stage=getattr(appt, "queue_stage", "none") or "none",
            chair_or_room=getattr(appt, "chair_or_room", None),
            estimated_wait_min=getattr(appt, "estimated_wait_min", None),
            created_at=ensure_utc(appt.created_at) or utc_now(),
        )

    async def list_appointments(self, user: User, circle_id: str) -> list[AppointmentOut]:
        circle = await self.circle_service.require_access(user, circle_id, scope="hospital_ops")
        rows = (
            await CareAppointment.find(CareAppointment.care_circle_id == circle.id)
            .sort("+scheduled_at")
            .to_list()
        )
        return [self._to_out(r) for r in rows]

    async def create_appointment(
        self, user: User, circle_id: str, payload: AppointmentCreateRequest
    ) -> AppointmentOut:
        circle = await self.circle_service.require_access(
            user, circle_id, scope="hospital_ops", audit_action="create_appointment"
        )
        initial_status = "requested" if getattr(payload, "is_request", False) else "scheduled"
        clin_oid = parse_object_id(payload.clinician_id, "clinician_id") if getattr(payload, "clinician_id", None) else None
        appt = CareAppointment(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            created_by_id=user.id,
            clinician_id=clin_oid,
            title=payload.title.strip(),
            appointment_type=payload.appointment_type,
            scheduled_at=ensure_utc(payload.scheduled_at) or utc_now(),
            slot_duration_min=int(getattr(payload, "slot_duration_min", 30) or 30),
            consultation_mode=getattr(payload, "consultation_mode", "in_person") or "in_person",
            cycle_number=getattr(payload, "cycle_number", None),
            requested_slot_at=ensure_utc(payload.scheduled_at) if initial_status == "requested" else None,
            location=payload.location.strip() if payload.location else None,
            doctor_name=payload.doctor_name.strip() if payload.doctor_name else None,
            prep_notes=payload.prep_notes.strip() if payload.prep_notes else None,
            status=initial_status,
            created_at=utc_now(),
        )
        await appt.insert()
        await self._broadcast_calendar(circle, str(appt.id), "appointment_created")
        return self._to_out(appt)

    async def update_appointment(
        self, user: User, appointment_id: str, payload: AppointmentUpdateRequest
    ) -> AppointmentOut:
        oid = parse_object_id(appointment_id, "appointment_id")
        appt = await CareAppointment.get(oid)
        if appt is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")
        circle = await self.circle_service.require_access(user, str(appt.care_circle_id), scope="hospital_ops")
        if payload.status is not None:
            appt.status = payload.status
        if payload.scheduled_at is not None:
            appt.scheduled_at = ensure_utc(payload.scheduled_at) or appt.scheduled_at
        if payload.requested_slot_at is not None:
            appt.requested_slot_at = ensure_utc(payload.requested_slot_at)
        if payload.reschedule_reason is not None:
            appt.reschedule_reason = payload.reschedule_reason.strip() or None
        if payload.location is not None:
            appt.location = payload.location.strip() or None
        if payload.prep_notes is not None:
            appt.prep_notes = payload.prep_notes.strip() or None
        if payload.queue_token is not None:
            appt.queue_token = payload.queue_token.strip() or None
        if payload.queue_stage is not None:
            appt.queue_stage = payload.queue_stage
        if payload.chair_or_room is not None:
            appt.chair_or_room = payload.chair_or_room.strip() or None
        if payload.estimated_wait_min is not None:
            appt.estimated_wait_min = payload.estimated_wait_min
        await appt.save()
        await self._broadcast_calendar(circle, str(appt.id), "appointment_updated")
        return self._to_out(appt)

    async def delete_appointment(self, user: User, appointment_id: str) -> dict[str, str]:
        oid = parse_object_id(appointment_id, "appointment_id")
        appt = await CareAppointment.get(oid)
        if appt is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")
        circle = await self.circle_service.require_access(user, str(appt.care_circle_id))
        await appt.delete()
        await self._broadcast_calendar(circle, appointment_id, "appointment_deleted")
        return {"status": "deleted", "appointment_id": appointment_id}
