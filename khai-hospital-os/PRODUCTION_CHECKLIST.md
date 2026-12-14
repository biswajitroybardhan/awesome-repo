# KHAI Hospital OS — Production checklist (owner-operated)

> **No automated publish is performed by this repo tooling.** An owner/operator must provision hosting, domains/DNS, TLS, accounts, secrets, backups, and legal compliance. Do **not** commit real secrets to git.

## Scope (what this covers)
- Flask web app: staff **Command Center** + **Patient Portal** (`/portal`), static assets under `khai_hospital/static/`.
- APIs include billing/storefront, portal, integrations (HL7/DICOMweb hooks as implemented), reporting/PDFs. Use only features you have validated for your jurisdiction and deployment.

## Non-negotiable product/engineering constraints (preserve)
- **CSP:** keep `style-src 'self'` (no inline styles). Do **not** add inline `style=` attributes or inline style blocks; keep styles in external CSS only. Hardened security headers are expected (verified by tests).
- **RBAC / consent / audit:** enforce role-based access, explicit consent flows where applicable, and append-only/auditable records as designed. Do not bypass checks.
- **Decision-support only:** no autonomous prescribing, diagnosis, refill approval, or booking finalized as a clinical act without human-in-the-loop workflows as implemented. UI/copy must remain clear.
- **No selling patient data / no ads.**
- **No unapproved government/ABDM/certification claims** unless you have written authorization and documentation to support them.
- **Quality gate before release:** run from repo root of `khai-hospital-os`:
  - `python -m compileall -q khai_hospital tests`
  - `python -m unittest discover -s tests -v`  
  E2E must remain **zero browser console errors** and **no HTTP ≥ 400** in UI flows (Playwright E2E included). Do not ship if tests fail.

## Environment & secrets (minimum)
Configure via environment (or your process manager/secret store). Never hardcode secrets.

| Variable / concern | Guidance |
|---|---|
| `KHAI_JWT_SECRET` | **Required in production.** Strong random secret (e.g. 32+ bytes, high entropy). Rotate carefully (invalidates sessions/tokens as designed). |
| Database path (`KHAI_DB_PATH` or app default) | Use a **persistent** volume/path on the host. Plan backups (files/DB). Confirm correct path per deployment docs in repo if present. |
| Demo / seed flags | Set demo/seed **off** in production unless you explicitly need a temporary demo (and understand exposed demo access codes/PIN behavior if enabled). |
| Host/port binding | Bind appropriately behind a reverse proxy (avoid exposing dev server directly to the public internet in an unsafe way). |
| HTTPS | **Terminate TLS at a reverse proxy or platform TLS.** Set secure cookie/JWT expectations consistent with HTTPS. Consider `KHAI_ENABLE_HSTS` only when HTTPS is correct end-to-end (see app/config behavior). |
| Payment / webhook secrets | Only if you enable paid flows: configure provider keys/webhook signing secrets in secret store; validate webhook verification behavior. |
| Regional/compliance toggles | Set region/profile settings intentionally; do **not** imply certifications you do not hold. |

Use `.env.example` in this folder as a **redacted template** (copy to your secure env management; do not commit populated `.env`).

## Runtime / deployment (recommended shape)
- Run under a production WSGI server (e.g. Gunicorn/Waitress on Windows) **behind** Nginx/IIS/reverse proxy with TLS.
- Serve static files either through the app as currently structured or via reverse proxy rules consistent with paths (`/static/...`, `/portal`). Verify no mixed-content and correct `Content-Security-Policy` headers remain intact.
- Set correct `X-Forwarded-*` / client IP handling only if your proxy sets them securely (affects audit/rate limits if implemented).
- Timezone/locale: align server time (UTC recommended) for logs/audit timestamps.

## Data, privacy, backups
- Back up the database and any file storage used (on a schedule; test restores).
- Define retention aligned to your legal basis; use in-app/admin retention tools only as designed and audited.
- **No PHI resale, no advertising use** of patient data.

## Security hardening checklist (operator)
- Rotate secrets on a schedule or after incidents; restrict access to env/secrets.
- Restrict network exposure (firewall/VPC). Lock down admin endpoints to trusted roles/networks where appropriate.
- Monitor logs for auth failures, webhook errors, and unusual export/download activity.
- After upgrades: re-run compileall + full unittest suite (incl. E2E) before promoting.

## Patient Portal / consumer flows (reminders)
- Portal access codes/PINs are sensitive; issuance/revocation is a staff-controlled process per product rules. Do not publish demo credentials in production.
- Entitlements/features are plan-gated in code; verify billing/provider integration in staging before charging real users.
- “Internet hospital”/tele-follow-up style features remain **human-reviewed** workflows per constraints—do not market as autonomous care.

## Before go-live (smoke)
- Health/metadata endpoints respond over HTTPS.
- Login (staff) and portal login flows work with production secrets.
- One end-to-end happy path per critical workflow you sell/support (documented runbook).
- PDF/report downloads and static assets load (no CSP violations in browser console).
- Confirm no console errors and no unexpected 4xx/5xx in manual smoke on key pages.

## Out of scope for this repository
- Purchasing domains, DNS, certificates, cloud accounts, payment merchant onboarding, app store accounts, or signing keys. Those are owner responsibilities.