"""Immutable clinical data access audit log for care-team transparency."""

from datetime import datetime
from typing import Optional

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from backend.app.utils import utc_now


class PhiAuditLog(Document):
    """Records read/write/export access to sensitive clinical patient data."""

    actor_id: Optional[PydanticObjectId] = None
    actor_label: Optional[str] = Field(default=None, max_length=80)
    actor_role_override: Optional[str] = Field(default=None, max_length=40)
    patient_id: PydanticObjectId
    care_circle_id: PydanticObjectId
    action: str = Field(..., max_length=60)
    resource_type: str = Field(..., max_length=60)
    resource_id: Optional[str] = Field(default=None, max_length=64)
    reason: Optional[str] = Field(default=None, max_length=1000)
    details: Optional[dict] = Field(default=None)
    ip_address: Optional[str] = Field(default=None, max_length=64)
    created_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "phi_audit_logs"
        indexes = [
            IndexModel(
                [("care_circle_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)],
                name="idx_phi_audit_circle_created",
            ),
            IndexModel(
                [("actor_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)],
                name="idx_phi_audit_actor_created",
            ),
        ]
