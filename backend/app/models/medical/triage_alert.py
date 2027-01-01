"""Clinical red-flag and Emergency SOS alert document."""

from datetime import datetime
from typing import Any, Literal, Optional

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from backend.app.utils import utc_now


class TriageAlert(Document):
    """Urgent clinical triage or Emergency SOS alert tracked to resolution."""

    care_circle_id: PydanticObjectId
    patient_id: PydanticObjectId
    triggered_by_id: PydanticObjectId
    source_type: Literal["symptom", "sos", "missed_med"] = "symptom"
    source_id: Optional[PydanticObjectId] = None
    severity: Literal["red", "amber"] = "red"
    title: str = Field(..., max_length=160)
    details: Optional[str] = Field(default=None, max_length=1000)
    snapshot: dict[str, Any] = Field(default_factory=dict)
    status: Literal["open", "acknowledged", "resolved"] = "open"
    acknowledged_by: Optional[PydanticObjectId] = None
    acknowledged_at: Optional[datetime] = None
    resolved_by: Optional[PydanticObjectId] = None
    resolved_by_name: Optional[str] = Field(default=None, max_length=100)
    resolved_at: Optional[datetime] = None
    resolution_note: Optional[str] = Field(default=None, max_length=500)
    pinned_for_oncologist: bool = False
    handoff_note: Optional[str] = Field(default=None, max_length=600)
    handoff_by_id: Optional[PydanticObjectId] = None
    handoff_by_name: Optional[str] = Field(default=None, max_length=100)
    handoff_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utc_now)

    class Settings:
        name = "triage_alerts"
        indexes = [
            IndexModel(
                [
                    ("status", pymongo.ASCENDING),
                    ("severity", pymongo.ASCENDING),
                    ("created_at", pymongo.DESCENDING),
                ],
                name="idx_alerts_status_severity_created",
            ),
            IndexModel(
                [("care_circle_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)],
                name="idx_alerts_circle_created",
            ),
            IndexModel(
                [
                    ("care_circle_id", pymongo.ASCENDING),
                    ("status", pymongo.ASCENDING),
                    ("pinned_for_oncologist", pymongo.DESCENDING),
                    ("created_at", pymongo.DESCENDING),
                ],
                name="idx_alerts_circle_status_pinned_created",
            ),
        ]
