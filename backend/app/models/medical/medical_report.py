"""Categorized medical lab, imaging, and pathology report document."""

from datetime import datetime
from typing import Literal, Optional

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import IndexModel

from backend.app.models.medical.care_circle import CancerLocalization
from backend.app.utils import utc_now


class BiomarkerItem(BaseModel):
    """Structured biomarker extracted from a clinical lab report."""

    name: str
    value: float
    unit: str = ""
    ref_range: str = ""
    flag: Literal["normal", "low", "high", "critical", "needs_review"] = "normal"
    raw_text: Optional[str] = None
    raw_unit: Optional[str] = None
    converted_from_unit: Optional[str] = None
    needs_review: bool = False


class SuggestedMedicationItem(BaseModel):
    """Medication schedule extracted from a prescription or discharge report awaiting confirmation."""

    name: str
    dosage: str = "As directed"
    frequency_code: str = "OD"
    schedule_times: list[str] = Field(default_factory=lambda: ["08:00"])
    instructions: Optional[str] = None


class MedicalReport(Document):
    """Uploaded clinical report with extracted biomarkers and plain-language AI summary."""

    care_circle_id: PydanticObjectId
    patient_id: PydanticObjectId
    uploaded_by_id: PydanticObjectId
    title: str = Field(..., min_length=1, max_length=160)
    category: Literal["cbc", "cmp", "pathology", "imaging", "discharge", "prescription", "other"] = "cbc"
    report_date: datetime = Field(default_factory=utc_now)
    original_filename: str = Field(..., max_length=255)
    stored_filename: str = Field(..., max_length=255)
    mime_type: str = Field(..., max_length=120)
    size: int = Field(..., ge=0)
    storage_path: str = Field(..., max_length=500)
    extracted_text: str = ""
    biomarkers: list[BiomarkerItem] = Field(default_factory=list)
    ai_plain_summary: Optional[str] = None
    doctor_questions: list[str] = Field(default_factory=list)
    cancer_localization: Optional[CancerLocalization] = None
    auto_filled_fields: dict[str, str] = Field(default_factory=dict)
    suggested_medications: list[SuggestedMedicationItem] = Field(default_factory=list)
    suggested_discharge: Optional[dict[str, str]] = None
    auto_actions: list[str] = Field(default_factory=list)
    reviewed_by_id: Optional[PydanticObjectId] = None
    reviewed_by_name: Optional[str] = Field(default=None, max_length=100)
    reviewed_at: Optional[datetime] = None
    verified_by_id: Optional[PydanticObjectId] = None
    verified_by_name: Optional[str] = Field(default=None, max_length=100)
    verified_at: Optional[datetime] = None
    verification_note: Optional[str] = Field(default=None, max_length=1000)
    clinician_note: Optional[str] = Field(default=None, max_length=1000)
    hold_for_clinician_review: bool = True
    uploaded_by_role: Optional[str] = Field(default=None, max_length=40)
    released_to_patient_at: Optional[datetime] = None
    released_by_name: Optional[str] = Field(default=None, max_length=100)
    release_what_we_found: Optional[str] = Field(default=None, max_length=1500)
    release_what_it_means: Optional[str] = Field(default=None, max_length=1500)
    release_what_happens_next: Optional[str] = Field(default=None, max_length=1500)
    release_when_to_call: Optional[str] = Field(default=None, max_length=1500)
    needs_parsing_review: bool = False
    parsing_review_note: Optional[str] = Field(default=None, max_length=1000)
    record_status: Literal["active", "dismissed", "superseded"] = "active"
    dismissed_by_id: Optional[PydanticObjectId] = None
    dismissed_by_name: Optional[str] = Field(default=None, max_length=100)
    dismissed_at: Optional[datetime] = None
    dismiss_reason: Optional[str] = Field(default=None, max_length=1000)
    supersedes_report_id: Optional[PydanticObjectId] = None
    superseded_by_report_id: Optional[PydanticObjectId] = None
    corrected_by_id: Optional[PydanticObjectId] = None
    corrected_by_name: Optional[str] = Field(default=None, max_length=100)
    corrected_at: Optional[datetime] = None
    correction_reason: Optional[str] = Field(default=None, max_length=1000)
    patient_withdrawn_at: Optional[datetime] = None
    patient_withdrawal_reason: Optional[str] = Field(default=None, max_length=500)
    disclaimer: str = (
        "Informational support only — not a medical diagnosis. Always review lab results and treatment changes with your oncology team."
    )
    created_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "medical_reports"
        indexes = [
            IndexModel(
                [("care_circle_id", pymongo.ASCENDING), ("report_date", pymongo.DESCENDING)],
                name="idx_reports_circle_date",
            ),
            IndexModel(
                [("care_circle_id", pymongo.ASCENDING), ("category", pymongo.ASCENDING)],
                name="idx_reports_category",
            ),
            IndexModel(
                [("care_circle_id", pymongo.ASCENDING), ("reviewed_at", pymongo.ASCENDING)],
                name="idx_reports_circle_reviewed",
            ),
            IndexModel(
                [("reviewed_at", pymongo.ASCENDING), ("report_date", pymongo.DESCENDING)],
                name="idx_reports_reviewed_date",
            ),
        ]
