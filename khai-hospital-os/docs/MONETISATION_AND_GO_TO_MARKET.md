# KHAI Hospital OS — Monetisation Plans & Global Go-To-Market

Owner: **Biswajit Roy Bardhan / KHAI**

## 1. Core Commercial Principle

KHAI monetises **B2B hospital/clinic workflow automation, interoperability infrastructure, and enterprise SLAs**—**never** by selling identifiable or raw patient data and **never** via third-party advertising. This aligns cleanly with China's PIPL, Singapore's PDPA/HCSA, Australia's Privacy Act (APP), India's DPDP Act 2023, the EU's GDPR/EHDS, and US HIPAA.

## 2. Consumer & Family Self-Serve Tiers (`B2C`, Public Storefront `/api/store/*`)

| Tier | Code | USD / mo | SGD / mo | AUD / mo | CNY / mo | INR / mo | EUR / mo | Capacity & Core Capabilities |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Personal Health Log** | `CONSUMER_FREE` | \$0 | S\$0 | A\$0 | ¥0 | ₹0 | €0 | 1 profile, 1 synced device, daily food/BP/glucose/medicine log, 1-page Clinician PDF, grounded read-aloud Guide |
| **Personal Care Plus** | `CONSUMER_CARE_PRO` | \$9 | S\$12 | A\$14 | ¥65 | ₹499 | €8 | Up to 3 synced devices, **Patient Portal** (home vitals, trends, QR bag verification, **1 tele-consult credit/mo**), portable FHIR `$everything`, Emergency Card PDF |
| **Family & Elderly Care Circle** | `FAMILY_CARE_CIRCLE` | \$19 | S\$25 | A\$29 | ¥139 | ₹999 | €18 | Up to **5 family members**, **Family Caregiver Alert Circle** (`GET /api/caregiver/summary`), **3 tele-consult credits/mo**, QR handover verification, Emergency Card & FHIR exports |

Consumer checkout also supports one-time & monthly add-ons (`CARE_PACK_3_VISITS` — 3 Tele-Consult & Dietitian Review Credits, \$24 / ₹1,499; `CAREGIVER_CIRCLE_ADDON` — \$5/mo), calculates regional tax (`SG` 9% GST, `AU` 10% GST, `IN` 18% GST, `CN` 6% VAT, `EU` 20% VAT), routes to Stripe Checkout when `STRIPE_SECRET_KEY` is configured (or Sandbox Test Mode otherwise), automatically provisions a `license_key`, `participant_code`, `khai-sync-v2` device token, **Patient Portal invite (`access_code` + `pin`)**, and tele-consult credits upon settlement, and issues a downloadable PDF receipt (`/api/store/orders/<order_uid>/receipt.pdf`).

## 3. Hospital & Clinic Subscription Tiers (`B2B`)

| Tier | Code | USD / mo | SGD / mo | AUD / mo | CNY / mo | INR / mo | EUR / mo | Capacity & Core Capabilities |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **District / Public Pilot** | `COMMUNITY_OPEN` | \$0 | S\$0 | A\$0 | ¥0 | ₹0 | €0 | Up to **250 patients**, **3 seats**; offline-first `khai-sync-v2`, 1-page Clinician PDF, FHIR R4 `$everything`, SHA-256 audit, consent-scoped read-only **patient portal** |
| **Outpatient & Polyclinic Loop** | `CLINIC_PRO` | \$299 | S\$399 | A\$449 | ¥2,150 | ₹24,900 | €279 | Up to **2,500 patients**, **25 seats**; adds **5-Checkpoint Closed-Loop Medication**, **HL7 v2 Bridge**, **Internet-Hospital Follow-Up**, **patient portal**, and the **Bedside Clinical Toolkit** (47 calculators, 16 emergency playbooks, 38-rhythm ECG library with drills, reference cards, offline reference cache, daily case & team leaderboard) |
| **Smart Hospital & MDT Suite** | `HOSPITAL_ENTERPRISE` | \$1,490 | S\$1,990 | A\$2,250 | ¥10,800 | ₹124,000 | €1,390 | Up to **25,000 patients**, **500 seats**; adds all **5 Clinical & Ops Agents**, **Radiology/Pathology MDT Case Packs**, **6 Region Adapters**, Prometheus `/metrics`, **patient engagement** (check-ins, refill & appointment requests), and the full **Bedside Clinical Toolkit** (playbooks, ECG lab and offline reference cache) with streak/accuracy learning analytics |
| **Health Cluster / Sovereign Rail** | `CLUSTER_NATIONAL` | \$6,500+ | S\$8,710+ | A\$9,880+ | ¥46,800+ | ₹546,000+ | €6,045+ | **1M+ cohort scale**, sovereign VPC/on-prem federation, custom national-rail connectors (CN Internet-Hospital, SG NEHR, AU My Health Record, IN ABDM), 24/7 SLA & DPIA/SaMD dossier support, **patient engagement** |

*Annual billing applies a **15% commitment discount** (`annual = 1` in `GET /api/billing/workspace`).*

## 3. Enterprise Add-Ons & Expansion Revenue

1. **Brownfield HIS / PACS / LIS Integration Pack (`HL7_PACS_ONBOARDING`, \$3,500 one-time):** Fixed-scope HL7 v2 (`ADT`/`ORU`/`ORM`) + DICOMweb middleware onboarding per legacy hospital.
2. **Additional 1,000 Active Patients Block (`EXTRA_1000_PATIENTS`, \$95/mo):** Linear scaling as chronic-care enrollment grows.
3. **Internet-Hospital SMS / Video / WhatsApp Gateway (`TELE_GATEWAY_BUNDLE`, \$190/mo):** Metered follow-up messaging & virtual tele-review rooms.
4. **Jurisdiction DPIA, SaMD & Native Clinical Translation QA (`COMPLIANCE_LOCALIZATION_PACK`, \$4,500 per country launch):** Clinical-grade localization sign-off and DPIA documentation per market.

## 4. Technical Entitlement Enforcement

Plans are enforced directly in `khai_hospital/billing.py` and `khai_hospital/app.py`:
- Lower tiers (`COMMUNITY_OPEN`) automatically block enterprise-only endpoints (`POST /api/hl7/ingest`, `POST /api/medications/orders`, `POST /api/studies`, `POST /api/followups`, and every `/api/toolkit/*` route) and over-quota patient registrations with HTTP **`402 Payment Required`** (`entitlement_required`), directing administrators to `POST /api/billing/subscribe` or the **Plans & Licensing** UI tab.
- Every subscription change and B2B purchase-order invoice (`issued_po` → `paid`) is recorded in the tamper-evident SHA-256 hash-chained `audit_log`.
