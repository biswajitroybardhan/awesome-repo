# G-06 — Enterprise data dictionary / metadata catalogue (draft v0.1)

**Status:** draft canonical definitions for integration and governance review. Not a certified terminological standard, not a live terminology server (`G-07` remains `not_yet_evidenced`), and not a license to merge patient data across tenants.

## 1. Purpose
Before multi-site integration, every shared indicator needs one owner, one definition, one unit, and one lineage. This catalogue records the indicators currently produced by `/api/pilot/metrics.csv`, `/api/dashboard`, `/api/admin/tenancy/rollup`, `/api/governance/oversight-evidence`, and `/api/governance/human-factors`.

## 2. Canonical indicator definitions

| Indicator | Canonical definition | Unit / type | Source table / lineage | Owner role | Privacy class |
|---|---|---|---|---|---|
| `patients_total` | Count of active patient records visible in the request's `g.actor_sites` scope | integer | `patients` filtered by `site_code` | Clinical Operations Lead | Aggregate; PHI-free in rollup |
| `proposals_total` | Count of distinct `agent_proposals` rows in scope | integer | `agent_proposals` | Clinical Governance Lead | Pseudonymous (patient code in clinical view only) |
| `clinician_override_rate_pct` | `100 * (edited + rejected) / (decided)` over non-pending proposals | percent (1 dp) | `agent_proposals.decision` | Clinical Governance Lead | Aggregate; k≥5 cells in telemetry |
| `acceptance_without_edit_pct` | `100 * accepted / decided`; does **not** imply appropriate care | percent (1 dp) | `agent_proposals.decision` | Clinical Governance Lead | Aggregate, k≥5 |
| `median_time_to_decision_minutes` | Median minutes from `agent_proposals.created_at` to signed `proposal_*` audit event | minutes (1 dp) | `agent_proposals` + `audit_log` | Clinical Governance Lead | Aggregate, k≥5 |
| `pending_backlog_pct` | `100 * pending / proposals_total` | percent (1 dp) | `agent_proposals.decision` | Clinical Operations Lead | Aggregate, k≥5 |
| `audit_chain_valid` | Result of recomputing every SHA-256 `prev_hash`/`entry_hash` link in `audit_log` | boolean | `audit_log` | Security Lead | Metadata only |
| `sites_visible` | Distinct active `tenant_sites` visible to the requesting actor | integer | `tenant_sites`, `user_site_scopes` | Platform/Tenancy Lead | Aggregate, PHI-free |
| `site_kpi_rollup` | Per-site and chain aggregate counts; never patient-level rows | JSON object | `patients`, `agent_proposals`, `review_tasks` joined via `site_code` | Platform/Tenancy Lead | PHI-free |
| `shadow_clinical_actions_total` | Number of clinical actions executed by shadow mode (always 0) | integer (constant 0) | `khai_shadow.db` queue metadata | Clinical Governance Lead | PHI-free |

## 3. Controls on derived indicators
- **Minimum cell size:** human-factors telemetry suppresses role/category/time cells below `k = 5` so no individual clinician can be identified. No individual clinician rankings, productivity scores, or disciplinary exports exist.
- **Site scoping:** every indicator is computed within `g.actor_sites` and optional `X-Site-Code`; cross-site rollup contains aggregate counts only.
- **Code reuse:** `LOINC_MAP` in `khai_hospital/interoperability.py` maps local observation keys to LOINC/UCUM for FHIR export. Value-set validation against a terminology server is **not** implemented.
- **Versioning:** definitions in this file are v0.1; changes must be reviewed by the named owner and reflected in the same release as any query change.

## 4. Non-goals
- No PHI data warehouse, secondary-use analytics, or cross-site patient linkage.
- No commercial resale, advertising, or model training on patient records.
- No unapproved merger of site-level rows into a central patient database.
