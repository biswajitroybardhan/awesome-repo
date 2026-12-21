# Medication Adherence Layer — Right Medicine, Right Dose, Right Timing

**Status:** Implemented reference feature (decision support, human review required)  
**Code:** `khai_hospital/medication_adherence.py`, schema in `khai_hospital/db.py`, API/UI in `khai_hospital/app.py` and `khai_hospital/static/`  
**Rule version:** `med-adherence-r1`

---

## 1. The problem this layer solves

A signed order such as “Metformin 500 mg twice daily” is not, by itself, an administration
instruction. Patients and ward staff still have to answer four practical questions:

1. **What exactly do I take?** (dose amount and unit, not a free-text string)
2. **How do I take it?** (route)
3. **When do I take it relative to food?** (before / with / after food, empty stomach)
4. **Did the dose actually happen, and if not, why?**

Most medication errors at the point of care are not prescribing errors. They are omissions,
wrong timing, wrong food relation, duplicate doses, and unrecorded administration. KHAI already
covers the order → dispense → handover → discrepancy loop. This layer closes the next gap:
**dose-level administration, confirmation, and follow-up**.

The layer is deliberately **not** an autonomous prescriber. It turns an existing signed order into
an explicit plan, schedules doses deterministically, records what a human reports, and raises a
human-owned review task when something looks wrong.

---

## 2. Design boundaries (clinical safety)

- **No invented doses.** The plan uses the signed order’s dose and frequency. If an oral medicine
  has no food timing, the plan is marked `needs_review` and **no dose schedule is generated**.
  A pharmacist must complete it.
- **No automatic prescribing changes.** Missed doses, repeated skips, food-timing deviations, and
  refill risk become `review_tasks` / `med_discrepancies` owned by a clinician, pharmacist, or
  coordinator. Nothing is auto-corrected or auto-prescribed.
- **Refill sweeps create review work only.** The adherence sweep deduplicates open refill
  requests into a pharmacist-owned review task/request. It never dispenses, orders, or refills
  a medicine; a human must review and resolve the request.
- **Confirmation is a report, not proof.** A “taken” record means a patient, caregiver, or staff
  member reported it. High-alert medicines are flagged so the team performs an independent check.
- **Future doses cannot be confirmed.** The API rejects a “taken” record before the dose window
  opens, preventing accidental pre-charting.
- **No patient-data monetisation.** Adherence data stays inside the operational record and the
  FHIR export.

---

## 3. Data model

Two additive tables are created by `khai_hospital/db.py`. Existing tables are not altered.

### `med_admin_plans`

One row per order (`order_uid` unique), holding the administration instruction:

| Field | Purpose |
|---|---|
| `route` | oral, sublingual, buccal, topical, inhaled, injection, rectal, other |
| `food_relation` | `before_food`, `with_food`, `after_food`, `empty_stomach`, `no_relation`, `unspecified` |
| `dose_amount`, `dose_unit` | structured dose, split from the order text |
| `frequency_code` | `OD`, `BD`, `TID`, `QID`, `HS`, `Q6H`, `Q8H`, `Q12H`, `WEEKLY`, `CUSTOM` |
| `times_json` | explicit administration times when supplied |
| `duration_days` | course length, used to stop scheduling |
| `days_supply` | dispensed supply, used for refill risk |
| `high_alert` | independent double-check flag |
| `instruction_text` | optional plain-language override |
| `needs_review`, `review_note` | pharmacist clarification state and reason |
| `status` | active, paused, completed |

### `med_dose_events`

One row per scheduled dose with `UNIQUE(order_uid, scheduled_at)`:

| Field | Purpose |
|---|---|
| `scheduled_at`, `window_start`, `window_end` | recommended time and acceptable administration window |
| `slot_label` | breakfast / lunch / dinner / bedtime / dose N |
| `status` | `scheduled`, `taken`, `skipped`, `held`, `missed` |
| `taken_at`, `confirmed_by`, `confirmed_role`, `confirmation_method` | who recorded what, and how |
| `notes` | reason for skip/hold, or context |

Schedules are generated idempotently from the start of the current day, so a server that restarts
after a scheduled time still materialises the earlier dose and can mark it overdue.

---

## 4. Schedule generation rules

Meal anchors default to breakfast 08:00, lunch 13:00, dinner 20:00, bedtime 22:00. They can be
overridden per site in `site_config` using `meal_breakfast`, `meal_lunch`, `meal_dinner`, and
`meal_bedtime` in `HH:MM` format.

Food-relative offsets around a meal anchor:

| Food relation | Recommended time | Window |
|---|---|---|
| Before food | anchor − 30 min | anchor − 60 → anchor |
| With food | anchor | anchor − 30 → anchor + 45 |
| After food | anchor + 30 min | anchor → anchor + 90 |
| Empty stomach | anchor − 60 min | anchor − 90 → anchor − 30 |
| No relation | anchor | anchor − 60 → anchor + 60 |

Frequency mapping:

- `OD` → breakfast · `BD` → breakfast + dinner · `TID` → breakfast + lunch + dinner
- `QID` → breakfast + lunch + dinner + bedtime · `HS` → bedtime
- `Q6H` / `Q8H` / `Q12H` → interval defaults or explicit times
- `WEEKLY` → Monday morning · `CUSTOM` → explicit times only

Free-text frequencies are normalised with conservative patterns (`once daily`, `BD`, `bid`,
`every 8 hours`, `at bedtime`, etc.). Anything unusual becomes `CUSTOM` and requires explicit
times, otherwise the plan is flagged for review.

---

## 5. API

All endpoints require an authenticated staff session. Role restrictions are enforced server-side.

| Method | Path | Roles | Purpose |
|---|---|---|---|
| GET | `/api/medications/workspace` | any staff | Orders, dispenses, discrepancies **and** `adherence` (metrics, doses, plans) |
| GET | `/api/medications/adherence?code=` | any staff | Adherence snapshot, optionally for one patient |
| POST | `/api/medications/orders` | clinician, admin | Sign an order; accepts structured `route`, `food_relation`, `times`, `duration_days`, `days_supply`, `high_alert`, `instruction_text` |
| POST | `/api/medications/orders/<order_uid>/plan` | clinician, pharmacist, admin | Create or edit the administration plan; regenerates only future, unconfirmed doses |
| POST | `/api/medications/orders/<order_uid>/pause` | clinician, pharmacist, admin | Pause the plan and hold future doses; a reason is mandatory |
| POST | `/api/medications/orders/<order_uid>/resume` | clinician, pharmacist, admin | Resume and regenerate future doses |
| GET | `/api/medications/orders/<order_uid>/instruction-card` | any staff | Plain-language + read-aloud patient instruction card |
| POST | `/api/medications/doses/<id>/record` | clinician, pharmacist, coordinator, admin | Record `taken`, `skipped`, or `held`; skip/hold requires a reason; hold is clinician/admin only |
| POST | `/api/medications/adherence/sweep` | clinician, pharmacist, coordinator, admin | Extend schedules, mark overdue doses missed, raise escalation tasks |

### Example

```bash
curl -X POST http://127.0.0.1:8080/api/medications/orders/ORD-SGP01-2/plan \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"route":"oral","food_relation":"after_food","dose_amount":"500","dose_unit":"mg",
       "frequency":"BD","times":["08:00","20:00"],"duration_days":90,"days_supply":30,
       "high_alert":false}'
```

---

## 6. Adherence metrics

The 7-day window (configurable in code) reports:

- **Doses taken %** — taken / (due − held). Skipped and missed doses reduce this.
- **On-time %** — taken within the administration window / (due − held).
- **Food-timing %** — on-time intake for medicines with a food requirement.
- **Missed doses (24 h)** and **high-alert missed (24 h)**.
- **Open adherence review tasks**.

A scheduled dose whose window has closed is treated as missed even before the sweep flips its
status, so dashboards do not under-report omissions.

These values are exposed in `/api/dashboard` under `adherence`, in `/api/medications/workspace`,
and as Prometheus gauges:

```
khai_med_adherence_pct_7d
khai_med_on_time_pct_7d
khai_missed_doses_24h
khai_high_alert_missed_doses_24h
khai_adherence_alerts_open
```

---

## 7. Escalation sweep

`python -m khai_hospital.cli meds-sweep` (or `POST /api/medications/adherence/sweep`) performs:

1. **Schedule extension** for active, complete plans (3 days ahead).
2. **Missed-dose marking** after a 30-minute grace period past the window.
3. **High-alert escalation** — critical task to the clinician, plus a `dose_missed` discrepancy.
4. **Repeated-miss escalation** — two or more consecutive misses raises an adherence review.
5. **Repeated-skip escalation** — two or more skips in 7 days.
6. **Food-timing counselling** — two or more doses outside the food window in 7 days.
7. **Refill risk** — structured `days_supply` against the latest dispense; alert at ≤ 5 days.

In production, run the sweep on a schedule (for example every 15–30 minutes) from cron, Task
Scheduler, a Kubernetes CronJob, or the hospital’s job runner. It is idempotent and writes an audit
entry (`medication_adherence_sweep`) with counts.

---

## 8. FHIR R4 export

`GET /fhir/Patient/<code>/$everything` now emits:

- **`MedicationRequest.dosageInstruction`** with structured `route`, timing code (food relation),
  repeat frequency/period, `timeOfDay`, and `boundsDuration` when a course length exists.
- **`MedicationAdministration`** for every dose event: `completed` for taken doses, `not-done`
  with a `statusReason` for skipped/held/missed doses, linked to the request and patient.

This supports downstream analytics and ABDM/OpenHIE-style exchange without changing the existing
MedicationRequest/Dispense resources.

---

## 9. UI

The **Closed-Loop Meds** tab now includes:

- Adherence KPI cards (taken %, on-time %, food-timing %, missed 24 h, high-alert missed, open reviews).
- A dose schedule for the last/next 24 hours with **Taken / Skip / Hold** actions and reasons.
- An administration-plan editor (route, food relation, dose, frequency, times, duration, supply,
  high-alert flag, custom instruction) with **Pause**, **Resume**, and **Instruction Card**.
- Plan status clearly shows when pharmacist review is required and why.

All styling remains in `static/styles.css`; no inline styles are emitted, preserving the strict
`style-src 'self'` CSP.

---

## 10. Reference demo data

`seed_operational_layout` idempotently creates plans for the reference orders and seven days of
dose history:

- Amlodipine 5 mg OD — on time, one late, one missed, one overdue unconfirmed dose.
- Metformin 500 mg BD after food — one skipped evening dose, one late, one missed.
- Valsartan 80 mg OD — one late dose; 5-day supply to demonstrate refill risk.
- Empagliflozin 10 mg — deliberately incomplete food timing, showing pharmacist review.

This gives evaluators a meaningful dashboard without touching live data.

---

## 11. Verification

```powershell
python -m unittest tests.test_hospital_os.HospitalOSTestCase.test_medication_adherence_plans_doses_and_fhir -v
python -m unittest discover -s tests -v
```

The UI end-to-end test opens the Meds tab, waits for adherence KPIs and dose cards, runs the
sweep, opens an instruction card, records a confirmable dose when one is due, and fails on any
CSP console error or HTTP ≥ 400.

---

## 12. Known limitations / next steps

- **No barcode/QR dose verification yet.** The dispense QR exists, but bedside scanning is not
  implemented. Next step: scan dispense QR + patient wristband before `taken`.
- **No MAR e-signature.** Confirmation is an attributed staff/patient report, not a witnessed
  electronic MAR signature.
- **No interaction checking.** The layer does not replace a pharmacist’s interaction/allergy review.
- **Timezone is server-local.** Multi-facility deployments should store a per-facility timezone
  and generate windows in that timezone.
- **Patient-facing reminders** are not included; the layer is the record and escalation backbone
  that a mobile reminder or caregiver app can call.
- **FHIR MedicationAdministration is export-only**; inbound `MedicationAdministration` ingestion
  is a future interoperability step.
