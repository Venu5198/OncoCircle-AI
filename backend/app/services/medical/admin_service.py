"""Hospital Management (hospital_admin) onboarding, member assignment, and document intake service."""

import secrets
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException, UploadFile, status

from backend.app.models.medical.care_circle import CancerLocalization, CareCircle, ConsentSettings
from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.medical.medication import Medication
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.admin import (
    AdminClaimOut,
    AdminMemberLinkRequest,
    AdminOverviewOut,
    AdminPatientCreateRequest,
    AdminPatientPatchRequest,
    AdminPatientRowOut,
    AdminStaffDirectoryOut,
    ClinicianVerifyRegRequest,
    StaffInvitationCreatedOut,
    StaffInvitationCreateRequest,
    StaffInvitationOut,
)
from backend.app.schemas.medical import MedicalReportOut, PhiAuditLogOut
from backend.app.services.agent.agent_manager import AgentManager
from backend.app.services.auth_service import AuthService
from backend.app.services.medical.activity_service import ActivityService
from backend.app.services.medical.anatomy_localization import (
    extract_cancer_localization,
    localization_to_out,
    maybe_refresh_circle_localization,
)
from backend.app.services.medical.audit_service import AuditService
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.services.medical.report_service import ReportService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager

CLAIM_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class AdminService:
    """Strict hospital_admin backend service — intake & vault only, zero clinical SOAP or family chat read access."""

    def __init__(self) -> None:
        self.user_repo = UserRepository()
        self.auth_service = AuthService()
        self.circle_service = CareCircleService()
        self.audit = AuditService()

    @staticmethod
    def _require_admin(user: User) -> None:
        if getattr(user, "role", "patient") != "hospital_admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Hospital Management (hospital_admin) role required",
            )

    @staticmethod
    def _generate_claim_code() -> str:
        return "".join(secrets.choice(CLAIM_CODE_ALPHABET) for _ in range(8))

    async def get_overview(self, admin: User) -> AdminOverviewOut:
        self._require_admin(admin)
        circles = (
            await CareCircle.find(CareCircle.assigned_admin_ids == admin.id)
            .sort("-updated_at")
            .limit(200)
            .to_list()
        )
        circle_ids = [c.id for c in circles]
        member_ids: set = set()
        for c in circles:
            member_ids.add(c.patient_id)
            member_ids.update(c.clinician_ids)
            member_ids.update(c.caregiver_ids)
            member_ids.update(getattr(c, "family_ids", []) or [])

        clinicians_all = await User.find(User.role == "clinician", User.is_active == True).sort("display_name").limit(200).to_list()  # noqa: E712
        linked_users = await self.user_repo.get_by_ids(member_ids) if member_ids else []
        user_by_id = {u.id: u for u in clinicians_all if u.is_active}
        for u in linked_users:
            if u.is_active:
                user_by_id[u.id] = u
        all_users = sorted(user_by_id.values(), key=lambda x: x.display_name.lower())
        umap = {u.id: u for u in all_users}
        smap = {u.id: self.auth_service.to_user_summary(u) for u in all_users}

        all_reports = (
            await MedicalReport.find(
                {
                    "care_circle_id": {"$in": circle_ids},
                    "record_status": {"$nin": ["dismissed", "superseded"]},
                }
            ).to_list()
            if circle_ids
            else []
        )
        rep_by_circle: dict = {}
        for r in all_reports:
            rep_by_circle.setdefault(r.care_circle_id, []).append(r)

        all_cycles = (
            await TreatmentCycle.find(
                {"care_circle_id": {"$in": circle_ids}, "status": "active"}
            ).to_list()
            if circle_ids
            else []
        )
        cyc_by_circle: dict = {}
        for cy in all_cycles:
            cyc_by_circle.setdefault(cy.care_circle_id, []).append(cy)

        rows: list[AdminPatientRowOut] = []
        claimed_cnt = 0
        pending_cnt = 0
        for c in circles:
            pat = umap.get(c.patient_id)
            if pat is None:
                continue
            is_claimed = bool(getattr(pat, "is_claimed", True))
            if is_claimed:
                claimed_cnt += 1
            else:
                pending_cnt += 1
            c_reps = rep_by_circle.get(c.id, [])
            unrev = sum(1 for r in c_reps if r.reviewed_at is None)
            c_cycles = cyc_by_circle.get(c.id, [])
            phase = ActivityService.compute_cycle_phase(c_cycles) if c_cycles else None
            fam_ids = getattr(c, "family_ids", []) or []
            rows.append(
                AdminPatientRowOut(
                    care_circle_id=str(c.id),
                    patient_id=str(c.patient_id),
                    username=pat.username,
                    display_name=pat.display_name,
                    avatar=pat.avatar,
                    cancer_type=c.cancer_type,
                    biological_sex=getattr(c, "biological_sex", None) or getattr(pat, "biological_sex", None),
                    cancer_localization=localization_to_out(getattr(c, "cancer_localization", None)),
                    stage=c.stage,
                    active_regimen=phase.regimen_name if phase and phase.has_active_cycle else None,
                    cycle_day=phase.cycle_day if phase and phase.has_active_cycle else None,
                    is_claimed=is_claimed,
                    dropbox_only=bool(getattr(c.consent_settings, "hospital_admin_dropbox_only", False)),
                    report_count=len(c_reps),
                    unreviewed_reports=unrev,
                    clinicians=[smap[uid] for uid in c.clinician_ids if uid in smap],
                    caregivers=[smap[uid] for uid in c.caregiver_ids if uid in smap],
                    family_members=[smap[uid] for uid in fam_ids if uid in smap],
                    created_at=ensure_utc(c.created_at) or utc_now(),
                )
            )

        directory = AdminStaffDirectoryOut(
            clinicians=[smap[u.id] for u in all_users if u.role == "clinician"],
            caregivers=[smap[u.id] for u in all_users if u.role == "caregiver"],
            family_members=[smap[u.id] for u in all_users if u.role == "family"],
        )
        return AdminOverviewOut(
            total_patients=len(rows),
            claimed_patients=claimed_cnt,
            pending_claim_patients=pending_cnt,
            total_reports=len(all_reports),
            unreviewed_reports=sum(1 for r in all_reports if r.reviewed_at is None),
            patients=rows,
            directory=directory,
        )

    async def create_patient_profile(
        self,
        admin: User,
        payload: AdminPatientCreateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> AdminClaimOut:
        self._require_admin(admin)
        existing = await self.user_repo.get_by_username(payload.username)
        if existing is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username is already taken")

        now = utc_now()
        raw_claim = self._generate_claim_code()
        expires_at = now + timedelta(days=7)
        patient = User(
            username=payload.username,
            display_name=payload.display_name.strip(),
            password_hash=self.auth_service.hash_password(secrets.token_urlsafe(24)),
            role="patient",
            biological_sex=payload.biological_sex,
            is_claimed=False,
            created_by_admin_id=admin.id,
            claim_code_hash=self.auth_service.hash_token(raw_claim),
            claim_code_expires_at=expires_at,
            created_at=now,
            last_seen=now,
        )
        await self.user_repo.create_user(patient)
        await AgentManager().ensure_user_agent(patient.id)

        clinician_ids = []
        caregiver_ids = []
        family_ids = []
        if payload.clinician_id:
            clin_oid = parse_object_id(payload.clinician_id, "clinician_id")
            clin = await self.user_repo.get_by_id(clin_oid)
            if clin is None or not clin.is_active:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned clinician not found")
            clinician_ids.append(clin.id)
        if payload.caregiver_id:
            cg_oid = parse_object_id(payload.caregiver_id, "caregiver_id")
            cg = await self.user_repo.get_by_id(cg_oid)
            if cg is None or not cg.is_active:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned caregiver not found")
            caregiver_ids.append(cg.id)
        if payload.family_id:
            fam_oid = parse_object_id(payload.family_id, "family_id")
            fam = await self.user_repo.get_by_id(fam_oid)
            if fam is None or not fam.is_active:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned family member not found")
            family_ids.append(fam.id)

        init_loc = extract_cancer_localization(
            diagnosis_hint=payload.diagnosis_summary,
            cancer_type_hint=payload.cancer_type,
            report_title="Hospital Intake",
        )
        circle = CareCircle(
            patient_id=patient.id,
            assigned_admin_ids=[admin.id],
            clinician_ids=clinician_ids,
            caregiver_ids=caregiver_ids,
            family_ids=family_ids,
            cancer_type=payload.cancer_type.strip() if payload.cancer_type else None,
            biological_sex=payload.biological_sex,
            stage=payload.stage.strip() if payload.stage else None,
            diagnosis_summary=payload.diagnosis_summary.strip() if payload.diagnosis_summary else None,
            cancer_localization=init_loc if init_loc is not None else CancerLocalization(),
            allergies=[a.strip() for a in payload.allergies if a.strip()][:20],
            emergency_contact_name=payload.emergency_contact_name.strip() if payload.emergency_contact_name else None,
            emergency_contact_phone=payload.emergency_contact_phone.strip() if payload.emergency_contact_phone else None,
            consent_settings=ConsentSettings(),
            created_at=now,
            updated_at=now,
        )
        await circle.insert()
        await self.circle_service._sync_circle_conversation(circle, patient)

        if payload.regimen_name and payload.regimen_name.strip():
            cycle = TreatmentCycle(
                care_circle_id=circle.id,
                patient_id=patient.id,
                created_by_id=admin.id,
                modality="chemotherapy",
                regimen_name=payload.regimen_name.strip(),
                cycle_number=payload.cycle_number,
                total_cycles=payload.total_cycles,
                start_date=ensure_utc(payload.cycle_start_date) or now,
                cycle_length_days=21,
                status="active",
                created_at=now,
                updated_at=now,
            )
            await cycle.insert()

        await self.audit.record(
            actor_id=admin.id,
            patient_id=patient.id,
            care_circle_id=circle.id,
            action="admin_create_patient",
            resource_type="admin_intake",
            resource_id=str(circle.id),
            ip_address=ip_address,
        )
        if clinician_ids:
            await ws_manager.broadcast_to_users(
                [str(uid) for uid in clinician_ids],
                WSEventType.CLINICAL_UPDATED,
                {"care_circle_id": str(circle.id), "kind": "intake"},
            )

        return AdminClaimOut(
            patient_id=str(patient.id),
            care_circle_id=str(circle.id),
            username=patient.username,
            display_name=patient.display_name,
            claim_code=raw_claim,
            expires_at=expires_at,
        )

    async def reissue_claim_code(
        self, admin: User, circle_id: str, *, ip_address: Optional[str] = None
    ) -> AdminClaimOut:
        self._require_admin(admin)
        circle = await self.circle_service.require_access(
            admin, circle_id, scope="admin_intake", audit_action="admin_reissue_claim", ip_address=ip_address
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        if patient is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient account not found")
        raw_claim = self._generate_claim_code()
        expires_at = utc_now() + timedelta(days=7)
        patient.claim_code_hash = self.auth_service.hash_token(raw_claim)
        patient.claim_code_expires_at = expires_at
        patient.is_claimed = False
        await patient.save()
        return AdminClaimOut(
            patient_id=str(patient.id),
            care_circle_id=str(circle.id),
            username=patient.username,
            display_name=patient.display_name,
            claim_code=raw_claim,
            expires_at=expires_at,
        )

    async def patch_patient_intake(
        self,
        admin: User,
        circle_id: str,
        payload: AdminPatientPatchRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> dict[str, str]:
        self._require_admin(admin)
        circle = await self.circle_service.require_access(
            admin, circle_id, scope="admin_intake", audit_action="admin_update_intake", ip_address=ip_address
        )
        now = utc_now()
        if payload.cancer_type is not None:
            circle.cancer_type = payload.cancer_type.strip() or None
        if payload.biological_sex is not None:
            circle.biological_sex = payload.biological_sex
            pat = await self.user_repo.get_by_id(circle.patient_id)
            if pat is not None:
                pat.biological_sex = payload.biological_sex
                await pat.save()
        if payload.stage is not None:
            circle.stage = payload.stage.strip() or None
        if payload.diagnosis_summary is not None:
            circle.diagnosis_summary = payload.diagnosis_summary.strip() or None
        if payload.allergies is not None:
            circle.allergies = [a.strip() for a in payload.allergies if a.strip()][:20]
        if payload.emergency_contact_name is not None:
            circle.emergency_contact_name = payload.emergency_contact_name.strip() or None
        if payload.emergency_contact_phone is not None:
            circle.emergency_contact_phone = payload.emergency_contact_phone.strip() or None
        if payload.cancer_type is not None or payload.diagnosis_summary is not None:
            maybe_refresh_circle_localization(circle, "Hospital Intake")
        circle.updated_at = now
        await circle.save()

        if payload.regimen_name and payload.regimen_name.strip():
            cycle = TreatmentCycle(
                care_circle_id=circle.id,
                patient_id=circle.patient_id,
                created_by_id=admin.id,
                modality="chemotherapy",
                regimen_name=payload.regimen_name.strip(),
                cycle_number=payload.cycle_number or 1,
                total_cycles=payload.total_cycles or 6,
                start_date=ensure_utc(payload.cycle_start_date) or now,
                cycle_length_days=21,
                status="active",
                created_at=now,
                updated_at=now,
            )
            await cycle.insert()

        if payload.starter_medication_name and payload.starter_medication_name.strip():
            med = Medication(
                care_circle_id=circle.id,
                patient_id=circle.patient_id,
                created_by_id=admin.id,
                name=payload.starter_medication_name.strip(),
                dosage=(payload.starter_medication_dosage or "As prescribed").strip(),
                schedule_times=[t.strip() for t in payload.starter_medication_times if t.strip()] or ["08:00"],
                is_critical=True,
                active=True,
                created_at=now,
            )
            await med.insert()

        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(recipients, WSEventType.CLINICAL_UPDATED, {"care_circle_id": str(circle.id), "kind": "intake"})
        return {"status": "updated", "care_circle_id": str(circle.id)}

    async def link_member(
        self,
        admin: User,
        circle_id: str,
        payload: AdminMemberLinkRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> dict[str, str]:
        self._require_admin(admin)
        circle = await self.circle_service.require_access(
            admin, circle_id, scope="admin_intake", audit_action="admin_link_member", ip_address=ip_address
        )
        target_oid = parse_object_id(payload.user_id, "user_id")
        target = await self.user_repo.get_by_id(target_oid)
        if target is None or not target.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found")
        if target.id == circle.patient_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Patient already owns circle")

        if payload.circle_role == "clinician":
            if target.id not in circle.clinician_ids:
                circle.clinician_ids.append(target.id)
            if target.id in circle.caregiver_ids:
                circle.caregiver_ids.remove(target.id)
            if target.id in circle.family_ids:
                circle.family_ids.remove(target.id)
        elif payload.circle_role == "caregiver":
            if target.id not in circle.caregiver_ids:
                circle.caregiver_ids.append(target.id)
            if target.id in circle.clinician_ids:
                circle.clinician_ids.remove(target.id)
            if target.id in circle.family_ids:
                circle.family_ids.remove(target.id)
        else:
            if target.id not in circle.family_ids:
                circle.family_ids.append(target.id)
            if target.id in circle.caregiver_ids:
                circle.caregiver_ids.remove(target.id)
            if target.id in circle.clinician_ids:
                circle.clinician_ids.remove(target.id)

        circle.updated_at = utc_now()
        await circle.save()
        patient = await self.user_repo.get_by_id(circle.patient_id)
        if patient:
            await self.circle_service._sync_circle_conversation(circle, patient)
        return {"status": "linked", "care_circle_id": str(circle.id), "member_id": str(target.id)}

    async def unlink_member(
        self,
        admin: User,
        circle_id: str,
        member_id: str,
        *,
        ip_address: Optional[str] = None,
    ) -> dict[str, str]:
        self._require_admin(admin)
        circle = await self.circle_service.require_access(
            admin, circle_id, scope="admin_intake", audit_action="admin_unlink_member", ip_address=ip_address
        )
        target_oid = parse_object_id(member_id, "member_id")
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
        if target_oid in circle.clinician_ids:
            circle.clinician_ids.remove(target_oid)
        if target_oid in circle.caregiver_ids:
            circle.caregiver_ids.remove(target_oid)
        if target_oid in circle.family_ids:
            circle.family_ids.remove(target_oid)
        circle.updated_at = utc_now()
        await circle.save()
        patient = await self.user_repo.get_by_id(circle.patient_id)
        if patient:
            await self.circle_service._sync_circle_conversation(circle, patient)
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
        return {"status": "removed", "care_circle_id": str(circle.id), "member_id": member_id}

    async def upload_patient_report(
        self,
        admin: User,
        circle_id: str,
        *,
        upload: UploadFile,
        title: str,
        category: str,
        notes: Optional[str] = None,
        hold_for_clinician_review: bool = True,
        ip_address: Optional[str] = None,
    ) -> MedicalReportOut:
        self._require_admin(admin)
        return await ReportService().upload_report(
            admin,
            circle_id,
            upload=upload,
            title=title,
            category=category,
            notes=notes,
            hold_for_clinician_review=hold_for_clinician_review,
            ip_address=ip_address,
        )

    async def list_patient_reports(
        self, admin: User, circle_id: str, *, ip_address: Optional[str] = None
    ) -> list[MedicalReportOut]:
        self._require_admin(admin)
        return await ReportService().list_reports(admin, circle_id, ip_address=ip_address)

    async def list_patient_audit_logs(self, admin: User, circle_id: str) -> list[PhiAuditLogOut]:
        self._require_admin(admin)
        circle = await self.circle_service.require_access(admin, circle_id, scope="admin_intake")
        return await self.audit.list_for_circle(circle.id, limit=60)

    async def create_invitation(
        self, admin: User, payload: StaffInvitationCreateRequest
    ) -> StaffInvitationCreatedOut:
        self._require_admin(admin)
        if payload.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="New hospital_admin accounts can only be invited via server CLI (python -m backend.app.cli create-invite --role hospital_admin).",
            )
        from backend.app.cli import create_staff_invitation

        inv, code = await create_staff_invitation(
            payload.role,
            ttl_hours=payload.ttl_hours,
            intended_username=payload.intended_username,
            created_by_admin_id=admin.id,
            note=payload.note,
        )
        return StaffInvitationCreatedOut(
            id=str(inv.id),
            role=inv.role,
            intended_username=inv.intended_username,
            note=inv.note,
            expires_at=ensure_utc(inv.expires_at) or utc_now(),
            used_at=ensure_utc(inv.used_at),
            used_by_user_id=str(inv.used_by_user_id) if inv.used_by_user_id else None,
            revoked_at=ensure_utc(inv.revoked_at),
            created_at=ensure_utc(inv.created_at) or utc_now(),
            invite_code=code,
        )

    async def list_invitations(self, admin: User) -> list[StaffInvitationOut]:
        self._require_admin(admin)
        from backend.app.models.staff_invitation import StaffInvitation

        rows = (
            await StaffInvitation.find(StaffInvitation.created_by_admin_id == admin.id)
            .sort("-created_at")
            .limit(100)
            .to_list()
        )
        return [
            StaffInvitationOut(
                id=str(r.id),
                role=r.role,
                intended_username=r.intended_username,
                note=r.note,
                expires_at=ensure_utc(r.expires_at) or utc_now(),
                used_at=ensure_utc(r.used_at),
                used_by_user_id=str(r.used_by_user_id) if r.used_by_user_id else None,
                revoked_at=ensure_utc(r.revoked_at),
                created_at=ensure_utc(r.created_at) or utc_now(),
            )
            for r in rows
        ]

    async def revoke_invitation(self, admin: User, invite_id: str) -> dict[str, str]:
        self._require_admin(admin)
        from backend.app.models.staff_invitation import StaffInvitation

        oid = parse_object_id(invite_id, "invite_id")
        inv = await StaffInvitation.get(oid)
        if inv is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff invitation not found")
        if inv.created_by_admin_id != admin.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the inviting administrator can revoke this invitation",
            )
        if inv.revoked_at is None:
            inv.revoked_at = utc_now()
            await inv.save()
        return {"status": "revoked", "id": str(inv.id)}

    async def verify_clinician_registration(
        self, admin: User, clinician_id: str, payload: ClinicianVerifyRegRequest
    ) -> dict[str, str]:
        self._require_admin(admin)
        oid = parse_object_id(clinician_id, "user_id")
        clin = await self.user_repo.get_by_id(oid)
        if clin is None or not clin.is_active or clin.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Active clinician account not found",
            )
        reg_no = payload.medical_reg_number.strip().upper()
        clin.medical_reg_number = reg_no
        clin.medical_reg_verified_at = utc_now()
        clin.medical_reg_verified_by_id = admin.id
        await clin.save()
        return {
            "status": "verified",
            "clinician_id": str(clin.id),
            "medical_reg_number": reg_no,
            "verified_at": clin.medical_reg_verified_at.isoformat(),
        }
