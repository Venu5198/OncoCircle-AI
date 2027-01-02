"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROLE_PORT_MAP: dict[int, str] = {
    8001: "patient",
    8002: "caregiver",
    8003: "family",
    8004: "clinician",
    8005: "hospital_admin",
}
PORT_BY_ROLE: dict[str, int] = {role: port for port, role in ROLE_PORT_MAP.items()}
PORTAL_LABELS: dict[str, str] = {
    "patient": "Patient Portal",
    "caregiver": "Caregiver Portal",
    "family": "Family Support Portal",
    "clinician": "Clinician Portal",
    "hospital_admin": "Hospital Admin Portal",
}


ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Typed application settings."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "OncoCircle AI"
    demo_mode: bool = False
    facility_reg_number: str = ""
    hospital_emergency_phone: str = ""
    mongodb_url: str = "mongodb://localhost:27017"
    mongodb_database: str = "lan_messenger"
    redis_url: str = ""

    secret_key: str = "dev-insecure-change-me-in-env-file"
    access_token_expire_minutes: int = Field(default=1440, ge=5, le=43200)

    # PENDING ONCOLOGIST APPROVAL: Maximum allowed age (hours) for pre-chemo clearance labs.
    # Strict provisional default (72 hours / 3 days) until formal oncology sign-off.
    lab_max_age_hours: int = Field(
        default=72,
        ge=1,
        le=720,
        description="PENDING ONCOLOGIST APPROVAL: Maximum age in hours for each ANC/Platelets/Creatinine lab used in pre-chemo clearance.",
    )

    max_upload_size: int = Field(default=104857600, ge=1024)  # 100 MB
    storage_path: str = "./storage"

    host: str = "0.0.0.0"
    port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: str = "*"
    cookie_secure: bool = False

    delete_for_everyone_window_minutes: int = Field(default=60, ge=1)
    max_message_length: int = Field(default=10000, ge=1, le=50000)
    expiration_cleanup_interval_seconds: int = Field(default=5, ge=1, le=300)
    rate_limit_enabled: bool = True
    log_level: str = "INFO"

    # Personal AI Agent settings
    ai_enabled: bool = True
    ai_provider: str = "grok"  # "grok", "ollama", or "deterministic"
    grok_api_key: str = ""
    grok_base_url: str = "https://api.x.ai/v1"
    grok_model: str = "grok-3-mini"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2"
    ai_request_timeout_seconds: float = Field(default=45.0, ge=5.0, le=180.0)
    task_check_interval_seconds: int = Field(default=15, ge=2, le=300)

    # Optional self-hosted STUN/TURN for cross-network WebRTC tele-consults
    rtc_stun_urls: str = ""
    rtc_turn_urls: str = ""
    rtc_turn_username: str = ""
    rtc_turn_credential: str = ""

    # 4-Tier Security Microservice Topology (all | critical | high | medium)
    service_tier: str = "all"
    phi_encryption_key: str = ""
    phi_vault_url: str = ""
    clinical_ai_url: str = ""
    ops_chat_url: str = ""
    internal_service_token: str = ""

    @property
    def resolved_internal_service_token(self) -> str:
        """Return explicit internal service token or deterministic HMAC secret derived from SECRET_KEY."""
        import hashlib

        if self.internal_service_token.strip():
            return self.internal_service_token.strip()
        return hashlib.sha256(f"onco-internal:{self.secret_key}".encode("utf-8")).hexdigest()

    @property
    def resolved_storage_path(self) -> Path:
        """Resolve storage directory relative to the project root."""
        p = Path(self.storage_path)
        if not p.is_absolute():
            p = (ROOT_DIR / p).resolve()
        return p

    @property
    def attachments_dir(self) -> Path:
        """Directory where uploaded files are stored."""
        return self.resolved_storage_path / "attachments"

    @property
    def voice_dir(self) -> Path:
        """Directory where voice messages are stored."""
        return self.resolved_storage_path / "voice"

    @property
    def avatars_dir(self) -> Path:
        """Directory where user avatar photos are stored."""
        return self.resolved_storage_path / "avatars"

    @property
    def reports_dir(self) -> Path:
        """Directory where uploaded medical lab and pathology reports are stored."""
        return self.resolved_storage_path / "reports"

    @property
    def frontend_dir(self) -> Path:
        """Directory containing static frontend files."""
        return ROOT_DIR / "frontend"

    @property
    def cors_origin_list(self) -> List[str]:
        """Parse comma-separated CORS origins."""
        raw = self.cors_origins.strip()
        if not raw:
            return []
        return [item.strip() for item in raw.split(",") if item.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
