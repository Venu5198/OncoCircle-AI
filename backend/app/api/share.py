"""Expiring Cross-State Visiting-Doctor QR Share links backed by Redis TTL + PHI Audit Logging."""

from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from backend.app.database.redis_store import redis_store
from backend.app.dependencies import get_current_user
from backend.app.models.medical.care_circle import CareCircle
from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.user import User
from backend.app.services.medical.audit_service import AuditService
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.services.medical.care_pack_service import CarePackService
from backend.app.utils import parse_object_id, utc_now

router = APIRouter(prefix="/api", tags=["qr-share"])

SHARE_KEY_PREFIX = "oncocircle:share:token:"
CIRCLE_INDEX_PREFIX = "oncocircle:share:circle:"

SHARE_LANG_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "banner": "Verified Cross-State Oncology Patient Brief",
        "diagnosis": "Diagnosis",
        "regimen": "Current Regimen & Cycle",
        "localization": "Primary Tumor Site",
        "allergies": "Allergies",
        "meds": "Active Medications",
        "reports": "Recent Lab & Scan Summary",
        "emergency": "Emergency Contact",
        "precaution": "ER Warning",
    },
    "hi": {
        "banner": "सत्यापित क्रॉस-स्टेट ऑन्कोलॉजी रोगी सारांश",
        "diagnosis": "रोग निदान (Diagnosis)",
        "regimen": "वर्तमान उपचार और चक्र",
        "localization": "मुख्य ट्यूमर स्थान",
        "allergies": "एलर्जी",
        "meds": "सक्रिय दवाइयाँ",
        "reports": "हालिया लैब और स्कैन रिपोर्ट",
        "emergency": "आपातकालीन संपर्क",
        "precaution": "आपातकालीन चेतावनी",
    },
    "te": {
        "banner": "ధృవీకరించబడిన క్రాస్-స్టేట్ ఆంకాలజీ రోగి సారాంశం",
        "diagnosis": "రోగ నిర్ధారణ (Diagnosis)",
        "regimen": "ప్రస్తుత చికిత్స మరియు సైకిల్",
        "localization": "ప్రధాన కణితి భాగం",
        "allergies": "అలర్జీలు",
        "meds": "ప్రస్తుత మందులు",
        "reports": "ఇటీవలి ల్యాబ్ మరియు స్కాన్ సారాంశం",
        "emergency": "అత్యవసర సంప్రదింపు",
        "precaution": "అత్యవసర హెచ్చరిక",
    },
    "ta": {
        "banner": "சரிபார்க்கப்பட்ட மாநிலம் தாண்டிய புற்றுநோய் நோயாளி சுருக்கம்",
        "diagnosis": "நோய் கண்டறிதல்",
        "regimen": "தற்போதைய சிகிச்சை மற்றும் சுழற்சி",
        "localization": "முதன்மை கட்டி இடம்",
        "allergies": "ஒவ்வாமை",
        "meds": "தற்போதைய மருந்துகள்",
        "reports": "சமீபத்திய ஆய்வக மற்றும் ஸ்கேன் சுருக்கம்",
        "emergency": "அவசர தொடர்பு",
        "precaution": "அவசர எச்சரிக்கை",
    },
}


class ShareLinkCreateRequest(BaseModel):
    ttl_hours: int = Field(default=24, ge=1, le=168)
    purpose: str = Field(default="Cross-State Visiting Doctor Consultation", min_length=2, max_length=120)


class ShareLinkOut(BaseModel):
    active: bool
    token: Optional[str] = None
    share_url: Optional[str] = None
    ttl_seconds: int = 0
    expires_at: Optional[str] = None
    purpose: Optional[str] = None
    created_by: Optional[str] = None


def _share_url(token: str) -> str:
    return f"/share.html?token={token}"


@router.post("/care-circles/{circle_id}/share-link", response_model=ShareLinkOut, status_code=status.HTTP_201_CREATED)
async def create_qr_share_link(
    circle_id: str,
    payload: ShareLinkCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ShareLinkOut:
    """Create a Redis-TTL auto-expiring read-only QR share link for visiting/out-of-state doctors."""
    circle = await CareCircleService().require_access(
        current_user, circle_id, scope="general", audit_action="create_qr_share_link", ip_address=request.client.host if request.client else None
    )
    if current_user.role == "family":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Extended family cannot generate clinical QR links")

    # Revoke any prior active token for this circle so only 1 live token exists at a time
    old_meta = await redis_store.get_json(f"{CIRCLE_INDEX_PREFIX}{circle.id}")
    if isinstance(old_meta, dict) and old_meta.get("token"):
        await redis_store.delete(f"{SHARE_KEY_PREFIX}{old_meta['token']}")

    token = secrets.token_urlsafe(24)
    ttl_seconds = int(payload.ttl_hours) * 3600
    now = utc_now()
    expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
    record = {
        "token": token,
        "care_circle_id": str(circle.id),
        "patient_id": str(circle.patient_id),
        "purpose": payload.purpose.strip(),
        "created_by": current_user.display_name,
        "created_at": now.isoformat(),
        "expires_at": expires_at,
    }
    await redis_store.set_json(f"{SHARE_KEY_PREFIX}{token}", record, ttl_seconds=ttl_seconds)
    await redis_store.set_json(f"{CIRCLE_INDEX_PREFIX}{circle.id}", record, ttl_seconds=ttl_seconds)

    return ShareLinkOut(
        active=True,
        token=token,
        share_url=_share_url(token),
        ttl_seconds=ttl_seconds,
        expires_at=expires_at,
        purpose=record["purpose"],
        created_by=record["created_by"],
    )


@router.get("/care-circles/{circle_id}/share-link", response_model=ShareLinkOut)
async def get_qr_share_status(
    circle_id: str,
    current_user: User = Depends(get_current_user),
) -> ShareLinkOut:
    """Return active QR share token status & remaining Redis TTL for a Care Circle."""
    circle = await CareCircleService().require_access(current_user, circle_id, scope="general")
    if current_user.role == "family":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Extended family cannot manage clinical QR links")
    meta = await redis_store.get_json(f"{CIRCLE_INDEX_PREFIX}{circle.id}")
    if not isinstance(meta, dict) or not meta.get("token"):
        return ShareLinkOut(active=False)
    ttl = await redis_store.ttl(f"{SHARE_KEY_PREFIX}{meta['token']}")
    if ttl <= 0:
        return ShareLinkOut(active=False)
    return ShareLinkOut(
        active=True,
        token=meta["token"],
        share_url=_share_url(meta["token"]),
        ttl_seconds=ttl,
        expires_at=meta.get("expires_at"),
        purpose=meta.get("purpose"),
        created_by=meta.get("created_by"),
    )


@router.delete("/care-circles/{circle_id}/share-link", response_model=ShareLinkOut)
async def revoke_qr_share_link(
    circle_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> ShareLinkOut:
    """Immediately revoke any active QR share token in Redis."""
    circle = await CareCircleService().require_access(
        current_user, circle_id, scope="general", audit_action="revoke_qr_share_link", ip_address=request.client.host if request.client else None
    )
    if current_user.role == "family":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Extended family cannot revoke clinical QR links")
    meta = await redis_store.get_json(f"{CIRCLE_INDEX_PREFIX}{circle.id}")
    keys = [f"{CIRCLE_INDEX_PREFIX}{circle.id}"]
    if isinstance(meta, dict) and meta.get("token"):
        keys.append(f"{SHARE_KEY_PREFIX}{meta['token']}")
    await redis_store.delete(*keys)
    return ShareLinkOut(active=False)


@router.get("/share/{token}")
async def resolve_qr_share_link(
    token: str,
    request: Request,
    lang: Literal["en", "hi", "te", "ta"] = Query(default="en"),
) -> dict[str, Any]:
    """Read-only endpoint for visiting out-of-state clinicians scanning a patient's QR token."""
    meta = await redis_store.get_json(f"{SHARE_KEY_PREFIX}{token}")
    if not isinstance(meta, dict) or not meta.get("care_circle_id"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Share link expired or revoked by patient",
        )
    coid = parse_object_id(meta["care_circle_id"], "care_circle_id")
    circle = await CareCircle.get(coid)
    if circle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Care circle not found")

    await AuditService().record(
        actor_id=None,
        actor_label="Anonymous QR Visitor",
        actor_role="anonymous_visitor",
        patient_id=circle.patient_id,
        care_circle_id=circle.id,
        action="scan_qr_share_summary",
        resource_type="qr_share",
        resource_id=token[:16],
        ip_address=request.client.host if request.client else None,
    )

    er = await CarePackService().compose_er_card(circle)
    allow_reports = bool(circle.consent_settings.caregiver_reports)
    allow_meds = bool(circle.consent_settings.caregiver_meds)
    reports = (
        await MedicalReport.find(MedicalReport.care_circle_id == circle.id).sort("-report_date").limit(4).to_list()
        if allow_reports
        else []
    )
    held_titles = {
        r.title
        for r in reports
        if r.hold_for_clinician_review and not r.released_to_patient_at
    }
    recent_reports = []
    for r in reports:
        is_held = bool(r.hold_for_clinician_review and not r.released_to_patient_at)
        recent_reports.append(
            {
                "title": r.title,
                "category": r.category,
                "report_date": r.report_date.isoformat(),
                "summary": (
                    "Pending clinician verification"
                    if is_held
                    else (r.ai_plain_summary or "Uploaded report in encrypted vault")
                ),
                "flagged_markers": (
                    []
                    if is_held
                    else [
                        f"{b.name}: {b.value} {b.unit} ({b.flag})"
                        for b in (r.biomarkers or [])
                        if b.flag != "normal"
                    ][:5]
                ),
            }
        )
    loc = getattr(circle, "cancer_localization", None)
    loc_from_held = False
    if loc and loc.source_report_title:
        if loc.source_report_title in held_titles:
            loc_from_held = True
        else:
            held_match = await MedicalReport.find_one(
                MedicalReport.care_circle_id == circle.id,
                MedicalReport.title == loc.source_report_title,
                MedicalReport.hold_for_clinician_review == True,  # noqa: E712
                MedicalReport.released_to_patient_at == None,  # noqa: E711
            )
            loc_from_held = held_match is not None
    ttl_rem = await redis_store.ttl(f"{SHARE_KEY_PREFIX}{token}")
    return {
        "labels": SHARE_LANG_LABELS.get(lang, SHARE_LANG_LABELS["en"]),
        "lang": lang,
        "purpose": meta.get("purpose"),
        "expires_at": meta.get("expires_at"),
        "ttl_seconds": max(0, ttl_rem),
        "patient_name": er.patient_name,
        "cancer_type": er.cancer_type,
        "stage": er.stage,
        "diagnosis_summary": er.diagnosis_summary,
        "active_regimen": er.active_regimen,
        "cycle_status": er.cycle_status,
        "is_nadir_window": er.is_nadir_window,
        "allergies": er.allergies,
        "active_medications": er.active_medications if allow_meds else [],
        "oncologists": er.oncologists,
        "emergency_contact_name": er.emergency_contact_name,
        "emergency_contact_phone": er.emergency_contact_phone,
        "precaution_note": er.precaution_note,
        "reports_withheld_by_consent": not allow_reports,
        "medications_withheld_by_consent": not allow_meds,
        "localization": (
            {
                "target_organ": loc.target_organ,
                "cancer_subsite": loc.cancer_subsite,
                "lesion_summary": loc.lesion_summary,
                "baseline_cm": getattr(loc, "baseline_cm", None),
                "current_cm": getattr(loc, "current_cm", None),
            }
            if loc and loc.target_organ and not loc_from_held
            else None
        ),
        "recent_reports": recent_reports,
    }
