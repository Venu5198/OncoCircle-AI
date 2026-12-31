"""Hospital Management (hospital_admin) FastAPI routes."""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status

from backend.app.dependencies import get_current_user
from backend.app.models.user import User
from backend.app.schemas.admin import (
    AdminClaimOut,
    AdminMemberLinkRequest,
    AdminOverviewOut,
    AdminPatientCreateRequest,
    AdminPatientPatchRequest,
    ClinicianVerifyRegRequest,
    StaffInvitationCreatedOut,
    StaffInvitationCreateRequest,
    StaffInvitationOut,
)
from backend.app.schemas.medical import DocumentPreviewOut, MedicalReportOut, PhiAuditLogOut
from backend.app.services.medical.admin_service import AdminService
from backend.app.services.medical.report_service import ReportService

router = APIRouter(prefix="/api/admin", tags=["hospital-admin"])


@router.get("/overview", response_model=AdminOverviewOut)
async def get_admin_overview(current_user: User = Depends(get_current_user)) -> AdminOverviewOut:
    return await AdminService().get_overview(current_user)


@router.post("/patients", response_model=AdminClaimOut, status_code=status.HTTP_201_CREATED)
async def create_patient_intake(
    payload: AdminPatientCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> AdminClaimOut:
    ip = request.client.host if request.client else None
    return await AdminService().create_patient_profile(current_user, payload, ip_address=ip)


@router.post("/patients/{circle_id}/reissue-claim", response_model=AdminClaimOut)
async def reissue_patient_claim(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> AdminClaimOut:
    ip = request.client.host if request.client else None
    return await AdminService().reissue_claim_code(current_user, circle_id, ip_address=ip)


@router.patch("/patients/{circle_id}")
async def update_patient_intake(
    circle_id: str,
    payload: AdminPatientPatchRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    ip = request.client.host if request.client else None
    return await AdminService().patch_patient_intake(current_user, circle_id, payload, ip_address=ip)


@router.post("/patients/{circle_id}/members")
async def link_care_team_member(
    circle_id: str,
    payload: AdminMemberLinkRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    ip = request.client.host if request.client else None
    return await AdminService().link_member(current_user, circle_id, payload, ip_address=ip)


@router.delete("/patients/{circle_id}/members/{member_id}")
async def unlink_care_team_member(
    circle_id: str,
    member_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    ip = request.client.host if request.client else None
    return await AdminService().unlink_member(current_user, circle_id, member_id, ip_address=ip)


@router.post("/reports/preview-extract", response_model=DocumentPreviewOut)
async def admin_preview_report_extract(
    file: UploadFile = File(...),
    notes: Optional[str] = Form(default=None, max_length=4000),
    current_user: User = Depends(get_current_user),
) -> DocumentPreviewOut:
    AdminService._require_admin(current_user)
    return await ReportService().preview_document(file, notes=notes)


@router.post("/patients/{circle_id}/reports", response_model=MedicalReportOut, status_code=status.HTTP_201_CREATED)
async def admin_upload_patient_report(
    circle_id: str,
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(..., min_length=1, max_length=160),
    category: Literal["cbc", "cmp", "pathology", "imaging", "discharge", "prescription", "other"] = Form("cbc"),
    notes: Optional[str] = Form(default=None, max_length=10000),
    hold_for_clinician_review: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
) -> MedicalReportOut:
    ip = request.client.host if request.client else None
    return await AdminService().upload_patient_report(
        current_user,
        circle_id,
        upload=file,
        title=title,
        category=category,
        notes=notes,
        hold_for_clinician_review=hold_for_clinician_review,
        ip_address=ip,
    )


@router.get("/patients/{circle_id}/reports", response_model=list[MedicalReportOut])
async def admin_list_patient_reports(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> list[MedicalReportOut]:
    ip = request.client.host if request.client else None
    return await AdminService().list_patient_reports(current_user, circle_id, ip_address=ip)


@router.get("/patients/{circle_id}/audit-logs", response_model=list[PhiAuditLogOut])
async def admin_list_patient_audit_logs(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> list[PhiAuditLogOut]:
    return await AdminService().list_patient_audit_logs(current_user, circle_id)


@router.post("/staff-invitations", response_model=StaffInvitationCreatedOut, status_code=status.HTTP_201_CREATED)
async def create_staff_invitation(
    payload: StaffInvitationCreateRequest,
    current_user: User = Depends(get_current_user),
) -> StaffInvitationCreatedOut:
    return await AdminService().create_invitation(current_user, payload)


@router.get("/staff-invitations", response_model=list[StaffInvitationOut])
async def list_staff_invitations(
    current_user: User = Depends(get_current_user),
) -> list[StaffInvitationOut]:
    return await AdminService().list_invitations(current_user)


@router.delete("/staff-invitations/{invite_id}")
async def revoke_staff_invitation(
    invite_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    return await AdminService().revoke_invitation(current_user, invite_id)


@router.patch("/clinicians/{user_id}/verify-registration")
async def verify_clinician_registration(
    user_id: str,
    payload: ClinicianVerifyRegRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    return await AdminService().verify_clinician_registration(current_user, user_id, payload)
