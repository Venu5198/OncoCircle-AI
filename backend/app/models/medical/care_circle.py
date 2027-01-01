"""CareCircle document linking a cancer patient with caregivers and oncology clinicians."""

from datetime import datetime
from typing import Literal, Optional

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import IndexModel

from backend.app.utils import utc_now


class CancerLocalization(BaseModel):
    """Standardized primary organ & subsite localization extracted from intake/reports."""

    target_organ: Optional[str] = Field(default=None, max_length=60)
    cancer_subsite: Optional[str] = Field(default=None, max_length=80)
    lesion_summary: Optional[str] = Field(default=None, max_length=240)
    baseline_cm: Optional[float] = Field(default=None, ge=0.1, le=50.0)
    current_cm: Optional[float] = Field(default=None, ge=0.1, le=50.0)
    source_report_title: Optional[str] = Field(default=None, max_length=160)
    updated_at: Optional[datetime] = None


class ConsentSettings(BaseModel):
    """Granular patient-controlled privacy toggles for Care Circle access."""

    caregiver_diagnosis: bool = False
    caregiver_reports: bool = False
    caregiver_symptoms: bool = True
    caregiver_meds: bool = True
    clinician_ai_briefs: bool = True
    hospital_admin_dropbox_only: bool = False


class CareCircle(Document):
    """Patient-centered oncology care circle."""

    patient_id: PydanticObjectId
    caregiver_ids: list[PydanticObjectId] = Field(default_factory=list)
    family_ids: list[PydanticObjectId] = Field(default_factory=list)
    clinician_ids: list[PydanticObjectId] = Field(default_factory=list)
    assigned_admin_ids: list[PydanticObjectId] = Field(default_factory=list)
    primary_conversation_id: Optional[PydanticObjectId] = None
    clinical_conversation_id: Optional[PydanticObjectId] = None
    family_conversation_id: Optional[PydanticObjectId] = None
    cancer_type: Optional[str] = Field(default=None, max_length=120)
    diagnosis_summary: Optional[str] = Field(default=None, max_length=300)
    cancer_localization: CancerLocalization = Field(default_factory=CancerLocalization)
    stage: Optional[str] = Field(default=None, max_length=60)
    allergies: list[str] = Field(default_factory=list)
    emergency_contact_name: Optional[str] = Field(default=None, max_length=80)
    emergency_contact_phone: Optional[str] = Field(default=None, max_length=40)
    height_cm: Optional[float] = Field(default=None, ge=50.0, le=260.0)
    age_years: Optional[int] = Field(default=None, ge=1, le=125)
    biological_sex: Optional[Literal["male", "female"]] = None
    status_broadcast: Optional[str] = Field(default=None, max_length=240)
    status_updated_at: Optional[datetime] = None
    share_for_peer_buddy: bool = True
    consent_settings: ConsentSettings = Field(default_factory=ConsentSettings)
    onboarding_dismissed: bool = False
    onboarding_completed_keys: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "care_circles"
        indexes = [
            IndexModel([("patient_id", pymongo.ASCENDING)], unique=True, name="idx_cc_patient_unique"),
            IndexModel([("caregiver_ids", pymongo.ASCENDING)], name="idx_cc_caregivers"),
            IndexModel([("clinician_ids", pymongo.ASCENDING)], name="idx_cc_clinicians"),
            IndexModel([("family_ids", pymongo.ASCENDING)], name="idx_cc_family"),
            IndexModel([("assigned_admin_ids", pymongo.ASCENDING)], name="idx_cc_assigned_admins"),
            IndexModel([("updated_at", pymongo.DESCENDING)], name="idx_cc_updated_at"),
            IndexModel([("share_for_peer_buddy", pymongo.ASCENDING)], name="idx_cc_peer_buddy"),
        ]
