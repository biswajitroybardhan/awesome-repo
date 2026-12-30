# G-19 — Control-to-evidence map (buyer questionnaire aid)

**Owner:** Biswajit Roy Bardhan / KHAI · **Status:** inspectable product/configuration mapping, not independent assurance.

> **Rule of truth:** `/api/admin/readiness` and `/api/admin/control-evidence-map` are authoritative at runtime. This document is a human-readable companion. A passing config check is **not** VAPT, SOC 2, ISO 27001, DPIA, or regulatory clearance. No certification, endorsement, or guaranteed clinical outcome is claimed.

## How to use this map
For each security/clinical-governance questionnaire item, find the control ID below, inspect the named file or endpoint, and quote the **limitations** column alongside the evidence. Never strip the limitation text.

| ID | Domain | Control | Inspectable evidence | Status at runtime | Honest limitations |
|---|---|---|---|---|---|
| C-01 | Clinical governance | Versioned intended-use boundary; non-autonomous decision support | `khai_hospital/intended_use.py`, `GET /api/governance/intended-use`, `docs/CLINICAL_GOVERNANCE_AND_INTENDED_USE.md` | `implemented_in_app` | Draft for local clinical governance ratification; not FDA/EU MDR clearance. |
| C-02 | Clinical governance | Human review/sign-off with rationale, basis, qualification and override telemetry | `khai_hospital/governance.py`, `POST /api/proposals/<uid>/decision`, `GET /api/governance/oversight-evidence`, `GET /api/governance/human-factors`, `GET /api/audit/verify` | `implemented_in_app` | In-product evidence only; no independent committee chair or external audit. |
| C-03 | Patient safety | Patient-explicit appointment slot confirmation; no agent booking | `khai_hospital/patient_portal.py`, `static/portal.js`, `tests/test_ui_e2e.py` | `implemented_in_app` | Local-only capacity (not a live EMR calendar); no silent booking or slot substitution. |
| C-04 | Access control | RBAC, minimum-necessary consent/entitlement, scoped portal tokens | `khai_hospital/security.py`, `khai_hospital/patient_portal.py`, RBAC/consent tests | `implemented_in_app` | Local scrypt passwords (legacy PBKDF2 upgrade) and scope-bound JWT; no MFA/IdP federation (C-12). |
| C-05 | Auditability | Append-only SHA-256 hash-chained audit log | `GET /api/audit`, `GET /api/audit/verify`, readiness `audit_chain` | `implemented_in_app` | Local appliance log; no WORM storage or independent escrow. |
| C-06 | Cryptography | Fernet field encryption; env/vault-sourced production secrets | readiness `secrets_source`, `webhook_secret`; `.env.example` | `config_dependent` | No HSM/KMS envelope encryption or per-tenant keys. |
| C-07 | Browser security | Strict self-only CSP; no inline scripts/styles or external browser fetches | `GET /` CSP header, `tests/test_ui_e2e.py` | `implemented_in_app` | Browser-side controls only. |
| C-08 | Transport & abuse | HSTS behind trusted TLS, explicit CORS allowlist, rate limiting | readiness `https_hsts`, `cors_locked`, `rate_limit`; `PRODUCTION_CHECKLIST.md` | `config_dependent` | TLS/DNS/certs are operator-provisioned. |
| C-09 | Continuity | Backup, integrity-checked staged restore, declared RPO/RTO + drill | `python -m khai_hospital.cli drill-restore` / `dr-readiness`, readiness `dr_readiness`, `docs/DR_DRILL_EVIDENCE.md` | `config_dependent` | No HA/failover/replication/PITR/load-tested RTO; `ha_dr` stays `not_yet_evidenced` until a real operator drill report exists. |
| C-10 | Multi-site tenancy | Org→chain→site→ward hierarchy, fail-closed scopes, PHI-free rollup | `GET /api/admin/tenancy/hierarchy`, `/rollup`, `/evidence`, `docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md` | `implemented_in_app` | Single SQLite appliance with row-level scoping; not cryptographic tenant isolation or per-tenant keys. |
| C-11 | Safe evaluation | Observe-only shadow mode, read-only source DB, zero clinical actions | `GET /api/shadow/status`, `/api/shadow/audit/verify`, `docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md` | `implemented_in_app` | Evaluation sandbox; 30–60 day local acceptance/override evidence still required. |
| C-12 | Enterprise identity | OIDC/SAML SSO, MFA, SCIM 2.0, JIT provisioning + live IdP test | `GET /api/admin/identity/evidence`, `docs/ENTERPRISE_IDENTITY_AND_SERVICE_IDENTITIES.md` | `not_yet_evidenced` | IGA hooks and scoped service identities exist; no live federation/MFA/SCIM protocol. |
| C-13 | Independent assurance | VAPT, SOC 2 Type II / ISO 27001, signed DPIA, executed BAA/DPA | `SECURITY.md`, readiness `third_party_assurance` | `not_yet_evidenced` | No independent audit report, penetration test, or certificate held in this repo. |
| C-14 | Standards & terminology | Terminology server, US Core/SMART conformance, CapabilityStatement | readiness `terminology_conformance`, `docs/INTEROPERABILITY_CONFORMANCE_MATRIX.md` (draft) | `not_yet_evidenced` | Message/fixture support only; no terminology server binding or conformance test. |
| C-15 | Vulnerability handling | Disclosure contact, `security.txt` Canonical/Policy, CRA Art. 14 runbook | `GET /.well-known/security.txt`, readiness `security_contact`, `security_public_base_url`, `docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md` | `config_dependent` | Operational duty; not independent CRA conformity assessment. |

## Key boundaries (do not negotiate these away)
- No autonomous refill, dispense, prescribe, diagnose, or booking; drafts/proposals require named human sign-off.
- No PHI in sales/CRM exports, research telemetry, shadow queue, or chain rollups.
- `style-src 'self'`, `script-src 'self'`, `connect-src 'self'` must never be relaxed for demos or integrations.

## Machine-readable equivalent
`GET /api/admin/control-evidence-map` (admin RBAC, no PHI, no secrets) returns the same 15 controls with live check counts and linked `evidence_gaps` status, plus an explicit `notice` that product/configuration evidence is not independent assurance.
