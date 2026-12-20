"""Attachment upload, authorized download, and deletion routes."""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import Response

from backend.app.dependencies import get_current_user, rate_limit
from backend.app.models.user import User
from backend.app.schemas.attachment import AttachmentOut
from backend.app.services.attachment_service import AttachmentService

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


@router.post(
    "",
    response_model=AttachmentOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("attachments_upload", max_requests=60, window_seconds=60))],
)
async def upload_attachment(
    file: UploadFile = File(...),
    conversation_id: Optional[str] = Form(default=None),
    kind: Literal["attachment", "voice"] = Form(default="attachment"),
    duration_seconds: Optional[float] = Form(default=None),
    current_user: User = Depends(get_current_user),
) -> AttachmentOut:
    return await AttachmentService().upload_file(
        current_user,
        file,
        conversation_id_str=conversation_id,
        kind=kind,
        duration_seconds=duration_seconds,
    )


@router.get("/{attachment_id}")
async def download_attachment(
    attachment_id: str,
    download: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
) -> Response:
    service = AttachmentService()
    att, disk_path = await service.authorize_and_get(attachment_id, current_user)
    return service.build_decrypted_download_response(att, disk_path, download=download)


@router.delete("/{attachment_id}")
async def delete_attachment(
    attachment_id: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    await AttachmentService().delete_attachment(attachment_id, current_user)
    return {"status": "deleted"}
