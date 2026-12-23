"""In-memory single-process WebSocket connection manager.

Note on scaling:
This manager maintains active WebSocket connections in memory within a single
Uvicorn worker process. For multi-worker or multi-node deployments, replace the
in-memory broadcast fan-out with a Redis Pub/Sub (or NATS) broker so events
published by one worker reach connections held by other workers.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from fastapi import WebSocket

from backend.app.websocket.events import WSEventType, build_event_envelope

logger = logging.getLogger(__name__)


@dataclass
class ConnectionEntry:
    """Represents one authenticated WebSocket client connection."""

    connection_id: str
    user_id: str
    websocket: WebSocket
    active_conversation_id: Optional[str] = None
    connected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class WebSocketManager:
    """Tracks multi-device WebSocket connections per user and broadcasts events."""

    def __init__(self) -> None:
        self._connections: dict[str, dict[str, ConnectionEntry]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, user_id: str, websocket: WebSocket) -> tuple[ConnectionEntry, bool]:
        """Accept and register a connection. Returns (entry, became_online)."""
        await websocket.accept()
        connection_id = uuid.uuid4().hex
        entry = ConnectionEntry(connection_id=connection_id, user_id=user_id, websocket=websocket)
        async with self._lock:
            user_map = self._connections.setdefault(user_id, {})
            became_online = len(user_map) == 0
            user_map[connection_id] = entry
        return entry, became_online

    async def disconnect(self, user_id: str, connection_id: str) -> bool:
        """Remove a connection. Returns True if the user now has zero connections."""
        async with self._lock:
            user_map = self._connections.get(user_id)
            if not user_map:
                return False
            user_map.pop(connection_id, None)
            if len(user_map) == 0:
                self._connections.pop(user_id, None)
                return True
            return False

    async def set_active_conversation(
        self, user_id: str, connection_id: str, conversation_id: Optional[str]
    ) -> None:
        """Update which conversation a specific connection currently has open."""
        async with self._lock:
            entry = self._connections.get(user_id, {}).get(connection_id)
            if entry is not None:
                entry.active_conversation_id = conversation_id

    def is_user_online(self, user_id: str) -> bool:
        """Return True if the user currently holds at least one active WebSocket."""
        return bool(self._connections.get(user_id))

    def online_user_ids(self) -> set[str]:
        """Return a snapshot of currently connected user IDs."""
        return {uid for uid, conns in self._connections.items() if conns}

    def connection_count(self) -> int:
        """Return total active WebSocket connections across all users."""
        return sum(len(conns) for conns in self._connections.values())

    async def _send_to_entry(self, entry: ConnectionEntry, payload: dict[str, Any]) -> bool:
        try:
            await entry.websocket.send_json(payload)
            return True
        except Exception:
            logger.debug("Removing stale WebSocket connection %s for user %s", entry.connection_id, entry.user_id)
            return False

    async def send_to_user(
        self, user_id: str, event: str, data: dict[str, Any], *, _skip_remote_bridge: bool = False
    ) -> None:
        """Send an event to all active devices/tabs of a single user (via Redis Pub/Sub or REST bridge)."""
        if not _skip_remote_bridge:
            from backend.app.config import get_settings
            from backend.app.database.redis_store import redis_store
            from backend.app.services.service_client import InternalServiceClient

            settings = get_settings()
            if settings.service_tier in ("critical", "high", "medium") and redis_store.is_connected:
                published = await redis_store.publish_ws_event([user_id], event, data)
                if published:
                    return
            if settings.ops_chat_url.strip() and settings.service_tier in ("critical", "high"):
                await InternalServiceClient(settings).dispatch_ws_events([user_id], event, data)
                return

        async with self._lock:
            entries = list(self._connections.get(user_id, {}).values())
        if not entries:
            return
        envelope = build_event_envelope(event, data)
        results = await asyncio.gather(*(self._send_to_entry(e, envelope) for e in entries), return_exceptions=False)
        stale = [e.connection_id for e, ok in zip(entries, results) if not ok]
        if stale:
            async with self._lock:
                user_map = self._connections.get(user_id)
                if user_map:
                    for cid in stale:
                        user_map.pop(cid, None)
                    if not user_map:
                        self._connections.pop(user_id, None)

    async def send_to_connection(self, entry: ConnectionEntry, event: str, data: dict[str, Any]) -> None:
        """Send an event to one specific WebSocket connection."""
        envelope = build_event_envelope(event, data)
        ok = await self._send_to_entry(entry, envelope)
        if not ok:
            await self.disconnect(entry.user_id, entry.connection_id)

    async def broadcast_to_users(
        self,
        user_ids: Iterable[str],
        event: str,
        data: dict[str, Any],
        exclude_user_id: Optional[str] = None,
    ) -> None:
        """Send an event to all connected devices of the specified users."""
        targets = {uid for uid in user_ids if uid != exclude_user_id}
        if not targets:
            return
        from backend.app.config import get_settings
        from backend.app.database.redis_store import redis_store
        from backend.app.services.service_client import InternalServiceClient

        settings = get_settings()
        if settings.service_tier in ("critical", "high", "medium") and redis_store.is_connected:
            published = await redis_store.publish_ws_event(targets, event, data)
            if published:
                return
        if settings.ops_chat_url.strip() and settings.service_tier in ("critical", "high"):
            await InternalServiceClient(settings).dispatch_ws_events(targets, event, data)
            return
        await asyncio.gather(*(self.send_to_user(uid, event, data, _skip_remote_bridge=True) for uid in targets))

    async def deliver_local_batch(self, user_ids: Iterable[str], event: str, data: dict[str, Any]) -> None:
        """Deliver an incoming Redis Pub/Sub event batch strictly to sockets held by this worker."""
        targets = {str(uid) for uid in user_ids if uid}
        if not targets:
            return
        await asyncio.gather(*(self.send_to_user(uid, event, data, _skip_remote_bridge=True) for uid in targets))

    async def broadcast_presence(self, user_id: str, is_online: bool, last_seen: datetime) -> None:
        """Broadcast user.online or user.offline to all connected users."""
        async with self._lock:
            all_users = list(self._connections.keys())
        event = WSEventType.USER_ONLINE if is_online else WSEventType.USER_OFFLINE
        data = {
            "user_id": user_id,
            "is_online": is_online,
            "last_seen": last_seen.isoformat(),
        }
        await self.broadcast_to_users(all_users, event, data)


ws_manager = WebSocketManager()
