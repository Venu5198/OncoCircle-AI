"""Medical lab, imaging, and pathology report vault routes."""

from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from fastapi.responses import Response

from backend.app.dependencies import get_current_user, rate_limit
from backend.app.models.user import User
from backend.app.schemas.medical import (
    DocumentPreviewOut,
    MedicalReportOut,
    ReportCorrectRequest,
    ReportDismissRequest,
    ReportReleaseRequest,
    ReportReviewRequest,
    ReportVerificationPreviewOut,
    ReportVerifyClearanceRequest,
    ReportWithdrawRequest,
)
from backend.app.services.medical.report_service import ReportService

router = APIRouter(prefix="/api", tags=["medical-reports"])


@router.post(
    "/care-circles/{circle_id}/reports",
    response_model=MedicalReportOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("report_upload", max_requests=25, window_seconds=60))],
)
async def upload_medical_report(
    circle_id: str,
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(..., min_length=1, max_length=160),
    category: Literal["cbc", "cmp", "pathology", "imaging", "discharge", "prescription", "other"] = Form("cbc"),
    report_date: Optional[datetime] = Form(default=None),
    notes: Optional[str] = Form(default=None, max_length=10000),
    hold_for_clinician_review: bool = Form(default=True),
    current_user: User = Depends(get_current_user),
) -> MedicalReportOut:
    ip = request.client.host if request.client else None
    return await ReportService().upload_report(
        current_user,
        circle_id,
        upload=file,
        title=title,
        category=category,
        report_date=report_date,
        notes=notes,
        hold_for_clinician_review=hold_for_clinician_review,
        ip_address=ip,
    )


@router.get("/care-circles/{circle_id}/reports", response_model=list[MedicalReportOut])
async def list_medical_reports(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> list[MedicalReportOut]:
    ip = request.client.host if request.client else None
    return await ReportService().list_reports(current_user, circle_id, ip_address=ip)


@router.get("/reports/{report_id}/download")
async def download_medical_report(
    report_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> Response:
    ip = request.client.host if request.client else None
    raw_bytes, mime, orig_name = await ReportService().get_report_file_bytes(
        current_user, report_id, ip_address=ip
    )
    return ReportService.build_download_response(raw_bytes, mime, orig_name)


@router.post("/reports/{report_id}/review", response_model=MedicalReportOut)
async def review_medical_report(
    report_id: str,
    payload: ReportReviewRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> MedicalReportOut:
    ip = request.client.host if request.client else None
    return await ReportService().review_report(current_user, report_id, payload, ip_address=ip)


@router.get("/reports/{report_id}/verification-preview", response_model=ReportVerificationPreviewOut)
async def preview_report_verification(
    report_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ReportVerificationPreviewOut:
    ip = request.client.host if request.client else None
    return await ReportService().get_verification_preview(current_user, report_id, ip_address=ip)


@router.post("/reports/{report_id}/verify-for-clearance", response_model=MedicalReportOut)
async def verify_report_for_clearance(
    report_id: str,
    payload: ReportVerifyClearanceRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> MedicalReportOut:
    ip = request.client.host if request.client else None
    return await ReportService().verify_report_for_clearance(current_user, report_id, payload, ip_address=ip)


@router.post("/reports/{report_id}/release", response_model=MedicalReportOut)
async def release_held_medical_report(
    report_id: str,
    payload: ReportReleaseRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> MedicalReportOut:
    ip = request.client.host if request.client else None
    return await ReportService().release_report_to_patient(current_user, report_id, payload, ip_address=ip)


@router.post("/reports/{report_id}/dismiss", response_model=MedicalReportOut)
async def dismiss_medical_report(
    report_id: str,
    payload: ReportDismissRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> MedicalReportOut:
    ip = request.client.host if request.client else None
    return await ReportService().dismiss_report(current_user, report_id, payload, ip_address=ip)


@router.post(
    "/reports/{report_id}/correct",
    response_model=MedicalReportOut,
    status_code=status.HTTP_201_CREATED,
)
async def correct_medical_report(
    report_id: str,
    payload: ReportCorrectRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> MedicalReportOut:
    ip = request.client.host if request.client else None
    return await ReportService().correct_report(current_user, report_id, payload, ip_address=ip)


@router.post("/reports/{report_id}/withdraw")
async def withdraw_own_medical_report(
    report_id: str,
    request: Request,
    payload: Optional[ReportWithdrawRequest] = None,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    ip = request.client.host if request.client else None
    reason = payload.reason if payload is not None else None
    return await ReportService().withdraw_report(current_user, report_id, reason=reason, ip_address=ip)


@router.post("/reports/preview-extract", response_model=DocumentPreviewOut)
async def preview_report_extract(
    file: UploadFile = File(...),
    notes: Optional[str] = Form(default=None, max_length=4000),
    current_user: User = Depends(get_current_user),
) -> DocumentPreviewOut:
    return await ReportService().preview_document(file, notes=notes, current_user=current_user)


@router.post("/reports/{report_id}/sync-medications")
async def sync_report_suggested_medications(
    report_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    ip = request.client.host if request.client else None
    return await ReportService().sync_suggested_medications(current_user, report_id, ip_address=ip)


@router.delete("/reports/{report_id}")
async def delete_medical_report(
    report_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    ip = request.client.host if request.client else None
    return await ReportService().delete_report(current_user, report_id, ip_address=ip)
