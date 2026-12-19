"""Clinician clinic schedule & slot availability MongoDB document model."""

from datetime import datetime
from typing import Literal

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from backend.app.utils import utc_now


class DoctorAvailability(Document):
    """Recurring clinic hours, slot duration, and blocked dates for an oncologist."""

    clinician_id: PydanticObjectId
    clinician_name: str = Field(..., min_length=1, max_length=100)
    specialty: str = Field(default="Medical Oncology", max_length=100)
    location: str = Field(default="Oncology OPD & Daycare Wing", max_length=140)
    weekdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])  # 0=Mon .. 6=Sun
    start_hour: int = Field(default=9, ge=6, le=20)
    end_hour: int = Field(default=17, ge=7, le=22)
    slot_minutes: int = Field(default=30, ge=15, le=120)
    consultation_modes: list[Literal["in_person", "telehealth"]] = Field(
        default_factory=lambda: ["in_person", "telehealth"]
    )
    blocked_dates: list[str] = Field(default_factory=list)  # YYYY-MM-DD
    updated_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "doctor_availability"
        indexes = [
            IndexModel([("clinician_id", pymongo.ASCENDING)], unique=True, name="idx_doc_avail_unique_clinician"),
        ]
