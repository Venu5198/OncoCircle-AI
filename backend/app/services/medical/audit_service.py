"""Immutable clinical data access audit logging service."""

from typing import Optional

from beanie import PydanticObjectId

from backend.app.models.medical.audit_log import PhiAuditLog
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.medical import PhiAuditLogOut
from backend.app.utils import ensure_utc, utc_now


class AuditService:
    """Writes and queries clinical PHI access audit logs."""

    def __init__(self) -> None:
        self.user_repo = UserRepository()

    async def record(
        self,
        *,
        actor_id: Optional[PydanticObjectId],
        patient_id: PydanticObjectId,
        care_circle_id: PydanticObjectId,
        action: str,
        resource_type: str,
        resource_id: Optional[str] = None,
        reason: Optional[str] = None,
        details: Optional[dict] = None,
        ip_address: Optional[str] = None,
        actor_label: Optional[str] = None,
        actor_role: Optional[str] = None,
    ) -> PhiAuditLog:
        entry = PhiAuditLog(
            actor_id=actor_id,
            actor_label=actor_label[:80] if actor_label else None,
            actor_role_override=actor_role[:40] if actor_role else None,
            patient_id=patient_id,
            care_circle_id=care_circle_id,
            action=action[:60],
            resource_type=resource_type[:60],
            resource_id=resource_id[:64] if resource_id else None,
            reason=reason[:1000] if reason else None,
            details=details,
            ip_address=ip_address[:64] if ip_address else None,
            created_at=utc_now(),
        )
        await entry.insert()
        return entry

    async def list_for_circle(
        self, care_circle_id: PydanticObjectId, limit: int = 50
    ) -> list[PhiAuditLogOut]:
        rows = (
            await PhiAuditLog.find(PhiAuditLog.care_circle_id == care_circle_id)
            .sort("-created_at")
            .limit(min(max(limit, 1), 200))
            .to_list()
        )
        actor_ids = list({r.actor_id for r in rows if r.actor_id is not None})
        actors = await self.user_repo.get_by_ids(actor_ids) if actor_ids else []
        actor_map: dict[PydanticObjectId, User] = {u.id: u for u in actors}
        out: list[PhiAuditLogOut] = []
        for row in rows:
            if row.actor_id is None:
                out.append(
                    PhiAuditLogOut(
                        id=str(row.id),
                        actor_id="anonymous",
                        actor_name=row.actor_label or "Anonymous Visitor",
                        actor_role=row.actor_role_override or "anonymous",
                        action=row.action,
                        resource_type=row.resource_type,
                        resource_id=row.resource_id,
                        reason=getattr(row, "reason", None),
                        details=getattr(row, "details", None),
                        ip_address=row.ip_address,
                        created_at=ensure_utc(row.created_at) or utc_now(),
                    )
                )
                continue
            actor = actor_map.get(row.actor_id)
            out.append(
                PhiAuditLogOut(
                    id=str(row.id),
                    actor_id=str(row.actor_id),
                    actor_name=actor.display_name if actor else (row.actor_label or "User"),
                    actor_role=actor.role if actor else (row.actor_role_override or "patient"),
                    action=row.action,
                    resource_type=row.resource_type,
                    resource_id=row.resource_id,
                    ip_address=row.ip_address,
                    created_at=ensure_utc(row.created_at) or utc_now(),
                )
            )
        return out
