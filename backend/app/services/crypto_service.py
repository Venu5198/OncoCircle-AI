"""AES-256-GCM data-at-rest encryption for PHI storage and PII scrubbing before outbound LLM calls."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Iterable, Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.app.config import Settings, get_settings

ENVELOPE_MAGIC = b"ONCOENC1"
_NONCE_LEN = 12

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3,5}\)?[\s.-]?)?\d{3,5}[\s.-]?\d{4}\b")
_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_MRN_RE = re.compile(
    r"(?i)\b(?:MRN|UHID|Patient\s*ID|Reg(?:istration)?\s*No\.?|PIN)\s*[:#-]?\s*[A-Z0-9-]{4,18}\b"
)


def derive_aes256_key(settings: Optional[Settings] = None) -> bytes:
    """Derive a deterministic 256-bit AES key from PHI_ENCRYPTION_KEY or SECRET_KEY."""
    cfg = settings or get_settings()
    raw_secret = (cfg.phi_encryption_key or cfg.secret_key or "dev-fallback").encode("utf-8")
    return hashlib.sha256(b"oncocircle-phi-aes256-v1:" + raw_secret).digest()


def is_encrypted_blob(data: bytes) -> bool:
    """Return True if byte payload carries the OncoCircle AES-256-GCM envelope header."""
    return len(data) > len(ENVELOPE_MAGIC) + _NONCE_LEN and data.startswith(ENVELOPE_MAGIC)


def encrypt_bytes(plaintext: bytes, settings: Optional[Settings] = None) -> bytes:
    """Encrypt raw bytes using AES-256-GCM with a fresh 96-bit random nonce."""
    if not plaintext:
        return plaintext
    key = derive_aes256_key(settings)
    nonce = os.urandom(_NONCE_LEN)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, ENVELOPE_MAGIC)
    return ENVELOPE_MAGIC + nonce + ciphertext


def decrypt_bytes(payload: bytes, settings: Optional[Settings] = None) -> bytes:
    """Decrypt AES-256-GCM envelope bytes; transparently pass through legacy unencrypted files."""
    if not is_encrypted_blob(payload):
        return payload
    key = derive_aes256_key(settings)
    nonce = payload[len(ENVELOPE_MAGIC) : len(ENVELOPE_MAGIC) + _NONCE_LEN]
    ciphertext = payload[len(ENVELOPE_MAGIC) + _NONCE_LEN :]
    return AESGCM(key).decrypt(nonce, ciphertext, ENVELOPE_MAGIC)


def scrub_pii_for_ai(text: str, *, extra_names: Optional[Iterable[str]] = None) -> tuple[str, int]:
    """Redact personal identifiers before sending clinical text to external cloud LLMs."""
    if not text:
        return text, 0
    redactions = 0
    out = text

    def _sub(pattern: re.Pattern[str], repl: str, src: str) -> str:
        nonlocal redactions
        updated, n = pattern.subn(repl, src)
        redactions += n
        return updated

    out = _sub(_EMAIL_RE, "[EMAIL]", out)
    out = _sub(_AADHAAR_RE, "[GOVT_ID]", out)
    out = _sub(_PHONE_RE, "[PHONE]", out)
    out = _sub(_MRN_RE, "[PATIENT_ID]", out)

    if extra_names:
        for raw_name in extra_names:
            name = (raw_name or "").strip()
            if len(name) >= 3:
                name_re = re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE)
                out = _sub(name_re, "[PATIENT]", out)

    return out, redactions
