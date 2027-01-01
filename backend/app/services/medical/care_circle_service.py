"""CareCircle management, role-based consent checks, and care-team chat syncing."""

from typing import Literal, Optional

from beanie import PydanticObjectId
from beanie.operators import Or
from fastapi import HTTPException, status

from backend.app.models.conversation import Conversation
from backend.app.models.medical.care_circle import CareCircle, ConsentSettings
from backend.app.models.user import User
from backend.app.repositories.conversation_repository import ConversationRepository
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.conversation import ConversationOut
from backend.app.schemas.medical import (
    CareCircleCreateRequest,
    CareCircleMemberRequest,
    CareCircleOut,
    CareCircleUpdateRequest,
    ConsentSettingsSchema,
    ConsentUpdateRequest,
    OnboardingUpdateRequest,
    PeerBuddyOut,
    StatusBroadcastRequest,
)
from backend.app.services.auth_service import AuthService
from backend.app.services.medical.anatomy_localization import localization_to_out, maybe_refresh_circle_localization
from backend.app.services.medical.audit_service import AuditService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager


class CareCircleService:
    """Manages patient CareCircles, consent rules, and linked group chats."""

    def __init__(self) -> None:
        self.user_repo = UserRepository()
        self.conv_repo = ConversationRepository()
        self.auth_service = AuthService()
        self.audit = AuditService()

    async def _upsert_circle_room(
        self,
        *,
        existing_id: Optional[PydanticObjectId],
        name: str,
        room_type: Literal["clinical", "family"],
        members: list[PydanticObjectId],
        admins: list[PydanticObjectId],
        circle: CareCircle,
    ) -> PydanticObjectId:
        now = utc_now()
        if existing_id is not None:
            conv = await self.conv_repo.get_by_id(existing_id)
            if conv is not None:
                conv.name = name
                conv.room_type = room_type
                conv.care_circle_id = circle.id
                conv.member_ids = members
                conv.admin_ids = admins
                conv.updated_at = now
                await conv.save()
                return conv.id

        conv = Conversation(
            type="group",
            room_type=room_type,
            care_circle_id=circle.id,
            name=name,
            member_ids=members,
            admin_ids=admins,
            created_by=circle.patient_id,
            created_at=now,
            updated_at=now,
        )
        await self.conv_repo.create(conv)
        return conv.id

    async def _sync_circle_conversation(self, circle: CareCircle, patient: User) -> Optional[PydanticObjectId]:
        clinical_members: list[PydanticObjectId] = [circle.patient_id]
        for uid in [*circle.caregiver_ids, *circle.clinician_ids]:
            if uid not in clinical_members:
                clinical_members.append(uid)

        family_members: list[PydanticObjectId] = [circle.patient_id]
        for uid in [*circle.caregiver_ids, *(getattr(circle, "family_ids", []) or [])]:
            if uid not in family_members:
                family_members.append(uid)

        clin_id = await self._upsert_circle_room(
            existing_id=circle.clinical_conversation_id or circle.primary_conversation_id,
            name=f"{patient.display_name}'s Clinical Room",
            room_type="clinical",
            members=clinical_members,
            admins=[circle.patient_id, *circle.clinician_ids],
            circle=circle,
        )
        fam_id = await self._upsert_circle_room(
            existing_id=circle.family_conversation_id,
            name=f"{patient.display_name}'s Family & Friends",
            room_type="family",
            members=family_members,
            admins=[circle.patient_id, *circle.caregiver_ids],
            circle=circle,
        )
        circle.primary_conversation_id = clin_id
        circle.clinical_conversation_id = clin_id
        circle.family_conversation_id = fam_id
        await circle.save()
        return clin_id

    async def ensure_patient_circle(self, patient: User) -> CareCircle:
        """Get or create a CareCircle for a patient user."""
        existing = await CareCircle.find_one(CareCircle.patient_id == patient.id)
        if existing is not None:
            if existing.primary_conversation_id is None or existing.clinical_conversation_id is None or existing.family_conversation_id is None:
                await self._sync_circle_conversation(existing, patient)
            return existing
        now = utc_now()
        circle = CareCircle(
            patient_id=patient.id,
            biological_sex=getattr(patient, "biological_sex", None),
            consent_settings=ConsentSettings(),
            created_at=now,
            updated_at=now,
        )
        await circle.insert()
        await self._sync_circle_conversation(circle, patient)
        return circle

    async def create_or_update_circle(
        self, current_user: User, payload: CareCircleCreateRequest
    ) -> CareCircleOut:
        if payload.patient_id and payload.patient_id != str(current_user.id):
            pid = parse_object_id(payload.patient_id, "patient_id")
            circle = await CareCircle.find_one(CareCircle.patient_id == pid)
            if circle is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Not permitted to create or join another patient's Care Circle",
                )
            if current_user.role != "clinician" or current_user.id not in circle.clinician_ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You are not assigned to this patient's Care Circle",
                )
            target_patient = await self.user_repo.get_by_id(circle.patient_id)
            if target_patient is None or not target_patient.is_active:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient user not found")
        else:
            if current_user.role != "patient":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only patient accounts own a personal Care Circle",
                )
            target_patient = current_user
            circle = await self.ensure_patient_circle(target_patient)

        if payload.cancer_type is not None:
            circle.cancer_type = payload.cancer_type.strip() or None
        if payload.diagnosis_summary is not None:
            circle.diagnosis_summary = payload.diagnosis_summary.strip() or None
        if payload.stage is not None:
            circle.stage = payload.stage.strip() or None
        if payload.allergies:
            circle.allergies = [a.strip() for a in payload.allergies if a.strip()][:20]
        if payload.emergency_contact_name is not None:
            circle.emergency_contact_name = payload.emergency_contact_name.strip() or None
        if payload.emergency_contact_phone is not None:
            circle.emergency_contact_phone = payload.emergency_contact_phone.strip() or None
        if payload.height_cm is not None:
            circle.height_cm = payload.height_cm
        if payload.age_years is not None:
            circle.age_years = payload.age_years
        if payload.biological_sex is not None:
            circle.biological_sex = payload.biological_sex
            target_patient = await self.user_repo.get_by_id(circle.patient_id)
            if target_patient and getattr(target_patient, "biological_sex", None) != payload.biological_sex:
                target_patient.biological_sex = payload.biological_sex
                await target_patient.save()
        if payload.cancer_type is not None or payload.diagnosis_summary is not None:
            maybe_refresh_circle_localization(circle, "Care Profile")
        circle.updated_at = utc_now()
        await circle.save()
        await self._sync_circle_conversation(circle, target_patient)
        return await self.to_out(circle, viewer=current_user)

    async def require_access(
        self,
        user: User,
        circle_id_str: str,
        *,
        scope: Literal["general", "reports", "symptoms", "meds", "ai_briefs", "family", "admin_intake", "hospital_ops"] = "general",
        audit_action: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> CareCircle:
        cid = parse_object_id(circle_id_str, "care_circle_id")
        circle = await CareCircle.get(cid)
        if circle is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Care circle not found")

        is_patient = circle.patient_id == user.id
        is_caregiver = user.id in circle.caregiver_ids
        is_clinician = user.id in circle.clinician_ids
        is_family = user.id in (getattr(circle, "family_ids", []) or [])
        is_admin = getattr(user, "role", "patient") == "hospital_admin"
        is_assigned_admin = is_admin and user.id in (getattr(circle, "assigned_admin_ids", []) or [])

        if is_admin and not (is_patient or is_caregiver or is_clinician):
            if not is_assigned_admin:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Hospital Admin is not assigned to this patient's Care Circle",
                )
            if scope not in ("reports", "admin_intake", "hospital_ops"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Hospital Admin access is limited to intake and document vault operations",
                )
            if (
                scope == "reports"
                and audit_action in ("list_reports", "download_report")
                and getattr(circle.consent_settings, "hospital_admin_dropbox_only", False)
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Patient enabled Hospital Upload-Only Drop-Box mode for reports",
                )
        elif not (is_patient or is_caregiver or is_clinician):
            if is_family and scope == "family":
                pass
            else:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=(
                        "Family & Friends access is limited to Family Room, Status Updates, and Help Board"
                        if is_family
                        else "Not a member of this Care Circle"
                    ),
                )

        if is_caregiver and not is_patient:
            if scope == "reports" and not circle.consent_settings.caregiver_reports:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Patient has restricted caregiver access to lab reports")
            if scope == "symptoms" and not circle.consent_settings.caregiver_symptoms:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Patient has restricted caregiver access to symptom logs")
            if scope == "meds" and not circle.consent_settings.caregiver_meds:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Patient has restricted caregiver access to medications")

        if is_clinician and not is_patient and scope == "ai_briefs" and not circle.consent_settings.clinician_ai_briefs:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Patient has restricted clinician access to AI briefs")

        if audit_action and not is_patient:
            await self.audit.record(
                actor_id=user.id,
                patient_id=circle.patient_id,
                care_circle_id=circle.id,
                action=audit_action,
                resource_type=scope,
                resource_id=str(circle.id),
                ip_address=ip_address,
            )
        return circle

    async def list_accessible_circles(self, user: User) -> list[CareCircle]:
        conditions = [
            CareCircle.patient_id == user.id,
            CareCircle.caregiver_ids == user.id,
            CareCircle.clinician_ids == user.id,
            CareCircle.family_ids == user.id,
        ]
        if getattr(user, "role", "patient") == "hospital_admin":
            conditions.append(CareCircle.assigned_admin_ids == user.id)
        circles = await CareCircle.find(Or(*conditions)).sort("-updated_at").to_list()
        if not circles and user.role == "patient":
            circles = [await self.ensure_patient_circle(user)]
        return circles

    async def list_my_circles(self, user: User) -> list[CareCircleOut]:
        circles = await self.list_accessible_circles(user)
        return [await self.to_out(c, viewer=user) for c in circles]

    async def update_circle(
        self, user: User, circle_id: str, payload: CareCircleUpdateRequest
    ) -> CareCircleOut:
        circle = await self.require_access(user, circle_id)
        if user.id != circle.patient_id and user.id not in circle.clinician_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only patient or assigned clinician can edit diagnosis metadata")
        if payload.cancer_type is not None:
            circle.cancer_type = payload.cancer_type.strip() or None
        if payload.diagnosis_summary is not None:
            circle.diagnosis_summary = payload.diagnosis_summary.strip() or None
        if payload.stage is not None:
            circle.stage = payload.stage.strip() or None
        if payload.allergies is not None:
            circle.allergies = [a.strip() for a in payload.allergies if a.strip()][:20]
        if payload.emergency_contact_name is not None:
            circle.emergency_contact_name = payload.emergency_contact_name.strip() or None
        if payload.emergency_contact_phone is not None:
            circle.emergency_contact_phone = payload.emergency_contact_phone.strip() or None
        if payload.height_cm is not None:
            circle.height_cm = payload.height_cm
        if payload.age_years is not None:
            circle.age_years = payload.age_years
        if payload.biological_sex is not None:
            circle.biological_sex = payload.biological_sex
            target_patient = await self.user_repo.get_by_id(circle.patient_id)
            if target_patient and getattr(target_patient, "biological_sex", None) != payload.biological_sex:
                target_patient.biological_sex = payload.biological_sex
                await target_patient.save()
        if payload.cancer_type is not None or payload.diagnosis_summary is not None:
            maybe_refresh_circle_localization(circle, "Care Profile")
        circle.updated_at = utc_now()
        await circle.save()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "profile"},
        )
        return await self.to_out(circle, viewer=user)

    async def update_onboarding(
        self, user: User, circle_id: str, payload: OnboardingUpdateRequest
    ) -> CareCircleOut:
        circle = await self.require_access(user, circle_id)
        if payload.onboarding_dismissed is not None:
            circle.onboarding_dismissed = payload.onboarding_dismissed
        if payload.onboarding_completed_keys is not None:
            allowed = {"profile", "cycle", "team", "checkin"}
            circle.onboarding_completed_keys = [k for k in payload.onboarding_completed_keys if k in allowed][:10]
        circle.updated_at = utc_now()
        await circle.save()
        return await self.to_out(circle, viewer=user)

    async def add_member(
        self, user: User, circle_id: str, payload: CareCircleMemberRequest
    ) -> CareCircleOut:
        circle = await self.require_access(user, circle_id)
        if user.id != circle.patient_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patient approval or an assigned Hospital Admin action is required to add Care Circle members",
            )
        target_oid = parse_object_id(payload.user_id, "user_id")
        target_user = await self.user_repo.get_by_id(target_oid)
        if target_user is None or not target_user.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found")
        if target_oid == circle.patient_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Patient is already the circle owner")

        if payload.circle_role == "caregiver":
            if target_oid not in circle.caregiver_ids:
                circle.caregiver_ids.append(target_oid)
            if target_oid in circle.clinician_ids:
                circle.clinician_ids.remove(target_oid)
            if target_oid in circle.family_ids:
                circle.family_ids.remove(target_oid)
        elif payload.circle_role == "family":
            if target_oid not in circle.family_ids:
                circle.family_ids.append(target_oid)
            if target_oid in circle.caregiver_ids:
                circle.caregiver_ids.remove(target_oid)
            if target_oid in circle.clinician_ids:
                circle.clinician_ids.remove(target_oid)
        else:
            if target_oid not in circle.clinician_ids:
                circle.clinician_ids.append(target_oid)
            if target_oid in circle.caregiver_ids:
                circle.caregiver_ids.remove(target_oid)
            if target_oid in circle.family_ids:
                circle.family_ids.remove(target_oid)

        circle.updated_at = utc_now()
        await circle.save()
        patient = await self.user_repo.get_by_id(circle.patient_id)
        if patient:
            await self._sync_circle_conversation(circle, patient)
        return await self.to_out(circle, viewer=user)

    async def remove_member(self, user: User, circle_id: str, member_user_id: str) -> CareCircleOut:
        circle = await self.require_access(user, circle_id)
        target_oid = parse_object_id(member_user_id, "user_id")
        if user.id != circle.patient_id and user.id != target_oid:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the patient or member themselves can remove this link")
        if target_oid in circle.clinician_ids:
            remaining_clinicians = [uid for uid in circle.clinician_ids if uid != target_oid]
            if not remaining_clinicians:
                from backend.app.models.medical.triage_alert import TriageAlert

                open_red = await TriageAlert.find_one(
                    {
                        "care_circle_id": circle.id,
                        "severity": "red",
                        "status": {"$in": ["open", "acknowledged"]},
                    }
                )
                if open_red is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Cannot remove the only assigned clinician while a RED alert is open. Submit a clinician change request so care can be transitioned safely.",
                    )
        if target_oid in circle.caregiver_ids:
            circle.caregiver_ids.remove(target_oid)
        if target_oid in circle.family_ids:
            circle.family_ids.remove(target_oid)
        if target_oid in circle.clinician_ids:
            circle.clinician_ids.remove(target_oid)
        circle.updated_at = utc_now()
        await circle.save()
        patient = await self.user_repo.get_by_id(circle.patient_id)
        if patient:
            await self._sync_circle_conversation(circle, patient)
        from backend.app.api.share import revoke_share_links_by_creator_for_circle
        from backend.app.database.redis_store import redis_store

        await redis_store.delete(f"oncocircle:roster:{target_oid}")
        await revoke_share_links_by_creator_for_circle(str(target_oid), str(circle.id))
        room_ids = {
            str(rid)
            for rid in (circle.clinical_conversation_id, circle.family_conversation_id, circle.primary_conversation_id)
            if rid is not None
        }
        await ws_manager.clear_active_conversation_for_user(str(target_oid), room_ids)
        for rid in room_ids:
            await ws_manager.send_to_user(str(target_oid), WSEventType.CONVERSATION_REMOVED, {"conversation_id": rid})
        return await self.to_out(circle, viewer=user)

    async def request_clinician_change(
        self,
        user: User,
        circle_id: str,
        *,
        reason: str,
        current_clinician_id: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> dict[str, str]:
        circle = await self.require_access(user, circle_id, scope="general")
        if user.id != circle.patient_id and user.id not in circle.caregiver_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the patient or assigned caregiver can submit a clinician change request.",
            )
        clean_reason = (reason or "").strip()[:500]
        if len(clean_reason) < 3:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Please provide a brief reason (at least 3 characters).")
        await self.audit.record(
            actor_id=user.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="request_clinician_change",
            resource_type="care_circle",
            resource_id=str(circle.id),
            reason=clean_reason,
            details={"current_clinician_id": current_clinician_id},
            ip_address=ip_address,
        )
        notify_ids = [str(uid) for uid in {*circle.clinician_ids, *(getattr(circle, "assigned_admin_ids", []) or [])}]
        if notify_ids:
            await ws_manager.broadcast_to_users(
                notify_ids,
                WSEventType.CLINICAL_UPDATED,
                {"care_circle_id": str(circle.id), "kind": "clinician_change_requested"},
            )
        return {
            "status": "request_recorded",
            "care_circle_id": circle_id,
            "message": "Clinician change request recorded. Your current clinician remains assigned until care is transitioned safely.",
        }

    async def update_consent(
        self, user: User, circle_id: str, payload: ConsentUpdateRequest
    ) -> CareCircleOut:
        circle = await self.require_access(user, circle_id)
        if user.id != circle.patient_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the patient can change privacy consent settings")
        changes: dict[str, dict[str, bool]] = {}
        for field in (
            "caregiver_diagnosis",
            "caregiver_reports",
            "caregiver_symptoms",
            "caregiver_meds",
            "clinician_ai_briefs",
            "hospital_admin_dropbox_only",
        ):
            new_val = getattr(payload, field, None)
            if new_val is not None:
                old_val = bool(getattr(circle.consent_settings, field, False))
                setattr(circle.consent_settings, field, bool(new_val))
                if old_val != bool(new_val):
                    changes[field] = {"before": old_val, "after": bool(new_val)}
        circle.updated_at = utc_now()
        await circle.save()
        if changes:
            await self.audit.record(
                actor_id=user.id,
                patient_id=circle.patient_id,
                care_circle_id=circle.id,
                action="update_consent_settings",
                resource_type="care_circle",
                resource_id=str(circle.id),
                details={"changes": changes},
            )
        return await self.to_out(circle, viewer=user)

    async def update_onboarding(
        self, user: User, circle_id: str, payload: OnboardingUpdateRequest
    ) -> CareCircleOut:
        circle = await self.require_access(user, circle_id)
        if payload.onboarding_dismissed is not None:
            circle.onboarding_dismissed = payload.onboarding_dismissed
        if payload.onboarding_completed_keys is not None:
            allowed = {"profile", "cycle", "team", "checkin"}
            circle.onboarding_completed_keys = [k for k in payload.onboarding_completed_keys if k in allowed][:10]
        circle.updated_at = utc_now()
        await circle.save()
        return await self.to_out(circle, viewer=user)

    async def update_status_broadcast(
        self, user: User, circle_id: str, payload: StatusBroadcastRequest
    ) -> CareCircleOut:
        circle = await self.require_access(user, circle_id)
        if user.id != circle.patient_id and user.id not in circle.caregiver_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only patient or caregiver can update status broadcast")
        text = payload.status_broadcast.strip() if payload.status_broadcast else None
        circle.status_broadcast = text or None
        circle.status_updated_at = utc_now()
        circle.updated_at = utc_now()
        await circle.save()
        out = await self.to_out(circle, viewer=user)
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CIRCLE_STATUS_UPDATED,
            {
                "care_circle_id": out.id,
                "status_broadcast": out.status_broadcast,
                "status_updated_at": out.status_updated_at.isoformat() if out.status_updated_at else None,
            },
        )
        return out

    async def list_peer_buddies(self, current_user: User) -> list[PeerBuddyOut]:
        my_circle = await CareCircle.find_one(CareCircle.patient_id == current_user.id)
        my_cancer = (my_circle.cancer_type or "").strip().lower() if my_circle else ""
        circles = await CareCircle.find(CareCircle.share_for_peer_buddy == True).to_list()  # noqa: E712
        other_pids = [c.patient_id for c in circles if c.patient_id != current_user.id]
        users = await self.user_repo.get_by_ids(other_pids)
        umap = {u.id: u for u in users if u.is_active}
        results: list[PeerBuddyOut] = []
        for c in circles:
            if c.patient_id not in umap:
                continue
            other_cancer = (c.cancer_type or "").strip().lower()
            same = bool(my_cancer and other_cancer and my_cancer == other_cancer)
            results.append(
                PeerBuddyOut(
                    user=self.auth_service.to_user_summary(umap[c.patient_id]),
                    cancer_type=c.cancer_type,
                    same_cancer_match=same,
                )
            )
        results.sort(key=lambda r: (not r.same_cancer_match, r.user.display_name.lower()))
        return results

    async def connect_peer_buddy(self, current_user: User, buddy_user_id: str) -> ConversationOut:
        buddy_oid = parse_object_id(buddy_user_id, "buddy_user_id")
        if buddy_oid == current_user.id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot connect with yourself")
        buddy = await self.user_repo.get_by_id(buddy_oid)
        if buddy is None or not buddy.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Peer buddy not found")
        pair_sorted = sorted([str(current_user.id), str(buddy_oid)])
        pair_key = f"{pair_sorted[0]}:{pair_sorted[1]}"
        existing = await self.conv_repo.get_private_by_pair_key(pair_key)
        if existing is not None:
            if existing.room_type != "peer_buddy":
                existing.room_type = "peer_buddy"
                await existing.save()
            from backend.app.services.conversation_service import ConversationService

            return await ConversationService().to_conversation_out(existing, current_user.id)

        from backend.app.models.conversation import MemberReadState

        now = utc_now()
        conv = Conversation(
            type="private",
            room_type="peer_buddy",
            name=None,
            member_ids=[current_user.id, buddy_oid],
            admin_ids=[current_user.id, buddy_oid],
            created_by=current_user.id,
            private_pair_key=pair_key,
            member_states={
                str(current_user.id): MemberReadState(last_read_at=now),
                str(buddy_oid): MemberReadState(last_read_at=now),
            },
            created_at=now,
            updated_at=now,
        )
        await self.conv_repo.create(conv)
        from backend.app.services.conversation_service import ConversationService

        return await ConversationService().to_conversation_out(conv, current_user.id)

    async def to_out(self, circle: CareCircle, viewer: Optional[User] = None) -> CareCircleOut:
        fam_ids = list(getattr(circle, "family_ids", []) or [])
        all_ids = list({circle.patient_id, *circle.caregiver_ids, *fam_ids, *circle.clinician_ids})
        users = await self.user_repo.get_by_ids(all_ids)
        umap = {u.id: self.auth_service.to_user_summary(u) for u in users}
        redact_clinical = bool(
            viewer is not None
            and viewer.id in fam_ids
            and viewer.id != circle.patient_id
            and viewer.id not in circle.caregiver_ids
            and viewer.id not in circle.clinician_ids
        )
        is_cg_only = bool(
            viewer is not None
            and viewer.id in circle.caregiver_ids
            and viewer.id != circle.patient_id
            and viewer.id not in circle.clinician_ids
        )
        redact_diagnosis = redact_clinical or (
            is_cg_only and not bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
        )
        redact_reports = redact_clinical or (
            is_cg_only and not bool(getattr(circle.consent_settings, "caregiver_reports", False))
        )
        loc_out = None if redact_diagnosis else localization_to_out(getattr(circle, "cancer_localization", None))
        if (
            loc_out is not None
            and redact_reports
            and loc_out.source_report_title not in (None, "Care Profile", "Hospital Intake")
        ):
            loc_out = loc_out.model_copy(
                update={
                    "source_report_title": None,
                    "lesion_summary": None,
                    "baseline_cm": None,
                    "current_cm": None,
                }
            )
        return CareCircleOut(
            id=str(circle.id),
            patient_id=str(circle.patient_id),
            patient=umap.get(circle.patient_id),
            caregivers=[umap[uid] for uid in circle.caregiver_ids if uid in umap],
            family_members=[umap[uid] for uid in fam_ids if uid in umap],
            clinicians=[] if redact_clinical else [umap[uid] for uid in circle.clinician_ids if uid in umap],
            primary_conversation_id=None if redact_clinical else (str(circle.primary_conversation_id) if circle.primary_conversation_id else None),
            clinical_conversation_id=None if redact_clinical else (str(circle.clinical_conversation_id or circle.primary_conversation_id) if (circle.clinical_conversation_id or circle.primary_conversation_id) else None),
            family_conversation_id=str(circle.family_conversation_id) if circle.family_conversation_id else None,
            cancer_type=None if redact_diagnosis else circle.cancer_type,
            diagnosis_summary=None if redact_diagnosis else circle.diagnosis_summary,
            cancer_localization=loc_out,
            stage=None if redact_diagnosis else circle.stage,
            allergies=[] if redact_clinical else circle.allergies,
            emergency_contact_name=circle.emergency_contact_name,
            emergency_contact_phone=circle.emergency_contact_phone,
            height_cm=None if redact_clinical else getattr(circle, "height_cm", None),
            age_years=None if redact_clinical else getattr(circle, "age_years", None),
            biological_sex=None if redact_clinical else getattr(circle, "biological_sex", None),
            status_broadcast=circle.status_broadcast,
            status_updated_at=ensure_utc(circle.status_updated_at),
            share_for_peer_buddy=circle.share_for_peer_buddy,
            consent_settings=ConsentSettingsSchema(**circle.consent_settings.model_dump()),
            onboarding_dismissed=bool(getattr(circle, "onboarding_dismissed", False)),
            onboarding_completed_keys=list(getattr(circle, "onboarding_completed_keys", []) or []),
            created_at=ensure_utc(circle.created_at) or utc_now(),
            updated_at=ensure_utc(circle.updated_at) or utc_now(),
        )
