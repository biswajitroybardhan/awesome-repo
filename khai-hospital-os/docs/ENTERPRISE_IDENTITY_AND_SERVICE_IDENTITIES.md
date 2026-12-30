# G-15 / G-17: Enterprise Identity Hooks & Scoped Service Identities

> **Honesty notice:** This is an **in-app enterprise-identity baseline**, not live enterprise SSO or SCIM 2.0. Local scrypt staff passwords (legacy PBKDF2 upgrade path) and scope-bound self-issued HS256 staff JWTs remain the authentication path. No OIDC/SAML protocol exchange, MFA enforcement, live SCIM 2.0 endpoint, external IdP call, or independent IGA/VAPT assurance is implemented. Consequently `sso_scim` remains `not_yet_evidenced` in `/api/admin/readiness` even when planning flags are set. Browser CSP (`style-src 'self'`, no inline scripts/styles, `connect-src 'self'`) and all clinical safety boundaries are unchanged.

## Shipped components

| Component | Purpose |
| --- | --- |
| `khai_hospital/identity.py` | Scoped, expiring service identity issuance/authentication/revocation; IdP-style provision/deprovision hooks with group→role mapping and HMAC-hashed external IDs; staff JWT session revocation; aggregate identity evidence; PHI-free identity audit CSV. |
| `khai_hospital/db.py` | Additive `users` columns (`identity_provider`, `external_id_hash`, `idp_groups_json`, `token_version`, `idp_deprovisioned_at`), partial unique index on `(identity_provider, external_id_hash)`, and `service_identities` table. Existing installations migrate in place. |
| `khai_hospital/security.py` | JWT `tv` (token version) claim enforced by `require_roles`; `require_staff_or_service("agents:run", ...)` decorator that keeps `g.user` unset for service identities. |
| `khai_hospital/config.py`, `.env.example` | SSO/SCIM planning flags, `IDP_GROUP_ROLE_MAP`, `SERVICE_IDENTITY_TTL_MINUTES` (1–1440, default 60). No new Python dependencies. |
| `khai_hospital/app.py` | Admin-only endpoints listed below; `/api/agents/sweep` accepts either a human staff JWT or a scoped `agents:run` service token. |
| `khai_hospital/sales.py` | `/api/admin/readiness` includes `enterprise_identity` and four `identity_*` checks; `sso_scim` gap detail reflects the baseline honestly. |
| `tests/test_hospital_os.py` | `EnterpriseIdentityTests` (5 tests) covering token hashing/scope/expiry/revocation, human-authoritative API denial, local fallback, session revocation, IdP group mapping/deprovisioning, RBAC, and PHI-free evidence/CSV. |

## Admin-only endpoints (all require staff JWT with role `admin`)

| Endpoint | Effect |
| --- | --- |
| `GET /api/admin/identity/evidence` | Aggregate, PHI-free identity evidence and explicit `limits`; never claims live SSO/SCIM. |
| `GET /api/admin/identity/audit.csv` | Identity lifecycle audit export (`staff_login`, provisioning/deprovisioning, session revocation, service identity issue/use/revoke). Metadata only — no PHI, password hashes, or tokens. |
| `POST /api/admin/identity/service-identities` | Issue a scoped, expiring service identity (`name`, `scopes: ["agents:run"]`, optional `ttl_minutes`). Plaintext token returned **once**; only its SHA-256 digest is stored. |
| `GET /api/admin/identity/service-identities` | List metadata (no token or digest). |
| `POST /api/admin/identity/service-identities/<id>/revoke` | Immediately invalidate a service identity; appends `service_identity_revoked`. |
| `POST /api/admin/identity/provision` | SCIM-style JIT lifecycle hook: `external_id`, `username`, `display_name`, `groups`, optional `role`, `department`, `identity_provider`. Role is validated against `ROLES` and must match `IDP_GROUP_ROLE_MAP` when groups map. External IDs are HMAC-SHA256 hashed with `JWT_SECRET`, never stored raw. IdP-managed accounts get no local password (`idp_managed_no_local_password`). |
| `POST /api/admin/identity/deprovision` | JML leaver hook: deactivates account, bumps `token_version` to revoke outstanding JWTs, appends `idp_user_deprovisioned`. |
| `POST /api/admin/identity/revoke-sessions` | Bumps `token_version` for a `username` or `all_users: true`; offending JWTs fail with `401 session_revoked`. |

## Safety boundaries for service identities

- Allowed scope is exactly `agents:run` — triggering hospital-wide agent orchestration that **drafts proposals/tasks only**. Service identities never populate `g.user`, cannot sign orders, decide proposals, prescribe, dispense, book appointments, or reach any `@require_roles` admin/clinical endpoint.
- Tokens are prefixed `khai_svc_`, generated with `secrets.token_urlsafe(32)`, stored as SHA-256 digests, capped by `SERVICE_IDENTITY_TTL_MINUTES`, and every successful use appends an auditable `service_identity_used` entry under actor `svc:<name>`.
- Revocation and expiry are checked on every request against `active`, `revoked_at`, `expires_at`, and scope membership.

## Operator notes

1. Local staff accounts continue to work with no IdP configuration.
2. Set `KHAI_IDP_GROUP_ROLE_MAP` (JSON object of IdP group → KHAI role) before calling the provisioning hook. Unmapped roles or a client role that conflicts with group mapping are rejected (`400`).
3. Do **not** set `KHAI_SSO_ENABLED=1` or `KHAI_SCIM_ENABLED=1` as a claim of live federation; those flags are planning/config surfaces only and are reported as such in `identity_idp_config_honest`.
4. Rotate `KHAI_JWT_SECRET` only with a planned session invalidation; note that `external_id_hash` is keyed with it.

## Still not evidenced

OIDC/SAML federation and assertion signature verification, MFA enforcement, SCIM 2.0 `/Users` and `/Groups` protocol endpoints, external secret-manager-backed service-token rotation, and independent IGA/VAPT assurance. Buyer-facing truth remains `/api/admin/readiness` and `evidence_gaps`.
