# OncoCircle AI — Cancer-Care Companion & Clinical Messenger

> **A calm, local-first oncology Care Circle and real-time clinical messenger uniting patients, caregivers, family, and oncologists on a single privacy-preserving workspace.**

Built with **FastAPI**, **MongoDB + Beanie ODM (`AsyncMongoClient`)**, **WebSockets**, **Three.js (local sculpted 3D anatomy)**, **WebRTC**, **Docker Compose**, and a zero-build **Clinical White Vanilla JS** interface — running securely over your local computer, LAN Wi-Fi (`:8000` HTTP / `:8443` HTTPS), or Cloudflare tunnel without mandatory cloud messaging dependencies.

[Live Feature Demos](#key-capabilities--live-feature-demos) · [Visual Tour](#visual-feature-tour) · [Why OncoCircle AI](#why-oncocircle-ai-real-oncology-friction--calm-solutions) · [Who Uses OncoCircle](#who-it-is-designed-for) · [Architecture &amp; Workflows](#high-level-architecture-hla--low-level-workflows-lla) · [5-Minute Setup](#setup--running-locally) · [Complete Guide](COMPLETE_APPLICATION_GUIDE.md) · [E2E Demo Use Cases](END_TO_END_DEMO_USE_CASES.md)

---

## Why OncoCircle AI? (Real Oncology Friction → Calm Solutions)

Cancer treatment involves dozens of people, complex chemo cycles, unfamiliar lab reports, and exhausting side effects — and ordinary group chat apps create noise and missed warnings.

| Everyday Oncology Challenge                                      | How OncoCircle AI Solves It                                                                                                                                                                                               |
| :--------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Messy group chats mixing clinical symptoms & errands**   | Automatically splits communication into **Clinical Room**, **Family & Friends Room**, and 1-on-1 **Peer Buddy Chat**, backed by strict room-level isolation.                                            |
| **Patients don't know which side effects are emergencies** | **Deterministic Safety Engine** monitors fever (`>= 38.0°C / 100.4°F`), chest pain, breathing trouble, bleeding, and Days 7–14 **Nadir Watch**, broadcasting live RED/AMBER SOS banners.                 |
| **"Chemo brain" & hand tingling make typing hard**         | **1-Min Guided Check-In**, inline chat buttons (`+250ml Water`, `+ Took Med`, `+ Pain 1-10`), **Voice Dictation**, **`A+` Easy-Read**, and **`Big Tap` (`>= 48px`)** neuropathy mode. |
| **Hard to explain *where* pain or tingling feels**       | **Interactive 3D X-Ray Body Map** lets patients tap the exact 3D spot to generate calm comfort tips for them and precise anatomical/CTCAE notes for doctors.                                                        |
| **Confusing blood test PDFs before 10-min doctor visits**  | **Vault & ER** translates labs into calm plain English, aggregates a **10-Second Clinical Snapshot**, prepares a **28-Day Visit Summary**, and maintains a 1-tap **Digital ER Card**.             |
| **Doctors drown in scattered patient texts**               | **Clinician Desk** prioritizes an **Urgency Roster (`RED / AMBER / Labs`)**, Pre-Chemo Clearance gates, CTCAE vitals sparklines, and **AI-assisted SOAP drafts**.                                     |

---

## Who It Is Designed For

| Role                                             | Dedicated Port      | Access Scope                                                      | Key Capabilities                                                                                                                                                                                                                                                                                                                                                                 |
| :----------------------------------------------- | :------------------ | :---------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Hospital Admin** (`hospital_admin`)    | **`:8005`** | **Hospital Intake Desk** (admin-only portal)                | Onboards patients, issues 8-char one-time claim codes, links care teams, batch-drops up to 8 PDF/lab files with **Instant Pre-Check** preview, **`fill-if-empty` chart/cycle auto-fill**, automatic **3D cancerous organ localization**, lab order auto-advance (`report_ready`), Pre-Chemo `ANC/Cr` flagging, 1-click Rx sync, and PHI intake auditing. |
| **Patient** (`patient`)                  | **`:8001`** | Full personal Care Circle + consent toggles                       | Daily check-ins, hydration & meds tracking, 3D multi-organ X-Ray & symptom pinning, lab vault (with multi-report AI comparison stacking) & ER card, Care Rooms + **Peer Buddy**, OncoGuide AI, and granular PHI consent switches.                                                                                                                                          |
| **Primary Caregiver** (`caregiver`)      | **`:8002`** | Authorized Care Rooms + consent-gated clinical tabs               | **Caregiver Proxy Posting** (`Post on behalf of patient` when resting), Status Broadcast updates, live SOS alerts, delegated tracking & appointment prep.                                                                                                                                                                                                                |
| **Family & Friends** (`family`)          | **`:8003`** | Isolated to **Family Support** & **Family Room** only | Emotional support, `❤️` care reactions, claiming practical **Help Requests** (rides, meals, groceries) — zero access to sensitive Clinical Room chats, 3D pins, or Vault labs.                                                                                                                                                                                        |
| **Clinician / Oncologist** (`clinician`) | **`:8004`** | **Clinician Desk** + Clinical Rooms + authorized Vault      | **Urgency Roster (`RED / AMBER / Labs`)**, **Pre-Chemo Clearance** (`Sign Off` / Hold-to-Defer), 3D Doctor View (CTCAE pins + organ isolation + cycle scrub), Quick Report Sign-Off, Private **SOAP Notes** (+ AI Draft), BSA/CrCl calculators, and Clinical Orders.                                                                                       |

---

## Visual Feature Tour

|             Welcome Showcase (`/welcome`)             |         Role-Based Sign In (`/login`)         |
| :-----------------------------------------------------: | :---------------------------------------------: |
| ![Welcome Showcase](docs/screenshots/v3_01_welcome.png) | ![Role Login](docs/screenshots/v3_02_login.png) |

|          Patient 3D X-Ray Body Map & Cancer Auto-Focus          |          Structured Care Rooms, Care Hearts & Help Board          |
| :--------------------------------------------------------------: | :---------------------------------------------------------------: |
| ![3D X-Ray Body Map](docs/screenshots/v3_03_patient_3d_xray.png) | ![Care Rooms & Help Board](docs/screenshots/v3_04_care_rooms.png) |

|               OncoGuide AI Clinical Companion Drawer               |         Vault, 10-Sec Snapshot & Expandable Search         |
| :----------------------------------------------------------------: | :---------------------------------------------------------: |
| ![OncoGuide AI Assistant](docs/screenshots/v3_05_oncoguide_ai.png) | ![Vault & ER Snapshot](docs/screenshots/v3_06_vault_er.png) |

| Clinician Command Desk, 3D CTCAE & AI SOAP Draft | Responsive Mobile (`375×812`) & Big-Tap Mode |
| :----------------------------------------------: | :---------------------------------------------: |
| <img src="docs/screenshots/v3_07_clinician_desk.png" alt="Clinician Command Desk" width="520" /> | <img src="docs/screenshots/v3_08_mobile_big_tap.png" alt="Mobile Big-Tap Mode" width="165" /> |

---

## Key Capabilities & Live Feature Demos

Each core module below includes a **live screen-recorded demo** captured directly across the 5 role-isolated OncoCircle AI portals (`:8001`–`:8005`).

---

### 1. Unified Multi-Organ 3D Atlas & Dual AI Localization

- **Local Sculpted Anatomy (`human_body.glb` + `female_body.glb` + `anatomy_atlas.glb`):** Zero-CDN Three.js viewer that auto-selects female or male outer anatomy from `patient.biological_sex`, paired with the segmented **Unified Multi-Organ 3D Atlas** (`38` anatomical sub-meshes, `171,773` triangles across `lungs`, `breast`, `liver`, `gi_upper`, `colon`, `pelvic_gu`, `neuro_hn`, and `hematologic`) and an interactive **Anatomical Layer Slider** (`Skin 0%` → `X-Ray` → `Deep 100%` + **`Organ Only`** isolation).
- **Report-to-Organ Cancer Highlighting (`anatomy_localization.py`):** Diagnosis metadata and uploaded CT/PET/MRI/Pathology reports automatically isolate the affected organ in `Organ Only` mode, pulse the cancerous sub-mesh (e.g., `right_upper_lobe`, `right_hepatic_lobe`, `sigmoid_colon`) in crimson, and add **`🔬 View Highlighted Organ in 3D`** on Vault & Clinician cards.
- **One Pin → Two Tailored Explanations:** A single tap places a surface-normal pin and generates calm comfort guidance for the patient plus anatomical zone + **CTCAE grade considerations** for the oncologist (with automatic RED alerts on high-risk zones such as chest pain, port heat/redness, or calf swelling).

<details open>
<summary><b>3D X-Ray Slider, Organ-Only Lungs Isolation & Surface Pinning (Port :8001)</b></summary>
<br/>
<div align="center">
  <img src="docs/demos/01_3d_xray_atlas.gif" alt="Live Demo: Unified Multi-Organ 3D X-Ray Atlas & Organ Isolation" width="860" />
</div>
</details>

---

### 2. Smart Oncology Care Calendar & Phone `.ics` Sync

- **Unified Clinical Schedule (`calendar_service.py` + `calendar.js`):** Connects chemo cycles, automatic **Days 7–14 Nadir Watch** amber windows, automatic **48h Pre-Chemo CBC/RFT Lab markers**, live OPD Queue tokens (`#OPD-04`), Virtual Tumor Board dates, and daily check-in/3D-pin dots onto one `Month | Week` grid.
- **Cycle Deferral Auto-Shift & `.ics` Sync:** When a clinician defers a cycle (`+7d`), downstream infusions, Nadir bands, and upcoming appointments shift automatically while broadcasting `calendar.updated` via WebSockets; patients can request reschedules, ask family for a ride in 1 tap, or export privacy-masked **Phone Calendar `.ics`** invites (`GET /api/care-circles/{id}/calendar.ics`).

<details open>
<summary><b>Month/Week Toggle, Nadir Watch Band, 48h Lab Markers & Ride/ICS Actions (Port :8001)</b></summary>
<br/>
<div align="center">
  <img src="docs/demos/02_smart_calendar.gif" alt="Live Demo: Smart Oncology Care Calendar" width="860" />
</div>
</details>

---

### 3. Hospital Portal Operations Suite (OPD Queue, e-Rx, Billing & Multi-Language)

- **OPD / Chemo Chair Queue & Call Next Token (`GET /api/queue/live`, `POST /api/admin/queue/call-next`):** Patients request slots or reschedules and track home phlebotomy / counter labs (`Ordered → Scheduled → Sample Collected → Processing → Report Ready`); Hospital Admin (`:8005`) issues live tokens (`#OPD-04`, `#INF-01`) and advances the waiting room in one tap (**`📣 Call Next Token`**), broadcasting **`Currently Serving #...` + patients ahead + live wait time** over WebSockets to patient boarding-pass cards (`:8001`).
- **Smart BLE Pulse Oximeter Stream (`1-Min Cancer Check-In`):** Streams live fluctuating **Heart Rate (`bpm`)**, **Blood Oxygen (`SpO2 %`)**, and **Skin Temperature (`°C`)** with 1-tap **`Sync Vitals`** auto-fill and a **`⚡ Simulate Fever / Low SpO2 Spike`** demo trigger (`38.6°C · 89% SpO2 · 128 bpm`) that submits a real symptom check-in and fires an automatic **RED Triage SOS Alert** onto Clinician Desk (`:8004`).
- **Authentic Indian Hospital e-Rx, QR/Barcode & Billing / TPA Pre-Auth:** Oncologists issue `1-0-1` e-Rx printouts featuring Facility Reg (`CEA-KA-BLR-2026-0419`), **NMC Prescriber Registration ID**, allergy conflict alerts, pure-SVG **Pharmacy Verification QR + Code128 Barcode**, and 1-tap refills alongside itemized cycle estimates, Smart Card receipts (`RCPT-...`), cashless TPA pre-authorization (`Submitted → Query → Approved`), discharge summaries, and 4-language UI switching (**English**, **हिन्दी**, **తెలుగు**, **தமிழ்**).

<details open>
<summary><b>Hospital OPD Queue Tokens, Admin Bookings Calendar & Cashless TPA Billing (Port :8005)</b></summary>
<br/>
<div align="center">
  <img src="docs/demos/03_hospital_ops_suite.gif" alt="Live Demo: Hospital Operations Queue, Calendar & Billing" width="860" />
</div>
</details>

---

### 4. Vault, 10-Sec Clinical Snapshot, HL7 FHIR `mCODE` & Digital ER Card

- **10-Second Clinical Snapshot & Typo-Tolerant Search:** Aggregates latest lab flags (`WBC`, `ANC`, `Hemoglobin`, `Platelets`, `Creatinine`, `ALT`) above plain-English biomarker translations (`No Diagnosis` guardrails), multi-report comparison stacking, typo-tolerant fuzzy search (`fuzzyMatch`), recent/popular suggestions, removable `×` active filter pills, and immutable `phi_audit_logs`.
- **Global Standards (`FHIR R4 mCODE`, `NHS Hold`, `Digital Twin`, `Distress`):** Exports standardized **HL7 FHIR R4 / mCODE** JSON bundles (`GET /api/care-circles/{id}/fhir-export`), tracks `0–100` Digital Twin readiness + `0–10` psycho-oncology distress, enforces UK NHS clinician hold (`403` until MD walkthrough), and provides a printable **Digital ER Card** + 28-Day Visit Summary.

<details open>
<summary><b>Digital ER Card & HL7 FHIR R4 mCODE JSON Export (Port :8001)</b></summary>
<br/>
<div align="center">
  <img src="docs/demos/04_vault_fhir_er.gif" alt="Live Demo: Vault Snapshot, Digital ER Card & HL7 FHIR mCODE Export" width="860" />
</div>
</details>

---

### 5. Automated Batch Document Extraction & Instant Pre-Check (`document_extractor.py`)

- **Multi-File Dropzone (`POST /api/admin/reports/preview-extract`):** Drag-and-drop up to 8 PDFs, text reports, or lab images onto the Hospital Admin desk to auto-fill title/category and preview extracted `Dx`, `Stage` (clinical or pathology `pT1b / pT2b pN2`), **`3D Target` organ/lobe**, and biomarker counts before uploading.
- **`fill-if-empty` Sync & Pre-Chemo Safety Flags:** Populates blank intake fields safely without overwriting doctor-confirmed values, advances open lab bookings (`report_ready`), flags out-of-range pre-chemo `ANC / Creatinine / Platelets`, and enables 1-click **`💊 Sync Med(s)`**.

<details open>
<summary><b>Drop Pathology PDF → Instant Pre-Check Dx, Stage & 3D Lobe Localization (Port :8005)</b></summary>
<br/>
<div align="center">
  <img src="docs/demos/05_batch_doc_extraction.gif" alt="Live Demo: Automated Batch Document Extraction & Instant Pre-Check" width="860" />
</div>
</details>

---

### 6. Dedicated Clinician / Oncologist Command Desk (`:8004`)

- **Urgency Roster (`RED / AMBER / Labs`) & Clearance Board:** Real-time left triage queue, **Upcoming Oncology Schedule & Clearance** banner (`Cleared / Pending Labs / Hold`), CTCAE vitals sparklines, and guarded **Hold-to-Defer** (`+7d` automatic calendar shift).
- **Doctor 3D Anatomy, Private SOAP Drafts & Tumor Board:** Renders anatomical site + CTCAE pins alongside **`✨ AI Draft`** private S/O/A/P notes, Clinical Orders, BSA/CrCl calculators, and **TMC-Navya Multidisciplinary Virtual Tumor Board** consensus plans.

<details open>
<summary><b>Urgency Roster, Clearance Board, Doctor 3D Lungs View & AI SOAP Draft (Port :8004)</b></summary>
<br/>
<div align="center">
  <img src="docs/demos/06_clinician_desk.gif" alt="Live Demo: Clinician Command Desk, 3D CTCAE & AI SOAP Draft" width="860" />
</div>
</details>

---

### 7. OncoGuide AI (Approval-Gated, Patient-Safe Companion)

- **18 Controlled Tools (`11` messaging/task + `7` oncology tools):** Summarizes symptom trends, explains lab reports with guardrails, builds visit briefs, logs hydration, and updates patient status — running locally via **Ollama**, via **Grok/Groq**, or deterministic rules.
- **Explicit Human-Approval Gate:** OncoGuide AI pauses before executing any write action (`log_hydration`, `update_status`, `send_message`), presenting interactive **Approve / Reject** confirmation cards that update the live HUD only after explicit user consent.

<details open>
<summary><b>Natural-Language Prompt → Human-Approval Confirmation Gate → Live HUD Sync (Port :8001)</b></summary>
<br/>
<div align="center">
  <img src="docs/demos/07_oncoguide_ai.gif" alt="Live Demo: OncoGuide AI Human-Approval Gate" width="860" />
</div>
</details>

---

### 8. Family Support Privacy Redaction, Structured Care Rooms & Craft UI

- **Strict Family Privacy Firewall (`:8003`):** Extended family see only practical **Help Requests** (rides, warm meals, groceries) on a `PRIVACY PROTECTED` **Family Support Calendar** and **Family Room** (`❤️` Care Hearts) — **zero** chemo drugs, Nadir bands, labs, Clinical Room messages, or Vault access (`events: []`, server-enforced).
- **Accessible Craft UI, Clear Effortless UX & Real-Time Messenger:** Implements `10+` physical micro-interactions (**Toggle Squash** + `ON/OFF` badges, **Hold-to-Confirm**, dual-layer **Magnetic Buttons**, **Tab Pill Glide**, **Skeleton Handoff**, **Button-to-Progress**, **Origin-Aware Menus**, **Search Expand**, **Velocity Tilt** swipe bubbles, and **Liquid Heart** SVG wave reactions), plain-English rating scales (`5 · Moderate`), pre-typing character counters (`0 / N`), `Verb + Object` button labels, undoable quick actions, **`Big Tap >= 48px`**, `A+` Easy-Read, Voice Dictation, 28-bar voice notes, encrypted attachments, and 1:1 WebRTC consults — automatically flattened under `Big Tap` or `prefers-reduced-motion`.

<details open>
<summary><b>Family Privacy Filter (`events: []`), Support Calendar & Family Room Care Hearts (Port :8003)</b></summary>
<br/>
<div align="center">
  <img src="docs/demos/08_family_privacy_care.gif" alt="Live Demo: Family Support Privacy Isolation & Care Rooms" width="860" />
</div>
</details>

---

## Architecture Overview

- **4-Tier Security Microservice Topology (`docker-compose.yml` + `nginx/tier_routes.include`):**
  - **Tier 1 — `CRITICAL` (`phi-vault :9001`, `SERVICE_TIER=critical`):** Auth, Users, Vault Reports (`AES-256-GCM` encrypted `./storage`), Attachments, CareCircle Consent & `phi_audit_logs`, plus HMAC-authenticated internal REST checks (`/internal/v1/circles/{id}/access-check`, `/internal/v1/security-status`).
  - **Tier 2 — `HIGH` (`clinical-ai :9002`, `SERVICE_TIER=high`):** Clinician Desk, Symptoms, 3D Pain Pins, SOS Alerts & PII-scrubbed OncoGuide AI (`scrub_pii_for_ai`).
  - **Tier 3 — `MEDIUM` (`ops-chat :9003`, `SERVICE_TIER=medium`):** Smart Oncology Calendar (`.ics`), Treatments, Activities, Hospital Ops, Admin Intake & Real-Time Care Rooms `/ws` hub (receives cross-tier broadcasts over REST via `/internal/v1/ws/dispatch`).
  - **Tier 4 — `LOW` (`https-proxy` Nginx `:8000`–`:8005`, `:8443`):** Serves static UI & 3D `.glb` assets directly from `/usr/share/nginx/html` with zero DB secrets, proxies `/api/*` by sensitivity tier, and blocks external `/internal/` requests (`403`). *(Run `SERVICE_TIER=all` cleanly for local single-process Uvicorn dev & `pytest`.)*
- **Backend Modules (`backend/app/`):**
  - `api/` — `auth`, `users`, `conversations`, `search`, `messages`, `reactions`, `attachments`, `agent`, `care_circles`, `care_pack`, `activities`, `symptoms`, `treatments`, `reports`, `sos`, `clinician` (`2` routers), `hospital_ops`, `admin`, `internal` (**19 API modules / 20 mounted routers**)
  - `services/` & `services/medical/` — `CryptoService`, `InternalServiceClient`, `AdminService`, `HospitalOpsService`, `CareCircleService`, `ClinicianService`, `CalendarService`, `PainPinService`, `TriageService`, `ActivityService`, `CarePackService`, `TreatmentService`, `AppointmentService`, `MedicationService`, `ReportService`, `DocumentExtractor`, `AnatomyLocalization`, `ComfortService`, `HelpService`, `AuditService`, plus messaging & WebRTC services
  - `services/agent/` & `agent_tools/` — `AgentManager`, `Orchestrator`, `MemoryManager`, `ContextManager`, `PermissionEngine`, `TaskManager`, `ModelRouter` (with PII scrubber), and `ToolRegistry` (`18` tools)
  - `database/mongodb.py` — **38** Beanie ODM collections on PyMongo `AsyncMongoClient` (`9` messaging, `6` OncoGuide AI, `23` oncology, calendar, clinician, hospital-ops & tumor-board models including immutable `PhiAuditLog`)
  - `websocket/` — Live event delivery (`sos.triggered`, `triage.alert`, `activity.updated`, `calendar.updated`, `circle.status_updated`, `rx.updated`, `queue.updated`, `billing.updated`, `message.*`, `agent.reminder_due`, WebRTC signaling)
- **Frontend** (`frontend/`):
  - Zero-build HTML5/CSS3/Vanilla JS (`welcome.html`, `login.html`, `index.html`, `medical.js`, `calendar.js`, `clinician.js`, `admin.js`, `hospital_ops_ui.js`, `i18n.js`, `bodymap3d.js`, `craft.js`, `notifications.js`, `agent.js`, `chat.js`, `medical.css`, `responsive.css`, `welcome.css`)
- **Encrypted Protected Storage** (`storage/`):
  - Lab reports and chat/voice attachments encrypted at rest (`AES-256-GCM`, `ONCOENC1` envelope) outside static directories behind role, Care Circle, consent, and PHI audit verification.

---

## High-Level Architecture (HLA) & Low-Level Workflows (LLA)

### High-Level Architecture (HLA)

```mermaid
flowchart LR
    subgraph Clients["Clients (LAN / Mobile)"]
        D["Desktop UI\n(5 Role Portals :8001-:8005)"]
        M["Mobile / Tablet\n(Big Tap >= 48px, Dictate, WebRTC)"]
    end

    subgraph Edge["LOW Tier — Nginx Gateway (:8000 / :8443 / :8001-:8005)"]
        STATIC["Static HTML/CSS/JS\n& 3D .glb Models"]
        PROXY["Tier Router\n(Blocks external /internal -> 403)"]
    end

    subgraph Backend["4-Tier FastAPI Services (REST + /ws)"]
        CRIT["CRITICAL :9001 (phi-vault)\nAuth, Vault Reports, Consent, Audit"]
        HIGH["HIGH :9002 (clinical-ai)\nDoctor Desk, 3D Pins, Triage, AI"]
        MED["MEDIUM :9003 (ops-chat)\nCalendar, Hospital Ops, Admin, /ws Hub"]
    end

    subgraph Store["Local Persistence & Security"]
        MONGO[("MongoDB 7\n38 Collections")]
        DISK[("./storage\nAES-256-GCM Files")]
        LLM["LLM / Rules\n(PII-Scrubbed Cloud / Local Ollama)"]
    end

    D --> Edge
    M --> Edge
    Edge --> STATIC
    Edge --> PROXY
    PROXY --> CRIT
    PROXY --> HIGH
    PROXY --> MED
    CRIT <-->|"REST X-Internal-Token"| MED
    HIGH -->|"REST /ws dispatch"| MED
    HIGH <-->|"REST consent verify"| CRIT
    CRIT --> MONGO
    CRIT --> DISK
    HIGH --> MONGO
    HIGH --> LLM
    MED --> MONGO
```

---

### Low-Level Workflow 1 (LLA): Messaging, Caregiver Proxy & Real-Time Red-Flag Safety

```mermaid
sequenceDiagram
    actor Sender as Patient / Caregiver
    participant UI as Care Rooms
    participant API as Messages API
    participant MsgSvc as MessageService
    participant Triage as TriageService
    participant DB as MongoDB
    participant WS as WebSocket
    actor Team as Care Team

    Sender->>UI: Send msg (+ optional Proxy toggle)
    UI->>API: POST message + Bearer token
    API->>MsgSvc: Verify membership & consent
    MsgSvc->>DB: Save Message first
    MsgSvc->>WS: Broadcast "message.created"
    WS-->>Team: Live bubble (+ Proxy badge)

    alt Room linked to CareCircle
        MsgSvc->>Triage: inspect_chat_red_flags()
        Triage->>Triage: Check fever >= 38C, chest pain, breathing
        opt Red-flag matched
            Triage->>DB: Insert TriageAlert (red)
            Triage->>WS: Broadcast "triage.alert"
            WS-->>UI: Emergency SOS Banner
            WS-->>Team: SOS Banner + Chime + P2P Video
        end
    end
```

---

### Low-Level Workflow 2 (LLA): 3D Symptom Pinning, Cancer Auto-Focus & Dual AI Localization

```mermaid
flowchart LR
    A["Patient / Doctor Opens 3D Map"] --> B["Load local human_body.glb\n& Apply CANCER_ANATOMY_MAP"]
    B --> C["Auto-frame Organ & X-Ray Slider\n(Skin 0% <-> X-Ray <-> Deep)"]
    C --> D["Tap 3D Mesh Surface\nRaycaster -> Zone ID"]
    D --> E["Save Pin + Severity/Sensation\nCheck Red-Flag Zones"]
    E -->|"Patient"| F["Plain-English Comfort Tips\n(No-Diagnosis Guardrail)"]
    E -->|"Doctor"| G["Anatomical Site, CTCAE Grade\n& Red-Flag Triage Alert"]
```

---

### Low-Level Workflow 3 (LLA): Secure Lab Upload, Biomarker Parsing & PHI Audit

```mermaid
sequenceDiagram
    actor Patient as Patient / Caregiver
    participant Vault as Vault & ER
    participant API as Reports API
    participant Circle as CareCircle
    participant Audit as AuditLog
    participant Parser as ReportService
    participant Disk as ./storage
    participant DB as MongoDB

    Patient->>Vault: Upload PDF/Image + Photo Notes
    Vault->>API: FormData upload
    API->>Circle: Check role & consent
    Circle->>Audit: Log PhiAuditLog entry
    Parser->>Disk: Store UUID file outside webroot
    Parser->>Parser: Extract text + BIOMARKER_RULES
    Parser->>DB: Save MedicalReport + summary
    Parser-->>Vault: Update 10-Sec Snapshot & Questions
```

---

### Low-Level Workflow 4 (LLA): OncoGuide AI Request & Human-Approval Gate

```mermaid
sequenceDiagram
    actor User
    participant UI as OncoGuide AI
    participant API as Agent API
    participant Orch as Orchestrator
    participant Tools as 18 Tools
    participant Perm as Permissions
    participant DB as MongoDB

    User->>UI: Ask clinical or chat question
    UI->>API: Prompt + session context
    API->>Orch: Load user-scoped agent_memories
    Orch->>Tools: Route via LLM or safe fallback

    alt Read-Only Clinical / Search Tool
        Tools->>DB: Query authorized CareCircle/chat
        Tools-->>Orch: Return structured fenced summary
    else External Write (send_message)
        Tools->>Perm: Require explicit approval
        Perm-->>UI: Show Approve & Send card
        User->>API: POST approve execution
        API->>Tools: Send verified message & audit
    end
```

---

## Setup & Running Locally

### Option 1: Docker Compose (Recommended: MongoDB + 4-Tier FastAPI Services + Nginx Gateway)

Copy `.env.example` to `.env`, set a random `SECRET_KEY` (plus optional `LAN_IP` for HTTPS certificate SAN and optional `GROK_API_KEY` / `OLLAMA_BASE_URL`), then run:

```powershell
docker compose up -d --build
docker compose ps
```

### Option 2: Direct Python Uvicorn (Host MongoDB Required)

- **Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
.\scripts\run_windows.ps1
```

- **Linux / macOS:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
chmod +x scripts/run_linux.sh
./scripts/run_linux.sh
```

**Access URLs (Shared + Dedicated Role-Locked Ports):**

- **Dedicated Role Portals (Run all 5 simultaneously in normal Chrome tabs — isolated `lan_session_<role>` cookies, strict `403` role lock + shared live WebSockets & MongoDB):**
  - `http://localhost:8001` — **Patient Portal** (`patient`)
  - `http://localhost:8002` — **Caregiver Portal** (`caregiver`)
  - `http://localhost:8003` — **Family Support Portal** (`family`)
  - `http://localhost:8004` — **Clinician Portal** (`clinician`)
  - `http://localhost:8005` — **Hospital Admin Portal** (`hospital_admin`)
- **Shared All-Roles Portal:** `http://localhost:8000` (HTTP) or `https://<HOST_LAN_IP>:8443` *(for local Windows Docker tabs use `http://localhost:8000–8005`; run `scripts/run_windows.ps1` natively after `docker compose down` if exposing LAN Wi-Fi IP to mobile devices, or use `https://localhost:8443` for WebRTC/Dictation)*
- **Optional Public HTTPS Tunnel:** `cloudflared tunnel --url http://localhost:8000`

*(Find your LAN IP & all role URLs via `ipconfig` or `.\.venv\Scripts\python.exe scripts\get_lan_ip.py` on Windows, `hostname -I` on Linux/macOS.)*

---

## Automated Tests & CI/CD Pipeline

Run all **63** automated tests across **20** test files covering authentication, role-dedicated ports, **4-tier isolation & AES-256-GCM encryption + PII scrubbing**, Smart Oncology Care Calendar & `.ics` sync, automated document extraction & batch sync, e-Rx/queue/lab pipelines, billing/pre-auth/discharge/timeline, expanded BP/output vitals, HL7 FHIR mCODE / NHS release-hold / distress / tumor-board / digital twin, messaging, attachments/waveforms, WebSockets, OncoGuide AI, Hospital Admin intake, Unified 3D Atlas localization, clinician workspace, and 3D pain pins:

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -v
```

Workflow [.github/workflows/ci-cd.yml](.github/workflows/ci-cd.yml) runs automatically on pushes and Pull Requests:

1. **`quality-and-tests`:** `node --check` on every `frontend/js/*.js`, `python -m compileall` across `backend/` & `scripts/`, and full `pytest` against an ephemeral `mongo:7` service container.
2. **`docker-build-and-smoke`:** Validates `docker compose config -q`, builds both `Dockerfile` and `nginx/Dockerfile`, boots the stack, and asserts live `/api/health` + `/login` on `:8000` and `:8443`.
3. **`auto-pr` (`feature/**` push):** Opens a Pull Request targeting `main` automatically once tests & Docker smoke pass.
4. **`publish-ghcr` (`main` push):** Publishes `oncocircle-backend` and `oncocircle-https` container images to `ghcr.io`.

---

## Security & Clinical Guardrails

1. **No-Diagnosis Guardrail:** Every Lab translation, 3D symptom explanation, Comfort Tip, and OncoGuide AI response explicitly clarifies it is educational support only and never modifies prescribed medications.
2. **AES-256-GCM Storage Encryption & Cloud LLM PII Scrubber:** Medical Vault reports and chat/voice attachments are encrypted at rest (`ONCOENC1` AES-256-GCM via `crypto_service.py`) and decrypted only after authorized role/consent verification; outbound cloud LLM calls automatically scrub emails, phone numbers, MRNs, 12-digit IDs, and patient names (`scrub_pii_for_ai`).
3. **4-Tier Trust Isolation & PHI Audit Trail:** Nginx blocks external `/internal/` requests (`403`), Caregivers see only patient-consented tabs, Family (`:8003`) stays isolated from clinical files, and Vault/Admin reads log immutable entries in `phi_audit_logs`.
4. **Human-Approval AI Gate:** OncoGuide AI pauses external `send_message`, `log_hydration`, and `update_status` executions until explicitly approved by the authenticated user.
5. **WebSocket Hub Scope:** In Docker 4-tier mode, `ops-chat` (`:9003`) owns live WebSocket connections (`--workers 1`) while `phi-vault` (`:9001`) and `clinical-ai` (`:9002`) relay live broadcasts over authenticated `/internal/v1/ws/dispatch` REST calls.

---

> Explore deeper technical & step-by-step walkthroughs in **[COMPLETE_APPLICATION_GUIDE.md](COMPLETE_APPLICATION_GUIDE.md)**, **[END_TO_END_DEMO_USE_CASES.md](END_TO_END_DEMO_USE_CASES.md)**, and **[docs/APPLICATION_GUIDE.md](docs/APPLICATION_GUIDE.md)**.
