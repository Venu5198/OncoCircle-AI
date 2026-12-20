"""Internal service-to-service REST API & 4-tier security topology inspection routes."""

from __future__ import annotations

import hmac
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.app.config import get_settings
from backend.app.models.user import User
from backend.app.services.crypto_service import derive_aes256_key
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.utils import parse_object_id
from backend.app.websocket.manager import ws_manager

router = APIRouter(tags=["architecture-and-internal"])


def require_internal_token(x_internal_token: Optional[str] = Header(default=None, alias="X-Internal-Token")) -> None:
    """Reject internal service calls lacking the shared HMAC service token."""
    expected = get_settings().resolved_internal_service_token
    if not x_internal_token or not hmac.compare_digest(x_internal_token, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid internal service token")


class InternalWsDispatchRequest(BaseModel):
    recipients: list[str] = Field(default_factory=list)
    event: str = Field(..., min_length=2, max_length=120)
    data: dict[str, Any] = Field(default_factory=dict)


class InternalAccessCheckRequest(BaseModel):
    user_id: str = Field(..., min_length=10, max_length=64)
    scope: str = Field(default="clinical", max_length=40)
    audit_action: str = Field(default="internal_access_check", max_length=80)


@router.get("/api/architecture/tiers")
async def get_architecture_tiers(request: Request) -> dict[str, Any]:
    """Describe OncoCircle AI's 4-tier sensitivity segmentation & security posture."""
    settings = get_settings()
    active_tier = getattr(request.app.state, "service_tier", settings.service_tier or "all")
    return {
        "active_service_tier": active_tier,
        "encryption_at_rest": "AES-256-GCM",
        "ai_pii_scrubbing": True,
        "tiers": {
            "critical": {
                "service": "phi-vault",
                "port": 9001,
                "owns": ["auth", "users", "reports_vault", "attachments", "care_circles_consent", "phi_audit_logs"],
            },
            "high": {
                "service": "clinical-ai",
                "port": 9002,
                "owns": ["clinician_desk", "symptoms", "pain_pins", "sos_triage", "oncoguide_ai_pii_scrubbed"],
            },
            "medium": {
                "service": "ops-chat",
                "port": 9003,
                "owns": ["smart_calendar", "treatments", "activities", "hospital_ops", "admin_intake", "care_rooms_ws"],
            },
            "low": {
                "service": "frontend-gateway",
                "ports": [8000, 8001, 8002, 8003, 8004, 8005, 8443],
                "owns": ["static_ui", "3d_glb_assets", "i18n_bundles", "tier_reverse_proxy"],
            },
        },
    }


@router.get("/internal/v1/security-status", dependencies=[Depends(require_internal_token)])
async def internal_security_status(request: Request) -> dict[str, Any]:
    """Verify CRITICAL vault cryptographic readiness."""
    settings = get_settings()
    key = derive_aes256_key(settings)
    return {
        "tier": getattr(request.app.state, "service_tier", settings.service_tier),
        "aes_256_gcm_ready": len(key) == 32,
        "storage_root": str(settings.resolved_storage_path),
    }


@router.post("/internal/v1/circles/{circle_id}/access-check", dependencies=[Depends(require_internal_token)])
async def internal_circle_access_check(circle_id: str, payload: InternalAccessCheckRequest) -> dict[str, Any]:
    """Verify CareCircle role/consent access on behalf of HIGH/MEDIUM tier services over REST."""
    uid = parse_object_id(payload.user_id, "user_id")
    user = await User.get(uid)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    circle = await CareCircleService().require_access(
        user,
        circle_id,
        scope=payload.scope,  # type: ignore[arg-type]
        audit_action=payload.audit_action,
    )
    return {
        "authorized": True,
        "circle_id": str(circle.id),
        "role": user.role,
        "consent_settings": circle.consent_settings.model_dump(mode="json"),
    }


@router.post("/internal/v1/ws/dispatch", dependencies=[Depends(require_internal_token)])
async def internal_ws_dispatch(payload: InternalWsDispatchRequest) -> dict[str, Any]:
    """Receive real-time events via REST from CRITICAL/HIGH services and push to live WS clients."""
    delivered = 0
    for uid in payload.recipients:
        await ws_manager.send_to_user(uid, payload.event, payload.data, _skip_remote_bridge=True)
        delivered += 1
    return {"status": "dispatched", "recipients": delivered, "event": payload.event}
