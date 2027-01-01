"""Hospital Operations service (Phase 1): e-Prescriptions, OPD/Infusion Queue, and Lab Sample Tracking."""

import hashlib
import html
import secrets
from typing import Optional

from fastapi import HTTPException, status

from backend.app.models.medical.appointment import CareAppointment
from backend.app.models.medical.care_circle import CareCircle
from backend.app.models.medical.clinical_note import ClinicalOrder
from backend.app.models.medical.hospital_ops import (
    BillingLedgerItem,
    DischargeSummary,
    EPrescription,
    InsurancePreAuth,
    RxMedicationItem,
    TumorBoardConsensus,
)
from backend.app.models.medical.medical_report import MedicalReport
from backend.app.models.medical.medication import Medication
from backend.app.models.medical.symptom_log import SymptomLog
from backend.app.models.medical.treatment_cycle import TreatmentCycle
from backend.app.models.medical.triage_alert import TriageAlert
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.clinician import ClinicalOrderOut
from backend.app.schemas.hospital_ops import (
    AdminQueueItemOut,
    BillingItemCreateRequest,
    BillingItemPatchRequest,
    BillingLedgerItemOut,
    BillingSummaryOut,
    CircleBillingOverviewOut,
    DigitalTwinOut,
    DischargeSummaryCreateRequest,
    DischargeSummaryOut,
    EPrescriptionCreateRequest,
    EPrescriptionOut,
    InsurancePreAuthOut,
    LabSampleBookingRequest,
    LiveQueueBoardOut,
    PreAuthCreateRequest,
    PreAuthPatchRequest,
    QueueUpdateRequest,
    RescheduleRequest,
    RxMedicationItemSchema,
    RxRefillDecisionRequest,
    RxRefillRequest,
    TreatmentTimelineEventOut,
    TumorBoardCreateRequest,
    TumorBoardOut,
)
from backend.app.schemas.medical import AppointmentOut
from backend.app.schemas.message import SendMessageRequest
from backend.app.services.medical.activity_service import ActivityService
from backend.app.services.medical.appointment_service import AppointmentService
from backend.app.services.medical.audit_service import AuditService
from backend.app.services.medical.care_circle_service import CareCircleService
from backend.app.services.medical.clinician_service import ClinicianService
from backend.app.services.medical.medication_service import MedicationService
from backend.app.utils import ensure_utc, parse_object_id, utc_now
from backend.app.websocket.events import WSEventType
from backend.app.websocket.manager import ws_manager

ALLERGY_CLASS_SYNONYMS: dict[str, tuple[str, ...]] = {
    "sulfa": ("sulfamethoxazole", "bactrim", "cotrimoxazole", "sulfa", "dapsone"),
    "penicillin": ("penicillin", "amoxicillin", "ampicillin", "piperacillin", "augmentin"),
    "nsaid": ("ibuprofen", "naproxen", "diclofenac", "ketorolac", "aspirin", "nsaid"),
    "platinum": ("cisplatin", "carboplatin", "oxaliplatin", "platinum"),
    "taxane": ("paclitaxel", "docetaxel", "taxane"),
    "iodine": ("iodine", "contrast"),
}


def _build_rx_barcode_svg(code_text: str) -> str:
    """Render a deterministic Code128-style vector SVG barcode with quiet zones."""
    clean = (code_text or "RX-0000").strip()
    digest = hashlib.sha256(clean.encode("utf-8")).digest()
    bars: list[tuple[int, int]] = []
    x = 6
    # Start guard
    bars.append((x, 2))
    x += 4
    bars.append((x, 1))
    x += 3
    for i, ch in enumerate(clean[:22]):
        val = ord(ch) ^ digest[i % len(digest)]
        for bit in range(4):
            w = 3 if ((val >> (bit * 2)) & 1) else 1
            bars.append((x, w))
            gap = 2 if ((val >> (bit * 2 + 1)) & 1) else 1
            x += w + gap
    # Stop guard
    bars.append((x, 2))
    x += 3
    bars.append((x, 2))
    total_w = x + 6
    rects = "".join(f'<rect x="{bx}" y="4" width="{bw}" height="32" fill="#0f172a"/>' for bx, bw in bars)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w} 52" width="190" height="52" '
        f'role="img" aria-label="Pharmacy barcode {html.escape(clean)}">'
        f'<rect width="{total_w}" height="52" fill="#ffffff"/>{rects}'
        f'<text x="{total_w / 2:.1f}" y="48" text-anchor="middle" font-family="monospace" font-size="9" fill="#334155">{html.escape(clean)}</text>'
        f"</svg>"
    )


def _build_rx_qr_svg(payload_text: str) -> str:
    """Render a deterministic 21x21 QR-style verification SVG with standard finder squares."""
    size = 21
    grid = [[False] * size for _ in range(size)]

    def _finder(r0: int, c0: int) -> None:
        for dr in range(7):
            for dc in range(7):
                border = dr in (0, 6) or dc in (0, 6)
                center = 2 <= dr <= 4 and 2 <= dc <= 4
                grid[r0 + dr][c0 + dc] = border or center

    _finder(0, 0)
    _finder(0, size - 7)
    _finder(size - 7, 0)
    for k in range(8, size - 8):
        grid[6][k] = (k % 2 == 0)
        grid[k][6] = (k % 2 == 0)

    digest = hashlib.sha256((payload_text or "ONCOCIRCLE-RX").encode("utf-8")).digest()
    raw_bytes = digest + hashlib.sha256(digest).digest()
    bit_idx = 0
    for r in range(size):
        for c in range(size):
            in_tl = r < 8 and c < 8
            in_tr = r < 8 and c >= size - 8
            in_bl = r >= size - 8 and c < 8
            if in_tl or in_tr or in_bl or r == 6 or c == 6:
                continue
            byte_val = raw_bytes[(bit_idx // 8) % len(raw_bytes)]
            grid[r][c] = bool((byte_val >> (bit_idx % 8)) & 1)
            bit_idx += 1

    cell = 3
    pad = 6
    total = size * cell + pad * 2
    rects = "".join(
        f'<rect x="{pad + c * cell}" y="{pad + r * cell}" width="{cell}" height="{cell}" fill="#0f172a"/>'
        for r in range(size)
        for c in range(size)
        if grid[r][c]
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" width="78" height="78" '
        f'role="img" aria-label="Pharmacy verification QR">{rects}</svg>'
    )


def _frequency_to_schedule(freq_code: str) -> list[str]:
    clean = (freq_code or "").strip().lower()
    mapping = {
        "1-0-1": ["08:00", "20:00"],
        "1-1-1": ["08:00", "14:00", "20:00"],
        "1-0-0": ["08:00"],
        "0-0-1": ["21:00"],
        "0-1-0": ["14:00"],
        "1-1-1-1": ["07:00", "12:00", "17:00", "22:00"],
    }
    if clean in mapping:
        return mapping[clean]
    if "twice" in clean or "bd" in clean:
        return ["08:00", "20:00"]
    if "thrice" in clean or "tds" in clean:
        return ["08:00", "14:00", "20:00"]
    return ["09:00"]


def _detect_drug_allergy_conflict(drug_name: str, allergies: list[str]) -> Optional[str]:
    low_drug = (drug_name or "").strip().lower()
    if not low_drug or not allergies:
        return None
    for raw_allergy in allergies:
        low_allergy = (raw_allergy or "").strip().lower()
        if not low_allergy:
            continue
        if low_allergy in low_drug or low_drug in low_allergy:
            return f"Matches documented allergy: {raw_allergy}"
        for group_key, members in ALLERGY_CLASS_SYNONYMS.items():
            if any(k in low_allergy for k in (group_key, *members)) and any(k in low_drug for k in members):
                return f"Cross-reactivity alert ({group_key} class) with documented allergy: {raw_allergy}"
    return None


class HospitalOpsService:
    """Manages hospital workflows: e-Prescriptions, refills, OPD/infusion queue tokens, and lab sample pipelines."""

    def __init__(self) -> None:
        self.user_repo = UserRepository()
        self.circle_service = CareCircleService()
        self.audit = AuditService()
        self.appt_service = AppointmentService()

    @staticmethod
    def _to_rx_out(rx: EPrescription, patient_name: Optional[str] = None) -> EPrescriptionOut:
        return EPrescriptionOut(
            id=str(rx.id),
            rx_number=rx.rx_number,
            care_circle_id=str(rx.care_circle_id),
            patient_id=str(rx.patient_id),
            patient_name=patient_name,
            prescribed_by_id=str(rx.prescribed_by_id),
            doctor_name=rx.doctor_name,
            doctor_specialty=rx.doctor_specialty,
            doctor_reg_no=rx.doctor_reg_no,
            diagnosis_snapshot=rx.diagnosis_snapshot,
            items=[RxMedicationItemSchema(**item.model_dump()) for item in rx.items],
            allergy_warnings=list(rx.allergy_warnings or []),
            notes=rx.notes,
            status=rx.status,
            refill_status=rx.refill_status,
            refill_requested_at=ensure_utc(rx.refill_requested_at),
            refill_note=rx.refill_note,
            refill_updated_at=ensure_utc(rx.refill_updated_at),
            issued_at=ensure_utc(rx.issued_at) or utc_now(),
        )

    async def create_prescription(
        self,
        clinician: User,
        circle_id: str,
        payload: EPrescriptionCreateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> EPrescriptionOut:
        if clinician.role != "clinician":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only assigned clinicians can issue e-Prescriptions")
        circle = await self.circle_service.require_access(
            clinician, circle_id, scope="meds", audit_action="issue_eprescription", ip_address=ip_address
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        now = utc_now()

        items: list[RxMedicationItem] = []
        warnings: list[str] = []
        for raw_item in payload.items:
            conflict = _detect_drug_allergy_conflict(raw_item.drug_name, circle.allergies or [])
            if conflict:
                warnings.append(f"{raw_item.drug_name}: {conflict}")
            items.append(
                RxMedicationItem(
                    drug_name=raw_item.drug_name.strip(),
                    strength=raw_item.strength.strip(),
                    frequency_code=raw_item.frequency_code.strip() or "1-0-1",
                    timing=raw_item.timing.strip() or "After Food",
                    duration_days=raw_item.duration_days,
                    instructions=raw_item.instructions.strip() if raw_item.instructions else None,
                    allergy_conflict=conflict,
                )
            )

        verified_reg = (getattr(clinician, "medical_reg_number", None) or "").strip()
        verified_at = getattr(clinician, "medical_reg_verified_at", None)
        if not verified_reg or verified_at is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Clinician medical registration number must be verified by a hospital administrator before issuing e-Prescriptions.",
            )
        if payload.doctor_reg_no and payload.doctor_reg_no.strip().upper() != verified_reg.upper():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provided registration number does not match the clinician's admin-verified registration number.",
            )

        rx_number = f"RX-{now.strftime('%Y%m%d')}-{secrets.token_hex(2).upper()}"
        diag = f"{circle.cancer_type or 'Oncology Care'}{f' ({circle.stage})' if circle.stage else ''}"
        rx = EPrescription(
            rx_number=rx_number,
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            prescribed_by_id=clinician.id,
            doctor_name=clinician.display_name,
            doctor_specialty=clinician.specialty or "Medical Oncology",
            doctor_reg_no=verified_reg,
            diagnosis_snapshot=diag,
            items=items,
            allergy_warnings=warnings,
            notes=payload.notes.strip() if payload.notes else None,
            status="active",
            refill_status="none",
            issued_at=now,
        )
        await rx.insert()

        if payload.sync_to_meds:
            for item in items:
                med_label = f"{item.drug_name} {item.strength}".strip()
                med = Medication(
                    care_circle_id=circle.id,
                    patient_id=circle.patient_id,
                    created_by_id=clinician.id,
                    name=med_label[:120],
                    dosage=f"{item.frequency_code} ({item.timing})"[:80],
                    schedule_times=_frequency_to_schedule(item.frequency_code),
                    instructions=item.instructions or f"For {item.duration_days} days ({rx_number})",
                    is_critical="chemo" in med_label.lower() or "ondansetron" in med_label.lower(),
                    active=True,
                    created_at=now,
                    updated_at=now,
                )
                await med.insert()

        if payload.notify_clinical_room and circle.clinical_conversation_id:
            from backend.app.services.message_service import MessageService

            drug_summary = ", ".join(f"{i.drug_name} {i.strength} ({i.frequency_code})".strip() for i in items[:4])
            doc_lbl = clinician.display_name if clinician.display_name.lower().startswith("dr.") else f"Dr. {clinician.display_name}"
            msg = f"[e-Prescription {rx_number}] {doc_lbl}: {drug_summary}"
            await MessageService().send_message(
                str(circle.clinical_conversation_id),
                clinician,
                SendMessageRequest(content=msg),
                override_message_type="system",
                skip_red_flag_scan=True,
            )

        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.RX_UPDATED,
            {"care_circle_id": str(circle.id), "rx_id": str(rx.id), "rx_number": rx.rx_number},
        )
        return self._to_rx_out(rx, patient.display_name if patient else None)

    async def list_prescriptions(
        self, user: User, circle_id: str, *, ip_address: Optional[str] = None
    ) -> list[EPrescriptionOut]:
        scope = "hospital_ops" if user.role == "hospital_admin" else "meds"
        circle = await self.circle_service.require_access(
            user, circle_id, scope=scope, audit_action="list_eprescriptions", ip_address=ip_address
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        rows = (
            await EPrescription.find(EPrescription.care_circle_id == circle.id)
            .sort("-issued_at")
            .to_list()
        )
        pname = patient.display_name if patient else None
        return [self._to_rx_out(r, pname) for r in rows]

    async def list_all_refill_requests(self, user: User) -> list[EPrescriptionOut]:
        if user.role not in ("hospital_admin", "clinician"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Staff role required")
        if user.role == "clinician":
            circles = await CareCircle.find(CareCircle.clinician_ids == user.id).to_list()
        else:
            circles = await CareCircle.find(CareCircle.assigned_admin_ids == user.id).to_list()
        allowed_cids = [c.id for c in circles]
        if not allowed_cids:
            return []
        rows = (
            await EPrescription.find(
                {"refill_status": {"$ne": "none"}, "care_circle_id": {"$in": allowed_cids}}
            )
            .sort("-refill_requested_at")
            .to_list()
        )
        patient_ids = list({r.patient_id for r in rows})
        users = await self.user_repo.get_by_ids(patient_ids)
        umap = {u.id: u.display_name for u in users}
        return [self._to_rx_out(r, umap.get(r.patient_id)) for r in rows]

    async def request_refill(
        self, user: User, rx_id: str, payload: RxRefillRequest, *, ip_address: Optional[str] = None
    ) -> EPrescriptionOut:
        rx = await EPrescription.get(parse_object_id(rx_id, "rx_id"))
        if rx is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prescription not found")
        circle = await self.circle_service.require_access(
            user, str(rx.care_circle_id), scope="meds", audit_action="request_rx_refill", ip_address=ip_address
        )
        rx.refill_status = "requested"
        rx.refill_requested_at = utc_now()
        rx.refill_note = payload.note.strip() if payload.note else "Patient requested refill"
        await rx.save()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.RX_UPDATED,
            {"care_circle_id": str(circle.id), "rx_id": str(rx.id), "refill_status": rx.refill_status},
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        return self._to_rx_out(rx, patient.display_name if patient else None)

    async def decide_refill(
        self, user: User, rx_id: str, payload: RxRefillDecisionRequest, *, ip_address: Optional[str] = None
    ) -> EPrescriptionOut:
        if user.role not in ("clinician", "hospital_admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only clinician or hospital admin can fulfill refills")
        rx = await EPrescription.get(parse_object_id(rx_id, "rx_id"))
        if rx is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prescription not found")
        scope = "hospital_ops" if user.role == "hospital_admin" else "meds"
        circle = await self.circle_service.require_access(
            user, str(rx.care_circle_id), scope=scope, audit_action="decide_rx_refill", ip_address=ip_address
        )
        rx.refill_status = payload.refill_status
        if payload.note is not None:
            rx.refill_note = payload.note.strip() or rx.refill_note
        rx.refill_updated_at = utc_now()
        await rx.save()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.RX_UPDATED,
            {"care_circle_id": str(circle.id), "rx_id": str(rx.id), "refill_status": rx.refill_status},
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        return self._to_rx_out(rx, patient.display_name if patient else None)

    async def render_printable_rx(
        self, user: User, rx_id: str, *, ip_address: Optional[str] = None
    ) -> str:
        rx = await EPrescription.get(parse_object_id(rx_id, "rx_id"))
        if rx is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prescription not found")
        scope = "hospital_ops" if user.role == "hospital_admin" else "meds"
        circle = await self.circle_service.require_access(
            user, str(rx.care_circle_id), scope=scope, audit_action="print_eprescription", ip_address=ip_address
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        e = html.escape
        rows_html = "".join(
            f"<tr>"
            f"<td><strong>{e(it.drug_name)}</strong>"
            f"{f'<div class=\"warn\">⚠ {e(it.allergy_conflict)}</div>' if it.allergy_conflict else ''}</td>"
            f"<td>{e(it.strength or '-')}</td>"
            f"<td><code>{e(it.frequency_code)}</code></td>"
            f"<td>{e(it.timing)}</td>"
            f"<td>{it.duration_days} days</td>"
            f"<td>{e(it.instructions or '-')}</td>"
            f"</tr>"
            for it in rx.items
        )
        allergies_str = ", ".join(circle.allergies or []) or "No Known Allergies"
        warn_box = (
            f"<div class='alert'><strong>Allergy Safety Notices:</strong> {'; '.join(e(w) for w in rx.allergy_warnings)}</div>"
            if rx.allergy_warnings
            else ""
        )
        from backend.app.config import get_settings

        facility_reg = get_settings().facility_reg_number.strip()
        facility_reg_html = (
            f"Facility Reg: <strong>{e(facility_reg)}</strong>"
            if facility_reg
            else "Facility Reg: <em>Not configured</em>"
        )
        reg_display = (rx.doctor_reg_no or "").strip() or "Unverified"
        qr_svg = _build_rx_qr_svg(
            f"ONCOCIRCLE|RX:{rx.rx_number}|REG:{reg_display}|ITEMS:{len(rx.items)}"
        )
        barcode_svg = _build_rx_barcode_svg(rx.rx_number)
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>e-Prescription {e(rx.rx_number)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 28px; color: #0f172a; line-height: 1.45; }}
  .hdr {{ display:flex; justify-content:space-between; border-bottom:2px solid #0d9488; padding-bottom:12px; margin-bottom:16px; gap:12px; }}
  .brand {{ font-size:20px; font-weight:800; color:#0f766e; }}
  .meta {{ font-size:13px; color:#475569; }}
  .grid {{ display:grid; grid-template-columns:1fr 1fr; gap:10px; background:#f8fafc; padding:12px; border-radius:8px; margin-bottom:14px; font-size:13px; }}
  .alert {{ background:#fef2f2; border:1px solid #fecaca; color:#991b1b; padding:10px; border-radius:8px; margin-bottom:12px; font-size:13px; }}
  .warn {{ color:#b91c1c; font-size:11px; margin-top:2px; }}
  table {{ width:100%; border-collapse:collapse; margin-top:8px; font-size:13px; }}
  th, td {{ border:1px solid #cbd5e1; padding:8px; text-align:left; vertical-align:top; }}
  th {{ background:#f1f5f9; }}
  .rx-verify-strip {{ display:flex; justify-content:space-between; align-items:center; gap:14px; margin-top:18px; padding:12px 14px; border:1px solid #cbd5e1; border-radius:10px; background:#f8fafc; flex-wrap:wrap; }}
  .ftr {{ margin-top:16px; font-size:12px; color:#64748b; border-top:1px solid #e2e8f0; padding-top:10px; }}
  @media print {{ .no-print {{ display:none; }} }}
</style>
</head>
<body>
  <div class="no-print" style="margin-bottom:12px;"><button onclick="window.print()">Print / Save PDF</button></div>
  <div class="hdr">
    <div><div class="brand">OncoCircle AI Hospital Portal · e-Prescription</div><div class="meta">{facility_reg_html} · Rx No: <strong>{e(rx.rx_number)}</strong> · Issued: {e(rx.issued_at.strftime('%Y-%m-%d %H:%M UTC'))}</div></div>
    <div style="text-align:right;font-size:13px;"><strong>{e(rx.doctor_name if rx.doctor_name.lower().startswith('dr.') else f'Dr. {rx.doctor_name}')}</strong><br/>{e(rx.doctor_specialty or 'Oncology')}<br/>Reg No (Admin-Verified): <strong>{e(reg_display)}</strong></div>
  </div>
  <div class="grid">
    <div><strong>Patient:</strong> {e(patient.display_name if patient else 'Patient')}<br/><strong>Diagnosis:</strong> {e(rx.diagnosis_snapshot or '-')}</div>
    <div><strong>Allergies:</strong> {e(allergies_str)}<br/><strong>Refill Status:</strong> {e(rx.refill_status.upper())}</div>
  </div>
  {warn_box}
  <table>
    <thead><tr><th>Medication</th><th>Strength</th><th>Frequency</th><th>Timing</th><th>Duration</th><th>Instructions</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table>
  {f'<p style="margin-top:12px;font-size:13px;"><strong>Clinical Notes:</strong> {e(rx.notes)}</p>' if rx.notes else ''}
  <div class="rx-verify-strip">
    <div style="display:flex;align-items:center;gap:12px;">
      {qr_svg}
      <div style="font-size:12px;color:#334155;"><strong>Pharmacy Verification QR</strong><br/>Scan to validate Rx No <code>{e(rx.rx_number)}</code><br/>Prescriber Reg: <code>{e(reg_display)}</code></div>
    </div>
    <div style="text-align:right;">{barcode_svg}</div>
  </div>
  <div class="ftr">Informational digital e-Prescription copy. Verify dosing, renal adjustments, and dispensing with your oncology pharmacy team.</div>
</body>
</html>"""

    async def request_reschedule(
        self, user: User, appointment_id: str, payload: RescheduleRequest
    ) -> AppointmentOut:
        oid = parse_object_id(appointment_id, "appointment_id")
        appt = await CareAppointment.get(oid)
        if appt is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")
        circle = await self.circle_service.require_access(user, str(appt.care_circle_id), scope="general")
        appt.requested_slot_at = ensure_utc(payload.requested_slot_at)
        appt.reschedule_reason = payload.reason.strip() if payload.reason else None
        appt.status = "rescheduled"
        await appt.save()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.QUEUE_UPDATED,
            {"care_circle_id": str(circle.id), "appointment_id": str(appt.id), "status": appt.status},
        )
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CALENDAR_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "reschedule", "appointment_id": str(appt.id)},
        )
        return self.appt_service._to_out(appt)

    async def update_queue(
        self, user: User, appointment_id: str, payload: QueueUpdateRequest
    ) -> AppointmentOut:
        if user.role not in ("hospital_admin", "clinician"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hospital Admin or Clinician required to manage clinic queue")
        oid = parse_object_id(appointment_id, "appointment_id")
        appt = await CareAppointment.get(oid)
        if appt is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")
        circle = await self.circle_service.require_access(user, str(appt.care_circle_id), scope="hospital_ops")

        if payload.status is not None:
            appt.status = payload.status
        if payload.scheduled_at is not None:
            appt.scheduled_at = ensure_utc(payload.scheduled_at) or appt.scheduled_at
            if payload.status is None:
                appt.status = "scheduled"
        if payload.queue_stage is not None:
            appt.queue_stage = payload.queue_stage
            if payload.queue_stage == "completed" and payload.status is None:
                appt.status = "completed"
        if payload.queue_token is not None:
            appt.queue_token = payload.queue_token.strip() or None
        elif appt.queue_stage != "none" and not appt.queue_token:
            from backend.app.database.redis_store import redis_store

            prefix = "INF" if appt.appointment_type == "chemo_infusion" else ("LAB" if appt.appointment_type == "lab_draw" else "OPD")
            existing_tokens = await CareAppointment.find(CareAppointment.queue_token != None).count()  # noqa: E711
            seq_key = f"oncocircle:opd_seq:{utc_now().strftime('%Y%m%d')}:{prefix}"
            seq_num = await redis_store.next_sequence(seq_key, seed=existing_tokens)
            appt.queue_token = f"{prefix}-{seq_num:02d}"
        if payload.chair_or_room is not None:
            appt.chair_or_room = payload.chair_or_room.strip() or None
        if payload.estimated_wait_min is not None:
            appt.estimated_wait_min = payload.estimated_wait_min
        if payload.prep_notes is not None:
            appt.prep_notes = payload.prep_notes.strip() or None

        await appt.save()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.QUEUE_UPDATED,
            {
                "care_circle_id": str(circle.id),
                "appointment_id": str(appt.id),
                "queue_token": appt.queue_token,
                "queue_stage": appt.queue_stage,
                "estimated_wait_min": appt.estimated_wait_min,
            },
        )
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CALENDAR_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "queue_updated", "appointment_id": str(appt.id)},
        )
        return self.appt_service._to_out(appt)

    async def list_hospital_queue(self, user: User) -> list[AdminQueueItemOut]:
        if user.role not in ("hospital_admin", "clinician"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Staff role required")
        if user.role == "clinician":
            circles = await CareCircle.find(CareCircle.clinician_ids == user.id).to_list()
        else:
            circles = await CareCircle.find(CareCircle.assigned_admin_ids == user.id).to_list()
        cids = [c.id for c in circles]
        appts = await CareAppointment.find({"care_circle_id": {"$in": cids}}).sort("+scheduled_at").to_list() if cids else []
        pids = list({a.patient_id for a in appts})
        users = await self.user_repo.get_by_ids(pids)
        umap = {u.id: u.display_name for u in users}
        return [
            AdminQueueItemOut(
                appointment_id=str(a.id),
                care_circle_id=str(a.care_circle_id),
                patient_id=str(a.patient_id),
                patient_name=umap[a.patient_id],
                title=a.title,
                appointment_type=a.appointment_type,
                scheduled_at=ensure_utc(a.scheduled_at) or utc_now(),
                requested_slot_at=ensure_utc(getattr(a, "requested_slot_at", None)),
                reschedule_reason=getattr(a, "reschedule_reason", None),
                status=a.status,
                queue_token=getattr(a, "queue_token", None),
                queue_stage=getattr(a, "queue_stage", "none") or "none",
                chair_or_room=getattr(a, "chair_or_room", None),
                estimated_wait_min=getattr(a, "estimated_wait_min", None),
            )
            for a in appts
            if a.patient_id in umap
        ]

    async def get_live_queue_board(self, user: User) -> LiveQueueBoardOut:
        """Return anonymized live OPD/Chemo Chair serving token board (zero patient PHI)."""
        serving = (
            await CareAppointment.find(
                {"queue_stage": {"$in": ["in_chair", "with_doctor"]}, "status": {"$nin": ["completed", "cancelled"]}}
            )
            .sort("+scheduled_at")
            .to_list()
        )
        waiting = (
            await CareAppointment.find(
                {"queue_stage": {"$in": ["checked_in", "vitals_done"]}, "status": {"$nin": ["completed", "cancelled"]}}
            )
            .sort("+scheduled_at")
            .to_list()
        )
        cur = serving[0] if serving else None
        return LiveQueueBoardOut(
            currently_serving_token=getattr(cur, "queue_token", None) if cur else None,
            currently_serving_stage=getattr(cur, "queue_stage", None) if cur else None,
            currently_serving_room=getattr(cur, "chair_or_room", None) if cur else None,
            active_waiting_count=len(waiting),
            waiting_tokens=[w.queue_token for w in waiting if getattr(w, "queue_token", None)],
        )

    async def call_next_token(self, user: User, appointment_type: Optional[str] = None) -> LiveQueueBoardOut:
        """Advance live clinic queue: complete active serving slot and call next waiting token."""
        if user.role not in ("hospital_admin", "clinician"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hospital Admin or Clinician required")
        from backend.app.database.redis_store import redis_store

        if user.role == "clinician":
            circles = await CareCircle.find(CareCircle.clinician_ids == user.id).to_list()
        else:
            circles = await CareCircle.find(CareCircle.assigned_admin_ids == user.id).to_list()
        allowed_cids = [c.id for c in circles]
        query_filter: dict = {
            "status": {"$nin": ["completed", "cancelled"]},
            "care_circle_id": {"$in": allowed_cids},
        }
        if appointment_type and appointment_type != "all":
            query_filter["appointment_type"] = appointment_type

        appts = await CareAppointment.find(query_filter).sort("+scheduled_at").to_list() if allowed_cids else []
        touched_circles: set = set()

        # 1. Complete currently serving appointment(s)
        for a in appts:
            if getattr(a, "queue_stage", "none") in ("in_chair", "with_doctor"):
                a.queue_stage = "completed"
                a.status = "completed"
                a.estimated_wait_min = 0
                await a.save()
                touched_circles.add(a.care_circle_id)

        # 2. Find next waiting token (prioritize checked_in / vitals_done, else earliest scheduled)
        waiting = [a for a in appts if getattr(a, "queue_stage", "none") in ("checked_in", "vitals_done")]
        if not waiting:
            waiting = [a for a in appts if getattr(a, "queue_stage", "none") == "none" and a.status in ("scheduled", "rescheduled")]

        if waiting:
            nxt = waiting[0]
            if not nxt.queue_token:
                prefix = "INF" if nxt.appointment_type == "chemo_infusion" else ("LAB" if nxt.appointment_type == "lab_draw" else "OPD")
                existing_tokens = await CareAppointment.find(CareAppointment.queue_token != None).count()  # noqa: E711
                seq_key = f"oncocircle:opd_seq:{utc_now().strftime('%Y%m%d')}:{prefix}"
                seq_num = await redis_store.next_sequence(seq_key, seed=existing_tokens)
                nxt.queue_token = f"{prefix}-{seq_num:02d}"
            nxt.queue_stage = "in_chair" if nxt.appointment_type == "chemo_infusion" else "with_doctor"
            nxt.status = "scheduled"
            if not nxt.chair_or_room:
                nxt.chair_or_room = "Chemo Suite Bay 2" if nxt.appointment_type == "chemo_infusion" else "OPD Room 4"
            nxt.estimated_wait_min = 0
            await nxt.save()
            touched_circles.add(nxt.care_circle_id)

            for idx, rem in enumerate(waiting[1:], start=1):
                if getattr(rem, "queue_stage", "none") in ("checked_in", "vitals_done"):
                    rem.estimated_wait_min = idx * 15
                    await rem.save()
                    touched_circles.add(rem.care_circle_id)

        if touched_circles:
            circles = await CareCircle.find({"_id": {"$in": list(touched_circles)}}).to_list()
            recipients = list({str(uid) for c in circles for uid in (c.patient_id, *c.caregiver_ids, *c.clinician_ids)})
            if recipients:
                await ws_manager.broadcast_to_users(recipients, WSEventType.QUEUE_UPDATED, {"kind": "call_next"})
                await ws_manager.broadcast_to_users(recipients, WSEventType.CALENDAR_UPDATED, {"kind": "call_next"})

        return await self.get_live_queue_board(user)

    async def book_lab_sample(
        self,
        user: User,
        circle_id: str,
        payload: LabSampleBookingRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> ClinicalOrderOut:
        scope = "hospital_ops" if user.role == "hospital_admin" else "reports"
        circle = await self.circle_service.require_access(
            user, circle_id, scope=scope, audit_action="book_lab_sample", ip_address=ip_address
        )
        now = utc_now()
        stage = "scheduled" if payload.collection_slot_at else "ordered"
        order = ClinicalOrder(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            ordered_by_id=user.id,
            order_type="lab",
            title=payload.title.strip(),
            instructions=payload.instructions.strip() if payload.instructions else None,
            priority="routine",
            status="in_progress" if stage == "scheduled" else "ordered",
            sample_mode=payload.sample_mode,
            tracking_stage=stage,
            collection_slot_at=ensure_utc(payload.collection_slot_at),
            collection_address=payload.collection_address.strip() if payload.collection_address else None,
            created_at=now,
            updated_at=now,
        )
        await order.insert()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "lab_order", "order_id": str(order.id)},
        )
        return ClinicianService._to_order_out(order, user.display_name)

    async def list_lab_orders(
        self, user: User, circle_id: str
    ) -> list[ClinicalOrderOut]:
        scope = "hospital_ops" if user.role == "hospital_admin" else "reports"
        circle = await self.circle_service.require_access(user, circle_id, scope=scope)
        rows = (
            await ClinicalOrder.find(
                ClinicalOrder.care_circle_id == circle.id,
                ClinicalOrder.order_type == "lab",
            )
            .sort("-created_at")
            .to_list()
        )
        uids = list({r.ordered_by_id for r in rows})
        users = await self.user_repo.get_by_ids(uids)
        umap = {u.id: u.display_name for u in users}
        return [ClinicianService._to_order_out(r, umap.get(r.ordered_by_id, "Care Team")) for r in rows]

    @staticmethod
    def _to_billing_out(item: BillingLedgerItem) -> BillingLedgerItemOut:
        return BillingLedgerItemOut(
            id=str(item.id),
            care_circle_id=str(item.care_circle_id),
            patient_id=str(item.patient_id),
            item_type=item.item_type,
            title=item.title,
            category=item.category,
            amount=item.amount,
            paid_amount=item.paid_amount,
            currency=item.currency,
            payment_status=item.payment_status,
            receipt_number=item.receipt_number,
            notes=item.notes,
            created_at=ensure_utc(item.created_at) or utc_now(),
        )

    @staticmethod
    def _to_preauth_out(p: InsurancePreAuth) -> InsurancePreAuthOut:
        return InsurancePreAuthOut(
            id=str(p.id),
            care_circle_id=str(p.care_circle_id),
            patient_id=str(p.patient_id),
            insurer_name=p.insurer_name,
            policy_number=p.policy_number,
            tpa_name=p.tpa_name,
            scheme_name=p.scheme_name,
            requested_amount=p.requested_amount,
            approved_amount=p.approved_amount,
            status=p.status,
            reference_no=p.reference_no,
            remarks=p.remarks,
            updated_at=ensure_utc(p.updated_at) or utc_now(),
        )

    @staticmethod
    def _to_discharge_out(ds: DischargeSummary) -> DischargeSummaryOut:
        return DischargeSummaryOut(
            id=str(ds.id),
            care_circle_id=str(ds.care_circle_id),
            patient_id=str(ds.patient_id),
            admission_type=ds.admission_type,
            admitted_at=ensure_utc(ds.admitted_at) or utc_now(),
            discharged_at=ensure_utc(ds.discharged_at) or utc_now(),
            attending_doctor=ds.attending_doctor,
            final_diagnosis=ds.final_diagnosis,
            procedures_done=ds.procedures_done,
            hospital_course=ds.hospital_course,
            discharge_vitals=ds.discharge_vitals,
            home_care_instructions=ds.home_care_instructions,
            red_flag_warnings=ds.red_flag_warnings,
            next_review_at=ensure_utc(ds.next_review_at),
            created_at=ensure_utc(ds.created_at) or utc_now(),
        )

    async def get_billing_overview(self, user: User, circle_id: str) -> CircleBillingOverviewOut:
        scope = "hospital_ops" if user.role == "hospital_admin" else "general"
        circle = await self.circle_service.require_access(user, circle_id, scope=scope)
        items = (
            await BillingLedgerItem.find(BillingLedgerItem.care_circle_id == circle.id)
            .sort("-created_at")
            .to_list()
        )
        preauths = (
            await InsurancePreAuth.find(InsurancePreAuth.care_circle_id == circle.id)
            .sort("-updated_at")
            .to_list()
        )
        total_estimated = sum(i.amount for i in items if i.item_type == "estimate")
        total_billed = sum(i.amount for i in items if i.item_type == "invoice")
        deposits_total = sum(i.amount for i in items if i.item_type == "deposit")
        invoices_paid = sum(i.paid_amount for i in items if i.item_type == "invoice")
        receipts_total = sum(max(i.paid_amount, i.amount) for i in items if i.item_type == "receipt")
        total_paid = deposits_total + invoices_paid + receipts_total
        insurance_approved = sum(p.approved_amount for p in preauths if p.status in ("approved", "disbursed"))
        outstanding_due = max(0.0, total_billed - total_paid - insurance_approved)
        currency = items[0].currency if items else "INR"
        return CircleBillingOverviewOut(
            summary=BillingSummaryOut(
                total_estimated=round(total_estimated, 2),
                total_billed=round(total_billed, 2),
                total_paid=round(total_paid, 2),
                smart_card_balance=round(deposits_total, 2),
                insurance_approved=round(insurance_approved, 2),
                outstanding_due=round(outstanding_due, 2),
                currency=currency,
            ),
            items=[self._to_billing_out(i) for i in items],
            preauths=[self._to_preauth_out(p) for p in preauths],
        )

    async def add_billing_item(
        self, user: User, circle_id: str, payload: BillingItemCreateRequest, *, ip_address: Optional[str] = None
    ) -> BillingLedgerItemOut:
        if user.role != "hospital_admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hospital Admin role required to post billing records")
        circle = await self.circle_service.require_access(
            user, circle_id, scope="hospital_ops", audit_action="create_billing_item", ip_address=ip_address
        )
        now = utc_now()
        p_status = payload.payment_status or (
            "estimated"
            if payload.item_type == "estimate"
            else ("paid" if payload.item_type in ("deposit", "receipt") or payload.paid_amount >= payload.amount else "pending")
        )
        paid = payload.amount if payload.item_type in ("deposit", "receipt") and payload.paid_amount == 0 else payload.paid_amount
        rcpt = f"RCPT-{now.strftime('%Y%m%d')}-{secrets.token_hex(2).upper()}" if (payload.item_type in ("deposit", "receipt") or paid > 0) else None
        item = BillingLedgerItem(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            created_by_id=user.id,
            item_type=payload.item_type,
            title=payload.title.strip(),
            category=payload.category,
            amount=payload.amount,
            paid_amount=paid,
            currency=payload.currency.strip().upper() or "INR",
            payment_status=p_status,
            receipt_number=rcpt,
            notes=payload.notes.strip() if payload.notes else None,
            created_at=now,
        )
        await item.insert()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.BILLING_UPDATED,
            {"care_circle_id": str(circle.id), "item_id": str(item.id)},
        )
        return self._to_billing_out(item)

    async def patch_billing_item(
        self, user: User, item_id: str, payload: BillingItemPatchRequest
    ) -> BillingLedgerItemOut:
        if user.role != "hospital_admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hospital Admin role required")
        item = await BillingLedgerItem.get(parse_object_id(item_id, "item_id"))
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Billing item not found")
        circle = await self.circle_service.require_access(user, str(item.care_circle_id), scope="hospital_ops")
        if payload.paid_amount is not None:
            item.paid_amount = payload.paid_amount
            if item.paid_amount > 0 and not item.receipt_number:
                item.receipt_number = f"RCPT-{utc_now().strftime('%Y%m%d')}-{secrets.token_hex(2).upper()}"
        if payload.payment_status is not None:
            item.payment_status = payload.payment_status
        elif payload.paid_amount is not None:
            item.payment_status = "paid" if item.paid_amount >= item.amount else ("partial" if item.paid_amount > 0 else "pending")
        if payload.notes is not None:
            item.notes = payload.notes.strip() or None
        await item.save()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.BILLING_UPDATED,
            {"care_circle_id": str(circle.id), "item_id": str(item.id)},
        )
        return self._to_billing_out(item)

    async def create_preauth(
        self, user: User, circle_id: str, payload: PreAuthCreateRequest
    ) -> InsurancePreAuthOut:
        scope = "hospital_ops" if user.role == "hospital_admin" else "general"
        circle = await self.circle_service.require_access(user, circle_id, scope=scope)
        pa = InsurancePreAuth(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            updated_by_id=user.id,
            insurer_name=payload.insurer_name.strip(),
            policy_number=payload.policy_number.strip(),
            tpa_name=payload.tpa_name.strip() if payload.tpa_name else None,
            scheme_name=payload.scheme_name.strip() if payload.scheme_name else "Cashless TPA",
            requested_amount=payload.requested_amount,
            approved_amount=0.0,
            status="submitted",
            reference_no=payload.reference_no.strip() if payload.reference_no else None,
            remarks=payload.remarks.strip() if payload.remarks else None,
            updated_at=utc_now(),
        )
        await pa.insert()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.BILLING_UPDATED,
            {"care_circle_id": str(circle.id), "preauth_id": str(pa.id)},
        )
        return self._to_preauth_out(pa)

    async def patch_preauth(
        self, user: User, preauth_id: str, payload: PreAuthPatchRequest
    ) -> InsurancePreAuthOut:
        if user.role != "hospital_admin":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hospital Admin role required to update Pre-Auth status")
        pa = await InsurancePreAuth.get(parse_object_id(preauth_id, "preauth_id"))
        if pa is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pre-Auth record not found")
        circle = await self.circle_service.require_access(user, str(pa.care_circle_id), scope="hospital_ops")
        pa.status = payload.status
        if payload.approved_amount is not None:
            pa.approved_amount = payload.approved_amount
        if payload.reference_no is not None:
            pa.reference_no = payload.reference_no.strip() or None
        if payload.remarks is not None:
            pa.remarks = payload.remarks.strip() or None
        pa.updated_by_id = user.id
        pa.updated_at = utc_now()
        await pa.save()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.BILLING_UPDATED,
            {"care_circle_id": str(circle.id), "preauth_id": str(pa.id)},
        )
        return self._to_preauth_out(pa)

    async def create_discharge_summary(
        self,
        user: User,
        circle_id: str,
        payload: DischargeSummaryCreateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> DischargeSummaryOut:
        if user.role not in ("clinician", "hospital_admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Clinician or Hospital Admin required")
        scope = "hospital_ops" if user.role == "hospital_admin" else "reports"
        circle = await self.circle_service.require_access(
            user, circle_id, scope=scope, audit_action="create_discharge_summary", ip_address=ip_address
        )
        now = utc_now()
        ds = DischargeSummary(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            authored_by_id=user.id,
            admission_type=payload.admission_type,
            admitted_at=ensure_utc(payload.admitted_at) or now,
            discharged_at=ensure_utc(payload.discharged_at) or now,
            attending_doctor=(payload.attending_doctor or user.display_name).strip(),
            final_diagnosis=payload.final_diagnosis.strip(),
            procedures_done=payload.procedures_done.strip() if payload.procedures_done else None,
            hospital_course=payload.hospital_course.strip(),
            discharge_vitals=payload.discharge_vitals.strip() if payload.discharge_vitals else None,
            home_care_instructions=payload.home_care_instructions.strip(),
            red_flag_warnings=payload.red_flag_warnings.strip() if payload.red_flag_warnings else None,
            next_review_at=ensure_utc(payload.next_review_at),
            created_at=now,
        )
        await ds.insert()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "discharge", "discharge_id": str(ds.id)},
        )
        return self._to_discharge_out(ds)

    async def list_discharge_summaries(
        self, user: User, circle_id: str, *, ip_address: Optional[str] = None
    ) -> list[DischargeSummaryOut]:
        scope = "hospital_ops" if user.role == "hospital_admin" else "reports"
        circle = await self.circle_service.require_access(
            user, circle_id, scope=scope, audit_action="list_discharge_summaries", ip_address=ip_address
        )
        allow_cg_diag = not (
            user.id != circle.patient_id
            and user.id in circle.caregiver_ids
            and user.id not in circle.clinician_ids
            and not bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
        )
        rows = (
            await DischargeSummary.find(DischargeSummary.care_circle_id == circle.id)
            .sort("-discharged_at")
            .to_list()
        )
        if not allow_cg_diag:
            for row in rows:
                row.final_diagnosis = "Private (patient choice)"
        return [self._to_discharge_out(r) for r in rows]

    async def render_printable_discharge(
        self, user: User, summary_id: str, *, ip_address: Optional[str] = None
    ) -> str:
        ds = await DischargeSummary.get(parse_object_id(summary_id, "summary_id"))
        if ds is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Discharge summary not found")
        scope = "hospital_ops" if user.role == "hospital_admin" else "reports"
        circle = await self.circle_service.require_access(
            user, str(ds.care_circle_id), scope=scope, audit_action="print_discharge_summary", ip_address=ip_address
        )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        is_cg_only = (
            user.id != circle.patient_id
            and user.id in circle.caregiver_ids
            and user.id not in circle.clinician_ids
        )
        allow_cg_diag = (not is_cg_only) or bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
        shown_diagnosis = ds.final_diagnosis if allow_cg_diag else "Private (patient choice)"
        e = html.escape
        return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8" /><title>Hospital Discharge Summary</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 28px; color: #0f172a; line-height: 1.5; }}
  .hdr {{ border-bottom: 2px solid #0d9488; padding-bottom: 10px; margin-bottom: 16px; display:flex; justify-content:space-between; }}
  .sec {{ margin-bottom: 14px; padding: 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; }}
  .sec h3 {{ margin: 0 0 6px; font-size: 14px; color: #0f766e; text-transform: uppercase; letter-spacing: 0.04em; }}
  .warn {{ background: #fef2f2; border-color: #fecaca; color: #991b1b; }}
  @media print {{ .no-print {{ display:none; }} }}
</style></head>
<body>
  <div class="no-print" style="margin-bottom:12px;"><button onclick="window.print()">Print / Save PDF</button></div>
  <div class="hdr">
    <div><h2 style="margin:0;color:#0f766e;">OncoCircle AI Hospital Discharge Summary</h2><div>Patient: <strong>{e(patient.display_name if patient else 'Patient')}</strong> · Type: {e(ds.admission_type.replace('_', ' ').title())}</div></div>
    <div style="text-align:right;font-size:13px;">Admitted: {e(ds.admitted_at.strftime('%Y-%m-%d'))}<br/>Discharged: <strong>{e(ds.discharged_at.strftime('%Y-%m-%d'))}</strong><br/>Attending: {e(ds.attending_doctor)}</div>
  </div>
  <div class="sec"><h3>Final Diagnosis &amp; Procedures</h3><p><strong>Diagnosis:</strong> {e(shown_diagnosis)}</p>{f'<p><strong>Procedures:</strong> {e(ds.procedures_done)}</p>' if (allow_cg_diag and ds.procedures_done) else ''}</div>
  <div class="sec"><h3>Hospital Course</h3><p>{e(ds.hospital_course)}</p>{f'<p><strong>Discharge Vitals:</strong> {e(ds.discharge_vitals)}</p>' if ds.discharge_vitals else ''}</div>
  <div class="sec"><h3>Home Care &amp; Medications</h3><p>{e(ds.home_care_instructions)}</p>{f'<p><strong>Next Review:</strong> {e(ds.next_review_at.strftime("%Y-%m-%d %H:%M"))}</p>' if ds.next_review_at else ''}</div>
  {f'<div class="sec warn"><h3>When to Seek Urgent Oncology Care</h3><p>{e(ds.red_flag_warnings)}</p></div>' if ds.red_flag_warnings else ''}
</body></html>"""

    async def get_treatment_timeline(self, user: User, circle_id: str) -> list[TreatmentTimelineEventOut]:
        scope = "hospital_ops" if user.role == "hospital_admin" else "reports"
        circle = await self.circle_service.require_access(user, circle_id, scope=scope)
        is_cg_only = (
            user.id != circle.patient_id
            and user.id in circle.caregiver_ids
            and user.id not in circle.clinician_ids
        )
        allow_cg_diag = (not is_cg_only) or bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
        events: list[TreatmentTimelineEventOut] = []

        events.append(
            TreatmentTimelineEventOut(
                event_id=f"diag-{circle.id}",
                event_type="diagnosis",
                title=(
                    f"Diagnosis Profile: {circle.cancer_type or 'Oncology Care'}{f' ({circle.stage})' if circle.stage else ''}"
                    if allow_cg_diag
                    else "Diagnosis Profile: Private (patient choice)"
                ),
                subtitle=(circle.diagnosis_summary or "Care Circle initialized") if allow_cg_diag else "Hidden by patient choice",
                status="active",
                occurred_at=ensure_utc(circle.created_at) or utc_now(),
                resource_id=str(circle.id),
            )
        )

        cycles = await TreatmentCycle.find(TreatmentCycle.care_circle_id == circle.id).to_list()
        for c in cycles:
            events.append(
                TreatmentTimelineEventOut(
                    event_id=f"cyc-{c.id}",
                    event_type="cycle",
                    title=f"{c.modality.title()} Cycle #{c.cycle_number}/{c.total_cycles}: {c.regimen_name}",
                    subtitle=f"{c.cycle_length_days}-day cycle",
                    status=c.status,
                    occurred_at=ensure_utc(c.start_date) or ensure_utc(c.created_at) or utc_now(),
                    resource_id=str(c.id),
                )
            )

        if not (user.role == "hospital_admin" and getattr(circle.consent_settings, "hospital_admin_dropbox_only", False)):
            reports = await MedicalReport.find(MedicalReport.care_circle_id == circle.id).to_list()
            for r in reports:
                if getattr(r, "record_status", "active") != "active":
                    continue
                is_held = bool(getattr(r, "hold_for_clinician_review", False)) and not getattr(r, "released_to_patient_at", None)
                hide_details = is_held and user.role in ("patient", "caregiver")
                sub = (
                    "Your doctor will explain this"
                    if hide_details
                    else (r.ai_plain_summary[:140] if r.ai_plain_summary else None)
                )
                events.append(
                    TreatmentTimelineEventOut(
                        event_id=f"rep-{r.id}",
                        event_type="report",
                        title=("Report pending doctor review" if hide_details else f"{r.category.upper()} Report: {r.title}"),
                        subtitle=sub,
                        status="held_for_md" if is_held else ("reviewed" if getattr(r, "reviewed_by_id", None) else "uploaded"),
                        occurred_at=ensure_utc(getattr(r, "report_date", None)) or ensure_utc(r.created_at) or utc_now(),
                        resource_id=str(r.id),
                    )
                )

        if allow_cg_diag:
            tb_notes = await TumorBoardConsensus.find(TumorBoardConsensus.care_circle_id == circle.id).to_list()
            for tb in tb_notes:
                events.append(
                    TreatmentTimelineEventOut(
                        event_id=f"tb-{tb.id}",
                        event_type="tumor_board",
                        title=f"Tumor Board Consensus: {tb.board_title}",
                        subtitle=tb.consensus_plan[:140],
                        status="consensus",
                        occurred_at=ensure_utc(tb.created_at) or utc_now(),
                        resource_id=str(tb.id),
                    )
                )

        discharges = await DischargeSummary.find(DischargeSummary.care_circle_id == circle.id).to_list()
        for d in discharges:
            events.append(
                TreatmentTimelineEventOut(
                    event_id=f"dis-{d.id}",
                    event_type="discharge",
                    title=f"Discharge Summary: {d.admission_type.replace('_', ' ').title()}",
                    subtitle=d.final_diagnosis if allow_cg_diag else "Private (patient choice)",
                    status="discharged",
                    occurred_at=ensure_utc(d.discharged_at) or utc_now(),
                    resource_id=str(d.id),
                )
            )

        rxs = await EPrescription.find(EPrescription.care_circle_id == circle.id).to_list()
        for rx in rxs:
            doc_lbl = rx.doctor_name if rx.doctor_name.lower().startswith("dr.") else f"Dr. {rx.doctor_name}"
            events.append(
                TreatmentTimelineEventOut(
                    event_id=f"rx-{rx.id}",
                    event_type="prescription",
                    title=f"e-Prescription {rx.rx_number} ({doc_lbl})",
                    subtitle=", ".join(i.drug_name for i in rx.items[:3]),
                    status=rx.refill_status if rx.refill_status != "none" else rx.status,
                    occurred_at=ensure_utc(rx.issued_at) or utc_now(),
                    resource_id=str(rx.id),
                )
            )

        appts = await CareAppointment.find(CareAppointment.care_circle_id == circle.id).to_list()
        for a in appts:
            events.append(
                TreatmentTimelineEventOut(
                    event_id=f"appt-{a.id}",
                    event_type="appointment",
                    title=f"{a.appointment_type.replace('_', ' ').title()}: {a.title}",
                    subtitle=f"Token {a.queue_token}" if getattr(a, "queue_token", None) else a.location,
                    status=a.status,
                    occurred_at=ensure_utc(a.scheduled_at) or utc_now(),
                    resource_id=str(a.id),
                )
            )

        events.sort(key=lambda ev: ev.occurred_at, reverse=True)
        return events

    async def create_tumor_board(
        self,
        clinician: User,
        circle_id: str,
        payload: TumorBoardCreateRequest,
        *,
        ip_address: Optional[str] = None,
    ) -> TumorBoardOut:
        if clinician.role != "clinician":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Clinician role required for Tumor Board consensus")
        circle = await self.circle_service.require_access(
            clinician, circle_id, scope="reports", audit_action="create_tumor_board", ip_address=ip_address
        )
        tb = TumorBoardConsensus(
            care_circle_id=circle.id,
            patient_id=circle.patient_id,
            authored_by_id=clinician.id,
            board_title=payload.board_title.strip(),
            medical_oncology_view=payload.medical_oncology_view.strip() if payload.medical_oncology_view else None,
            surgical_oncology_view=payload.surgical_oncology_view.strip() if payload.surgical_oncology_view else None,
            radiation_oncology_view=payload.radiation_oncology_view.strip() if payload.radiation_oncology_view else None,
            consensus_plan=payload.consensus_plan.strip(),
            patient_constraints=payload.patient_constraints.strip() if payload.patient_constraints else None,
            evidence_summary=payload.evidence_summary.strip() if payload.evidence_summary else None,
            created_at=utc_now(),
        )
        await tb.insert()
        recipients = [str(uid) for uid in {circle.patient_id, *circle.caregiver_ids, *circle.clinician_ids}]
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CLINICAL_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "tumor_board", "id": str(tb.id)},
        )
        await ws_manager.broadcast_to_users(
            recipients,
            WSEventType.CALENDAR_UPDATED,
            {"care_circle_id": str(circle.id), "kind": "tumor_board", "id": str(tb.id)},
        )
        return TumorBoardOut(
            id=str(tb.id),
            care_circle_id=str(tb.care_circle_id),
            patient_id=str(tb.patient_id),
            board_title=tb.board_title,
            medical_oncology_view=tb.medical_oncology_view,
            surgical_oncology_view=tb.surgical_oncology_view,
            radiation_oncology_view=tb.radiation_oncology_view,
            consensus_plan=tb.consensus_plan,
            patient_constraints=tb.patient_constraints,
            evidence_summary=tb.evidence_summary,
            authored_by_name=clinician.display_name,
            created_at=ensure_utc(tb.created_at) or utc_now(),
        )

    async def list_tumor_boards(self, user: User, circle_id: str) -> list[TumorBoardOut]:
        scope = "hospital_ops" if user.role == "hospital_admin" else "reports"
        circle = await self.circle_service.require_access(user, circle_id, scope=scope)
        is_cg_only = (
            user.id != circle.patient_id
            and user.id in circle.caregiver_ids
            and user.id not in circle.clinician_ids
        )
        if is_cg_only and not bool(getattr(circle.consent_settings, "caregiver_diagnosis", False)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patient has restricted caregiver access to diagnosis and tumor board details",
            )
        rows = (
            await TumorBoardConsensus.find(TumorBoardConsensus.care_circle_id == circle.id)
            .sort("-created_at")
            .to_list()
        )
        uids = list({r.authored_by_id for r in rows})
        users = await self.user_repo.get_by_ids(uids) if uids else []
        umap = {u.id: u.display_name for u in users}
        return [
            TumorBoardOut(
                id=str(r.id),
                care_circle_id=str(r.care_circle_id),
                patient_id=str(r.patient_id),
                board_title=r.board_title,
                medical_oncology_view=r.medical_oncology_view,
                surgical_oncology_view=r.surgical_oncology_view,
                radiation_oncology_view=r.radiation_oncology_view,
                consensus_plan=r.consensus_plan,
                patient_constraints=r.patient_constraints,
                evidence_summary=r.evidence_summary,
                authored_by_name=umap.get(r.authored_by_id, "Tumor Board"),
                created_at=ensure_utc(r.created_at) or utc_now(),
            )
            for r in rows
        ]

    async def get_digital_twin(self, user: User, circle_id: str) -> DigitalTwinOut:
        scope = "hospital_ops" if user.role == "hospital_admin" else "general"
        circle = await self.circle_service.require_access(user, circle_id, scope=scope)

        cycles = await TreatmentCycle.find(TreatmentCycle.care_circle_id == circle.id).to_list()
        phase = ActivityService.compute_cycle_phase(cycles)
        alerts = await TriageAlert.find(
            TriageAlert.care_circle_id == circle.id,
            TriageAlert.status != "resolved",
        ).to_list()
        from backend.app.services.medical.triage_service import TriageService

        parse_rev_ids = await TriageService.get_parsing_review_report_ids([circle.id])
        held_ids = (
            await TriageService.get_held_report_ids([circle.id])
            if (user.role or "patient") in ("patient", "caregiver")
            else set()
        )
        excluded_alert_ids = parse_rev_ids | held_ids
        alerts = [
            a for a in alerts if not TriageService.is_alert_from_excluded_report(a, excluded_alert_ids)
        ]
        red_cnt = sum(1 for a in alerts if a.severity == "red")
        amber_cnt = sum(1 for a in alerts if a.severity == "amber")

        syms = (
            await SymptomLog.find(SymptomLog.care_circle_id == circle.id)
            .sort("-recorded_at")
            .limit(10)
            .to_list()
        )
        latest_sym = syms[0] if syms else None
        latest_temp = next((s.temperature_c for s in syms if s.temperature_c is not None), None)
        latest_distress = next((getattr(s, "distress_score", None) for s in syms if getattr(s, "distress_score", None) is not None), None)

        pain_trend = "stable"
        if len(syms) >= 2:
            delta = syms[0].pain_score - syms[1].pain_score
            if delta >= 2:
                pain_trend = "rising"
            elif delta <= -2:
                pain_trend = "improving"

        hydration_pct = 0
        if user.role != "hospital_admin":
            act_summary = await ActivityService().get_daily_summary(user, circle_id)
            hydration_pct = int(getattr(act_summary, "water_pct", 0) or 0)
        meds = await MedicationService().list_medications(user, circle_id) if user.role != "hospital_admin" else []
        adherence_pct = int(round(sum(1 for m in meds if m.taken_today) * 100 / len(meds))) if meds else 100

        from backend.app.config import get_settings

        reports = await MedicalReport.find(MedicalReport.care_circle_id == circle.id).sort("-report_date").to_list()
        max_lab_age_h = int(get_settings().lab_max_age_hours)
        now_dt = utc_now()
        is_cg_only = (
            user.id != circle.patient_id
            and user.id in circle.caregiver_ids
            and user.id not in circle.clinician_ids
        )
        allow_cg_diag = (not is_cg_only) or bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
        allow_cg_reps = (not is_cg_only) or bool(getattr(circle.consent_settings, "caregiver_reports", False))
        latest_anc = None
        stale_anc_note: Optional[str] = None
        unverified_low_anc_note: Optional[str] = None
        if allow_cg_reps:
            from backend.app.services.medical.report_service import ReportService

            clin_id_set = set(circle.clinician_ids or [])
            for rep in reports:
                if getattr(rep, "record_status", "active") != "active":
                    continue
                if getattr(rep, "needs_parsing_review", False):
                    if ReportService.is_verified_by_clinician(rep, clin_id_set) and any(b.name == "ANC" for b in rep.biomarkers):
                        break
                    continue
                is_held = bool(getattr(rep, "hold_for_clinician_review", False)) and not getattr(rep, "released_to_patient_at", None)
                if is_held and user.role in ("patient", "caregiver"):
                    continue
                anc_bm = next((b for b in rep.biomarkers if b.name == "ANC"), None)
                if anc_bm is None:
                    continue
                if getattr(anc_bm, "needs_review", False) or anc_bm.flag == "needs_review":
                    if ReportService.is_verified_by_clinician(rep, clin_id_set):
                        break
                    continue
                if not ReportService.is_verified_by_clinician(rep, clin_id_set):
                    if anc_bm.value < 1.5 and unverified_low_anc_note is None:
                        unverified_low_anc_note = f"Unverified report '{rep.title}' flags low ANC {anc_bm.value} x10^9/L awaiting clinician verification"
                    continue
                rep_dt = ensure_utc(getattr(rep, "report_date", None)) or ensure_utc(getattr(rep, "created_at", None)) or now_dt
                age_h = (now_dt - rep_dt).total_seconds() / 3600.0
                if age_h > max_lab_age_h:
                    stale_anc_note = f"Latest ANC is stale ({age_h / 24.0:.1f}d old, max {max_lab_age_h}h — excluded pending repeat lab)"
                    break
                latest_anc = anc_bm.value
                break

        score = 100
        factors: list[str] = []
        if stale_anc_note:
            factors.append(stale_anc_note)
        if unverified_low_anc_note:
            score -= 20
            factors.append(unverified_low_anc_note)
        if red_cnt:
            score -= min(50, red_cnt * 35)
            factors.append(f"{red_cnt} open RED alert(s)")
        if amber_cnt:
            score -= min(25, amber_cnt * 12)
            factors.append(f"{amber_cnt} open AMBER alert(s)")
        if phase.is_nadir_window:
            score -= 10
            factors.append("Days 7–14 Nadir immunity watch")
        if latest_anc is not None and latest_anc < 1.5:
            score -= 35 if latest_anc < 1.0 else 20
            factors.append(f"ANC {latest_anc} x10^9/L")
        if latest_temp is not None and latest_temp >= 38.0:
            score -= 35
            factors.append(f"Fever {latest_temp:.1f}°C")
        if hydration_pct < 50:
            score -= 8
            factors.append(f"Hydration {hydration_pct}% of daily goal")
        if latest_distress is not None and latest_distress >= 7:
            score -= 8
            factors.append(f"Elevated distress {latest_distress}/10")

        score = max(5, min(100, score))
        band = "hold_review" if (score < 60 or red_cnt > 0 or (latest_anc is not None and latest_anc < 1.0)) else ("caution" if score < 82 else "optimal")

        next_appts = (
            await CareAppointment.find(
                CareAppointment.care_circle_id == circle.id,
                CareAppointment.status != "completed",
                CareAppointment.status != "cancelled",
            )
            .sort("+scheduled_at")
            .limit(1)
            .to_list()
        )
        next_milestone = next_appts[0].title if next_appts else None
        loc = getattr(circle, "cancer_localization", None)
        organ_lbl = (
            (f"{loc.target_organ} ({loc.cancer_subsite})" if loc and loc.target_organ else circle.cancer_type)
            if allow_cg_diag
            else None
        )
        summary_banner = (
            "Strong daily readiness — keep hydration & meds steady."
            if band == "optimal"
            else ("Moderate caution — monitor symptoms & pre-chemo labs closely." if band == "caution" else "Clinical hold/review advised before next infusion.")
        )

        return DigitalTwinOut(
            care_circle_id=str(circle.id),
            chemo_readiness_score=score,
            readiness_band=band,
            hydration_pct=hydration_pct,
            adherence_pct=adherence_pct,
            latest_anc=latest_anc,
            latest_temp_c=latest_temp,
            latest_distress_score=latest_distress,
            pain_trend=pain_trend,
            in_nadir_window=phase.is_nadir_window,
            open_red_alerts=red_cnt,
            open_amber_alerts=amber_cnt,
            target_organ_label=organ_lbl,
            next_milestone=next_milestone,
            summary_banner=summary_banner,
            factors=factors or ["All monitored parameters within calm baseline"],
        )

    async def get_fhir_mcode_bundle(self, user: User, circle_id: str, *, ip_address: Optional[str] = None) -> dict:
        scope = "hospital_ops" if user.role == "hospital_admin" else "reports"
        circle = await self.circle_service.require_access(
            user, circle_id, scope=scope, audit_action="export_fhir_mcode", ip_address=ip_address
        )
        if user.role == "hospital_admin" and getattr(circle.consent_settings, "hospital_admin_dropbox_only", False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patient enabled Hospital Upload-Only Drop-Box mode for reports",
            )
        patient = await self.user_repo.get_by_id(circle.patient_id)
        now_iso = utc_now().isoformat()
        pid = str(circle.patient_id)
        cid = str(circle.id)
        loc = getattr(circle, "cancer_localization", None)
        hide_loc = False
        if loc and loc.source_report_title:
            loc_or_conds: list[dict] = [
                {"needs_parsing_review": True},
                {"record_status": {"$in": ["dismissed", "superseded"]}},
            ]
            if user.role in ("patient", "caregiver"):
                loc_or_conds.append({"hold_for_clinician_review": True, "released_to_patient_at": None})
            bad_loc_rep = await MedicalReport.find_one(
                {
                    "care_circle_id": circle.id,
                    "title": loc.source_report_title,
                    "$or": loc_or_conds,
                }
            )
            hide_loc = bad_loc_rep is not None

        is_cg_only = (
            user.id != circle.patient_id
            and user.id in circle.caregiver_ids
            and user.id not in circle.clinician_ids
        )
        allow_cg_diag = (not is_cg_only) or bool(getattr(circle.consent_settings, "caregiver_diagnosis", False))
        entries: list[dict] = [
            {
                "fullUrl": f"urn:uuid:patient-{pid}",
                "resource": {
                    "resourceType": "Patient",
                    "id": pid,
                    "meta": {"profile": ["http://hl7.org/fhir/us/mcode/StructureDefinition/mcode-cancer-patient"]},
                    "name": [{"text": patient.display_name if patient else "Patient"}],
                    "communication": [{"language": {"text": getattr(patient, "preferred_language", "en") or "en"}, "preferred": True}],
                },
            },
            {
                "fullUrl": f"urn:uuid:condition-{cid}",
                "resource": {
                    "resourceType": "Condition",
                    "id": f"cancer-{cid}",
                    "meta": {"profile": ["http://hl7.org/fhir/us/mcode/StructureDefinition/mcode-primary-cancer-condition"]},
                    "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}]},
                    "code": {"text": (circle.cancer_type or "Oncology Condition") if allow_cg_diag else "Diagnosis private (patient choice)"},
                    "stage": ([{"summary": {"text": circle.stage}}] if (allow_cg_diag and circle.stage) else []),
                    "bodySite": (
                        [{"text": f"{loc.target_organ} / {loc.cancer_subsite}"}]
                        if (allow_cg_diag and loc and not hide_loc)
                        else []
                    ),
                    "subject": {"reference": f"Patient/{pid}"},
                },
            },
        ]

        syms = await SymptomLog.find(SymptomLog.care_circle_id == circle.id).sort("-recorded_at").limit(5).to_list()
        for s in syms:
            entries.append(
                {
                    "fullUrl": f"urn:uuid:obs-sym-{s.id}",
                    "resource": {
                        "resourceType": "Observation",
                        "id": str(s.id),
                        "status": "final",
                        "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "survey"}]}],
                        "code": {"text": "PRO-CTCAE Symptom & Oncology Vitals Check-In"},
                        "subject": {"reference": f"Patient/{pid}"},
                        "effectiveDateTime": (ensure_utc(s.recorded_at) or utc_now()).isoformat(),
                        "component": [
                            x
                            for x in [
                                {"code": {"text": "Temperature C"}, "valueQuantity": {"value": s.temperature_c, "unit": "Cel"}} if s.temperature_c is not None else None,
                                {"code": {"text": "Weight kg"}, "valueQuantity": {"value": s.weight_kg, "unit": "kg"}} if s.weight_kg is not None else None,
                                {"code": {"text": "SpO2 %"}, "valueQuantity": {"value": s.spo2, "unit": "%"}} if s.spo2 is not None else None,
                                {"code": {"text": "Pain Score (0-10)"}, "valueInteger": s.pain_score},
                                {"code": {"text": "Distress Thermometer (0-10)"}, "valueInteger": getattr(s, "distress_score", None)} if getattr(s, "distress_score", None) is not None else None,
                            ]
                            if x is not None
                        ],
                    },
                }
            )

        reports = await MedicalReport.find(
            {
                "care_circle_id": circle.id,
                "record_status": {"$nin": ["dismissed", "superseded"]},
            }
        ).sort("-report_date").limit(10).to_list()
        for r in reports:
            if getattr(r, "record_status", "active") != "active":
                continue
            if getattr(r, "needs_parsing_review", False):
                continue
            is_held = bool(getattr(r, "hold_for_clinician_review", False)) and not getattr(r, "released_to_patient_at", None)
            if is_held and user.role in ("patient", "caregiver"):
                continue
            for idx, b in enumerate(r.biomarkers):
                if getattr(b, "needs_review", False) or b.flag == "needs_review":
                    continue
                entries.append(
                    {
                        "fullUrl": f"urn:uuid:obs-lab-{r.id}-{idx}",
                        "resource": {
                            "resourceType": "Observation",
                            "id": f"{r.id}-{idx}",
                            "status": "final",
                            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory"}]}],
                            "code": {"text": b.name},
                            "subject": {"reference": f"Patient/{pid}"},
                            "effectiveDateTime": (ensure_utc(r.report_date) or utc_now()).isoformat(),
                            "valueQuantity": {"value": b.value, "unit": b.unit or "unit"},
                            "interpretation": [{"text": b.flag}],
                        },
                    }
                )

        rxs = await EPrescription.find(EPrescription.care_circle_id == circle.id).sort("-issued_at").limit(10).to_list()
        for rx in rxs:
            for idx, item in enumerate(rx.items):
                entries.append(
                    {
                        "fullUrl": f"urn:uuid:medreq-{rx.id}-{idx}",
                        "resource": {
                            "resourceType": "MedicationRequest",
                            "id": f"{rx.id}-{idx}",
                            "status": rx.status,
                            "intent": "order",
                            "medicationCodeableConcept": {"text": f"{item.drug_name} {item.strength}".strip()},
                            "subject": {"reference": f"Patient/{pid}"},
                            "authoredOn": (ensure_utc(rx.issued_at) or utc_now()).isoformat(),
                            "dosageInstruction": [{"text": f"{item.frequency_code} {item.timing} for {item.duration_days}d"}],
                        },
                    }
                )

        return {
            "resourceType": "Bundle",
            "id": f"oncocircle-mcode-{cid}",
            "type": "collection",
            "meta": {"profile": ["http://hl7.org/fhir/us/mcode/StructureDefinition/mcode-cancer-patient"]},
            "timestamp": now_iso,
            "entry": entries,
        }
