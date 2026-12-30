"""FastAPI application factory, lifespan management, background cleanup, and static frontend."""

import asyncio
import contextlib
import hashlib
import json
import logging
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from typing import AsyncIterator

from bson.errors import InvalidId
from fastapi import FastAPI, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pymongo.errors import DuplicateKeyError, PyMongoError

from backend.app.api import (
    activities,
    admin,
    agent,
    auth,
    attachments,
    care_circles,
    care_pack,
    clinician,
    conversations,
    hospital_ops,
    internal,
    messages,
    reactions,
    reports,
    search,
    share,
    sos,
    symptoms,
    treatments,
    users,
)
from backend.app.config import get_settings
from backend.app.database.mongodb import db_manager
from backend.app.database.redis_store import redis_store
from backend.app.services.agent.task_manager import TaskManager
from backend.app.services.attachment_service import AttachmentService
from backend.app.services.medical.clinician_service import ClinicianService
from backend.app.services.medical.medication_service import MedicationService
from backend.app.services.message_service import MessageService
from backend.app.services.scheduler_service import SchedulerService
from backend.app.websocket.handlers import handle_websocket_connection
from backend.app.websocket.manager import ws_manager


class _JsonLogFormatter(logging.Formatter):
    """Compact JSON structured log formatter keeping PHI/secrets out of stdout."""

    def __init__(self, tier: str) -> None:
        super().__init__()
        self.tier = tier

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "tier": self.tier,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


class _LatencyTracker:
    """Bounded rolling window tracking p50/p95/p99 API latencies & 5xx errors."""

    def __init__(self, maxlen: int = 2048) -> None:
        self._samples: deque[float] = deque(maxlen=maxlen)
        self.total_requests: int = 0
        self.errors_5xx: int = 0

    def record(self, duration_ms: float, status_code: int) -> None:
        self.total_requests += 1
        self._samples.append(round(duration_ms, 2))
        if status_code >= 500:
            self.errors_5xx += 1

    def snapshot(self) -> dict[str, object]:
        if not self._samples:
            return {"count": 0, "total_requests": self.total_requests, "errors_5xx": self.errors_5xx, "p50": 0.0, "p95": 0.0, "p99": 0.0}
        ordered = sorted(self._samples)
        n = len(ordered)

        def pct(p: float) -> float:
            idx = min(n - 1, max(0, int((n - 1) * p)))
            return round(ordered[idx], 2)

        return {
            "count": n,
            "total_requests": self.total_requests,
            "errors_5xx": self.errors_5xx,
            "p50": pct(0.50),
            "p95": pct(0.95),
            "p99": pct(0.99),
        }


def configure_logging(level_name: str, service_tier: str = "all") -> None:
    """Configure JSON structured logging without leaking secrets."""
    level = getattr(logging, level_name.upper(), logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(_JsonLogFormatter(service_tier))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)


async def _expiration_cleanup_loop(stop_event: asyncio.Event, interval_seconds: int) -> None:
    """Periodically clean up expired disappearing messages and broadcast expiration events."""
    logger = logging.getLogger("backend.app.expiration")
    msg_service = MessageService()
    while not stop_event.is_set():
        try:
            removed = await msg_service.cleanup_expired_messages()
            if removed:
                logger.info("Expired and cleaned up %d disappearing message(s)", removed)
        except Exception as exc:
            logger.warning("Expiration cleanup iteration error: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue


async def _reminder_worker_loop(stop_event: asyncio.Event, interval_seconds: int) -> None:
    """Periodically dispatch WebSocket notifications for due personal agent reminders."""
    logger = logging.getLogger("backend.app.reminders")
    task_manager = TaskManager()
    while not stop_event.is_set():
        try:
            notified = await task_manager.process_due_reminders()
            if notified:
                logger.info("Dispatched %d due reminder notification(s)", notified)
        except Exception as exc:
            logger.warning("Reminder worker iteration error: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue


async def _scheduled_messages_loop(stop_event: asyncio.Event, interval_seconds: int = 5) -> None:
    """Periodically deliver due scheduled messages."""
    logger = logging.getLogger("backend.app.scheduler")
    scheduler = SchedulerService()
    while not stop_event.is_set():
        try:
            sent = await scheduler.process_due_scheduled_messages()
            if sent:
                logger.info("Delivered %d scheduled message(s)", sent)
        except Exception as exc:
            logger.warning("Scheduled message loop error: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue


async def _medication_worker_loop(stop_event: asyncio.Event, interval_seconds: int = 15) -> None:
    """Periodically dispatch medication dose reminders, missed escalations, and overdue surveillance checks."""
    logger = logging.getLogger("backend.app.medications")
    med_service = MedicationService()
    clin_service = ClinicianService()
    while not stop_event.is_set():
        try:
            sent = await med_service.process_due_medication_reminders()
            if sent:
                logger.info("Dispatched %d medication reminder(s)", sent)
            overdue = await clin_service.process_overdue_surveillance()
            if overdue:
                logger.info("Marked %d surveillance milestone(s) overdue", overdue)
        except Exception as exc:
            logger.warning("Medication reminder loop error: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Connect MongoDB, ensure storage directories, run background workers, and shut down cleanly."""
    settings = get_settings()
    configure_logging(settings.log_level, settings.service_tier)
    logger = logging.getLogger("backend.app.main")

    AttachmentService().ensure_storage_dirs()
    await db_manager.connect(settings)
    await redis_store.connect(settings)
    logger.info("Connected to MongoDB database '%s' (Redis: %s)", settings.mongodb_database, redis_store.status_label)

    stop_event = asyncio.Event()
    tier = (settings.service_tier or "all").lower().strip()
    bg_tasks: list[asyncio.Task[None]] = []
    if tier in ("all", "medium"):
        bg_tasks.extend(
            [
                asyncio.create_task(_expiration_cleanup_loop(stop_event, settings.expiration_cleanup_interval_seconds)),
                asyncio.create_task(_scheduled_messages_loop(stop_event, 5)),
                asyncio.create_task(_medication_worker_loop(stop_event, 15)),
                asyncio.create_task(redis_store.listen_ws_events(stop_event, ws_manager.deliver_local_batch)),
            ]
        )
    if tier in ("all", "high"):
        bg_tasks.append(asyncio.create_task(_reminder_worker_loop(stop_event, settings.task_check_interval_seconds)))
    try:
        yield
    finally:
        await ws_manager.disconnect_all_local()
        stop_event.set()
        for bg in bg_tasks:
            bg.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await bg
        await redis_store.disconnect()
        await db_manager.disconnect()
        logger.info("Shutdown complete")


def create_app(service_tier: str | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance (monolith or sensitivity tier)."""
    settings = get_settings()
    tier = (service_tier or settings.service_tier or "all").lower().strip()
    if tier not in ("all", "critical", "high", "medium"):
        tier = "all"

    app = FastAPI(title=f"{settings.app_name} [{tier.upper()}]", version="1.0.0", lifespan=lifespan)
    app.state.service_tier = tier
    app.add_middleware(GZipMiddleware, minimum_size=500)

    origins = settings.cors_origin_list
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=(origins != ["*"]),
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

    latency_tracker = _LatencyTracker()

    @app.middleware("http")
    async def observability_and_idempotency(request, call_next):
        start_ts = time.perf_counter()
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        request.state.request_id = req_id
        p = request.url.path

        # Idempotency-Key deduplication on POST /api/* mutations (prevents double-submit lag bugs)
        raw_idem = (request.headers.get("Idempotency-Key") or "").strip()
        idem_id = None
        if raw_idem and len(raw_idem) <= 128 and request.method.upper() == "POST" and p.startswith("/api/"):
            auth_hdr = request.headers.get("Authorization") or request.headers.get("Cookie") or "anon"
            auth_fp = hashlib.sha256(auth_hdr.encode("utf-8")).hexdigest()[:16]
            idem_id = hashlib.sha256(f"{p}:{auth_fp}:{raw_idem}".encode("utf-8")).hexdigest()
            cached = await redis_store.get_idempotent_response(idem_id)
            if cached is not None:
                dur_ms = (time.perf_counter() - start_ts) * 1000.0
                latency_tracker.record(dur_ms, int(cached.get("status_code", 200)))
                return JSONResponse(
                    content=cached.get("body"),
                    status_code=int(cached.get("status_code", 200)),
                    headers={
                        "X-Request-ID": req_id,
                        "X-Response-Time-Ms": f"{dur_ms:.2f}",
                        "X-Idempotent-Replay": "true",
                    },
                )
            acquired = await redis_store.acquire_idempotency_lock(idem_id, ttl_seconds=20)
            if not acquired:
                return JSONResponse(
                    content={"detail": "Duplicate request currently in progress"},
                    status_code=409,
                    headers={"X-Request-ID": req_id},
                )

        try:
            response = await call_next(request)
        except Exception:
            if idem_id:
                await redis_store.release_idempotency_lock(idem_id)
            dur_ms = (time.perf_counter() - start_ts) * 1000.0
            latency_tracker.record(dur_ms, 500)
            raise

        if idem_id:
            try:
                ct = (response.headers.get("content-type") or "").lower()
                if response.status_code < 500 and "application/json" in ct:
                    chunks = []
                    async for chunk in response.body_iterator:
                        chunks.append(chunk)
                    raw_body = b"".join(chunks)
                    parsed_body = json.loads(raw_body.decode("utf-8"))
                    await redis_store.set_idempotent_response(
                        idem_id,
                        {"status_code": response.status_code, "body": parsed_body},
                        ttl_seconds=300,
                    )
                    new_headers = dict(response.headers)
                    new_headers.pop("content-length", None)
                    response = Response(
                        content=raw_body,
                        status_code=response.status_code,
                        headers=new_headers,
                        media_type=response.media_type,
                    )
            except Exception:
                pass
            finally:
                await redis_store.release_idempotency_lock(idem_id)

        dur_ms = (time.perf_counter() - start_ts) * 1000.0
        latency_tracker.record(dur_ms, response.status_code)
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Response-Time-Ms"] = f"{dur_ms:.2f}"

        if p in ("/", "/login", "/login.html", "/welcome", "/welcome.html", "/share", "/share.html") or p.startswith(("/css/", "/js/")):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        elif p.startswith(("/static/", "/assets/")) and response.status_code == 200:
            response.headers.setdefault("Cache-Control", "public, max-age=604800")
        return response

    # Global exception handlers ensuring clean JSON + X-Request-ID without leaking tracebacks
    def _req_id_for(request: Request) -> str:
        return getattr(request.state, "request_id", None) or request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        req_id = _req_id_for(request)
        errs = exc.errors()
        summary_parts = []
        for item in errs[:3]:
            loc = ".".join(str(x) for x in (item.get("loc") or []) if x != "body")
            msg = str(item.get("msg") or "Invalid value")
            summary_parts.append(f"{loc}: {msg}" if loc else msg)
        detail = "; ".join(summary_parts) or "Validation failed"
        return JSONResponse(
            status_code=422,
            content={"detail": detail, "errors": errs, "request_id": req_id},
            headers={"X-Request-ID": req_id},
        )

    @app.exception_handler(InvalidId)
    async def invalid_object_id_handler(request: Request, _exc: InvalidId) -> JSONResponse:
        req_id = _req_id_for(request)
        return JSONResponse(
            status_code=400,
            content={"detail": "Invalid identifier format.", "request_id": req_id},
            headers={"X-Request-ID": req_id},
        )

    @app.exception_handler(DuplicateKeyError)
    async def duplicate_key_handler(request: Request, _exc: DuplicateKeyError) -> JSONResponse:
        req_id = _req_id_for(request)
        return JSONResponse(
            status_code=409,
            content={"detail": "A matching record already exists.", "request_id": req_id},
            headers={"X-Request-ID": req_id},
        )

    @app.exception_handler(PyMongoError)
    async def pymongo_exception_handler(request: Request, exc: PyMongoError) -> JSONResponse:
        req_id = _req_id_for(request)
        logging.getLogger("backend.app.db").warning("Database error [%s] %s %s: %s", req_id, request.method, request.url.path, exc)
        return JSONResponse(
            status_code=503,
            content={"detail": "Database temporarily unavailable. Please retry in a moment.", "request_id": req_id},
            headers={"X-Request-ID": req_id},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        req_id = _req_id_for(request)
        logging.getLogger("backend.app.errors").exception("Unhandled server exception [%s] %s %s", req_id, request.method, request.url.path, exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={"detail": f"An unexpected server error occurred. Reference: {req_id}", "request_id": req_id},
            headers={"X-Request-ID": req_id},
        )

    # API routers mounted by sensitivity tier (Critical / High / Medium / All)
    app.include_router(internal.router)
    if tier in ("all", "critical"):
        app.include_router(auth.router)
        app.include_router(users.router)
        app.include_router(reports.router)
        app.include_router(attachments.router)
        app.include_router(care_circles.router)
        app.include_router(share.router)

    if tier in ("all", "high"):
        app.include_router(clinician.router)
        app.include_router(clinician.extensions_router)
        app.include_router(symptoms.router)
        app.include_router(sos.router)
        app.include_router(agent.router)

    if tier in ("all", "medium"):
        app.include_router(treatments.router)
        app.include_router(activities.router)
        app.include_router(care_pack.router)
        app.include_router(hospital_ops.router)
        app.include_router(admin.router)
        app.include_router(conversations.router)
        app.include_router(search.router)
        app.include_router(messages.router)
        app.include_router(reactions.router)

    @app.get("/api/health", tags=["health"])
    async def health_check() -> dict[str, object]:
        mongo_ok = await db_manager.ping()
        return {
            "status": "ok" if mongo_ok else "degraded",
            "service_tier": tier,
            "encryption_at_rest": "AES-256-GCM",
            "mongodb": "connected" if mongo_ok else "disconnected",
            "redis": redis_store.status_label,
            "active_ws_connections": ws_manager.connection_count(),
            "online_users": len(ws_manager.online_user_ids()),
            "latency_ms": latency_tracker.snapshot(),
        }

    @app.get("/api/metrics", tags=["health"])
    async def runtime_metrics() -> dict[str, object]:
        """Expose live p50/p95/p99 latency and error counters for operations monitoring."""
        return {
            "service_tier": tier,
            "redis": redis_store.status_label,
            "latency_ms": latency_tracker.snapshot(),
            "active_ws_connections": ws_manager.connection_count(),
        }

    if tier in ("all", "medium"):
        @app.websocket("/ws")
        async def websocket_endpoint(websocket: WebSocket) -> None:
            await handle_websocket_connection(websocket)

    if tier == "all":
        frontend_dir = settings.frontend_dir
        if frontend_dir.is_dir():
            for subdir in ("css", "js", "assets", "static"):
                subpath = frontend_dir / subdir
                if subpath.is_dir():
                    app.mount(f"/{subdir}", StaticFiles(directory=str(subpath)), name=f"frontend_{subdir}")

            @app.get("/", include_in_schema=False)
            async def serve_index() -> FileResponse:
                return FileResponse(str(frontend_dir / "index.html"))

            @app.get("/login", include_in_schema=False)
            @app.get("/login.html", include_in_schema=False)
            async def serve_login() -> FileResponse:
                return FileResponse(str(frontend_dir / "login.html"))

            @app.get("/welcome", include_in_schema=False)
            @app.get("/welcome.html", include_in_schema=False)
            async def serve_welcome() -> FileResponse:
                return FileResponse(str(frontend_dir / "welcome.html"))

            @app.get("/share", include_in_schema=False)
            @app.get("/share.html", include_in_schema=False)
            async def serve_share() -> FileResponse:
                return FileResponse(str(frontend_dir / "share.html"))

    return app


app = create_app()
