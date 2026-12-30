# KHAI Hospital OS — Production checklist (owner-operated)

> **No automated publish is performed by this repo tooling.** An owner/operator must provision hosting, domains/DNS, TLS, accounts, secrets, backups, legal review, and compliance decisions. Do **not** commit real secrets to git. Treat this as an operational runbook starter, not legal advice. Companion quick-reference: [`docs/PRODUCTION_DEPLOYMENT_CHECKLIST.md`](docs/PRODUCTION_DEPLOYMENT_CHECKLIST.md) (operator-run CLI commands and external sign-off actions).

## Scope (what this covers)
- Flask web app: staff **Command Center** + **Patient Portal** (`/portal`), static assets under `khai_hospital/static/` (HTML/CSS/JS only as shipped).
- Server-rendered/JSON APIs (billing/storefront, portal, integrations such as HL7/DICOMweb hooks and related endpoints as implemented in this repo), reporting/PDF generation, and admin/ops surfaces.
- **Out of scope:** buying domains/certs/cloud accounts, payment merchant underwriting, EHR vendor contracts, national program certification, or any claim of regulatory approval you have not obtained in writing.

## Non-negotiable product/engineering constraints (preserve on every change and deployment)
- **CSP:** keep `style-src 'self'` (no inline styles). Do **not** add inline `style=` attributes, inline `<style>` blocks that violate policy, or JS patterns that inject inline styles in violation of CSP. All styling in external CSS. Hardened security headers are expected (verified by automated tests in this repo).
- **RBAC / consent / audit:** enforce role-based access, explicit consent flows where the product requires them, and append-only/auditable records as designed. Never bypass authorization, consent gates, or audit hooks to “make it work”.
- **Decision-support only:** no autonomous prescribing, diagnosis, refill approval, or booking finalized as a clinical act without the human-in-the-loop workflows implemented. Marketing and UI copy must remain clear and must not imply autonomous clinical decision-making.
- **No selling patient data / no ads.**
- **No unapproved government/ABDM/certification claims** unless you have written authorization and auditable documentation.
- **Quality gate before any release promotion:** from `khai-hospital-os/`:
  - `python -m compileall -q khai_hospital tests`
  - `python -m unittest discover -s tests -v`  
  E2E (Playwright) must remain **zero browser console errors** and **no HTTP ≥ 400** in UI flows. If anything fails, fix or roll back—do not ship.

## Environments (recommended)
Maintain at least **dev**, **staging**, and **production** with separate secrets and databases.
- **Dev:** local only, may use `KHAI_SEED_DEMO` only if you understand exposed demo credentials behavior; never point dev secrets at prod data.
- **Staging:** production-like TLS termination, same WSGI/reverse-proxy shape, seeded/synthetic data only, run full test suite + manual smoke before prod deploy.
- **Production:** locked-down access, monitored, backed up, no demo seed unless there is an explicit temporary business need and risk is accepted and documented.

## Environment & secrets (detailed)
Configure via environment variables or your secret manager (Kubernetes Secrets, cloud secret store, Vault, etc.). **Never** commit secrets, `.env` with real values, or private keys.

| Variable / concern | Guidance |
|---|---|
| `KHAI_JWT_SECRET` | **Required in production.** Use a high-entropy random value (e.g. 32+ random bytes, base64/hex from a CSPRNG). Rotate with a planned procedure (rotation may invalidate existing sessions/tokens depending on implementation—communicate downtime/rehydration). Restrict read access to the runtime user only. |
| `KHAI_DB_PATH` (or documented default) | **Persistent** path on durable storage (not ephemeral container layer unless a named volume is guaranteed). Use a dedicated directory with correct OS permissions. Plan for file locks/concurrency only if the app is single-writer by design; scale horizontally only if the architecture supports it (verify in code/docs). |
| Demo / seed flags (`KHAI_SEED_DEMO` and similar) | **Off in production.** If turned on temporarily, treat as a security incident risk: demo accounts/codes/PINs may be published in docs—remove immediately after use. |
| `KHAI_HOST` / `KHAI_PORT` | Bind to loopback/private interface when behind a reverse proxy (common: `127.0.0.1:8080`). Do not expose the raw WSGI port to the public internet without TLS and firewall rules. |
| `KHAI_ENABLE_HSTS` | Enable **only** when HTTPS is correct end-to-end (valid cert, no HTTP-only internal clients that break, HSTS preload not claimed unless you meet preload requirements). In production the app requires `KHAI_HSTS_REQUIRE_HTTPS_ASSUMED=1` when enabled. Misuse can lock browsers to HTTPS. |
| `KHAI_DEFAULT_REGION` / region/profile envs | Set intentionally per deployment; ensure UI/legal text matches actual capabilities. Do not imply certifications (ABDM/government) you do not have. |
| Payment providers / public origin (if enabled): `STRIPE_*`, `RAZORPAY_*`, `KHAI_PUBLIC_BASE_URL` (or legacy `PUBLIC_BASE_URL`), webhook secrets | Store in secret manager. `KHAI_PUBLIC_BASE_URL` must be the exact public HTTPS origin used in callbacks/redirects and for `/.well-known/security.txt` Canonical/Policy. Configure webhook endpoints in provider dashboards; verify signature validation is enforced. Test with provider test/sandbox modes in staging first. Rotate keys on staff changes or suspected exposure. |
| Timezone | Run host/app in a consistent timezone; prefer **UTC** for logs and audit timestamps. Document any local-time display rules for clinicians/patients. |

**Secret handling checklist:**
- Use different secrets per environment.
- Limit who can read production secrets (least privilege).
- Audit secret access where your platform supports it.
- Have a break-glass rotation procedure documented offline.

**`.env.example`:** keep redacted placeholders only; copy into your deployment system—not into git history with real values.

## Runtime & deployment (detailed)
- **Process model:** run under a **production WSGI server** (examples: Gunicorn, Waitress on Windows). Do not use Flask’s built-in dev server in production.
- **Reverse proxy:** place Nginx, IIS, Caddy, or cloud load balancer in front for TLS termination, HTTP/2 or HTTP/3 as desired, request size limits, and static file serving if you choose to offload. Forward headers only from trusted proxies; configure app/proxy consistently for client IP if used in audit/rate logic.
- **Static files:** paths include `/static/*` and portal assets as shipped. Ensure MIME types are correct and that caching headers are safe (avoid caching HTML in a way that breaks auth flows if applicable). Verify no mixed content (all subresources over HTTPS).
- **TLS:** use modern TLS (disable obsolete protocols/ciphers per your org policy). Automate certificate renewal (Let’s Encrypt/ACME or enterprise CA). Monitor expiry.
- **Concurrency:** match worker/thread counts to CPU/RAM and expected load; test under realistic concurrent portal + staff usage.
- **Health checks:** define an HTTP health/readiness check for orchestrators/load balancers (use existing health endpoints if present). Do not expose sensitive internals in health responses.
- **Logging:** ship structured logs to a central system if possible. Log authentication failures, authorization denials, webhook failures, and export/download events at appropriate levels—without logging secrets or unnecessary PHI in plaintext where avoidable.
- **Filesystem:** ensure the app user can read/write the SQLite/DB directory and any temp/report directories. On Windows/IIS scenarios, document the service account and permissions explicitly.

## Data, privacy, backups (detailed)
- **Backups:** schedule automated backups of the database file(s) and any uploaded/report artifact storage. Store backups encrypted at rest and test **restore drills** quarterly (or per risk). Document RPO/RTO targets.

### Quarterly restore drill (recommended evidence)

Run this in staging first; never restore over a live database while the app is running. Declare your site's RPO/RTO targets in the environment (`KHAI_DR_RPO_MINUTES`, `KHAI_DR_RTO_MINUTES`, `KHAI_DR_DRILL_REPORT_PATH`) — the software does not invent or commit recovery objectives for you.

```bash
# 1. Take a WAL-consistent backup
python -m khai_hospital.cli backup-db --output /secure/backups/khai-YYYYMMDD.db

# 2. Run a staged, verified restore drill into an isolated target and write the report
python -m khai_hospital.cli drill-restore \
  --source /secure/backups/khai-YYYYMMDD.db \
  --target /secure/drill/khai_drill.db \
  --report /secure/backups/dr_drill_report.json \
  --backup-created-at 2026-12-23T09:00:00Z

# 3. Check the recorded evidence against your declared targets (exit 0 = evidenced, 2 = not yet)
python -m khai_hospital.cli dr-readiness

# 4. For a real production restore: stop the app first, then restore explicitly
python -m khai_hospital.cli restore-db \
  --source /secure/backups/khai-YYYYMMDD.db \
  --target /var/lib/khai-hospital-os/khai_hospital.db --force

# 5. Restart the app and run verify-audit plus the smoke checklist below
```

The drill report records the source SHA-256, `integrity_check`, audit-chain validity, measured RPO (basis labelled), and measured staged-restore time, and appends `dr_restore_drill_completed` to the drill DB's hash chain. `/api/admin/readiness` (admin-only) reports `ha_dr` as `evidenced` only when targets are configured, the drill passes, and both measured values meet the targets. This is local drill evidence only — not HA/failover/replication, an end-to-end service-RTO measurement, or independent assurance. See `docs/DR_DRILL_EVIDENCE.md` for exact fields and remaining gaps.

- **Retention:** align with your legal basis and retention policy. Use in-app/admin retention tools only as designed and with audit trails. Do not delete data required for legal hold.
- **Minimization:** only collect/store fields needed for the documented workflows.
- **No PHI resale, no advertising use.** Contractually and technically prevent secondary use.
- **Access:** restrict database file access to the application service account and break-glass admins only.

## Security hardening checklist (operator)
- Patch OS, Python runtime, and dependencies on a regular cadence; subscribe to security advisories for critical libs (Flask, JWT, DB drivers, PDF/libs).
- Firewall: allow only 80/443 (and SSH/admin from bastion/VPN). Block direct access to app ports from the internet.
- Secrets rotation: schedule and after any suspected compromise or staff offboarding.
- Admin surfaces: restrict to trusted networks/VPN where feasible; enforce strong auth and MFA at the IdP/VPN layer if used.
- Rate limiting / abuse: app-level `Flask-Limiter` limits staff/portal login, password change and exports by default (`KHAI_RATE_LIMIT_DEFAULT`). With multiple workers/instances set `KHAI_RATE_LIMIT_STORAGE_URI` to a shared Redis store, and still consider WAF/reverse-proxy limits for login and public endpoints.
- Monitoring: alert on spikes in 401/403, 5xx, webhook signature failures, and unusual PDF/export volume.
- Identity hygiene: local scrypt staff accounts (legacy PBKDF2 hashes upgraded on login) remain the fallback; password rotation revokes all other sessions by bumping `token_version`, and `/api/admin/identity/revoke-sessions` is available on offboarding or suspected compromise. `KHAI_ENV=production` refuses `KHAI_SEED_DEMO=1`. If running scheduled agent sweeps, issue a short-TTL `agents:run`-only service identity via `/api/admin/identity/service-identities`, store the token in your secret manager, and revoke on rotation (`docs/ENTERPRISE_IDENTITY_AND_SERVICE_IDENTITIES.md`). Setting `KHAI_SSO_ENABLED=1` or `KHAI_SCIM_ENABLED=1` does **not** enable OIDC/SAML/MFA/SCIM 2.0; `sso_scim` stays `not_yet_evidenced`.
- Multi-site scoping (G-16): assign explicit per-user site scopes via `/api/admin/tenancy/scope` and optional `KHAI_IDP_GROUP_SITE_MAP`. Existing staff receive all active sites on upgrade—narrow them before multi-site rollout. `X-Site-Code` selects one in-scope site. The PHI-free `/api/admin/tenancy/rollup` is aggregate only. This is one SQLite appliance with in-app row-level scoping: **not cryptographic tenant isolation**, per-tenant encryption keys, or physical separation (`docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md`).
- Observe-only evaluation (N-05): set `KHAI_SHADOW_MODE=1` with a separate `KHAI_SHADOW_DB_PATH` on an existing replica/staging copy. All clinical writes are blocked (`403 shadow_mode_read_only`); `/api/shadow/sweep` opens the source DB read-only (`mode=ro`, `query_only=ON`), verifies its SHA-256 before/after, and queues PHI-free proposals in an isolated hash-chained DB. Collect 30–60 days of human acceptance/override data before enabling any human-signed actions. Shadow mode is not a substitute for production access control.
- After upgrades: re-run `compileall` + full `unittest discover -s tests -v` in `khai-hospital-os` before promoting to production.

## Patient Portal & consumer flows (detailed)
- **Portal credentials:** access codes/PINs are sensitive. Issuance, reset, and revocation are staff-controlled per product rules. **Never** publish demo credentials in production; disable demo seed flags.
- **Sessions/tokens:** honor short-lived session behavior as implemented; advise users to sign out on shared devices. Ensure HTTPS so cookies/tokens are not exposed in transit.
- **Entitlements:** plan/feature gating is enforced in code paths—verify in staging with real plan configurations before charging. Billing/provider webhooks must be idempotent and verified (signature + source).
- **Communications:** any SMS/email/notification integrations you add later must be consent-aware and logged appropriately (not implemented here unless present—verify).
- **Clinical boundaries:** “Internet hospital”, follow-up requests, refill requests, symptom check-ins, etc., are **human-reviewed workflows** per constraints. Do not market as autonomous diagnosis/treatment. Display safety messaging consistently (emergency guidance) as in the product.

## Reference catalog & Stakeholders/MR hub (operational guardrails)
- **Licensing/provenance first:** only import WHO EML/EMLvet, USDA FoodData Central, or any third-party dataset from files you are permitted to use; record source version, license note and importer. Do not scrape DrugBank, Drugs.com, MedIndia, or copy licensed CPT/ICD/catalog content.
- Reference search/orders remain decision-support: verify provenance badges on linked medication orders; “Unlinked ref” requires human review. Never market the catalog as autonomous prescribing or a certified drug database.
- **MR hub:** log MR engagements and conflict-of-interest disclosures in the portal; retain the hash-chained audit trail. Incentives are only for the approved non-prescribing behaviors in `COMPLIANT_METRICS`; metric/kind/points are server-derived and client overrides are rejected.
- **No kickbacks:** do not add per-prescription, per-recommendation, or prescribing-volume rewards, and obtain jurisdictional legal/compliance sign-off on any recognition program and disclosure policy before go-live.
- Details: [`docs/DRUG_REFERENCE_AND_STAKEHOLDER_HUB.md`](docs/DRUG_REFERENCE_AND_STAKEHOLDER_HUB.md).

## Integrations (HL7, DICOMweb, webhooks) — operational notes
- Validate message sizes and timeouts at the proxy. Use allowlists for source IPs where feasible.
- Store integration secrets (shared keys, webhook secrets) in secret manager; rotate per policy.
- Monitor dead-letter/retry behavior if implemented; alert on sustained failures.
- Test with synthetic PHI-free data in staging; ensure logs do not leak full message bodies unnecessarily.

## Observability & incident response (minimum)
- Centralize logs (app + reverse proxy). Retain per policy.
- Metrics: at minimum track request rate, latency, error rate, and resource usage (CPU/RAM/disk). If Prometheus endpoints exist, secure them (network policy/auth) as appropriate.
- Incident runbook: who to page, how to revoke secrets, how to disable public portal temporarily (maintenance page), how to restore from backup.
- Post-incident: review audit logs for affected principals/resources; document timeline.

## Before go-live (smoke test checklist)
- [ ] HTTPS valid certificate; HTTP redirects to HTTPS; HSTS only if intended (set `KHAI_HSTS_REQUIRE_HTTPS_ASSUMED=1` in prod when enabling).
- [ ] `GET` health/meta endpoints return expected results over HTTPS.
- [ ] Staff login works; RBAC denies cross-role actions as expected (spot check).
- [ ] Patient portal: login, view summary, submit a safe test check-in/request flow in staging data—verify audit entries exist.
- [ ] PDF/report downloads succeed; files open correctly.
- [ ] Static assets and portal load with **no CSP violations** in browser console.
- [ ] Billing/storefront (if enabled): sandbox purchase → entitlement reflected → webhook verified (staging).
- [ ] Backups: at least one successful restore test completed recently.
- [ ] Monitoring/alerts firing on a test condition.

## Change management & releases
- Deploy from a tagged Git commit. Record the commit SHA in release notes.
- Run full test suite in CI or on the release host before deploy.
- Use a rollback plan (previous artifact + DB migration compatibility notes). Prefer backward-compatible migrations.
- After deploy: run smoke checklist above and watch error rates for 15–60 minutes.

## Compliance & legal reminders (you own these)
- Determine whether your use case requires medical device/SaMD registrations, data protection registrations, breach notification processes, and local health-data laws. This repo does **not** grant compliance.
- Provide end users with Privacy Policy, Terms, and any required notices; ensure they match actual data flows (including any third-party processors/payment providers).
- If you make interoperability claims (FHIR/HL7 profiles), validate against real partner requirements.