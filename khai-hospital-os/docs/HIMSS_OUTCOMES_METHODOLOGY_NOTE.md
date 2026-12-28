# N-01 — Vendor-neutral methodology note: mapping KHAI pilot metrics to the Quintuple Aim

**Owner:** Biswajit Roy Bardhan / KHAI
**Status:** engineering methodology draft for a future pilot hospital to ratify. **Not** HIMSS endorsement, membership, participation, certification, or a validated outcome study.

**External context (as documented publicly):** HIMSS signed a founding MOU at HIMSS26 APAC in Singapore on 24 Aug 2026 with SingHealth, NUH, Asan, SNUH and Taichung Veterans General for the AI Outcomes Framework; formal launch is planned for HIMSS27 (Mar 2027), with peer review/publication planned for 2028. The framework measures the **Quintuple Aim** (patient experience, population health, workforce, equity, financial value) plus organisational readiness and governance. Those initiatives are *sources and target profiles only* — KHAI claims no relationship with them.

## 1. How existing in-product measures map (not validated outcomes)

| Domain | Existing KHAI measure / artefact | What it actually shows | Not yet evidenced |
|---|---|---|---|
| Patient experience | `GET /api/portal/appointments/suggestions`, explicit patient confirmation, `GET /api/portal/credits`, portal engagement events | Availability of a patient-explicit confirmation flow and patient-initiated portal actions | Patient-reported experience measures (PROMs/PREMs), satisfaction surveys, equity-stratified access |
| Population health | `GET /api/pilot/metrics` / `metrics.csv`: weekly record completeness (`≥ 70%` pilot target), medication discrepancy resolution (`≥ 90%` target), `cohort_ews_summary` | De-identified operational and cohort-signal indicators over a pilot window | Risk-adjusted clinical outcomes, comparator-site or baseline/endline study (`G-12`), mortality/readmission impact |
| Workforce | `GET /api/governance/human-factors` (k≥5 suppression): acceptance-without-edit, override rate, median time-to-decision, alert burden; `review_tasks` median time to critical review (`≤ 12 h` target) | Aggregate human-factors / automation-bias telemetry, never individual clinician rankings | Clinician workload validation, burnout or retention studies |
| Equity | Regional pricing/currency and i18n bundles (`i18n.py`, `docs/LOCALIZATION_STATUS.md`), region-scoped consent | Configuration for local language and regional policy | Stratified access/outcome analysis, clinician-reviewed localisation (`S-06`), accessibility conformance (`N-03`) |
| Financial value | `GET /api/pilot/metrics` remote follow-ups without travel, `pilot_metrics_csv`, plan/add-on catalogue (`billing.py`), PHI-free assumption-driven TCO/ROI model + board dashboard (`/api/admin/finance/*`, `/api/admin/board/dashboard`) | Activity counts, transparent ethical SaaS/implementation pricing (no PHI monetisation), and an assumption-driven planning model | Buyer-supplied local pricing, measured baseline/endline economic evidence, validated TCO/ROI, payer or board-approved business case (`G-13`) |
| Organisational readiness & governance | `/api/admin/readiness`, `/api/admin/control-evidence-map` (15 controls), intended-use register, COI/engagement decision linkage (`G-05`), shadow mode (`N-05`), N-06 telemetry | Inspectable in-app controls, honest `evidence_gaps`, human decision rationale and audit chain | Named clinical governance chair (`S-03`), external VAPT/SOC2/ISO/DPIA (`G-18`), live SSO/SCIM (`G-15`), HA/DR drill (`G-20`) |

## 2. Proposed measurement protocol for a pilot hospital (to be pre-registered)

1. **Baseline (weeks 1–2):** capture the site's existing missed-medication, follow-up no-show, chart-review minutes and override behaviour using local definitions agreed with the clinical champion.
2. **Pre-register:** cohort, endpoints, inclusion/exclusion, stopping rules, and named human sign-off before enabling any human-signed action (`G-11`, `G-12`).
3. **Observe-only first:** run `N-05` shadow mode for 30–60 days against read-only feeds, reviewing PHI-free `code_digest` proposals and acceptance/override rates; no clinical actions.
4. **Endline:** export `/api/pilot/metrics.csv` plus `/api/governance/human-factors` (k≥5) and compare against baseline with the site's own analyst; record limitations and unmet items honestly.
5. **Governance review:** committee reviews results, COI linkage (`G-05`), and any dissent before deciding whether to expand scope. No autonomous action is authorised by a metric.

## 3. Boundaries

- No claim of HIMSS endorsement, participation, or official score; any future maturity self-assessment must be labelled vendor-neutral and unofficial (`N-12`).
- No PHI, patient-derived payloads, or individual clinician rankings in any framework submission or research export.
- Metrics are operational/oversight signals, not clinical validation or regulatory clearance.
