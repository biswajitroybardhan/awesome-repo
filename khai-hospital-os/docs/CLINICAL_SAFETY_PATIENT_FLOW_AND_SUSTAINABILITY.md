# Clinical Safety, Patient Flow & Sustainability

This document describes three capabilities added to KHAI Hospital OS by adapting
publicly documented, widely deployed hospital models:

1. **NEWS2 early warning and sepsis screening** — the National Early Warning
   Score aggregation pattern published by the Royal College of Physicians (UK).
2. **Bed board / capacity control centre** — the real-time patient-flow model used
   by large hospital command centres and electronic bed boards.
3. **Data lifecycle and offline-sync sustainability** — retention, archival, and
   device-health practice for long-lived deployments on modest hardware.

**Honest attribution:** these are independent implementations. No affiliation with
or endorsement by the Royal College of Physicians, Epic, Cerner/Oracle Health, NHS
England, or any hospital is claimed. All clinical outputs are decision support and
require human review. KHAI Hospital OS is not a standalone medical device.

---

## 1. NEWS2 early warning and sepsis screening

**Module:** `khai_hospital/early_warning.py`

### What it does

- Extracts the latest value for each NEWS2 parameter from LOINC-coded or
  display-named observations.
- Scores each parameter with the standard NEWS2 bands and sums the points.
- Reports which parameters are missing instead of silently assuming normal values.
- Applies an explicit risk band and raises a human-owned review task when risk is
  elevated.
- Runs a deterministic sepsis **screening prompt** (red flags + infection signal).
  It is not a diagnosis and does not replace the local sepsis bundle.

### Parameters and sources

| Parameter | LOINC (examples) | Unit |
|---|---|---|
| Respiration rate | `9279-1` | `/min` |
| SpO2 (Scale 1) | `2708-6`, `59408-5` | `%` |
| Systolic blood pressure | `8480-6` | `mm[Hg]` |
| Pulse | `8867-4` | `/min` |
| Temperature | `8310-5` | `Cel` |
| Consciousness (ACVPU) | `67775-7` | text (`A/C/V/P/U`) |

Display-name fallback matching (`respiratory rate`, `oxygen saturation`,
`systolic blood pressure`, `heart rate`, `temperature`, `consciousness`) supports
legacy feeds that do not send LOINC.

### Risk bands and escalation

| NEWS2 | Band | Workflow |
|---|---|---|
| 0 | Low | No task; routine monitoring |
| 1–4 with no single parameter = 3 | Low | No task; routine monitoring |
| Any single parameter = 3 | Low-medium | Medium task, 8-hour SLA |
| 5–6 | Medium | High task + proposal, 4-hour SLA |
| 7+ | High | Critical task + proposal, 1-hour SLA |

Sepsis screening flags are recorded alongside every assessment. A concern is
raised when red flags are present together with an infection signal or a NEWS2 of
7+. The task detail lists every component, the missing parameters, and the red
flags so the reviewing clinician can see the exact evidence.

### API

- `GET /api/patients/<code>/early-warning` — current assessment, no writes.
- `POST /api/patients/<code>/early-warning/assess` — persists an assessment and
  raises tasks/proposals (clinician, coordinator, admin).
- `GET /api/patients/<code>` — includes `early_warning`.
- `GET /fhir/Patient/<code>/$everything` — includes a `RiskAssessment` resource.
- `GET /api/dashboard` and `GET /metrics` — cohort risk counts
  (`news2_high_risk_patients`, `sepsis_screening_concerns`).

### Safety boundaries

- Never suppress or auto-close a deterioration task without a human decision.
- Treat missing vitals as missing, not normal. The UI displays the missing set.
- NEWS2 does not replace clinical judgement, local escalation protocols, or the
  sepsis pathway. It is a prompt to look, not a verdict.

---

## 2. Bed board, capacity, and patient flow

**Module:** `khai_hospital/patient_flow.py`

### What it does

- Maintains a ward/bed inventory with states: `available`, `occupied`,
  `cleaning`, `blocked`.
- Tracks occupancy against staffed beds, ED boarding time, expected discharge
  dates, and discharge barriers.
- Handles assignment, transfer (the previous bed automatically moves to
  `cleaning`), discharge, release, and blocking.
- Raises coordinator-owned tasks for:
  - occupancy at or above 85% (critical at 95%);
  - ED boarding at or above 4 hours;
  - patients whose expected discharge date has arrived with no recorded barrier.

All operations are attributed and written to the hash-chained audit log.

### Metrics

- `occupancy_pct` = occupied / staffed beds (blocked beds excluded from the
  denominator).
- `ed_boarders` and `ed_boarders_over_limit` (4-hour limit).
- `discharge_ready` (expected discharge date reached, no barrier).
- Per-ward totals and occupancy.

### API

- `GET /api/flow/board` — beds plus capacity metrics.
- `POST /api/flow/beds/<id>/assign` — `{code, expected_discharge}`.
- `POST /api/flow/beds/<id>/discharge` — `{barrier}`; moves bed to cleaning.
- `POST /api/flow/beds/<id>/release` — cleaning/blocked to available.
- `POST /api/flow/beds/<id>/block` — `{reason}`.
- `POST /api/flow/escalate` — run the capacity agent and create tasks.

Roles: read access for all authenticated staff; assignment for coordinator,
clinician, admin; discharge/release/block/escalation for coordinator and admin.

### Safety boundaries

- The board is an operational coordination tool. It does not decide admission,
  transfer, or discharge.
- Bed assignment does not replace infection-control or isolation rules; blocked
  beds exist so those constraints are explicit.

---

## 3. Sustainability and data lifecycle

**Module:** `khai_hospital/sustainability.py`

### Why this matters

Long-lived hospital deployments fail quietly when storage grows unbounded, old
raw messages are kept forever, or offline devices stop syncing without anyone
noticing. The sustainability view makes those risks visible and actionable.

### Defaults

| Policy | Default | Config key (`site_config`) |
|---|---|---|
| Clinical record retention | 365 days | `retention_days` |
| Raw HL7 inbox retention | 90 days | `hl7_retention_days` |
| Stale-device threshold | 7 days | fixed (`STALE_SYNC_DAYS`) |

The **audit log is never purged**. It remains the tamper-evident record of what
happened, including retention runs.

### What the report includes

- SQLite page footprint in bytes/MB and journal mode.
- Row counts for the core clinical and operational tables.
- Archive candidates: observations, encrypted day records, and raw HL7 messages
  beyond policy.
- Offline-sync health: active devices, stale devices, patients total, patients
  with synced records, and coverage percentage.
- Recommendations derived from the current state.

### API and CLI

- `GET /api/admin/sustainability` (admin only).
- `POST /api/admin/sustainability/retention` with `{days, hl7_days, dry_run}`
  (`dry_run` defaults to `true`).
- `python -m khai_hospital.cli retention --days 365` — preview.
- `python -m khai_hospital.cli retention --days 365 --execute` — delete eligible
  records and append an audit entry.

### Low-bandwidth and green-operations guidance

- Keep the WAL journal mode and take WAL-safe backups; do not run retention while
  a backup is in progress.
- Archive before purging if local policy requires a legal hold.
- Right-size workers and use a reverse proxy for TLS and caching of static
  assets; the app marks API/FHIR responses `no-store`.
- Prefer offline-first sync with hashed device tokens and monitor stale devices
  rather than polling patients.
- Schedule retention and compaction during low-activity windows.

### Safety boundaries

- Retention is destructive. Always preview first and export anything that must be
  retained.
- Never purge the audit log or active consent/identity links.
- Retention windows must be set by the site's data-protection owner, not by
  engineering defaults.

---

## 4. Human-review-only workflow automation

Deterministic sweeps may prepare work, but they never perform clinical or operational
actions by themselves:

- **Refills:** the adherence sweep creates a deduplicated pharmacist-owned refill
  review request/task. No dispense, order, or refill is created automatically.
- **Appointments:** slot suggestions are conflict-checked against local scheduled
  follow-ups and pending suggestions (capacity 3/hour; not a live EMR calendar).
  A request stores a suggested slot and a no-booking note. A follow-up is created
  only after an explicit staff confirmation or a one-tap patient confirmation of
  the exact displayed slot (`patient_appointment_confirmed` audit entry). Stale or
  conflicted suggestions return `409 slot_unavailable` with a fresh suggestion and
  book nothing until re-confirmed. There is no autonomous booking.
- **Prescribing:** medication orders start as `draft` and become active only on
  explicit clinician sign-off.
- **Diagnosis support:** triage emits `diagnosis_support_draft` proposals for
  clinician review. These are not diagnoses and require clinician sign-off.

All four flows keep consent, entitlement, RBAC, minimum-necessary data, and
append-only audit controls. They are decision-support/workflow aids, not
autonomous clinical actors.

---

## 5. Verification

```powershell
python -m unittest discover -s tests -v
```

Coverage added for these features:

- `test_news2_early_warning_sepsis_and_fhir_risk_assessment`
- `test_bed_board_assignment_discharge_and_capacity_escalation`
- `test_sustainability_report_retention_preview_and_rbac`
- The Playwright UI end-to-end test exercises the bed board, NEWS2 panel,
  sustainability card, and retention preview with zero console errors under the
  strict CSP.
