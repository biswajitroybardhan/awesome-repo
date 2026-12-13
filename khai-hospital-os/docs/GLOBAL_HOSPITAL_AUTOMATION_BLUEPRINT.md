# Global Hospital Automation Blueprint

**KHAI Hospital OS** translates publicly documented smart-hospital engineering patterns from **China**, **Singapore**, and **Australia** into one modular, open, clinician-supervised middleware core adaptable to any health system worldwide.

## 1. Regional Pattern Mapping

| Ecosystem | Publicly Documented Architectural Pattern | Concrete Module in KHAI Hospital OS |
| --- | --- | --- |
| **China** | Multi-agent hospital orchestration (NHC 84 smart-hospital scenarios), PACS/RIS + Pathology MDT workflows, barcode closed-loop medication, Internet Hospital follow-up | `agents.py` (5 coordinated clinical/ops agents + MDT case builder), `med_orders`/`med_dispenses`/`med_discrepancies`, `followups`, `regions.py` (`CN`) |
| **Singapore** | Cross-cluster patient summary exchange (NEHR-style), HSA SaMD human-oversight discipline, radiology second-reader triage, closed-loop pharmacy handover | `interoperability.py` (`$everything` FHIR R4), `agent_proposals` (Accept/Edit/Reject + override rate QC), `diagnostic_studies`, `regions.py` (`SG`) |
| **Australia** | Brownfield legacy HIS/PAS integration alongside greenfield AU Core FHIR R4, electronic prescribing (`eRx`) closed-loop verification, regional telehealth follow-up | `parse_and_ingest_hl7` (`ADT`/`ORU`/`ORM`), `ingest_fhir_bundle`, `med_dispenses` QR token handover, `followups`, `regions.py` (`AU`) |
| **Global (`IN`, `EU`, `US`)** | DPDP/ABDM consent receipts, GDPR/EHDS/EU AI Act Art. 14 human oversight, HIPAA audit trails | `consents`, `identity_links` (consent-gated & revocable), `audit_log` SHA-256 hash chain, `regions.py` (`IN`, `EU`, `US`) |

## 2. Greenfield vs. Brownfield Deployment Modes

- **Brownfield Hospitals (Legacy HIS / PACS / LIS):** Point the hospital interface engine (Mirth/Rhapsody/native HIS) at `POST /api/hl7/ingest`. Incoming `ADT`, `ORU^R01`, and `ORM^O01` messages populate patients, LOINC observations, imaging/pathology studies, and medication orders without replacing existing hospital software.
- **Greenfield / Modern EHRs:** Push and pull standards-compliant resources via `POST /fhir/Bundle` and `GET /fhir/Patient/<code>/$everything`.
- **Patient Home Node (`khai-sync-v2`):** Patients on Android/mobile upload encrypted daily nutrition, adherence, and home vital records via `POST /api/sync`, closing the chronic-care gap between hospital visits.

## 3. Clinical Safety & Regulatory Gates Before Production

1. **Software Reads First, Humans Decide:** No agent autonomously diagnoses, alters a prescription, or closes a clinical task.
2. **Override Rate Monitoring:** `compute_ops_qc_metrics` measures `clinician_override_rate_pct` continuously so noisy rules can be tuned or retired.
3. **Consent & Identity Separation:** Pseudonymous codes are linked to external MRNs/national IDs only with active recorded consent; revoking consent immediately deactivates external links and mobile sync tokens.
4. **Local Approvals:** Each deploying hospital must complete its jurisdiction's DPIA, cybersecurity penetration test, clinical governance sign-off, and applicable SaMD assessment (NMPA / HSA / TGA / CDSCO / EU MDR / FDA) before connecting real patients.

## 4. Proven Clinical-Safety & Patient-Flow Models

| Publicly Documented Model | Implementation in KHAI Hospital OS | Human Control |
| --- | --- | --- |
| **NEWS2** early-warning aggregation (Royal College of Physicians, UK) | `early_warning.py` scores LOINC vitals, discloses missing parameters, and raises risk-banded tasks | Clinician owns every escalation; score is decision support, not a diagnosis |
| **Sepsis screening prompts** (red flags + infection signal) | Deterministic screening recorded with the NEWS2 assessment | Prompt only; local sepsis bundle and clinician assessment decide |
| **Hospital bed board / control centre** (real-time census, ED boarding, discharge flow) | `patient_flow.py` with audited assign/transfer/discharge/release/block and coordinator escalation tasks | Coordinators and clinicians make admission, transfer, and discharge decisions |
| **Data lifecycle & offline-first sustainability** | `sustainability.py` retention preview/execute, storage footprint, stale-device detection | Admin-owned policy; audit log retained forever; dry-run by default |

## 5. Sustainability Principles

- **Data minimisation by policy:** keep clinical records for a configured window
  (default 365 days) and raw HL7 for 90 days; export before any purge.
- **Tamper-evident history:** the SHA-256 audit chain is never deleted, including
  records of retention runs.
- **Offline-first, low-bandwidth:** hashed device tokens, encrypted day payloads,
  and stale-device telemetry instead of continuous polling.
- **Modest hardware:** SQLite WAL, static-asset caching at the reverse proxy, and
  Prometheus storage/sync gauges for capacity planning.

