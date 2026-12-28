"""Pydantic schemas for Hospital Operations (e-Rx, OPD Queue, Lab Sample Tracking)."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class RxMedicationItemSchema(BaseModel):
    drug_name: str = Field(..., min_length=1, max_length=120)
    strength: str = Field(default="", max_length=60)
    frequency_code: str = Field(default="1-0-1", max_length=32)
    timing: str = Field(default="After Food", max_length=60)
    duration_days: int = Field(default=7, ge=1, le=365)
    instructions: Optional[str] = Field(default=None, max_length=300)
    allergy_conflict: Optional[str] = None


class EPrescriptionCreateRequest(BaseModel):
    items: list[RxMedicationItemSchema] = Field(..., min_length=1, max_length=20)
    doctor_reg_no: Optional[str] = Field(default=None, max_length=60)
    notes: Optional[str] = Field(default=None, max_length=1000)
    sync_to_meds: bool = True
    notify_clinical_room: bool = True


class EPrescriptionOut(BaseModel):
    id: str
    rx_number: str
    care_circle_id: str
    patient_id: str
    patient_name: Optional[str] = None
    prescribed_by_id: str
    doctor_name: str
    doctor_specialty: Optional[str] = None
    doctor_reg_no: Optional[str] = None
    diagnosis_snapshot: Optional[str] = None
    items: list[RxMedicationItemSchema]
    allergy_warnings: list[str] = Field(default_factory=list)
    notes: Optional[str] = None
    status: str
    refill_status: str = "none"
    refill_requested_at: Optional[datetime] = None
    refill_note: Optional[str] = None
    refill_updated_at: Optional[datetime] = None
    issued_at: datetime


class RxRefillRequest(BaseModel):
    note: Optional[str] = Field(default=None, max_length=300)


class RxRefillDecisionRequest(BaseModel):
    refill_status: Literal["approved", "dispensed", "declined"]
    note: Optional[str] = Field(default=None, max_length=300)


class QueueUpdateRequest(BaseModel):
    status: Optional[Literal["requested", "scheduled", "rescheduled", "completed", "cancelled"]] = None
    scheduled_at: Optional[datetime] = None
    queue_token: Optional[str] = Field(default=None, max_length=24)
    queue_stage: Optional[Literal["none", "checked_in", "vitals_done", "with_doctor", "in_chair", "completed"]] = None
    chair_or_room: Optional[str] = Field(default=None, max_length=60)
    estimated_wait_min: Optional[int] = Field(default=None, ge=0, le=600)
    prep_notes: Optional[str] = Field(default=None, max_length=500)


class RescheduleRequest(BaseModel):
    requested_slot_at: datetime
    reason: Optional[str] = Field(default=None, max_length=300)


class AdminQueueItemOut(BaseModel):
    appointment_id: str
    care_circle_id: str
    patient_id: str
    patient_name: str
    title: str
    appointment_type: str
    scheduled_at: datetime
    requested_slot_at: Optional[datetime] = None
    reschedule_reason: Optional[str] = None
    status: str
    queue_token: Optional[str] = None
    queue_stage: str = "none"
    chair_or_room: Optional[str] = None
    estimated_wait_min: Optional[int] = None


class LiveQueueBoardOut(BaseModel):
    currently_serving_token: Optional[str] = None
    currently_serving_stage: Optional[str] = None
    currently_serving_room: Optional[str] = None
    active_waiting_count: int = 0
    waiting_tokens: list[str] = Field(default_factory=list)


class LabSampleBookingRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=180)
    sample_mode: Literal["hospital_lab", "home_collection"] = "hospital_lab"
    collection_slot_at: Optional[datetime] = None
    collection_address: Optional[str] = Field(default=None, max_length=240)
    instructions: Optional[str] = Field(default=None, max_length=500)


class BillingItemCreateRequest(BaseModel):
    item_type: Literal["estimate", "invoice", "deposit", "receipt"] = "invoice"
    title: str = Field(..., min_length=2, max_length=160)
    category: Literal["chemo", "lab", "imaging", "admission", "pharmacy", "consultation", "other"] = "chemo"
    amount: float = Field(..., ge=0, le=50000000)
    paid_amount: float = Field(default=0.0, ge=0, le=50000000)
    currency: str = Field(default="INR", max_length=8)
    payment_status: Optional[Literal["estimated", "pending", "partial", "paid", "covered_by_insurance"]] = None
    notes: Optional[str] = Field(default=None, max_length=400)


class BillingItemPatchRequest(BaseModel):
    paid_amount: Optional[float] = Field(default=None, ge=0, le=50000000)
    payment_status: Optional[Literal["estimated", "pending", "partial", "paid", "covered_by_insurance"]] = None
    notes: Optional[str] = Field(default=None, max_length=400)


class BillingLedgerItemOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    item_type: str
    title: str
    category: str
    amount: float
    paid_amount: float
    currency: str
    payment_status: str
    receipt_number: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime


class PreAuthCreateRequest(BaseModel):
    insurer_name: str = Field(..., min_length=2, max_length=140)
    policy_number: str = Field(..., min_length=2, max_length=80)
    tpa_name: Optional[str] = Field(default=None, max_length=120)
    scheme_name: Optional[str] = Field(default="Cashless TPA", max_length=120)
    requested_amount: float = Field(..., ge=0, le=50000000)
    reference_no: Optional[str] = Field(default=None, max_length=80)
    remarks: Optional[str] = Field(default=None, max_length=500)


class PreAuthPatchRequest(BaseModel):
    status: Literal["not_submitted", "submitted", "query_raised", "approved", "rejected", "disbursed"]
    approved_amount: Optional[float] = Field(default=None, ge=0, le=50000000)
    reference_no: Optional[str] = Field(default=None, max_length=80)
    remarks: Optional[str] = Field(default=None, max_length=500)


class InsurancePreAuthOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    insurer_name: str
    policy_number: str
    tpa_name: Optional[str] = None
    scheme_name: Optional[str] = None
    requested_amount: float
    approved_amount: float
    status: str
    reference_no: Optional[str] = None
    remarks: Optional[str] = None
    updated_at: datetime


class BillingSummaryOut(BaseModel):
    total_estimated: float = 0.0
    total_billed: float = 0.0
    total_paid: float = 0.0
    smart_card_balance: float = 0.0
    insurance_approved: float = 0.0
    outstanding_due: float = 0.0
    currency: str = "INR"


class CircleBillingOverviewOut(BaseModel):
    summary: BillingSummaryOut
    items: list[BillingLedgerItemOut] = Field(default_factory=list)
    preauths: list[InsurancePreAuthOut] = Field(default_factory=list)


class DischargeSummaryCreateRequest(BaseModel):
    admission_type: Literal["inpatient", "daycare_chemo", "emergency", "surgery"] = "daycare_chemo"
    admitted_at: datetime
    discharged_at: datetime
    attending_doctor: Optional[str] = Field(default=None, max_length=120)
    final_diagnosis: str = Field(..., min_length=2, max_length=240)
    procedures_done: Optional[str] = Field(default=None, max_length=1500)
    hospital_course: str = Field(..., min_length=4, max_length=4000)
    discharge_vitals: Optional[str] = Field(default=None, max_length=300)
    home_care_instructions: str = Field(..., min_length=4, max_length=2500)
    red_flag_warnings: Optional[str] = Field(default=None, max_length=1000)
    next_review_at: Optional[datetime] = None


class DischargeSummaryOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    admission_type: str
    admitted_at: datetime
    discharged_at: datetime
    attending_doctor: str
    final_diagnosis: str
    procedures_done: Optional[str] = None
    hospital_course: str
    discharge_vitals: Optional[str] = None
    home_care_instructions: str
    red_flag_warnings: Optional[str] = None
    next_review_at: Optional[datetime] = None
    created_at: datetime


class TreatmentTimelineEventOut(BaseModel):
    event_id: str
    event_type: Literal["diagnosis", "cycle", "report", "discharge", "prescription", "appointment", "tumor_board"]
    title: str
    subtitle: Optional[str] = None
    status: Optional[str] = None
    occurred_at: datetime
    resource_id: Optional[str] = None


class TumorBoardCreateRequest(BaseModel):
    board_title: str = Field(..., min_length=2, max_length=180)
    medical_oncology_view: Optional[str] = Field(default=None, max_length=1000)
    surgical_oncology_view: Optional[str] = Field(default=None, max_length=1000)
    radiation_oncology_view: Optional[str] = Field(default=None, max_length=1000)
    consensus_plan: str = Field(..., min_length=4, max_length=3000)
    patient_constraints: Optional[str] = Field(default=None, max_length=600)
    evidence_summary: Optional[str] = Field(default=None, max_length=1000)


class TumorBoardOut(BaseModel):
    id: str
    care_circle_id: str
    patient_id: str
    board_title: str
    medical_oncology_view: Optional[str] = None
    surgical_oncology_view: Optional[str] = None
    radiation_oncology_view: Optional[str] = None
    consensus_plan: str
    patient_constraints: Optional[str] = None
    evidence_summary: Optional[str] = None
    authored_by_name: Optional[str] = None
    created_at: datetime


class DigitalTwinOut(BaseModel):
    care_circle_id: str
    chemo_readiness_score: int
    readiness_band: Literal["optimal", "caution", "hold_review"]
    hydration_pct: int
    adherence_pct: int
    latest_anc: Optional[float] = None
    latest_temp_c: Optional[float] = None
    latest_distress_score: Optional[int] = None
    pain_trend: Literal["improving", "stable", "rising"] = "stable"
    in_nadir_window: bool = False
    open_red_alerts: int = 0
    open_amber_alerts: int = 0
    target_organ_label: Optional[str] = None
    next_milestone: Optional[str] = None
    summary_banner: str
    factors: list[str] = Field(default_factory=list)
