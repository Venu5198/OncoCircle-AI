# OncoCircle AI — UI/UX Design Prompt Library

> **Curated & Engineered from `https://websiteprompts.ai/` (`Saas`, `Health & Fitness`, `Minimal`, `Light`)**  
> **Target Stack:** Vanilla HTML/CSS/JS · FastAPI · Three.js (`bodymap3d.js`) · Clinical Daylight Palette (`data-theme="light"`, no dark mode) · `48px` Neuropathy/Accessibility Touch Targets

---

## 1. Benchmark DNA Extracted from `websiteprompts.ai` (170 Catalog Prompts)

Across **170 unique templates** inspected across `/prompts/category/saas` (11), `/prompts/category/health-fitness` (26), `/prompts/category/minimal` (38), and `/prompts/category/light` (151), four flagship prompt systems define our healthcare UI standard:

| Source Prompt (`websiteprompts.ai`) | Category / Tags | Palette & Contrast Signature | Typography Hierarchy | Key Component & Motion Rules |
| :--- | :--- | :--- | :--- | :--- |
| **`Meridian` (`/prompts/health-saas`)** | `Health & Fitness`, `Light`, `Saas` | Alternating `#FFFFFF` / `#FAFAF9`, raised `#F4F4F2`, `1.5px solid #E8E6E1` hairlines, `--ink: #111110`, clinical `--red: #C8102E`, near-zero shadows except hero window (`0 8px 48px rgba(0,0,0,0.08)`). | `Plus Jakarta Sans` 800 display (`-0.04em`), `JetBrains Mono` 10–12px uppercase (`0.08em`) for timestamps, deltas & clinical tags. | **`3px` solid pulsing left-border AI insight card** (`@keyframes insight-pulse`), peak-highlighted chart bars, structured two-panel dashboard chrome. |
| **`Settle` (`/prompts/product-launch-landing-page`)** | `Minimal`, `Light`, `Saas` | Warm paper `#F7F6F2`, high-contrast `#15171C` (`16.6:1`), single accent (`#2A49D6`), hairline dividers, zero blur/drop-shadow noise, `14px` minimum readable text floor. | `Manrope` 800 display, `Source Serif 4` 18px editorial prose (`1.6`), `JetBrains Mono` 14px uppercase labels. | **`"One calm screen."`** coded inset window, split primary button (`1px` dashed divider + arrow end-cap sliding `+4px`), **3-step progress track** (`SENT -> NUDGED -> PAID`). |
| **`Pace` (`/prompts/saas-landing-page`) & `Fielding Practice` (`/prompts/medical-clinic`)** | `Minimal`, `Light`, `Health & Fitness` | Soft bone/paper surfaces, `1px` edge-to-edge section rules, muted `#5F5A4E` / sage `#43745F` accents, single urgent coral/orange indicator on live same-day slots. | `Inter Tight` 600 + `Petrona` humanist serif, strict **`tabular-nums`** on appointment lengths, SLA figures & counts so numbers never jitter. | Unhurried duration comparison bars, `0` bouncy hover lifts on serious clinical buttons (darken only), plain-English turnaround times. |
| **`Clearview Dermatology` (`dermatology-clinic`), `Harbourside Pharmacy` (`pharmacy`), `Wrenbury House` (`care-home`)** | `Health & Fitness`, `Minimal`, `Light` | Crisp clinical whites, `#30797D` / `#34846F` medical teal, `1px` borders, **4.5:1 WCAG contrast on every muted caption**, `>= 14px` floor for fatigued or older readers. | Humanist serif + clean sans (`Inter` / `Outfit`), clear uppercase eyebrow kickers (`0.16em`). | **Track toggles** (`layoutId` pill slide between visit types), sticky mobile action bar, live open/closed availability dot, quiet hairline accordions. |

---

## 2. OncoCircle AI Non-Negotiable Architecture Rules

Every prompt below enforces these production guardrails before a single CSS token is written:
1. **Strict Clinical Daylight (`data-theme="light"`):** Never re-introduce dark mode on Patient (`:8001`), Caregiver (`:8002`), Family (`:8003`), Clinician (`:8004`), or Hospital Admin (`:8005`). Only editorial contrast bands on `/welcome` may use `#243B42` Slate-Teal / `#192B30`.
2. **Zero-Ambiguity Semantic Palette (`themes.css`):** Primary action/teal (`#0d9488` / `#243b42`), Safe (`#059669`), Watch/Amber (`#d97706`), Critical/RED Triage (`#dc2626`). Never repurpose `#dc2626` for decoration.
3. **Neuropathy & Low-Literacy Ergonomics (`medical.css`):** Preserve `>= 48px` height on quick-log buttons (`+250ml Water`, `Mark Taken`), `14px` floor on patient instructions, labels **above** inputs, and `5-sec` Undo toasts on reversible actions.
4. **Local-First Assets Only:** Use existing bundled fonts ([fonts.css](file:///c:/KXN/Messager%20Application/frontend/css/fonts.css): `Inter Tight`, `Instrument Serif`, `Onest`) and system `ui-monospace` stacks (`font-variant-numeric: tabular-nums`)—never external CDN scripts or blocked third-party fonts.

---

## 3. Modular OncoCircle AI Prompt Templates (Copy-Paste Ready)

### Prompt #1 — Auth & Hospital Claim Flow ([login.html](file:///c:/KXN/Messager%20Application/frontend/login.html) + [medical.css](file:///c:/KXN/Messager%20Application/frontend/css/medical.css))
*Source DNA: `Meridian` (clinical daylight surfaces + hairline borders) × `Settle` (52px primary CTA + zero-clutter framing) × Senior 10-Point UX*

```markdown
Redesign OncoCircle AI's authentication shell (`frontend/login.html` + `.aurai-*` classes in `frontend/css/medical.css`) to seamlessly match our `/welcome` editorial Slate-Teal & Glacier palette while keeping 100% of `auth.js` IDs and forms intact:

1. Ambient Canvas & Surface Rules:
   - Replace lingering purple/blue gradient blobs on `.aurai-ambient` with OncoCircle's calm Clinical Glacier canvas (`linear-gradient(180deg, #fafafa 0%, #eaf4f7 56%, #c5dee6 100%)`) and a soft `#0d9488` (8% opacity) radial clinical spotlight.
   - Style `.aurai-glass-card` as a crisp hairline panel (`background: rgba(255,255,255,0.96)`, `border: 1.5px solid var(--border)`, `border-radius: 20px`, subtle `0 12px 32px rgba(36,59,66,0.08)` elevation — no saturated neon glow).

2. Typography & Eyebrow Discipline:
   - Left split hero `.aurai-top-pill`: uppercase monospace metadata (`LOCAL-FIRST ONCOLOGY CARE`), `Instrument Serif` italic emphasis in `.aurai-headline em` (`#243b42` / `#0f766e`), clean 16px body (`line-height: 1.6`).
   - `.craft-otp-cell` 8-character Hospital Claim boxes: `ui-monospace` + `font-variant-numeric: tabular-nums` + crisp `#0f766e` focus ring.

3. Signature Button & Form Integrity:
   - `.aurai-cta-btn`: use `#243b42` Slate-Teal pill fill with `#ffffff` text (`min-height: 48px`, circular `.aurai-cta-arrow` chip matching `/welcome`), darkening cleanly on hover to `#192b30`.
   - Preserve exact DOM IDs (`#login-form`, `#register-form`, `#claim-form`, `#claim-otp-grid`, `#reg-role-selector`, `#portal-switch-strip`) and keep `inputmode="tel"` + inline password validation rules untouched.
```

---

### Prompt #2 — Editorial Welcome & Portals Router ([welcome.html](file:///c:/KXN/Messager%20Application/frontend/welcome.html) + [welcome.css](file:///c:/KXN/Messager%20Application/frontend/css/welcome.css))
*Source DNA: `MedSphere` (`#243B42` + `#C5DEE6`) × `Settle` (`01/`–`04/` mono indices + hairline accordions) × `Wrenbury House` (`>= 14px` contrast floor)*

```markdown
Maintain and refine OncoCircle AI's public `/welcome` landing page (`frontend/welcome.html`, `frontend/css/welcome.css`, `frontend/js/welcome.js`) as a zero-hype healthcare showcase:

1. Palette & Specificity Lock:
   - Keep `#FAFAFA` soft canvas, `#243B42` Slate-Teal primary ink/surfaces, `#C5DEE6` Glacier Sky highlights, and `#192B30` footer band.
   - Wrap base anchor resets in `:where(.welcome-body) a` so dark CTA pills (`#243B42` bg / `#FFFFFF` text) and white portal cards (`#FFFFFF` bg / `#0D0D0D` ink) never inherit conflicting link colors.

2. Mono Indexing & Scene Chips (`Settle` + `Pace`):
   - Format `.ms-eyebrow`, `.ms-portal-port`, and `.ms-cap-index` (`01 /` .. `04 /`) in `ui-monospace` with `font-variant-numeric: tabular-nums` and `letter-spacing: 0.06em`.
   - Keep all 3 hero `.ms-float-chip[data-scene]` pills fixed to single-line labels (`white-space: nowrap`) with uniform ~33px height across desktop & `390px` mobile, syncing `.is-scene-active` with `.w-word.w-trigger` headline morphs.

3. Strict Truth & Readability:
   - Use only real product capabilities (`5 Portals :8001–:8005`, `AES-256 Vault`, `24/7 Fever >= 38.0°C Triage`, `38 Organs 3D Atlas`, `.ics` Calendar Sync, Family RBAC Redaction).
   - Zero raw markdown backticks, >= 14px readable descriptions, `grid-template-rows: 0fr -> 1fr` zero-jump FAQ accordions, and `Esc`-dismissible `#welcome-drawer`.
```

---

### Prompt #3 — Patient & Caregiver Daily HUD ([medical.js](file:///c:/KXN/Messager%20Application/frontend/js/medical.js) + [medical.css](file:///c:/KXN/Messager%20Application/frontend/css/medical.css))
*Source DNA: `Meridian` (`3px` pulsing AI Insight + flat hairline cards) × `Settle` (`3–4` step track) × `Fielding Practice` (calm readability)*

```markdown
Apply calm clinical precision (`Meridian` + `Settle` patterns) to the Patient (`:8001`) and Caregiver (`:8002`) Today, Vault & Care Rooms workspaces without altering triage thresholds or `medical.js` API contracts:

1. Care Focus Hero & Pulsing Clinical Insight Callouts (`Meridian`):
   - Frame `.care-focus-hero`, `.clinical-disclaimer`, and lab alert callouts with a 1.5px tinted border and a `3px solid` left accent bar that pulses gently between full clinical teal (`#0d9488`) and soft mist (`#87cfc8`) over 3s (red `#dc2626` / `#fca5a5` on `.red` crisis state; amber `#d97706` on `.amber`; static under `@media (prefers-reduced-motion: reduce)`).

2. Flat Hairline Bento & Metrics (`Settle` + `Pace`):
   - Replace diffuse layered box-shadows on `.hud-card`, `.report-card`, and `.metric-chip` with crisp `1px–1.5px solid var(--border)` edges and lightweight `0 1px 3px rgba(15,38,37,0.04)` elevation.
   - Enforce `font-variant-numeric: tabular-nums` + monospace micro-labels across `#ble-oximeter-bar` vitals (`bpm`, `SpO2%`, `°C`), `.biomarker-pill` values, and OPD Queue counters (`#INF-01`) so live WebSocket/BLE ticks never shift layout.

3. Medication & Lab Sample Tracks:
   - Keep `48px` `.med-log-btn` targets with `☀️ Morning / 🌙 Night / 🍽️ After Food` visual badges, softened `Logged ✓` secondary state + 5-sec Undo toast, and crisp 4-stage `.lab-stage-track` pills (`Ordered -> Assigned -> Collected -> Ready`).
```

---

### Prompt #4 — Clinician Command Desk & Hospital Admin ([clinician.js](file:///c:/KXN/Messager%20Application/frontend/js/clinician.js) + [admin.js](file:///c:/KXN/Messager%20Application/frontend/js/admin.js))
*Source DNA: `Meridian` (high-density scannability) × `Northgate IT` (SLA/Clearance contrast bars) × `Clearview Dermatology` (track toggles)*

```markdown
Optimize high-signal triage clarity on Port `:8004` (Clinician Desk) and Port `:8005` (Hospital Admin) using Clinical Daylight hairlines and tabular alignment:

1. 10-Second Urgency Roster & Slide-Over Drawer:
   - Keep `4px` left severity bars (RED `#dc2626`, AMBER `#d97706`, SAFE `#059669`) on roster cards alongside right-aligned `tabular-nums` regimen day tags (`C2D10`).
   - Style the `440px` right slide-over `.clinical-drawer` (`SOAP` / `e-Rx` / `Orders`) with crisp `1.5px` left hairline, high-contrast sticky header tabs, and unobstructed view of vitals/3D organ context behind it.

2. Deterministic Calculators, Clearance & Queue Controls:
   - Format `BSA`, `CrCl` (`mg/dL`), e-Rx dosing grid (`1-0-1`), and Hospital Admin's `Call Next Token` OPD queue badge in right-aligned `tabular-nums` monospace pills so scanning dozens of rows creates zero eye strain.
```

---

### Prompt #5 — 3D Anatomy & Organ Studio ([bodymap3d.js](file:///c:/KXN/Messager%20Application/frontend/js/bodymap3d.js) + [medical.css](file:///c:/KXN/Messager%20Application/frontend/css/medical.css))
*Source DNA: `Settle` (`"One calm screen"` specimen focus) × `Meridian` (floating HUD chrome)*

```markdown
Frame OncoCircle AI's local Three.js 3D Body & Organ Atlas (`female_body.glb` / `human_body.glb` / `anatomy_atlas.glb`) as a distraction-free medical lightbox:

1. Specimen Lightbox Stage:
   - Render the WebGL viewport over a soft clinical vignette (`radial-gradient(circle at 50% 45%, #f8fafc 0%, #e2e8f0 100%)`) with zero harsh card borders bisecting the torso.
   - Auto-select `female_body.glb` vs `human_body.glb` strictly from `patient.sex` (no manual sex switcher cluttering the toolbar).

2. Floating Frosted Bottom Dock & Dual Breakdown:
   - Pin view modes (`Skin | X-Ray | Deep | Organ Only`) + the smooth Anatomical Layer slider inside a single translucent frosted pill dock at the canvas bottom edge (`backdrop-filter: blur(14px)`).
   - Pair highlighted tumor pins with plain-English `Care Focus` explanations (Patient) and anatomical sub-mesh coordinates + `CTCAE` grading (Clinician) framed with the `3px` pulsing left callout bar.
```


---

## 4. Extended Reference Matrix (Parts 5–10 Extracted Templates)

| Template (`websiteprompts.ai`) | Category / Tags | Signature Pattern Applicable to OncoCircle AI |
| :--- | :--- | :--- |
| **`ZEN POINT` (`acupuncture-clinic`)** | `Health & Fitness`, `Light` | Interactive body-point SVG pins with subtle breathing pulse rings & condition hover cards — direct inspiration for 2D/3D Organ Localization fallback & pain-pin callouts. |
| **`Forma Studio` (`pilates-studio`) & `Solis Studio` (`yoga-studio-website-prompt`)** | `Health & Fitness`, `Light` | Clean 7-day tabbed schedules + sage/linen daylight calm — adaptable for chemo infusion & recovery calendar tabs. |
| **`Align Clinic` (`chiropractor`) & `Clarity Therapy` (`therapist`)** | `Health & Fitness`, `Light` | Floating availability badge (`5 spots remaining` -> live OPD queue token), faded background step numbers behind onboarding, and soft sand/sage `3px` left border cards. |
| **`Margin` (`virtual-assistant`) & `The Bindery` (`coworking-space`)** | `Minimal`, `Light` | Monospace time-slot fill grid (`08:00–17:00`) + explicit `>= 14px` / `4.5:1` contrast mandate for tired caregivers and Hospital Admin chair scheduling. |
| **`Kestrel` (`ai-startup`) & `Quire` (`ai-agency`)** | `Saas`, `Minimal` | Source-cited AI drafts (`Confidence: high` + `[1]`/`[2]` guideline markers + explicit "What AI Will Not Do" guardrails) matching OncoGuide AI RAG clinical disclaimers. |
