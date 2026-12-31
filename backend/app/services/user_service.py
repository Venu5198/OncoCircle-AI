"""User lookup, profile updates, wallpapers, and avatar upload service."""

import time
import uuid
from pathlib import Path
from typing import Optional

import aiofiles
from fastapi import HTTPException, UploadFile, status

from backend.app.config import get_settings
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.auth import UserSummary
from backend.app.schemas.user import UpdateProfileRequest
from backend.app.services.auth_service import AuthService
from backend.app.utils import parse_object_id
from backend.app.websocket.manager import ws_manager

AVATAR_MIME_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
ALLOWED_WALLPAPERS = {"default", "aurora", "sunset", "mint", "midnight"}
MAX_AVATAR_BYTES = 5 * 1024 * 1024  # 5 MB


class UserService:
    """Manages user listing, lookup, avatars, and profile updates."""

    def __init__(self) -> None:
        self.user_repo = UserRepository()
        self.auth_service = AuthService()
        self.settings = get_settings()

    async def _visible_user_ids(self, current_user: User) -> set:
        """Return user IDs visible to current_user — never exposes unassigned patient accounts."""
        from backend.app.models.conversation import Conversation
        from backend.app.models.medical.care_circle import CareCircle
        from beanie.operators import Or

        visible: set = {current_user.id}

        convs = await Conversation.find(Conversation.member_ids == current_user.id).to_list()
        for c in convs:
            visible.update(c.member_ids)

        circles = await CareCircle.find(
            Or(
                CareCircle.patient_id == current_user.id,
                CareCircle.caregiver_ids == current_user.id,
                CareCircle.clinician_ids == current_user.id,
                CareCircle.family_ids == current_user.id,
                CareCircle.assigned_admin_ids == current_user.id,
            )
        ).to_list()
        for cc in circles:
            if current_user.id == cc.patient_id or current_user.id in cc.clinician_ids or current_user.id in cc.caregiver_ids or current_user.id in (getattr(cc, "assigned_admin_ids", []) or []):
                visible.add(cc.patient_id)
                visible.update(cc.caregiver_ids)
                visible.update(cc.clinician_ids)
                visible.update(getattr(cc, "family_ids", []) or [])
            elif current_user.id in (getattr(cc, "family_ids", []) or []):
                visible.add(cc.patient_id)
                visible.update(cc.caregiver_ids)
                visible.update(getattr(cc, "family_ids", []) or [])

        return visible

    async def list_users(self, current_user: User, query: Optional[str] = None) -> list[UserSummary]:
        users = await self.user_repo.list_users(query=query)
        visible_ids = await self._visible_user_ids(current_user)
        role = current_user.role or "patient"

        def _can_see(target: User) -> bool:
            if target.id == current_user.id:
                return False
            if target.id in visible_ids:
                return True
            if role == "patient" and target.role in ("clinician", "caregiver", "family"):
                return True
            if role in ("clinician", "hospital_admin") and target.role == "clinician":
                return True
            return False

        online_ids = await ws_manager.get_all_online_user_ids()
        return [self.auth_service.to_user_summary(u, online_ids=online_ids) for u in users if _can_see(u)]

    async def get_user(self, current_user: User, user_id_str: str) -> UserSummary:
        oid = parse_object_id(user_id_str, "user_id")
        user = await self.user_repo.get_by_id(oid)
        if user is None or not user.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        if user.id != current_user.id:
            visible_ids = await self._visible_user_ids(current_user)
            role = current_user.role or "patient"
            allowed = (
                user.id in visible_ids
                or (role == "patient" and user.role in ("clinician", "caregiver", "family"))
                or (role in ("clinician", "hospital_admin") and user.role == "clinician")
            )
            if not allowed:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted to view this user profile")
        online_ids = await ws_manager.get_all_online_user_ids()
        return self.auth_service.to_user_summary(user, online_ids=online_ids)

    async def update_profile(self, current_user: User, payload: UpdateProfileRequest) -> UserSummary:
        if payload.display_name is not None:
            current_user.display_name = payload.display_name
        if payload.avatar is not None:
            current_user.avatar = payload.avatar.strip() or None
        if payload.chat_wallpaper is not None:
            wp = payload.chat_wallpaper.strip().lower()
            if wp not in ALLOWED_WALLPAPERS:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported wallpaper preset")
            current_user.chat_wallpaper = wp
        if payload.bio is not None:
            current_user.bio = payload.bio.strip() or None
        if payload.specialty is not None:
            current_user.specialty = payload.specialty.strip() or None
        if payload.easy_read_mode is not None:
            current_user.easy_read_mode = payload.easy_read_mode
        if payload.neuropathy_mode is not None:
            current_user.neuropathy_mode = payload.neuropathy_mode
        if payload.preferred_language is not None:
            current_user.preferred_language = payload.preferred_language
        await current_user.save()
        online_ids = await ws_manager.get_all_online_user_ids()
        return self.auth_service.to_user_summary(current_user, online_ids=online_ids)

    async def upload_avatar(self, current_user: User, upload: UploadFile) -> UserSummary:
        mime = (upload.content_type or "").split(";")[0].strip().lower()
        ext = AVATAR_MIME_EXT.get(mime)
        if not ext:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Avatar must be JPEG, PNG, WEBP, or GIF",
            )

        self.settings.avatars_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{current_user.id}_{uuid.uuid4().hex[:12]}{ext}"
        rel_path = f"avatars/{filename}"
        root = self.settings.resolved_storage_path.resolve()
        disk_path = (root / rel_path).resolve()
        if not disk_path.is_relative_to(root):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid avatar path")

        total = 0
        try:
            async with aiofiles.open(disk_path, "wb") as f:
                while True:
                    chunk = await upload.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_AVATAR_BYTES:
                        raise HTTPException(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            detail="Avatar exceeds 5 MB limit",
                        )
                    await f.write(chunk)
        except HTTPException:
            disk_path.unlink(missing_ok=True)
            raise
        finally:
            await upload.close()

        if total == 0:
            disk_path.unlink(missing_ok=True)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded avatar is empty")

        if mime in {"image/jpeg", "image/jpg", "image/png", "image/webp"}:
            from backend.app.services.media_optimizer import optimize_image_to_webp

            raw_bytes = disk_path.read_bytes()
            opt_bytes, opt_mime, opt_ext = optimize_image_to_webp(raw_bytes, mime, max_dim=512, quality=84)
            if opt_bytes and opt_mime == "image/webp":
                webp_filename = f"{Path(filename).stem}.webp"
                webp_rel = f"avatars/{webp_filename}"
                webp_disk = (root / webp_rel).resolve()
                if webp_disk.is_relative_to(root):
                    webp_disk.write_bytes(opt_bytes)
                    if webp_disk != disk_path:
                        disk_path.unlink(missing_ok=True)
                    disk_path = webp_disk
                    rel_path = webp_rel
                    mime = opt_mime

        if current_user.avatar_storage_path:
            old_path = (root / current_user.avatar_storage_path).resolve()
            if old_path.is_relative_to(root) and old_path.is_file():
                old_path.unlink(missing_ok=True)

        current_user.avatar_storage_path = rel_path
        current_user.avatar_mime_type = mime
        current_user.avatar = f"/api/users/{current_user.id}/avatar?v={int(time.time())}"
        await current_user.save()
        online_ids = await ws_manager.get_all_online_user_ids()
        return self.auth_service.to_user_summary(current_user, online_ids=online_ids)

    async def get_avatar_file(self, current_user: User, user_id_str: str) -> tuple[Path, str]:
        oid = parse_object_id(user_id_str, "user_id")
        user = await self.user_repo.get_by_id(oid)
        if user is None or not user.is_active or not user.avatar_storage_path:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar not found")
        if user.id != current_user.id:
            visible_ids = await self._visible_user_ids(current_user)
            role = current_user.role or "patient"
            allowed = (
                user.id in visible_ids
                or (role == "patient" and user.role in ("clinician", "caregiver", "family"))
                or (role in ("clinician", "hospital_admin") and user.role == "clinician")
            )
            if not allowed:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted to access this avatar")
        root = self.settings.resolved_storage_path.resolve()
        disk_path = (root / user.avatar_storage_path).resolve()
        if not disk_path.is_relative_to(root) or not disk_path.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar file missing")
        return disk_path, (user.avatar_mime_type or "image/png")
