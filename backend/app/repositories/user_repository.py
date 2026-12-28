"""Data access repository for users and user sessions."""

from datetime import datetime
from typing import Iterable, Optional

from beanie import PydanticObjectId
from beanie.operators import In

from backend.app.models.user import User
from backend.app.models.user_session import UserSession
from backend.app.utils import utc_now


class UserRepository:
    """Encapsulates user and session database queries."""

    async def get_by_id(self, user_id: PydanticObjectId) -> Optional[User]:
        return await User.get(user_id)

    async def get_by_ids(self, user_ids: Iterable[PydanticObjectId]) -> list[User]:
        ids = list(set(user_ids))
        if not ids:
            return []
        return await User.find(In(User.id, ids)).to_list()

    async def get_display_names(self, user_ids: Iterable[PydanticObjectId]) -> dict[PydanticObjectId, str]:
        ids = list({uid for uid in user_ids if uid is not None})
        if not ids:
            return {}
        rows = await User.get_pymongo_collection().find(
            {"_id": {"$in": ids}},
            {"display_name": 1},
        ).to_list(length=len(ids))
        return {r["_id"]: r.get("display_name", "User") for r in rows}

    async def get_display_avatars(self, user_ids: Iterable[PydanticObjectId]) -> dict[PydanticObjectId, Optional[str]]:
        ids = list({uid for uid in user_ids if uid is not None})
        if not ids:
            return {}
        rows = await User.get_pymongo_collection().find(
            {"_id": {"$in": ids}},
            {"avatar": 1},
        ).to_list(length=len(ids))
        return {r["_id"]: r.get("avatar") for r in rows}

    async def get_by_username(self, username: str) -> Optional[User]:
        return await User.find_one(User.username == username.strip().lower())

    async def list_users(self, query: Optional[str] = None, limit: int = 100) -> list[User]:
        if query and query.strip():
            escaped = query.strip()
            filter_doc = {
                "is_active": True,
                "$or": [
                    {"username": {"$regex": escaped, "$options": "i"}},
                    {"display_name": {"$regex": escaped, "$options": "i"}},
                ],
            }
            return await User.find(filter_doc).sort(+User.display_name).limit(limit).to_list()
        return await User.find(User.is_active == True).sort(+User.display_name).limit(limit).to_list()

    async def create_user(self, user: User) -> User:
        await user.insert()
        return user

    async def update_last_seen(self, user_id: PydanticObjectId, when: Optional[datetime] = None) -> None:
        ts = when or utc_now()
        await User.find_one(User.id == user_id).update({"$set": {"last_seen": ts}})

    async def create_session(self, session: UserSession) -> UserSession:
        await session.insert()
        return session

    async def get_valid_session_by_hash(self, token_hash: str) -> Optional[UserSession]:
        now = utc_now()
        return await UserSession.find_one(
            {
                "token_hash": token_hash,
                "revoked_at": None,
                "expires_at": {"$gt": now},
            }
        )

    async def list_active_sessions(self, user_id: PydanticObjectId) -> list[UserSession]:
        now = utc_now()
        return await UserSession.find(
            {
                "user_id": user_id,
                "revoked_at": None,
                "expires_at": {"$gt": now},
            }
        ).sort(-UserSession.created_at).to_list()

    async def revoke_session_by_hash(self, token_hash: str) -> None:
        await UserSession.find_one({"token_hash": token_hash, "revoked_at": None}).update(
            {"$set": {"revoked_at": utc_now()}}
        )

    async def revoke_session_by_id(self, session_id: PydanticObjectId, user_id: PydanticObjectId) -> bool:
        result = await UserSession.find_one(
            {"_id": session_id, "user_id": user_id, "revoked_at": None}
        ).update({"$set": {"revoked_at": utc_now()}})
        return bool(result and getattr(result, "modified_count", 0) > 0)

    async def revoke_all_user_sessions(self, user_id: PydanticObjectId) -> None:
        await UserSession.find({"user_id": user_id, "revoked_at": None}).update(
            {"$set": {"revoked_at": utc_now()}}
        )
