"""Internal REST client with HTTP keepalive pooling & circuit breakers across sensitivity tiers."""

from __future__ import annotations

import logging
import time
from typing import Any, Iterable, Optional

import httpx

from backend.app.config import Settings, get_settings

logger = logging.getLogger(__name__)


class CircuitBreaker:
    """Simple async-safe failure-threshold circuit breaker protecting upstream service calls."""

    def __init__(self, name: str, *, failure_threshold: int = 3, recovery_seconds: float = 15.0) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self._failures = 0
        self._open_until = 0.0

    @property
    def is_open(self) -> bool:
        if self._open_until and time.monotonic() < self._open_until:
            return True
        if self._open_until and time.monotonic() >= self._open_until:
            self._open_until = 0.0
            self._failures = max(0, self.failure_threshold - 1)
        return False

    def record_success(self) -> None:
        self._failures = 0
        self._open_until = 0.0

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self.failure_threshold:
            self._open_until = time.monotonic() + self.recovery_seconds
            logger.warning("Circuit breaker '%s' OPEN for %.0fs after %d failures", self.name, self.recovery_seconds, self._failures)


_SHARED_CLIENT: Optional[httpx.AsyncClient] = None
_WS_BREAKER = CircuitBreaker("ops_chat_ws", failure_threshold=4, recovery_seconds=12.0)
_VAULT_BREAKER = CircuitBreaker("phi_vault_access", failure_threshold=3, recovery_seconds=15.0)


def _get_pooled_client() -> httpx.AsyncClient:
    global _SHARED_CLIENT
    if _SHARED_CLIENT is None or _SHARED_CLIENT.is_closed:
        _SHARED_CLIENT = httpx.AsyncClient(
            timeout=httpx.Timeout(4.0, connect=2.0),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=24, keepalive_expiry=30.0),
        )
    return _SHARED_CLIENT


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
        if not base or not target_ids or _WS_BREAKER.is_open:
            return False
        try:
            client = _get_pooled_client()
            resp = await client.post(
                f"{base}/internal/v1/ws/dispatch",
                json={"recipients": target_ids, "event": event, "data": data},
                headers=self._headers(),
                timeout=2.5,
            )
            if resp.status_code == 200:
                _WS_BREAKER.record_success()
                return True
            _WS_BREAKER.record_failure()
            return False
        except Exception as exc:
            _WS_BREAKER.record_failure()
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
        if _VAULT_BREAKER.is_open:
            raise RuntimeError("PHI Vault circuit breaker open — fast-failing upstream check")
        client = _get_pooled_client()
        try:
            resp = await client.post(
                f"{base}/internal/v1/circles/{circle_id}/access-check",
                json={"user_id": user_id, "scope": scope, "audit_action": audit_action},
                headers=self._headers(),
                timeout=4.0,
            )
            resp.raise_for_status()
            _VAULT_BREAKER.record_success()
            return resp.json()
        except Exception:
            _VAULT_BREAKER.record_failure()
            raise
