# Security Hardening Baseline

> **Honesty notice:** These are in-product, inspectable controls. They are **not** independent assurance, certification, regulatory clearance, or endorsement. External VAPT/SOC 2/ISO 27001, live IdP/MFA/SCIM federation, and signed DPIA/BAA/DPA remain `not_yet_evidenced` (`docs/EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md`).

## Implemented controls

| Area | Control | Implementation / inspection |
| --- | --- | --- |
| Password storage | New credentials use memory-hard `scrypt` (`N=16384`, `r=8`, `p=1`, 16-byte salt, 32-byte derived key). Legacy `pbkdf2_sha256$200000$…` hashes remain verifiable and are transparently upgraded on successful login. Passwords are capped at 1024 UTF-8 bytes to bound hashing work. | `khai_hospital/security.py` (`hash_password`, `verify_password`, `needs_password_rehash`) |
| Login abuse | Per-IP (`10/min`) and per-account (`10/min`, keyed by SHA-256 of submitted username) throttling; constant-work scrypt path for unknown, inactive, or IdP-managed accounts; PHI-free `staff_login_failed` audit entries that never write unknown usernames verbatim. | `khai_hospital/app.py` (`login`, `_login_account_key`, `_audit_auth_event`) |
| Staff JWT binding | HS256 staff tokens carry `iss=khai-hospital-os`, `aud=khai-hospital-os-staff`, `scope=staff_access`, `tv`, `iat`, `exp`, `jti`. `decode_jwt` requires all of these and rejects portal-session tokens signed with the same secret. `token_version` mismatch returns `session_revoked`. | `khai_hospital/security.py`, `khai_hospital/patient_portal.py` |
| Password rotation | `/api/auth/change-password` requires 12–1024 characters, rejects IdP-managed accounts, verifies the current password, bumps `token_version` (revoking other sessions), audits `password_rotated`, and returns a fresh bound JWT for the rotating client. Admin/CLI account provisioning also enforces 12–1024 characters and bumps `token_version` when rotating an existing account. | `khai_hospital/app.py`, `khai_hospital/cli.py` |
| Append-only audit | SHA-256 hash chain (`audit_log`, `shadow_audit`) plus SQLite `BEFORE UPDATE`/`BEFORE DELETE` triggers that `ABORT` any in-DB modification or deletion (migration `0022_append_only_audit_triggers`). Hash-chain verification remains independent of the triggers. | `khai_hospital/db.py`, `khai_hospital/shadow.py`, `khai_hospital/security.py` |
| Request boundaries | Default `MAX_CONTENT_LENGTH` lowered from 512 MiB to 64 MiB (operator-overridable up to 1 GiB); strict self-only CSP (`style-src 'self'`, no inline scripts/styles, `connect-src 'self'`); `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `COOP`, `CORP`, `X-DNS-Prefetch-Control`, `Origin-Agent-Cluster`; `no-store` on `/api/`, `/fhir/`, `/portal`, `/metrics`, `/readyz`, `/healthz`; `X-Robots-Tag: noindex, nofollow`; generic 500 error handler and non-leaking `/readyz` responses; Flask secret/cookie flags set even though authentication is bearer-JWT only. | `khai_hospital/config.py`, `khai_hospital/app.py` |
| Production fail-closed | `KHAI_ENV=production` requires environment/vault-sourced `KHAI_DATA_KEY`, `KHAI_JWT_SECRET` (>= 32 bytes), `KHAI_PAYMENT_WEBHOOK_SECRET` (>= 32 bytes), and refuses `KHAI_SEED_DEMO=1` so demo credentials cannot be seeded live. | `khai_hospital/config.py` |
| Payment webhooks | Native Stripe/Razorpay HMAC-SHA256 verification, bounded header size and v1 signature count, no short-circuit comparison, replay tolerance, `event_id` dedupe, amount/currency/provider/order/session binding; admin reconciliation stays read-only. | `khai_hospital/billing.py`, `docs/PAYMENT_GATEWAY_INTEGRATIONS.md` |
| Supply-chain / static checks | CI runs `pip-audit` on `requirements.txt` (one explicitly tracked temporary ignore for unfixed upstream Pillow CVE with rationale), high-severity/high-confidence `bandit` SAST, CodeQL security-extended analysis, Dependabot updates, and a digest-pinned Docker base image. These are build-time hygiene checks, not external assurance. | `.github/workflows/khai-hospital-os-ci.yml`, `.github/workflows/codeql.yml`, `.github/dependabot.yml`, `Dockerfile`, `requirements.txt` |

## Operator checklist

1. Set `KHAI_ENV=production` with strong secrets from a vault; do **not** set `KHAI_SEED_DEMO=1`.
2. Terminate TLS in front of the app, then set `KHAI_ENABLE_HSTS=1`, `KHAI_HSTS_REQUIRE_HTTPS_ASSUMED=1`, and an explicit `KHAI_PUBLIC_BASE_URL` + `KHAI_SECURITY_CONTACT`.
3. Use a shared Redis or equivalent `KHAI_RATE_LIMIT_STORAGE_URI` so per-IP and per-account limits apply across multiple workers; the default `memory://` backend is per-process.
4. On suspected credential compromise, use `/api/admin/identity/revoke-sessions` (global `token_version` bump) and rotate affected passwords; on service-identity exposure, revoke via `/api/admin/identity/service-identities`.
5. Keep append-only audit backups/WORM escrow off the appliance; SQLite triggers protect against in-DB edits, not against an actor with raw file/disk write access. `GET /api/audit/verify` independently verifies the hash chain.

## Unchanged boundaries

- No autonomous clinical actions, OCR/image interpretation, or medication order creation/modification; drafts, requests, tasks, and proposals remain human-review-only.
- No external browser fetches; CSP `connect-src 'self'` and `style-src 'self'` remain strict.
- No certification, endorsement, or regulatory clearance claims; `sso_scim`, `third_party_assurance`, `ha_dr`, `terminology_conformance`, and `accessibility_conformance` remain `not_yet_evidenced`.
