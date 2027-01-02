"""Cycle-aware Oncology Calendar, Doctor Slot Availability & ICS export service."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from backend.app.models.medical.appointment import CareAppointment
from backend.app.models.medical.care_circle import CareCircle
from backend.app.models.medical.clinical_note import ClinicalOrder, PainPin, SurveillanceItem
from backend.app.models.medical.doctor_availability import DoctorAvailability
from backend.app.models.medical.help_request import HelpRequest
from backend.app.models.medical.hospital_ops import TumorBoardConsensus
from backend.app.models.medical.symptom_log import SymptomLog
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.medical import (
    CalendarBookResultOut,
    CalendarClinicianBriefOut,
    CalendarCycleWindowOut,
    CalendarDayIndicatorOut,
    CalendarHelpBriefOut,
    CalendarLabDeadlineOut,
    CalendarSlotBookRequest,
    CalendarSlotOut,
    CalendarSurveillanceBriefOut,
    CalendarTumorBoardBriefOut,
    CareCalendarOut,
    ClinicianScheduleEntryOut,
    DoctorAvailabilityOut,
    DoctorAvailabilityUpsertRequest,
)
from backend.app.services.medical.appointment_service import AppointmentService
from backend.app.services.medical.audit_service import AuditService
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager


def _parse_date_key(raw: Optional[str]) -> date:
    if not raw:
        return utc_now().date()
    try:
        return datetime.strptime(raw.strip()[:10], "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Date must be YYYY-MM-DD") from exc


def _parse_month_bounds(raw: Optional[str]) -> tuple[str, datetime, datetime]:
    if not raw:
        now = utc_now()
        y, m = now.year, now.month
    else:
        try:
            dt = datetime.strptime(raw.strip()[:7], "%Y-%m")
            y, m = dt.year, dt.month
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Month must be YYYY-MM") from exc
    start_dt = datetime(y, m, 1, 0, 0, 0, tzinfo=timezone.utc)
    if m == 12:
        end_dt = datetime(y + 1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    else:
        end_dt = datetime(y, m + 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    return f"{y:04d}-{m:02d}", start_dt, end_dt


def _cycle_nadir_bounds(cycle: TreatmentCycle) -> CalendarCycleWindowOut:
    c_start = (ensure_utc(cycle.start_date) or utc_now()).date()
    nadir_start = c_start + timedelta(days=6)  # Cycle Day 7
    nadir_end = c_start + timedelta(days=13)  # Cycle Day 14
    next_inf = (
        ensure_utc(cycle.next_infusion_at).date()
        if cycle.next_infusion_at
        else (c_start + timedelta(days=cycle.cycle_length_days))
    )
    # Automatic 48-hour Pre-Chemo CBC/RFT lab deadline before infusion
    rec_lab = next_inf - timedelta(days=2)
    from backend.app.config import get_settings

    hide_clr = bool(get_settings().demo_mode)
    return CalendarCycleWindowOut(
        cycle_id=str(cycle.id),
        regimen_name=cycle.regimen_name,
        cycle_number=cycle.cycle_number,
        status=cycle.status,
        clearance_status=(None if hide_clr else cycle.clearance_status),
        cycle_start_date=c_start.isoformat(),
        nadir_start_date=nadir_start.isoformat(),
        nadir_end_date=nadir_end.isoformat(),
        recommended_lab_date=rec_lab.isoformat(),
        next_infusion_date=next_inf.isoformat(),
    )


def _date_in_nadir(d: date, windows: list[CalendarCycleWindowOut]) -> bool:
    iso = d.isoformat()
    return any(w.nadir_start_date <= iso <= w.nadir_end_date for w in windows if w.status == "active")


def _triage_rank(level: Optional[str]) -> int:
    if level == "red":
        return 3
    if level == "amber":
        return 2
    if level == "green":
        return 1
    return 0


class CalendarService:
    """Provides shared role-aware patient/clinician calendar feeds, slots, and ICS export."""

    def __init__(self) -> None:
        self.circle_service = CareCircleService()
        self.user_repo = UserRepository()
        self.audit = AuditService()

    @staticmethod
    def _is_family_only(user: User, circle: CareCircle) -> bool:
        if user.role == "family":
            return True
        is_clin_or_pat = (
            circle.patient_id == user.id
            or user.id in circle.caregiver_ids
            or user.id in circle.clinician_ids
            or user.role == "hospital_admin"
        )
        return (not is_clin_or_pat) and (user.id in (getattr(circle, "family_ids", []) or []))

    async def _resolve_availability(self, clinician: User) -> DoctorAvailabilityOut:
        doc = await DoctorAvailability.find_one(DoctorAvailability.clinician_id == clinician.id)
        if doc is None:
            return DoctorAvailabilityOut(
                clinician_id=str(clinician.id),
                clinician_name=clinician.display_name,
                specialty=getattr(clinician, "specialty", None) or "Medical Oncology",
                location="Oncology OPD & Daycare Wing",
                weekdays=[0, 1, 2, 3, 4],
                start_hour=9,
                end_hour=17,
                slot_minutes=30,
                consultation_modes=["in_person", "telehealth"],
                blocked_dates=[],
                updated_at=utc_now(),
            )
        return DoctorAvailabilityOut(
            clinician_id=str(doc.clinician_id),
            clinician_name=doc.clinician_name,
            specialty=doc.specialty,
            location=doc.location,
            weekdays=doc.weekdays,
            start_hour=doc.start_hour,
            end_hour=doc.end_hour,
            slot_minutes=doc.slot_minutes,
            consultation_modes=list(doc.consultation_modes),
            blocked_dates=doc.blocked_dates,
            updated_at=ensure_utc(doc.updated_at) or utc_now(),
        )

    async def get_availability(self, current_user: User, clinician_id: Optional[str] = None) -> DoctorAvailabilityOut:
        if clinician_id:
            cid = parse_object_id(clinician_id, "clinician_id")
            clin = await self.user_repo.get_by_id(cid)
            if clin is None or clin.role != "clinician":
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinician not found")
            return await self._resolve_availability(clin)
        if current_user.role != "clinician":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Specify clinician_id or sign in as clinician")
        return await self._resolve_availability(current_user)

    async def upsert_availability(
        self, current_user: User, payload: DoctorAvailabilityUpsertRequest, *, target_clinician_id: Optional[str] = None
    ) -> DoctorAvailabilityOut:
        if current_user.role not in ("clinician", "hospital_admin"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only clinicians or hospital admins can configure clinic hours",
            )
        if payload.end_hour <= payload.start_hour:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="End hour must be after start hour")
        clean_weekdays = sorted({w for w in payload.weekdays if 0 <= w <= 6})
        if not clean_weekdays:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Select at least one clinic weekday")
        clean_blocked = sorted({d.strip()[:10] for d in payload.blocked_dates if len(d.strip()) >= 10})

        clin_user = current_user
        if target_clinician_id and current_user.role == "hospital_admin":
            cid = parse_object_id(target_clinician_id, "clinician_id")
            found = await self.user_repo.get_by_id(cid)
            if found is None or found.role != "clinician":
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clinician not found")
            clin_user = found

        doc = await DoctorAvailability.find_one(DoctorAvailability.clinician_id == clin_user.id)
        now = utc_now()
        if doc is None:
            doc = DoctorAvailability(
                clinician_id=clin_user.id,
                clinician_name=clin_user.display_name,
                specialty=getattr(clin_user, "specialty", None) or "Medical Oncology",
                location=payload.location.strip(),
                weekdays=clean_weekdays,
                start_hour=payload.start_hour,
                end_hour=payload.end_hour,
                slot_minutes=payload.slot_minutes,
                consultation_modes=list(payload.consultation_modes),
                blocked_dates=clean_blocked,
                updated_at=now,
            )
            await doc.insert()
        else:
            doc.clinician_name = clin_user.display_name
            doc.location = payload.location.strip()
            doc.weekdays = clean_weekdays
            doc.start_hour = payload.start_hour
            doc.end_hour = payload.end_hour
            doc.slot_minutes = payload.slot_minutes
            doc.consultation_modes = list(payload.consultation_modes)
            doc.blocked_dates = clean_blocked
            doc.updated_at = now
            await doc.save()
        return await self._resolve_availability(clin_user)

    async def get_circle_calendar(self, user: User, circle_id: str, month_str: Optional[str] = None) -> CareCalendarOut:
        scope = "family" if user.role == "family" else "hospital_ops"
        circle = await self.circle_service.require_access(user, circle_id, scope=scope)
        month_key, start_dt, end_dt = _parse_month_bounds(month_str)
        range_start = start_dt - timedelta(days=7)
        range_end = end_dt + timedelta(days=7)

        # Shared HelpRequest rows (visible to family too, sanitized of clinical details below)
        help_docs = await HelpRequest.find(HelpRequest.care_circle_id == circle.id).sort("-created_at").limit(80).to_list()
        help_briefs: list[CalendarHelpBriefOut] = []
        items_by_date: dict[str, list[dict[str, Any]]] = {}

        def _push_date_item(d_key: str, entry: dict[str, Any]) -> None:
            if not d_key:
                return
            items_by_date.setdefault(d_key, []).append(entry)

        for hr in help_docs:
            d_key = (ensure_utc(hr.needed_at) or ensure_utc(hr.created_at) or utc_now()).date().isoformat()
            brief = CalendarHelpBriefOut(
                id=str(hr.id),
                title=hr.title,
                category=hr.category,
                status=hr.status,
                date_key=d_key,
                claimed_by_name=hr.claimed_by_name,
                notes=None if self._is_family_only(user, circle) else hr.notes,
            )
            help_briefs.append(brief)
            _push_date_item(
                d_key,
                {
                    "kind": "help_request",
                    "id": brief.id,
                    "title": brief.title,
                    "category": brief.category,
                    "status": brief.status,
                    "claimed_by_name": brief.claimed_by_name,
                },
            )

        # Strict RBAC redaction for Family & Friends (:8003) — ONLY practical support slots
        if self._is_family_only(user, circle):
            return CareCalendarOut(
                care_circle_id=str(circle.id),
                month=month_key,
                viewer_role="family",
                help_requests=help_briefs,
                items_by_date=items_by_date,
            )

        appts = (
            await CareAppointment.find(
                {
                    "care_circle_id": circle.id,
                    "scheduled_at": {"$gte": range_start, "$lt": range_end},
                }
            )
            .sort("+scheduled_at")
            .to_list()
        )
        cycles = await TreatmentCycle.find(TreatmentCycle.care_circle_id == circle.id).sort("-created_at").to_list()
        surv = (
            await SurveillanceItem.find(
                SurveillanceItem.care_circle_id == circle.id,
                SurveillanceItem.status != "completed",
            )
            .sort("+due_at")
            .to_list()
        )
        lab_orders = (
            await ClinicalOrder.find(
                {
                    "care_circle_id": circle.id,
                    "order_type": {"$in": ["lab", "imaging"]},
                }
            )
            .sort("-created_at")
            .limit(40)
            .to_list()
        )
        tumor_boards = (
            await TumorBoardConsensus.find(TumorBoardConsensus.care_circle_id == circle.id)
            .sort("-created_at")
            .limit(20)
            .to_list()
        )
        symptoms = (
            await SymptomLog.find(
                {
                    "care_circle_id": circle.id,
                    "recorded_at": {"$gte": range_start, "$lt": range_end},
                }
            )
            .sort("-recorded_at")
            .limit(120)
            .to_list()
        )
        pins = (
            await PainPin.find(
                {
                    "care_circle_id": circle.id,
                    "created_at": {"$gte": range_start, "$lt": range_end},
                }
            )
            .sort("-created_at")
            .limit(120)
            .to_list()
        )

        cycle_windows = [_cycle_nadir_bounds(c) for c in cycles]
        event_outs = [AppointmentService._to_out(a) for a in appts]
        for ev in event_outs:
            if ev.status == "cancelled":
                continue
            d_key = (ensure_utc(ev.scheduled_at) or utc_now()).date().isoformat()
            _push_date_item(
                d_key,
                {
                    "kind": "appointment",
                    "id": ev.id,
                    "title": ev.title,
                    "appointment_type": ev.appointment_type,
                    "status": ev.status,
                    "queue_token": ev.queue_token,
                },
            )
            if ev.appointment_type == "chemo_infusion":
                due_48_key = ((ensure_utc(ev.scheduled_at) or utc_now()) - timedelta(days=2)).date().isoformat()
                _push_date_item(
                    due_48_key,
                    {
                        "kind": "pre_chemo_lab_48h",
                        "title": f"Pre-Chemo CBC/RFT Due (48h before {ev.title})",
                    },
                )

        is_cg_only = (
            user.id != circle.patient_id
            and user.id in circle.caregiver_ids
            and user.id not in circle.clinician_ids
        )
        allow_cg_diag = (not is_cg_only) or bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
        allow_cg_reps = (not is_cg_only) or bool(getattr(circle.consent_settings, "caregiver_reports", False))
        lab_outs: list[CalendarLabDeadlineOut] = []
        if allow_cg_reps:
            for lo in lab_orders:
                due_key = (ensure_utc(lo.due_at) or ensure_utc(lo.collection_slot_at) or ensure_utc(lo.created_at) or utc_now()).date().isoformat()
                item = CalendarLabDeadlineOut(
                    id=str(lo.id),
                    title=lo.title,
                    order_type=lo.order_type,
                    tracking_stage=lo.tracking_stage,
                    sample_mode=lo.sample_mode,
                    due_date=due_key,
                    status=lo.status,
                )
                lab_outs.append(item)
                _push_date_item(
                    due_key,
                    {
                        "kind": "lab_order",
                        "id": item.id,
                        "title": item.title,
                        "tracking_stage": item.tracking_stage,
                    },
                )

        tb_outs: list[CalendarTumorBoardBriefOut] = []
        if allow_cg_diag:
            for tb in tumor_boards:
                m_key = (ensure_utc(tb.created_at) or utc_now()).date().isoformat()
                item = CalendarTumorBoardBriefOut(
                    id=str(tb.id),
                    board_title=tb.board_title,
                    consensus_plan=tb.consensus_plan,
                    meeting_date=m_key,
                )
                tb_outs.append(item)
                _push_date_item(m_key, {"kind": "tumor_board", "id": item.id, "title": item.board_title})

        surv_outs = [
            CalendarSurveillanceBriefOut(
                id=str(s.id),
                title=s.title,
                modality=s.modality,
                due_date=(ensure_utc(s.due_at) or utc_now()).date().isoformat(),
                status=s.status,
            )
            for s in surv
        ]
        for sv in surv_outs:
            _push_date_item(sv.due_date, {"kind": "surveillance", "id": sv.id, "title": sv.title})

        day_ind_map: dict[str, dict[str, Any]] = {}
        for s in symptoms:
            dk = (ensure_utc(s.recorded_at) or utc_now()).date().isoformat()
            row = day_ind_map.setdefault(dk, {"checkin_count": 0, "max_triage": None, "pain_pin_count": 0})
            row["checkin_count"] += 1
            if _triage_rank(s.triage_level) > _triage_rank(row["max_triage"]):
                row["max_triage"] = s.triage_level
        for p in pins:
            dk = (ensure_utc(p.created_at) or utc_now()).date().isoformat()
            row = day_ind_map.setdefault(dk, {"checkin_count": 0, "max_triage": None, "pain_pin_count": 0})
            row["pain_pin_count"] += 1
            if _triage_rank(p.triage_level) > _triage_rank(row["max_triage"]):
                row["max_triage"] = p.triage_level

        day_indicators = [
            CalendarDayIndicatorOut(
                date_key=dk,
                checkin_count=vals["checkin_count"],
                max_triage=vals["max_triage"],
                pain_pin_count=vals["pain_pin_count"],
            )
            for dk, vals in sorted(day_ind_map.items())
        ]

        clin_users = await self.user_repo.get_by_ids(circle.clinician_ids) if circle.clinician_ids else []
        clin_briefs: list[CalendarClinicianBriefOut] = []
        for cu in clin_users:
            avail = await self._resolve_availability(cu)
            clin_briefs.append(
                CalendarClinicianBriefOut(
                    id=str(cu.id),
                    display_name=cu.display_name,
                    specialty=getattr(cu, "specialty", None),
                    location=avail.location,
                )
            )

        return CareCalendarOut(
            care_circle_id=str(circle.id),
            month=month_key,
            viewer_role=user.role,
            events=event_outs,
            cycle_windows=cycle_windows,
            surveillance_items=surv_outs,
            clinicians=clin_briefs,
            help_requests=help_briefs,
            lab_deadlines=lab_outs,
            tumor_boards=tb_outs,
            day_indicators=day_indicators,
            items_by_date=items_by_date,
        )

    async def list_slots_for_date(
        self, user: User, circle_id: str, date_str: Optional[str] = None, clinician_id: Optional[str] = None
    ) -> list[CalendarSlotOut]:
        if user.role == "family":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Family role cannot inspect clinical booking slots")
        circle = await self.circle_service.require_access(user, circle_id, scope="hospital_ops")
        target_date = _parse_date_key(date_str)
        cycles = await TreatmentCycle.find(TreatmentCycle.care_circle_id == circle.id, TreatmentCycle.status == "active").to_list()
        cycle_wins = [_cycle_nadir_bounds(c) for c in cycles]
        in_nadir = _date_in_nadir(target_date, cycle_wins)

        target_clin_ids = []
        if clinician_id:
            target_clin_ids = [parse_object_id(clinician_id, "clinician_id")]
        elif circle.clinician_ids:
            target_clin_ids = list(circle.clinician_ids[:3])
        else:
            all_clins = await self.user_repo.list_users(role="clinician", limit=2)
            target_clin_ids = [c.id for c in all_clins]

        if not target_clin_ids:
            return []

        clinicians = await self.user_repo.get_by_ids(target_clin_ids)
        day_start = datetime.combine(target_date, time(0, 0), tzinfo=timezone.utc)
        day_end = day_start + timedelta(days=1)

        booked_appts = await CareAppointment.find(
            {
                "clinician_id": {"$in": target_clin_ids},
                "status": {"$ne": "cancelled"},
                "scheduled_at": {"$gte": day_start, "$lt": day_end},
            }
        ).to_list()

        circle_appts = await CareAppointment.find(
            CareAppointment.care_circle_id == circle.id,
            CareAppointment.status != "cancelled",
            CareAppointment.scheduled_at >= day_start,
            CareAppointment.scheduled_at < day_end,
        ).to_list()

        booked_pairs: set[tuple[str, str]] = set()
        for b in booked_appts:
            b_dt = ensure_utc(b.scheduled_at)
            if b.clinician_id and b_dt:
                booked_pairs.add((str(b.clinician_id), b_dt.strftime("%H:%M")))
        circle_taken_times = {
            (ensure_utc(c.scheduled_at) or day_start).strftime("%H:%M") for c in circle_appts
        }

        iso_date = target_date.isoformat()
        slots: list[CalendarSlotOut] = []
        for clin in clinicians:
            avail = await self._resolve_availability(clin)
            if target_date.weekday() not in avail.weekdays or iso_date in avail.blocked_dates:
                continue
            cursor = datetime.combine(target_date, time(avail.start_hour, 0), tzinfo=timezone.utc)
            end_bound = datetime.combine(target_date, time(avail.end_hour, 0), tzinfo=timezone.utc)
            step = timedelta(minutes=avail.slot_minutes)
            while cursor + step <= end_bound:
                hm = cursor.strftime("%H:%M")
                taken = ((str(clin.id), hm) in booked_pairs) or (hm in circle_taken_times)
                slots.append(
                    CalendarSlotOut(
                        start_at=cursor,
                        end_at=cursor + step,
                        label=hm,
                        clinician_id=str(clin.id),
                        clinician_name=clin.display_name,
                        location=avail.location,
                        available=not taken,
                        in_nadir_warning=in_nadir,
                        consultation_modes=list(avail.consultation_modes),
                    )
                )
                cursor += step
        return slots

    async def book_calendar_slot(
        self, user: User, circle_id: str, payload: CalendarSlotBookRequest, *, ip_address: Optional[str] = None
    ) -> CalendarBookResultOut:
        if user.role == "family":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Family role cannot book clinical appointments")
        circle = await self.circle_service.require_access(
            user, circle_id, scope="hospital_ops", audit_action="book_calendar_slot", ip_address=ip_address
        )
        slot_dt = ensure_utc(payload.slot_start_at) or utc_now()
        clin_user = None
        if payload.clinician_id:
            cid = parse_object_id(payload.clinician_id, "clinician_id")
            clin_user = await self.user_repo.get_by_id(cid)
        elif circle.clinician_ids:
            clin_user = await self.user_repo.get_by_id(circle.clinician_ids[0])

        avail = await self._resolve_availability(clin_user) if clin_user else None

        win_start = slot_dt - timedelta(minutes=1)
        win_end = slot_dt + timedelta(minutes=1)
        if clin_user:
            conflict = await CareAppointment.find_one(
                CareAppointment.clinician_id == clin_user.id,
                CareAppointment.status != "cancelled",
                CareAppointment.scheduled_at >= win_start,
                CareAppointment.scheduled_at <= win_end,
            )
            if conflict is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"{clin_user.display_name} already has a booking at {slot_dt.strftime('%H:%M')} UTC.",
                )

        default_titles = {
            "chemo_infusion": "Chemotherapy Infusion Session",
            "oncologist_visit": "Oncology Consultation",
            "lab_draw": "Pre-Chemo CBC & Chemistry Lab",
            "imaging_scan": "Follow-Up Imaging Scan",
            "radiation": "Radiation Therapy Fraction",
            "other": "Oncology Care Visit",
        }
        cycles = await TreatmentCycle.find(TreatmentCycle.care_circle_id == circle.id, TreatmentCycle.status == "active").to_list()
        in_nadir = _date_in_nadir(slot_dt.date(), [_cycle_nadir_bounds(c) for c in cycles])

        initial_status = "scheduled" if user.role in ("clinician", "hospital_admin") else "requested"
        loc = "Video Telehealth Room" if payload.consultation_mode == "telehealth" else (avail.location if avail else "Oncology OPD")
        appt = CareAppointment(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            created_by_id=user.id,
            clinician_id=clin_user.id if clin_user else None,
            title=(payload.title or "").strip() or default_titles[payload.appointment_type],
            appointment_type=payload.appointment_type,
            scheduled_at=slot_dt,
            requested_slot_at=slot_dt if initial_status == "requested" else None,
            slot_duration_min=avail.slot_minutes if avail else 30,
            consultation_mode=payload.consultation_mode,
            cycle_number=cycles[0].cycle_number if cycles else None,
            location=loc,
            doctor_name=clin_user.display_name if clin_user else None,
            prep_notes=(payload.prep_notes or "").strip()
            or ("Nadir Days 7-14 low-immunity precautions advised" if in_nadir else None),
            status=initial_status,
            created_at=utc_now(),
        )
        await appt.insert()

        paired_lab = None
        if payload.auto_book_pre_chemo_lab and payload.appointment_type == "chemo_infusion":
            lab_dt = datetime.combine((slot_dt - timedelta(days=2)).date(), time(8, 30), tzinfo=timezone.utc)
            lab_appt = CareAppointment(
                care_circle_id=circle.id,
                patient_id=circle.patient_id,
                created_by_id=user.id,
                clinician_id=clin_user.id if clin_user else None,
                title=f"Pre-Chemo CBC & Renal Lab (before {appt.title})",
                appointment_type="lab_draw",
                scheduled_at=lab_dt,
                requested_slot_at=lab_dt if initial_status == "requested" else None,
                slot_duration_min=20,
                consultation_mode="in_person",
                cycle_number=cycles[0].cycle_number if cycles else None,
                location="Oncology Phlebotomy Counter / Home Draw",
                doctor_name=clin_user.display_name if clin_user else None,
                prep_notes="Auto-linked 48h pre-chemo clearance lab check",
                status=initial_status,
                created_at=utc_now(),
            )
            await lab_appt.insert()
            paired_lab = AppointmentService._to_out(lab_appt)

        recipients = [str(uid) for uid in {circle.patient_id, *circle.clinician_ids, *circle.caregiver_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "calendar"},
        )
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CALENDAR_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "slot_booked", "appointment_id": str(appt.id)},
        )
        return CalendarBookResultOut(
            appointment=AppointmentService._to_out(appt),
            paired_lab_appointment=paired_lab,
            in_nadir_warning=in_nadir,
        )

    async def get_clinician_daily_schedule(
        self, current_user: User, date_str: Optional[str] = None, include_upcoming: bool = False
    ) -> list[ClinicianScheduleEntryOut]:
        if current_user.role not in ("clinician", "hospital_admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Clinician or Hospital Admin access required")
        target_date = _parse_date_key(date_str)
        day_start = datetime.combine(target_date, time(0, 0), tzinfo=timezone.utc)
        day_end = day_start + timedelta(days=30 if include_upcoming else 1)

        if current_user.role == "clinician":
            circles = await CareCircle.find(CareCircle.clinician_ids == current_user.id).to_list()
        else:
            circles = await CareCircle.find(CareCircle.assigned_admin_ids == current_user.id).limit(80).to_list()
        if not circles:
            return []
        circle_map = {c.id: c for c in circles}
        patient_names = await self.user_repo.get_display_names([c.patient_id for c in circles])

        appts = (
            await CareAppointment.find(
                {
                    "care_circle_id": {"$in": list(circle_map.keys())},
                    "status": {"$ne": "cancelled"},
                    "scheduled_at": {"$gte": day_start, "$lt": day_end},
                }
            )
            .sort("+scheduled_at")
            .to_list()
        )
        cycles = await TreatmentCycle.find(
            {
                "care_circle_id": {"$in": list(circle_map.keys())},
                "status": {"$in": ["active", "paused"]},
            }
        ).to_list()
        wins_by_circle: dict = {}
        clearance_by_circle: dict[Any, str] = {}
        for cy in cycles:
            wins_by_circle.setdefault(cy.care_circle_id, []).append(_cycle_nadir_bounds(cy))
            clearance_by_circle.setdefault(cy.care_circle_id, cy.clearance_status)

        from backend.app.config import get_settings

        hide_clr = bool(get_settings().demo_mode)
        out: list[ClinicianScheduleEntryOut] = []
        for a in appts:
            c = circle_map.get(a.care_circle_id)
            if not c:
                continue
            dt = ensure_utc(a.scheduled_at) or day_start
            in_nadir = _date_in_nadir(dt.date(), wins_by_circle.get(c.id, []))
            out.append(
                ClinicianScheduleEntryOut(
                    appointment_id=str(a.id),
                    care_circle_id=str(c.id),
                    patient_name=patient_names.get(c.patient_id, "Patient"),
                    cancer_type=c.cancer_type,
                    title=a.title,
                    appointment_type=a.appointment_type,
                    scheduled_at=dt,
                    status=a.status,
                    consultation_mode=getattr(a, "consultation_mode", "in_person") or "in_person",
                    queue_token=a.queue_token,
                    in_nadir_window=in_nadir,
                    clearance_status=(None if hide_clr else clearance_by_circle.get(c.id, "pending")),
                    kind="appointment",
                )
            )
        if include_upcoming:
            boards = (
                await TumorBoardConsensus.find({"care_circle_id": {"$in": list(circle_map.keys())}})
                .sort("-created_at")
                .limit(20)
                .to_list()
            )
            for tb in boards:
                c = circle_map.get(tb.care_circle_id)
                if not c:
                    continue
                out.append(
                    ClinicianScheduleEntryOut(
                        appointment_id=f"tb-{tb.id}",
                        care_circle_id=str(c.id),
                        patient_name=patient_names.get(c.patient_id, "Patient"),
                        cancer_type=c.cancer_type,
                        title=f"Tumor Board: {tb.board_title}",
                        appointment_type="other",
                        scheduled_at=ensure_utc(tb.created_at) or day_start,
                        status="scheduled",
                        consultation_mode="telehealth",
                        clearance_status=(None if hide_clr else clearance_by_circle.get(c.id, "pending")),
                        kind="tumor_board",
                    )
                )
            out.sort(key=lambda item: item.scheduled_at)
        return out

    @staticmethod
    def _ics_esc(txt: Optional[str]) -> str:
        return (txt or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

    @staticmethod
    def _safe_ics_summary(appt_type: str, title: str) -> str:
        labels = {
            "chemo_infusion": "OncoCircle Care Session",
            "oncologist_visit": "OncoCircle Clinic Visit",
            "lab_draw": "Pre-Visit Lab Check",
            "imaging_scan": "Clinic Imaging Appointment",
            "radiation": "Scheduled Therapy Session",
            "other": "OncoCircle Care Reminder",
        }
        return labels.get(appt_type, title or "OncoCircle Care Visit")

    async def build_ics_payload(self, user: User, appointment_id: str) -> tuple[str, str]:
        if user.role == "family":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Family role cannot export clinical calendar events")
        oid = parse_object_id(appointment_id, "appointment_id")
        appt = await CareAppointment.get(oid)
        if appt is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")
        await self.circle_service.require_access(user, str(appt.care_circle_id), scope="hospital_ops")
        start_dt = ensure_utc(appt.scheduled_at) or utc_now()
        dur = int(getattr(appt, "slot_duration_min", 30) or 30)
        end_dt = start_dt + timedelta(minutes=dur)
        stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//OncoCircle AI//Oncology Care Calendar//EN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            "BEGIN:VEVENT",
            f"UID:oncocircle-appt-{appt.id}@oncocircle.local",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%SZ')}",
            f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%SZ')}",
            f"SUMMARY:{self._ics_esc(self._safe_ics_summary(appt.appointment_type, appt.title))}",
            f"LOCATION:{self._ics_esc(appt.location or appt.chair_or_room or 'Care Center')}",
            f"DESCRIPTION:{self._ics_esc(f'Status: {appt.status}' + (f' | Token: #{appt.queue_token}' if appt.queue_token else ''))}",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
        return f"oncocircle-visit-{appt.id}.ics", "\r\n".join(lines)

    async def build_circle_ics_payload(self, user: User, circle_id: str) -> tuple[str, str]:
        if user.role == "family":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Family role cannot export clinical calendars")
        circle = await self.circle_service.require_access(user, circle_id, scope="hospital_ops")
        appts = (
            await CareAppointment.find(
                {
                    "care_circle_id": circle.id,
                    "status": {"$ne": "cancelled"},
                }
            )
            .sort("+scheduled_at")
            .limit(40)
            .to_list()
        )
        cycles = await TreatmentCycle.find(TreatmentCycle.care_circle_id == circle.id, TreatmentCycle.status == "active").to_list()
        stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//OncoCircle AI//Oncology Care Calendar//EN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
        ]
        for a in appts:
            st = ensure_utc(a.scheduled_at) or utc_now()
            en = st + timedelta(minutes=int(getattr(a, "slot_duration_min", 30) or 30))
            lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"UID:oncocircle-appt-{a.id}@oncocircle.local",
                    f"DTSTAMP:{stamp}",
                    f"DTSTART:{st.strftime('%Y%m%dT%H%M%SZ')}",
                    f"DTEND:{en.strftime('%Y%m%dT%H%M%SZ')}",
                    f"SUMMARY:{self._ics_esc(self._safe_ics_summary(a.appointment_type, a.title))}",
                    f"LOCATION:{self._ics_esc(a.location or a.chair_or_room or 'Care Center')}",
                    f"DESCRIPTION:{self._ics_esc(f'Status: {a.status} (privacy-masked reminder)')}",
                    "END:VEVENT",
                ]
            )
        for cy in cycles:
            win = _cycle_nadir_bounds(cy)
            if win.recommended_lab_date:
                lab_dt = datetime.strptime(win.recommended_lab_date, "%Y-%m-%d").replace(hour=8, minute=30, tzinfo=timezone.utc)
                lines.extend(
                    [
                        "BEGIN:VEVENT",
                        f"UID:oncocircle-lab48h-{cy.id}@oncocircle.local",
                        f"DTSTAMP:{stamp}",
                        f"DTSTART:{lab_dt.strftime('%Y%m%dT%H%M%SZ')}",
                        f"DTEND:{(lab_dt + timedelta(minutes=30)).strftime('%Y%m%dT%H%M%SZ')}",
                        "SUMMARY:Pre-Visit Lab Bloodwork Reminder (48h Check)",
                        "LOCATION:Phlebotomy Lab / Home Collection",
                        "DESCRIPTION:Complete scheduled pre-visit blood test 48 hours prior.",
                        "END:VEVENT",
                    ]
                )
        lines.extend(["END:VCALENDAR", ""])
        return f"oncocircle-calendar-{circle.id}.ics", "\r\n".join(lines)
