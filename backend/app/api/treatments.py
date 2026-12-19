"""Treatment cycles, chemotherapy timeline, and medication adherence routes."""

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, Response, status

from backend.app.dependencies import get_current_user
from backend.app.models.user import User
from backend.app.schemas.medical import (
    AppointmentCreateRequest,
    AppointmentOut,
    AppointmentUpdateRequest,
    CalendarBookResultOut,
    CalendarSlotBookRequest,
    CalendarSlotOut,
    CareCalendarOut,
    ClinicianScheduleEntryOut,
    DoctorAvailabilityOut,
    DoctorAvailabilityUpsertRequest,
    MedicationCreateRequest,
    MedicationLogCreateRequest,
    MedicationLogOut,
    MedicationOut,
    TreatmentCycleCreateRequest,
    TreatmentCycleOut,
    TreatmentCycleUpdateRequest,
)
from backend.app.services.medical.appointment_service import AppointmentService
from backend.app.services.medical.calendar_service import CalendarService
from backend.app.services.medical.medication_service import MedicationService

router = APIRouter(prefix="/api", tags=["treatments-meds"])


@router.get("/care-circles/{circle_id}/cycles", response_model=list[TreatmentCycleOut])
async def list_treatment_cycles(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> list[TreatmentCycleOut]:
    return await MedicationService().list_cycles(current_user, circle_id)


@router.post(
    "/care-circles/{circle_id}/cycles",
    response_model=TreatmentCycleOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_treatment_cycle(
    circle_id: str,
    payload: TreatmentCycleCreateRequest,
    current_user: User = Depends(get_current_user),
) -> TreatmentCycleOut:
    return await MedicationService().create_cycle(current_user, circle_id, payload)


@router.patch("/cycles/{cycle_id}", response_model=TreatmentCycleOut)
async def update_treatment_cycle(
    cycle_id: str,
    payload: TreatmentCycleUpdateRequest,
    current_user: User = Depends(get_current_user),
) -> TreatmentCycleOut:
    return await MedicationService().update_cycle(current_user, cycle_id, payload)


@router.get("/care-circles/{circle_id}/medications", response_model=list[MedicationOut])
async def list_medications(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> list[MedicationOut]:
    return await MedicationService().list_medications(current_user, circle_id)


@router.post(
    "/care-circles/{circle_id}/medications",
    response_model=MedicationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_medication(
    circle_id: str,
    payload: MedicationCreateRequest,
    current_user: User = Depends(get_current_user),
) -> MedicationOut:
    return await MedicationService().create_medication(current_user, circle_id, payload)


@router.post(
    "/medications/{med_id}/log",
    response_model=MedicationLogOut,
    status_code=status.HTTP_201_CREATED,
)
async def log_medication_dose(
    med_id: str,
    payload: MedicationLogCreateRequest,
    current_user: User = Depends(get_current_user),
) -> MedicationLogOut:
    return await MedicationService().log_dose(current_user, med_id, payload)


@router.delete("/medications/{med_id}")
async def deactivate_medication(
    med_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    return await MedicationService().deactivate_medication(current_user, med_id)


@router.get("/care-circles/{circle_id}/appointments", response_model=list[AppointmentOut])
async def list_appointments(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> list[AppointmentOut]:
    return await AppointmentService().list_appointments(current_user, circle_id)


@router.post(
    "/care-circles/{circle_id}/appointments",
    response_model=AppointmentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_appointment(
    circle_id: str,
    payload: AppointmentCreateRequest,
    current_user: User = Depends(get_current_user),
) -> AppointmentOut:
    return await AppointmentService().create_appointment(current_user, circle_id, payload)


@router.patch("/appointments/{appointment_id}", response_model=AppointmentOut)
async def update_appointment(
    appointment_id: str,
    payload: AppointmentUpdateRequest,
    current_user: User = Depends(get_current_user),
) -> AppointmentOut:
    return await AppointmentService().update_appointment(current_user, appointment_id, payload)


@router.delete("/appointments/{appointment_id}")
async def delete_appointment(
    appointment_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    return await AppointmentService().delete_appointment(current_user, appointment_id)


@router.get("/care-circles/{circle_id}/calendar", response_model=CareCalendarOut)
async def get_care_calendar(
    circle_id: str,
    month: Optional[str] = Query(default=None, description="YYYY-MM month"),
    current_user: User = Depends(get_current_user),
) -> CareCalendarOut:
    return await CalendarService().get_circle_calendar(current_user, circle_id, month_str=month)


@router.get("/care-circles/{circle_id}/calendar/slots", response_model=list[CalendarSlotOut])
async def list_calendar_slots(
    circle_id: str,
    date: Optional[str] = Query(default=None, description="YYYY-MM-DD date"),
    clinician_id: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
) -> list[CalendarSlotOut]:
    return await CalendarService().list_slots_for_date(
        current_user, circle_id, date_str=date, clinician_id=clinician_id
    )


@router.post(
    "/care-circles/{circle_id}/calendar/book",
    response_model=CalendarBookResultOut,
    status_code=status.HTTP_201_CREATED,
)
async def book_calendar_slot(
    circle_id: str,
    payload: CalendarSlotBookRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> CalendarBookResultOut:
    return await CalendarService().book_calendar_slot(
        current_user, circle_id, payload, ip_address=request.client.host if request.client else None
    )


@router.get("/care-circles/{circle_id}/calendar.ics")
async def download_circle_calendar_ics(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> Response:
    filename, ics_text = await CalendarService().build_circle_ics_payload(current_user, circle_id)
    return Response(
        content=ics_text,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/appointments/{appointment_id}/ics")
async def download_appointment_ics(
    appointment_id: str,
    current_user: User = Depends(get_current_user),
) -> Response:
    filename, ics_text = await CalendarService().build_ics_payload(current_user, appointment_id)
    return Response(
        content=ics_text,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/clinician/availability", response_model=DoctorAvailabilityOut)
async def get_clinician_availability(
    clinician_id: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
) -> DoctorAvailabilityOut:
    return await CalendarService().get_availability(current_user, clinician_id=clinician_id)


@router.put("/clinician/availability", response_model=DoctorAvailabilityOut)
async def upsert_clinician_availability(
    payload: DoctorAvailabilityUpsertRequest,
    clinician_id: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
) -> DoctorAvailabilityOut:
    return await CalendarService().upsert_availability(
        current_user, payload, target_clinician_id=clinician_id
    )


@router.get("/clinician/schedule", response_model=list[ClinicianScheduleEntryOut])
async def get_clinician_daily_schedule(
    date: Optional[str] = Query(default=None, description="YYYY-MM-DD date"),
    current_user: User = Depends(get_current_user),
) -> list[ClinicianScheduleEntryOut]:
    return await CalendarService().get_clinician_daily_schedule(current_user, date_str=date)


@router.get("/clinician/calendar", response_model=list[ClinicianScheduleEntryOut])
async def get_clinician_upcoming_calendar(
    date: Optional[str] = Query(default=None, description="YYYY-MM-DD anchor date"),
    current_user: User = Depends(get_current_user),
) -> list[ClinicianScheduleEntryOut]:
    return await CalendarService().get_clinician_daily_schedule(
        current_user, date_str=date, include_upcoming=True
    )
