# N-12 — Vendor-neutral maturity self-assessment (unofficial, not an HIMSS score)

**Owner:** Biswajit Roy Bardhan / KHAI
**Status:** internal engineering self-assessment draft. This is **not** an official HIMSS EMRAM/AMAM rating, not a certificate, not an audit result, and not a hospital's maturity level. It describes where KHAI's *in-product controls* fit in common hospital digital-maturity themes so that discovery meetings have a shared, honest language.

**Method:** map inspectable KHAI artefacts (`/api/admin/readiness`, `/api/admin/control-evidence-map`, `/api/governance/*`, `/api/pilot/*`, `/api/interop/*`, docs and CLI tools) to maturity themes; mark every unmet or externally-evidenced item explicitly. No points, scores, badges, or percentile claims.

| Maturity theme | What KHAI implements today | What is not evidenced |
|---|---|---|
| Governance & clinical oversight | Versioned intended-use register (`intended_use.py`), human proposal decisions with rationale/basis/qualification/override reason, COI/engagement decision linkage (`G-05`), k≥5 human-factors telemetry (`N-06`), shadow/observe-only mode (`N-05`), append-only hash-chained audit, non-clinical committee workflow software MVP (`committee.py`, `G-01/G-02/G-03/G-05`, ships `not_constituted`) | Named clinical governance chair, hospital-ratified charter/minutes/dissent/recusal policy, hospital appointment of genuinely independent reviewers (`S-03`, `G-01/G-02`) |
| Data standardisation & shared vocabulary | Draft enterprise data dictionary (`G-06`), LOINC/UCUM coding in FHIR R4 exports, 23 versioned `schema_migrations`, frozen `legacy-emr-v1` PHI-header-rejecting CSV backfill CLI (`G-09`), batch/fixture validation (`N-09`) | Site-specific legacy EMR field dictionaries and clinical owner sign-off, external terminology server bindings (LOINC/SNOMED/ICD value sets), `terminology_conformance` stays `not_yet_evidenced` |
| Interoperability & brownfield integration | HL7 v2 MLLP ORU/ADT/ORM with GB18030 and ACK, FHIR R4 `$everything` + Bundle ingest, draft CapabilityStatement (`GET /fhir/metadata`), DICOMweb QIDO-RS ingest, ABDM HIP, synthetic conformance fixtures (`N-09`) | US Core STU 6.1 / SMART App Launch / NHCX / UHI validator reports, live site integration evidence (`G-08/G-28`) |
| Multi-site tenancy & identity | Org→chain→site→ward hierarchy, `X-Site-Code` fail-closed row scoping, PHI-free chain rollup (`G-16`), admin IGA hooks + scoped service identities (`G-15/G-17`) | Cryptographic tenant isolation or per-tenant keys, live OIDC/SAML/MFA/SCIM 2.0 (`sso_scim` stays `not_yet_evidenced`) |
| Security, privacy & assurance | Consent gating, Fernet field encryption, self-only CSP, deny-by-default CORS, RBAC, audit chain verification, security.txt/disclosure policy, Python-deps CycloneDX SBOM (`N-02/G-18`) | Independent VAPT, SOC 2 Type II / ISO 27001, signed DPA/BAA, DPIA, OS/image SBOM, named security lead (`G-18/S-04`) |
| Continuity & operations | `backup-db`, staged integrity-checked `restore-db`, `dr-readiness`, `drill-restore`, scale/DR benchmark, declared RPO/RTO config hooks (`G-20`) | Real operator restore drill report, HA/failover/PITR, load-tested RTO (`ha_dr` stays `not_yet_evidenced`) |
| Workforce & outcome measurement | Bedside toolkit drills, PHI-free pilot KPI CSV, baseline/endline snapshots and comparator deltas (`G-12`), human-factors telemetry (`N-06`), pre-registered POC harness (`G-11`), HIMSS Quintuple Aim methodology note (`N-01`), role-based safety curricula, server-graded competency assessments, internal training records/certificates and refresher tracking (`G-23`), manual onboarding checklist (`G-14`) | Clinician-reviewed localisation (`S-06`), site-specific competency validation and named human training owners, real baseline/endline clinical outcome study, accessibility ACR/VPAT (`N-03`) |

## Rules of use
1. Never present this document as an official EMRAM/AMAM score, HIMSS assessment, or certification.
2. Keep `/api/admin/readiness` authoritative; this table does not promote any `evidence_gaps` item.
3. Any external reference (HIMSS, ETSI, ENISA, Digital Health Australia, NHS DTAC) is a source or target profile, never an endorsement.
4. A hospital's own maturity level can only be determined by that hospital's assessors using its own evidence.
