# N-04 / N-11 — Australia & NHS procurement alignment (honest self-assessment drafts)

**Owner:** Biswajit Roy Bardhan / KHAI
**Status:** internal engineering draft for local counsel/procurement review. **Not** an ACR/VPAT, DTAC submission, certification, or tender-ready attestation. `/api/admin/readiness` remains authoritative for what is evidenced in this build.

## 1. Australia — Digital Health Procurement Guidelines (updated 14 Dec 2026)

Australia's Digital Health Procurement Guidelines are designed to be linked into tender documents and point to a National Digital Health Standards Catalogue. The table below maps inspectable in-repo evidence to common procurement themes and explicitly lists what is **unmet**.

| Theme | In-repo evidence | Honest gap / required before tender |
|---|---|---|
| Safety & clinical governance | `intended_use.py` register, human proposal decisions with rationale/qualification/override reason (`governance.py`), `G-05` COI linkage, `N-05` shadow mode, `N-06` k≥5 human-factors telemetry | Named clinical governance chair and local clinical safety case (`S-03`); no autonomous clinical action remains allowed |
| Privacy & consent | Consent-gated portal and sync, Fernet field encryption, minimum-necessary exports, PHI-free sales/CRM | Signed DPA, local Privacy Act / My Health Record legal mapping (`G-26`), DPIA, no PHI resale |
| Technical security | Strict self-only CSP, deny-by-default CORS, RBAC, SHA-256 append-only audit, `SECURITY.md`, `/.well-known/security.txt`, CRA Art. 14 runbook, CycloneDX Python-deps SBOM | Independent VAPT, SOC 2 Type II / ISO 27001, OS/image SBOM, subprocessor register, named security lead (`G-18`, `S-04`) |
| Identity & access | Admin IGA hooks, staff JWT `token_version` revocation, scoped expiring service identities (`G-17`), site scopes (`G-16`) | Live OIDC/SAML/MFA/SCIM 2.0 and IdP test (`G-15`); `sso_scim` is `not_yet_evidenced` |
| Interoperability | HL7 v2 MLLP + ACK, FHIR R4 `$everything`, DICOMweb, ABDM HIP, draft conformance matrix (`G-08`) | US Core STU 6.1 / SMART / terminology validator reports (`G-07`, `G-28`); `terminology_conformance` is `not_yet_evidenced` |
| Availability & continuity | `backup-db`, staged integrity-checked `restore-db`, `dr-readiness`, `drill-restore`, scale/DR benchmark (`tools/benchmark_scale_dr.py`) | Declared RPO/RTO and a **recorded passing operator restore drill** (`G-20`); no HA/failover/PITR; `ha_dr` is `not_yet_evidenced` |
| Accessibility / usability | Keyboard-only Playwright assertions on slot confirmation; honest `docs/ACCESSIBILITY_SELF_ASSESSMENT.md` | ACR/VPAT against EN 301 549 / WCAG, assistive-technology user testing (`N-03`) |

**Honest catalogue claim:** KHAI can map *implemented controls* to the catalogue; it cannot claim full catalogue conformance, certification, or Australian regulatory approval.

## 2. NHS DTAC self-assessment draft (five domains)

NHS Digital Technology Assessment Criteria (DTAC) covers clinical safety, data protection, technical security, interoperability, and usability/accessibility. This is a working gap analysis, **not** a completed DTAC submission.

| DTAC domain | Evidence present | Unmet / before submission |
|---|---|---|
| Clinical safety | Intended-use register, human decision rationale and override capture, audit chain, shadow/observe-only mode, no autonomous clinical action | Named clinical safety officer, local DCB0129/DCB0160-style hazard log and clinical risk management file, clinician ratification |
| Data protection | Consent gating, encryption at rest, minimum-necessary PHI-free exports, no PHI resale/ads, regional consent versioning | Signed DPA, UK GDPR / NHS DSPT mapping, DPIA, data-flow record for the actual deployment |
| Technical security | CSP `style-src 'self'` / `connect-src 'self'`, no inline scripts/styles, RBAC, audit verification, security.txt + disclosure policy, SBOM baseline | Independent penetration test, cyber essentials / ISO 27001 evidence, live SSO/MFA, patch/support SLA ownership |
| Interoperability | HL7 v2, FHIR R4, DICOMweb, ABDM HIP; draft `docs/INTEROPERABILITY_CONFORMANCE_MATRIX.md` | NHS-assured profiles/validators, terminology server bindings, local integrator sign-off |
| Usability & accessibility | Keyboard-only confirmation flow checks; partial `docs/ACCESSIBILITY_SELF_ASSESSMENT.md` | Formal ACR/VPAT (EN 301 549 v3.2.1 / WCAG 2.1 AA is the current EU legal reference), assistive-tech user testing, full staff-console and PDF audit |

## 3. Rules for tender use

1. Never attach this draft as a completed DTAC form or a conformance certificate; mark every unmet item as unmet.
2. Keep `/api/admin/readiness` `evidence_gaps` authoritative — do not promote `sso_scim`, `ha_dr`, `third_party_assurance` or `terminology_conformance` on the strength of a mapping table.
3. Any UK/EU/AU legal determination (MDR, UK MDR, Privacy Act, DSPT, EAA) requires qualified local counsel and the named site's clinical governance body.
