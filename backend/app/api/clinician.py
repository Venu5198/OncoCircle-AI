"""Clinician Workspace (Waves 1-3) & Shared Oncology Extension REST API routes."""

from fastapi import APIRouter, Depends, Request, status

from backend.app.dependencies import get_current_user
from backend.app.models.user import User
from backend.app.schemas.clinician import (
    AlertHandoffRequest,
    ChemoDoseCreateRequest,
    ChemoDoseLogOut,
    ClearanceAssessmentOut,
    ClinicalNoteCreateRequest,
    ClinicalNoteOut,
    ClinicalNoteUpdateRequest,
    ClinicalOrderCreateRequest,
    ClinicalOrderOut,
    ClinicalOrderUpdateRequest,
    ClinicalPhotoCreateRequest,
    ClinicalPhotoOut,
    ClinicianPatientDetailOut,
    CycleClearRequest,
    CycleDeferRequest,
    DeterministicCalcOut,
    DeterministicCalcRequest,
    PainPinCreateRequest,
    PainPinOut,
    PainPinRemovalRequest,
    PendingHeldReportOut,
    SoapDraftOut,
    SurveillanceCreateRequest,
    SurveillanceItemOut,
    SurveillanceUpdateRequest,
    UrgencyRosterItemOut,
)
from backend.app.schemas.medical import TriageAlertOut
from backend.app.services.medical.clinician_service import ClinicianService
from backend.app.services.medical.pain_pin_service import PainPinService

router = APIRouter(prefix="/api/clinician", tags=["clinician-workspace"])
extensions_router = APIRouter(prefix="/api", tags=["clinical-extensions"])


@router.get("/roster", response_model=list[UrgencyRosterItemOut])
async def get_clinician_roster(
    current_user: User = Depends(get_current_user),
) -> list[UrgencyRosterItemOut]:
    return await ClinicianService().get_urgency_roster(current_user)


@router.get("/pending-reports", response_model=list[PendingHeldReportOut])
async def get_pending_held_reports(
    current_user: User = Depends(get_current_user),
) -> list[PendingHeldReportOut]:
    return await ClinicianService().list_pending_held_reports(current_user)


@router.get("/patients/{circle_id}/workspace", response_model=ClinicianPatientDetailOut)
async def get_patient_workspace(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ClinicianPatientDetailOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().get_patient_workspace(current_user, circle_id, ip_address=ip)


@router.post("/cycles/{cycle_id}/defer", response_model=ClearanceAssessmentOut)
async def defer_treatment_cycle(
    cycle_id: str,
    payload: CycleDeferRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ClearanceAssessmentOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().defer_cycle(current_user, cycle_id, payload, ip_address=ip)


@router.post("/cycles/{cycle_id}/clear", response_model=ClearanceAssessmentOut)
async def clear_treatment_cycle(
    cycle_id: str,
    payload: CycleClearRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ClearanceAssessmentOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().clear_cycle(current_user, cycle_id, payload, ip_address=ip)


@router.post("/alerts/{alert_id}/handoff", response_model=TriageAlertOut)
async def handoff_triage_alert(
    alert_id: str,
    payload: AlertHandoffRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> TriageAlertOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().handoff_alert(current_user, alert_id, payload, ip_address=ip)


@router.post("/patients/{circle_id}/calculators", response_model=DeterministicCalcOut)
async def run_deterministic_calculators(
    circle_id: str,
    payload: DeterministicCalcRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> DeterministicCalcOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().compute_calculators(current_user, circle_id, payload, ip_address=ip)


@router.post("/patients/{circle_id}/soap-draft", response_model=SoapDraftOut)
async def draft_soap_note(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> SoapDraftOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().draft_soap_note(current_user, circle_id, ip_address=ip)


@router.post(
    "/patients/{circle_id}/cumulative-doses",
    response_model=ChemoDoseLogOut,
    status_code=status.HTTP_201_CREATED,
)
async def log_cumulative_chemo_dose(
    circle_id: str,
    payload: ChemoDoseCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ChemoDoseLogOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().log_chemo_dose(current_user, circle_id, payload, ip_address=ip)


@router.post("/patients/{circle_id}/orders", response_model=ClinicalOrderOut, status_code=status.HTTP_201_CREATED)
async def create_clinical_order(
    circle_id: str,
    payload: ClinicalOrderCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ClinicalOrderOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().create_order(current_user, circle_id, payload, ip_address=ip)


@router.patch("/orders/{order_id}", response_model=ClinicalOrderOut)
async def update_clinical_order(
    order_id: str,
    payload: ClinicalOrderUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ClinicalOrderOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().update_order(current_user, order_id, payload, ip_address=ip)


@router.post("/patients/{circle_id}/notes", response_model=ClinicalNoteOut, status_code=status.HTTP_201_CREATED)
async def create_clinical_note(
    circle_id: str,
    payload: ClinicalNoteCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ClinicalNoteOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().create_note(current_user, circle_id, payload, ip_address=ip)


@router.patch("/notes/{note_id}", response_model=ClinicalNoteOut)
async def update_clinical_note(
    note_id: str,
    payload: ClinicalNoteUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ClinicalNoteOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().update_note(current_user, note_id, payload, ip_address=ip)


@router.delete("/notes/{note_id}")
async def delete_clinical_note(
    note_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    ip = request.client.host if request.client else None
    return await ClinicianService().delete_note(current_user, note_id, ip_address=ip)


# --- Patient + Clinician Shared Extensions (Photos & Survivorship Surveillance) ---


@extensions_router.get("/care-circles/{circle_id}/photos", response_model=list[ClinicalPhotoOut])
async def list_circle_photos(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> list[ClinicalPhotoOut]:
    ip = request.client.host if request.client else None
    return await ClinicianService().list_clinical_photos(current_user, circle_id, ip_address=ip)


@extensions_router.post(
    "/care-circles/{circle_id}/photos",
    response_model=ClinicalPhotoOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_circle_photo(
    circle_id: str,
    payload: ClinicalPhotoCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ClinicalPhotoOut:
    ip = request.client.host if request.client else None
    return await ClinicianService().add_clinical_photo(current_user, circle_id, payload, ip_address=ip)


@extensions_router.get("/care-circles/{circle_id}/surveillance", response_model=list[SurveillanceItemOut])
async def list_circle_surveillance(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> list[SurveillanceItemOut]:
    return await ClinicianService().list_surveillance(current_user, circle_id)


@extensions_router.post(
    "/care-circles/{circle_id}/surveillance",
    response_model=SurveillanceItemOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_circle_surveillance(
    circle_id: str,
    payload: SurveillanceCreateRequest,
    current_user: User = Depends(get_current_user),
) -> SurveillanceItemOut:
    return await ClinicianService().create_surveillance(current_user, circle_id, payload)


@extensions_router.patch("/surveillance/{item_id}", response_model=SurveillanceItemOut)
async def update_circle_surveillance(
    item_id: str,
    payload: SurveillanceUpdateRequest,
    current_user: User = Depends(get_current_user),
) -> SurveillanceItemOut:
    return await ClinicianService().update_surveillance(current_user, item_id, payload)


@extensions_router.get("/care-circles/{circle_id}/pain-pins", response_model=list[PainPinOut])
async def list_circle_pain_pins(
    circle_id: str,
    request: Request,
    cycle_number: int | None = None,
    current_user: User = Depends(get_current_user),
) -> list[PainPinOut]:
    ip = request.client.host if request.client else None
    return await PainPinService().list_pins(current_user, circle_id, cycle_number=cycle_number, ip_address=ip)


@extensions_router.post(
    "/care-circles/{circle_id}/pain-pins",
    response_model=PainPinOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_circle_pain_pin(
    circle_id: str,
    payload: PainPinCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> PainPinOut:
    ip = request.client.host if request.client else None
    return await PainPinService().create_pin(current_user, circle_id, payload, ip_address=ip)


@extensions_router.post("/pain-pins/{pin_id}/request-removal", response_model=PainPinOut)
async def request_pain_pin_removal(
    pin_id: str,
    request: Request,
    payload: PainPinRemovalRequest | None = None,
    current_user: User = Depends(get_current_user),
) -> PainPinOut:
    ip = request.client.host if request.client else None
    reason = payload.reason if payload is not None else None
    return await PainPinService().request_pin_removal(current_user, pin_id, reason=reason, ip_address=ip)


@extensions_router.delete("/pain-pins/{pin_id}")
async def delete_circle_pain_pin(
    pin_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    ip = request.client.host if request.client else None
    return await PainPinService().delete_pin(current_user, pin_id, ip_address=ip)
