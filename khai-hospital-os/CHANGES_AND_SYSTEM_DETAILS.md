# KHAI Hospital OS — Complete System, Change Log & Updated File Details

**Owner:** Biswajit Roy Bardhan / KHAI  
**Version:** `2.1.0`  
**Workspaces:**
- Standalone workspace: `e:\khai`
- Integrated repository: `C:\Users\hp\Documents\Default Project\khai-hospital-os` (`https://github.com/biswajitroybardhan/awesome-repo/tree/master`)

> **Attribution & Clinical Safety Boundary:** KHAI Hospital OS is an independent, clinician-in-the-loop middleware implementation inspired by publicly documented smart-hospital patterns across China, Singapore, and Australia. No affiliation with, endorsement by, or proprietary code from SenseCare, SenseTime, HIMSS, Zhongshan Hospital, or any national health agency is claimed. Automated triage flags, imaging pre-reads, and care-plan drafts require human clinician/pharmacist sign-off and are not a standalone medical device.

---

## 1. Git Commit History in `awesome-repo` (`master`)

| Commit | Summary | Scope |
| --- | --- | --- |
| `12162d6` | *Add KHAI Hospital OS global smart-hospital middleware and update docs* | 26 files changed (+5,273 / -1): added `khai-hospital-os/` (24 files), updated root `README.md` (+9 lines), updated `khai-site/hospital.html` (+1/-1 line). |
| `15040b0` | *Add B2B monetisation plans, regional pricing, entitlements, and invoice ledger* | 12 files changed (+723 / -2): added `billing.py` and `MONETISATION_AND_GO_TO_MARKET.md`, updated `db.py`, `app.py`, `seed.py`, `i18n.py`, UI (`index.html`, `styles.css`, `app.js`), `README.md`, and tests. |
| `bf69b71` | *Harden production ops, payment webhooks, DICOMweb/MLLP HL7, and pilot/legal kit* | 20 files changed (+818 / -18): added `cli.py`, `wsgi.py`, `deploy/nginx-tls.conf.example`, `PILOT_PLAYBOOK_AND_ROI.md`, `B2B_MSA_DPA_SLA_TEMPLATE.md`, `PRODUCTION_DEPLOYMENT_CHECKLIST.md`; updated `config.py`, `db.py`, `billing.py`, `interoperability.py`, `agents.py`, `app.py`, `Dockerfile`, `.env.example`, `requirements.txt`, `README.md`, UI, and tests. |

### Changed Files Outside `khai-hospital-os/` (`awesome-repo`)
- **`README.md` (+9 lines in `12162d6`):** Documented `khai-hospital-os/` alongside `khai-tracker-android/`, `khai-app/`, `khai-backend/`, `khai-sync-server/`, `khai-site/`, and `khai-store/`.
- **`khai-site/hospital.html` (line 223 in `12162d6`):** Updated the closing callout to note that `khai-hospital-os/` exists in the repository as self-hostable reference middleware while maintaining the honest boundary that no live hospital deployment is claimed without local governance, DPIA, and clinical sign-off.
- Unrelated untracked CV/ATS files in `C:\Users\hp\Documents\Default Project` were left untouched and unstaged.

---

## 2. Complete File Inventory (`e:\khai` & `khai-hospital-os/`)

### Core Application Package (`khai_hospital/`)
| File | Size (bytes) | Purpose & Key Changes |
| --- | ---: | --- |
| `khai_hospital/__init__.py` | 138 | Package export (`create_app`). |
| `khai_hospital/config.py` | 3,236 | Runtime config loader (`KHAI_ENV=production` enforces `KHAI_DATA_KEY`, `KHAI_JWT_SECRET`, `KHAI_PAYMENT_WEBHOOK_SECRET`, and defaults `KHAI_SEED_DEMO=0`). |
| `khai_hospital/db.py` | 10,388 | SQLite WAL schema: `site_config`, `users`, `patients`, `identity_links`, `consents`, `sync_devices`, `day_records`, `observations`, `diagnostic_studies`, `mdt_cases`, `med_orders`, `med_dispenses`, `med_discrepancies`, `agent_proposals`, `review_tasks`, `followups`, `hl7_inbox`, `audit_log`, `subscriptions`, `invoices`, `payment_events`. |
| `khai_hospital/security.py` | 7,892 | `CryptoBox` (Fernet AES-128-CBC + HMAC-SHA256), PBKDF2-HMAC-SHA256 password hashing, HS256 JWT tokens, RBAC decorator (`require_roles`), `khai-sync-v2` SHA-256 device bearer auth, SHA-256 hash-chained `append_audit` + `verify_audit_chain`. |
| `khai_hospital/regions.py` | 6,381 | 6 global regional compliance profiles: `CN` (China PIPL/DSL/Internet-Hospital), `SG` (Singapore PDPA/HCSA/HSA/NEHR), `AU` (Australia APP/My Health Record/AU Core/eRx), `IN` (India DPDP/ABDM), `EU` (GDPR/EHDS/EU AI Act), `US` (HIPAA/USCDI). |
| `khai_hospital/i18n.py` | 12,588 | 12-language UI registry (`en`, `zh-CN`, `zh-SG`, `hi`, `ms`, `ta`, `ar` RTL, `fr`, `de`, `ja`, `ko`, `id`) with explicit `reviewed: true/false` clinical-QA markers. |
| `khai_hospital/interoperability.py` | 31,147 | Brownfield HL7 v2 parser (`ADT`, `ORU`, `ORM`), MLLP framing & UTF-8/GB18030 CJK decoding (`decode_hl7_bytes`), HL7 `ACK` builder (`build_hl7_ack`), Greenfield FHIR R4 Bundle ingest & `$everything` export, `khai-sync-v2` compatibility, DICOMweb/Orthanc PACS study ingest (`ingest_dicomweb_study`), and national rail validator (`validate_fhir_rail`). |
| `khai_hospital/agents.py` | 29,198 | 5 clinical/ops agents (`run_triage_agent`, `run_closed_loop_medication_agent`, `run_mdt_diagnostics_agent`, `run_followup_agent`, `compute_ops_qc_metrics`) plus `compute_pilot_outcome_report` for 90-day pilot KPI tracking. |
| `khai_hospital/billing.py` | 15,870 | 4 B2B tiers (`COMMUNITY_OPEN`, `CLINIC_PRO`, `HOSPITAL_ENTERPRISE`, `CLUSTER_NATIONAL`), 6 localized currencies (`USD`, `SGD`, `AUD`, `CNY`, `INR`, `EUR`), 15% annual discount, 4 enterprise add-ons, runtime entitlement checks (`check_entitlement`), Purchase Order invoice ledger, and HMAC-SHA256 signed payment webhook settlement (`process_payment_webhook`). |
| `khai_hospital/reports.py` | 14,296 | ReportLab 1-page Clinician Brief PDF generator (`generate_clinician_one_pager_pdf`) and deterministic zero-hallucination Guide (`answer_grounded_guide`) with hard medical-advice refusal. |
| `khai_hospital/seed.py` | 9,336 | Non-PHI synthetic multi-country reference cohort (`SGP01`, `CHN02`, `AUS03`, `IND04`), 5 staff role accounts, device sync token (`khai-demo-device-token-2026-verify`), default `HOSPITAL_ENTERPRISE` subscription, and initial multi-agent sweep. |
| `khai_hospital/cli.py` | 3,058 | CLI commands: `create-admin` (12+ char policy), `backup-db` (SQLite online WAL-safe snapshot), and `verify-audit`. |
| `khai_hospital/app.py` | 51,137 | Flask application factory wiring all 30+ REST/FHIR/HL7/DICOMweb/Sync/Billing/Audit endpoints, CSP & security headers, and Prometheus `/metrics`. |

### Frontend Web Console (`khai_hospital/static/`)
| File | Size (bytes) | Purpose |
| --- | ---: | --- |
| `khai_hospital/static/index.html` | 16,154 | 7-tab offline-capable clinical command UI (Command Center + Pilot Telemetry, Patients & One-Pager, Closed-Loop Meds, Imaging & MDT, HL7/FHIR/DICOMweb/Sync, Internet-Hospital/Guide/Audit, Plans & Licensing). |
| `khai_hospital/static/styles.css` | 7,572 | Clean Swiss-grid clinical styling, responsive split panes, pricing cards, status badges. |
| `khai_hospital/static/app.js` | 38,810 | Strict-CSP vanilla JS client (no inline scripts, zero external CDNs), PDF/FHIR blob downloads, Web Speech API read-aloud, multi-language & RTL switching, billing currency/cycle switcher. |

### Infrastructure, Packaging & Docs
| File | Size (bytes) | Purpose |
| --- | ---: | --- |
| `run.py` | 316 | Local development runner (`127.0.0.1:8080`). |
| `wsgi.py` | 139 | Production WSGI entrypoint for `waitress-serve` / `gunicorn`. |
| `requirements.txt` | 125 | Pinned Python dependencies (`Flask`, `waitress`, `cryptography`, `PyJWT`, `reportlab`, `prometheus-client`). |
| `Dockerfile` | 577 | Non-root `khai` user image running `waitress-serve` (`--threads=8`) with `/readyz` `HEALTHCHECK`. |
| `docker-compose.yml` | 430 | Container orchestration with `./data:/app/data` persistence and env configuration. |
| `deploy/nginx-tls.conf.example` | 1,180 | TLS 1.2/1.3 reverse proxy with HSTS, security headers, and internal-only `/metrics` ACL. |
| `.env.example` | 396 | Environment template (`KHAI_ENV`, `KHAI_DATA_KEY`, `KHAI_JWT_SECRET`, `KHAI_PAYMENT_WEBHOOK_SECRET`, `KHAI_DEFAULT_REGION`, `KHAI_SEED_DEMO`). |
| `.gitignore` | 87 | Excludes `data/`, `*.db*`, `.env`, `__pycache__/`, `.pytest_cache/`. |
| `README.md` | 5,957 | Quickstart, architecture overview, capabilities, and safety notice. |
| `docs/GLOBAL_HOSPITAL_AUTOMATION_BLUEPRINT.md` | 3,200 | Mapping of China, Singapore, and Australia hospital automation patterns into KHAI modules. |
| `docs/MONETISATION_AND_GO_TO_MARKET.md` | 3,274 | B2B pricing matrix across 6 currencies, add-ons, entitlement gates, and ethical data policy. |
| `docs/PILOT_PLAYBOOK_AND_ROI.md` | 1,740 | 90-day 1-clinic pilot protocol and 5 operational KPIs. |
| `docs/B2B_MSA_DPA_SLA_TEMPLATE.md` | 2,117 | Commercial MSA, multi-jurisdiction DPA, and SLA reference template for legal counsel review. |
| `docs/PRODUCTION_DEPLOYMENT_CHECKLIST.md` | 2,376 | Exact production launch commands plus external real-world prerequisites. |

### Automated Verification Suite (`tests/`)
| File | Size (bytes) | Coverage |
| --- | ---: | --- |
| `tests/test_hospital_os.py` | 19,113 | 8 test methods covering health/meta/metrics, RBAC & SHA-256 audit tamper detection, HL7 v2 + automated agents + FHIR `$everything`, FHIR Bundle + `khai-sync-v2`, 5-checkpoint closed-loop medication, MDT sign-off + 1-page PDF + consent revocation + Guide refusal, B2B monetisation plans + `402` entitlements + PO invoices, and production secret guards + password rotation + admin user creation + HMAC-SHA256 payment webhooks + MLLP/GB18030 HL7 `ACK` + DICOMweb PACS ingest + rail validator + pilot KPIs. |
| `tests/test_ui_e2e.py` | 6,050 | Headless browser Playwright E2E test driving login, sweep, region/language switching, patient registration, HL7/DICOMweb/rail validation, Guide, hash-chain audit verify, and Plans & Licensing switching/invoice settlement with zero console/page errors and zero HTTP ≥400 responses. |

---

## 3. Complete Endpoint Reference

### Public Storefront & Self-Serve Consumer Checkout (`No Staff Login Required`)
- `GET /api/store/catalog` — Localized Consumer (`CONSUMER_FREE`, `CONSUMER_CARE_PRO`, `FAMILY_CARE_CIRCLE`) and Hospital plans with regional tax rates and disclosures
- `POST /api/store/checkout` — Creates `consumer_orders` + itemized `invoices`, activates `$0` plans immediately, or launches Stripe Live / Sandbox checkout
- `POST /api/store/checkout/<order_uid>/confirm-sandbox` — Settles Sandbox test checkout via HMAC-SHA256 webhook and provisions `license_key`, `participant_code`, and `khai-sync-v2` device token
- `GET /api/store/orders/<order_uid>` — Order & activation status lookup
- `GET /api/store/orders/<order_uid>/receipt.pdf` — Downloadable PDF purchase receipt & activation certificate
### Public / Operational / Auth
- `GET /` — Public Consumer & Hospital Storefront + Staff Sign-In + Command Center UI
- `GET /healthz` — Liveness & active region metadata
- `GET /readyz` — SQLite + Fernet crypto readiness probe
- `GET /metrics` — Prometheus exposition metrics
- `GET /api/meta` — Regions, i18n bundles, version, active region
- `POST /api/auth/login` — Staff authentication (returns HS256 JWT)
- `POST /api/auth/change-password` — Staff password rotation (12+ chars)
- `GET` / `POST /api/admin/users` — Admin staff provisioning (`admin`)
- `POST /api/site/region` — Switch active hospital region (`admin`, `coordinator`)

### Clinical Workflows, Patients & Agents
- `GET /api/dashboard` — KPIs, ageing review queue, agent proposals, HL7 inbox
- `GET /api/pilot/metrics` — 5-metric 90-day pilot outcome report
- `POST /api/agents/sweep` — Run all 5 agents across hospital cohort (`admin`, `coordinator`, `clinician`)
- `POST /api/proposals/<proposal_uid>/decision` — Clinician `accepted` / `edited` / `rejected` sign-off
- `POST /api/tasks/<task_uid>/resolve` — Resolve ageing task (role-checked)
- `GET` / `POST /api/patients` — Cohort list & patient registration (quota-checked)
- `GET /api/patients/<code>` — Longitudinal record (decrypted days, LOINC obs, meds, studies, proposals, consents, masked identity links)
- `GET /api/patients/<code>/one-pager.pdf` — Downloadable 1-Page Clinician Brief PDF
- `POST /api/patients/<code>/consent` — Grant or revoke consent (revocation disables MRN links & sync tokens)
- `POST /api/patients/<code>/identity-link` — Consent-gated encrypted MRN/ABHA/IHI link (`coordinator`, `admin`)

### Closed-Loop Medication, Imaging/MDT & Follow-Up
- `GET /api/medications/workspace` — Orders, dispenses, discrepancies
- `POST /api/medications/orders` — Sign `MedicationRequest` (`closed_loop_meds` entitlement)
- `POST /api/medications/dispense` — Pharmacist `MedicationDispense` + QR token
- `POST /api/medications/handover/<dispense_uid>` — Confirm QR handover
- `POST /api/medications/discrepancies/<id>/resolve` — Resolve discrepancy with mandatory note
- `GET /api/mdt/workspace` — Diagnostic studies & MDT cases
- `POST /api/studies` — Order radiology/pathology study (`mdt_orchestrator` entitlement)
- `POST /api/studies/<study_uid>/signoff` — Specialist sign-off
- `POST /api/mdt/<case_uid>/decide` — Record MDT consensus decision
- `GET` / `POST /api/followups` — Internet-Hospital virtual follow-ups (`internet_hospital` entitlement)
- `POST /api/followups/<followup_uid>/message` — Bounded follow-up messaging with read receipt
- `POST /api/guide` — Deterministic zero-hallucination Guide

### Interoperability, Billing & Audit
- `POST /api/hl7/ingest` — HL7 v2 (`ADT`/`ORU`/`ORM`, MLLP + UTF-8/GB18030) + returns HL7 `ACK` (`hl7_bridge` entitlement)
- `POST /api/dicomweb/studies` — DICOMweb QIDO-RS / Orthanc JSON study ingest (`mdt_orchestrator` entitlement)
- `POST /fhir/Bundle` — FHIR R4 Bundle ingestion
- `GET /fhir/Patient/<code>/$everything` — FHIR R4 `$everything` Bundle export
- `GET /api/interop/validate-rail/<code>` — National rail structural conformance check
- `POST /api/devices/register` — Register `khai-sync-v2` mobile device token
- `POST /api/sync` — `khai-sync-v2` encrypted day sync
- `GET /api/billing/workspace` — Multi-currency plans, add-ons, active quotas, invoices
- `POST /api/billing/subscribe` — Change plan / issue PO invoice (`admin`)
- `POST /api/billing/invoices/<invoice_uid>/mark-paid` — Settle PO invoice (`admin`)
- `POST /api/billing/webhooks/payment` — HMAC-SHA256 signed & deduplicated payment webhook
- `GET /api/audit` & `GET /api/audit/verify` — Audit log viewer & SHA-256 chain verification

---

## 4. Verification Results Observed

1. **`python -m unittest discover -s tests -v`** (executed in both `e:\khai` and `C:\Users\hp\Documents\Default Project\khai-hospital-os`):
   - **10/10 tests passed (`OK`)**, including 9 backend/security/interoperability/billing/consumer-storefront tests and 1 full headless Microsoft Edge Playwright UI E2E test covering the public consumer checkout flow + all 7 hospital tabs with zero console/page errors and zero HTTP `>=400` responses.
2. **`python khai-tracker-android\tools\check.py`** (in `C:\Users\hp\Documents\Default Project`):
   - **clean (0 warning(s))**.
3. **`python khai-sync-server\test_sync.py`** (in `C:\Users\hp\Documents\Default Project`):
   - **10/10 tests passed (`OK`)**.

---

## 5. External Real-World Actions Still Required (Outside Codebase)

1. Provision production cloud/on-prem hosting, DNS, TLS certificates, and monitored `privacy@` / `security@` mailboxes.
2. Configure live payment processor merchant accounts (Stripe / Razorpay / PayNow) and webhook secret.
3. Complete an independent third-party penetration test and sign jurisdiction-specific DPIAs.
4. Perform native-speaker clinical & consent translation QA for draft locales (`zh-SG`, `ms`, `ta`, `ar`, `fr`, `de`, `ja`, `ko`, `id`, and Android draft locales).
5. Run physical Android hardware QA, production keystore signing, and Google Play Health App / Data Safety submission for `khai-tracker-android`.
6. Execute formal MSA/DPA agreements, confirm local regulatory scope (NMPA / HSA / TGA / CDSCO / EU MDR / FDA), and launch a 90-day pilot at one partner clinic.
