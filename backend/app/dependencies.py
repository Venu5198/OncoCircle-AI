"""FastAPI dependencies for authentication, authorization, and rate limiting."""

import time
from collections import defaultdict, deque
from typing import Deque, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.requests import HTTPConnection

from backend.app.config import PORTAL_LABELS, PORT_BY_ROLE, ROLE_PORT_MAP, get_settings
from backend.app.models.user import User
from backend.app.services.auth_service import AuthService

SESSION_COOKIE_NAME = "lan_session"
_bearer_scheme = HTTPBearer(auto_error=False)


def resolve_portal_port_and_role(conn: HTTPConnection) -> tuple[Optional[int], Optional[str]]:
    """Resolve dedicated role portal (ports 8001-8005) from bound server port, Host header, or proxy headers."""
    server = conn.scope.get("server")
    if isinstance(server, (list, tuple)) and len(server) >= 2 and isinstance(server[1], int):
        if server[1] in ROLE_PORT_MAP:
            return server[1], ROLE_PORT_MAP[server[1]]

    host_hdr = conn.headers.get("host", "")
    if ":" in host_hdr:
        port_part = host_hdr.rsplit(":", 1)[1].strip()
        if port_part.isdigit():
            port_num = int(port_part)
            if port_num in ROLE_PORT_MAP:
                return port_num, ROLE_PORT_MAP[port_num]

    xf_port = conn.headers.get("x-forwarded-port", "").strip()
    if xf_port.isdigit():
        port_num = int(xf_port)
        if port_num in ROLE_PORT_MAP:
            return port_num, ROLE_PORT_MAP[port_num]

    xp_role = conn.headers.get("x-portal-role", "").strip().lower()
    if xp_role in PORT_BY_ROLE:
        return PORT_BY_ROLE[xp_role], xp_role

    return None, None


def resolve_portal_role(conn: HTTPConnection) -> Optional[str]:
    """Return the locked role name when accessed via a dedicated role port (8001-8005), else None."""
    return resolve_portal_port_and_role(conn)[1]


def portal_cookie_name(portal_role: Optional[str]) -> str:
    """Scope session cookies per role portal so Chrome tabs on localhost:8001-8005 stay isolated."""
    if portal_role and portal_role in PORT_BY_ROLE:
        return f"{SESSION_COOKIE_NAME}_{portal_role}"
    return SESSION_COOKIE_NAME


class InMemoryRateLimiter:
    """Simple sliding-window rate limiter keyed by client IP and route bucket."""

    def __init__(self) -> None:
        self._hits: dict[str, Deque[float]] = defaultdict(deque)

    def check(self, key: str, max_requests: int, window_seconds: int) -> None:
        settings = get_settings()
        if not settings.rate_limit_enabled:
            return
        now = time.monotonic()
        bucket = self._hits[key]
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_requests:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please slow down and try again.",
            )
        bucket.append(now)

    async def check_async(self, key: str, max_requests: int, window_seconds: int) -> None:
        settings = get_settings()
        if not settings.rate_limit_enabled:
            return
        from backend.app.database.redis_store import redis_store

        if redis_store.is_connected:
            allowed, _remaining = await redis_store.check_rate_limit(key, max_requests, window_seconds)
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please slow down and try again.",
                )
            return
        self.check(key, max_requests, window_seconds)

    def reset(self) -> None:
        self._hits.clear()


rate_limiter = InMemoryRateLimiter()


def rate_limit(bucket_name: str, max_requests: int, window_seconds: int):
    """Dependency factory enforcing per-IP sliding/Redis rate limits."""

    async def _dependency(request: Request) -> None:
        client_host = request.client.host if request.client else "unknown"
        await rate_limiter.check_async(f"{bucket_name}:{client_host}", max_requests, window_seconds)

    return _dependency


def extract_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> Optional[str]:
    """Extract session token from Bearer header first, falling back to portal-scoped HttpOnly cookie."""
    if credentials and credentials.scheme.lower() == "bearer" and credentials.credentials:
        return credentials.credentials.strip()
    cookie_key = portal_cookie_name(resolve_portal_role(request))
    cookie_token = request.cookies.get(cookie_key)
    if cookie_token:
        return cookie_token.strip()
    return None


async def get_current_user(
    request: Request,
    token: Optional[str] = Depends(extract_token),
) -> User:
    """Validate session token, enforce portal-role lock if on ports 8001-8005, and return User."""
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    auth_service = AuthService()
    user = await auth_service.validate_token(token)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
            headers={"WWW-Authenticate": "Bearer"},
        )
    portal_role = resolve_portal_role(request)
    actual_role = user.role or "patient"
    if portal_role and actual_role != portal_role:
        expected_port = PORT_BY_ROLE[actual_role]
        expected_label = PORTAL_LABELS.get(actual_role, actual_role.replace("_", " ").title())
        current_label = PORTAL_LABELS.get(portal_role, portal_role.replace("_", " ").title())
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"This port is dedicated to {current_label}. Your account is {expected_label} — please open port {expected_port}.",
            headers={"X-Required-Port": str(expected_port)},
        )
    return user


async def get_current_token(
    token: Optional[str] = Depends(extract_token),
) -> str:
    """Return raw validated token string for logout or current-session checks."""
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return token
