"""Pydantic schemas for Hospital Management (hospital_admin) onboarding and document intake."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from backend.app.schemas.auth import UserSummary
from backend.app.schemas.medical import CancerLocalizationOut


class AdminPatientCreateRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    display_name: str = Field(..., min_length=1, max_length=64)
    cancer_type: Optional[str] = Field(default=None, max_length=120)
    biological_sex: Optional[Literal["male", "female"]] = None
    stage: Optional[str] = Field(default=None, max_length=60)
    diagnosis_summary: Optional[str] = Field(default=None, max_length=300)
    allergies: list[str] = Field(default_factory=list)
    emergency_contact_name: Optional[str] = Field(default=None, max_length=80)
    emergency_contact_phone: Optional[str] = Field(default=None, max_length=40)
    regimen_name: Optional[str] = Field(default=None, max_length=120)
    cycle_number: int = Field(default=1, ge=1, le=99)
    total_cycles: int = Field(default=6, ge=1, le=99)
    cycle_start_date: Optional[datetime] = None
    clinician_id: Optional[str] = None
    caregiver_id: Optional[str] = None
    family_id: Optional[str] = None

    @field_validator("username")
    @classmethod
    def clean_username(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not cleaned or not all(ch.isalnum() or ch in "._-" for ch in cleaned):
            raise ValueError("Username may only contain letters, numbers, '.', '_', and '-'")
        return cleaned


class AdminPatientPatchRequest(BaseModel):
    cancer_type: Optional[str] = Field(default=None, max_length=120)
    biological_sex: Optional[Literal["male", "female"]] = None
    stage: Optional[str] = Field(default=None, max_length=60)
    diagnosis_summary: Optional[str] = Field(default=None, max_length=300)
    allergies: Optional[list[str]] = None
    emergency_contact_name: Optional[str] = Field(default=None, max_length=80)
    emergency_contact_phone: Optional[str] = Field(default=None, max_length=40)
    regimen_name: Optional[str] = Field(default=None, max_length=120)
    cycle_number: Optional[int] = Field(default=None, ge=1, le=99)
    total_cycles: Optional[int] = Field(default=None, ge=1, le=99)
    cycle_start_date: Optional[datetime] = None
    starter_medication_name: Optional[str] = Field(default=None, max_length=120)
    starter_medication_dosage: Optional[str] = Field(default=None, max_length=80)
    starter_medication_times: list[str] = Field(default_factory=lambda: ["08:00"])


class AdminMemberLinkRequest(BaseModel):
    user_id: str
    circle_role: Literal["clinician", "caregiver", "family"]


class AdminClaimOut(BaseModel):
    patient_id: str
    care_circle_id: str
    username: str
    display_name: str
    claim_code: str
    expires_at: datetime


class AdminPatientRowOut(BaseModel):
    care_circle_id: str
    patient_id: str
    username: str
    display_name: str
    avatar: Optional[str] = None
    cancer_type: Optional[str] = None
    biological_sex: Optional[str] = None
    cancer_localization: Optional[CancerLocalizationOut] = None
    stage: Optional[str] = None
    active_regimen: Optional[str] = None
    cycle_day: Optional[int] = None
    is_claimed: bool = True
    dropbox_only: bool = False
    report_count: int = 0
    unreviewed_reports: int = 0
    clinicians: list[UserSummary] = Field(default_factory=list)
    caregivers: list[UserSummary] = Field(default_factory=list)
    family_members: list[UserSummary] = Field(default_factory=list)
    created_at: datetime


class AdminStaffDirectoryOut(BaseModel):
    clinicians: list[UserSummary] = Field(default_factory=list)
    caregivers: list[UserSummary] = Field(default_factory=list)
    family_members: list[UserSummary] = Field(default_factory=list)


class AdminOverviewOut(BaseModel):
    total_patients: int
    claimed_patients: int
    pending_claim_patients: int
    total_reports: int
    unreviewed_reports: int
    patients: list[AdminPatientRowOut] = Field(default_factory=list)
    directory: AdminStaffDirectoryOut


class StaffInvitationCreateRequest(BaseModel):
    role: Literal["clinician", "hospital_admin"]
    ttl_hours: int = Field(default=48, ge=1, le=168)
    intended_username: Optional[str] = Field(default=None, max_length=32)
    note: Optional[str] = Field(default=None, max_length=160)


class StaffInvitationOut(BaseModel):
    id: str
    role: str
    intended_username: Optional[str] = None
    note: Optional[str] = None
    expires_at: datetime
    used_at: Optional[datetime] = None
    used_by_user_id: Optional[str] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime


class StaffInvitationCreatedOut(StaffInvitationOut):
    invite_code: str


class ClinicianVerifyRegRequest(BaseModel):
    medical_reg_number: str = Field(..., min_length=3, max_length=60)
