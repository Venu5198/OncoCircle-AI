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
    token_hash: Optional[str] = None
    active_conversation_id: Optional[str] = None
    connected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class WebSocketManager:
    """Tracks multi-device WebSocket connections per user and broadcasts events."""

    def __init__(self) -> None:
        self._connections: dict[str, dict[str, ConnectionEntry]] = {}
        self._lock = asyncio.Lock()

    async def connect(
        self, user_id: str, websocket: WebSocket, *, token_hash: Optional[str] = None
    ) -> tuple[ConnectionEntry, bool]:
        """Accept and register a connection. Returns (entry, became_online)."""
        from backend.app.database.redis_store import redis_store

        await websocket.accept()
        connection_id = uuid.uuid4().hex
        entry = ConnectionEntry(
            connection_id=connection_id,
            user_id=user_id,
            websocket=websocket,
            token_hash=token_hash,
        )
        async with self._lock:
            user_map = self._connections.setdefault(user_id, {})
            local_became_online = len(user_map) == 0
            user_map[connection_id] = entry
        remote_became_online = await redis_store.register_ws_connection(user_id, connection_id)
        became_online = local_became_online if remote_became_online is None else remote_became_online
        return entry, became_online

    async def disconnect(self, user_id: str, connection_id: str) -> bool:
        """Remove a connection. Returns True if the user now has zero connections across the cluster."""
        from backend.app.database.redis_store import redis_store

        async with self._lock:
            user_map = self._connections.get(user_id)
            if not user_map:
                return False
            user_map.pop(connection_id, None)
            local_became_offline = False
            if len(user_map) == 0:
                self._connections.pop(user_id, None)
                local_became_offline = True
        remote_became_offline = await redis_store.unregister_ws_connection(user_id, connection_id)
        return local_became_offline if remote_became_offline is None else remote_became_offline

    async def refresh_connection(self, user_id: str, connection_id: str) -> None:
        """Refresh heartbeat TTL for an active connection in shared Redis presence."""
        from backend.app.database.redis_store import redis_store

        await redis_store.refresh_ws_connection(user_id, connection_id)

    async def disconnect_all_local(self) -> None:
        """Unregister all sockets held by this worker during graceful shutdown."""
        from backend.app.database.redis_store import redis_store

        async with self._lock:
            pairs = [(uid, cid) for uid, conns in self._connections.items() for cid in conns.keys()]
            self._connections.clear()
        for uid, cid in pairs:
            await redis_store.unregister_ws_connection(uid, cid)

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
        """Return a snapshot of currently connected local user IDs."""
        return {uid for uid, conns in self._connections.items() if conns}

    async def get_all_online_user_ids(self) -> set[str]:
        """Return online user IDs across all workers/services (Redis ZSET + local union)."""
        from backend.app.database.redis_store import redis_store

        local = self.online_user_ids()
        remote = await redis_store.get_online_user_ids()
        return (local | remote) if remote is not None else local

    async def is_user_online_async(self, user_id: str) -> bool:
        """Check whether user_id is online locally or in shared Redis presence."""
        from backend.app.database.redis_store import redis_store

        if self.is_user_online(user_id):
            return True
        remote = await redis_store.is_user_online(user_id)
        return bool(remote)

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

    async def clear_active_conversation_for_user(self, user_id: str, conversation_ids: set[str]) -> None:
        """Clear active_conversation_id on any socket where a removed user was viewing those rooms."""
        if not conversation_ids:
            return
        async with self._lock:
            for entry in self._connections.get(user_id, {}).values():
                if entry.active_conversation_id in conversation_ids:
                    entry.active_conversation_id = None

    async def _disconnect_local_user(self, user_id: str, code: int = 4001, reason: str = "Session revoked") -> None:
        from backend.app.database.redis_store import redis_store

        async with self._lock:
            user_map = self._connections.pop(user_id, None)
        if not user_map:
            return
        became_offline = False
        for cid, entry in user_map.items():
            try:
                await entry.websocket.close(code=code, reason=reason)
            except Exception:
                pass
            remote_off = await redis_store.unregister_ws_connection(user_id, cid)
            if remote_off is True:
                became_offline = True
        if became_offline or not redis_store.is_connected:
            await self.broadcast_presence(user_id, False, datetime.now(timezone.utc))

    async def disconnect_user(self, user_id: str, code: int = 4001, reason: str = "Session revoked") -> None:
        """Force-close all active WebSockets for a user locally and across workers via Redis Pub/Sub."""
        from backend.app.database.redis_store import redis_store

        await self._disconnect_local_user(user_id, code=code, reason=reason)
        if redis_store.is_connected:
            await redis_store.publish_ws_event([user_id], "__ws.disconnect__", {"code": code, "reason": reason})

    async def deliver_local_batch(self, user_ids: Iterable[str], event: str, data: dict[str, Any]) -> None:
        """Deliver an incoming Redis Pub/Sub event batch strictly to sockets held by this worker."""
        raw_targets = {str(uid) for uid in user_ids if uid}
        if not raw_targets:
            return
        if event == "__ws.disconnect__":
            code = int(data.get("code", 4001))
            reason = str(data.get("reason", "Session revoked"))
            await asyncio.gather(*(self._disconnect_local_user(uid, code=code, reason=reason) for uid in raw_targets))
            return
        if "*" in raw_targets:
            async with self._lock:
                targets = set(self._connections.keys())
        else:
            targets = raw_targets
        if not targets:
            return
        await asyncio.gather(*(self.send_to_user(uid, event, data, _skip_remote_bridge=True) for uid in targets))

    async def broadcast_presence(self, user_id: str, is_online: bool, last_seen: datetime) -> None:
        """Broadcast user.online or user.offline to all connected users across all workers."""
        from backend.app.config import get_settings
        from backend.app.database.redis_store import redis_store

        event = WSEventType.USER_ONLINE if is_online else WSEventType.USER_OFFLINE
        data = {
            "user_id": user_id,
            "is_online": is_online,
            "last_seen": last_seen.isoformat(),
        }
        settings = get_settings()
        if settings.service_tier in ("critical", "high", "medium") and redis_store.is_connected:
            if await redis_store.publish_ws_event(["*"], event, data):
                return
        async with self._lock:
            all_users = list(self._connections.keys())
        await self.broadcast_to_users(all_users, event, data)


ws_manager = WebSocketManager()
