"""Single-use, expiring staff invitation documents for clinician and hospital_admin onboarding."""

from datetime import datetime
from typing import Literal, Optional

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from backend.app.utils import utc_now


class StaffInvitation(Document):
    """Stores a hashed single-use invitation allowing creation of a staff account."""

    code_hash: str = Field(..., min_length=16, max_length=128)
    role: Literal["clinician", "hospital_admin"]
    intended_username: Optional[str] = Field(default=None, max_length=32)
    created_by_admin_id: Optional[PydanticObjectId] = None
    note: Optional[str] = Field(default=None, max_length=160)
    expires_at: datetime
    used_at: Optional[datetime] = None
    used_by_user_id: Optional[PydanticObjectId] = None
    revoked_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "staff_invitations"
        indexes = [
            IndexModel([("code_hash", pymongo.ASCENDING)], unique=True, name="idx_staff_invite_code_hash"),
            IndexModel([("expires_at", pymongo.ASCENDING)], name="idx_staff_invite_expires_at"),
            IndexModel([("created_at", pymongo.DESCENDING)], name="idx_staff_invite_created_at"),
        ]
