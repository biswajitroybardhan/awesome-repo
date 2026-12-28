# G-22 — Institutional relationship CRM

**Owner:** Biswajit Roy Bardhan / KHAI
**Status:** admin-only in-product relationship bookkeeping (`khai_hospital/institutional_crm.py`, migration `0014_institutional_crm`). Business-contact-only, strictly no PHI, no clinical actions.

## 1. Scope and safety boundary

- Tracks *which door was knocked*: `ministry`, `agency`, `hospital_group`, `hospital`, `clinic_network` accounts in a cycle-checked parent hierarchy, plus programme membership and engagement stage.
- Links to existing `sales_leads` (business-contact demo requests) by `lead_uid` only; no contact names, emails, phones, or patient data are copied into the CRM.
- Free-text notes are rejected if they look like identifiers (participant-code-like tokens, 6+ digit runs, or any `patients.code` substring).
- All writes append a SHA-256 hash-chained `audit_log` entry (admin actor, account/programme UID, stage transitions, link events).
- Aggregate exports (`crm_hierarchy_report`, `crm_accounts_csv`) omit free-text notes and contact details; `/api/admin/readiness` remains authoritative — CRM programme stages never promote `sso_scim`, `ha_dr`, `third_party_assurance`, or `terminology_conformance`.
- Writes inherit the global `SHADOW_MODE` (403 `shadow_mode_read_only`) and `N-08` continuity-outage (503 `continuity_outage_active`) guards.

## 2. Programme stages

`discovery` → `scoped_demo` → `shadow_diagnostic` → `pilot_governance` → `procurement` → `contracted`, plus `paused` / `closed`. Stage changes are manual operator declarations (not automated procurement or clinical validation).

## 3. Admin endpoints (admin role only, PHI-free)

| Method & path | Purpose |
|---|---|
| `GET /api/admin/crm/catalog` | Account types, programme stages, notice |
| `GET/POST /api/admin/crm/accounts` | List summaries / create account |
| `GET/PATCH /api/admin/crm/accounts/<uid>` | Account summary / update owner, notes, parent |
| `GET/POST /api/admin/crm/programmes` | List (optionally by `account_uid`) / create programme |
| `PATCH /api/admin/crm/programmes/<uid>/stage` | Manual stage transition with audit note |
| `POST /api/admin/crm/accounts/<uid>/links` | Link an existing business-contact `lead_uid` |
| `GET /api/admin/crm/hierarchy` | PHI-free account tree + stage rollup |
| `GET /api/admin/crm/accounts.csv` | Minimum-necessary aggregate CSV with disclaimer |

## 4. Still external

- Named accounts, real ministry/hospital-group relationships and buyer-supplied programme data (none are pre-loaded).
- External CRM/ERP synchronisation, procurement tender workflow, and independent verification of buyer entities.
