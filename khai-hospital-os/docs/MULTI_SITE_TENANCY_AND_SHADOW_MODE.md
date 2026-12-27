# G-16 Multi-site tenancy & N-05 Shadow / observe-only mode

> **Honest scope.** G-16 is an *in-app* org → chain → site → ward hierarchy with row-level site scoping on a **single SQLite appliance**. It is **not** cryptographic tenant isolation, per-tenant encryption keys, physical separation, cross-site replication, or independent assurance. N-05 is a strictly read-only observation/sandbox mode for evaluation; it takes **zero clinical actions** and does not replace production access control. Neither item is certification, regulatory clearance, or an endorsement by any named clinician or institution.

---

## G-16 — Multi-site tenancy baseline

### What is implemented
- Additive hierarchical tables (`tenant_orgs`, `tenant_sites`, `tenant_site_wards`, `user_site_scopes`) plus `patients.site_code` and optional `service_identities.site_codes_json`. Existing databases are migrated idempotently on startup; no destructive schema changes.
- `ensure_default_tenancy()` seeds a default chain (`CHAIN-DEFAULT`), a default site (`SITE-MAIN`), one site per region present in the synthetic cohort (`SITE-SG`, `SITE-CN`, `SITE-AU`, `SITE-IN`), ward mappings, and assigns **all active sites** to existing staff for backward compatibility. Narrow each user explicitly before multi-site rollout.
- `require_roles` and `require_staff_or_service` resolve `g.actor_sites` and `g.selected_site` fail-closed on every authenticated request. `X-Site-Code: <SITE>` selects one in-scope site; an out-of-scope selection returns `403 site_forbidden`. With no header/active-site selection, reads span the union of assigned sites.
- Site-filtered clinical views: `/api/patients`, `/api/patients/<code>`, `/fhir/Patient/<code>/$everything`, `/api/dashboard` (metrics, tasks, proposals, HL7 inbox, capacity), `/api/agents/sweep` (proposal drafting restricted to in-scope patients), decision/task scoping via `assert_code_in_scope`, and `/api/pilot/metrics` style aggregate views. Out-of-scope patient codes return `404 not_found` (do not leak existence).
- Admin endpoints (all audited on the hash-chained `audit_log`):
  - `GET /api/admin/tenancy/hierarchy` — org → site → ward structure (admin, coordinator; no PHI).
  - `POST /api/admin/tenancy/sites` — create a `SITE-*` under an existing chain (admin).
  - `POST /api/admin/tenancy/scope` — assign an explicit non-empty site set to a user (admin).
  - `GET /api/admin/tenancy/rollup` — PHI-free aggregate KPI rollup by site and chain totals (admin, coordinator; optional `X-Site-Code`).
  - `GET /api/admin/tenancy/evidence` — config/schema checks plus explicit caveats.
- Service identities may carry explicit `site_codes`; `agents:run`-only scope and TTL caps remain unchanged. IdP provisioning accepts `KHAI_IDP_GROUP_SITE_MAP` (group→site mapping hook) alongside `KHAI_IDP_GROUP_ROLE_MAP`; this is **not** a live OIDC/SAML/SCIM 2.0 implementation (`sso_scim` stays `not_yet_evidenced`).

### Honest caveats
1. One SQLite database file and one encryption key: in-app row-level scoping is enforced by the application, not by cryptographic tenant separation.
2. Default scope on upgrade is all active sites; an administrator must narrow scopes for real multi-tenant/chain deployments.
3. Cross-site rollup is aggregate and PHI-free; patient records never cross site boundaries in the rollup response.
4. No cross-site replication, failover, per-site backup isolation, or independent tenancy assessment.
5. `/api/admin/readiness` marks `site_tenancy` as `evidenced` for this in-app baseline only, while `sso_scim`, `third_party_assurance`, `ha_dr` and `terminology_conformance` remain `not_yet_evidenced`.

---

## N-05 — Shadow / observe-only mode

### Activation
```bash
# Run against a replica/staging copy of the clinical DB (or take a verified backup first).
export KHAI_SHADOW_MODE=1
export KHAI_SHADOW_DB_PATH=/var/lib/khai-hospital-os/khai_shadow.db
```

### What is implemented (`khai_hospital/shadow.py`)
- Source clinical DB is opened with `mode=ro` and `PRAGMA query_only=ON` for every shadow request and sweep; read-write `connect()` is never used on `/api/shadow/*` paths.
- `sha256_source_db()` hashes the source database before and after each sweep. Any change during a sweep aborts with `409 source_mutated_during_shadow_sweep` rather than reporting misleading proposals.
- App-level `@app.before_request` write guard blocks **all** mutating HTTP methods against clinical endpoints with `403 shadow_mode_read_only`; only `GET`/`HEAD`/`OPTIONS`, `/api/auth/login` (audited to the shadow chain), and `/api/shadow/*` are allowed. Authentication in shadow mode does not write to the clinical DB.
- Sweeps run the real `early_warning.assess_rows` rules and queue proposals into a **separate** `khai_shadow.db` with its own SHA-256 hash-chained `shadow_audit`. Proposals contain `code_digest` (SHA-256 of the patient code), non-PHI `evidence_json`, and `suggested_action: "human_review_required"` — no raw patient identifiers, no clinical values, and `clinical_actions: 0`.
- Human review records `accepted`/`edited`/`rejected` with a mandatory rationale and reviewer role in the shadow queue only, enabling 30–60 days of acceptance/override evidence collection. Re-decision returns `409 already_reviewed`.

### Endpoints (RBAC: admin/coordinator for sweeps; admin/coordinator/clinician for reads and reviews)
| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/shadow/status` | Active flag, queue PHI-free status, `clinical_actions_total`, accept/override counts, audit-chain validity, allowed write paths |
| `POST` | `/api/shadow/sweep` | Read-only source sweep; verifies source SHA-256 before/after; queues PHI-free proposals |
| `GET` | `/api/shadow/proposals` | Sandbox proposal queue (`?status=`, `?limit=`) |
| `POST` | `/api/shadow/proposals/<uid>/review` | Human accept/reject + mandatory rationale; shadow audit only, zero clinical actions |
| `GET` | `/api/shadow/audit/verify` | Verify separate shadow hash chain |

`/api/admin/readiness` exposes `shadow_mode` (config/queue evidence only; `active: false` in normal deployments).

### Operational boundary
- Shadow mode **never** executes refill, dispense, prescribe, diagnose, or booking. It produces reviewable observations and override data for human clinical governance.
- Keep `SHADOW_DB_PATH` on separate storage from the clinical DB and protect it with the same access controls; it is still an internal evaluation artefact, not an anonymised public dataset.
- Before enabling any human-signed clinical action based on shadow evidence, complete an explicit 30–60 day local review with named clinical/governance owners, reviewed override rates, and jurisdictional legal/regulatory assessment. KHAI makes no claim that shadow evidence constitutes regulatory approval or clinical validation.

---

## Verification
From `khai-hospital-os/`:
```bash
python -m compileall -q khai_hospital tests
python -m unittest tests.test_hospital_os
python -m unittest tests.test_ui_e2e   # Playwright: zero console errors, no HTTP >= 400
```
Coverage: `ShadowModeTests` (source byte immutability, clinical-write blocking, PHI-free queue, review rationale, hash-chain verification) and `MultiSiteTenancyTests` (hierarchy, scope fail-closed, site-filtered dashboard/sweep/decisions, service identity + IdP group→site mapping, PHI-free rollup, honest caveats).
