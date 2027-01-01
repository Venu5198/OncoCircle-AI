"""Pydantic request and response schemas for Waves 1, 2, and 3 Clinician Workspace & Oncology Extensions."""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from backend.app.schemas.medical import CancerLocalizationOut, MedicalReportOut, MedicationOut, TriageAlertOut


class UrgencyRosterItemOut(BaseModel):
    care_circle_id: str
    patient_id: str
    patient_name: str
    patient_avatar: Optional[str] = None
    cancer_type: Optional[str] = None
    biological_sex: Optional[str] = None
    cancer_localization: Optional[CancerLocalizationOut] = None
    stage: Optional[str] = None
    urgency_tier: Literal["red", "amber", "green"] = "green"
    urgency_score: int = 0
    open_red_alerts: int = 0
    open_amber_alerts: int = 0
    handoff_alerts_count: int = 0
    pending_reports_count: int = 0
    open_orders_count: int = 0
    max_ctcae_grade: int = 0
    latest_temp_c: Optional[float] = None
    latest_pain_score: Optional[int] = None
    latest_spo2: Optional[int] = None
    latest_triage_level: Optional[Literal["green", "amber", "red"]] = None
    latest_checkin_at: Optional[datetime] = None
    active_regimen: Optional[str] = None
    cycle_day: Optional[int] = None
    cycle_length_days: Optional[int] = None
    in_nadir_window: bool = False
    clinical_conversation_id: Optional[str] = None


class PendingHeldReportOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    patient_name: str
    title: str
    category: str
    report_date: datetime
    created_at: datetime
    uploaded_by_role: Optional[str] = None
    hours_waiting: float = 0.0
    needs_parsing_review: bool = False
    has_urgent_alert: bool = False


class VitalsPointOut(BaseModel):
    recorded_at: datetime
    temperature_c: Optional[float] = None
    pain_score: int = 0
    nausea_score: int = 0
    fatigue_score: int = 0
    spo2: Optional[int] = None
    heart_rate: Optional[int] = None
    systolic_bp: Optional[int] = None
    diastolic_bp: Optional[int] = None
    weight_kg: Optional[float] = None
    urine_output_ml: Optional[int] = None
    hydration_ml: Optional[int] = None
    triage_level: Literal["green", "amber", "red"] = "green"


class ClinicalOrderCreateRequest(BaseModel):
    order_type: Literal["lab", "imaging", "medication", "consult", "hold_instruction"] = "lab"
    title: str = Field(..., min_length=2, max_length=180)
    instructions: Optional[str] = Field(default=None, max_length=1500)
    priority: Literal["routine", "urgent", "stat"] = "routine"
    sample_mode: Literal["hospital_lab", "home_collection", "not_applicable"] = "hospital_lab"
    collection_slot_at: Optional[datetime] = None
    collection_address: Optional[str] = Field(default=None, max_length=240)
    due_at: Optional[datetime] = None
    notify_clinical_room: bool = True


class ClinicalOrderUpdateRequest(BaseModel):
    status: Optional[Literal["ordered", "in_progress", "completed", "cancelled"]] = None
    tracking_stage: Optional[Literal["ordered", "scheduled", "sample_collected", "processing", "report_ready"]] = None
    sample_mode: Optional[Literal["hospital_lab", "home_collection", "not_applicable"]] = None
    collection_slot_at: Optional[datetime] = None
    collection_address: Optional[str] = Field(default=None, max_length=240)
    linked_report_id: Optional[str] = None
    instructions: Optional[str] = Field(default=None, max_length=1500)


class ClinicalOrderOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    ordered_by_id: str
    ordered_by_name: str
    order_type: Literal["lab", "imaging", "medication", "consult", "hold_instruction"]
    title: str
    instructions: Optional[str] = None
    priority: Literal["routine", "urgent", "stat"]
    status: Literal["ordered", "in_progress", "completed", "cancelled"]
    sample_mode: str = "hospital_lab"
    tracking_stage: str = "ordered"
    collection_slot_at: Optional[datetime] = None
    collection_address: Optional[str] = None
    linked_report_id: Optional[str] = None
    due_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class ClinicalNoteCreateRequest(BaseModel):
    subjective: str = Field(default="", max_length=4000)
    objective: str = Field(default="", max_length=4000)
    assessment: str = Field(default="", max_length=4000)
    plan: str = Field(default="", max_length=4000)


class ClinicalNoteUpdateRequest(BaseModel):
    subjective: Optional[str] = Field(default=None, max_length=4000)
    objective: Optional[str] = Field(default=None, max_length=4000)
    assessment: Optional[str] = Field(default=None, max_length=4000)
    plan: Optional[str] = Field(default=None, max_length=4000)


class ClinicalNoteOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    author_id: str
    author_name: str
    subjective: str
    objective: str
    assessment: str
    plan: str
    is_private: bool = True
    created_at: datetime
    updated_at: datetime


class LabFallbackWarningOut(BaseModel):
    biomarker: str
    current_value: float
    current_unit: str = ""
    current_report_title: str
    current_report_date: datetime
    bypassed_report_title: str
    bypassed_report_date: datetime
    bypassed_status: Literal["dismissed", "superseded"]
    message: str


class ClearanceAssessmentOut(BaseModel):
    cycle_id: str
    regimen_name: str
    cycle_number: int
    status: str
    clearance_status: str = "pending"
    advisory_status: Literal["Hold Recommended", "Review Needed", "Ready for Doctor Sign-Off"]
    advisory_reasons: list[str] = Field(default_factory=list)
    fallback_warnings: list[LabFallbackWarningOut] = Field(default_factory=list)
    anc_value: Optional[float] = None
    platelets_value: Optional[float] = None
    lab_max_age_hours: int = 72
    lab_dates: dict[str, datetime] = Field(default_factory=dict)
    recent_fever_48h: bool = False
    ctcae_grade_3_plus: list[str] = Field(default_factory=list)
    cleared_by_name: Optional[str] = None
    cleared_at: Optional[datetime] = None
    defer_reason: Optional[str] = None


class CycleDeferRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=400)
    shift_days: int = Field(default=7, ge=0, le=60)


class CycleClearRequest(BaseModel):
    note: Optional[str] = Field(default=None, max_length=400)


class AlertHandoffRequest(BaseModel):
    handoff_note: str = Field(..., min_length=2, max_length=600)
    pinned_for_oncologist: bool = True


class LabDeltaWarningOut(BaseModel):
    biomarker: str
    previous_value: float
    current_value: float
    unit: str = ""
    pct_change: float
    direction: Literal["up", "down"]
    message: str


class DeterministicCalcRequest(BaseModel):
    weight_kg: float = Field(..., gt=15.0, le=350.0)
    height_cm: float = Field(..., gt=50.0, le=260.0)
    age_years: int = Field(..., ge=1, le=125)
    biological_sex: Literal["male", "female"]
    serum_creatinine_mg_dl: float = Field(..., gt=0.1, le=25.0)
    save_biometrics: bool = True


class DeterministicCalcOut(BaseModel):
    bsa_m2: float
    crcl_ml_min: Optional[float] = None
    bsa_formula: str = "Mosteller: sqrt(height_cm * weight_kg / 3600)"
    crcl_formula: str = "Cockcroft-Gault: ((140 - age) * weight_kg / (72 * SCr)) * sex_factor"
    crcl_warning: Optional[str] = None
    units_locked: str = "kg / cm / years / mg/dL (deterministic math — non-LLM)"


class SoapDraftOut(BaseModel):
    subjective: str
    objective: str
    assessment: str
    plan: str
    verification_banner: str = "Clinician must verify before saving or copying to EHR."


class ClinicalPhotoCreateRequest(BaseModel):
    attachment_id: str
    body_site: str = Field(..., min_length=2, max_length=80)
    lesion_category: Literal["radiation_skin", "port_site", "oral_mucositis", "wound", "other"] = "wound"
    notes: Optional[str] = Field(default=None, max_length=500)
    captured_at: Optional[datetime] = None


class ClinicalPhotoOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    attachment_id: str
    download_url: str
    body_site: str
    lesion_category: str
    notes: Optional[str] = None
    captured_at: datetime
    uploaded_by_name: str


class ChemoDoseCreateRequest(BaseModel):
    drug_name: str = Field(..., min_length=2, max_length=80)
    actual_dose_mg_m2: float = Field(..., gt=0, le=5000)
    unit: Literal["mg/m2", "U"] = "mg/m2"
    cycle_number: int = Field(default=1, ge=1, le=99)
    administered_at: Optional[datetime] = None
    notes: Optional[str] = Field(default=None, max_length=400)


class ChemoDoseLogOut(BaseModel):
    id: str
    care_circle_id: str
    drug_name: str
    actual_dose_mg_m2: float
    unit: str
    cycle_number: int
    administered_at: datetime
    recorded_by_name: str
    notes: Optional[str] = None


class CumulativeDrugSummaryOut(BaseModel):
    drug_name: str
    unit: str
    total_administered: float
    caution_ceiling: Optional[float] = None
    max_ceiling: Optional[float] = None
    pct_of_max: Optional[float] = None
    status: Literal["ok", "caution", "ceiling_reached", "unknown_drug"] = "unknown_drug"
    canonical_drug: Optional[str] = None
    warning: Optional[str] = None
    matched_aliases: list[str] = Field(default_factory=list)


class SurveillanceCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=160)
    modality: Literal["scan", "blood_draw", "exam", "mammogram", "colonoscopy"] = "scan"
    interval_months: int = Field(default=6, ge=1, le=60)
    marker_name: Optional[str] = Field(default=None, max_length=40)
    due_at: datetime
    notes: Optional[str] = Field(default=None, max_length=500)


class SurveillanceUpdateRequest(BaseModel):
    status: Literal["upcoming", "due", "overdue", "completed"]
    notes: Optional[str] = Field(default=None, max_length=500)


class SurveillanceItemOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    title: str
    modality: str
    interval_months: int
    marker_name: Optional[str] = None
    due_at: datetime
    last_completed_at: Optional[datetime] = None
    status: str
    notes: Optional[str] = None
    created_at: datetime


class PainPinCreateRequest(BaseModel):
    mesh_zone: str = Field(..., min_length=2, max_length=60)
    mesh_label: Optional[str] = Field(default=None, max_length=100)
    coordinates: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0, "z": 0.0})
    severity: int = Field(..., ge=1, le=10)
    sensation: Literal["sharp", "dull_ache", "burning", "tingling_numb", "swelling_hot"] = "dull_ache"
    duration: Literal["just_started", "few_days", "getting_worse"] = "just_started"
    notes: Optional[str] = Field(default=None, max_length=400)


class PainPinRemovalRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class PainPinOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    mesh_zone: str
    mesh_label: str
    coordinates: dict[str, float]
    severity: int
    sensation: str
    duration: str
    notes: Optional[str] = None
    cycle_number: Optional[int] = None
    cycle_day: Optional[int] = None
    ctcae_grade: int
    triage_level: Literal["green", "amber", "red"]
    red_flag_reason: Optional[str] = None
    patient_summary: str
    clinician_clinical_note: str
    removal_requested_at: Optional[datetime] = None
    removal_request_reason: Optional[str] = None
    disclaimer: str = "Localization support only — not an independent medical diagnosis."
    created_at: datetime


class ClinicianPatientDetailOut(BaseModel):
    roster_item: UrgencyRosterItemOut
    vitals_series: list[VitalsPointOut]
    open_alerts: list[TriageAlertOut]
    recent_reports: list[MedicalReportOut]
    active_meds: list[MedicationOut]
    orders: list[ClinicalOrderOut]
    notes: list[ClinicalNoteOut]
    er_allergies: list[str]
    clearance: Optional[ClearanceAssessmentOut] = None
    lab_deltas: list[LabDeltaWarningOut] = Field(default_factory=list)
    ctcae_summary: dict[str, int] = Field(default_factory=dict)
    body_map_latest: list[dict[str, Any]] = Field(default_factory=list)
    pain_pins: list[PainPinOut] = Field(default_factory=list)
    photos: list[ClinicalPhotoOut] = Field(default_factory=list)
    cumulative_doses: list[CumulativeDrugSummaryOut] = Field(default_factory=list)
    dose_logs: list[ChemoDoseLogOut] = Field(default_factory=list)
    surveillance: list[SurveillanceItemOut] = Field(default_factory=list)
    biometrics: dict[str, Any] = Field(default_factory=dict)
