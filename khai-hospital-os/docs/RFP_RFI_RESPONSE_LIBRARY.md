# G-21 — RFP / RFI Response Library

**Owner:** Sales Lead + Assurance Liaison (both still to be named)
**Status:** partial — inspectable requirement→evidence matrix and honest questionnaire answers shipped; tender pack, priced BOQ, SLA credits, GeM/DPGA artefacts remain owner/buyer-supplied.
**Authoritative statement:** `/api/admin/readiness` and its `evidence_gaps` field. This document is an internal drafting aid, **not** a completed tender submission, certification, independent assurance, legal advice, or commercial offer.

> **Honesty rule:** never copy a "Partial" or `external_not_yet_evidenced` row into a buyer answer as "Compliant / Yes" without the `claim_limit` beside it. No framework claim (HIPAA/GDPR/PDPA/PIPL/ISO 27001/SOC 2/ABDM/US Core/HISO) may be asserted without signed, jurisdiction-specific evidence held by the operator.

## What is implemented

- `khai_hospital/procurement.py` — frozen `rfp-matrix-v1` requirement matrix (13 rows across clinical safety, privacy, browser/API security, interoperability, identity, tenancy, assurance, resilience, accessibility, workforce, commercial).
- Each row resolves **live** readiness checks and evidence gaps at request time (no hardcoded requirement-ID status overrides):
  - `evidenced_in_product` — inspectable in-repo controls (with a claim limit)
  - `config_check_pending` — a live configuration check is currently failing
  - `external_not_yet_evidenced` — the mapped readiness gap (`sso_scim`, `third_party_assurance`, `ha_dr`, `terminology_conformance`) is still `not_yet_evidenced`
  - `partial_documented_not_certified` — driven by `gap_id: accessibility_conformance` + the frozen `partial_status` on RFI-11 (draft self-assessment only; no ACR/VPAT)
- Every export carries a PHI-free **build/config/schema fingerprint** (`khai_hospital/fingerprints.py`: `build_sha256`, `config_sha256`, `schema_current_version`) so a buyer can correlate the matrix with the exact build that produced it. This is a content digest, **not** a signed release attestation.
- Named **counsel/DPO review record** (`GET/POST /api/admin/procurement/counsel-review`, migration `0017_counsel_review`): `independent_legal_review` becomes `true` for `rfp-matrix-v1` only after a named human reviewer records an attested `reviewed_no_changes` or `reviewed_with_changes` outcome. Default is `not_reviewed` / `false`.
- `GET /api/admin/procurement/matrix` and `GET /api/admin/procurement/matrix.csv` (admin-only, PHI-free).
- CLI:
  ```powershell
  python -m khai_hospital.cli rfp-matrix --format json --output rfp-matrix.json
  python -m khai_hospital.cli rfp-matrix --format csv --output rfp-matrix.csv
  ```

## Requirement → evidence map (summary)

| ID | Area | Honest status driver | Key claim limit |
|---|---|---|---|
| RFI-01 | No autonomous clinical actions | in-product controls | Synthetic control self-check; not clinical certification or outcome guarantee |
| RFI-02 | Intended use + rationale/basis/override + committee governance evidence + audit | `audit_chain` | Local human governance software records only (ships `not_constituted`, zero clinical actions executed); not a hospital-appointed committee, accreditation, or FDA/EU MDR clearance |
| RFI-03 | Shadow mode, zero clinical actions | in-product controls | 30–60 days site acceptance/override data and named sign-off external |
| RFI-04 | No PHI in sales/CRM/board exports, encryption, consent | `audit_chain` | Signed DPIA/BAA/DPA and local legal review external |
| RFI-05 | Strict CSP, no inline/external fetches, RBAC, rate limits | `cors_locked` | Not a penetration-test result |
| RFI-06 | HL7 v2 / FHIR R4 / DICOMweb, 23 migrations, fixtures | `terminology_conformance` gap | Draft CapabilityStatement; not US Core/SMART/ABDM certified |
| RFI-07 | Enterprise SSO / MFA / SCIM 2.0 | `sso_scim` gap | Planning flags do not enable federation |
| RFI-08 | Org→chain→site→ward hierarchy + PHI-free rollup | `site_tenancy` caveat | Single SQLite appliance; not cryptographic tenant isolation |
| RFI-09 | VAPT, SOC 2 / ISO 27001, DPIA, SBOM, subprocessor list | `third_party_assurance` gap + `security_contact` | Self-checks/SBOM are not independent assurance |
| RFI-10 | RPO/RTO, restore drill, outage workflow | `ha_dr` gap | Drill becomes evidence only after operator targets + passing run; no HA/failover |
| RFI-11 | WCAG 2.1 AA / EN 301 549 / NHS DTAC | `accessibility_conformance` gap + `partial_status` | No ACR/VPAT or assistive-tech testing |
| RFI-12 | Role curricula, competency records, air-gap manifest | in-product controls | Internal training records; not clinical licences or signed ISO/VM |
| RFI-13 | Institutional CRM, TCO/ROI model, board dashboard | in-product controls | Assumption-driven planning, not validated ROI |

## Security questionnaire answer bank (use with claim limits)

1. **Does KHAI autonomously prescribe, dispense, approve refills, diagnose, or book appointments?** No. Proposals, drafts and suggested slots require named human review/sign-off; appointment slots require explicit patient confirmation. `tools/poc_harness.py` checks the control set on synthetic data; that is not a clinical study.
2. **Is patient data sold, used for advertising, or sent to third-party image/AI services?** No. Sales/CRM/board/pilot exports are business-contact or aggregate only; the browser has `connect-src 'self'` and no external fetches; images are not transmitted to external services. Signed DPA and local legal review remain external.
3. **How is PHI protected?** Fernet field encryption, scrypt password hashes (legacy PBKDF2-SHA256 hashes upgraded on login), scope-bound staff JWT, RBAC deny-by-default, per-caregiver consent scopes, append-only SHA-256 hash-chained audit enforced by SQLite triggers, strict self-only CSP. Not a substitute for VAPT, SOC 2/ISO 27001, or a signed DPIA (`third_party_assurance` is `not_yet_evidenced`).
4. **Do you support enterprise SSO/MFA/SCIM?** Not yet. `KHAI_SSO_ENABLED` / `KHAI_SCIM_ENABLED` are planning labels; live OIDC/SAML/MFA/SCIM 2.0 integration is not implemented (`sso_scim` is `not_yet_evidenced`).
5. **Is the platform certified for HL7/FHIR/US Core/SMART/ABDM or a terminology server?** No. Adapters, synthetic fixtures and a `draft`/`experimental` `GET /fhir/metadata` CapabilityStatement are structural groundwork only (`terminology_conformance` is `not_yet_evidenced`).
6. **What is your DR posture?** Operator-run WAL-safe backup, staged integrity-checked restore drill, and PHI-free paper-fallback markers with mandatory human reconciliation; no auto-replay, HA, or failover. `ha_dr` is evidenced only after operator-declared RPO/RTO plus a recorded passing drill.
7. **Is multi-site tenancy cryptographically isolated?** No. In-app org→chain→site→ward hierarchy with fail-closed `X-Site-Code` scoping and PHI-free aggregate rollup on a single SQLite appliance; not per-tenant keys or physical separation.

## Still required from the owner / buyer (not generated by this module)

- **Priced BOQ, commercial offer, tender pricing, SLA uptime credits, indemnities:** owner + legal/finance sign-off only. The repo's `PLANS` and `tco-model-v1` are planning assumptions, not a quotation.
- **GeM / DPGA / state e-procurement artefact packs:** require the bidder's registered entity details, GST/pan/company documents, OEM authorisations and portal uploads.
- **Reference packet / published case study:** requires a named buyer's written approval; no synthetic POC result may be presented as a hospital case study.
- **Completed security questionnaire / CAIQ / SIG / HIG / NHS DSP Toolkit / HISO 10029.1 responses:** require named Assurance Liaison + independent audit reports.
- **Signed DPIA, BAA/DPA, subprocessor register, SLA, named owners (S-02/S-04/S-05):** organisational, external to code.
- **Jurisdiction-specific packs:** see [`REGIONAL_COMPLIANCE_PACKS_CN_SG_AU.md`](REGIONAL_COMPLIANCE_PACKS_CN_SG_AU.md).

## Review workflow before sending anything to a buyer

1. Generate `rfp-matrix` on the exact deployment config proposed to the buyer (`KHAI_PUBLIC_BASE_URL`, DR targets, SSO/assurance posture).
2. Attach the matching `/api/admin/readiness` JSON and `/api/admin/control-evidence-map` JSON.
3. Named Sales Lead + Assurance Liaison + Clinical Governance reviewer sign off every "Yes" answer against an inspectable source and retain its `claim_limit`.
4. Remove or mark every `external_not_yet_evidenced` and `config_check_pending` row honestly; never promote a gap with a checklist confirmation or planning flag.
