# G-13 — PHI-free TCO/ROI planning model & board dashboard

**Owner:** Biswajit Roy Bardhan / KHAI
**Status:** in-product financial planning model (`khai_hospital/finance.py`) and admin board oversight view. **Not** a validated ROI study, guaranteed saving, clinical outcome, tender attestation, or board-approved business case. No published buyer case study is bundled.

## 1. Model honesty rules

- Every financial figure is an **operator-supplied assumption** within explicit bounds (`GET /api/admin/finance/assumptions`, `tco-model-v1`). Defaults are illustrative only.
- Three scenarios (`conservative`, `base`, `optimistic`) change **only the assumed realisation of savings** (0.5× / 1.0× / 1.5×, capped at 100%); contractual and support costs stay fixed across scenarios.
- Discounted cashflow over 1–10 years with a configurable discount rate; outputs include annual cost/benefit, cumulative discounted net, ROI %, benefit/cost ratio, and interpolated payback months (or `null` if no payback in horizon).
- Excludes hardware, networking, downtime, training backfill, FX and tax unless the operator folds them into the cost inputs.
- **No clinical outcome, mortality, readmission, or length-of-stay benefit is claimed.** No PHI, patient-derived payload, or individual clinician ranking enters the model.

## 2. Endpoints (admin only, PHI-free)

| Method & path | Purpose |
|---|---|
| `GET /api/admin/finance/assumptions` | Frozen assumption bounds, defaults and disclaimers |
| `POST /api/admin/finance/tco-preview` | Compute scenario model without saving |
| `POST /api/admin/finance/tco-scenarios` | Save a labelled, audit-chained scenario (`tco_scenarios`, migration `0013`) |
| `GET /api/admin/finance/tco-scenarios` | List saved scenarios (no patient or contact data) |
| `GET /api/admin/finance/tco-scenarios/<uid>` | Retrieve one scenario |
| `GET /api/admin/finance/tco-scenarios.csv` | Minimum-necessary CSV with explicit disclaimer row |
| `GET /api/admin/board/dashboard` | Aggregate board oversight view |

Saved scenarios append one entry to the SHA-256 hash-chained `audit_log` containing only the label, model version, horizon, base ROI %, and `phi_free: true`.

## 3. Board dashboard contents

`GET /api/admin/board/dashboard` combines, strictly at aggregate level:
- **Financial:** latest saved scenario summary plus the explicit disclaimer and assumption keys.
- **Operational pilot KPIs:** de-identified `compute_pilot_outcome_report` counts (record completeness, median review time, discrepancy resolution, follow-ups, override rate) and pilot targets — labelled *not clinical outcome validation*.
- **Readiness:** `readiness_score`, `evidence_summary`, gap IDs/labels/statuses, audit-chain status. `/api/admin/readiness` remains authoritative; this dashboard never promotes `sso_scim`, `ha_dr`, `third_party_assurance`, or `terminology_conformance`.
- **Commercial:** business-contact pipeline totals by status, active subscription plan/amount, and `G-22` institutional CRM aggregate counts (accounts by type, programmes by stage, linked leads) — no PHI or personal contact details.
- **Posture:** shadow mode and continuity outage flags, `clinical_actions_auto_replayed: 0`, and aggregate `G-14/G-23` onboarding/training counts (confirmed steps, competent staff, overdue refreshers) that never promote readiness gaps.

## 4. Still external for a real business case

- Buyer-supplied local salary bands, contract pricing, procurement/FX/tax, and named CFO/clinical-champion sign-off.
- Measured baseline/endline time-motion and manual-cost data (`G-12`), 30–60 days of shadow-mode acceptance/override evidence (`N-05`), and an independently reviewed case study (with buyer consent and zero PHI).
- Institutional relationship CRM by ministry/agency/hospital group (`G-22`, still not built).
