"""Secure local file upload, validation, and authorized download service."""

import hashlib
import io
import logging
import re
import struct
import uuid
import wave
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import quote

import aiofiles
from beanie import PydanticObjectId
from fastapi import HTTPException, UploadFile, status
from fastapi.responses import Response

from backend.app.config import get_settings
from backend.app.services.crypto_service import decrypt_bytes, encrypt_bytes
from backend.app.models.attachment import Attachment
from backend.app.models.user import User
from backend.app.repositories.attachment_repository import AttachmentRepository
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.app.repositories.message_repository import MessageRepository
from backend.app.schemas.attachment import AttachmentOut
from backend.app.utils import ensure_utc, parse_object_id, utc_now

logger = logging.getLogger(__name__)

ALLOWED_ATTACHMENT_MIMES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "application/pdf",
    "text/plain",
    "text/csv",
    "text/markdown",
    "application/json",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/zip",
    "application/x-zip-compressed",
    "audio/mpeg",
    "audio/wav",
    "audio/ogg",
    "audio/webm",
    "audio/mp4",
    "video/mp4",
    "video/webm",
}

ALLOWED_VOICE_MIMES = {
    "audio/webm",
    "audio/ogg",
    "audio/mp4",
    "audio/mpeg",
    "audio/wav",
    "audio/aac",
    "audio/x-m4a",
    "video/webm",
}

BLOCKED_EXTENSIONS = {
    ".exe",
    ".bat",
    ".cmd",
    ".com",
    ".msi",
    ".ps1",
    ".vbs",
    ".vbe",
    ".js",
    ".jse",
    ".wsf",
    ".sh",
    ".dll",
    ".scr",
    ".hta",
}

MIME_DEFAULT_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "text/csv": ".csv",
    "text/markdown": ".md",
    "application/json": ".json",
    "application/zip": ".zip",
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/mp4": ".m4a",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
}

_CHUNK_SIZE = 64 * 1024


def sanitize_original_filename(raw_name: Optional[str]) -> str:
    """Strip path traversal and unsafe characters while preserving readable filename."""
    base = Path(raw_name or "file").name
    cleaned = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]+", "_", base).strip(". ")
    if not cleaned:
        cleaned = "file"
    return cleaned[:200]


def normalize_mime(raw_mime: Optional[str]) -> str:
    """Return base MIME type without codec/charset parameters."""
    if not raw_mime:
        return "application/octet-stream"
    return raw_mime.split(";")[0].strip().lower()


class AttachmentService:
    """Manages attachment storage outside the public directory with strict auth."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.att_repo = AttachmentRepository()
        self.conv_repo = ConversationRepository()
        self.msg_repo = MessageRepository()

    def ensure_storage_dirs(self) -> None:
        self.settings.attachments_dir.mkdir(parents=True, exist_ok=True)
        self.settings.voice_dir.mkdir(parents=True, exist_ok=True)
        self.settings.avatars_dir.mkdir(parents=True, exist_ok=True)
        self.settings.reports_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def compute_waveform_peaks(disk_path: Path, mime_type: str, count: int = 28) -> list[float]:
        """Extract normalized amplitude peaks from WAV PCM or smooth byte envelope for compressed audio."""
        try:
            raw = decrypt_bytes(disk_path.read_bytes())
        except Exception:
            return []
        if not raw:
            return []
        if mime_type == "audio/wav" or disk_path.suffix.lower() == ".wav":
            try:
                with wave.open(io.BytesIO(raw), "rb") as wf:
                    frames = wf.readframes(wf.getnframes())
                    sw = wf.getsampwidth()
                    if sw == 2 and len(frames) >= 2:
                        step = max(2, (len(frames) // 2) // count * 2)
                        levels = []
                        for i in range(0, len(frames) - 1, step):
                            chunk = frames[i : min(i + step, len(frames) - (len(frames) % 2))]
                            if len(chunk) >= 2:
                                vals = struct.unpack(f"<{len(chunk)//2}h", chunk)
                                peak = max(abs(v) for v in vals) / 32768.0
                                levels.append(peak)
                            if len(levels) == count:
                                break
                        if levels:
                            mx = max(max(levels), 0.05)
                            return [round(max(0.18, min(1.0, v / mx)), 2) for v in levels]
            except Exception:
                pass
        # Deterministic smooth amplitude envelope over compressed audio frames
        digest_seed = hashlib.sha256(raw[:4096]).digest()
        peaks: list[float] = []
        bucket = max(1, len(raw) // count)
        for i in range(count):
            start = i * bucket
            window = raw[start : start + min(bucket, 256)]
            if window:
                avg_dev = sum(abs(b - 128) for b in window) / (len(window) * 128.0)
            else:
                avg_dev = (digest_seed[i % len(digest_seed)] % 100) / 100.0
            level = 0.22 + (avg_dev * 0.78)
            peaks.append(round(max(0.18, min(1.0, level)), 2))
        return peaks

    @staticmethod
    def to_out(att: Attachment) -> AttachmentOut:
        return AttachmentOut(
            id=str(att.id),
            message_id=str(att.message_id) if att.message_id else None,
            conversation_id=str(att.conversation_id) if att.conversation_id else None,
            uploaded_by=str(att.uploaded_by),
            original_filename=att.original_filename,
            mime_type=att.mime_type,
            size=att.size,
            kind=att.kind,
            duration_seconds=att.duration_seconds,
            waveform_peaks=list(getattr(att, "waveform_peaks", []) or []),
            download_url=f"/api/attachments/{att.id}",
            created_at=ensure_utc(att.created_at) or utc_now(),
        )

    def resolve_safe_disk_path(self, relative_storage_path: str) -> Path:
        root = self.settings.resolved_storage_path.resolve()
        candidate = (root / relative_storage_path).resolve()
        if not candidate.is_relative_to(root):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path")
        return candidate

    async def upload_file(
        self,
        current_user: User,
        upload: UploadFile,
        *,
        conversation_id_str: Optional[str] = None,
        kind: Literal["attachment", "voice"] = "attachment",
        duration_seconds: Optional[float] = None,
    ) -> AttachmentOut:
        self.ensure_storage_dirs()

        conv_oid: Optional[PydanticObjectId] = None
        if conversation_id_str:
            conv_oid = parse_object_id(conversation_id_str, "conversation_id")
            conv = await self.conv_repo.get_by_id(conv_oid)
            if conv is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
            if current_user.id not in conv.member_ids:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this conversation")

        original_name = sanitize_original_filename(upload.filename)
        ext = Path(original_name).suffix.lower()
        if ext in BLOCKED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File extension {ext} is blocked for security reasons",
            )

        mime = normalize_mime(upload.content_type)
        allowed_mimes = ALLOWED_VOICE_MIMES if kind == "voice" else ALLOWED_ATTACHMENT_MIMES
        if mime not in allowed_mimes:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"Unsupported file type: {mime}",
            )

        safe_ext = ext if ext and re.fullmatch(r"\.[a-z0-9]{1,10}", ext) else MIME_DEFAULT_EXTENSIONS.get(mime, "")
        stored_filename = f"{uuid.uuid4().hex}{safe_ext}"
        subdir = "voice" if kind == "voice" else "attachments"
        relative_path = f"{subdir}/{stored_filename}"
        disk_path = self.resolve_safe_disk_path(relative_path)

        buf = bytearray()
        total_bytes = 0
        max_bytes = self.settings.max_upload_size
        try:
            while True:
                chunk = await upload.read(_CHUNK_SIZE)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"File exceeds maximum allowed upload size of {max_bytes} bytes",
                    )
                buf.extend(chunk)
        finally:
            await upload.close()

        if total_bytes == 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")

        if kind == "attachment" and mime in {"image/jpeg", "image/jpg", "image/png", "image/webp"}:
            from backend.app.services.media_optimizer import optimize_image_to_webp

            opt_bytes, opt_mime, opt_ext = optimize_image_to_webp(bytes(buf), mime, max_dim=1600, quality=84)
            if opt_bytes and opt_mime:
                buf = bytearray(opt_bytes)
                total_bytes = len(buf)
                mime = opt_mime
                if opt_ext == ".webp" and Path(stored_filename).suffix.lower() != ".webp":
                    stored_filename = f"{Path(stored_filename).stem}.webp"
                    relative_path = f"{subdir}/{stored_filename}"
                    disk_path = self.resolve_safe_disk_path(relative_path)

        encrypted_blob = encrypt_bytes(bytes(buf), self.settings)
        try:
            async with aiofiles.open(disk_path, "wb") as out_file:
                await out_file.write(encrypted_blob)
        except Exception as exc:
            if disk_path.exists():
                disk_path.unlink(missing_ok=True)
            logger.exception("Failed writing encrypted attachment")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to store uploaded file",
            ) from exc

        waveform_peaks = self.compute_waveform_peaks(disk_path, mime) if (kind == "voice" or mime.startswith("audio/")) else []

        att = Attachment(
            message_id=None,
            conversation_id=conv_oid,
            uploaded_by=current_user.id,
            original_filename=original_name,
            stored_filename=stored_filename,
            mime_type=mime,
            size=total_bytes,
            storage_path=relative_path,
            kind=kind,
            duration_seconds=duration_seconds if kind == "voice" else None,
            waveform_peaks=waveform_peaks,
            created_at=utc_now(),
        )
        await self.att_repo.create(att)
        return self.to_out(att)

    async def authorize_and_get(self, attachment_id_str: str, current_user: User) -> tuple[Attachment, Path]:
        att_oid = parse_object_id(attachment_id_str, "attachment_id")
        att = await self.att_repo.get_by_id(att_oid)
        if att is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")

        authorized = att.uploaded_by == current_user.id
        if not authorized and att.conversation_id is not None:
            conv = await self.conv_repo.get_by_id(att.conversation_id)
            if conv is not None and current_user.id in conv.member_ids:
                if att.message_id is not None:
                    msg = await self.msg_repo.get_by_id(att.message_id)
                    if msg is not None and msg.deleted_at is None:
                        authorized = True
                else:
                    authorized = True

        if not authorized:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this attachment")

        disk_path = self.resolve_safe_disk_path(att.storage_path)
        if not disk_path.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment file missing on server")
        return att, disk_path

    def build_decrypted_download_response(self, att: Attachment, disk_path: Path, *, download: bool = False) -> Response:
        raw_plain = decrypt_bytes(disk_path.read_bytes(), self.settings)
        disp = "attachment" if download else "inline"
        safe_ascii = re.sub(r'[^A-Za-z0-9._ -]+', "_", att.original_filename or "file").strip() or "file"
        headers = {
            "Content-Disposition": f'{disp}; filename="{safe_ascii}"; filename*=UTF-8\'\'{quote(att.original_filename or safe_ascii)}',
            "X-Content-Type-Options": "nosniff",
        }
        return Response(content=raw_plain, media_type=att.mime_type, headers=headers)

    async def delete_attachment(self, attachment_id_str: str, current_user: User) -> None:
        att_oid = parse_object_id(attachment_id_str, "attachment_id")
        att = await self.att_repo.get_by_id(att_oid)
        if att is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")
        if att.uploaded_by != current_user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the uploader can delete this file")
        if att.message_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Attachment is linked to a message; delete the message instead",
            )
        await self.remove_attachment_record_and_file(att)

    async def remove_attachment_record_and_file(self, att: Attachment) -> None:
        try:
            disk_path = self.resolve_safe_disk_path(att.storage_path)
            if disk_path.exists():
                disk_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning("Failed removing file %s: %s", att.storage_path, exc)
        await self.att_repo.delete_by_id(att.id)
