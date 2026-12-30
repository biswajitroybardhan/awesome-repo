# B2B Sales Readiness, Demo Requests & Buyer Evidence

Owner: **Biswajit Roy Bardhan / KHAI**

This document describes the in-product sales-readiness layer added to KHAI Hospital OS so hospital executives, clinical champions, procurement, and integration leads can evaluate and buy without weakening clinical safety or privacy guarantees.

## 1. Ethical commercial boundary (unchanged)

- Revenue comes from B2B hospital/clinic SaaS subscriptions, integration engineering, and support SLAs.
- No patient-data resale, no advertising, no third-party model training on patient records.
- Clinical outputs are decision support only. Every order, diagnosis, dispense, and booking action requires explicit human sign-off/confirmation.

## 2. Public demo / pilot request capture

Public landing page section: **“Book a 90-day hospital pilot / live demo”**.

Endpoint:

```
POST /api/sales/demo-request
```

Fields: `organization`, `contact_name`, `contact_email`, `country`, `role_title`, `bed_count`, `interests[]`, `message`, `source`, explicit checkbox consent in UI.

Guarantees:

- Business contact details only. The UI explicitly says **no patient data** should be submitted.
- Server validates email, organization/contact name, bed count, and allowed interest codes; unknown interests are dropped.
- Rate-limited (`8/hour` per IP) and audited as `sales_lead_created` with lead UID.
- Returns a lead UID for tracking and a clear next-step message.

Admin/coordinator pipeline endpoints:

```
GET  /api/sales/leads?status=new|contacted|qualified|pilot_scheduled|won|lost|spam
GET  /api/sales/leads.csv
POST /api/sales/leads/<lead_uid>/status   {"status":"qualified","note":"..."}
```

- Lead listing and status updates require staff RBAC (`admin` or `coordinator`).
- Status transitions are audited as `sales_lead_status_updated` with actor/role/region/from/to/note.
- `GET /api/sales/leads.csv` exports business contacts only (same RBAC as lead listing) for CRM import; no PHI columns exist.
- The demo form also captures optional business context: phone/WhatsApp, decision timeline, and current HIS/EMR/LIS.
- No PHI is stored in the sales lead table.

## 3. Buyer readiness / procurement evidence

Admin-only endpoint:

```
GET /api/admin/readiness
```

Returns a due-diligence snapshot with:

- Deployment posture (demo seed state, HSTS/CORS/rate limit/ABDM config, max body size, region).
- Security controls (self-only CSP, scrypt password hashing with legacy PBKDF2 upgrade, scope-bound staff JWT, Fernet field encryption, append-only hash-chain audit enforced by SQLite triggers, RBAC, consent-scoped portal).
- Readiness checks: production-safe flags, audit chain verification, rate limits, ABDM callback token (if enabled).
- Readiness score (`passed/total/percent`) — labelled **controls ready**, not overall product readiness.
- `evidence_gaps`: an explicit list of buyer capabilities (`sso_scim`, `site_tenancy`, `third_party_assurance`, `ha_dr`, `terminology_conformance`), each with a plain-language detail and `status`. `evidence_summary` counts `evidenced` vs `not_yet_evidenced`. `ha_dr` can become `evidenced` only when the operator declares RPO/RTO targets and records a passing staged restore drill (`docs/DR_DRILL_EVIDENCE.md`); it still does not imply HA/failover or independent assurance. `sso_scim` describes the in-app IGA/service-identity baseline (`enterprise_identity` in readiness; `docs/ENTERPRISE_IDENTITY_AND_SERVICE_IDENTITIES.md`) while remaining `not_yet_evidenced` until live OIDC/SAML/MFA/SCIM 2.0 are integrated and tested.
- Explicit commercial model and clinical-safety boundary statements.

Config checks passing is **not** independent assurance and is **not** a claim that multi-site SSO/tenancy has shipped. The UI renders gaps alongside passing checks. Backups use WAL-consistent `backup-db`; restores use the verified, staged `restore-db` CLI with a documented quarterly drill in `PRODUCTION_CHECKLIST.md`.

Secrets are never returned (`JWT_SECRET`, `DATA_KEY`, webhook/ABDM secrets are not exposed). The UI renders this in the **Plans & Licensing → Buyer Readiness & Procurement Evidence** card.

## 4. Pilot KPI export for executive decks

```
GET /api/pilot/metrics.csv
```

- Auth: staff roles (same as `/api/pilot/metrics`).
- CSV contains KPI values and 90-day pilot targets (`completeness`, `median review time`, `medication discrepancy resolution`, `internet follow-ups`, `clinician override rate`).
- In the UI, **Download pilot KPIs (CSV)** is available in the Plans & Licensing tab.

## 5. Presentation pack for B2B, government & hospital chains

Use [`B2B_GOVERNMENT_HOSPITAL_CHAIN_PITCH.md`](B2B_GOVERNMENT_HOSPITAL_CHAIN_PITCH.md) for:

- executive thesis and unique positioning,
- audience-specific messaging (hospital chain / government / clinic),
- major hurdles solved,
- 15-minute live demo script,
- slide deck outline,
- objection handling and discovery questions,
- proposal structure and language guardrails.

## 6. Suggested sales motion (no stone unturned)

1. **Landing page:** buyer selects hospital audience and submits demo request (no PHI).
2. **Follow-up:** admin/coordinator works the lead pipeline and advances status with audited notes.
3. **Discovery:** use buyer-readiness JSON/UI to answer security/procurement questions; run `GET /api/audit/verify` for hash-chain proof.
4. **Evaluation:** export pilot KPIs CSV and share the 90-day pilot playbook (`docs/PILOT_PLAYBOOK_AND_ROI.md`).
5. **Commercial:** use `docs/MONETISATION_AND_GO_TO_MARKET.md` and `docs/B2B_MSA_DPA_SLA_TEMPLATE.md`; clarify it is a template requiring local counsel.
6. **Technical validation:** HL7 v2 / FHIR R4 / DICOMweb workbench and ABDM adapter docs for integration leads.
7. **Closing:** subscription/PO activation via Plans & Licensing; enterprise add-ons and support SLAs via entitlements.

## 7. Trust guardrails

- Do not paste real patient cases into the public demo request form.
- Do not promise autonomous clinical decisions; the product is clinician-in-the-loop middleware.
- Do not weaken CSP (`style-src 'self'`), connect to third parties, or bypass RBAC/consent/entitlement/audit to accelerate a sale.
- Do not commit/push demo credentials or production secrets to source control.

## 8. Tests

`tests/test_hospital_os.py::HospitalOSTestCase::test_b2b_sales_leads_and_buyer_readiness` verifies:

- lead validation and PHI-free messaging,
- RBAC on lead listing/status and readiness,
- audited lead creation/status transitions,
- secret-free readiness output,
- role-scoped pilot KPI CSV export.

`tests/test_ui_e2e.py` verifies buyer-facing flows remain zero-console-error and HTTP-<400.
