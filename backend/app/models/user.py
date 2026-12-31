"""User MongoDB document model."""

from datetime import datetime, timezone
from typing import Literal, Optional

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel


def utc_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


class User(Document):
    """Registered user account."""

    username: str = Field(..., min_length=3, max_length=32)
    display_name: str = Field(..., min_length=1, max_length=64)
    password_hash: str
    avatar: Optional[str] = None
    avatar_storage_path: Optional[str] = None
    avatar_mime_type: Optional[str] = None
    chat_wallpaper: Optional[str] = "default"
    bio: Optional[str] = Field(default=None, max_length=200)
    role: Literal["patient", "caregiver", "family", "clinician", "hospital_admin"] = "patient"
    specialty: Optional[str] = Field(default=None, max_length=80)
    medical_reg_number: Optional[str] = Field(default=None, max_length=60)
    medical_reg_verified_at: Optional[datetime] = None
    medical_reg_verified_by_id: Optional[PydanticObjectId] = None
    biological_sex: Optional[Literal["male", "female"]] = None
    easy_read_mode: bool = False
    neuropathy_mode: bool = False
    preferred_language: Literal["en", "hi", "te", "ta"] = "en"
    is_active: bool = True
    is_claimed: bool = True
    created_by_admin_id: Optional[PydanticObjectId] = None
    claim_code_hash: Optional[str] = None
    claim_code_expires_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utc_now)
    last_seen: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "users"
        indexes = [
            IndexModel([("username", pymongo.ASCENDING)], unique=True, name="idx_users_username_unique"),
            IndexModel([("display_name", pymongo.ASCENDING)], name="idx_users_display_name"),
            IndexModel([("role", pymongo.ASCENDING)], name="idx_users_role"),
            IndexModel(
                [("is_active", pymongo.ASCENDING), ("display_name", pymongo.ASCENDING)],
                name="idx_users_active_display",
            ),
            IndexModel(
                [("role", pymongo.ASCENDING), ("is_active", pymongo.ASCENDING), ("display_name", pymongo.ASCENDING)],
                name="idx_users_role_active_display",
            ),
        ]
