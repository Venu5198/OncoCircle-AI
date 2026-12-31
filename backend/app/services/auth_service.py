"""Authentication, password hashing, and session management service."""

import hashlib
import hmac
import secrets
from datetime import timedelta
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from beanie import PydanticObjectId
from fastapi import HTTPException, status
from pymongo.errors import DuplicateKeyError

from backend.app.config import PORTAL_LABELS, PORT_BY_ROLE, get_settings
from backend.app.models.user import User
from backend.app.models.user_session import UserSession
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.auth import AuthResponse, ClaimAccountRequest, LoginRequest, RegisterRequest, SessionInfo, UserSummary
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.manager import ws_manager

_password_hasher = PasswordHasher()


class AuthService:
    """Handles user registration, authentication, and token/session lifecycle."""

    def __init__(self) -> None:
        self.user_repo = UserRepository()
        self.settings = get_settings()

    @staticmethod
    def hash_password(password: str) -> str:
        return _password_hasher.hash(password)

    @staticmethod
    def verify_password(password: str, password_hash: str) -> bool:
        try:
            return _password_hasher.verify(password_hash, password)
        except VerifyMismatchError:
            return False

    def hash_token(self, raw_token: str) -> str:
        return hmac.new(
            self.settings.secret_key.encode("utf-8"),
            raw_token.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def to_user_summary(self, user: User, online_ids: Optional[set[str]] = None) -> UserSummary:
        uid = str(user.id)
        is_online = (uid in online_ids) if online_ids is not None else ws_manager.is_user_online(uid)
        return UserSummary(
            id=uid,
            username=user.username,
            display_name=user.display_name,
            avatar=user.avatar,
            chat_wallpaper=user.chat_wallpaper or "default",
            bio=user.bio,
            role=user.role or "patient",
            specialty=user.specialty,
            biological_sex=getattr(user, "biological_sex", None),
            easy_read_mode=bool(getattr(user, "easy_read_mode", False)),
            neuropathy_mode=bool(getattr(user, "neuropathy_mode", False)),
            preferred_language=getattr(user, "preferred_language", "en") or "en",
            is_active=user.is_active,
            is_claimed=bool(getattr(user, "is_claimed", True)),
            is_online=is_online,
            last_seen=ensure_utc(user.last_seen) or utc_now(),
            created_at=ensure_utc(user.created_at) or utc_now(),
        )

    async def _issue_session(self, user: User, device_info: Optional[str] = None) -> AuthResponse:
        raw_token = secrets.token_urlsafe(32)
        token_hash = self.hash_token(raw_token)
        now = utc_now()
        expires_at = now + timedelta(minutes=self.settings.access_token_expire_minutes)
        session = UserSession(
            user_id=user.id,
            token_hash=token_hash,
            device_info=device_info[:180] if device_info else None,
            created_at=now,
            expires_at=expires_at,
        )
        await self.user_repo.create_session(session)
        online_ids = await ws_manager.get_all_online_user_ids()
        return AuthResponse(
            access_token=raw_token,
            token_type="bearer",
            expires_at=expires_at,
            user=self.to_user_summary(user, online_ids=online_ids),
        )

    @staticmethod
    def _assert_portal_role(actual_role: Optional[str], required_role: Optional[str]) -> None:
        if not required_role:
            return
        role = actual_role or "patient"
        if role != required_role:
            req_port = PORT_BY_ROLE.get(required_role, 8000)
            exp_port = PORT_BY_ROLE.get(role, 8000)
            req_label = PORTAL_LABELS.get(required_role, required_role.replace("_", " ").title())
            exp_label = PORTAL_LABELS.get(role, role.replace("_", " ").title())
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This port ({req_port}) is dedicated to {req_label}. Your account is {exp_label} — please open port {exp_port}.",
                headers={"X-Required-Port": str(exp_port)},
            )

    async def register(
        self,
        payload: RegisterRequest,
        device_info: Optional[str] = None,
        required_role: Optional[str] = None,
    ) -> AuthResponse:
        from backend.app.models.staff_invitation import StaffInvitation
        from backend.app.schemas.auth import PUBLIC_REGISTRATION_ROLES

        self._assert_portal_role(payload.role, required_role)
        existing = await self.user_repo.get_by_username(payload.username)
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username is already taken",
            )

        now = utc_now()
        consumed_invite: Optional[StaffInvitation] = None
        created_by_admin_id = None
        if payload.role not in PUBLIC_REGISTRATION_ROLES:
            raw_code = (payload.invite_code or "").strip().upper()
            if not raw_code:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Public registration is limited to patient, caregiver, and family accounts. A valid single-use staff invitation is required.",
                )
            code_hash = self.hash_token(raw_code)
            raw_inv = await StaffInvitation.get_pymongo_collection().find_one_and_update(
                {
                    "code_hash": code_hash,
                    "role": payload.role,
                    "used_at": None,
                    "revoked_at": None,
                    "expires_at": {"$gt": now},
                    "$or": [
                        {"intended_username": None},
                        {"intended_username": payload.username},
                    ],
                },
                {"$set": {"used_at": now}},
            )
            if raw_inv is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Invalid, expired, revoked, already used, or mismatched staff invitation code.",
                )
            consumed_invite = await StaffInvitation.get(raw_inv["_id"])
            created_by_admin_id = raw_inv.get("created_by_admin_id")

        user = User(
            username=payload.username,
            display_name=payload.display_name,
            password_hash=self.hash_password(payload.password),
            role=payload.role,
            specialty=(payload.specialty.strip() or None) if payload.specialty else None,
            biological_sex=payload.biological_sex,
            created_by_admin_id=created_by_admin_id,
            created_at=now,
            last_seen=now,
        )
        try:
            await self.user_repo.create_user(user)
        except DuplicateKeyError as exc:
            if consumed_invite is not None:
                consumed_invite.used_at = None
                await consumed_invite.save()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username is already taken",
            ) from exc
        except Exception:
            if consumed_invite is not None:
                consumed_invite.used_at = None
                await consumed_invite.save()
            raise

        if consumed_invite is not None:
            consumed_invite.used_by_user_id = user.id
            await consumed_invite.save()

        from backend.app.services.agent.agent_manager import AgentManager

        await AgentManager().ensure_user_agent(user.id)
        if user.role == "patient":
            from backend.app.services.medical.care_circle_service import CareCircleService

            await CareCircleService().ensure_patient_circle(user)
        return await self._issue_session(user, device_info=device_info)

    async def login(
        self,
        payload: LoginRequest,
        device_info: Optional[str] = None,
        required_role: Optional[str] = None,
    ) -> AuthResponse:
        user = await self.user_repo.get_by_username(payload.username)
        if user is not None and not bool(getattr(user, "is_claimed", True)) and user.claim_code_hash:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account created by hospital intake — please activate using the Hospital Claim tab first.",
            )
        if user is None or not self.verify_password(payload.password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password",
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is disabled",
            )
        self._assert_portal_role(user.role, required_role)
        if _password_hasher.check_needs_rehash(user.password_hash):
            user.password_hash = self.hash_password(payload.password)
            await user.save()
        await self.user_repo.update_last_seen(user.id)
        return await self._issue_session(user, device_info=device_info)

    async def claim_patient_account(
        self,
        payload: ClaimAccountRequest,
        device_info: Optional[str] = None,
        required_role: Optional[str] = None,
    ) -> AuthResponse:
        self._assert_portal_role("patient", required_role)
        user = await self.user_repo.get_by_username(payload.username)
        if user is None or not user.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient intake profile not found")
        if not user.claim_code_hash:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This account is already activated — use normal Sign In")
        exp = ensure_utc(user.claim_code_expires_at)
        if exp is not None and exp < utc_now():
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="Claim code expired — ask Hospital Admin to reissue one")
        expected_hash = self.hash_token(payload.claim_code)
        if not hmac.compare_digest(expected_hash, user.claim_code_hash):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Hospital Claim Code")

        user.password_hash = self.hash_password(payload.new_password)
        user.claim_code_hash = None
        user.claim_code_expires_at = None
        user.is_claimed = True
        user.last_seen = utc_now()
        await user.save()

        from backend.app.services.medical.care_circle_service import CareCircleService

        await CareCircleService().ensure_patient_circle(user)
        return await self._issue_session(user, device_info=device_info)

    async def validate_token(self, raw_token: str) -> Optional[User]:
        token_hash = self.hash_token(raw_token)
        session = await self.user_repo.get_valid_session_by_hash(token_hash)
        if session is None:
            return None
        user = await self.user_repo.get_by_id(session.user_id)
        if user is None or not user.is_active:
            return None
        return user

    async def deactivate_user(self, user_id: PydanticObjectId) -> Optional[User]:
        """Deactivate account, revoke all sessions, close active WebSockets, and revoke QR share links."""
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            return None
        user.is_active = False
        await user.save()
        await self.user_repo.revoke_all_user_sessions(user.id)
        await ws_manager.disconnect_user(str(user.id), code=4001, reason="Account deactivated")
        from backend.app.api.share import revoke_share_links_for_user

        await revoke_share_links_for_user(str(user.id))
        return user

    async def logout(self, raw_token: str) -> None:
        token_hash = self.hash_token(raw_token)
        await self.user_repo.revoke_session_by_hash(token_hash)

    async def list_sessions(self, user_id: PydanticObjectId, current_token: str) -> list[SessionInfo]:
        current_hash = self.hash_token(current_token)
        sessions = await self.user_repo.list_active_sessions(user_id)
        return [
            SessionInfo(
                id=str(s.id),
                device_info=s.device_info,
                created_at=ensure_utc(s.created_at) or utc_now(),
                expires_at=ensure_utc(s.expires_at) or utc_now(),
                is_current=(s.token_hash == current_hash),
            )
            for s in sessions
        ]

    async def revoke_session(self, user_id: PydanticObjectId, session_id_str: str) -> None:
        session_id = parse_object_id(session_id_str, "session_id")
        revoked = await self.user_repo.revoke_session_by_id(session_id, user_id)
        if not revoked:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active session not found")
