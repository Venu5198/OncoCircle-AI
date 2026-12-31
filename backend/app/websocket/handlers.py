"""WebSocket endpoint and incoming client event dispatcher."""

import logging
from typing import Optional

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from backend.app.dependencies import portal_cookie_name, resolve_portal_role
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.app.repositories.message_repository import MessageRepository
from backend.app.repositories.user_repository import UserRepository
from backend.app.services.auth_service import AuthService
from backend.app.services.receipt_service import ReceiptService
from backend.app.utils import parse_object_id, utc_now
from backend.app.websocket.events import IncomingWSMessage, WSEventType
from backend.app.websocket.manager import ConnectionEntry, ws_manager

logger = logging.getLogger(__name__)


async def handle_websocket_connection(websocket: WebSocket) -> None:
    """Authenticate, enforce portal-role lock, sync offline messages, and process incoming WS frames."""
    portal_role = resolve_portal_role(websocket)
    token: Optional[str] = websocket.query_params.get("token")
    if not token:
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
    if not token:
        token = websocket.cookies.get(portal_cookie_name(portal_role))

    if not token:
        await websocket.close(code=4001, reason="Authentication required")
        return

    auth_service = AuthService()
    user_repo = UserRepository()
    user = await auth_service.validate_token(token)
    if user is None or not user.is_active:
        await websocket.close(code=4001, reason="Invalid or expired session")
        return
    if portal_role and (user.role or "patient") != portal_role:
        await websocket.close(code=4003, reason=f"Portal restricted to {portal_role}")
        return

    token_hash = auth_service.hash_token(token)
    user_id_str = str(user.id)
    entry, became_online = await ws_manager.connect(user_id_str, websocket, token_hash=token_hash)
    now = utc_now()
    await user_repo.update_last_seen(user.id, now)
    if became_online:
        await ws_manager.broadcast_presence(user_id_str, True, now)

    receipt_service = ReceiptService()
    try:
        # Deliver missed messages on connect/reconnect
        await receipt_service.sync_pending_deliveries_for_user(user.id, entry)

        while True:
            raw = await websocket.receive_json()
            try:
                msg = IncomingWSMessage.model_validate(raw)
            except ValidationError as exc:
                await ws_manager.send_to_connection(
                    entry,
                    WSEventType.ERROR,
                    {"detail": "Invalid WebSocket payload", "errors": exc.errors()},
                )
                continue

            fresh_user = await user_repo.get_by_id(user.id)
            valid_sess = (
                await user_repo.get_valid_session_by_hash(entry.token_hash)
                if entry.token_hash
                else None
            )
            if fresh_user is None or not fresh_user.is_active or (entry.token_hash and valid_sess is None):
                await ws_manager.send_to_connection(
                    entry, WSEventType.ERROR, {"detail": "Session revoked or account deactivated"}
                )
                try:
                    await websocket.close(code=4001, reason="Session revoked")
                except Exception:
                    pass
                break

            await _dispatch_client_event(entry, msg, receipt_service)

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("WebSocket error for user %s: %s", user_id_str, exc)
    finally:
        became_offline = await ws_manager.disconnect(user_id_str, entry.connection_id)
        if became_offline:
            offline_at = utc_now()
            await user_repo.update_last_seen(user.id, offline_at)
            await ws_manager.broadcast_presence(user_id_str, False, offline_at)


async def _dispatch_client_event(
    entry: ConnectionEntry,
    msg: IncomingWSMessage,
    receipt_service: ReceiptService,
) -> None:
    conv_repo = ConversationRepository()
    msg_repo = MessageRepository()
    user_oid = parse_object_id(entry.user_id, "user_id")

    if msg.event == WSEventType.PING:
        await ws_manager.refresh_connection(entry.user_id, entry.connection_id)
        await ws_manager.send_to_connection(entry, WSEventType.PONG, {})
        return

    if msg.event == WSEventType.CONVERSATION_ACTIVE:
        cid = msg.data.get("conversation_id")
        if cid is not None:
            conv_oid = parse_object_id(str(cid), "conversation_id")
            conv = await conv_repo.get_by_id(conv_oid)
            if conv is None or user_oid not in conv.member_ids:
                await ws_manager.send_to_connection(
                    entry, WSEventType.ERROR, {"detail": "Forbidden conversation"}
                )
                return
            await ws_manager.set_active_conversation(entry.user_id, entry.connection_id, str(conv_oid))
        else:
            await ws_manager.set_active_conversation(entry.user_id, entry.connection_id, None)
        return

    if msg.event in (WSEventType.TYPING_STARTED, WSEventType.TYPING_STOPPED):
        cid = msg.data.get("conversation_id")
        if not cid:
            return
        try:
            conv_oid = parse_object_id(str(cid), "conversation_id")
        except Exception:
            return
        conv = await conv_repo.get_by_id(conv_oid)
        if conv is None or user_oid not in conv.member_ids:
            return
        member_ids = [str(mid) for mid in conv.member_ids]
        await ws_manager.broadcast_to_users(
            member_ids,
            msg.event,
            {"conversation_id": str(conv_oid), "user_id": entry.user_id},
            exclude_user_id=entry.user_id,
        )
        return

    if msg.event == WSEventType.MESSAGE_DELIVERED:
        raw_ids = msg.data.get("message_ids") or []
        if msg.data.get("message_id"):
            raw_ids = [msg.data["message_id"]]
        valid_oids = []
        for raw_id in raw_ids:
            try:
                valid_oids.append(parse_object_id(str(raw_id), "message_id"))
            except Exception:
                continue
        if valid_oids:
            await receipt_service.acknowledge_delivery(user_oid, valid_oids)
        return

    if msg.event == WSEventType.MESSAGE_READ:
        cid = msg.data.get("conversation_id")
        if not cid:
            return
        try:
            conv_oid = parse_object_id(str(cid), "conversation_id")
        except Exception:
            return
        last_read_id_raw = msg.data.get("last_read_message_id")
        last_read_oid = None
        if last_read_id_raw:
            try:
                last_read_oid = parse_object_id(str(last_read_id_raw), "last_read_message_id")
            except Exception:
                last_read_oid = None
        await receipt_service.acknowledge_read(user_oid, conv_oid, last_read_oid)
        return

    if msg.event in (
        WSEventType.CALL_OFFER,
        WSEventType.CALL_ANSWER,
        WSEventType.CALL_ICE,
        WSEventType.CALL_HANGUP,
        WSEventType.CALL_REJECT,
    ):
        cid = msg.data.get("conversation_id")
        if not cid:
            return
        try:
            conv_oid = parse_object_id(str(cid), "conversation_id")
        except Exception:
            return
        conv = await conv_repo.get_by_id(conv_oid)
        if conv is None or user_oid not in conv.member_ids or conv.type != "private":
            await ws_manager.send_to_connection(
                entry, WSEventType.ERROR, {"detail": "Calls are only allowed in authorized private chats"}
            )
            return
        if msg.event == WSEventType.CALL_OFFER:
            other_online = False
            for mid in conv.member_ids:
                if str(mid) != entry.user_id and await ws_manager.is_user_online_async(str(mid)):
                    other_online = True
                    break
            if not other_online:
                await ws_manager.send_to_connection(
                    entry,
                    WSEventType.CALL_REJECT,
                    {"conversation_id": str(conv_oid), "reason": "offline"},
                )
                return
        caller = await UserRepository().get_by_id(user_oid)
        payload = dict(msg.data)
        payload["conversation_id"] = str(conv_oid)
        payload["from_user_id"] = entry.user_id
        payload["from_display_name"] = caller.display_name if caller else "User"
        await ws_manager.broadcast_to_users(
            [str(mid) for mid in conv.member_ids],
            msg.event,
            payload,
            exclude_user_id=entry.user_id,
        )
