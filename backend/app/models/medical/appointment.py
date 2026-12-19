"""Oncology appointment and infusion calendar MongoDB document model."""

from datetime import datetime
from typing import Literal, Optional

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from backend.app.utils import utc_now


class CareAppointment(Document):
    """Scheduled clinic visit, chemo infusion, scan, or lab draw for a CareCircle."""

    care_circle_id: PydanticObjectId
    patient_id: PydanticObjectId
    created_by_id: PydanticObjectId
    clinician_id: Optional[PydanticObjectId] = None
    title: str = Field(..., min_length=1, max_length=140)
    appointment_type: Literal[
        "chemo_infusion",
        "oncologist_visit",
        "lab_draw",
        "imaging_scan",
        "radiation",
        "other",
    ] = "oncologist_visit"
    scheduled_at: datetime
    slot_duration_min: int = Field(default=30, ge=10, le=360)
    consultation_mode: Literal["in_person", "telehealth"] = "in_person"
    cycle_number: Optional[int] = Field(default=None, ge=1, le=99)
    location: Optional[str] = Field(default=None, max_length=140)
    doctor_name: Optional[str] = Field(default=None, max_length=100)
    prep_notes: Optional[str] = Field(default=None, max_length=500)
    status: Literal["requested", "scheduled", "rescheduled", "completed", "cancelled"] = "scheduled"
    requested_slot_at: Optional[datetime] = None
    reschedule_reason: Optional[str] = Field(default=None, max_length=300)
    queue_token: Optional[str] = Field(default=None, max_length=24)
    queue_stage: Literal["none", "checked_in", "vitals_done", "with_doctor", "in_chair", "completed"] = "none"
    chair_or_room: Optional[str] = Field(default=None, max_length=60)
    estimated_wait_min: Optional[int] = Field(default=None, ge=0, le=600)
    created_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "care_appointments"
        indexes = [
            IndexModel([("care_circle_id", pymongo.ASCENDING), ("scheduled_at", pymongo.ASCENDING)], name="idx_appt_circle_date"),
            IndexModel([("scheduled_at", pymongo.ASCENDING)], name="idx_appt_scheduled_at"),
            IndexModel([("queue_token", pymongo.ASCENDING), ("scheduled_at", pymongo.ASCENDING)], name="idx_appt_queue_token"),
        ]
