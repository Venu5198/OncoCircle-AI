"""Async Redis client wrapper with Pub/Sub support and in-memory TTL fallback.

Uses `redis.asyncio` when `REDIS_URL` is configured and reachable, and falls back
transparently to a process-local TTL store in unit tests or offline dev runs so
features relying on OTP TTL, atomic counters, and caching never fail unexpectedly.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Awaitable, Callable, Iterable, Optional

from backend.app.config import Settings

logger = logging.getLogger(__name__)

WS_PUBSUB_CHANNEL = "oncocircle:ws:events"
PRESENCE_ZUSERS_KEY = "presence:online_zusers"


class _FallbackStore:
    """Thread/async-safe in-memory TTL store used when Redis is unset or offline."""

    def __init__(self) -> None:
        self._kv: dict[str, tuple[str, Optional[float]]] = {}
        self._lock = asyncio.Lock()

    def _purge_if_expired(self, key: str) -> None:
        entry = self._kv.get(key)
        if entry is not None and entry[1] is not None and time.monotonic() >= entry[1]:
            self._kv.pop(key, None)

    async def get(self, key: str) -> Optional[str]:
        async with self._lock:
            self._purge_if_expired(key)
            entry = self._kv.get(key)
            return entry[0] if entry is not None else None

    async def set(self, key: str, value: str, ex: Optional[int] = None) -> None:
        async with self._lock:
            exp = time.monotonic() + ex if ex and ex > 0 else None
            self._kv[key] = (value, exp)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._kv.pop(key, None)

    async def ttl(self, key: str) -> int:
        async with self._lock:
            self._purge_if_expired(key)
            entry = self._kv.get(key)
            if entry is None:
                return -2
            if entry[1] is None:
                return -1
            return max(0, int(entry[1] - time.monotonic()))

    async def incr_seeded(self, key: str, seed: int = 0) -> int:
        async with self._lock:
            self._purge_if_expired(key)
            entry = self._kv.get(key)
            cur = int(entry[0]) if entry is not None else seed
            nxt = cur + 1
            self._kv[key] = (str(nxt), entry[1] if entry is not None else None)
            return nxt

    async def clear(self) -> None:
        async with self._lock:
            self._kv.clear()


class RedisStore:
    """Singleton coordinator for Redis cache, TTL secrets, atomic sequences, and WS Pub/Sub."""

    def __init__(self) -> None:
        self._client: Any = None
        self._connected: bool = False
        self._fallback = _FallbackStore()
        self._instance_id = uuid.uuid4().hex[:10]

    @property
    def is_connected(self) -> bool:
        return bool(self._connected and self._client is not None)

    @property
    def status_label(self) -> str:
        return "connected" if self.is_connected else "fallback"

    async def connect(self, settings: Settings) -> None:
        url = (settings.redis_url or "").strip()
        if not url:
            self._client = None
            self._connected = False
            return
        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(url, decode_responses=True, socket_connect_timeout=2.5)
            await client.ping()
            self._client = client
            self._connected = True
            logger.info("Connected to Redis at %s", url)
        except Exception as exc:
            logger.warning("Redis unavailable (%s) — running with local TTL fallback", exc)
            self._client = None
            self._connected = False

    async def disconnect(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:
                pass
        self._client = None
        self._connected = False

    async def ping(self) -> bool:
        if not self.is_connected:
            return False
        try:
            return bool(await self._client.ping())
        except Exception:
            self._connected = False
            return False

    async def get_json(self, key: str) -> Optional[Any]:
        raw: Optional[str] = None
        if self.is_connected:
            try:
                raw = await self._client.get(key)
            except Exception:
                raw = None
        if raw is None:
            raw = await self._fallback.get(key)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    async def set_json(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        payload = json.dumps(value, default=str)
        if self.is_connected:
            try:
                await self._client.set(key, payload, ex=ttl_seconds)
                return
            except Exception as exc:
                logger.debug("Redis set_json failed (%s), using fallback", exc)
        await self._fallback.set(key, payload, ex=ttl_seconds)

    async def delete(self, *keys: str) -> None:
        clean = [k for k in keys if k]
        if not clean:
            return
        if self.is_connected:
            try:
                await self._client.delete(*clean)
            except Exception:
                pass
        for k in clean:
            await self._fallback.delete(k)

    async def ttl(self, key: str) -> int:
        if self.is_connected:
            try:
                val = int(await self._client.ttl(key))
                if val != -2:
                    return val
            except Exception:
                pass
        return await self._fallback.ttl(key)

    async def next_sequence(self, key: str, seed: int = 0) -> int:
        """Atomically increment a named sequence, seeding from existing DB count if uninitialized."""
        if self.is_connected:
            try:
                if seed > 0:
                    await self._client.set(key, str(seed), nx=True)
                return int(await self._client.incr(key))
            except Exception as exc:
                logger.debug("Redis next_sequence failed (%s), using fallback", exc)
        return await self._fallback.incr_seeded(key, seed=seed)

    async def check_rate_limit(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        """Fixed-window atomic Redis counter shared across all workers.

        Returns (allowed, remaining_attempts). When Redis is unavailable, returns (True, max_requests)
        so the caller can enforce its local in-process limiter seamlessly.
        """
        if not self.is_connected:
            return True, max_requests
        redis_key = f"rl:{key}"
        try:
            count = int(await self._client.incr(redis_key))
            if count == 1:
                await self._client.expire(redis_key, max(1, int(window_seconds)))
            remaining = max(0, max_requests - count)
            return count <= max_requests, remaining
        except Exception as exc:
            logger.debug("Redis check_rate_limit failed (%s), using fallback", exc)
            return True, max_requests

    async def acquire_idempotency_lock(self, key: str, ttl_seconds: int = 20) -> bool:
        """Acquire a short NX lock for an in-flight idempotent request."""
        if self.is_connected:
            try:
                return bool(await self._client.set(f"idem_lock:{key}", "1", nx=True, ex=ttl_seconds))
            except Exception:
                return True
        existing = await self._fallback.get(f"idem_lock:{key}")
        if existing:
            return False
        await self._fallback.set(f"idem_lock:{key}", "1", ex=ttl_seconds)
        return True

    async def release_idempotency_lock(self, key: str) -> None:
        await self.delete(f"idem_lock:{key}")

    async def get_idempotent_response(self, key: str) -> Optional[dict[str, Any]]:
        return await self.get_json(f"idem_res:{key}")

    async def set_idempotent_response(self, key: str, payload: dict[str, Any], ttl_seconds: int = 300) -> None:
        await self.set_json(f"idem_res:{key}", payload, ttl_seconds=ttl_seconds)

    async def register_ws_connection(
        self, user_id: str, connection_id: str, ttl_seconds: int = 90
    ) -> Optional[bool]:
        """Register an active WebSocket connection in Redis. Returns became_online, or None if Redis is off."""
        if not self.is_connected:
            return None
        now = time.time()
        exp = now + max(15, int(ttl_seconds))
        zkey = f"presence:zconns:{user_id}"
        try:
            await self._client.zremrangebyscore(zkey, "-inf", now)
            prev_count = int(await self._client.zcard(zkey))
            await self._client.zadd(zkey, {connection_id: exp})
            await self._client.expire(zkey, max(30, int(ttl_seconds) + 30))
            await self._client.zadd(PRESENCE_ZUSERS_KEY, {str(user_id): exp})
            return prev_count == 0
        except Exception as exc:
            logger.debug("Redis register_ws_connection failed (%s)", exc)
            return None

    async def refresh_ws_connection(
        self, user_id: str, connection_id: str, ttl_seconds: int = 90
    ) -> None:
        """Extend the TTL for an active WebSocket connection on heartbeat/ping."""
        if not self.is_connected:
            return
        now = time.time()
        exp = now + max(15, int(ttl_seconds))
        zkey = f"presence:zconns:{user_id}"
        try:
            await self._client.zadd(zkey, {connection_id: exp})
            await self._client.expire(zkey, max(30, int(ttl_seconds) + 30))
            await self._client.zadd(PRESENCE_ZUSERS_KEY, {str(user_id): exp})
        except Exception as exc:
            logger.debug("Redis refresh_ws_connection failed (%s)", exc)

    async def unregister_ws_connection(self, user_id: str, connection_id: str) -> Optional[bool]:
        """Remove a WebSocket connection from Redis. Returns became_offline, or None if Redis is off."""
        if not self.is_connected:
            return None
        now = time.time()
        zkey = f"presence:zconns:{user_id}"
        try:
            await self._client.zrem(zkey, connection_id)
            await self._client.zremrangebyscore(zkey, "-inf", now)
            top = await self._client.zrange(zkey, -1, -1, withscores=True)
            if not top:
                await self._client.zrem(PRESENCE_ZUSERS_KEY, str(user_id))
                await self._client.delete(zkey)
                return True
            max_exp = float(top[0][1])
            await self._client.zadd(PRESENCE_ZUSERS_KEY, {str(user_id): max_exp})
            return False
        except Exception as exc:
            logger.debug("Redis unregister_ws_connection failed (%s)", exc)
            return None

    async def get_online_user_ids(self) -> Optional[set[str]]:
        """Return currently online user IDs from Redis, or None if Redis is off."""
        if not self.is_connected:
            return None
        now = time.time()
        try:
            await self._client.zremrangebyscore(PRESENCE_ZUSERS_KEY, "-inf", now)
            raw = await self._client.zrange(PRESENCE_ZUSERS_KEY, 0, -1)
            return {str(uid) for uid in raw if uid}
        except Exception as exc:
            logger.debug("Redis get_online_user_ids failed (%s)", exc)
            return None

    async def is_user_online(self, user_id: str) -> Optional[bool]:
        """Check whether user_id has at least one non-expired WebSocket in Redis."""
        if not self.is_connected:
            return None
        now = time.time()
        zkey = f"presence:zconns:{user_id}"
        try:
            await self._client.zremrangebyscore(zkey, "-inf", now)
            return int(await self._client.zcard(zkey)) > 0
        except Exception as exc:
            logger.debug("Redis is_user_online failed (%s)", exc)
            return None

    async def publish_ws_event(self, user_ids: Iterable[str], event: str, data: dict[str, Any]) -> bool:
        """Publish a WebSocket delivery batch over Redis Pub/Sub. Returns True when dispatched."""
        targets = [str(uid) for uid in user_ids if uid]
        if not targets or not self.is_connected:
            return False
        try:
            msg = json.dumps(
                {
                    "origin": self._instance_id,
                    "user_ids": targets,
                    "event": event,
                    "data": data,
                },
                default=str,
            )
            await self._client.publish(WS_PUBSUB_CHANNEL, msg)
            return True
        except Exception as exc:
            logger.debug("Redis WS publish failed (%s)", exc)
            return False

    async def listen_ws_events(
        self,
        stop_event: asyncio.Event,
        deliver_fn: Callable[[list[str], str, dict[str, Any]], Awaitable[None]],
    ) -> None:
        """Subscribe to Redis WS Pub/Sub channel and deliver events to local sockets."""
        while not stop_event.is_set():
            if not self.is_connected:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    continue
                break
            pubsub = None
            try:
                pubsub = self._client.pubsub()
                await pubsub.subscribe(WS_PUBSUB_CHANNEL)
                while not stop_event.is_set():
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if message and message.get("type") == "message":
                        try:
                            payload = json.loads(message["data"])
                            user_ids = [str(u) for u in payload.get("user_ids") or []]
                            event = str(payload.get("event") or "")
                            data = payload.get("data") or {}
                            if user_ids and event:
                                await deliver_fn(user_ids, event, data)
                        except Exception as exc:
                            logger.debug("Redis WS Pub/Sub payload error: %s", exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Redis WS Pub/Sub listener reconnecting after error: %s", exc)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    continue
            finally:
                if pubsub is not None:
                    try:
                        await pubsub.aclose()
                    except Exception:
                        pass


redis_store = RedisStore()
