"""Authentication, active session, and dedicated role-portal API routes."""

from functools import lru_cache
from typing import Any, Optional

from fastapi import APIRouter, Depends, Request, Response, status

from backend.app.config import PORTAL_LABELS, PORT_BY_ROLE, get_settings
from backend.app.dependencies import (
    SESSION_COOKIE_NAME,
    get_current_token,
    get_current_user,
    portal_cookie_name,
    rate_limit,
    resolve_portal_port_and_role,
    resolve_portal_role,
)
from backend.app.models.user import User
from backend.app.schemas.auth import AuthResponse, ClaimAccountRequest, LoginRequest, RegisterRequest, SessionInfo, UserSummary
from backend.app.services.auth_service import AuthService

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_session_cookie(response: Response, token: str, portal_role: Optional[str] = None) -> None:
    settings = get_settings()
    cookie_key = portal_cookie_name(portal_role)
    response.set_cookie(
        key=cookie_key,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )


@lru_cache(maxsize=8)
def _portal_info_payload(
    port_num: Optional[int],
    portal_role: Optional[str],
    emergency_phone: Optional[str] = None,
    demo_mode: bool = False,
) -> dict[str, Any]:
    return {
        "portal_role": portal_role,
        "portal_label": PORTAL_LABELS.get(portal_role, "Shared Portal (All Roles)") if portal_role else "Shared Portal (All Roles)",
        "portal_port": port_num,
        "is_locked": bool(portal_role),
        "role_ports": PORT_BY_ROLE,
        "portal_labels": PORTAL_LABELS,
        "hospital_emergency_phone": emergency_phone,
        "demo_mode": bool(demo_mode),
    }


@router.get("/portal-info")
async def get_portal_info(request: Request, response: Response) -> dict[str, Any]:
    """Return active role lock (ports 8001-8005) and full role-to-port directory."""
    port_num, portal_role = resolve_portal_port_and_role(request)
    settings = get_settings()
    phone = settings.hospital_emergency_phone.strip() or None
    response.headers["Cache-Control"] = "no-store"
    return _portal_info_payload(port_num, portal_role, phone, bool(settings.demo_mode))


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("auth_register", max_requests=20, window_seconds=60))],
)
async def register(payload: RegisterRequest, request: Request, response: Response) -> AuthResponse:
    portal_role = resolve_portal_role(request)
    service = AuthService()
    device_info = request.headers.get("user-agent")
    auth_res = await service.register(payload, device_info=device_info, required_role=portal_role)
    _set_session_cookie(response, auth_res.access_token, portal_role=portal_role)
    return auth_res


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit("auth_login", max_requests=30, window_seconds=60))],
)
async def login(payload: LoginRequest, request: Request, response: Response) -> AuthResponse:
    portal_role = resolve_portal_role(request)
    service = AuthService()
    device_info = request.headers.get("user-agent")
    auth_res = await service.login(payload, device_info=device_info, required_role=portal_role)
    _set_session_cookie(response, auth_res.access_token, portal_role=portal_role)
    return auth_res


@router.post(
    "/claim",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit("auth_claim", max_requests=20, window_seconds=60))],
)
async def claim_account(payload: ClaimAccountRequest, request: Request, response: Response) -> AuthResponse:
    portal_role = resolve_portal_role(request)
    service = AuthService()
    device_info = request.headers.get("user-agent")
    auth_res = await service.claim_patient_account(payload, device_info=device_info, required_role=portal_role)
    _set_session_cookie(response, auth_res.access_token, portal_role=portal_role)
    return auth_res


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    token: str = Depends(get_current_token),
    _user: User = Depends(get_current_user),
) -> dict[str, str]:
    portal_role = resolve_portal_role(request)
    service = AuthService()
    await service.logout(token)
    response.delete_cookie(key=portal_cookie_name(portal_role), path="/")
    if portal_role is None:
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "logged_out"}


@router.get("/me", response_model=UserSummary)
async def me(current_user: User = Depends(get_current_user)) -> UserSummary:
    from backend.app.websocket.manager import ws_manager

    online_ids = await ws_manager.get_all_online_user_ids()
    return AuthService().to_user_summary(current_user, online_ids=online_ids)


@router.get("/sessions", response_model=list[SessionInfo])
async def list_sessions(
    current_user: User = Depends(get_current_user),
    token: str = Depends(get_current_token),
) -> list[SessionInfo]:
    return await AuthService().list_sessions(current_user.id, token)


@router.delete("/sessions/{session_id}")
async def revoke_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    await AuthService().revoke_session(current_user.id, session_id)
    return {"status": "revoked"}
