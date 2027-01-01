"""Clinician-only private SOAP notes and clinical care orders for Wave 1 Clinician Workspace."""

from datetime import datetime
from typing import Literal, Optional

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from backend.app.utils import utc_now


class ClinicalNote(Document):
    """Clinician-private SOAP clinical encounter note (hidden from patients and caregivers)."""

    care_circle_id: PydanticObjectId
    patient_id: PydanticObjectId
    author_id: PydanticObjectId
    subjective: str = Field(default="", max_length=4000)
    objective: str = Field(default="", max_length=4000)
    assessment: str = Field(default="", max_length=4000)
    plan: str = Field(default="", max_length=4000)
    is_private: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "clinical_notes"
        indexes = [
            IndexModel([("care_circle_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="idx_clin_notes_circle_created"),
            IndexModel([("author_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="idx_clin_notes_author_created"),
        ]


class ClinicalOrder(Document):
    """Oncology clinical action order (lab, imaging, medication adjust, consult, or hold instruction)."""

    care_circle_id: PydanticObjectId
    patient_id: PydanticObjectId
    ordered_by_id: PydanticObjectId
    order_type: Literal["lab", "imaging", "medication", "consult", "hold_instruction"] = "lab"
    title: str = Field(..., min_length=2, max_length=180)
    instructions: Optional[str] = Field(default=None, max_length=1500)
    priority: Literal["routine", "urgent", "stat"] = "routine"
    status: Literal["ordered", "in_progress", "completed", "cancelled"] = "ordered"
    sample_mode: Literal["hospital_lab", "home_collection", "not_applicable"] = "hospital_lab"
    tracking_stage: Literal["ordered", "scheduled", "sample_collected", "processing", "report_ready"] = "ordered"
    collection_slot_at: Optional[datetime] = None
    collection_address: Optional[str] = Field(default=None, max_length=240)
    linked_report_id: Optional[PydanticObjectId] = None
    due_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "clinical_orders"
        indexes = [
            IndexModel([("care_circle_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="idx_clin_orders_circle_status"),
            IndexModel([("care_circle_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="idx_clin_orders_circle_created"),
            IndexModel([("care_circle_id", pymongo.ASCENDING), ("order_type", pymongo.ASCENDING), ("tracking_stage", pymongo.ASCENDING)], name="idx_clin_orders_circle_type_stage"),
        ]


class ClinicalPhoto(Document):
    """Body-site tagged attachment photo for longitudinal wound/skin comparison."""

    care_circle_id: PydanticObjectId
    patient_id: PydanticObjectId
    uploaded_by_id: PydanticObjectId
    attachment_id: PydanticObjectId
    body_site: str = Field(..., min_length=1, max_length=80)
    lesion_category: Literal["radiation_skin", "port_site", "oral_mucositis", "wound", "other"] = "wound"
    notes: Optional[str] = Field(default=None, max_length=500)
    captured_at: datetime = Field(default_factory=utc_now)
    created_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "clinical_photos"
        indexes = [
            IndexModel(
                [("care_circle_id", pymongo.ASCENDING), ("lesion_category", pymongo.ASCENDING), ("captured_at", pymongo.DESCENDING)],
                name="idx_clin_photos_circle_cat_date",
            ),
        ]


class ChemoDoseLog(Document):
    """Clinician-verified administered chemotherapy dose in mg/m^2 or Units for lifetime ceiling tracking."""

    care_circle_id: PydanticObjectId
    patient_id: PydanticObjectId
    recorded_by_id: PydanticObjectId
    drug_name: str = Field(..., min_length=2, max_length=80)
    actual_dose_mg_m2: float = Field(..., gt=0, le=5000)
    unit: Literal["mg/m2", "U"] = "mg/m2"
    cycle_number: int = Field(default=1, ge=1, le=99)
    administered_at: datetime = Field(default_factory=utc_now)
    notes: Optional[str] = Field(default=None, max_length=400)
    created_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "chemo_dose_logs"
        indexes = [
            IndexModel(
                [("care_circle_id", pymongo.ASCENDING), ("drug_name", pymongo.ASCENDING), ("administered_at", pymongo.DESCENDING)],
                name="idx_chemo_doses_circle_drug",
            ),
        ]


class SurveillanceItem(Document):
    """Post-treatment survivorship & follow-up scan/tumor-marker schedule."""

    care_circle_id: PydanticObjectId
    patient_id: PydanticObjectId
    created_by_id: PydanticObjectId
    title: str = Field(..., min_length=2, max_length=160)
    modality: Literal["scan", "blood_draw", "exam", "mammogram", "colonoscopy"] = "scan"
    interval_months: int = Field(default=6, ge=1, le=60)
    marker_name: Optional[str] = Field(default=None, max_length=40)
    due_at: datetime = Field(default_factory=utc_now)
    last_completed_at: Optional[datetime] = None
    status: Literal["upcoming", "due", "overdue", "completed"] = "upcoming"
    notified_overdue_at: Optional[datetime] = None
    notes: Optional[str] = Field(default=None, max_length=500)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "surveillance_schedules"
        indexes = [
            IndexModel(
                [("care_circle_id", pymongo.ASCENDING), ("due_at", pymongo.ASCENDING)],
                name="idx_surv_circle_due",
            ),
            IndexModel(
                [("status", pymongo.ASCENDING), ("due_at", pymongo.ASCENDING), ("notified_overdue_at", pymongo.ASCENDING)],
                name="idx_surv_status_due_notified",
            ),
        ]


class PainPin(Document):
    """3D anatomical pain/symptom pin with dual patient + clinician localization summaries."""

    care_circle_id: PydanticObjectId
    patient_id: PydanticObjectId
    created_by_id: PydanticObjectId
    mesh_zone: str = Field(..., min_length=2, max_length=60)
    mesh_label: str = Field(..., min_length=2, max_length=100)
    coordinates: dict[str, float] = Field(default_factory=dict)  # {x, y, z}
    severity: int = Field(..., ge=1, le=10)
    sensation: Literal["sharp", "dull_ache", "burning", "tingling_numb", "swelling_hot"] = "dull_ache"
    duration: Literal["just_started", "few_days", "getting_worse"] = "just_started"
    notes: Optional[str] = Field(default=None, max_length=400)
    cycle_number: Optional[int] = None
    cycle_day: Optional[int] = None
    ctcae_grade: int = Field(default=1, ge=1, le=4)
    triage_level: Literal["green", "amber", "red"] = "green"
    red_flag_reason: Optional[str] = Field(default=None, max_length=300)
    patient_summary: str = Field(..., max_length=1500)
    clinician_clinical_note: str = Field(..., max_length=1500)
    removal_requested_at: Optional[datetime] = None
    removal_requested_by_id: Optional[PydanticObjectId] = None
    removal_request_reason: Optional[str] = Field(default=None, max_length=500)
    created_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "pain_pins"
        indexes = [
            IndexModel([("care_circle_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="idx_pins_circle_created"),
            IndexModel([("care_circle_id", pymongo.ASCENDING), ("cycle_number", pymongo.ASCENDING)], name="idx_pins_circle_cycle"),
        ]
