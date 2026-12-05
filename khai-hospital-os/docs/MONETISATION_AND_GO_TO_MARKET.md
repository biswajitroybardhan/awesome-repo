# KHAI Hospital OS — Monetisation Plans & Global Go-To-Market

Owner: **Biswajit Roy Bardhan / KHAI**

## 1. Core Commercial Principle

KHAI monetises **B2B hospital/clinic workflow automation, interoperability infrastructure, and enterprise SLAs**—**never** by selling identifiable or raw patient data and **never** via third-party advertising. This aligns cleanly with China's PIPL, Singapore's PDPA/HCSA, Australia's Privacy Act (APP), India's DPDP Act 2023, the EU's GDPR/EHDS, and US HIPAA.

## 2. Subscription Tiers (Multi-Currency)

| Tier | Code | USD / mo | SGD / mo | AUD / mo | CNY / mo | INR / mo | EUR / mo | Capacity & Core Capabilities |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **District / Public Pilot** | `COMMUNITY_OPEN` | \$0 | S\$0 | A\$0 | ¥0 | ₹0 | €0 | Up to **250 patients**, **3 seats**; offline-first `khai-sync-v2`, 1-page Clinician PDF, FHIR R4 `$everything`, SHA-256 audit |
| **Outpatient & Polyclinic Loop** | `CLINIC_PRO` | \$299 | S\$399 | A\$449 | ¥2,150 | ₹24,900 | €279 | Up to **2,500 patients**, **25 seats**; adds **5-Checkpoint Closed-Loop Medication**, **HL7 v2 Bridge**, and **Internet-Hospital Follow-Up** |
| **Smart Hospital & MDT Suite** | `HOSPITAL_ENTERPRISE` | \$1,490 | S\$1,990 | A\$2,250 | ¥10,800 | ₹124,000 | €1,390 | Up to **25,000 patients**, **500 seats**; adds all **5 Clinical & Ops Agents**, **Radiology/Pathology MDT Case Packs**, **6 Region Adapters**, and Prometheus `/metrics` |
| **Health Cluster / Sovereign Rail** | `CLUSTER_NATIONAL` | \$6,500+ | S\$8,710+ | A\$9,880+ | ¥46,800+ | ₹546,000+ | €6,045+ | **1M+ cohort scale**, sovereign VPC/on-prem federation, custom national-rail connectors (CN Internet-Hospital, SG NEHR, AU My Health Record, IN ABDM), 24/7 SLA & DPIA/SaMD dossier support |

*Annual billing applies a **15% commitment discount** (`annual = 1` in `GET /api/billing/workspace`).*

## 3. Enterprise Add-Ons & Expansion Revenue

1. **Brownfield HIS / PACS / LIS Integration Pack (`HL7_PACS_ONBOARDING`, \$3,500 one-time):** Fixed-scope HL7 v2 (`ADT`/`ORU`/`ORM`) + DICOMweb middleware onboarding per legacy hospital.
2. **Additional 1,000 Active Patients Block (`EXTRA_1000_PATIENTS`, \$95/mo):** Linear scaling as chronic-care enrollment grows.
3. **Internet-Hospital SMS / Video / WhatsApp Gateway (`TELE_GATEWAY_BUNDLE`, \$190/mo):** Metered follow-up messaging & virtual tele-review rooms.
4. **Jurisdiction DPIA, SaMD & Native Clinical Translation QA (`COMPLIANCE_LOCALIZATION_PACK`, \$4,500 per country launch):** Clinical-grade localization sign-off and DPIA documentation per market.

## 4. Technical Entitlement Enforcement

Plans are enforced directly in `khai_hospital/billing.py` and `khai_hospital/app.py`:
- Lower tiers (`COMMUNITY_OPEN`) automatically block enterprise-only endpoints (`POST /api/hl7/ingest`, `POST /api/medications/orders`, `POST /api/studies`, `POST /api/followups`) and over-quota patient registrations with HTTP **`402 Payment Required`** (`entitlement_required`), directing administrators to `POST /api/billing/subscribe` or the **Plans & Licensing** UI tab.
- Every subscription change and B2B purchase-order invoice (`issued_po` → `paid`) is recorded in the tamper-evident SHA-256 hash-chained `audit_log`.
