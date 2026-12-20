"""Internal REST client for secure inter-service communication across sensitivity tiers."""

from __future__ import annotations

import logging
from typing import Any, Iterable, Optional

import httpx

from backend.app.config import Settings, get_settings

logger = logging.getLogger(__name__)


class InternalServiceClient:
    """Async REST client connecting HIGH/MEDIUM tier FastAPI services to CRITICAL PHI Vault & Ops WS bridge."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    def _headers(self) -> dict[str, str]:
        return {"X-Internal-Token": self.settings.resolved_internal_service_token}

    async def dispatch_ws_events(
        self, recipients: Iterable[str], event: str, data: dict[str, Any]
    ) -> bool:
        """Relay WebSocket broadcasts over REST to ops-chat (:9003) when running in split-tier mode."""
        base = self.settings.ops_chat_url.strip().rstrip("/")
        target_ids = [str(uid) for uid in recipients if uid]
        if not base or not target_ids:
            return False
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.post(
                    f"{base}/internal/v1/ws/dispatch",
                    json={"recipients": target_ids, "event": event, "data": data},
                    headers=self._headers(),
                )
                return resp.status_code == 200
        except Exception as exc:
            logger.debug("WS REST bridge skipped/unavailable (%s): %s", base, exc)
            return False

    async def verify_circle_access_via_vault(
        self,
        circle_id: str,
        user_id: str,
        *,
        scope: str = "clinical",
        audit_action: str = "internal_access_check",
    ) -> dict[str, Any]:
        """Verify CareCircle RBAC & consent via CRITICAL PHI Vault REST API when phi_vault_url is configured."""
        base = self.settings.phi_vault_url.strip().rstrip("/")
        if not base:
            return {"authorized": True, "mode": "monolith"}
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.post(
                f"{base}/internal/v1/circles/{circle_id}/access-check",
                json={"user_id": user_id, "scope": scope, "audit_action": audit_action},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()
