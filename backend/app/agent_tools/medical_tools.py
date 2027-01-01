"""Controlled oncology tools for OncoGuide AI scoped to authorized CareCircles."""

from typing import Any, Optional

from pydantic import BaseModel, Field

from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.medical.medication import Medication, MedicationLog
from backend.app.models.medical.symptom_log import SymptomLog
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.user import User
from backend.app.schemas.medical import ActivityLogCreate, StatusBroadcastRequest
from backend.app.services.medical.activity_service import ActivityService
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.services.medical.comfort_service import ComfortService
from backend.app.services.medical.report_service import NON_DIAGNOSTIC_DISCLAIMER
from backend.app.utils import utc_now


class CircleToolArgs(BaseModel):
    care_circle_id: Optional[str] = Field(default=None, description="Optional CareCircle ID; defaults to the user's active circle.")


class SymptomTrendsArgs(CircleToolArgs):
    limit: int = Field(default=7, ge=1, le=30)


class ComfortTipsArgs(CircleToolArgs):
    topic: str = Field(default="general", max_length=60)


class LogHydrationArgs(CircleToolArgs):
    water_ml: int = Field(..., ge=50, le=3000)


class UpdateStatusArgs(CircleToolArgs):
    status_broadcast: str = Field(..., min_length=2, max_length=240)


async def _resolve_circle(user: User, care_circle_id: Optional[str], scope: str = "general"):
    svc = CareCircleService()
    if care_circle_id:
        return await svc.require_access(user, care_circle_id, scope=scope)  # type: ignore[arg-type]
    circles = await svc.list_accessible_circles(user)
    return circles[0] if circles else None


async def tool_get_symptom_trends(user: User, args: SymptomTrendsArgs) -> tuple[dict[str, Any], str]:
    circle = await _resolve_circle(user, args.care_circle_id, scope="symptoms")
    if circle is None:
        return {"symptoms": [], "alerts": []}, "No CareCircle found"
    logs = (
        await SymptomLog.find(SymptomLog.care_circle_id == circle.id)
        .sort("-recorded_at")
        .limit(args.limit)
        .to_list()
    )
    alerts = (
        await TriageAlert.find(
            TriageAlert.care_circle_id == circle.id,
            TriageAlert.status != "resolved",
        )
        .sort("-created_at")
        .limit(5)
        .to_list()
    )
    from backend.app.services.medical.triage_service import TriageService

    is_pat_or_cg = (user.role or "patient") in ("patient", "caregiver")
    parse_rev_ids = await TriageService.get_parsing_review_report_ids([circle.id])
    held_ids = await TriageService.get_held_report_ids([circle.id]) if is_pat_or_cg else set()
    excluded_ids = parse_rev_ids | held_ids
    items = [
        {
            "recorded_at": l.recorded_at.isoformat(),
            "temperature_c": l.temperature_c,
            "spo2": l.spo2,
            "pain_score": l.pain_score,
            "nausea_score": l.nausea_score,
            "fatigue_score": l.fatigue_score,
            "triage_level": l.triage_level,
            "red_flags": l.red_flags,
            "notes": l.notes,
        }
        for l in logs
    ]
    alert_items = [
        {"severity": a.severity, "title": a.title, "status": a.status, "details": a.details}
        for a in alerts
        if not TriageService.is_alert_from_excluded_report(a, excluded_ids)
    ]
    return (
        {
            "care_circle_id": str(circle.id),
            "symptom_count": len(items),
            "symptoms": items,
            "open_alerts": alert_items,
            "disclaimer": NON_DIAGNOSTIC_DISCLAIMER,
        },
        f"Loaded {len(items)} symptom log(s) and {len(alert_items)} open alert(s)",
    )


async def tool_get_medication_schedule(user: User, args: CircleToolArgs) -> tuple[dict[str, Any], str]:
    circle = await _resolve_circle(user, args.care_circle_id, scope="meds")
    if circle is None:
        return {"medications": [], "cycles": []}, "No CareCircle found"
    meds = await Medication.find(
        Medication.care_circle_id == circle.id,
        Medication.active == True,  # noqa: E712
    ).to_list()
    cycles = await TreatmentCycle.find(
        TreatmentCycle.care_circle_id == circle.id,
        TreatmentCycle.status == "active",
    ).to_list()
    day_start = utc_now().replace(hour=0, minute=0, second=0, microsecond=0)
    today_logs = await MedicationLog.find(
        MedicationLog.care_circle_id == circle.id,
        MedicationLog.acted_at >= day_start,
    ).to_list()
    taken_ids = {l.medication_id for l in today_logs if l.status == "taken"}
    open_alerts = (
        await TriageAlert.find(
            TriageAlert.care_circle_id == circle.id,
            TriageAlert.status != "resolved",
        )
        .sort("-created_at")
        .limit(5)
        .to_list()
    )
    from backend.app.services.medical.triage_service import TriageService

    is_pat_or_cg = (user.role or "patient") in ("patient", "caregiver")
    parse_rev_ids = await TriageService.get_parsing_review_report_ids([circle.id])
    held_ids = await TriageService.get_held_report_ids([circle.id]) if is_pat_or_cg else set()
    excluded_ids = parse_rev_ids | held_ids
    return (
        {
            "care_circle_id": str(circle.id),
            "active_cycles": [
                {
                    "modality": c.modality,
                    "regimen_name": c.regimen_name,
                    "cycle_number": c.cycle_number,
                    "total_cycles": c.total_cycles,
                    "cycle_length_days": c.cycle_length_days,
                    "start_date": c.start_date.isoformat(),
                }
                for c in cycles
            ],
            "medications": [
                {
                    "name": m.name,
                    "dosage": m.dosage,
                    "schedule_times": m.schedule_times,
                    "is_critical": m.is_critical,
                    "instructions": m.instructions,
                    "taken_today": m.id in taken_ids,
                }
                for m in meds
            ],
            "open_alerts": [
                {"severity": a.severity, "source_type": a.source_type, "title": a.title, "details": a.details}
                for a in open_alerts
                if not TriageService.is_alert_from_excluded_report(a, excluded_ids)
            ],
        },
        f"Loaded {len(meds)} medication(s) and {len(cycles)} active cycle(s)",
    )


async def tool_explain_medical_reports(user: User, args: CircleToolArgs) -> tuple[dict[str, Any], str]:
    from backend.app.services.medical.report_service import ReportService
    from backend.app.utils import ensure_utc, utc_now

    circle = await _resolve_circle(user, args.care_circle_id, scope="reports")
    if circle is None:
        return {"reports": []}, "No CareCircle found"
    all_reps = (
        await MedicalReport.find(
            {
                "care_circle_id": circle.id,
                "record_status": {"$nin": ["dismissed", "superseded"]},
            }
        )
        .sort("-report_date")
        .limit(20)
        .to_list()
    )
    clin_ids = set(circle.clinician_ids or [])
    latest_ver = next(
        (
            r
            for r in all_reps
            if not getattr(r, "needs_parsing_review", False)
            and ReportService.is_verified_by_clinician(r, clin_ids)
        ),
        None,
    )
    # Keep top recent reports PLUS ensure latest clinician-verified report is never starved by newer unverified uploads
    selected: list[MedicalReport] = list(all_reps[:3])
    if latest_ver is not None and all(r.id != latest_ver.id for r in selected):
        selected.append(latest_ver)

    redact = (user.role or "patient") in ("patient", "caregiver")
    serialized = []
    unverified_notices: list[str] = []
    ver_dt = (ensure_utc(latest_ver.report_date) or utc_now()) if latest_ver is not None else None
    ver_map = (
        {
            b.name: b
            for b in latest_ver.biomarkers
            if not (getattr(b, "needs_review", False) or b.flag == "needs_review")
        }
        if latest_ver is not None
        else {}
    )
    if latest_ver is not None and ver_dt is not None:
        for ur in all_reps:
            if ReportService.is_verified_by_clinician(ur, clin_ids) or getattr(ur, "needs_parsing_review", False):
                continue
            udt = ensure_utc(ur.report_date) or utc_now()
            if udt < ver_dt:
                continue
            is_ur_held = bool(getattr(ur, "hold_for_clinician_review", False)) and not getattr(ur, "released_to_patient_at", None)
            if redact and is_ur_held:
                continue
            for ub in ur.biomarkers:
                if getattr(ub, "needs_review", False) or ub.flag == "needs_review":
                    continue
                vb = ver_map.get(ub.name)
                if vb is not None and vb.flag in ("low", "critical", "high") and ub.flag == "normal":
                    unverified_notices.append(
                        f"Unverified normal {ub.name} ({ub.value} {ub.unit or vb.unit}) from '{ur.title}' "
                        f"does not replace verified {vb.flag} {vb.value} {vb.unit} ('{latest_ver.title}')."
                    )

    for r in selected:
        is_held = bool(getattr(r, "hold_for_clinician_review", False)) and not getattr(r, "released_to_patient_at", None)
        needs_parse = bool(getattr(r, "needs_parsing_review", False))
        is_ver = ReportService.is_verified_by_clinician(r, clin_ids)
        if redact and is_held:
            serialized.append(
                {
                    "title": "Report pending doctor review",
                    "category": "other",
                    "report_date": r.report_date.isoformat(),
                    "held_for_clinician_review": True,
                    "verified_by_clinician": is_ver,
                    "biomarkers": [],
                    "ai_plain_summary": "Your doctor will explain this",
                    "doctor_questions": [],
                }
            )
        elif needs_parse:
            serialized.append(
                {
                    "title": r.title,
                    "category": r.category,
                    "report_date": r.report_date.isoformat(),
                    "needs_parsing_review": True,
                    "verified_by_clinician": is_ver,
                    "biomarkers": [],
                    "ai_plain_summary": "Flagged for parsing/unit review — values excluded until verified against the original report.",
                    "doctor_questions": [],
                }
            )
        else:
            serialized.append(
                {
                    "title": r.title,
                    "category": r.category,
                    "report_date": r.report_date.isoformat(),
                    "verified_by_clinician": is_ver,
                    "verified_by_name": getattr(r, "verified_by_name", None),
                    "verified_at": r.verified_at.isoformat() if getattr(r, "verified_at", None) else None,
                    "biomarkers": [
                        b.model_dump()
                        for b in r.biomarkers
                        if not (getattr(b, "needs_review", False) or b.flag == "needs_review")
                    ],
                    "ai_plain_summary": r.ai_plain_summary,
                    "doctor_questions": r.doctor_questions,
                }
            )
    payload: dict[str, Any] = {
        "reports": serialized,
        "disclaimer": NON_DIAGNOSTIC_DISCLAIMER,
    }
    if unverified_notices:
        payload["unverified_notice"] = "; ".join(unverified_notices[:4])
    return (
        payload,
        f"Loaded {len(selected)} recent report(s)",
    )


async def tool_prepare_doctor_visit_brief(user: User, args: CircleToolArgs) -> tuple[dict[str, Any], str]:
    from fastapi import HTTPException

    sym_data, _ = await tool_get_symptom_trends(user, SymptomTrendsArgs(care_circle_id=args.care_circle_id, limit=7))
    med_data, _ = await tool_get_medication_schedule(user, args)
    reports_restricted = False
    try:
        rep_data, _ = await tool_explain_medical_reports(user, args)
        reps_list = rep_data.get("reports", [])
    except HTTPException as exc:
        if exc.status_code == 403:
            reps_list = []
            reports_restricted = True
        else:
            raise
    return (
        {
            "symptoms": sym_data.get("symptoms", []),
            "open_alerts": sym_data.get("open_alerts", []),
            "active_cycles": med_data.get("active_cycles", []),
            "medications": med_data.get("medications", []),
            "recent_reports": reps_list,
            "reports_withheld_by_consent": reports_restricted,
            "disclaimer": NON_DIAGNOSTIC_DISCLAIMER,
        },
        "Compiled pre-visit oncology brief",
    )


async def tool_get_comfort_tips(user: User, args: ComfortTipsArgs) -> tuple[dict[str, Any], str]:
    raw = (args.topic or "general").lower()
    if any(k in raw for k in ("throat", "swallow", "esophag", "cough", "radiation")):
        topic = "radiation_throat"
    elif "nausea" in raw or "vomit" in raw:
        topic = "nausea"
    elif "neuro" in raw or "tingl" in raw or "numb" in raw:
        topic = "neuropathy"
    elif "mouth" in raw or "sore" in raw:
        topic = "mouth_sores"
    elif "fatigue" in raw or "tired" in raw:
        topic = "fatigue"
    elif "pain" in raw:
        topic = "pain"
    elif "hydrat" in raw or "water" in raw:
        topic = "dehydration"
    else:
        topic = args.topic
    tips = ComfortService.get_tips(topic)
    return tips, f"Loaded supportive comfort guidance ({tips['title']})"


async def tool_log_hydration(user: User, args: LogHydrationArgs) -> tuple[dict[str, Any], str]:
    circle = await _resolve_circle(user, args.care_circle_id, scope="general")
    if circle is None:
        return {"error": "No accessible CareCircle found"}, "Failed to log hydration"
    entry = await ActivityService().log_activity(
        user,
        str(circle.id),
        ActivityLogCreate(
            water_ml=args.water_ml,
            on_behalf_of_patient=user.id != circle.patient_id,
            notes="Logged via OncoGuide AI approval gate",
        ),
    )
    return (
        {"care_circle_id": str(circle.id), "water_ml": entry.water_ml, "status": "logged"},
        f"Logged {entry.water_ml} ml hydration",
    )


async def tool_update_status(user: User, args: UpdateStatusArgs) -> tuple[dict[str, Any], str]:
    circle = await _resolve_circle(user, args.care_circle_id, scope="general")
    if circle is None:
        return {"error": "No accessible CareCircle found"}, "Failed to update status"
    updated = await CareCircleService().update_status_broadcast(
        user,
        str(circle.id),
        StatusBroadcastRequest(status_broadcast=args.status_broadcast),
    )
    return (
        {"care_circle_id": updated.id, "status_broadcast": updated.status_broadcast},
        f"Updated Status Banner: {updated.status_broadcast}",
    )
