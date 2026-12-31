"""User directory and profile API routes."""

from typing import Optional

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse

from backend.app.dependencies import get_current_user
from backend.app.models.user import User
from backend.app.schemas.auth import UserSummary
from backend.app.schemas.user import UpdateProfileRequest
from backend.app.services.user_service import UserService

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=list[UserSummary])
async def list_users(
    q: Optional[str] = Query(default=None, max_length=64),
    current_user: User = Depends(get_current_user),
) -> list[UserSummary]:
    return await UserService().list_users(current_user, query=q)


@router.patch("/me", response_model=UserSummary)
async def update_my_profile(
    payload: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
) -> UserSummary:
    return await UserService().update_profile(current_user, payload)


@router.post("/me/avatar", response_model=UserSummary)
async def upload_my_avatar(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
) -> UserSummary:
    return await UserService().upload_avatar(current_user, file)


@router.get("/{user_id}/avatar")
async def get_user_avatar(
    user_id: str,
    current_user: User = Depends(get_current_user),
) -> FileResponse:
    disk_path, mime = await UserService().get_avatar_file(current_user, user_id)
    return FileResponse(path=str(disk_path), media_type=mime, headers={"X-Content-Type-Options": "nosniff"})


@router.get("/{user_id}", response_model=UserSummary)
async def get_user(
    user_id: str,
    current_user: User = Depends(get_current_user),
) -> UserSummary:
    return await UserService().get_user(current_user, user_id)
