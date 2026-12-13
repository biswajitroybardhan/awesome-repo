# Public-Sector Deployment Plan — India States & Developing Nations

Owner: **Biswajit Roy Bardhan / KHAI**

Status: planning document. Nothing in this document claims a government partnership,
endorsement, certification, or procurement award. Every program status below must be
verified against the live source before it is used in a proposal or on a website.

---

## 0. Executive summary

1. **Sell the operating layer, not a replacement HIS.** KHAI Hospital OS is positioned
   as a facility-level clinical-automation and interoperability layer that plugs into the
   systems governments already own (state HMIS, DHIS2, OpenMRS, legacy HL7 v2), not as a
   rip-and-replace EMR.
2. **India first, through ABDM.** The fastest credible route is ABDM sandbox conformance
   (ABHA, HIP/HIU, consent artefacts, NRCeS FHIR profiles) plus a district-hospital pilot
   funded by an existing state/donor budget line. GeM listing and a rate contract follow
   evidence, not precede it.
3. **Developing nations next, through donors and local partners.** Enter as a technology
   sub-awardee/partner to ministries, NGOs, and system integrators already inside
   World Bank, Global Fund, Gavi, UNICEF, and WHO-funded programs. Publish as a digital
   public good to qualify for that channel.
4. **Open-core + paid support.** Free core for public PHC/CHC facilities; revenue from
   support SLAs, implementation, training, and country packages. Never from patient data.
5. **Two decision gates decide the program:** (a) ABDM sandbox conformance + one Indian
   district pilot with measured outcomes; (b) one donor-funded country deployment with a
   local partner. If either gate fails on evidence, stop and re-scope rather than adding
   countries.

---

## 1. Strategic position

### What KHAI is in this market

- A **clinical workflow and coordination layer** for public facilities: triage, NEWS2
  early warning, closed-loop medication, MDT, follow-up, bed/capacity flow.
- An **interoperability adapter**: FHIR R4, HL7 v2, ABDM HIP/HIU, DHIS2 aggregate export,
  OpenHIE/OpenHIM-compatible interfaces.
- An **offline-first edge** for PHC/CHC/rural facilities with intermittent power and
  connectivity, paired with the Android tracker.
- A **governance layer**: consent records, hash-chained audit, retention/archival,
  offline-sync health.

### What KHAI is not (and must not claim)

- Not a national EHR, not a state HMIS replacement, not a payer/claims engine.
- Not a diagnostic device. NEWS2/sepsis outputs are decision support with mandatory
  human review; keep that boundary in every government document.
- Not "AI doctors", not "replaces clinicians", not "government-approved".
- Not a data broker. No sale, sharing, or secondary use of identified patient data.

### The public-sector wedge

Public health systems rarely buy a new EMR, but they do fund:

- reducing **time-to-escalation** for deteriorating inpatients,
- **medication safety** and closed-loop dispensing,
- **bed turnover / discharge flow** in district hospitals,
- **follow-up completion** for chronic and post-discharge patients,
- **data completeness** for national reporting (DHIS2/ABDM),
- **offline continuity** where connectivity is unreliable.

KHAI's existing modules map directly to those budget lines.

---

## 2. Offer architecture

| Offer | Buyer | Scope | Revenue model |
| --- | --- | --- | --- |
| **PHC/CHC Public Good** | State NHM, district health society | Core workflow + offline sync + FHIR/ABDM export for one facility | Free licence; paid support/training optional |
| **District Hospital Pilot** | District administration, medical college, state innovation budget | 3–5 facilities, NEWS2, meds loop, bed board, follow-up, dashboards | Fixed-fee pilot + support |
| **State Integration Layer** | State health department / ABDM state mission / SI prime | ABDM HIP/HIU, DHIS2 export, HL7 v2 bridge, multi-facility tenancy, SLA | Annual enterprise licence + implementation |
| **Country Package (global)** | Ministry, donor project, NGO consortium | Localized deployment, in-country hosting, integrations, training, support | Country licence + support + implementation sub-award |

---

## 3. India: policy and technical readiness

### 3.1 Compliance and program map (verify live status before each proposal)

| Area | Instrument / program | What KHAI must demonstrate |
| --- | --- | --- |
| Health data exchange | Ayushman Bharat Digital Mission (ABDM): ABHA, HPR, HFR, HIP/HIU, consent manager | Sandbox-conformant HIP/HIU, consent artefact lifecycle, FHIR R4 (NRCeS profiles) |
| Privacy | Digital Personal Data Protection (DPDP) Act 2023 and its rules | Notice + consent, purpose limitation, erasure, breach process, grievance officer, data residency in India |
| Medical devices | CDSCO Medical Devices Rules 2017 (SaMD classification) | Classification memo; narrow claims; clinical safety case; human oversight; no autonomous diagnosis |
| Records/retention | DPDP erasure + applicable health record retention rules | Configurable retention, audited purge, legal-hold override |
| Procurement | GeM, state e-procurement, NHM PIP, state health society budgets, CSR (Schedule VII) | Seller registration, rate card, pilot MoU, tender-ready compliance dossier |
| Security | CERT-In empanelled audit, VAPT, ISO 27001 roadmap | Audit report, remediation log, secure SDLC, incident response runbook |
| Accessibility/localization | GIGW/WCAG practices, Indian language UI | Hindi + at least one state language, clinical translation QA, low-bandwidth UI |
| Clinical governance | Hospital ethics committee / IEC for pilots | Protocol, consent, data-sharing agreement, safety monitoring plan |

**Positioning note:** ABDM is an evolving program. Build against the published sandbox
specifications and re-run conformance before every government submission.

### 3.2 Technical gap closure (current repo → government-ready)

| # | Workstream | Current state | Needed | Effort (person-weeks) |
| --- | --- | --- | --- | --- |
| T1 | ABDM HIP/HIU adapter | Reference HIP adapter in `abdm.py`: discovery, consent artefacts, consent-scoped FHIR export, encrypted outbox, callback token (uncertified; no HIU or gateway client) | Sandbox registration, HIU flow, gateway client + delivery worker, JWT/mTLS callback verification, idempotency | 8–12 |
| T2 | NRCeS/ABDM FHIR conformance | Profile metadata overlay + fixture conformance runner | Full profile validation harness, required code systems (SNOMED CT India, LOINC, ICD-10), terminology validation | 4–6 |
| T3 | Identity and consent | ABHA link with hash + encrypted value + masked display; consent scope/revocation enforced | HPR/HFR lookup, DPDP consent receipts, revocation propagation, consent-manager signature verification | 4–6 |
| T4 | Scale and tenancy | Single SQLite database | PostgreSQL support, facility tenancy, migrations, backup/restore, HA runbook, load test | 8–12 |
| T5 | Offline edge hardening | Android sync v2 | Conflict resolution policy, store-and-forward for labs/meds, low-storage mode, signed updates | 6–8 |
| T6 | Government integrations | HL7 v2, DICOMweb, FHIR | DHIS2 aggregate/tracker push, OpenHIM/OpenHIE adapter, state HMIS ADT/ORU bridge | 6–10 |
| T7 | Localization/accessibility | i18n bundle (en + partial) | Hindi, Bengali, Tamil, Telugu, Marathi UI; clinical glossary QA; WCAG/GIGW pass | 4–6 |
| T8 | Security/compliance | Strict CSP, audit chain, DPIA draft | VAPT, CERT-In audit, ISO 27001 gap closure, DPDP records, SaMD memo | 12–16 (parallel) |
| T9 | Deployment packaging | Flask + waitress, Docker example | On-prem installer, air-gapped mode, PHC hardware BOM (mini-PC, UPS, 4G), monitoring bundle | 4 |
| T10 | Evidence instrumentation | `/api/pilot/metrics`, dashboards | Evaluation toolkit, baseline/endline export, de-identified analytics | 3–4 |

**Sequencing:** T2 → T1 → T3 (ABDM vertical slice), T4 and T8 in parallel, T6/T7 before
the first state demo, T5/T9 before any rural site.

### 3.3 State selection

Score states on evidence, not enthusiasm. Weighted criteria:

| Criterion | Weight | Evidence source |
| --- | --- | --- |
| Active ABDM sandbox/state mission activity | 25% | ABDM sandbox participant lists, state health department notices |
| District hospital + medical college density | 20% | NHM/state health society facility lists |
| Existing digital health budget line or innovation cell | 15% | State budget documents, NHM PIP |
| Language and localization feasibility | 10% | State official language(s), clinical reviewers available |
| Procurement track record with health-tech pilots | 15% | Prior GeM/tender awards, published pilots |
| Security/data-residency hosting availability | 15% | State cloud/MeghRaj availability, NIC state unit |

**Shortlist approach (verify before outreach):** evaluate Kerala, Tamil Nadu,
Andhra Pradesh, Telangana, Karnataka, Maharashtra, Gujarat, Odisha, Uttar Pradesh,
West Bengal, and the North-East states as candidate *evaluation* set — not as claimed
partners. Pick one lighthouse state and one fast-follower. Do not spread across more
than two states in year one.

### 3.4 Stakeholder map (India)

| Stakeholder | Interest | Entry ask |
| --- | --- | --- |
| Principal Secretary / Secretary (Health) | Outcomes, political cover, budget | 1-page outcome brief + pilot proposal |
| NHM Mission Director | PIP utilization, district performance | Innovation budget line, district pilot |
| State Health Agency (PM-JAY) CEO | Claims, empanelment, beneficiary flow | Read-only integration discussion; no claims scope in v1 |
| ABDM State Mission / eHealth cell | Sandbox conformance, HFR/HPR adoption | Technical conformance demo |
| Director Health Services / CMO | Facility operations | Bed board + early-warning demo in their hospital |
| Medical college dean + physician champion | Clinical evidence, teaching | Ethics-approved pilot, publication |
| State IT/e-Governance (SeMT) | Security, hosting, standards | Architecture + VAPT + data-residency pack |
| NIC state unit / incumbent HMIS vendor | Integration ownership | Partner, do not displace: ADT/ORU bridge |

### 3.5 Entry motions and procurement ladder

| Stage | Motion | Duration | Gate to next stage |
| --- | --- | --- | --- |
| 0. Credibility | ABDM sandbox conformance, DPGA/public-goods application, security pack | 0–3 months | Sandbox conformance report; VAPT booked |
| 1. Demonstration | Clinical demo at a medical college/district hospital with synthetic data; physician champion signed | 1–3 months | Written expression of interest from facility |
| 2. Funded pilot | 3–5 facilities, 6 months, grant/CSR/NHM innovation budget | 3–9 months | Baseline vs endline on 5 KPIs; zero critical safety incidents |
| 3. Departmental scale | District rollout with SI partner; GeM catalog + rate contract | 9–15 months | 2 paid districts or 1 state department order |
| 4. State framework | State-wide licence, ABDM/HMIS integration, 24/7 SLA | 15–30 months | State framework agreement or tender award |

**Parallel motions that shorten the cycle:**

- Apply to state government health-tech innovation challenges and incubators as they open.
- Register as a GeM seller early; publish a rate card aligned to the tiers in
  `MONETISATION_AND_GO_TO_MARKET.md`.
- Join an existing SI consortium responding to state HMIS/ABDM tenders as the clinical
  and FHIR layer instead of bidding as prime.
- Use CSR (Schedule VII health) and foundation grants to fund pilot delivery, never to
  fund core operations indefinitely.

### 3.6 Public-sector packaging (indicative; validate before quoting)

| Package | Scope | Indicative price |
| --- | --- | --- |
| PHC/CHC Public Good | 1 facility, ≤2,500 patients, core + offline sync | ₹0 licence; support ₹1.2–2.4 lakh/facility/year |
| District Pilot | 3–5 facilities, 6 months, training + evaluation | ₹15–40 lakh programme fee (cost-recovery possible via grant) |
| District Deployment | 10–25 facilities, ABDM/HMIS integration, SLA | ₹8–15 lakh/facility/year or district bundle |
| State Integration Layer | Multi-facility tenancy, ABDM HIP/HIU, DHIS2, 24/7 SLA | ₹40–80 lakh/year + implementation |
| Compliance/implementation add-on | DPIA, SaMD memo, localization QA, training | ₹4–10 lakh per state launch |

Rules: no per-patient data fees, no advertising, no exclusive data rights, source-code
escrow for government contracts, published exit/portability path (FHIR + CSV + DB dump).

### 3.7 Pilot design and evidence pack

**Design:** 3–5 facilities (1 district hospital, 2 CHCs, 1 medical college OPD),
6 months, pre/post with a comparison facility where feasible. Ethics committee approval
before enrolment. De-identified analysis only.

**Primary KPIs (already instrumented):**

- median time from abnormal vitals to clinician acknowledgement (NEWS2),
- % elevated NEWS2 patients with a documented escalation decision,
- medication discrepancy resolution rate,
- bed turnaround time and ED boarding hours,
- follow-up completion without travel,
- record completeness for national reporting,
- clinician override rate on agent proposals.

**Reference pack for the next buyer:** outcome dashboard, audit-chain verification,
VAPT summary, DPIA, SaMD classification memo, clinician testimonials, cost per facility,
and a deployment runbook. Publish only what the facility approves.

---

## 4. Developing nations

### 4.1 Channel map

| Channel | Examples (verify current calls) | KHAI role |
| --- | --- | --- |
| Multilateral/donor projects | World Bank health operations, Global Fund grants, Gavi health-system strengthening, UNICEF/UNDP/UNOPS procurement | Technology sub-awardee / vendor |
| Global goods ecosystem | Digital Public Goods Alliance registry, Digital Square-style calls, OpenHIE community | Open-source global good + implementation |
| NGO/implementing partners | Partners In Health-style providers, Medic/CHT implementers, local health NGOs | White-label clinical layer + support |
| Regional bodies | Africa CDC, AeHIN, Pacific Community (SPC), ECOWAS/SADC health programs | Standards-aligned reference deployment |
| Ministry direct | Lighthouse ministries with FHIR/DHIS2 momentum | Country package + local SI |

**Rule:** never enter a country without a local implementing partner who owns training,
support tier 1, and government relationships. KHAI owns product, interoperability, and
tier-3 engineering.

### 4.2 Technical fit with the global public-health stack

| Layer | Standard/System | KHAI integration |
| --- | --- | --- |
| Aggregate reporting | DHIS2 | Push aggregate + tracker-compatible export; data-quality dashboard |
| Facility EMR | OpenMRS / legacy HMIS | HL7 v2 ADT/ORU/ORM bridge; FHIR facade |
| Interoperability | OpenHIE / OpenHIM | Adapter profile; mediated routing; audit at the boundary |
| Clinical exchange | FHIR R4, IPS, WHO SMART Guidelines | Profile-validated export; terminology mapping |
| Community health | Medic/CHT-style CHW apps, SMS | Offline task list, SMS/IVR fallback for follow-up |
| Identity | National ID / MPI, GDHCN where applicable | Consent-gated pseudonymous linking |
| Certificates | GDHCN/DDCC (where applicable) | Optional module only if a country requires it |

**Low-resource profile:** single mini-PC or NUC per facility, UPS/solar-friendly,
store-and-forward sync, signed offline updates, 4G/satellite-tolerant sync windows,
SQLite edge + PostgreSQL district/regional server.

### 4.3 Country sequencing

| Tier | Countries to evaluate (not claimed partners) | Why |
| --- | --- | --- |
| 1 — Lighthouse | Indonesia (SatuSehat), Kenya, Rwanda, Ghana, Nigeria, Bangladesh, Nepal, Philippines | Active FHIR/DHIS2/OpenHIE momentum, donor density, English/French working contexts |
| 2 — Followers | Ethiopia, Tanzania, Uganda, Zambia, Malawi, Mozambique, Sri Lanka, Vietnam, Cambodia, Laos, PNG, Fiji | Strong donor presence, rural facility needs, regional reference effect |
| 3 — Opportunistic | Fragile/transition settings via NGO partners only | High risk; require security and duty-of-care review |

Selection criteria: ministry digital-health strategy, donor pipeline, local partner
availability, language feasibility, data-residency/hosting options, security posture.

### 4.4 Country package and partner model

Each country launch ships as a versioned package:

1. **Localization pack** — language, clinical terminology, date/number formats, SMS templates.
2. **Compliance pack** — data-protection mapping, DPIA, retention policy, consent UX,
   SaMD/regulatory memo for that jurisdiction.
3. **Integration pack** — DHIS2/OpenHIE/HL7 connectors configured for that country.
4. **Deployment pack** — installer, hardware BOM, backup/restore, monitoring, runbook.
5. **Training pack** — clinician, coordinator, admin curricula + certification.
6. **Support pack** — SLA tiers, escalation path, local partner responsibilities.

**Partner program:** certified local implementers (NGOs, SIs, universities) deliver
training and tier-1 support; KHAI certifies, audits, and provides tier-2/3. Revenue share
on support and implementation. Publish partner competence criteria and a public register.

### 4.5 Global pricing and funding routes (indicative)

| Package | Segment | Indicative price |
| --- | --- | --- |
| Public-good core | Low-income public facilities | Free licence |
| Country support | District cluster / national NGO | $20–60k/year |
| Implementation sub-award | Donor-funded country project | $40–120k one-time |
| Regional integration | Multi-country / regional body | $80–200k/year |
| Compliance/localization pack | Per country launch | $15–35k |

Funding routes to pursue (monitor live calls; do not assume availability): donor health
projects, foundation digital-health grants, Grand Challenges-style calls, UN agency
long-term agreements, and CSR in India. Grants fund pilots and localization; recurring
support must come from ministries, donors, or NGOs, not from grant renewal alone.

---

## 5. Shared foundations (non-negotiable)

- **Data protection:** DPDP-ready consent receipts in India; GDPR-style DPIA elsewhere;
  in-country hosting; documented retention and erasure; no secondary use.
- **Clinical safety:** every alert is decision support; human review is mandatory;
  incident reporting and a clinical safety case per deployment.
- **Security:** strict CSP (already), VAPT before go-live, signed releases, least
  privilege, audit-chain verification, breach runbook.
- **Accessibility:** WCAG/GIGW-oriented UI, keyboard paths, low-bandwidth mode, Indian
  language and French/Portuguese/Swahili/Bahasa packs over time.
- **Portability:** full export (FHIR + CSV + DB), no lock-in, source escrow for
  government contracts.
- **Sustainability:** retention/archival, storage and sync-health telemetry, low-power
  deployment profile (see `CLINICAL_SAFETY_PATIENT_FLOW_AND_SUSTAINABILITY.md`).

---

## 6. 24-month roadmap

| Phase | Months | Deliverables | Gate |
| --- | --- | --- | --- |
| **P0 — Credibility** | 0–2 | ABDM sandbox registration, NRCeS conformance harness, DPGA application, VAPT scoping, state shortlist, partner list | Sandbox conformance report; 2 state conversations opened |
| **P1 — India pilot** | 2–8 | T1–T3 ABDM slice, T8 security baseline, 3–5 facility pilot, ethics approval, baseline/endline | 5 KPIs met or credible trend; zero critical safety events |
| **P2 — Scale proof** | 8–14 | PostgreSQL/tenancy (T4), DHIS2/OpenHIM (T6), localization (T7), GeM listing, SI partnership, reference pack | 1 paid district/state order; 1 donor-funded country partner signed |
| **P3 — Two-country proof** | 14–20 | Country packages, local partners, in-country hosting, training certification | 2 live country deployments with support contracts |
| **P4 — Framework** | 20–24 | State framework bid, partner network, ISO 27001 certification, outcome publication | 1 state framework or 3 paid districts; 3 certified partners |

**Kill criteria:** if after 9 months there is no funded pilot and no donor partner, stop
country expansion, cut scope to the India public-good tier, and reassess the commercial
model.

---

## 7. First 90 days (concrete)

### Weeks 1–4 — artifacts and access

- Register on the ABDM sandbox; read the current HIP/HIU and consent specifications;
  write `docs/ABDM_INTEGRATION_GUIDE.md` with sequence diagrams.
- Build the T2 conformance harness against NRCeS/ABDM profiles using synthetic bundles;
  add fixtures to `tests/`.
- File DPGA application (open-source, SDG3, documentation, roadmap).
- Draft the government one-pager, pilot proposal template, and compliance dossier index.
- Book a CERT-In empanelled VAPT vendor; start ISO 27001 gap assessment.
- Build the state/partner shortlist with evidence links (no outreach yet).

### Weeks 5–8 — ABDM vertical slice and demo

- Extend the reference `khai_hospital/abdm.py` HIP adapter into the sandbox flow: gateway
  client and delivery worker, gateway JWT/mTLS verification, real consent-manager signature
  checks, HIU request builder, idempotency, and audit coverage.
- Keep ABHA linking on the hash + encrypted value + masked display model; keep revocation and
  consent date-range enforcement tested.
- Add DHIS2 aggregate export endpoint (`/api/interop/dhis2/export`) with a dry-run mode.
- Produce a synthetic district demo: 4 facilities, NEWS2 escalation, bed board, meds loop,
  ABDM consent flow, DHIS2 export.
- Approach 3 physician champions and 1 medical college; offer a no-cost demo.

### Weeks 9–12 — pilot paperwork and hardening

- Finalize pilot protocol, ethics submission, data-sharing agreement, DPIA.
- Implement PostgreSQL adapter spike + migration plan (T4) and load-test at 100k
  observations.
- Ship Hindi UI + one state language; clinical glossary review with a clinician.
- Run VAPT on the demo deployment; fix highs before any government screen-sharing.
- Submit at least one state innovation-challenge or GeM onboarding application; open
  one donor/NGO partner conversation for a lighthouse country.

**Output of day 90:** conformance evidence, working ABDM demo, VAPT report, pilot pack,
one qualified state conversation, one global partner conversation.

---

## 8. Team and budget envelope (indicative)

| Role | FTE (year 1) | Focus |
| --- | --- | --- |
| Public-sector lead | 1 | State/donor relationships, procurement, proposals |
| Clinical lead (part-time) | 0.5 | Safety case, pilot protocol, clinician champions |
| Interoperability engineers | 2 | ABDM, FHIR, DHIS2, HL7, OpenHIE |
| Platform engineer | 1 | PostgreSQL, tenancy, deployment, security fixes |
| Implementation/training | 1 | Pilots, localization QA, partner certification |
| Compliance/security (contract) | 0.5 | DPIA, VAPT, ISO 27001, SaMD memo |

**Cost categories:** salaries/contractors, travel and pilot delivery, security audits and
certification, localization QA, legal/DPIA, hardware for reference sites, donor proposal
costs. Planning envelope for the first 12 months: **₹1.2–2.4 crore / $150–300k**,
excluding hardware at scale. Validate against actual vendor quotes.

---

## 9. Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| 9–24 month government sales cycle | Cash-flow gap | Grant/CSR-funded pilots; paid private/clinic work in parallel; keep burn low |
| ABDM specifications change | Rework, failed conformance | Adapter abstraction, conformance tests, versioned profiles, sandbox-first |
| Incumbent HMIS vendor resistance | Blocked integration | Partner/subcontract; position as add-on; ADT/ORU bridge only |
| DPDP/consent enforcement gaps | Legal exposure | Consent receipts, purpose limitation, erasure, India residency, DPO/grievance path |
| SaMD classification challenge | Regulatory delay | Narrow claims, human oversight, classification memo, clinical safety case |
| Connectivity/power outages | Data loss, adoption failure | Offline-first edge, store-and-forward, UPS/solar BOM, conflict resolution tests |
| Security incident at a public site | Reputation, program stop | VAPT, signed updates, least privilege, incident runbook, cyber insurance |
| Donor dependency | Program stops when grant ends | Diversify funders; require ministry/NGO support line in every proposal |
| Political transition | Champion disappears | Institutional MoU + multiple champions + published evidence |
| Scale claims exceed reality | Failed rollout | PostgreSQL/tenancy proof before state bid; load tests; staged rollout |
| Translation errors in clinical text | Safety event | Clinician-reviewed glossary, back-translation, in-app feedback loop |
| Overexpansion across countries | Support collapse | Two-country cap until certified partners and support capacity exist |

---

## 10. Program KPIs and kill criteria

**India:** sandbox conformance passed; 1 funded pilot; 5 facility deployments; median
NEWS2 acknowledgement ≤ 60 min in pilot; med discrepancy resolution ≥ 90%; bed
turnaround improvement ≥ 15%; 1 GeM/rate-contract order; 1 state framework conversation.

**Global:** 1 donor/NGO partner signed; 2 country deployments; 1 certified local partner
per country; support renewal ≥ 80%; uptime ≥ 99.5% at supported sites.

**Commercial:** public-sector ARR, cost per facility per year, implementation margin,
support gross margin ≥ 50%, pipeline coverage ≥ 3x target.

**Kill/pause rules:** no funded pilot by month 9; two consecutive failed conformance
rounds with no path; a critical safety event traced to KHAI logic without a fix; a
country deployment without a local support partner.

---

## 11. Immediate next actions (this month)

1. Open the ABDM sandbox account and capture the current HIP/HIU/consent specs.
2. Build the conformance harness and fixture bundles (T2) — engineering starts here.
3. Write `docs/ABDM_INTEGRATION_GUIDE.md` and `docs/PUBLIC_SECTOR_SECURITY_AND_DPDP.md`.
4. File the DPGA application and publish the public roadmap/support policy.
5. Shortlist 5 states and 5 countries with evidence links; identify 1 physician
   champion and 1 local partner in each shortlisted market.
6. Get quotes for VAPT + ISO 27001 gap assessment; book the audit window.
7. Draft the district pilot proposal (3–5 facilities, 6 months, 5 KPIs) and the
   government one-pager.
8. Package the synthetic district demo (4 facilities) for screen-sharing.

---

## Appendix A — Repo backlog mapped to modules

| Change | File / module |
| --- | --- |
| ABDM HIP/HIU + consent artefacts | `khai_hospital/abdm.py` (new), `app.py` routes, `security.py` audit |
| ABHA/HPR/HFR linking | `khai_hospital/identity.py` or extend `identity_links` in `db.py` |
| NRCeS conformance | `khai_hospital/interoperability.py`, `tests/test_fhir_profiles.py` (new) |
| DHIS2 export | `khai_hospital/dhis2.py` (new), `/api/interop/dhis2/export` |
| PostgreSQL + tenancy | `db.py` abstraction, migrations, `tests/test_postgres.py` |
| Offline hardening | `khai-tracker-android/`, `khai-sync-v2` handlers |
| Localization | `khai_hospital/i18n.py`, `static/`, language packs |
| On-prem installer/hardware profile | `deploy/`, `docs/PUBLIC_SECTOR_DEPLOYMENT_RUNBOOK.md` |
| Evaluation toolkit | `reports.py`, `/api/pilot/metrics`, export scripts |
| Public-sector docs | `docs/ABDM_INTEGRATION_GUIDE.md`, `docs/PUBLIC_SECTOR_SECURITY_AND_DPDP.md` |

## Appendix B — Claim discipline (external messaging)

**Do say:** "designed for ABDM conformance", "decision support with mandatory clinician
review", "offline-first", "open standards", "deployed with [named partner] at [named
site] — with permission", "independent implementation".

**Don't say:** "government-approved", "ABDM-certified" before conformance is actually
granted, "AI diagnoses sepsis", "replaces the hospital EMR", "national rollout" before a
framework agreement exists, or name a state/country as a partner before a signed MoU.
