# B2B Master SaaS Agreement, DPA & SLA Reference Template

> **Legal Notice:** Engineering/commercial draft template for review and execution by qualified legal counsel in the customer's jurisdiction before signing any hospital contract.

## 1. Master Software & Middleware Terms (Summary)
- **Licensor:** Khai Foods Pvt Ltd / Biswajit Roy Bardhan ("KHAI").
- **Customer:** Contracting Hospital, Clinic, or Health Cluster ("Customer").
- **Clinical Boundary:** KHAI Hospital OS is workflow, interoperability, and clinician-in-the-loop review middleware. **KHAI does not practice medicine, diagnose patients, or dispense medications.** Customer clinicians remain solely responsible for every clinical order, diagnostic sign-off, and treatment decision.
- **Zero Patient-Data Monetisation Covenant:** KHAI never sells, rents, or uses Customer patient health data for advertising or third-party model training without explicit separate ethics-approved written consent.

## 2. Data Processing Addendum (DPA) — Multi-Jurisdiction Controls
- **Data Residency:** Hosted exclusively in the Customer-designated region (`CN` Mainland VPC/On-Prem, `SG`, `AU`, `IN`, `EU`, `US`).
- **Technical Safeguards Implemented in Software:**
  - Envelope encryption at rest (`Fernet` AES-128-CBC + HMAC-SHA256) for `day_records`, external MRNs, and raw HL7 payloads.
  - Pseudonymous participant codes separated from hospital MRNs via consent-gated `identity_links`.
  - Consent revocation immediately deactivates external identity links and mobile sync tokens.
  - Tamper-evident SHA-256 hash-chained `audit_log` (`GET /api/audit/verify`).

## 3. Enterprise Service Level Agreement (SLA) Targets
- **Uptime Target:** 99.5% (`CLINIC_PRO`) / 99.9% (`HOSPITAL_ENTERPRISE` & `CLUSTER_NATIONAL`), excluding scheduled maintenance windows.
- **Critical Security Incident Notification:** Within 24–72 hours aligned with PDPA / APP / DPDP / GDPR / HIPAA breach-notification timelines.
- **Customer Data Portability:** Customer may export complete records at any time in open **FHIR R4 (`$everything`)** JSON format—zero proprietary lock-in.
