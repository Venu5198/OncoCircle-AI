"""Async MongoDB connection and Beanie ODM initialization using PyMongo AsyncMongoClient."""

from typing import Optional

from beanie import init_beanie
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from backend.app.config import Settings
from backend.app.models.agent.agent_execution import AgentExecution
from backend.app.models.agent.agent_memory import AgentMemory
from backend.app.models.agent.agent_permission import AgentPermission
from backend.app.models.agent.agent_session import AgentSession
from backend.app.models.agent.agent_task import AgentTask
from backend.app.models.agent.user_agent import UserAgent
from backend.app.models.attachment import Attachment
from backend.app.models.conversation import Conversation
from backend.app.models.medical.activity_log import ActivityLog
from backend.app.models.medical.appointment import CareAppointment
from backend.app.models.medical.audit_log import PhiAuditLog
from backend.app.models.medical.care_circle import CareCircle
from backend.app.models.medical.doctor_availability import DoctorAvailability
from backend.app.models.medical.clinical_note import (
    ChemoDoseLog,
    ClinicalNote,
    ClinicalOrder,
    ClinicalPhoto,
    PainPin,
    SurveillanceItem,
)
from backend.app.models.medical.help_request import HelpRequest
from backend.app.models.medical.hospital_ops import (
    BillingLedgerItem,
    DischargeSummary,
    EPrescription,
    InsurancePreAuth,
    TumorBoardConsensus,
)
from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.medical.medication import Medication, MedicationLog
from backend.app.models.medical.symptom_log import SymptomLog
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.message import Message
from backend.app.models.message_state import MessageState
from backend.app.models.reaction import MessageReaction
from backend.app.models.receipt import MessageReceipt
from backend.app.models.scheduled_message import ScheduledMessage
from backend.app.models.staff_invitation import StaffInvitation
from backend.app.models.user import User
from backend.app.models.user_session import UserSession

DOCUMENT_MODELS = [
    User,
    UserSession,
    StaffInvitation,
    Conversation,
    Message,
    MessageState,
    MessageReaction,
    MessageReceipt,
    Attachment,
    ScheduledMessage,
    UserAgent,
    AgentMemory,
    AgentSession,
    AgentTask,
    AgentExecution,
    AgentPermission,
    CareCircle,
    PhiAuditLog,
    SymptomLog,
    TriageAlert,
    TreatmentCycle,
    Medication,
    MedicationLog,
    MedicalReport,
    HelpRequest,
    ActivityLog,
    CareAppointment,
    DoctorAvailability,
    ClinicalNote,
    ClinicalOrder,
    ClinicalPhoto,
    ChemoDoseLog,
    SurveillanceItem,
    PainPin,
    EPrescription,
    BillingLedgerItem,
    InsurancePreAuth,
    DischargeSummary,
    TumorBoardConsensus,
]


class MongoDatabaseManager:
    """Manages the PyMongo AsyncMongoClient lifecycle and Beanie initialization."""

    def __init__(self) -> None:
        self.client: Optional[AsyncMongoClient] = None
        self.database: Optional[AsyncDatabase] = None

    async def connect(self, settings: Settings) -> AsyncDatabase:
        """Connect to MongoDB and initialize Beanie models and indexes."""
        self.client = AsyncMongoClient(
            settings.mongodb_url,
            serverSelectionTimeoutMS=5000,
            tz_aware=True,
        )
        self.database = self.client[settings.mongodb_database]
        await self.database.command("ping")
        await init_beanie(database=self.database, document_models=DOCUMENT_MODELS)
        return self.database

    async def ping(self) -> bool:
        """Return True if MongoDB responds to ping."""
        if self.database is None:
            return False
        try:
            await self.database.command("ping")
            return True
        except Exception:
            return False

    async def disconnect(self) -> None:
        """Close the async MongoDB client cleanly."""
        if self.client is not None:
            await self.client.close()
            self.client = None
            self.database = None


db_manager = MongoDatabaseManager()
