"""FastAPI application factory, lifespan management, background cleanup, and static frontend."""

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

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


def configure_logging(level_name: str) -> None:
    """Configure structured logging without leaking secrets."""
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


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
    configure_logging(settings.log_level)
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

    @app.middleware("http")
    async def no_stale_static_cache(request, call_next):
        response = await call_next(request)
        p = request.url.path
        if p in ("/", "/login", "/login.html", "/welcome", "/welcome.html", "/share", "/share.html") or p.startswith(("/css/", "/js/")):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        elif p.startswith(("/static/", "/assets/")) and response.status_code == 200:
            response.headers.setdefault("Cache-Control", "public, max-age=604800")
        return response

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
