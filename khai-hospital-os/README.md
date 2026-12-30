# KHAI Hospital OS

**Global Smart Hospital Automation & Interoperability Middleware**  
Owner: **Biswajit Roy Bardhan / KHAI**

KHAI Hospital OS implements an open, clinician-in-the-loop smart-hospital middleware platform designed to bring hospital-grade closed-loop automation—inspired by publicly documented digital-health architectures in **China** (multi-agent hospital automation & internet-hospital follow-up), **Singapore** (cross-institution FHIR summary, imaging second-reader SLAs, and closed-loop pharmacy dispensing), and **Australia** (greenfield/brownfield HL7 v2 + FHIR R4 + eRx + telehealth workflows)—to hospitals worldwide.

> **Honest Attribution & Clinical Safety Notice:**  
> KHAI Hospital OS is an independent software implementation by Biswajit Roy Bardhan / KHAI. No affiliation with, endorsement by, or proprietary code from SenseCare, SenseTime, HIMSS, Zhongshan Hospital, Parkway/IHH, or any national health agency is claimed. Every automated triage flag, imaging pre-read, and care-plan draft requires human clinician or pharmacist sign-off and is **not** a standalone medical device.

---

## Core Capabilities

1. **Greenfield & Brownfield Interoperability (`khai_hospital/interoperability.py`)**
   - **Brownfield HL7 v2 Bridge:** Parses `ADT^A01/A08`, `ORU^R01` (labs, vitals, radiology/pathology studies), and `ORM^O01` (`RXO` orders) straight into structured clinical tables and triggers automated agents.
   - **Greenfield FHIR R4 Engine:** Accepts `POST /fhir/Bundle` and exports complete `GET /fhir/Patient/<code>/$everything` bundles (`Patient`, `Consent`, `Observation` with LOINC/UCUM, `MedicationRequest` with structured dosage timing, `MedicationAdministration`, `MedicationDispense`, `DiagnosticReport`, `CarePlan`, `Provenance`).
   - **Khai Mobile Sync (`khai-sync-v2`):** Compatible with the offline-first `khai-tracker-android` sync protocol (`POST /api/sync`) with SHA-256 hashed bearer tokens and encrypted day payloads.
2. **Multi-Agent Clinical & Ops Engine (`khai_hospital/agents.py`)**
   - **Triage & Deterioration Agent:** Flags critical BP/glucose/HL7 labs and nutrition-reading patterns with exact source evidence and SLA timers.
   - **Closed-Loop Medication Agent:** Enforces the 5-checkpoint loop (`Order` → `Dispense + QR` → `Handover` → `Patient Administration` → `Pharmacist Review`) and detects *prescribed-not-dispensed*, *dispensed-not-handed-over / skipped*, and *changed-without-order* discrepancies.
   - **Radiology / Pathology & MDT Orchestrator:** Manages CT/MRI/XR/Pathology studies, structured AI pre-read metadata, specialist sign-off, and automated Multi-Disciplinary Team (MDT) Case Packs.
   - **Internet-Hospital Follow-Up Agent:** Auto-schedules virtual tele-reviews for escalated chronic-care patients with bounded messaging.
   - **Hospital Operations & QC Agent:** Tracks cohort completeness, SLA adherence, diagnostic turnaround, and clinician override rates (`/metrics` Prometheus endpoint).
3. **Global Multi-Country Adapter Layer (`khai_hospital/regions.py` & `khai_hospital/i18n.py`)**
   - Switchable regional profiles for **China (`CN`)**, **Singapore (`SG`)**, **Australia (`AU`)**, **India (`IN`)**, **EU (`EU`)**, and **US (`US`)**.
   - 12-language UI registry (`en`, `zh-CN`, `zh-SG`, `hi`, `ms`, `ta`, `ar` RTL, `fr`, `de`, `ja`, `ko`, `id`) with explicit `Clinically Reviewed` vs `Draft Translation` indicators.
4. **Security, Privacy, & Tamper-Evident Audit (`khai_hospital/security.py`)**
   - Envelope encryption at rest (`Fernet` AES-128-CBC + HMAC-SHA256) for patient day logs, HL7 raw messages, and external MRNs.
   - scrypt (N=16384, r=8, p=1) password hashing with legacy PBKDF2-SHA256 upgrade on login, scope-bound HS256 staff JWT, per-IP/per-account login throttling, failed-login audit, and strict RBAC (`admin`, `coordinator`, `clinician`, `pharmacist`, `radiologist_mdt`).
   - Consent-gated MRN/National-ID linking with one-click revocation.
   - SHA-256 hash-chained `audit_log` verifiable via `/api/audit/verify`.
5. **Clinician One-Page PDF & Grounded Guide (`khai_hospital/reports.py`)**
   - Generates a downloadable 1-page clinician brief PDF (`GET /api/patients/<code>/one-pager.pdf`).
   - Zero-hallucination deterministic Guide with hard medical-advice refusal and Web Speech API read-aloud.
6. **B2B Monetisation Plans & Entitlement Engine (`khai_hospital/billing.py`)**
   - 4 regionalized B2B tiers (`COMMUNITY_OPEN`, `CLINIC_PRO`, `HOSPITAL_ENTERPRISE`, `CLUSTER_NATIONAL`) across 6 currencies (`USD`, `SGD`, `AUD`, `CNY`, `INR`, `EUR`), integration add-ons, runtime quota/feature enforcement (`402 entitlement_required`), HMAC-SHA256 signed payment webhook settlement (`POST /api/billing/webhooks/payment`), and an audited Purchase Order invoice ledger.
7. **Production Readiness, Interop & Pilot Kit**
   - Multi-worker WSGI (`wsgi.py`, `waitress-serve`), non-root `Dockerfile` with `/readyz`, `deploy/nginx-tls.conf.example`, admin/backup CLI (`python -m khai_hospital.cli`), MLLP/GB18030 HL7 + `ACK`, DICOMweb PACS ingest (`POST /api/dicomweb/studies`), FHIR rail conformance validator, and live Pilot KPI telemetry (`GET /api/pilot/metrics`, CSV export via `/api/pilot/metrics.csv`).
   - B2B sales-ready demo/pilot request capture (`POST /api/sales/demo-request`, no PHI), staff lead pipeline (`GET/POST /api/sales/leads`), and an admin buyer-readiness/procurement evidence endpoint (`GET /api/admin/readiness`).
   - Coordinated vulnerability disclosure (`/.well-known/security.txt`, [`SECURITY.md`](SECURITY.md)) and CRA/NIS2 readiness baseline ([`docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md`](docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md); no certification claim); per-release Python-dependency SBOM export (`python -m khai_hospital.cli sbom --output dist/khai-hospital-os-sbom.cdx.json`).
   - Docs: [`MONETISATION_AND_GO_TO_MARKET.md`](docs/MONETISATION_AND_GO_TO_MARKET.md), [`PILOT_PLAYBOOK_AND_ROI.md`](docs/PILOT_PLAYBOOK_AND_ROI.md), [`B2B_MSA_DPA_SLA_TEMPLATE.md`](docs/B2B_MSA_DPA_SLA_TEMPLATE.md), [`B2B_SALES_READINESS_AND_DEMO_REQUESTS.md`](docs/B2B_SALES_READINESS_AND_DEMO_REQUESTS.md), [`B2B_GOVERNMENT_HOSPITAL_CHAIN_PITCH.md`](docs/B2B_GOVERNMENT_HOSPITAL_CHAIN_PITCH.md), [`GOVERNANCE_COMMITTEE_MVP.md`](docs/GOVERNANCE_COMMITTEE_MVP.md), [`EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md`](docs/EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md), [`PAYMENT_GATEWAY_INTEGRATIONS.md`](docs/PAYMENT_GATEWAY_INTEGRATIONS.md), [`WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md`](docs/WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md), [`PRODUCTION_DEPLOYMENT_CHECKLIST.md`](docs/PRODUCTION_DEPLOYMENT_CHECKLIST.md).
8. **NEWS2 Early Warning & Sepsis Screening (`khai_hospital/early_warning.py`)**
   - Deterministic NEWS2 aggregation from LOINC-coded observations (respiration, SpO2, systolic BP, pulse, temperature, ACVPU), explicit risk bands, missing-parameter disclosure, and a sepsis screening prompt with red flags.
   - Elevated scores raise clinician-owned review tasks and evidence-linked proposals; every alert requires human assessment. Exported as a FHIR R4 `RiskAssessment` in `$everything`.
9. **Bed Board, Capacity & Patient Flow (`khai_hospital/patient_flow.py`)**
   - Real-time ward/bed occupancy, ED boarding time versus a 4-hour limit, discharge readiness, cleaning/blocked beds, transfers, and coordinator-owned capacity escalation.
   - Mirrors publicly documented hospital control-centre/bed-board practice; all assignments and discharges are audited.
10. **Sustainability & Data Lifecycle (`khai_hospital/sustainability.py`)**
   - Storage-footprint metrics, retention policy (default 365 days for observations/day records, 90 days for raw HL7), dry-run archival preview, executable purge, and offline-sync health (active/stale devices, patient coverage).
   - The hash-chained audit log is never purged. Admin API plus `python -m khai_hospital.cli retention --days 365 [--execute]`.
   - Docs: [`CLINICAL_SAFETY_PATIENT_FLOW_AND_SUSTAINABILITY.md`](docs/CLINICAL_SAFETY_PATIENT_FLOW_AND_SUSTAINABILITY.md).
11. **Public-Sector Deployment Plan — India States & Developing Nations**
   - Shipped: ABDM HIP adapter with NRCeS-aligned FHIR bundles, DPDP consent records, localized country packages, and a GeM/donor procurement ladder.
   - Roadmap (not yet implemented): ABDM HIU/gateway flows, DHIS2/OpenHIE integration, PostgreSQL multi-facility tenancy, and partner certification. See [`WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md`](docs/WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md).
   - Planning doc: [`PUBLIC_SECTOR_INDIA_AND_GLOBAL_DEPLOYMENT_PLAN.md`](docs/PUBLIC_SECTOR_INDIA_AND_GLOBAL_DEPLOYMENT_PLAN.md).
12. **Medication Adherence & Administration Layer (`khai_hospital/medication_adherence.py`)**
   - Converts signed orders into explicit administration plans (dose, route, before/with/after-food timing, frequency, duration, high-alert flag) and materialises a dose-level schedule with administration windows.
   - Records Taken / Skipped / Held with attribution and reasons, blocks pre-charting of future doses, and runs a sweep that escalates high-alert misses, repeated misses/skips, food-timing deviations, and refill risk to human owners.
   - Reports 7-day adherence/on-time/food-timing metrics in the Meds tab, dashboard, and Prometheus; exports structured `dosageInstruction` plus `MedicationAdministration` in FHIR `$everything`.
   - Doc: [`MEDICATION_ADHERENCE_LAYER.md`](docs/MEDICATION_ADHERENCE_LAYER.md).
13. **ABDM / ABHA HIP Adapter — Sandbox Reference (`khai_hospital/abdm.py`)**
    - Implements the HIE-CM **Health Information Provider** flow: care-context discovery, consent initiation/notification, consent-scoped data request, and encrypted data-push queue.
    - Links an ABHA address or 14-digit ABHA number only after local consent; stores a SHA-256 lookup hash, encrypted value, and masked display — never plaintext.
    - Builds minimum-necessary NRCeS/ABDM-aligned FHIR R4 collection bundles filtered by consent HI types, date range, and care contexts.
    - Encrypts each care-context push with X25519 ECDH + HKDF-SHA256 + AES-256-GCM and queues the ciphertext in a durable delivery outbox.
    - Callbacks require either a shared `X-ABDM-Callback-Token` or a staff JWT in development; production refuses to start ABDM without the token.
    - **Status:** reference/sandbox adapter, **not certified**. No gateway registration, consent-manager signature, or government approval is claimed.
    - Doc: [`ABDM_HIP_ADAPTER.md`](docs/ABDM_HIP_ADAPTER.md).
14. **Patient Portal & Engagement (`khai_hospital/patient_portal.py`)**
    - Separate `/portal` experience with patient-scoped sessions, distinct from staff JWT and mobile sync-device tokens. Access codes are high-entropy, stored as SHA-256 digests; PINs use PBKDF2 with a persistent failed-attempt window.
    - Consent-scoped view of the patient's own medication instructions and dose schedule, clinician-signed reports, follow-up appointments, home readings, care-gap prompts, and condition-linked education. AI pre-reads, drafts, and other patients are never exposed.
    - Patient actions create auditable human review work: dose self-reports, symptom check-ins with deterministic red-flag escalation, refill requests, and appointment requests. Nothing is diagnosed, prescribed, refilled, or booked autonomously.
    - Staff APIs cover invite issuance, a portal review inbox, request decisions, and check-in closure. Revoking consent immediately invalidates every portal session and invite for that patient.
    - Commercial gates: `patient_portal` (portal access), `patient_engagement` (check-ins, vitals/trends, requests, care-gap reminders), and `caregiver_circle` (family caregiver alert digest). Portal access is included in `COMMUNITY_OPEN` and above; engagement is included in `CONSUMER_CARE_PRO`, `FAMILY_CARE_CIRCLE`, `HOSPITAL_ENTERPRISE`, and `CLUSTER_NATIONAL`; Caregiver Circle is included in `FAMILY_CARE_CIRCLE`, `HOSPITAL_ENTERPRISE`, and `CLUSTER_NATIONAL` (or via `CAREGIVER_CIRCLE_ADDON`).
    - Patient self-care & portability tools (`khai_hospital/patient_tools.py`): self-logged home vitals with safety escalation (`POST /api/portal/readings`), 14-day personal trends (`GET /api/portal/trends`), pharmacy bag QR handover verification (`POST /api/portal/verify-dispense-qr`), 1-page Emergency & Medication Card PDF (`GET /api/portal/emergency-card.pdf`), patient-safe portable FHIR `$everything` (`GET /api/portal/fhir`), tele-consult credits (`CARE_PACK_3_VISITS`), and Family Caregiver Circle (`GET /api/caregiver/summary`).
    - Doc: [`PATIENT_PORTAL_ENGAGEMENT.md`](docs/PATIENT_PORTAL_ENGAGEMENT.md), [`AUREL_QIAN_INITIATIVE_ALIGNMENT.md`](docs/AUREL_QIAN_INITIATIVE_ALIGNMENT.md).
15. **Bedside Clinical Toolkit & Learning (`khai_hospital/clinical_toolkit.py`)**
    - 47 deterministic bedside calculators with explicit formulas, validated input ranges, severity bands, and mandatory cautions across anthropometry, renal, risk, neurology, electrolytes, fluids/burns, cardiac, respiratory, haematology, sepsis, trauma, gastroenterology and obstetrics — including NEWS2, SOFA, HEART, Wells PE, PERC, KDIGO AKI, FEna, NIHSS, ABCD2, 4Ts, Child-Pugh, Glasgow-Blatchford and Bishop.
    - 16 emergency playbooks with trigger, immediate actions, next steps, pitfalls and a source note for time-critical presentations such as anaphylaxis, hyperkalaemia, DKA, status epilepticus, sepsis, STEMI, tension pneumothorax, GI bleeding, opioid overdose and eclampsia.
    - A 38-rhythm ECG library plus a server-graded ECG recognition drill. Drill tokens are HMAC-signed with `JWT_SECRET`, attempts are stored as username/rhythm/choice/correctness only, and accuracy stats are shown per user.
    - Staff reference cards for antibiotic stewardship, IV fluids/resuscitation, ECG recognition and neuro-localisation. Every card carries cautions and a source note, and never contains a patient-specific regimen.
    - A daily clinical case (33 curated cases) with one answer per user per day, streaks, and a team leaderboard for continuing clinical education. Only username, case ID, choice, correctness and streak counters are stored — no patient data.
    - A `localStorage` offline reference cache for calculators metadata, reference cards, playbooks and ECG rhythms, with graceful fallback and an explicit note that calculations, the daily case and ECG grading need a connection.
    - Commercial gate: `clinical_toolkit` is included in `CLINIC_PRO`, `HOSPITAL_ENTERPRISE`, and `CLUSTER_NATIONAL`; it is excluded from consumer plans and the free `COMMUNITY_OPEN` pilot.
    - Doc: [`BEDSIDE_TOOLKIT.md`](docs/BEDSIDE_TOOLKIT.md).
16. **Drug & Reference Catalog (`khai_hospital/drug_reference.py`)**
    - WHO EML / EMLvet importer with source/version/provenance tracking, optional `drug_id`/`drug_system`/`drug_code` links on signed medication orders, and a free-text `medication_name` fallback.
    - Command Center reference panel for lab/procedure/nutrition metadata (MedlinePlus, MSD Manual Consumer Version, Wikipedia "List of medical tests", Lab Test Menu), with source/license/provenance and outbound links only — no bulk copying of licensed content.
    - File-based USDA FoodData Central JSON/CSV importer with provenance batches; 4/4/9 kcal/g macronutrient convention and documented crosswalks are metadata, not clinical advice.
    - All results are reference/decision-support only; the clinician retains the final decision.
17. **Stakeholders & MR Hub (`khai_hospital/stakeholder_hub.py`)**
    - Brings medical-representative workload into the portal as logged engagements (education, formulary info, product queries, training, safety information, sample logistics) with status/outcome tracking.
    - Conflict-of-interest disclosures, stakeholder profiles, and auditable recognition events for **compliant, non-prescribing** behaviors only. Reward metric/kind/points are server-derived from an approved program allowlist; client-supplied metrics or amounts are ignored.
    - **No per-prescription or per-recommendation kickbacks** and no prescribing-volume rewards. Every mutation is RBAC-checked and written to the hash-chained audit log.
    - Doc: [`DRUG_REFERENCE_AND_STAKEHOLDER_HUB.md`](docs/DRUG_REFERENCE_AND_STAKEHOLDER_HUB.md).

---

## Quickstart (Local)

```powershell
pip install -r requirements.txt
python run.py
```

Open `http://127.0.0.1:8080`. Reference synthetic staff accounts (default password `KhaiHospital!2026`):
- `dr.chen` (clinician)
- `coord.lin` (coordinator)
- `pharm.tan` (pharmacist)
- `rad.kumar` (radiologist_mdt)
- `admin` (admin)

With `KHAI_SEED_DEMO=1`, open `http://127.0.0.1:8080/portal` for the demo patient portal. The seeded demo access code is `khai-portal-demo-SGP01-2026` and the PIN is `246810`. Demo access is never seeded when `KHAI_SEED_DEMO=0`.

> **Before Real Hospital Deployment:** Set `KHAI_DATA_KEY`, `KHAI_JWT_SECRET`, `KHAI_SEED_DEMO=0`, rotate all staff credentials, complete a local DPIA, clinical safety review, and native-speaker QA for any non-reviewed locale, and serve behind TLS.

---

## Security headers (application layer)

The Flask app sets response security headers on every response (via `after_request`), including: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy` (restricting powerful browser features), and a strict `Content-Security-Policy` (default `self`, `script-src 'self'`, `style-src 'self'` with **no `unsafe-inline`**, `frame-ancestors 'none'`, `object-src 'none'`, `upgrade-insecure-requests`). API/FHIR paths use `Cache-Control: no-store`; other paths may use a conservative cache policy.

Because the CSP forbids inline styles, the UI must keep styling in `static/styles.css` (use CSS classes/utilities such as `mt-8`, `mb-16`, `m-0`) and must not emit `style="..."` attributes or set `element.style.*` from JavaScript. `tests/test_hospital_os.py::test_security_headers_strict_csp` asserts the headers and the absence of `unsafe-inline`, and the UI end-to-end test fails on any CSP console error.

**HSTS:** the app can emit `Strict-Transport-Security` when `KHAI_ENABLE_HSTS=1` (with `KHAI_HSTS_MAX_AGE`, `KHAI_HSTS_INCLUDE_SUBDOMAINS`); in production this additionally requires `KHAI_HSTS_REQUIRE_HTTPS_ASSUMED=1`. Configure TLS termination at your reverse proxy/load balancer (see `deploy/nginx-tls.conf.example`) and always serve production over HTTPS (TLS 1.2+). Deny-by-default CORS (`KHAI_CORS_ALLOWED_ORIGINS`), request-body limits, and rate limiting (`KHAI_RATE_LIMIT_DEFAULT`, `KHAI_RATE_LIMIT_STORAGE_URI` for shared/Redis storage across workers) are configured via environment variables.

## Verification

```powershell
python -m pip install -r requirements-dev.txt
python -m playwright install chromium   # required for tests/test_ui_e2e.py
python -m unittest discover -s tests -v
```

The same gates run on every push/PR via `.github/workflows/ci.yml` (compileall, unit + browser E2E,
every registered mutating route under N-05 shadow / N-08 outage guards, all G-21/G-26
`inspectable_sources`, POC control harness, conformance fixtures, air-gap manifest verification,
and PHI-free/LF report checks). See `docs/CI_AND_REGRESSION_GATES.md` for claim limits — passing
CI evidences software controls only, not hospital POC, clinical validation, or certification.

Validate the ABDM adapter fixtures and the ECDH/HKDF/AES-GCM round-trip:

```powershell
python -m khai_hospital.cli abdm-conformance
python -m khai_hospital.cli abdm-outbox --status queued
```

Export PHI-free governance committee evidence (ships `not_constituted` by default; records only, no clinical actions/clearance):

```powershell
python -m khai_hospital.cli committee-evidence --format json --output committee-evidence.json
python -m khai_hospital.cli committee-evidence --format csv --output committee-evidence.csv
```

ABDM is enabled by default outside production; set `KHAI_ABDM_ENABLED=0` to disable it, or configure `KHAI_ABDM_ENV`, `KHAI_ABDM_HIP_ID`, `KHAI_ABDM_CALLBACK_TOKEN`, and optional gateway credentials for a real deployment.

Preview data retention without deleting anything:

```powershell
python -m khai_hospital.cli retention --days 365
```
