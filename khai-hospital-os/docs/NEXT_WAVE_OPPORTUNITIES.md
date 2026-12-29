# KHAI Hospital OS — Next-Wave Opportunities

**Owner:** Biswajit Roy Bardhan / KHAI
**Baseline:** verified against the repository at commit `54fd336` (`origin/master`).
**Status:** internal working backlog. This is **not** a buyer-facing proof artefact and **not** a claim of certification, endorsement or participation. `/api/admin/readiness` remains authoritative for what is evidenced.

> **Scope note:** this document covers opportunities *not already tracked* in [`CAPABILITY_GAP_REGISTER.md`](CAPABILITY_GAP_REGISTER.md) or [`WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md`](WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md). Where an item overlaps an existing gap (for example SBOM in `G-18`), the new part is called out explicitly.
>
> **Safety guardrail:** every item must be delivered as documentation, configuration, governance workflow, or non-autonomous product capability. No autonomous refill, dispense, prescribe, diagnose or booking; no image interpretation by KHAI; no PHI in sales/research flows; no external browser fetches or inline scripts/styles.

---

## 1. Time-sensitive external windows

| ID | Opportunity | Why now | First concrete step | Proposed owner | Effort | Priority | Status |
|---|---|---|---|---|---|---|---|
| N-01 | **HIMSS AI Outcomes Framework alignment** | HIMSS signed a founding MOU at HIMSS26 APAC in Singapore on 24 Aug 2026 with SingHealth, NUH, Asan, SNUH and Taichung Veterans General. Formal launch is planned for HIMSS27 (Mar 2027); peer review/publication 2028. The framework measures the **Quintuple Aim** — patient experience, population health, workforce, equity, financial value — plus organisational readiness and governance. KHAI's pilot CSV already speaks part of this language. | Write a vendor-neutral methodology note mapping existing pilot metrics to the five domains + governance/readiness. Explore a *measurement* relationship through a pilot hospital. **Do not claim HIMSS endorsement, membership or participation.** | Product Owner + Pilot Lead | Medium | P1 | Draft shipped (`docs/HIMSS_OUTCOMES_METHODOLOGY_NOTE.md`: vendor-neutral mapping of existing pilot/governance measures to the Quintuple Aim + proposed baseline → shadow → endline protocol; no HIMSS relationship, clinical validation or outcome evidence) |
| N-02 | **EU Cyber Resilience Act operational readiness** | CRA Article 14 reporting obligations have applied since **11 Sep 2026** (24h early warning; 72h notification; final report 14 days after corrective/mitigating measure for AEVs, 1 month after 72h notification for severe incidents); main obligations apply from **11 Dec 2027**. On-prem/hybrid KHAI deployments are products with digital elements; pure SaaS is outside CRA but may fall under NIS2. `G-18` lists SBOM as an artefact — the new part here is the **operational duty**. | Publish a coordinated vulnerability disclosure policy and `security.txt`, an Art. 14 notification runbook + incident template, a stated support period with patch SLAs, and a machine-readable SBOM per release. | Security Lead | Small–Medium | P0 | Baseline shipped (not independently assessed) |
| N-03 | **Accessibility conformance evidence** | **EN 301 549 v4.1.1** (published Sep 2026) adopts WCAG 2.2; the European Accessibility Act has been enforceable since 28 Jun 2025. NHS **DTAC** makes usability/accessibility one of five assessment domains. NSW and Queensland tender guidance ask for a recent **ACR/VPAT** and testing with assistive-technology users. Existing KHAI docs mention WCAG/GIGW aspirations but contain no conformance artefact. | Produce an ACR for the portal and staff console; keyboard-only and screen-reader test the appointment-confirm flow; check Emergency Card and report PDFs for accessibility. Note: v4.1.1 is not yet cited in the EU Official Journal — the current legal reference remains v3.2.1 (WCAG 2.1 AA). | Product Owner + Frontend Lead | Medium | P1 | Partial (`aria-pressed`, `aria-live`, explicit confirm `aria-label`, keyboard-only Playwright assertions on the appointment-confirm flow, and honest draft `docs/ACCESSIBILITY_SELF_ASSESSMENT.md`; no ACR/VPAT, assistive-tech user testing, contrast/reflow/PDF audit — still procurement gaps) |
| N-04 | **Australia procurement alignment** | Australia's **Digital Health Procurement Guidelines** were updated 14 Dec 2026 and are explicitly designed to be linked into tender documents, with a National Digital Health Standards Catalogue. This is a more specific AU entry point than generic regional positioning. | Map existing controls to the catalogue; publish a one-page AU tender-ready matrix with explicit gaps. | Sales Lead + Security Lead | Small | P2 | Draft shipped (`docs/AU_AND_NHS_PROCUREMENT_ALIGNMENT.md` §1 maps in-repo controls to common catalogue themes with explicit unmet items; no catalogue conformance or Australian approval claim) |

---

## 2. Product capabilities not yet tracked

| ID | Capability | Why it's different | Proposed owner | Effort | Priority | Status |
|---|---|---|---|---|---|---|
| N-05 | **Shadow mode / observe-only deployment** | Run read-only against live HL7/FHIR feeds; generate proposals into a sandbox queue; take **zero** clinical actions. Collect acceptance and override data for 30–60 days before enabling human-signed actions. This productises the "small scenario → quantitative evidence → trust" method and is the lowest-risk entry into a cautious hospital. Must remain strictly read-only and auditable. | Product Owner + Engineering Lead | Medium | P1 | Delivered (`khai_hospital/shadow.py`, `KHAI_SHADOW_MODE=1`, `KHAI_SHADOW_DB_PATH`, `/api/shadow/*`): source DB opened `mode=ro` + `query_only=ON` with SHA-256 verified before/after every sweep, app-level write guard blocks all clinical mutations (`403 shadow_mode_read_only`), PHI-free `code_digest` proposals + separate hash-chained audit queue, human accept/reject/override evidence. Not a production safety bypass; 30–60 days of real deployment evidence still required — `docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md`) |
| N-06 | **Human-factors / automation-bias telemetry** | `clinician_override_rate_pct` exists, but not acceptance-without-edit, time-to-decision, dismissal rate, alert burden, or override distribution by role. These answer FDA criterion 4 (independent review) and feed the HIMSS workforce domain. Metrics must be de-identified and never used to rank individual clinicians punitively. | Clinical Governance Lead + Data Lead | Medium | P1 | Delivered (`khai_hospital/governance.py` `compute_human_factors_telemetry`, `GET /api/governance/human-factors`, embedded in `/api/governance/oversight-evidence` and `/api/admin/readiness`): PHI-free aggregate acceptance-without-edit, edit/reject/override rates, role distribution, median time-to-decision and alert burden with k≥5 cell suppression and zero per-clinician rows. Not a clinical validation or workforce-study result. |
| N-07 | **Federated multi-site benchmarking** | Sites compute aggregates locally; only de-identified aggregate metrics leave each site. Enables chain-wide comparison where centralising patient data is legally impossible — an answer to the tenancy/privacy tension in `G-16`. | Engineering Lead + Security Lead | Large | P2 | Not started |
| N-08 | **Outage / continuity mode** | Offline-first sync metadata exists, but there is no explicit degraded-network workflow with paper fallback, queued proposals, and auditable reconciliation after reconnect. Hospitals raise this in DR reviews (see `G-20`). | Engineering Lead + DevOps Lead | Medium | P2 | Shipped (`khai_hospital/continuity.py`, `/api/continuity/*`, `docs/CONTINUITY_AND_OUTAGE_MODE.md`: admin-declared outage pauses all mutating clinical endpoints with 503, PHI-free paper-fallback markers with identifier guard, human reconciliation required before resolution, audit-chained; no auto-replay, not HA/failover or DR evidence, `ha_dr` unchanged) |
| N-09 | **Public conformance fixtures + developer funnel** | Publish sanitised HL7 v2 and FHIR bundles, a synthetic-patient test pack, and a CI rail validator. Turns the existing `/api/interop/validate-rail/<code>` into an inbound-lead mechanism and builds the missing standards-authorship skill `S-01`. No PHI, no patient-derived payloads. | Interop Lead | Small–Medium | P2 | Baseline shipped (`conformance/fixtures/` synthetic FHIR R4 SG/IN bundles, HL7 v2 ORU, DICOMweb QIDO JSON + `tools/validate_conformance_fixtures.py`, 4/4 structural checks pass, and honest draft `GET /fhir/metadata` CapabilityStatement; no external validator reports or certification) |

---

## 3. Door-opening moves (the Qian-style method)

| ID | Move | Note | Proposed owner | Effort | Priority | Status |
|---|---|---|---|---|---|---|
| N-10 | **Standards-community participation** — HL7 FHIR Connectathon, ABDM sandbox, IHE activities | This is how a small vendor *contributes* to a standard instead of merely claiming conformance. Builds `S-01` without needing a sales title. Participation is not endorsement. | Interop Lead | Small–Medium | P1 | Not started |
| N-11 | **NHS DTAC self-assessment pack** | A completed DTAC form is what commissioners require before adoption — five domains including clinical safety, data protection, technical security, interoperability, usability/accessibility. Assemble from existing evidence; mark every unmet item honestly. | Product Owner + Security Lead | Medium | P2 | Draft gap analysis shipped (`docs/AU_AND_NHS_PROCUREMENT_ALIGNMENT.md` §2 covers all five DTAC domains with unmet items listed; not a completed DTAC submission or certifiable assessment) |
| N-12 | **Vendor-neutral maturity self-assessment** (EMRAM/AMAM-style, explicitly *not* an official HIMSS score) | Hospitals use maturity models to benchmark themselves. A self-assessment showing where KHAI fits gives discovery meetings a shared language. Never present it as an official rating or certificate. | Product Owner | Small | P2 | Draft shipped (`docs/VENDOR_NEUTRAL_MATURITY_SELF_ASSESSMENT.md`: theme-by-theme mapping of implemented controls to unmet evidence, no scores, badges, or official HIMSS rating) |

---

## 4. Suggested order

1. **N-02** — CRA disclosure policy, `security.txt`, Art. 14 runbook (24h/72h/final) + incident template, per-release SBOM (legally time-sensitive, modest effort). Baseline shipped; independent assessment still not evidenced.
2. **N-03** — accessibility ACR and keyboard/screen-reader testing (procurement blocker for NHS/EU/AU public sector).
3. **N-01 + N-06** — HIMSS Outcomes mapping note plus human-factors telemetry; these compound because the framework asks about workforce impact and governance.
4. **N-05** — shadow mode; the strongest safety-preserving commercial advantage in this list.
5. **N-04, N-10, N-11, N-12** — AU matrix, standards participation, DTAC pack, maturity self-assessment.
6. **N-07, N-08, N-09** — federated benchmarking, continuity mode, public fixtures (sequence N-07 after site hierarchy `G-16`).

---

## 5. Rules of truth

- No item moves to **Done** without an artefact that a stranger can inspect.
- External initiatives (HIMSS, ETSI, ENISA, Digital Health Australia) are *sources and target profiles*, never endorsement claims.
- Config checks passing is not independent assurance; certification language stays forbidden until independently audited.
- Every new metric, export or research flow stays minimum-necessary and PHI-free.
- When an opportunity becomes a tracked deliverable, add it to [`CAPABILITY_GAP_REGISTER.md`](CAPABILITY_GAP_REGISTER.md) and update `/api/admin/readiness` in the same change where the gap is buyer-visible.

---

## 6. Sources consulted

- [HIMSS — Measuring the Value of AI in Healthcare: AI Outcomes Framework](https://www.himss.org/news-center/measuring-the-value-of-ai-in-healthcare-world-s-first-ai-outcomes-framework-will-prove-impact-for-health-systems/) and [HIMSS26 APAC report](https://www.himss.org/news-center/himss26-apac-re-engineering-health-systems-in-the-ai-era).
- [Healthcare IT News — HIMSS signs MOU with five APAC health organisations](http://www.healthcareitnews.com/news/asia/himss-announces-initiative-measure-impact-ai-healthcare).
- [European Commission — Cyber Resilience Act summary](https://digital-strategy.ec.europa.eu/en/policies/cra-summary); [EHDS and CRA for health software](https://nebrino.de/en/guides/ehds-cra-health-software); [ENISA procurement guidelines (Jul 2026)](https://www.enisa.europa.eu/sites/default/files/2026-07/Procurement%20guidelines%20for%20the%20cybersecurity%20of%20hospitals%20and%20healthcare%20providers.pdf).
- [ETSI EN 301 549 v4.1.1 (Sep 2026)](https://www.etsi.org/deliver/etsi_en/301500_301599/301549/04.01.01_60/en_301549v040101p.pdf); [AccessibleEU update note](https://accessible-eu-centre.ec.europa.eu/content-corner/news/european-accessibility-standard-en-301-549-has-been-updated-2026-09-07_en); [NHS DTAC](https://transform.england.nhs.uk/key-tools-and-info/digital-technology-assessment-criteria-dtac); [NSW accessibility procurement](https://www.nsw.gov.au/nsw-government/digital-nsw/accessibility-and-inclusivity-toolkit/build-and-buy/buy).
- [Digital Health Australia — Digital Health Procurement Guidelines (14 Dec 2026)](https://www.digitalhealth.gov.au/digital-health-standards/digital-health-procurement-guidelines).
