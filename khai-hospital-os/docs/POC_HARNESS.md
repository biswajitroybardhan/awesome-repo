# G-11 — Pre-registered POC harness (functional control self-check)

**Owner:** Biswajit Roy Bardhan / KHAI
**Status:** delivered in-repo. `tools/poc_harness.py` (harness v1.0).

> **What this is:** a deterministic, pre-registered acceptance harness that runs six safety, privacy, security-header and governance cases against a fresh seeded KHAI instance and writes a **PHI-free JSON evidence report**. It is the engineering half of the 3-week POC discipline (pre-register test cases and acceptance criteria before the buyer runs a pilot).
>
> **What this is NOT:** not a hospital POC, not clinical validation, not a VAPT/audit, not certification, and not evidence of clinical or financial outcomes. Passing means the controls exist in this build; it does not mean a buyer's site has accepted them.

## Run

```bash
python tools/poc_harness.py --json poc-report.json
```

Exit code `0` = all pre-registered cases passed. The report includes `harness_version`, `generated_at`, `status`, `passed`, `failed`, `phi_free`, `disclaimer`, and per-case `acceptance_criterion`, `boundary`, `evidence`, `result`.

## Pre-registered cases

| ID | Acceptance criterion | Safety/privacy boundary checked |
|---|---|---|
| POC-01 | Agent sweeps create `pending` proposals only; a decision without a written rationale is rejected (`400`) | No autonomous refill/dispense/prescribe/diagnose/booking |
| POC-02 | Unauthenticated appointment request is `401`; suggested slots remain `submitted` until the patient explicitly confirms; staff token cannot call the patient-confirm route | No silent booking or silent slot substitution |
| POC-03 | Patient portal token cannot reach `/api/admin/readiness`, `/api/audit/verify`, `/api/dashboard`; unknown `X-Site-Code` is rejected | Deny-by-default RBAC and site scoping |
| POC-04 | `/api/audit/verify` reports a valid SHA-256 hash chain after a recorded human decision | Tamper-evident, append-only audit |
| POC-05 | CSP enforces `script-src 'self'`, `style-src 'self'`, `connect-src 'self'` with no `unsafe-inline` | No inline scripts/styles or external browser fetches |
| POC-06 | Readiness, `/api/pilot/metrics.csv` and `/api/governance/human-factors` contain no patient codes, clinical notes or secrets | Minimum-necessary, PHI-free buyer evidence |

## What a real buyer POC must still add (G-11 / G-12 unfinished)

1. **Site-specific pre-registration** with the hospital's own clinical champion: cohort, baseline window, primary/secondary endpoints, stopping rules, and named human sign-off.
2. **Baseline/endline and comparator-site export** (`G-12`) from the buyer's live workflow; `/api/pilot/metrics` and `/api/pilot/metrics.csv` provide the in-product metric definitions, not a comparator study.
3. **Real integration and operational tests** against the site's HL7 v2/FHIR/PACS feeds, including shadow-mode acceptance/override data over 30–60 days (`N-05`) before any human-signed clinical action expansion.
4. **Independent assurance** (`G-18`) — VAPT, DPIA, and signed BAA/DPA — remains outside this harness.

**Rule of truth:** `/api/admin/readiness` remains authoritative for buyer-visible evidence status. This harness does not promote `sso_scim`, `ha_dr`, `terminology_conformance` or `third_party_assurance`.
