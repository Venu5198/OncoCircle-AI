"""Family & Friends Help Request Board service."""

from fastapi import HTTPException, status

from backend.app.models.medical.care_circle import CareCircle
from backend.app.models.medical.help_request import HelpRequest
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.medical import HelpRequestCreate, HelpRequestOut
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager


class HelpService:
    """Manages practical ride/meal/grocery help requests inside Care Circles."""

    def __init__(self) -> None:
        self.circle_service = CareCircleService()
        self.user_repo = UserRepository()

    @staticmethod
    def _to_out(item: HelpRequest, creator_name: str) -> HelpRequestOut:
        return HelpRequestOut(
            id=str(item.id),
            care_circle_id=str(item.care_circle_id),
            patient_id=str(item.patient_id),
            created_by_id=str(item.created_by_id),
            created_by_name=creator_name,
            title=item.title,
            category=item.category,
            needed_at=ensure_utc(item.needed_at),
            notes=item.notes,
            status=item.status,
            claimed_by_id=str(item.claimed_by_id) if item.claimed_by_id else None,
            claimed_by_name=item.claimed_by_name,
            created_at=ensure_utc(item.created_at) or utc_now(),
        )

    async def _broadcast(self, circle: CareCircle, out: HelpRequestOut) -> None:
        fam_ids = getattr(circle, "family_ids", []) or []
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *fam_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(recipients, WSEventType.HELP_UPDATED, out.model_dump(mode="json"))
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CALENDAR_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "help_request", "status": out.status},
        )

    async def list_requests(self, current_user: User, circle_id: str) -> list[HelpRequestOut]:
        circle = await self.circle_service.require_access(current_user, circle_id, scope="family")
        rows = await HelpRequest.find(HelpRequest.care_circle_id == circle.id).sort("-created_at").limit(60).to_list()
        cids = list({r.created_by_id for r in rows})
        users = await self.user_repo.get_by_ids(cids)
        umap = {u.id: u.display_name for u in users}
        return [self._to_out(r, umap.get(r.created_by_id, "Care Member")) for r in rows]

    async def create_request(self, current_user: User, circle_id: str, payload: HelpRequestCreate) -> HelpRequestOut:
        circle = await self.circle_service.require_access(current_user, circle_id, scope="family")
        now = utc_now()
        item = HelpRequest(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            created_by_id=current_user.id,
            title=payload.title.strip(),
            category=payload.category,
            needed_at=ensure_utc(payload.needed_at),
            notes=payload.notes.strip() if payload.notes else None,
            status="open",
            created_at=now,
            updated_at=now,
        )
        await item.insert()
        out = self._to_out(item, current_user.display_name)
        await self._broadcast(circle, out)
        return out

    async def claim_request(self, current_user: User, request_id: str) -> HelpRequestOut:
        oid = parse_object_id(request_id, "help_request_id")
        item = await HelpRequest.get(oid)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Help request not found")
        circle = await self.circle_service.require_access(current_user, str(item.care_circle_id), scope="family")
        if item.status == "completed":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Help request already completed")
        item.status = "claimed"
        item.claimed_by_id = current_user.id
        item.claimed_by_name = current_user.display_name
        item.updated_at = utc_now()
        await item.save()
        creator = await self.user_repo.get_by_id(item.created_by_id)
        out = self._to_out(item, creator.display_name if creator else "Care Member")
        await self._broadcast(circle, out)
        return out

    async def complete_request(self, current_user: User, request_id: str) -> HelpRequestOut:
        oid = parse_object_id(request_id, "help_request_id")
        item = await HelpRequest.get(oid)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Help request not found")
        circle = await self.circle_service.require_access(current_user, str(item.care_circle_id), scope="family")
        item.status = "completed"
        item.updated_at = utc_now()
        await item.save()
        creator = await self.user_repo.get_by_id(item.created_by_id)
        out = self._to_out(item, creator.display_name if creator else "Care Member")
        await self._broadcast(circle, out)
        return out
