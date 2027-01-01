"""WebSocket event constants, envelope builder, and incoming payload validation."""

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class WSEventType:
    """Canonical server and client WebSocket event names."""

    MESSAGE_CREATED = "message.created"
    MESSAGE_UPDATED = "message.updated"
    MESSAGE_DELETED = "message.deleted"
    MESSAGE_HIDDEN = "message.hidden"
    MESSAGE_REACTION_ADDED = "message.reaction_added"
    MESSAGE_REACTION_REMOVED = "message.reaction_removed"
    MESSAGE_PINNED = "message.pinned"
    MESSAGE_UNPINNED = "message.unpinned"
    MESSAGE_DELIVERED = "message.delivered"
    MESSAGE_READ = "message.read"
    MESSAGE_EXPIRED = "message.expired"
    CONVERSATION_UPDATED = "conversation.updated"
    CONVERSATION_REMOVED = "conversation.removed"
    USER_ONLINE = "user.online"
    USER_OFFLINE = "user.offline"
    TYPING_STARTED = "typing.started"
    TYPING_STOPPED = "typing.stopped"
    CONVERSATION_ACTIVE = "conversation.active"
    AGENT_REMINDER_DUE = "agent.reminder_due"
    SOS_TRIGGERED = "sos.triggered"
    SOS_ACKNOWLEDGED = "sos.acknowledged"
    SOS_RESOLVED = "sos.resolved"
    TRIAGE_ALERT = "triage.alert"
    MED_REMINDER_DUE = "med.reminder_due"
    MED_MISSED_ESCALATED = "med.missed_escalated"
    REPORT_ANALYZED = "report.analyzed"
    REPORT_REVIEWED = "report.reviewed"
    CLINICAL_UPDATED = "clinical.updated"
    CIRCLE_STATUS_UPDATED = "circle.status_updated"
    HELP_UPDATED = "help.updated"
    ACTIVITY_UPDATED = "activity.updated"
    RX_UPDATED = "rx.updated"
    QUEUE_UPDATED = "queue.updated"
    BILLING_UPDATED = "billing.updated"
    CALENDAR_UPDATED = "calendar.updated"
    CALL_OFFER = "call.offer"
    CALL_ANSWER = "call.answer"
    CALL_ICE = "call.ice"
    CALL_HANGUP = "call.hangup"
    CALL_REJECT = "call.reject"
    SYNC_COMPLETE = "sync.complete"
    PING = "ping"
    PONG = "pong"
    ERROR = "error"


def build_event_envelope(event: str, data: dict[str, Any]) -> dict[str, Any]:
    """Build the standardized WebSocket JSON envelope."""
    return {
        "event": event,
        "data": data,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


class IncomingWSMessage(BaseModel):
    """Validated incoming WebSocket frame."""

    event: Literal[
        "typing.started",
        "typing.stopped",
        "conversation.active",
        "message.delivered",
        "message.read",
        "call.offer",
        "call.answer",
        "call.ice",
        "call.hangup",
        "call.reject",
        "ping",
    ]
    data: dict[str, Any] = Field(default_factory=dict)
    client_event_id: Optional[str] = None
