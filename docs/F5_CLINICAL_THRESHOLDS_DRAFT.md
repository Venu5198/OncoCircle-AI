# F-5 Clinical Thresholds Draft Rule Table (Pending Oncologist Sign-Off)

> **STATUS: DRAFT ONLY — PENDING ONCOLOGIST APPROVAL.**
> **Live thresholds in code have NOT been changed.** Do not modify any threshold in `triage_service.py`, `report_service.py`, or `clinician_service.py` until a licensed oncologist reviews, cites the institutional protocol (NCCN / ASCO / IDSA / CTCAE v5.0), and signs off.

## 1. Symptom & Vital Triage Thresholds (`backend/app/services/medical/triage_service.py`)

| Rule ID | Parameter | Live Condition (Amber) | Live Condition (Red) | Live CTCAE v5 Mapping | Proposed Change | Guideline Citation Needed | Oncologist Decision | Approved By / Date |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TRI-01 | `temperature_c` | `>= 37.5°C` | `>= 38.0°C` | G1 `>= 38.0`, G2 `>= 39.1`, G3 `> 40.0` | TBD — confirm single vs 1-hr sustained `38.0°C` | IDSA / ASCO Febrile Neutropenia | PENDING | _blank_ |
| TRI-02 | `spo2` | `< 95%` | `< 92%` | Lab G1 `< 95`, G3 `< 90` | TBD — confirm COPD/chronic hypoxia override | NCCN Supportive Care | PENDING | _blank_ |
| TRI-03 | `heart_rate` | _(none)_ | `>= 130` or `< 45 bpm` | _(none)_ | TBD — evaluate amber band (`100-129` / `45-50`) | Institutional Triage SOP | PENDING | _blank_ |
| TRI-04 | `systolic_bp` | `< 100` or `>= 160 mmHg` | `< 90` or `>= 180 mmHg` | _(none)_ | TBD — confirm hypotension/hypertension urgency | CTCAE v5.0 / Institutional SOP | PENDING | _blank_ |
| TRI-05 | `urine_output_ml` | `< 400 ml / 24h` | _(none)_ | _(none)_ | TBD — confirm red escalation / weight-adjusted | CTCAE v5.0 Renal | PENDING | _blank_ |
| TRI-06 | `distress_score` | `>= 7 / 10` | _(none)_ | _(none)_ | TBD — align with NCCN Distress Thermometer (`>= 4`) | NCCN Distress Mgmt | PENDING | _blank_ |
| TRI-07 | `pain_score` | `>= 7 / 10` | `>= 9 / 10` | G1 `1-3`, G2 `4-7` or `mild_iadl`, G3 `>= 8` or `>= 4` + ADL limited | TBD | CTCAE v5.0 Pain | PENDING | _blank_ |
| TRI-08 | `nausea_score` / `oral_intake` | `>= 8 / 10` | _(via CTCAE G3)_ | G2 `>= 5` or reduced/liquids, G3 `>= 9` or `unable` | TBD | CTCAE v5.0 Nausea | PENDING | _blank_ |
| TRI-09 | `neuropathy_score` | `>= 7 / 10` | _(via CTCAE G3)_ | G2 `>= 4` or `mild_iadl`, G3 `>= 8` or `>= 4` + ADL limited | TBD | CTCAE v5.0 Peripheral Sensory Neuropathy | PENDING | _blank_ |
| TRI-10 | `stools_per_day` | _(via CTCAE)_ | _(via CTCAE G3)_ | G1 `1-3`, G2 `4-6`, G3 `>= 7` | TBD — confirm baseline-relative delta vs absolute count | CTCAE v5.0 Diarrhea | PENDING | _blank_ |
| TRI-11 | `hydration_ml` | `< 500 ml` | _(none)_ | _(none)_ | TBD — confirm check-in window semantics | Institutional Supportive Care | PENDING | _blank_ |
| TRI-12 | `adl_impact` | _(via CTCAE G2)_ | `self_care_limited` / `urgent` (G3) | `mild_iadl` -> G2, `self_care_limited`/`urgent` -> G3 | TBD | CTCAE v5.0 General Disorders | PENDING | _blank_ |

## 2. Lab Biomarker Reference Bands, CTCAE Grading & Pre-Chemo Safety (`backend/app/services/medical/report_service.py`)

| Rule ID | Biomarker | Canonical Unit | Live Ref Range | Live Critical Threshold | Live CTCAE v5 Grading | Pre-Chemo Clearance / Safety Hook | Open Clinical Question | Oncologist Decision | Approved By / Date |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| LAB-01 | `WBC` | `x10^9/L` | `4.0 - 11.0` | `<= 1.5` | G1 `<4.0`, G2 `<3.0`, G3 `<2.0`, G4 `<1.0` | Alert flag `< 2.0` | Confirm WBC vs ANC-primary gating | PENDING | _blank_ |
| LAB-02 | `ANC` | `x10^9/L` | `1.5 - 8.0` | `<= 0.5` | G1 `<2.0`, G2 `<1.5`, G3 `<1.0`, G4 `<0.5` | **Hold `< 1.5`** (mandatory readable lab) | Confirm regimen-specific cutoffs (`1.0` vs `1.5`) | PENDING | _blank_ |
| LAB-03 | `Hemoglobin` | `g/dL` | `12.0 - 16.5` | `<= 7.5` | G1 `<12.0`, G2 `<10.0`, G3 `<8.0` | _(no auto-hold)_ | Confirm sex-specific LLN & transfusion cutoff | PENDING | _blank_ |
| LAB-04 | `Platelets` | `x10^9/L` | `150 - 450` | `<= 30.0` | G1 `<150`, G2 `<75`, G3 `<50`, G4 `<25` | **Hold `< 75.0`** (mandatory readable lab) | Confirm `75` vs `100` by regimen | PENDING | _blank_ |
| LAB-05 | `Creatinine` | `mg/dL` | `0.6 - 1.3` | `>= 3.0` | G1 `>1.3`, G2 `>1.95`, G3 `>3.9` | Renal check `> 1.3` (mandatory readable lab) | Confirm CrCl/eGFR & baseline-ratio grading | PENDING | _blank_ |
| LAB-06 | `AST` | `U/L` | `10 - 40` | `>= 200.0` | ULN `40.0` (G1 `>1x`, G2 `>3x`, G3 `>5x`, G4 `>20x`) | _(none)_ | Confirm ULN by lab reference sheet | PENDING | _blank_ |
| LAB-07 | `ALT` | `U/L` | `7 - 56` | `>= 200.0` | ULN `56.0` (G1 `>1x`, G2 `>3x`, G3 `>5x`, G4 `>20x`) | _(none)_ | Confirm `crit=200` vs CTCAE G3 `5x ULN = 280` | PENDING | _blank_ |
| LAB-08 | `SpO2` | `%` | `95 - 100` | `<= 90.0` | G1 `<95.0`, G3 `<90.0` | _(none)_ | Align `<92%` triage rule with lab G3 `<90%` | PENDING | _blank_ |
| LAB-09 | `Bilirubin` | `mg/dL` | `0.1 - 1.2` | `>= 3.0` | G1 `>1.2`, G2 `>1.8`, G3 `>3.6` | _(none)_ | Confirm drug-specific dose reduction bands | PENDING | _blank_ |
| LAB-10 | `CEA` | `ng/mL` | `0.0 - 3.0` | `>= 20.0` | _(none)_ | _(none)_ | Confirm smoker vs non-smoker reference | PENDING | _blank_ |
| LAB-11 | `CA-125` | `U/mL` | `0 - 35` | `>= 200.0` | _(none)_ | _(none)_ | Confirm surveillance vs diagnostic wording | PENDING | _blank_ |
| LAB-12 | `PSA` | `ng/mL` | `0.0 - 4.0` | `>= 20.0` | _(none)_ | _(none)_ | Confirm post-prostatectomy vs intact cutoffs | PENDING | _blank_ |

## 3. Cumulative Chemotherapy Organ Ceilings (`backend/app/services/medical/clinician_service.py`)

| Rule ID | Drug | Caution Ceiling | Max Ceiling | Unit | Guideline Citation Needed | Oncologist Decision | Approved By / Date |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CHEMO-01 | `doxorubicin` | `450.0` | `550.0` | `mg/m2` | NCCN / FDA Label (prior mediastinal RT adjustment) | PENDING | _blank_ |
| CHEMO-02 | `epirubicin` | `750.0` | `900.0` | `mg/m2` | NCCN / FDA Label | PENDING | _blank_ |
| CHEMO-03 | `daunorubicin` | `450.0` | `600.0` | `mg/m2` | NCCN / FDA Label | PENDING | _blank_ |
| CHEMO-04 | `cisplatin` | `300.0` | `400.0` | `mg/m2` | ASCO / Institutional Renal & Ototoxicity SOP | PENDING | _blank_ |
| CHEMO-05 | `oxaliplatin` | `700.0` | `850.0` | `mg/m2` | NCCN Neuropathy SOP | PENDING | _blank_ |
| CHEMO-06 | `bleomycin` | `300.0` | `400.0` | `U` | NCCN Pulmonary Toxicity SOP | PENDING | _blank_ |

## 4. Pre-Chemo Clearance Hold Time Windows (Pending Oncologist Sign-Off)

> **STATUS: PENDING ONCOLOGIST APPROVAL — values in code have NOT been changed.**

| Window ID | Hold Condition | Current Value in Code | Where Defined | How It Behaves Today | Oncologist Decision | Approved By / Date |
| --- | --- | --- | --- | --- | --- | --- |
| WIN-01 | **Fever `>= 38.0°C`** | **`48 hours`** (`timedelta(hours=48)`) | `clinician_service.py` (`cutoff_48h`) | Blocks pre-chemo clearance (`409` / `Hold Recommended`) for **48 hours** after `recorded_at`, even if the triage alert is resolved. | PENDING ONCOLOGIST APPROVAL | _blank_ |
| WIN-02 | **CTCAE Grade 3+ symptom** | **`48 hours`** (`timedelta(hours=48)`) | `clinician_service.py` (`cutoff_48h`, same window) | Blocks pre-chemo clearance (`409` / `Hold Recommended`) for **48 hours** after `recorded_at`, even if the triage alert is resolved. Confirm whether Grade 3+ symptoms require a longer window or explicit MD re-assessment instead of expiring at 48h. | PENDING ONCOLOGIST APPROVAL | _blank_ |
| WIN-03 | **Lab freshness (`ANC`, `Platelets`, `Creatinine`)** | **`72 hours`** (3 days, `LAB_MAX_AGE_HOURS=72`) | `config.py` (`lab_max_age_hours`) | Checked per lab's own `report_date`. Any lab older than **72 hours** blocks pre-chemo clearance (`409` / `Hold Recommended`). | PENDING ONCOLOGIST APPROVAL | _blank_ |

## 5. Sign-Off Gate Before Changing Any Live Threshold

1. Medical Oncologist fills **Guideline Citation**, **Proposed Change**, **Oncologist Decision**, and **Approved By / Date** for every row.
2. Engineering updates live constants only in an explicit follow-up PR with paired boundary unit tests (`value == threshold - epsilon`, `value == threshold`, `value == threshold + epsilon`).
