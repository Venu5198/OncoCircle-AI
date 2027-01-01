"""3D Anatomical Dual-Explanation Pain Pin service with deterministic red-flag zones and offline fallback."""

import re
from typing import Literal, Optional

from fastapi import HTTPException, status

from backend.app.models.medical.clinical_note import PainPin
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.clinician import PainPinCreateRequest, PainPinOut
from backend.app.services.agent.model_router import ModelRouter
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.services.medical.medication_service import MedicationService
from backend.app.services.medical.triage_service import TriageService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager

SENSATION_LABELS = {
    "sharp": "sharp pain",
    "dull_ache": "dull ache",
    "burning": "burning sensation",
    "tingling_numb": "tingling / numbness",
    "swelling_hot": "warmth / swelling",
}

DURATION_LABELS = {
    "just_started": "acute onset",
    "few_days": "subacute (a few days)",
    "getting_worse": "progressive / worsening",
}

# Anatomical zone catalog with laterality, patient comfort guidance, and clinician localization territory
MESH_CLINICAL_MAP: dict[str, dict[str, str]] = {
    "head_neck": {
        "label": "Head & Neck / Oral Region",
        "region_doc": "Cranial / cervical / oropharyngeal region",
        "patient_tip": "Use gentle saltwater rinses if mouth soreness is involved, stay hydrated, and contact your oncology team promptly for sudden headache or vision changes.",
        "doc_diff": "Evaluate mucositis, cranial/sinus discomfort, or neurological symptoms if severe or progressive.",
    },
    "chest_central": {
        "label": "Central Chest / Sternum",
        "region_doc": "Anterior mediastinal / precordial thoracic zone",
        "patient_tip": "Discomfort in the center of your chest always deserves quick attention. Rest and call your oncology clinic or emergency line immediately—especially if accompanied by shortness of breath.",
        "doc_diff": "Urgent cardiopulmonary screen (cardiotoxicity, PE, pericardial effusion, or infusion reaction) vs musculoskeletal wall pain.",
    },
    "chest_port_left": {
        "label": "Left Chest / Catheter Port Site",
        "region_doc": "Left infraclavicular / implanted venous port pocket",
        "patient_tip": "Keep the port area clean and dry, avoid tight straps, and check gently for redness, warmth, or swelling.",
        "doc_diff": "Assess implanted venous access site for local infection, catheter-related DVT, extravasation, or mechanical irritation.",
    },
    "chest_port_right": {
        "label": "Right Upper Chest / Port Site",
        "region_doc": "Right infraclavicular / implanted port pocket & upper anterior chest wall",
        "patient_tip": "Rest the upper chest gently, avoid tight straps, and ask your oncology nurse or care team to inspect any warmth, tightness, or redness around the port site.",
        "doc_diff": "Possible Port-Site Phlebitis / Radiation Dermatitis, catheter pocket infection, or venous thrombosis differential.",
    },
    "ruq_abdomen": {
        "label": "Right Upper Abdomen (Under Right Ribs)",
        "region_doc": "Right upper quadrant (RUQ) / hepatic capsule & biliary territory",
        "patient_tip": "Stay lightly hydrated with bland meals if nauseated, and report persistent pain under your right ribs or yellowing skin/eyes to your care team.",
        "doc_diff": "Correlate with LFTs (AST/ALT/Bilirubin) for hepatic capsular distension, biliary irritation, or GI mucositis.",
    },
    "luq_abdomen": {
        "label": "Left Upper Abdomen (Stomach / Ribs)",
        "region_doc": "Left upper quadrant (LUQ) / gastric & splenic territory",
        "patient_tip": "Small, frequent bland meals may ease stomach discomfort; avoid NSAIDs unless approved by your oncologist.",
        "doc_diff": "Consider chemotherapy gastritis/mucositis, reflux, or splenic enlargement differential.",
    },
    "pelvis_lower_abdomen": {
        "label": "Lower Abdomen / Pelvis",
        "region_doc": "Hypogastric / pelvic & lower GI territory",
        "patient_tip": "Track bowel habits and hydration closely; let your team know about cramping, fever, or urinary burning.",
        "doc_diff": "Evaluate chemotherapy-induced enterocolitis, constipation, or pelvic visceral discomfort.",
    },
    "lumbar_spine": {
        "label": "Lower Back / Lumbar Spine",
        "region_doc": "Lumbar paraspinal / L1–L5 vertebral territory",
        "patient_tip": "Gentle posture support can help muscular stiffness, but call your clinic immediately if back pain feels new and severe or comes with leg weakness/numbness.",
        "doc_diff": "Assess mechanical strain vs growth-factor bone pain vs spinal cord compression screen if progressive/neurologic.",
    },
    "arm_left": {
        "label": "Left Arm / Shoulder",
        "region_doc": "Left upper extremity (deltoid / brachial / antecubital)",
        "patient_tip": "Avoid lifting heavy items or tight blood pressure cuffs on an arm with lymph node surgery or a PICC line.",
        "doc_diff": "Consider lymphedema, superficial thrombophlebitis, infusion irritation, or radicular referral.",
    },
    "arm_right": {
        "label": "Right Arm / Shoulder",
        "region_doc": "Right upper extremity (deltoid / brachial / antecubital)",
        "patient_tip": "Rest the arm comfortably and avoid tight sleeves if you notice mild swelling.",
        "doc_diff": "Evaluate post-infusion phlebitis, lymphedema risk, or brachial plexus irritation.",
    },
    "hand_left_distal": {
        "label": "Left Hand & Fingers",
        "region_doc": "Left distal upper-extremity glove distribution (digits 1–5)",
        "patient_tip": "Protect your fingers from extreme cold or hot surfaces, and let your team know if buttoning shirts or holding cups becomes difficult.",
        "doc_diff": "Consistent with peripheral sensory neuropathy (or cold-triggered oxaliplatin dysesthesia / palmar-plantar erythrodysesthesia).",
    },
    "hand_right_distal": {
        "label": "Right Hand & Fingers",
        "region_doc": "Right distal upper-extremity glove distribution (digits 1–5)",
        "patient_tip": "Use insulated gloves around cold objects and report trouble gripping utensils or typing.",
        "doc_diff": "Consistent with distal sensory neuropathy or hand-foot syndrome; correlate with cumulative taxane/platinum/capecitabine dose.",
    },
    "thigh_left": {
        "label": "Left Thigh / Hip",
        "region_doc": "Left proximal lower extremity / femoral-hip region",
        "patient_tip": "Move gently as tolerated and report deep hip aching or unilateral leg swelling promptly.",
        "doc_diff": "Evaluate growth-factor myalgia, proximal neuropathy, or proximal venous/osseous etiology.",
    },
    "thigh_right": {
        "label": "Right Thigh / Hip",
        "region_doc": "Right proximal lower extremity / femoral-hip region",
        "patient_tip": "Keep weight balanced when standing; notify your clinic if pain limits walking.",
        "doc_diff": "Evaluate musculoskeletal/myalgia symptoms vs referred lumbosacral or osseous discomfort.",
    },
    "calf_left": {
        "label": "Left Calf / Lower Leg",
        "region_doc": "Left posterior lower-leg crural / deep venous territory",
        "patient_tip": "Calf tightness or warmth—especially on one side—should always be checked quickly by your care team rather than massaged.",
        "doc_diff": "Prioritize unilateral DVT rule-out (Doppler ultrasound evaluation) especially with warmth, swelling, or worsening onset.",
    },
    "calf_right": {
        "label": "Right Calf / Lower Leg",
        "region_doc": "Right posterior lower-leg crural / deep venous territory",
        "patient_tip": "Avoid rubbing a tight or warm calf and contact your clinic right away for a quick check.",
        "doc_diff": "Prioritize unilateral DVT rule-out alongside superficial phlebitis or steroid myopathy.",
    },
    "foot_left_distal": {
        "label": "Left Foot & Toes",
        "region_doc": "Left distal stocking distribution (pedal/plantar digits)",
        "patient_tip": "Wear cushioned footwear, check feet visually for blisters, and take care on stairs if toes feel numb or tingly from neuropathy.",
        "doc_diff": "CTCAE Peripheral Sensory Neuropathy (stocking distribution) or plantar erythrodysesthesia; correlate with cumulative Paclitaxel/taxane or platinum dose and evaluate for dose modification.",
    },
    "foot_right_distal": {
        "label": "Right Foot & Toes",
        "region_doc": "Right distal stocking distribution (pedal/plantar digits)",
        "patient_tip": "Choose soft supportive socks/shoes and let your oncology nurse know if tingling or balance changes affect walking.",
        "doc_diff": "CTCAE Peripheral Sensory Neuropathy (stocking distribution) or plantar erythema; correlate with cumulative Paclitaxel/taxane or platinum dose and assess ADL gait safety.",
    },
}


class PainPinService:
    """Persists 3D body-map pain pins with deterministic red-flag triggers and dual audience summaries."""

    def __init__(self) -> None:
        self.circle_service = CareCircleService()
        self.user_repo = UserRepository()
        self.med_service = MedicationService()
        self.triage_service = TriageService()
        self.model_router = ModelRouter()

    @staticmethod
    def evaluate_pin(
        *,
        mesh_zone: str,
        mesh_label: str,
        severity: int,
        sensation: str,
        duration: str,
        regimen_name: Optional[str] = None,
    ) -> tuple[int, Literal["green", "amber", "red"], Optional[str], str, str]:
        """Deterministic safety evaluation & offline dual-layer clinical + patient summary generation."""
        info = MESH_CLINICAL_MAP.get(
            mesh_zone,
            {
                "label": mesh_label,
                "region_doc": mesh_label,
                "patient_tip": "Rest comfortably and mention this symptom at your next check-in or call your oncology nurse if it worsens.",
                "doc_diff": "Correlate anatomical pin location with current regimen and recent labs.",
            },
        )
        zone_label = info["label"]
        sens_lbl = SENSATION_LABELS.get(sensation, sensation)
        dur_lbl = DURATION_LABELS.get(duration, duration)

        # Deterministic NCI CTCAE-aligned grade estimate
        if severity >= 8:
            ctcae_grade = 3
        elif severity >= 4:
            ctcae_grade = 2
        else:
            ctcae_grade = 1

        triage_level: Literal["green", "amber", "red"] = "green"
        red_reason: Optional[str] = None

        # Safety Guardrail 2: Red-flag pin zones trigger regardless of low pain score!
        if mesh_zone == "chest_central" and sensation in ("sharp", "swelling_hot", "burning", "dull_ache"):
            triage_level = "red"
            red_reason = f"High-risk zone pinned ({zone_label}: {sens_lbl}, {severity}/10) — prompt cardiopulmonary evaluation required"
        elif mesh_zone in ("calf_left", "calf_right") and sensation == "swelling_hot":
            triage_level = "red"
            red_reason = f"Unilateral {zone_label} warmth/swelling ({severity}/10) — urgent DVT screening advised"
        elif mesh_zone in ("chest_port_left", "chest_port_right") and sensation == "swelling_hot":
            triage_level = "red"
            red_reason = f"Possible Port-Site Phlebitis / Radiation Dermatitis at {zone_label} ({severity}/10) — prompt nursing/port evaluation advised"
        elif severity >= 9 or (ctcae_grade >= 3 and duration == "getting_worse"):
            triage_level = "red"
            red_reason = f"Severe/worsening localized symptom at {zone_label} ({severity}/10, CTCAE Grade {ctcae_grade})"
        elif severity >= 6 or sensation == "swelling_hot" or (mesh_zone == "lumbar_spine" and severity >= 5):
            triage_level = "amber"
            red_reason = f"Elevated localized symptom at {zone_label} ({sens_lbl}, {severity}/10) — same-day nursing review"

        sev_word = "mild" if severity <= 3 else ("moderate" if severity <= 6 else "strong")
        urgent_line = (
            " Please ask your oncology nurse or care team to inspect this area promptly rather than waiting for your next scheduled visit."
            if triage_level == "red"
            else ""
        )
        patient_summary = (
            f"You marked {sev_word} {sens_lbl} ({severity}/10) at your {zone_label.lower()}. "
            f"{info['patient_tip']}{urgent_line}"
        )

        regimen_txt = f" Active regimen: {regimen_name}." if regimen_name else ""
        clinician_note = (
            f"{info['region_doc']} ({sens_lbl}, severity {severity}/10, {dur_lbl}). "
            f"Estimated CTCAE Grade {ctcae_grade} — {info['doc_diff']}{regimen_txt} "
            "[Localization support only — not an independent diagnosis.]"
        )
        return ctcae_grade, triage_level, red_reason, patient_summary, clinician_note

    @staticmethod
    def parse_dual_llm_reply(raw_text: str) -> tuple[Optional[str], Optional[str]]:
        """Safely separate PATIENT and DOCTOR sections without leaking prefixes or markdown markers."""
        cleaned = (raw_text or "").strip()
        if not cleaned or cleaned.startswith("LLM request failed"):
            return None, None
        p_match = re.search(
            r"(?:^|\n)\s*\*{0,2}PATIENT\*{0,2}\s*:\s*\*{0,2}\s*(.+?)(?=(?:\n\s*\*{0,2}DOCTOR\*{0,2}\s*:)|\Z)",
            cleaned,
            flags=re.IGNORECASE | re.DOTALL,
        )
        d_match = re.search(
            r"(?:^|\n)\s*\*{0,2}DOCTOR\*{0,2}\s*:\s*\*{0,2}\s*(.+?)(?=(?:\n\s*\*{0,2}PATIENT\*{0,2}\s*:)|\Z)",
            cleaned,
            flags=re.IGNORECASE | re.DOTALL,
        )
        p_txt = re.sub(r"^\*+|\*+$", "", p_match.group(1).strip()).strip() if p_match else None
        d_txt = re.sub(r"^\*+|\*+$", "", d_match.group(1).strip()).strip() if d_match else None
        return (p_txt if p_txt and len(p_txt) > 20 else None), (d_txt if d_txt and len(d_txt) > 20 else None)

    @staticmethod
    def to_out(pin: PainPin) -> PainPinOut:
        return PainPinOut(
            id=str(pin.id),
            care_circle_id=str(pin.care_circle_id),
            patient_id=str(pin.patient_id),
            mesh_zone=pin.mesh_zone,
            mesh_label=pin.mesh_label,
            coordinates=pin.coordinates,
            severity=pin.severity,
            sensation=pin.sensation,
            duration=pin.duration,
            notes=pin.notes,
            cycle_number=pin.cycle_number,
            cycle_day=pin.cycle_day,
            ctcae_grade=pin.ctcae_grade,
            triage_level=pin.triage_level,
            red_flag_reason=pin.red_flag_reason,
            patient_summary=pin.patient_summary,
            clinician_clinical_note=pin.clinician_clinical_note,
            removal_requested_at=ensure_utc(getattr(pin, "removal_requested_at", None)),
            removal_request_reason=getattr(pin, "removal_request_reason", None),
            created_at=ensure_utc(pin.created_at) or utc_now(),
        )

    async def create_pin(
        self,
        current_user: User,
        circle_id: str,
        payload: PainPinCreateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> PainPinOut:
        circle = await self.circle_service.require_access(
            current_user, circle_id, scope="symptoms", audit_action="create_pain_pin", ip_address=ip_address
        )
        zone = payload.mesh_zone.strip().lower()
        info = MESH_CLINICAL_MAP.get(zone)
        mesh_label = info["label"] if info else (payload.mesh_label or zone.replace("_", " ").title())

        active_cycle = await TreatmentCycle.find(
            {"care_circle_id": circle.id, "status": {"$in": ["active", "paused"]}}
        ).sort("-created_at").first_or_none()
        cyc_num = active_cycle.cycle_number if active_cycle else None
        cyc_day = self.med_service._to_cycle_out(active_cycle).cycle_day if active_cycle else None
        reg_name = active_cycle.regimen_name if active_cycle else None

        ctcae_grade, triage_lvl, red_reason, pat_sum, doc_note = self.evaluate_pin(
            mesh_zone=zone,
            mesh_label=mesh_label,
            severity=payload.severity,
            sensation=payload.sensation,
            duration=payload.duration,
            regimen_name=reg_name,
        )

        # Optional LLM polish (never alters triage_level, ctcae_grade, or safety disclaimer)
        if self.model_router.is_llm_configured():
            prompt = (
                "Generate two short safe clinical blocks separated strictly by 'DOCTOR:'\n"
                f"Zone: {mesh_label} | Severity: {payload.severity}/10 | Sensation: {payload.sensation} | Duration: {payload.duration}\n"
                f"Baseline Patient Guidance: {pat_sum}\n"
                f"Baseline Clinician Note: {doc_note}\n"
                "Rules: NEVER state a definitive diagnosis. Keep 'PATIENT:' empathetic (2 sentences) and 'DOCTOR:' concise anatomical localization + differential considerations (2 sentences)."
            )
            try:
                reply = await self.model_router.complete([{"role": "user", "content": prompt}], tools=None)
                p_clean, d_clean = self.parse_dual_llm_reply(reply.content)
                if p_clean:
                    pat_sum = p_clean[:1400]
                if d_clean:
                    doc_note = f"{d_clean[:1300]} [Localization support only — not an independent diagnosis.]"
            except Exception:
                # Fall back to deterministic dual clinical/patient notes on rate limit or timeout
                pass

        clean_coords = {
            "x": round(float(payload.coordinates.get("x", 0.0)), 4),
            "y": round(float(payload.coordinates.get("y", 0.0)), 4),
            "z": round(float(payload.coordinates.get("z", 0.0)), 4),
        }
        pin = PainPin(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            created_by_id=current_user.id,
            mesh_zone=zone,
            mesh_label=mesh_label,
            coordinates=clean_coords,
            severity=payload.severity,
            sensation=payload.sensation,
            duration=payload.duration,
            notes=payload.notes.strip() if payload.notes else None,
            cycle_number=cyc_num,
            cycle_day=cyc_day,
            ctcae_grade=ctcae_grade,
            triage_level=triage_lvl,
            red_flag_reason=red_reason,
            patient_summary=pat_sum,
            clinician_clinical_note=doc_note,
            created_at=utc_now(),
        )
        await pin.insert()

        if triage_lvl == "red" or ctcae_grade >= 3:
            from backend.app.services.medical.clinician_service import ClinicianService

            await ClinicianService.revoke_cleared_cycles(circle.id)

        if triage_lvl in ("red", "amber"):
            patient = await self.user_repo.get_by_id(circle.patient_id)
            patient_name = patient.display_name if patient else "Patient"
            alert = TriageAlert(
                care_circle_id=circle.id,
                patient_id=circle.patient_id,
                triggered_by_id=current_user.id,
                source_type="symptom",
                source_id=pin.id,
                severity=triage_lvl,
                title=f"{triage_lvl.upper()} 3D Body-Pin Alert · {mesh_label}",
                details=red_reason or doc_note[:300],
                snapshot={"mesh_zone": zone, "severity": payload.severity, "sensation": payload.sensation, "coordinates": clean_coords},
                created_at=utc_now(),
            )
            await alert.insert()
            alert_out = await self.triage_service._to_alert_out(alert, patient_name)
            cg_ids = circle.caregiver_ids if circle.consent_settings.caregiver_symptoms else []
            recipients = [str(uid) for uid in {circle.patient_id, *cg_ids, *circle.clinician_ids}]
            await ws_manager.broadcast_to_users(recipients, WSEventType.TRIAGE_ALERT, alert_out.model_dump(mode="json"))

        cg_ids = circle.caregiver_ids if circle.consent_settings.caregiver_symptoms else []
        await ws_manager.broadcast_to_users(
            [str(uid) for uid in {circle.patient_id, *cg_ids, *circle.clinician_ids}],
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "pain_pin", "pin_id": str(pin.id)},
        )
        return self.to_out(pin)

    async def list_pins(
        self,
        current_user: User,
        circle_id: str,
        *,
        cycle_number: Optional[int] = None,
        ip_address: Optional[str] = None,
    ) -> list[PainPinOut]:
        circle = await self.circle_service.require_access(
            current_user, circle_id, scope="symptoms", audit_action="list_pain_pins", ip_address=ip_address
        )
        query: dict = {"care_circle_id": circle.id}
        if cycle_number is not None:
            query["cycle_number"] = cycle_number
        rows = await PainPin.find(query).sort("-created_at").limit(80).to_list()
        return [self.to_out(r) for r in rows]

    async def request_pin_removal(
        self,
        current_user: User,
        pin_id: str,
        *,
        reason: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> PainPinOut:
        oid = parse_object_id(pin_id, "pin_id")
        pin = await PainPin.get(oid)
        if pin is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pain pin not found")
        circle = await self.circle_service.require_access(
            current_user, str(pin.care_circle_id), scope="symptoms", audit_action="view_pin_for_removal_request", ip_address=ip_address
        )
        if current_user.id not in (circle.patient_id, pin.created_by_id) and current_user.id not in circle.clinician_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted to request removal of this pin")
        clean_reason = (reason or "").strip()[:500] or None
        pin.removal_requested_at = utc_now()
        pin.removal_requested_by_id = current_user.id
        pin.removal_request_reason = clean_reason
        await pin.save()
        from backend.app.services.medical.audit_service import AuditService

        await AuditService().record(
            actor_id=current_user.id,
            patient_id=circle.patient_id,
            care_circle_id=circle.id,
            action="request_pain_pin_removal",
            resource_type="pain_pin",
            resource_id=str(pin.id),
            reason=clean_reason,
            ip_address=ip_address,
        )
        await ws_manager.broadcast_to_users(
            [str(uid) for uid in circle.clinician_ids],
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "pain_pin_removal_requested", "pin_id": str(pin.id)},
        )
        return self.to_out(pin)

    async def delete_pin(
        self, current_user: User, pin_id: str, *, ip_address: Optional[str] = None
    ) -> dict[str, str]:
        oid = parse_object_id(pin_id, "pin_id")
        pin = await PainPin.get(oid)
        if pin is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pain pin not found")
        circle = await self.circle_service.require_access(
            current_user, str(pin.care_circle_id), scope="symptoms", audit_action="delete_pain_pin", ip_address=ip_address
        )
        if current_user.id not in (circle.patient_id, pin.created_by_id) and current_user.id not in circle.clinician_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted to remove this pin")
        linked_alert = await TriageAlert.find_one(
            {"care_circle_id": pin.care_circle_id, "source_id": pin.id}
        )
        if linked_alert is not None and current_user.role != "clinician":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This pain pin is linked to a safety alert and cannot be deleted. Use Request Removal to ask your clinician to review it.",
            )
        await pin.delete()
        return {"status": "deleted"}
