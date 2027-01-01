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
CREATOR_INDEX_PREFIX = "oncocircle:share:creator:"
MAX_SHARE_TTL_SECONDS = 168 * 3600


async def _register_creator_share(user_id: str, token: str, circle_id: str) -> None:
    key = f"{CREATOR_INDEX_PREFIX}{user_id}"
    items = await redis_store.get_json(key)
    entries = [e for e in (items if isinstance(items, list) else []) if isinstance(e, dict) and e.get("token") != token]
    entries.append({"token": token, "care_circle_id": circle_id})
    await redis_store.set_json(key, entries[-50:], ttl_seconds=MAX_SHARE_TTL_SECONDS)


async def revoke_share_links_for_user(user_id: str) -> None:
    """Revoke every active QR share link created by or belonging to a deactivated user."""
    key = f"{CREATOR_INDEX_PREFIX}{user_id}"
    items = await redis_store.get_json(key)
    if isinstance(items, list):
        del_keys: list[str] = [key]
        for entry in items:
            if not isinstance(entry, dict):
                continue
            tok = entry.get("token")
            cid = entry.get("care_circle_id")
            if tok:
                del_keys.append(f"{SHARE_KEY_PREFIX}{tok}")
            if cid:
                cur = await redis_store.get_json(f"{CIRCLE_INDEX_PREFIX}{cid}")
                if isinstance(cur, dict) and cur.get("token") == tok:
                    del_keys.append(f"{CIRCLE_INDEX_PREFIX}{cid}")
        await redis_store.delete(*del_keys)
    # Also revoke any share link on circles owned by this user (patient deactivation)
    try:
        uid_oid = parse_object_id(user_id, "user_id")
    except Exception:
        return
    circles = await CareCircle.find(CareCircle.patient_id == uid_oid).to_list()
    for c in circles:
        meta = await redis_store.get_json(f"{CIRCLE_INDEX_PREFIX}{c.id}")
        keys = [f"{CIRCLE_INDEX_PREFIX}{c.id}"]
        if isinstance(meta, dict) and meta.get("token"):
            keys.append(f"{SHARE_KEY_PREFIX}{meta['token']}")
        await redis_store.delete(*keys)


async def revoke_share_links_by_creator_for_circle(user_id: str, circle_id: str) -> None:
    """Revoke any active QR share link for circle_id that was created by a removed member."""
    key = f"{CREATOR_INDEX_PREFIX}{user_id}"
    items = await redis_store.get_json(key)
    keep: list[dict] = []
    del_keys: list[str] = []
    if isinstance(items, list):
        for entry in items:
            if not isinstance(entry, dict):
                continue
            if entry.get("care_circle_id") == circle_id:
                if entry.get("token"):
                    del_keys.append(f"{SHARE_KEY_PREFIX}{entry['token']}")
                cur = await redis_store.get_json(f"{CIRCLE_INDEX_PREFIX}{circle_id}")
                if isinstance(cur, dict) and cur.get("token") == entry.get("token"):
                    del_keys.append(f"{CIRCLE_INDEX_PREFIX}{circle_id}")
            else:
                keep.append(entry)
    if del_keys:
        await redis_store.delete(*del_keys)
    if isinstance(items, list):
        if keep:
            await redis_store.set_json(key, keep, ttl_seconds=MAX_SHARE_TTL_SECONDS)
        else:
            await redis_store.delete(key)
    # Fallback check directly on circle index in case creator index expired earlier
    cur = await redis_store.get_json(f"{CIRCLE_INDEX_PREFIX}{circle_id}")
    if isinstance(cur, dict) and cur.get("created_by_id") == user_id:
        keys = [f"{CIRCLE_INDEX_PREFIX}{circle_id}"]
        if cur.get("token"):
            keys.append(f"{SHARE_KEY_PREFIX}{cur['token']}")
        await redis_store.delete(*keys)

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
        "created_by_id": str(current_user.id),
        "created_at": now.isoformat(),
        "expires_at": expires_at,
    }
    await redis_store.set_json(f"{SHARE_KEY_PREFIX}{token}", record, ttl_seconds=ttl_seconds)
    await redis_store.set_json(f"{CIRCLE_INDEX_PREFIX}{circle.id}", record, ttl_seconds=ttl_seconds)
    await _register_creator_share(str(current_user.id), token, str(circle.id))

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
    patient = await User.get(circle.patient_id)
    if patient is None or not patient.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Share link revoked (account inactive)")
    creator_id_str = meta.get("created_by_id")
    if creator_id_str:
        try:
            creator_oid = parse_object_id(creator_id_str, "created_by_id")
        except Exception:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Share link revoked")
        creator = await User.get(creator_oid)
        allowed_members = {
            circle.patient_id,
            *(circle.caregiver_ids or []),
            *(circle.clinician_ids or []),
            *(getattr(circle, "assigned_admin_ids", []) or []),
        }
        if creator is None or not creator.is_active or creator_oid not in allowed_members:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Share link revoked (creator no longer authorized)")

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

    allow_diagnosis = bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
    allow_reports = bool(circle.consent_settings.caregiver_reports)
    allow_meds = bool(circle.consent_settings.caregiver_meds)
    er = await CarePackService().compose_er_card(
        circle,
        redact_diagnosis=not allow_diagnosis,
        redact_reports=not allow_reports,
    )
    reports = (
        await MedicalReport.find(
            {
                "care_circle_id": circle.id,
                "record_status": {"$nin": ["dismissed", "superseded"]},
            }
        )
        .sort("-report_date")
        .limit(4)
        .to_list()
        if allow_reports
        else []
    )
    excluded_titles = {
        r.title
        for r in reports
        if (r.hold_for_clinician_review and not r.released_to_patient_at)
        or getattr(r, "needs_parsing_review", False)
    }
    recent_reports = []
    for r in reports:
        is_held = bool(r.hold_for_clinician_review and not r.released_to_patient_at)
        needs_parse = bool(getattr(r, "needs_parsing_review", False))
        recent_reports.append(
            {
                "title": "Report pending doctor review" if is_held else r.title,
                "category": "other" if is_held else r.category,
                "report_date": r.report_date.isoformat(),
                "needs_parsing_review": False if is_held else needs_parse,
                "summary": (
                    "Your doctor will explain this"
                    if is_held
                    else (
                        "Pending parsing/unit verification — excluded from automated summary"
                        if needs_parse
                        else (r.ai_plain_summary or "Uploaded report in encrypted vault")
                    )
                ),
                "flagged_markers": (
                    []
                    if (is_held or needs_parse)
                    else [
                        f"{b.name}: {b.value} {b.unit} ({b.flag})"
                        for b in (r.biomarkers or [])
                        if b.flag not in ("normal", "needs_review") and not getattr(b, "needs_review", False)
                    ][:5]
                ),
            }
        )
    loc = getattr(circle, "cancer_localization", None)
    loc_from_held = False
    if loc and loc.source_report_title:
        if loc.source_report_title in excluded_titles:
            loc_from_held = True
        else:
            bad_match = await MedicalReport.find_one(
                {
                    "care_circle_id": circle.id,
                    "title": loc.source_report_title,
                    "$or": [
                        {"hold_for_clinician_review": True, "released_to_patient_at": None},
                        {"needs_parsing_review": True},
                        {"record_status": {"$in": ["dismissed", "superseded"]}},
                    ],
                }
            )
            loc_from_held = bad_match is not None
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
        "diagnosis_withheld_by_consent": not allow_diagnosis,
        "reports_withheld_by_consent": not allow_reports,
        "medications_withheld_by_consent": not allow_meds,
        "localization": (
            {
                "target_organ": loc.target_organ,
                "cancer_subsite": loc.cancer_subsite,
                "lesion_summary": (
                    loc.lesion_summary
                    if (allow_reports or loc.source_report_title in (None, "Care Profile", "Hospital Intake"))
                    else None
                ),
                "baseline_cm": (
                    getattr(loc, "baseline_cm", None)
                    if (allow_reports or loc.source_report_title in (None, "Care Profile", "Hospital Intake"))
                    else None
                ),
                "current_cm": (
                    getattr(loc, "current_cm", None)
                    if (allow_reports or loc.source_report_title in (None, "Care Profile", "Hospital Intake"))
                    else None
                ),
            }
            if allow_diagnosis and loc and loc.target_organ and not loc_from_held
            else None
        ),
        "recent_reports": recent_reports,
    }
