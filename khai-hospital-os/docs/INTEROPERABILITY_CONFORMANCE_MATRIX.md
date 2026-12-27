# G-08 — Interoperability conformance matrix (draft, not a conformance claim)

**Status:** internal draft mapping. `/api/admin/readiness` `terminology_conformance` remains **`not_yet_evidenced`**. No US Core, SMART, IHE, ABDM, or DICOMweb certification/test report is bundled. Do not present this matrix as passing an external conformance test.

## 1. What actually exists in code

| Rail / profile | Implemented surface | Inspectable endpoint / module | Honest gap to conformance |
|---|---|---|---|
| HL7 v2.x MLLP + ACK | Inbound clinical messages, GB18030 handling, persistence and ACK | `khai_hospital/interoperability.py` | No version-specific conformance test suite, no IHE actor test, no production interface engine certification. |
| FHIR R4 Bundle ingest | Patient, Observation, MedicationRequest, DiagnosticReport, Consent, Provenance | `POST /fhir/Bundle` | Structural validation only; no US Core STU 6.1 IG validation or SMART App Launch. |
| FHIR R4 `$everything` | Patient-scoped bundle with consent/RBAC checks | `GET /fhir/Patient/<code>/$everything` | Not validated against a US Core or national IG validator; site scoping applies (`G-16`). |
| Structural rail validator | Bundle-level checks (Bundle, Patient, Consent, Provenance, LOINC/UCUM coding) | `GET /api/interop/validate-rail/<code>` | Five structural checks only; explicitly not a full profile validator. |
| ABDM HIP adapter | Encrypted FHIR exchange, discover/init/request/notify callbacks, care contexts, outbox | `GET /api/abdm/conformance`, `/api/abdm/status`, `/api/abdm/hip/*`, `docs/ABDM_HIP_ADAPTER.md` | HIP side only; no ABDM HIU client, gateway registration, mTLS/JWT callback verification, or live ABDM sandbox test (`G-27`). |
| DICOMweb | Study metadata/reference ingest; clinician-signed reports only | `khai_hospital/interoperability.py` | **KHAI does not interpret images or raw signals.** No image pixel ingestion, AI interpretation, or DICOMweb conformance test. |
| `khai-sync-v2` mobile gateway | Offline/sync metadata | `khai_hospital/interoperability.py` | No formal conflict-resolution conformance spec or field trial. |

## 2. Target profile matrix (unmet items shown honestly)

| Target | Status | Required next step |
|---|---|---|
| US Core STU 6.1 | `not_yet_evidenced` | Run the official US Core validator against sanitised fixtures; publish results and gaps. |
| SMART App Launch | `not_yet_evidenced` | Implement OAuth 2.0 / OIDC SMART launch + PKCE, then validate. |
| ABDM HPR / HFR / NHCX / UHI | `not_yet_evidenced` (HIP message support only) | Complete HIU side, gateway onboarding and sandbox tests (`G-27`, `G-28`). |
| HL7 v2.x | `partial` (message handling implemented) | Version-specific test suite + interface-engine smoke tests with target EMRs. |
| DICOMweb (WADO-RS / QIDO-RS / STOW-RS) | `not_yet_evidenced` | Clarify scope as metadata-only; never add autonomous image interpretation. |
| LOINC / UCUM / SNOMED CT / ICD-10/11 | `partial` (LOINC_MAP + UCUM unit checks) | Terminology server binding, value-set validation, licence/version register (`G-07`). |

## 3. Rules for this matrix
- No profile moves to "conformant" without a saved validator or test report a stranger can inspect.
- All fixtures and test payloads must be synthetic or sanitised; no PHI in public conformance packs (`N-09`).
- Interoperability must never create an autonomous clinical action path: inbound messages produce reviewable records/proposals, not automatic orders, refills, dispensing, or booking.
