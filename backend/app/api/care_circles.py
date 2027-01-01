"""CareCircle management, consent settings, audit logs, and WebRTC ICE config routes."""

from fastapi import APIRouter, Depends, Query, Request, status

from backend.app.config import get_settings
from backend.app.dependencies import get_current_user
from backend.app.models.user import User
from backend.app.schemas.conversation import ConversationOut
from backend.app.schemas.medical import (
    CareCircleCreateRequest,
    CareCircleMemberRequest,
    CareCircleOut,
    CareCircleUpdateRequest,
    ClinicianChangeRequest,
    ConsentUpdateRequest,
    HelpRequestCreate,
    HelpRequestOut,
    OnboardingUpdateRequest,
    PeerBuddyOut,
    PhiAuditLogOut,
    RtcConfigOut,
    StatusBroadcastRequest,
)
from backend.app.services.medical.audit_service import AuditService
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.services.medical.help_service import HelpService

router = APIRouter(prefix="/api", tags=["care-circles"])


@router.get("/care-circles/me", response_model=list[CareCircleOut])
async def list_my_care_circles(current_user: User = Depends(get_current_user)) -> list[CareCircleOut]:
    return await CareCircleService().list_my_circles(current_user)


@router.get("/care-circles/peer-buddies", response_model=list[PeerBuddyOut])
async def list_peer_buddies(current_user: User = Depends(get_current_user)) -> list[PeerBuddyOut]:
    return await CareCircleService().list_peer_buddies(current_user)


@router.post("/care-circles/peer-buddy/{buddy_user_id}", response_model=ConversationOut)
async def connect_peer_buddy(
    buddy_user_id: str,
    current_user: User = Depends(get_current_user),
) -> ConversationOut:
    return await CareCircleService().connect_peer_buddy(current_user, buddy_user_id)


@router.post("/care-circles", response_model=CareCircleOut, status_code=status.HTTP_201_CREATED)
async def create_or_update_care_circle(
    payload: CareCircleCreateRequest,
    current_user: User = Depends(get_current_user),
) -> CareCircleOut:
    return await CareCircleService().create_or_update_circle(current_user, payload)


@router.get("/care-circles/{circle_id}", response_model=CareCircleOut)
async def get_care_circle(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> CareCircleOut:
    svc = CareCircleService()
    circle = await svc.require_access(
        current_user,
        circle_id,
        scope="general",
        audit_action="view_care_circle",
        ip_address=request.client.host if request.client else None,
    )
    return await svc.to_out(circle, viewer=current_user)


@router.patch("/care-circles/{circle_id}", response_model=CareCircleOut)
async def update_care_circle(
    circle_id: str,
    payload: CareCircleUpdateRequest,
    current_user: User = Depends(get_current_user),
) -> CareCircleOut:
    return await CareCircleService().update_circle(current_user, circle_id, payload)


@router.post("/care-circles/{circle_id}/members", response_model=CareCircleOut)
async def add_care_circle_member(
    circle_id: str,
    payload: CareCircleMemberRequest,
    current_user: User = Depends(get_current_user),
) -> CareCircleOut:
    return await CareCircleService().add_member(current_user, circle_id, payload)


@router.delete("/care-circles/{circle_id}/members/{member_user_id}", response_model=CareCircleOut)
async def remove_care_circle_member(
    circle_id: str,
    member_user_id: str,
    current_user: User = Depends(get_current_user),
) -> CareCircleOut:
    return await CareCircleService().remove_member(current_user, circle_id, member_user_id)


@router.post("/care-circles/{circle_id}/clinician-change-request")
async def request_clinician_change(
    circle_id: str,
    payload: ClinicianChangeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    ip = request.client.host if request.client else None
    return await CareCircleService().request_clinician_change(
        current_user,
        circle_id,
        reason=payload.reason,
        current_clinician_id=payload.current_clinician_id,
        ip_address=ip,
    )


@router.patch("/care-circles/{circle_id}/consent", response_model=CareCircleOut)
async def update_care_circle_consent(
    circle_id: str,
    payload: ConsentUpdateRequest,
    current_user: User = Depends(get_current_user),
) -> CareCircleOut:
    return await CareCircleService().update_consent(current_user, circle_id, payload)


@router.patch("/care-circles/{circle_id}/status", response_model=CareCircleOut)
async def update_care_circle_status_broadcast(
    circle_id: str,
    payload: StatusBroadcastRequest,
    current_user: User = Depends(get_current_user),
) -> CareCircleOut:
    return await CareCircleService().update_status_broadcast(current_user, circle_id, payload)


@router.patch("/care-circles/{circle_id}/onboarding", response_model=CareCircleOut)
async def update_care_circle_onboarding(
    circle_id: str,
    payload: OnboardingUpdateRequest,
    current_user: User = Depends(get_current_user),
) -> CareCircleOut:
    return await CareCircleService().update_onboarding(current_user, circle_id, payload)


@router.get("/care-circles/{circle_id}/help-requests", response_model=list[HelpRequestOut])
async def list_help_requests(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> list[HelpRequestOut]:
    return await HelpService().list_requests(current_user, circle_id)


@router.post(
    "/care-circles/{circle_id}/help-requests",
    response_model=HelpRequestOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_help_request(
    circle_id: str,
    payload: HelpRequestCreate,
    current_user: User = Depends(get_current_user),
) -> HelpRequestOut:
    return await HelpService().create_request(current_user, circle_id, payload)


@router.post("/help-requests/{help_id}/claim", response_model=HelpRequestOut)
async def claim_help_request(
    help_id: str,
    current_user: User = Depends(get_current_user),
) -> HelpRequestOut:
    return await HelpService().claim_request(current_user, help_id)


@router.post("/help-requests/{help_id}/complete", response_model=HelpRequestOut)
async def complete_help_request(
    help_id: str,
    current_user: User = Depends(get_current_user),
) -> HelpRequestOut:
    return await HelpService().complete_request(current_user, help_id)


@router.get("/care-circles/{circle_id}/audit-logs", response_model=list[PhiAuditLogOut])
async def get_care_circle_audit_logs(
    circle_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
) -> list[PhiAuditLogOut]:
    circle = await CareCircleService().require_access(current_user, circle_id)
    return await AuditService().list_for_circle(circle.id, limit=limit)


@router.get("/rtc-config", response_model=RtcConfigOut)
async def get_rtc_config(_current_user: User = Depends(get_current_user)) -> RtcConfigOut:
    settings = get_settings()
    servers: list[dict[str, object]] = []
    stun = [s.strip() for s in settings.rtc_stun_urls.split(",") if s.strip()]
    if stun:
        servers.append({"urls": stun})
    turn = [s.strip() for s in settings.rtc_turn_urls.split(",") if s.strip()]
    if turn:
        turn_entry: dict[str, object] = {"urls": turn}
        if settings.rtc_turn_username:
            turn_entry["username"] = settings.rtc_turn_username
        if settings.rtc_turn_credential:
            turn_entry["credential"] = settings.rtc_turn_credential
        servers.append(turn_entry)
    return RtcConfigOut(iceServers=servers)
