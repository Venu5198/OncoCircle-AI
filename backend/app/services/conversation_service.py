"""Conversation creation, membership, settings, and unread tracking service."""

from typing import Optional

from beanie import PydanticObjectId
from fastapi import HTTPException, status
from pymongo.errors import DuplicateKeyError

from backend.app.models.conversation import Conversation, MemberReadState
from backend.app.models.user import User
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.app.repositories.message_repository import MessageRepository
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.conversation import (
    ConversationMemberOut,
    ConversationOut,
    ConversationSettingsRequest,
    CreateConversationRequest,
)
from backend.app.services.auth_service import AuthService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager


class ConversationService:
    """Encapsulates conversation lifecycle, permissions, and unread state."""

    def __init__(self) -> None:
        self.conv_repo = ConversationRepository()
        self.user_repo = UserRepository()
        self.msg_repo = MessageRepository()
        self.auth_service = AuthService()

    async def require_member(self, conversation_id: PydanticObjectId, user_id: PydanticObjectId) -> Conversation:
        conv = await self.conv_repo.get_by_id(conversation_id)
        if conv is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
        if user_id not in conv.member_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this conversation")
        return conv

    async def to_conversation_out(
        self,
        conv: Conversation,
        viewer_id: PydanticObjectId,
        users_by_id: Optional[dict[PydanticObjectId, User]] = None,
        hidden_ids: Optional[set[PydanticObjectId]] = None,
        online_ids: Optional[set[str]] = None,
    ) -> ConversationOut:
        if users_by_id is None:
            users = await self.user_repo.get_by_ids(conv.member_ids)
            users_by_id = {u.id: u for u in users}
        if hidden_ids is None:
            hidden_ids = await self.msg_repo.get_hidden_message_ids_for_user(viewer_id)
        if online_ids is None:
            online_ids = await ws_manager.get_all_online_user_ids()

        admin_set = set(conv.admin_ids)
        members: list[ConversationMemberOut] = []
        for mid in conv.member_ids:
            u = users_by_id.get(mid)
            if u is not None:
                members.append(
                    ConversationMemberOut(
                        user=self.auth_service.to_user_summary(u, online_ids=online_ids),
                        is_admin=(mid in admin_set),
                    )
                )

        viewer_state = conv.member_states.get(str(viewer_id))
        last_read_at = ensure_utc(viewer_state.last_read_at) if viewer_state else None
        marked_unread = viewer_state.marked_unread if viewer_state else False
        unread_count = await self.msg_repo.count_unread_since(conv.id, viewer_id, last_read_at, hidden_ids)
        if marked_unread and unread_count == 0:
            unread_count = 1

        return ConversationOut(
            id=str(conv.id),
            type=conv.type,
            room_type=getattr(conv, "room_type", conv.type),
            care_circle_id=str(conv.care_circle_id) if getattr(conv, "care_circle_id", None) else None,
            name=conv.name,
            avatar=conv.avatar,
            created_by=str(conv.created_by),
            disappearing_seconds=conv.disappearing_seconds,
            members=members,
            last_message_id=str(conv.last_message_id) if conv.last_message_id else None,
            last_message_at=ensure_utc(conv.last_message_at),
            last_message_preview=conv.last_message_preview,
            unread_count=unread_count,
            marked_unread=marked_unread,
            created_at=ensure_utc(conv.created_at) or utc_now(),
            updated_at=ensure_utc(conv.updated_at) or utc_now(),
        )

    async def list_conversations(self, current_user: User) -> list[ConversationOut]:
        convs = await self.conv_repo.list_for_user(current_user.id)
        all_member_ids = {mid for c in convs for mid in c.member_ids}
        users = await self.user_repo.get_by_ids(all_member_ids)
        users_by_id = {u.id: u for u in users}
        hidden_ids = await self.msg_repo.get_hidden_message_ids_for_user(current_user.id)
        online_ids = await ws_manager.get_all_online_user_ids()
        return [
            await self.to_conversation_out(
                c, current_user.id, users_by_id=users_by_id, hidden_ids=hidden_ids, online_ids=online_ids
            )
            for c in convs
        ]

    async def get_conversation(self, conversation_id_str: str, current_user: User) -> ConversationOut:
        conv_oid = parse_object_id(conversation_id_str, "conversation_id")
        conv = await self.require_member(conv_oid, current_user.id)
        return await self.to_conversation_out(conv, current_user.id)

    async def create_conversation(self, current_user: User, payload: CreateConversationRequest) -> ConversationOut:
        target_oids: list[PydanticObjectId] = []
        for raw_id in payload.member_ids:
            oid = parse_object_id(raw_id, "member_id")
            if oid not in target_oids:
                target_oids.append(oid)

        if current_user.id not in target_oids:
            target_oids.insert(0, current_user.id)

        users = await self.user_repo.get_by_ids(target_oids)
        active_users = {u.id: u for u in users if u.is_active}
        if len(active_users) != len(target_oids):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more target users not found")

        now = utc_now()

        if payload.type == "private":
            other_ids = [uid for uid in target_oids if uid != current_user.id]
            if len(other_ids) != 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Private conversation must include exactly one other user",
                )
            pair_sorted = sorted([str(current_user.id), str(other_ids[0])])
            pair_key = f"{pair_sorted[0]}:{pair_sorted[1]}"
            existing = await self.conv_repo.get_private_by_pair_key(pair_key)
            if existing is not None:
                return await self.to_conversation_out(existing, current_user.id, users_by_id=active_users)

            conv = Conversation(
                type="private",
                name=None,
                member_ids=target_oids,
                admin_ids=target_oids,
                created_by=current_user.id,
                private_pair_key=pair_key,
                member_states={
                    str(uid): MemberReadState(last_read_at=now, marked_unread=False) for uid in target_oids
                },
                created_at=now,
                updated_at=now,
            )
            try:
                await self.conv_repo.create(conv)
            except DuplicateKeyError:
                existing = await self.conv_repo.get_private_by_pair_key(pair_key)
                if existing is not None:
                    return await self.to_conversation_out(existing, current_user.id, users_by_id=active_users)
                raise
        else:
            if not payload.name:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Group conversation requires a name",
                )
            if len(target_oids) < 2:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Group conversation requires at least two members",
                )
            conv = Conversation(
                type="group",
                room_type="group",
                name=payload.name,
                member_ids=target_oids,
                admin_ids=[current_user.id],
                created_by=current_user.id,
                private_pair_key=None,
                member_states={
                    str(uid): MemberReadState(last_read_at=now, marked_unread=False) for uid in target_oids
                },
                created_at=now,
                updated_at=now,
            )
            await self.conv_repo.create(conv)

        # Notify all members so the new conversation appears immediately in their sidebar
        for uid in conv.member_ids:
            out = await self.to_conversation_out(conv, uid, users_by_id=active_users)
            await ws_manager.send_to_user(str(uid), WSEventType.CONVERSATION_UPDATED, out.model_dump(mode="json"))

        return await self.to_conversation_out(conv, current_user.id, users_by_id=active_users)

    async def add_member(self, conversation_id_str: str, current_user: User, target_user_id_str: str) -> ConversationOut:
        conv_oid = parse_object_id(conversation_id_str, "conversation_id")
        target_oid = parse_object_id(target_user_id_str, "user_id")
        conv = await self.require_member(conv_oid, current_user.id)

        if conv.type != "group":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot add members to private chats")
        if getattr(conv, "room_type", "private") in ("clinical", "family"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Clinical and Family rooms are managed via Care Circle team membership",
            )
        if current_user.id not in conv.admin_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only group admins can add members")

        target_user = await self.user_repo.get_by_id(target_oid)
        if target_user is None or not target_user.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found")

        updated = await self.conv_repo.add_member(conv_oid, target_oid)
        assert updated is not None
        await self._broadcast_conversation_update(updated)
        return await self.to_conversation_out(updated, current_user.id)

    async def remove_member(self, conversation_id_str: str, current_user: User, target_user_id_str: str) -> ConversationOut:
        conv_oid = parse_object_id(conversation_id_str, "conversation_id")
        target_oid = parse_object_id(target_user_id_str, "user_id")
        conv = await self.require_member(conv_oid, current_user.id)

        if conv.type != "group":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot remove members from private chats")
        if getattr(conv, "room_type", "private") in ("clinical", "family"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Clinical and Family rooms are managed via Care Circle team membership",
            )
        if target_oid != current_user.id and current_user.id not in conv.admin_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only group admins can remove other members")
        if target_oid not in conv.member_ids:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User is not in this conversation")

        updated = await self.conv_repo.remove_member(conv_oid, target_oid)
        assert updated is not None

        # Promote another member to admin if last admin left
        if updated.member_ids and not updated.admin_ids:
            updated.admin_ids = [updated.member_ids[0]]
            await updated.save()

        await self._broadcast_conversation_update(updated)
        await ws_manager.send_to_user(
            str(target_oid),
            WSEventType.CONVERSATION_REMOVED,
            {"conversation_id": str(updated.id)},
        )
        return await self.to_conversation_out(updated, current_user.id)

    async def update_settings(
        self, conversation_id_str: str, current_user: User, payload: ConversationSettingsRequest
    ) -> ConversationOut:
        conv_oid = parse_object_id(conversation_id_str, "conversation_id")
        conv = await self.require_member(conv_oid, current_user.id)

        update_name = "name" in payload.model_fields_set
        update_disappearing = "disappearing_seconds" in payload.model_fields_set

        if update_name:
            if conv.type != "group":
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Private chats cannot be renamed")
            if current_user.id not in conv.admin_ids:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only group admins can rename groups")
            if not payload.name or not payload.name.strip():
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Group name cannot be empty")

        if update_disappearing and conv.type == "group" and current_user.id not in conv.admin_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only group admins can change disappearing message settings",
            )

        if update_disappearing and payload.disappearing_seconds not in (None, 0) and payload.disappearing_seconds < 5:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Disappearing timer must be at least 5 seconds or 0 to disable",
            )

        updated = await self.conv_repo.update_settings(
            conv_oid,
            name=payload.name.strip() if payload.name else None,
            update_name=update_name,
            disappearing_seconds=payload.disappearing_seconds,
            update_disappearing=update_disappearing,
        )
        assert updated is not None
        await self._broadcast_conversation_update(updated)
        return await self.to_conversation_out(updated, current_user.id)

    async def mark_unread(self, conversation_id_str: str, current_user: User) -> ConversationOut:
        conv_oid = parse_object_id(conversation_id_str, "conversation_id")
        await self.require_member(conv_oid, current_user.id)
        await self.conv_repo.mark_unread(conv_oid, current_user.id)
        updated = await self.conv_repo.get_by_id(conv_oid)
        assert updated is not None
        out = await self.to_conversation_out(updated, current_user.id)
        await ws_manager.send_to_user(str(current_user.id), WSEventType.CONVERSATION_UPDATED, out.model_dump(mode="json"))
        return out

    async def _broadcast_conversation_update(
        self, conv: Conversation, extra_user_ids: Optional[list[PydanticObjectId]] = None
    ) -> None:
        all_ids = set(conv.member_ids)
        if extra_user_ids:
            all_ids.update(extra_user_ids)
        users = await self.user_repo.get_by_ids(all_ids)
        users_by_id = {u.id: u for u in users}
        online_ids = await ws_manager.get_all_online_user_ids()
        for uid in all_ids:
            out = await self.to_conversation_out(conv, uid, users_by_id=users_by_id, online_ids=online_ids)
            await ws_manager.send_to_user(str(uid), WSEventType.CONVERSATION_UPDATED, out.model_dump(mode="json"))
