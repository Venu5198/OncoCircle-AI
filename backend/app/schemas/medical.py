"""Pydantic request and response schemas for OncoCircle AI oncology workflows."""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from backend.app.schemas.auth import UserSummary


class ConsentSettingsSchema(BaseModel):
    caregiver_diagnosis: bool = False
    caregiver_reports: bool = False
    caregiver_symptoms: bool = True
    caregiver_meds: bool = True
    clinician_ai_briefs: bool = True
    hospital_admin_dropbox_only: bool = False


class CareCircleCreateRequest(BaseModel):
    patient_id: Optional[str] = None
    cancer_type: Optional[str] = Field(default=None, max_length=120)
    diagnosis_summary: Optional[str] = Field(default=None, max_length=300)
    stage: Optional[str] = Field(default=None, max_length=60)
    allergies: list[str] = Field(default_factory=list)
    emergency_contact_name: Optional[str] = Field(default=None, max_length=80)
    emergency_contact_phone: Optional[str] = Field(default=None, max_length=40)
    height_cm: Optional[float] = Field(default=None, ge=50.0, le=260.0)
    age_years: Optional[int] = Field(default=None, ge=1, le=125)
    biological_sex: Optional[Literal["male", "female"]] = None


class CareCircleUpdateRequest(BaseModel):
    cancer_type: Optional[str] = Field(default=None, max_length=120)
    diagnosis_summary: Optional[str] = Field(default=None, max_length=300)
    stage: Optional[str] = Field(default=None, max_length=60)
    allergies: Optional[list[str]] = None
    emergency_contact_name: Optional[str] = Field(default=None, max_length=80)
    emergency_contact_phone: Optional[str] = Field(default=None, max_length=40)
    height_cm: Optional[float] = Field(default=None, ge=50.0, le=260.0)
    age_years: Optional[int] = Field(default=None, ge=1, le=125)
    biological_sex: Optional[Literal["male", "female"]] = None


class CareCircleMemberRequest(BaseModel):
    user_id: str
    circle_role: Literal["caregiver", "clinician", "family"]


class ConsentUpdateRequest(BaseModel):
    caregiver_diagnosis: Optional[bool] = None
    caregiver_reports: Optional[bool] = None
    caregiver_symptoms: Optional[bool] = None
    caregiver_meds: Optional[bool] = None
    clinician_ai_briefs: Optional[bool] = None
    hospital_admin_dropbox_only: Optional[bool] = None


class OnboardingUpdateRequest(BaseModel):
    onboarding_dismissed: Optional[bool] = None
    onboarding_completed_keys: Optional[list[str]] = None


class CancerLocalizationOut(BaseModel):
    target_organ: Optional[str] = None
    cancer_subsite: Optional[str] = None
    lesion_summary: Optional[str] = None
    baseline_cm: Optional[float] = None
    current_cm: Optional[float] = None
    source_report_title: Optional[str] = None
    updated_at: Optional[datetime] = None


class CareCircleOut(BaseModel):
    id: str
    patient_id: str
    patient: Optional[UserSummary] = None
    caregivers: list[UserSummary] = Field(default_factory=list)
    family_members: list[UserSummary] = Field(default_factory=list)
    clinicians: list[UserSummary] = Field(default_factory=list)
    primary_conversation_id: Optional[str] = None
    clinical_conversation_id: Optional[str] = None
    family_conversation_id: Optional[str] = None
    cancer_type: Optional[str] = None
    diagnosis_summary: Optional[str] = None
    cancer_localization: Optional[CancerLocalizationOut] = None
    stage: Optional[str] = None
    allergies: list[str] = Field(default_factory=list)
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None
    height_cm: Optional[float] = None
    age_years: Optional[int] = None
    biological_sex: Optional[str] = None
    status_broadcast: Optional[str] = None
    status_updated_at: Optional[datetime] = None
    share_for_peer_buddy: bool = True
    consent_settings: ConsentSettingsSchema
    onboarding_dismissed: bool = False
    onboarding_completed_keys: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class PhiAuditLogOut(BaseModel):
    id: str
    actor_id: str
    actor_name: str
    actor_role: str
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    reason: Optional[str] = None
    details: Optional[dict] = None
    ip_address: Optional[str] = None
    created_at: datetime


class BodyMapEntrySchema(BaseModel):
    region_code: str = Field(..., min_length=1, max_length=40)
    region_label: str = Field(..., min_length=1, max_length=80)
    symptom_type: Literal["pain", "neuropathy", "rash", "swelling"] = "pain"
    severity: int = Field(default=5, ge=1, le=10)


class SymptomLogCreateRequest(BaseModel):
    care_circle_id: str
    temperature_c: Optional[float] = Field(default=None, ge=33.0, le=43.0)
    spo2: Optional[int] = Field(default=None, ge=50, le=100)
    heart_rate: Optional[int] = Field(default=None, ge=30, le=240)
    systolic_bp: Optional[int] = Field(default=None, ge=50, le=260)
    diastolic_bp: Optional[int] = Field(default=None, ge=30, le=160)
    weight_kg: Optional[float] = Field(default=None, ge=15.0, le=300.0)
    urine_output_ml: Optional[int] = Field(default=None, ge=0, le=10000)
    distress_score: Optional[int] = Field(default=None, ge=0, le=10)
    distress_factors: list[str] = Field(default_factory=list)
    pain_score: int = Field(default=0, ge=0, le=10)
    nausea_score: int = Field(default=0, ge=0, le=10)
    fatigue_score: int = Field(default=0, ge=0, le=10)
    neuropathy_score: int = Field(default=0, ge=0, le=10)
    appetite_score: int = Field(default=5, ge=0, le=10)
    mood_score: int = Field(default=5, ge=0, le=10)
    distress_score: Optional[int] = Field(default=None, ge=0, le=10)
    distress_factors: list[str] = Field(default_factory=list)
    hydration_ml: Optional[int] = Field(default=None, ge=0, le=10000)
    red_flags: list[str] = Field(default_factory=list)
    stools_per_day: Optional[int] = Field(default=None, ge=0, le=40)
    oral_intake: Optional[Literal["normal", "reduced", "liquids_only", "unable"]] = None
    adl_impact: Optional[Literal["none", "mild_iadl", "self_care_limited", "urgent"]] = None
    body_map_entries: list[BodyMapEntrySchema] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None, max_length=2000)
    voice_attachment_id: Optional[str] = None


class SymptomLogOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    logged_by_id: str
    logged_by_name: str
    recorded_at: datetime
    temperature_c: Optional[float] = None
    spo2: Optional[int] = None
    heart_rate: Optional[int] = None
    systolic_bp: Optional[int] = None
    diastolic_bp: Optional[int] = None
    weight_kg: Optional[float] = None
    urine_output_ml: Optional[int] = None
    pain_score: int
    nausea_score: int
    fatigue_score: int
    neuropathy_score: int
    appetite_score: int
    mood_score: int
    distress_score: Optional[int] = None
    distress_factors: list[str] = Field(default_factory=list)
    hydration_ml: Optional[int] = None
    red_flags: list[str]
    stools_per_day: Optional[int] = None
    oral_intake: Optional[str] = None
    adl_impact: Optional[str] = None
    body_map_entries: list[BodyMapEntrySchema] = Field(default_factory=list)
    ctcae_grades: dict[str, int] = Field(default_factory=dict)
    notes: Optional[str] = None
    triage_level: Literal["green", "amber", "red"]
    triage_reasons: list[str]
    urgent_guidance: Optional[str] = None


class TriageAlertOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    patient_name: str
    triggered_by_id: str
    source_type: Literal["symptom", "sos", "missed_med"]
    severity: Literal["red", "amber"]
    title: str
    details: Optional[str] = None
    snapshot: dict[str, Any] = Field(default_factory=dict)
    status: Literal["open", "acknowledged", "resolved"]
    acknowledged_by: Optional[str] = None
    acknowledged_at: Optional[datetime] = None
    resolved_by: Optional[str] = None
    resolved_by_name: Optional[str] = None
    resolved_at: Optional[datetime] = None
    resolution_note: Optional[str] = None
    pinned_for_oncologist: bool = False
    handoff_note: Optional[str] = None
    handoff_by_name: Optional[str] = None
    handoff_at: Optional[datetime] = None
    created_at: datetime


class SosTriggerRequest(BaseModel):
    care_circle_id: str
    reason: str = Field(default="Urgent oncology help requested", min_length=2, max_length=300)
    tags: list[str] = Field(default_factory=list)


class AlertResolveRequest(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)


class TreatmentCycleCreateRequest(BaseModel):
    modality: Literal["chemotherapy", "radiation", "immunotherapy", "targeted", "surgery", "followup"] = "chemotherapy"
    regimen_name: str = Field(..., min_length=1, max_length=120)
    cycle_number: int = Field(default=1, ge=1, le=99)
    total_cycles: int = Field(default=6, ge=1, le=99)
    start_date: Optional[datetime] = None
    cycle_length_days: int = Field(default=21, ge=1, le=180)
    next_infusion_at: Optional[datetime] = None
    location: Optional[str] = Field(default=None, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=1000)


class TreatmentCycleUpdateRequest(BaseModel):
    cycle_number: Optional[int] = Field(default=None, ge=1, le=99)
    total_cycles: Optional[int] = Field(default=None, ge=1, le=99)
    next_infusion_at: Optional[datetime] = None
    location: Optional[str] = Field(default=None, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=1000)
    status: Optional[Literal["active", "completed", "paused"]] = None


class TreatmentCycleOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    modality: str
    regimen_name: str
    cycle_number: int
    total_cycles: int
    cycle_day: int
    cycle_length_days: int
    start_date: datetime
    next_infusion_at: Optional[datetime] = None
    location: Optional[str] = None
    notes: Optional[str] = None
    status: str
    clearance_status: Optional[str] = "pending"
    cleared_by_name: Optional[str] = None
    cleared_at: Optional[datetime] = None
    defer_reason: Optional[str] = None


class MedicationCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    dosage: str = Field(..., min_length=1, max_length=80)
    schedule_times: list[str] = Field(default_factory=lambda: ["08:00"])
    frequency_type: Literal["daily", "cycle_days", "prn"] = "daily"
    instructions: Optional[str] = Field(default=None, max_length=300)
    is_critical: bool = False


class MedicationLogCreateRequest(BaseModel):
    status: Literal["taken", "skipped", "snoozed"] = "taken"
    slot_key: Optional[str] = Field(default=None, max_length=32)
    skip_reason: Optional[str] = Field(default=None, max_length=300)


class MedicationLogOut(BaseModel):
    id: str
    medication_id: str
    medication_name: str
    slot_key: Optional[str] = None
    status: str
    acted_at: datetime
    skip_reason: Optional[str] = None


class MedicationOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    name: str
    dosage: str
    schedule_times: list[str]
    frequency_type: str
    instructions: Optional[str] = None
    is_critical: bool
    active: bool
    taken_today: bool = False
    today_logs: list[MedicationLogOut] = Field(default_factory=list)


class BiomarkerOut(BaseModel):
    name: str
    value: float
    unit: str = ""
    ref_range: str = ""
    flag: str = "normal"
    ctcae_grade: Optional[int] = None
    raw_text: Optional[str] = None
    raw_unit: Optional[str] = None
    converted_from_unit: Optional[str] = None
    needs_review: bool = False


class SuggestedMedicationOut(BaseModel):
    name: str
    dosage: str = "As directed"
    frequency_code: str = "OD"
    schedule_times: list[str] = Field(default_factory=lambda: ["08:00"])
    instructions: Optional[str] = None


class DocumentPreviewOut(BaseModel):
    suggested_title: str
    suggested_category: str
    cancer_type: Optional[str] = None
    stage: Optional[str] = None
    diagnosis_summary: Optional[str] = None
    regimen_name: Optional[str] = None
    allergies: list[str] = Field(default_factory=list)
    biomarkers: list[BiomarkerOut] = Field(default_factory=list)
    cancer_localization: Optional[CancerLocalizationOut] = None
    suggested_medications: list[SuggestedMedicationOut] = Field(default_factory=list)
    extracted_chars: int = 0


class MedicalReportOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    uploaded_by_id: str = ""
    title: str
    category: str
    report_date: datetime
    original_filename: str
    mime_type: str
    size: int
    extracted_text_preview: str = ""
    biomarkers: list[BiomarkerOut] = Field(default_factory=list)
    ai_plain_summary: Optional[str] = None
    doctor_questions: list[str] = Field(default_factory=list)
    cancer_localization: Optional[CancerLocalizationOut] = None
    auto_filled_fields: dict[str, str] = Field(default_factory=dict)
    suggested_medications: list[SuggestedMedicationOut] = Field(default_factory=list)
    suggested_discharge: Optional[dict[str, str]] = None
    auto_actions: list[str] = Field(default_factory=list)
    reviewed_by_id: Optional[str] = None
    reviewed_by_name: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    verified_by_id: Optional[str] = None
    verified_by_name: Optional[str] = None
    verified_at: Optional[datetime] = None
    verification_note: Optional[str] = None
    is_verified_for_clearance: bool = False
    clinician_note: Optional[str] = None
    hold_for_clinician_review: bool = True
    is_own_upload: bool = False
    uploaded_by_role: Optional[str] = None
    released_to_patient_at: Optional[datetime] = None
    released_by_name: Optional[str] = None
    release_what_we_found: Optional[str] = None
    release_what_it_means: Optional[str] = None
    release_what_happens_next: Optional[str] = None
    release_when_to_call: Optional[str] = None
    needs_parsing_review: bool = False
    parsing_review_note: Optional[str] = None
    record_status: Literal["active", "dismissed", "superseded"] = "active"
    dismissed_by_id: Optional[str] = None
    dismissed_by_name: Optional[str] = None
    dismissed_at: Optional[datetime] = None
    dismiss_reason: Optional[str] = None
    supersedes_report_id: Optional[str] = None
    superseded_by_report_id: Optional[str] = None
    corrected_by_id: Optional[str] = None
    corrected_by_name: Optional[str] = None
    corrected_at: Optional[datetime] = None
    correction_reason: Optional[str] = None
    patient_withdrawn_at: Optional[datetime] = None
    patient_withdrawal_reason: Optional[str] = None
    disclaimer: str
    created_at: datetime


class ReportReviewRequest(BaseModel):
    clinician_note: Optional[str] = Field(default=None, max_length=1000)
    release_to_patient: bool = False
    what_we_found: Optional[str] = Field(default=None, max_length=1500)
    what_it_means: Optional[str] = Field(default=None, max_length=1500)
    what_happens_next: Optional[str] = Field(default=None, max_length=1500)
    when_to_call: Optional[str] = Field(default=None, max_length=1500)


class ReportReleaseRequest(BaseModel):
    what_we_found: Optional[str] = Field(default=None, max_length=1500)
    what_it_means: Optional[str] = Field(default=None, max_length=1500)
    what_happens_next: Optional[str] = Field(default=None, max_length=1500)
    when_to_call: Optional[str] = Field(default=None, max_length=1500)
    clinician_note: Optional[str] = Field(default=None, max_length=1000)


class ReportDismissRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class ReportVerificationConflictOut(BaseModel):
    biomarker: str
    this_value: float
    this_unit: str = ""
    this_flag: str
    other_report_id: str
    other_report_title: str
    other_report_date: datetime
    other_verified: bool
    other_value: float
    other_unit: str = ""
    other_flag: str
    message: str


class ReportVerificationPreviewOut(BaseModel):
    report_id: str
    title: str
    category: str
    report_date: datetime
    record_status: str
    needs_parsing_review: bool = False
    parsing_review_note: Optional[str] = None
    patient_withdrawn_at: Optional[datetime] = None
    is_verified_for_clearance: bool = False
    biomarkers: list[BiomarkerOut] = Field(default_factory=list)
    conflicts: list[ReportVerificationConflictOut] = Field(default_factory=list)


class ReportVerifyClearanceRequest(BaseModel):
    confirm: bool = True
    acknowledge_conflicts: bool = False
    note: Optional[str] = Field(default=None, max_length=1000)


class ReportWithdrawRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class ClinicianChangeRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)
    current_clinician_id: Optional[str] = None


class BiomarkerCorrectionItem(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    value: float = Field(..., ge=0.0)
    unit: str = Field(..., min_length=1, max_length=40)


class ReportCorrectRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)
    biomarkers: list[BiomarkerCorrectionItem] = Field(..., min_length=1, max_length=30)
    report_date: Optional[datetime] = None
    clinician_note: Optional[str] = Field(default=None, max_length=1000)
    replace_all: bool = False
    release_to_patient: bool = False


class StatusBroadcastRequest(BaseModel):
    status_broadcast: Optional[str] = Field(default=None, max_length=240)


class HelpRequestCreate(BaseModel):
    title: str = Field(..., min_length=2, max_length=140)
    category: Literal["ride", "meal", "groceries", "errand", "other"] = "errand"
    needed_at: Optional[datetime] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class HelpRequestOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    created_by_id: str
    created_by_name: str
    title: str
    category: str
    needed_at: Optional[datetime] = None
    notes: Optional[str] = None
    status: str
    claimed_by_id: Optional[str] = None
    claimed_by_name: Optional[str] = None
    created_at: datetime


class PeerBuddyOut(BaseModel):
    user: UserSummary
    cancer_type: Optional[str] = None
    same_cancer_match: bool = False


class ActivityLogCreate(BaseModel):
    water_ml: int = Field(default=0, ge=0, le=5000)
    steps: int = Field(default=0, ge=0, le=50000)
    movement_minutes: int = Field(default=0, ge=0, le=600)
    nutrition_status: Optional[Literal["full_meal", "small_snack", "fluids_only", "unable_to_eat"]] = None
    sleep_hours: Optional[float] = Field(default=None, ge=0.0, le=24.0)
    energy_score: Optional[int] = Field(default=None, ge=1, le=10)
    notes: Optional[str] = Field(default=None, max_length=500)


class ActivityLogOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    logged_by_id: str
    recorded_at: datetime
    date_key: str
    water_ml: int
    steps: int
    movement_minutes: int
    nutrition_status: Optional[str] = None
    sleep_hours: Optional[float] = None
    energy_score: Optional[int] = None
    notes: Optional[str] = None


class CyclePhaseOut(BaseModel):
    has_active_cycle: bool
    regimen_name: Optional[str] = None
    cycle_number: Optional[int] = None
    total_cycles: Optional[int] = None
    cycle_day: Optional[int] = None
    cycle_length_days: Optional[int] = None
    phase_label: str
    is_nadir_window: bool = False
    water_goal_ml: int = 2000
    guidance: str


class ActivitySummaryOut(BaseModel):
    care_circle_id: str
    date_key: str
    water_ml_today: int
    water_goal_ml: int
    water_pct: int
    steps_today: int
    movement_minutes_today: int
    meals_logged_today: int
    sleep_hours_latest: Optional[float] = None
    energy_score_latest: Optional[int] = None
    nutrition_latest: Optional[str] = None
    cycle_phase: CyclePhaseOut
    comfort_tips: dict[str, Any] = Field(default_factory=dict)


class InlineQuickLogRequest(BaseModel):
    action: Literal["water", "med_taken", "pain"]
    conversation_id: Optional[str] = None
    water_ml: Optional[int] = Field(default=250, ge=50, le=2000)
    medication_id: Optional[str] = None
    pain_score: Optional[int] = Field(default=None, ge=0, le=10)


class QuestionPackOut(BaseModel):
    care_circle_id: str
    cancer_type: Optional[str] = None
    pack_key: str
    questions: list[dict[str, Any]] = Field(default_factory=list)


class DailyCheckinRequest(BaseModel):
    energy_score: int = Field(default=5, ge=1, le=10)
    fever_or_chills: bool = False
    temperature_c: Optional[float] = Field(default=None, ge=33.0, le=43.0)
    spo2: Optional[int] = Field(default=None, ge=50, le=100)
    heart_rate: Optional[int] = Field(default=None, ge=30, le=240)
    systolic_bp: Optional[int] = Field(default=None, ge=50, le=260)
    diastolic_bp: Optional[int] = Field(default=None, ge=30, le=160)
    weight_kg: Optional[float] = Field(default=None, ge=15.0, le=300.0)
    urine_output_ml: Optional[int] = Field(default=None, ge=0, le=10000)
    distress_score: Optional[int] = Field(default=None, ge=0, le=10)
    distress_factors: list[str] = Field(default_factory=list)
    pain_score: int = Field(default=0, ge=0, le=10)
    nausea_score: int = Field(default=0, ge=0, le=10)
    neuropathy_score: int = Field(default=0, ge=0, le=10)
    nutrition_status: Literal["full_meal", "small_snack", "fluids_only", "unable_to_eat"] = "full_meal"
    water_ml: int = Field(default=250, ge=0, le=3000)
    sleep_hours: Optional[float] = Field(default=None, ge=0.0, le=24.0)
    red_flags: list[str] = Field(default_factory=list)
    stools_per_day: Optional[int] = Field(default=None, ge=0, le=40)
    oral_intake: Optional[Literal["normal", "reduced", "liquids_only", "unable"]] = None
    adl_impact: Optional[Literal["none", "mild_iadl", "self_care_limited", "urgent"]] = None
    body_map_entries: list[BodyMapEntrySchema] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None, max_length=1000)


class ErEmergencyCardOut(BaseModel):
    care_circle_id: str
    patient_name: str
    cancer_type: Optional[str] = None
    stage: Optional[str] = None
    diagnosis_summary: Optional[str] = None
    allergies: list[str] = Field(default_factory=list)
    active_regimen: Optional[str] = None
    cycle_status: str
    is_nadir_window: bool = False
    active_medications: list[str] = Field(default_factory=list)
    emergency_contact_name: Optional[str] = None
    emergency_contact_phone: Optional[str] = None
    height_cm: Optional[float] = None
    age_years: Optional[int] = None
    biological_sex: Optional[str] = None
    oncologists: list[str] = Field(default_factory=list)
    precaution_note: str
    generated_at: datetime


class VisitSummaryOut(BaseModel):
    care_circle_id: str
    patient_name: str
    cancer_type: Optional[str] = None
    window_days: int
    symptom_checkins: int
    avg_pain: float
    avg_nausea: float
    avg_fatigue: float
    avg_neuropathy: float
    max_temp_c: Optional[float] = None
    red_alerts_count: int
    amber_alerts_count: int
    medication_adherence_pct: int
    avg_daily_water_ml: int
    flagged_biomarkers: list[str] = Field(default_factory=list)
    chat_highlights: list[str] = Field(default_factory=list)
    suggested_questions: list[str] = Field(default_factory=list)
    printable_markdown: str
    disclaimer: str
    generated_at: datetime


class AppointmentCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=140)
    appointment_type: Literal["chemo_infusion", "oncologist_visit", "lab_draw", "imaging_scan", "radiation", "other"] = "oncologist_visit"
    scheduled_at: datetime
    clinician_id: Optional[str] = None
    slot_duration_min: int = Field(default=30, ge=10, le=360)
    consultation_mode: Literal["in_person", "telehealth"] = "in_person"
    cycle_number: Optional[int] = Field(default=None, ge=1, le=99)
    location: Optional[str] = Field(default=None, max_length=140)
    doctor_name: Optional[str] = Field(default=None, max_length=100)
    prep_notes: Optional[str] = Field(default=None, max_length=500)
    is_request: bool = False


class AppointmentUpdateRequest(BaseModel):
    status: Optional[Literal["requested", "scheduled", "rescheduled", "completed", "cancelled"]] = None
    scheduled_at: Optional[datetime] = None
    requested_slot_at: Optional[datetime] = None
    reschedule_reason: Optional[str] = Field(default=None, max_length=300)
    location: Optional[str] = Field(default=None, max_length=140)
    prep_notes: Optional[str] = Field(default=None, max_length=500)
    queue_token: Optional[str] = Field(default=None, max_length=24)
    queue_stage: Optional[Literal["none", "checked_in", "vitals_done", "with_doctor", "in_chair", "completed"]] = None
    chair_or_room: Optional[str] = Field(default=None, max_length=60)
    estimated_wait_min: Optional[int] = Field(default=None, ge=0, le=600)


class AppointmentOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    clinician_id: Optional[str] = None
    title: str
    appointment_type: str
    scheduled_at: datetime
    slot_duration_min: int = 30
    consultation_mode: str = "in_person"
    cycle_number: Optional[int] = None
    location: Optional[str] = None
    doctor_name: Optional[str] = None
    prep_notes: Optional[str] = None
    status: str
    requested_slot_at: Optional[datetime] = None
    reschedule_reason: Optional[str] = None
    queue_token: Optional[str] = None
    queue_stage: str = "none"
    chair_or_room: Optional[str] = None
    estimated_wait_min: Optional[int] = None
    created_at: datetime


class DoctorAvailabilityUpsertRequest(BaseModel):
    weekdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4], min_length=1, max_length=7)
    start_hour: int = Field(default=9, ge=6, le=20)
    end_hour: int = Field(default=17, ge=7, le=22)
    slot_minutes: int = Field(default=30, ge=15, le=120)
    location: str = Field(default="Oncology OPD & Daycare Wing", min_length=2, max_length=140)
    consultation_modes: list[Literal["in_person", "telehealth"]] = Field(
        default_factory=lambda: ["in_person", "telehealth"], min_length=1
    )
    blocked_dates: list[str] = Field(default_factory=list, max_length=60)


class DoctorAvailabilityOut(BaseModel):
    clinician_id: str
    clinician_name: str
    specialty: str
    location: str
    weekdays: list[int]
    start_hour: int
    end_hour: int
    slot_minutes: int
    consultation_modes: list[str]
    blocked_dates: list[str]
    updated_at: datetime


class CalendarSlotOut(BaseModel):
    start_at: datetime
    end_at: datetime
    label: str
    clinician_id: str
    clinician_name: str
    location: str
    available: bool
    in_nadir_warning: bool = False
    consultation_modes: list[str] = Field(default_factory=lambda: ["in_person", "telehealth"])


class CalendarSlotBookRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=140)
    appointment_type: Literal[
        "chemo_infusion",
        "oncologist_visit",
        "lab_draw",
        "imaging_scan",
        "radiation",
        "other",
    ] = "oncologist_visit"
    slot_start_at: datetime
    clinician_id: Optional[str] = None
    consultation_mode: Literal["in_person", "telehealth"] = "in_person"
    auto_book_pre_chemo_lab: bool = False
    prep_notes: Optional[str] = Field(default=None, max_length=500)


class CalendarBookResultOut(BaseModel):
    appointment: AppointmentOut
    paired_lab_appointment: Optional[AppointmentOut] = None
    in_nadir_warning: bool = False


class CalendarCycleWindowOut(BaseModel):
    cycle_id: str
    regimen_name: str
    cycle_number: int
    status: str
    clearance_status: Optional[str] = "pending"
    cycle_start_date: str
    nadir_start_date: str
    nadir_end_date: str
    recommended_lab_date: Optional[str] = None
    next_infusion_date: Optional[str] = None


class CalendarClinicianBriefOut(BaseModel):
    id: str
    display_name: str
    specialty: Optional[str] = None
    location: str


class CalendarSurveillanceBriefOut(BaseModel):
    id: str
    title: str
    modality: str
    due_date: str
    status: str


class CalendarHelpBriefOut(BaseModel):
    id: str
    title: str
    category: str
    status: str
    date_key: str
    claimed_by_name: Optional[str] = None
    notes: Optional[str] = None


class CalendarLabDeadlineOut(BaseModel):
    id: str
    title: str
    order_type: str
    tracking_stage: str
    sample_mode: str
    due_date: str
    status: str


class CalendarTumorBoardBriefOut(BaseModel):
    id: str
    board_title: str
    consensus_plan: str
    meeting_date: str


class CalendarDayIndicatorOut(BaseModel):
    date_key: str
    checkin_count: int = 0
    max_triage: Optional[str] = None
    pain_pin_count: int = 0


class CareCalendarOut(BaseModel):
    care_circle_id: str
    month: str
    viewer_role: str = "patient"
    events: list[AppointmentOut] = Field(default_factory=list)
    cycle_windows: list[CalendarCycleWindowOut] = Field(default_factory=list)
    surveillance_items: list[CalendarSurveillanceBriefOut] = Field(default_factory=list)
    clinicians: list[CalendarClinicianBriefOut] = Field(default_factory=list)
    help_requests: list[CalendarHelpBriefOut] = Field(default_factory=list)
    lab_deadlines: list[CalendarLabDeadlineOut] = Field(default_factory=list)
    tumor_boards: list[CalendarTumorBoardBriefOut] = Field(default_factory=list)
    day_indicators: list[CalendarDayIndicatorOut] = Field(default_factory=list)
    items_by_date: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)


class ClinicianScheduleEntryOut(BaseModel):
    appointment_id: str
    care_circle_id: str
    patient_name: str
    cancer_type: Optional[str] = None
    title: str
    appointment_type: str
    scheduled_at: datetime
    status: str
    consultation_mode: str = "in_person"
    queue_token: Optional[str] = None
    in_nadir_window: bool = False
    clearance_status: Optional[str] = None
    kind: Literal["appointment", "tumor_board"] = "appointment"


class RtcConfigOut(BaseModel):
    iceServers: list[dict[str, Any]] = Field(default_factory=list)
