"""Hospital Operations REST API routes: e-Rx, pharmacy refills, OPD queue tokens, and lab sample tracking."""

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse

from backend.app.dependencies import get_current_user
from backend.app.models.user import User
from backend.app.schemas.clinician import ClinicalOrderOut
from backend.app.schemas.hospital_ops import (
    AdminQueueItemOut,
    BillingItemCreateRequest,
    BillingItemPatchRequest,
    BillingLedgerItemOut,
    CircleBillingOverviewOut,
    DischargeSummaryCreateRequest,
    DischargeSummaryOut,
    EPrescriptionCreateRequest,
    EPrescriptionOut,
    InsurancePreAuthOut,
    LabSampleBookingRequest,
    LiveQueueBoardOut,
    PreAuthCreateRequest,
    PreAuthPatchRequest,
    QueueUpdateRequest,
    RescheduleRequest,
    RxRefillDecisionRequest,
    RxRefillRequest,
    TreatmentTimelineEventOut,
)
from backend.app.schemas.hospital_ops import (
    DigitalTwinOut,
    TumorBoardCreateRequest,
    TumorBoardOut,
)
from backend.app.schemas.medical import AppointmentOut
from backend.app.services.medical.hospital_ops_service import HospitalOpsService

router = APIRouter(prefix="/api", tags=["hospital-ops"])


@router.post(
    "/care-circles/{circle_id}/prescriptions",
    response_model=EPrescriptionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_eprescription(
    circle_id: str,
    payload: EPrescriptionCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> EPrescriptionOut:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().create_prescription(current_user, circle_id, payload, ip_address=ip)


@router.get("/care-circles/{circle_id}/prescriptions", response_model=list[EPrescriptionOut])
async def list_eprescriptions(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> list[EPrescriptionOut]:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().list_prescriptions(current_user, circle_id, ip_address=ip)


@router.get("/prescriptions/refills/pending", response_model=list[EPrescriptionOut])
async def list_pending_refills(
    current_user: User = Depends(get_current_user),
) -> list[EPrescriptionOut]:
    return await HospitalOpsService().list_all_refill_requests(current_user)


@router.get("/prescriptions/{rx_id}/printable", response_class=HTMLResponse)
async def get_printable_prescription(
    rx_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> HTMLResponse:
    ip = request.client.host if request.client else None
    doc_html = await HospitalOpsService().render_printable_rx(current_user, rx_id, ip_address=ip)
    return HTMLResponse(content=doc_html)


@router.post("/prescriptions/{rx_id}/refill", response_model=EPrescriptionOut)
async def request_rx_refill(
    rx_id: str,
    payload: RxRefillRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> EPrescriptionOut:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().request_refill(current_user, rx_id, payload, ip_address=ip)


@router.patch("/prescriptions/{rx_id}/refill", response_model=EPrescriptionOut)
async def decide_rx_refill(
    rx_id: str,
    payload: RxRefillDecisionRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> EPrescriptionOut:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().decide_refill(current_user, rx_id, payload, ip_address=ip)


@router.post("/appointments/{appointment_id}/reschedule", response_model=AppointmentOut)
async def request_appointment_reschedule(
    appointment_id: str,
    payload: RescheduleRequest,
    current_user: User = Depends(get_current_user),
) -> AppointmentOut:
    return await HospitalOpsService().request_reschedule(current_user, appointment_id, payload)


@router.patch("/appointments/{appointment_id}/queue", response_model=AppointmentOut)
async def update_appointment_queue(
    appointment_id: str,
    payload: QueueUpdateRequest,
    current_user: User = Depends(get_current_user),
) -> AppointmentOut:
    return await HospitalOpsService().update_queue(current_user, appointment_id, payload)


@router.get("/admin/queue", response_model=list[AdminQueueItemOut])
async def list_hospital_queue(
    current_user: User = Depends(get_current_user),
) -> list[AdminQueueItemOut]:
    return await HospitalOpsService().list_hospital_queue(current_user)


@router.get("/queue/live", response_model=LiveQueueBoardOut)
async def get_live_queue_board(
    current_user: User = Depends(get_current_user),
) -> LiveQueueBoardOut:
    return await HospitalOpsService().get_live_queue_board(current_user)


@router.post("/admin/queue/call-next", response_model=LiveQueueBoardOut)
async def call_next_queue_token(
    appointment_type: str | None = None,
    current_user: User = Depends(get_current_user),
) -> LiveQueueBoardOut:
    return await HospitalOpsService().call_next_token(current_user, appointment_type=appointment_type)


@router.post(
    "/care-circles/{circle_id}/lab-bookings",
    response_model=ClinicalOrderOut,
    status_code=status.HTTP_201_CREATED,
)
async def book_lab_sample(
    circle_id: str,
    payload: LabSampleBookingRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ClinicalOrderOut:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().book_lab_sample(current_user, circle_id, payload, ip_address=ip)


@router.get("/care-circles/{circle_id}/lab-bookings", response_model=list[ClinicalOrderOut])
async def list_lab_sample_bookings(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> list[ClinicalOrderOut]:
    return await HospitalOpsService().list_lab_orders(current_user, circle_id)


@router.get("/care-circles/{circle_id}/billing", response_model=CircleBillingOverviewOut)
async def get_circle_billing(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> CircleBillingOverviewOut:
    return await HospitalOpsService().get_billing_overview(current_user, circle_id)


@router.post(
    "/care-circles/{circle_id}/billing/items",
    response_model=BillingLedgerItemOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_circle_billing_item(
    circle_id: str,
    payload: BillingItemCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> BillingLedgerItemOut:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().add_billing_item(current_user, circle_id, payload, ip_address=ip)


@router.patch("/billing/items/{item_id}", response_model=BillingLedgerItemOut)
async def patch_billing_item(
    item_id: str,
    payload: BillingItemPatchRequest,
    current_user: User = Depends(get_current_user),
) -> BillingLedgerItemOut:
    return await HospitalOpsService().patch_billing_item(current_user, item_id, payload)


@router.post(
    "/care-circles/{circle_id}/preauth",
    response_model=InsurancePreAuthOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_insurance_preauth(
    circle_id: str,
    payload: PreAuthCreateRequest,
    current_user: User = Depends(get_current_user),
) -> InsurancePreAuthOut:
    return await HospitalOpsService().create_preauth(current_user, circle_id, payload)


@router.patch("/preauth/{preauth_id}", response_model=InsurancePreAuthOut)
async def patch_insurance_preauth(
    preauth_id: str,
    payload: PreAuthPatchRequest,
    current_user: User = Depends(get_current_user),
) -> InsurancePreAuthOut:
    return await HospitalOpsService().patch_preauth(current_user, preauth_id, payload)


@router.post(
    "/care-circles/{circle_id}/discharge-summaries",
    response_model=DischargeSummaryOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_discharge_summary(
    circle_id: str,
    payload: DischargeSummaryCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> DischargeSummaryOut:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().create_discharge_summary(current_user, circle_id, payload, ip_address=ip)


@router.get("/care-circles/{circle_id}/discharge-summaries", response_model=list[DischargeSummaryOut])
async def list_discharge_summaries(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> list[DischargeSummaryOut]:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().list_discharge_summaries(current_user, circle_id, ip_address=ip)


@router.get("/discharge-summaries/{summary_id}/printable", response_class=HTMLResponse)
async def get_printable_discharge_summary(
    summary_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> HTMLResponse:
    ip = request.client.host if request.client else None
    doc_html = await HospitalOpsService().render_printable_discharge(current_user, summary_id, ip_address=ip)
    return HTMLResponse(content=doc_html)


@router.get("/care-circles/{circle_id}/timeline", response_model=list[TreatmentTimelineEventOut])
async def get_cancer_treatment_timeline(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> list[TreatmentTimelineEventOut]:
    return await HospitalOpsService().get_treatment_timeline(current_user, circle_id)


@router.post(
    "/care-circles/{circle_id}/tumor-board",
    response_model=TumorBoardOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_tumor_board_consensus(
    circle_id: str,
    payload: TumorBoardCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> TumorBoardOut:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().create_tumor_board(current_user, circle_id, payload, ip_address=ip)


@router.get("/care-circles/{circle_id}/tumor-board", response_model=list[TumorBoardOut])
async def list_tumor_board_consensus(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> list[TumorBoardOut]:
    return await HospitalOpsService().list_tumor_boards(current_user, circle_id)


@router.get("/care-circles/{circle_id}/digital-twin", response_model=DigitalTwinOut)
async def get_patient_digital_twin(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> DigitalTwinOut:
    return await HospitalOpsService().get_digital_twin(current_user, circle_id)


@router.get("/care-circles/{circle_id}/fhir-export")
async def export_fhir_mcode_bundle(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict:
    ip = request.client.host if request.client else None
    return await HospitalOpsService().get_fhir_mcode_bundle(current_user, circle_id, ip_address=ip)
