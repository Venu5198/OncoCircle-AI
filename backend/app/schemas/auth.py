"""Authentication and session Pydantic schemas."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


PUBLIC_REGISTRATION_ROLES = ("patient", "caregiver", "family")
STAFF_ROLES = ("clinician", "hospital_admin")


class RegisterRequest(BaseModel):
    """User registration payload.

    Public registration is limited to patient, caregiver, and family accounts.
    Staff roles (clinician, hospital_admin) require a valid single-use invite_code
    and are rejected with 403 Forbidden otherwise.
    """

    username: str = Field(..., min_length=3, max_length=32)
    display_name: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    role: Literal["patient", "caregiver", "family", "clinician", "hospital_admin"] = "patient"
    invite_code: Optional[str] = Field(default=None, max_length=64)
    specialty: Optional[str] = Field(default=None, max_length=80)
    biological_sex: Optional[Literal["male", "female"]] = None

    @field_validator("invite_code")
    @classmethod
    def normalize_invite_code(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().upper()
        return cleaned or None

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not cleaned or not all(ch.isalnum() or ch in "._-" for ch in cleaned):
            raise ValueError("Username may only contain letters, numbers, '.', '_', and '-'")
        return cleaned

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Display name cannot be blank")
        return cleaned


class LoginRequest(BaseModel):
    """User login payload."""

    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, v: str) -> str:
        return v.strip().lower()


class ClaimAccountRequest(BaseModel):
    """Patient activation payload using one-time Hospital Admin claim code."""

    username: str = Field(..., min_length=3, max_length=32)
    claim_code: str = Field(..., min_length=4, max_length=24)
    new_password: str = Field(..., min_length=6, max_length=128)

    @field_validator("username")
    @classmethod
    def normalize_claim_username(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("claim_code")
    @classmethod
    def normalize_claim_code(cls, v: str) -> str:
        return v.strip().upper()


class UserSummary(BaseModel):
    """Public user summary returned in API responses."""

    id: str
    username: str
    display_name: str
    avatar: Optional[str] = None
    chat_wallpaper: Optional[str] = "default"
    bio: Optional[str] = None
    role: str = "patient"
    specialty: Optional[str] = None
    biological_sex: Optional[str] = None
    easy_read_mode: bool = False
    neuropathy_mode: bool = False
    preferred_language: str = "en"
    is_active: bool = True
    is_claimed: bool = True
    is_online: bool = False
    last_seen: datetime
    created_at: datetime


class AuthResponse(BaseModel):
    """Response returned on successful login or registration."""

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserSummary


class SessionInfo(BaseModel):
    """Active session metadata for session management."""

    id: str
    device_info: Optional[str] = None
    created_at: datetime
    expires_at: datetime
    is_current: bool = False
