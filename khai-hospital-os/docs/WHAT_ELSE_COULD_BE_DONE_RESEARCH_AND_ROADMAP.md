# KHAI Hospital OS — What Else Could Be Done? Research & Roadmap

Owner: **Biswajit Roy Bardhan / KHAI**

This document answers one question: **beyond the sales-readiness layer, what would make KHAI materially easier to buy, deploy, govern, and defend in hospitals, chains, and public systems?**

It combines:

- **External research** (regulators, standards bodies, procurement guidance current to late 2026),
- **A read-only code audit** of the current repository (what is actually present versus missing), and
- **A product opportunity backlog**, ordered by buyer impact and implementation cost.

> Guardrail: this is a **positioning and implementation roadmap**, not a certification claim. Nothing here changes KHAI's clinical-safety boundary: drafts/requests/tasks/proposals only, explicit human confirmation, no autonomous prescribe/dispense/diagnose/booking, no PHI monetisation, no external fetches.

---

## 1. Executive summary — the five biggest gaps

| # | Gap | Why buyers care | Candidate response |
|---|---|---|---|
| 1 | **Enterprise identity is missing** | SSO, MFA, SCIM, and joiner–mover–leaver are near-universal procurement requirements (NHS DAPB3051, HISO 10029.1, Health-ISAC Identity 2.0). Local scrypt logins alone will fail security review. | OIDC/SAML SSO adapter, MFA policy, SCIM 2.0 provisioning, role mapping, IGA-ready audit exports. |
| 2 | **No explicit regulatory-posture artefacts** | FDA's final CDS guidance (Jan 2026) and EU MDR Rule 11 turn *intended purpose* and *independent review* into evidence questions. KHAI is designed correctly but cannot yet **show the mapping**. | Function-by-function intended-use register, FDA four-criteria mapping, MDR boundary memo, WHO oversight mapping, exposed in-product. |
| 3 | **No tenant/site hierarchy** | Chains and governments buy per-site, roll out by district, and govern centrally. A flat single-tenant model cannot express that. | Organization → site → ward → cohort hierarchy with data scoping, per-site KPI rollup, and group-level governance. |
| 4 | **No conformance evidence for target rails** | US buyers ask for US Core / SMART App Launch / §170.404; India buyers ask for ABDM HPR/HFR, NHCX, UHI; EU buyers will ask about EHDS/EEHRxF from 2029. | Add a conformance matrix, SMART launch, terminology bindings, and rail-validation reports. |
| 5 | **No assurance/HA evidence pack** | ENISA and HISO procurement guidance require third-party assurance (ISO 27001, SOC 2 Type II) and documented RPO/RTO. KHAI has strong controls but no buyer-facing control mapping. | Trust-centre style evidence pack: control→artefact map, append-only audit proof, backup/restore drill record, RPO/RTO statement. |

---

## 2. External research findings

### 2.1 Clinical decision support regulation is moving toward exactly KHAI's design

**FDA — Clinical Decision Support Software, Final Guidance (issued 6 Jan 2026; reissued 29 Jan 2026).**

Non-device CDS requires all four criteria (FD&C Act §520(o)(1)(E)):

1. Does **not** acquire/process/analyse a medical image, IVD signal, or signal-acquisition pattern.
2. Intended to display/analyse/print medical information.
3. Supports or provides recommendations **to an HCP**, with options — not a specific directive.
4. Enables the HCP to **independently review the basis** so they do not rely primarily on the output.

Notable 2026 changes:
- FDA will exercise **enforcement discretion** for a *single* recommendation where only one option is clinically appropriate, if other criteria are met.
- "Time-critical decision support" was removed as a *per se* criterion-3 failure, but remains a criterion-4 concern because of **automation bias**.
- Device-like features: immediate-response alerts (e.g. within 24h), image/signal analysis, outcome prediction, lack of verification/validation, outputs not from well-understood accepted sources.

**Implication for KHAI:** the existing safety ladder maps almost one-to-one to the non-device posture — evidence-linked suggestions to HCPs, no directives, no image interpretation, human sign-off, override metrics. The gap is **documented evidence**, not design. Two watch-items:
- The "triage / deterioration" SLA timers could be read as time-critical. Keep them framed as **task routing for human review**, not as a directive the clinician must follow within a deadline.
- The "AI pre-read metadata" for radiology must stay clearly **non-image-interpreting** metadata supplied by upstream systems, not KHAI reading pixels.

### 2.2 EU: MDR Rule 11 + AI Act + EHDS form a three-layer question

- **MDR Rule 11 (Annex VIII):** software providing information used for diagnostic/therapeutic decisions is **Class IIa**; rises to **IIb** for serious deterioration/surgery and **III** for death/irreversible harm. Monitoring of vital parameters with immediate danger → IIb. Administrative functions (invoicing, scheduling, staff planning, storage) are generally outside MDR.
- **AI Act (Reg. EU 2024/1689):** general application from **2 Aug 2026**, with phased provisions. AI-based medical-device software sits at the intersection of MDR/IVDR and the AI Act.
- **EHDS:** EHR certification and harmonised interoperability components (EEHRxF) are planned for **early 2029 / 2031** depending on priority category group.

**Implication for KHAI:** the defensible line is **"administrative/operational workflow + decision support with independent human review"**, not "software that makes diagnostic/therapeutic decisions." Every medical-sounding claim in sales material must be matched with an intended-purpose statement and evidence, because MDCG guidance treats promotional claims as part of intended purpose. Build an **intended-use register** now; it is cheap and prevents misclassification later.

### 2.3 Interoperability expectations are converging on specific profiles

- **US:** ONC HTI-1/HTI-2 API conditions (45 CFR §170.404), HL7 **FHIR US Core STU 6.1**, **SMART App Launch**, Da Vinci / US Core profiles, TEFCA.
- **India:** ABDM core components — **ABHA**, **HPR** (professionals), **HFR** (facilities), **Drug Registry**; gateways — **HIE-CM** (consent-based exchange), **NHCX** (FHIR claims), **UHI** (service discovery/booking).
- **EU/global:** FHIR R4 `$everything`, DICOMweb, HL7 v2, EEHRxF readiness.

**Implication for KHAI:** KHAI already has HL7 v2 / FHIR R4 / DICOMweb / ABDM adapters. The next step is **profile-level conformance** (US Core, SMART launch, HPR/HFR validation, NHCX) and a **published conformance matrix** — buyers shortlist on profiles, not on "we support FHIR."

### 2.4 Procurement now assumes third-party assurance and identity governance

- **ENISA procurement guidelines for hospitals (Jul 2026)** and **HISO 10029.1:2023 (NZ)** ask suppliers for **ISO 27001 / SOC 2 Type II** assurance reports, EHDS/MDR/IVDR compliance, subcontractor lists, and jurisdiction limits.
- **HISO** explicitly asks for a **CSSA with RPO and RTO**, and recommends **SSO** with **MFA** for privileged/internet-facing accounts.
- **NHS DAPB3051 v3.0 (Apr 2025)** sets identity verification/authentication expectations for citizen-facing digital health services.
- **Health-ISAC Identity Framework 2.0 (Nov 2025)** adds **non-human identities** — AI agents, APIs, devices — into IGA, with SCIM 2.0, SAML/OIDC, PAM, and monitoring.
- **WHO AI ethics guidance** requires *meaningful* human oversight and warns that machine autonomy must not undermine human autonomy.

**Implication for KHAI:** KHAI's strict CSP, no external fetches, hash-chain audit, field encryption, and RBAC are excellent **control evidence**. What is missing is the **packaging**: a control-to-evidence map, RPO/RTO statement, subprocessor list, and an SSO/SCIM story. Also, KHAI's own agents are "non-human identities" — a forward-looking differentiator would be to give them scoped, auditable service identities.

---

## 3. Verified repository baseline (read-only code audit)

The external priorities above hold up in code. The honest summary: **KHAI is a strong single-tenant SQLite appliance with local passwords and excellent in-product evidence.** The clinical-safety story is real; the enterprise-assurance story is mostly roadmap.

### Already present — build on these

| Area | Evidence in repo |
|---|---|
| Clinical safety | Deterministic NEWS2, evidence-linked `agent_proposals` with accepted/edited/rejected and override telemetry, draft/sign-off med orders, 47 calculators / 16 playbooks with cautions (`khai_hospital/early_warning.py`, `agents.py:646-674`, `db.py:923-928`, `docs/BEDSIDE_TOOLKIT.md`). |
| Security controls | Fernet field encryption, strict self-only CSP, deny-by-default CORS, rate limiting with shared Redis option, 32-byte production secret minimum, HSTS guardrails, consent-gated revocable links (`khai_hospital/security.py:30-176`, `config.py:24-104`). |
| Audit + buyer evidence | Append-only SHA-256 hash-chained audit with `/api/audit/verify`; secret-free 8-check `/api/admin/readiness` (`khai_hospital/sales.py:162-261`). |
| Interop transports | HL7 v2 ADT/ORU/ORM with MLLP + GB18030 + ACK; FHIR R4 Bundle and `$everything` with LOINC/UCUM/RxNorm plus Consent/Provenance/RiskAssessment; DICOMweb/Orthanc ingest; ABDM HIP adapter with 8/8 fixture conformance (`khai_hospital/interoperability.py`, `abdm.py`, `conformance/abdm/`). |
| Ops tooling | Non-root `Dockerfile` with `/readyz` and waitress, multi-worker `wsgi.py`, nginx TLS example, WAL-mode SQLite, `backup-db`, audit verification, retention, meds sweep, ABDM, and import CLIs (`Dockerfile`, `wsgi.py`, `deploy/nginx-tls.conf.example`, `khai_hospital/cli.py`). |
| Commercial layer | Demo/pilot lead capture, sales pipeline, readiness, KPI CSV, pitch, MSA/DPA/SLA template, six-currency rate card (`khai_hospital/sales.py`, docs set). |

### Genuinely missing — verified

| Priority | Missing | Repo reference |
|---|---|---|
| **P0** | Any `tenant_id`/`site_id`/`facility_id`; org→chain→site→ward hierarchy; row-level scoping; cross-site rollup. `patients` has only free-text `ward_or_clinic`/`region_code`; users are global. | `db.py:23-51`, `security.py:133-136`, `config.py:169` |
| **P0** | SAML2/OIDC, SCIM 2.0, LDAP/IdP federation, in-app MFA, JIT provisioning, token revocation, IdP-group→role mapping. Only local scrypt (legacy PBKDF2 upgrade) + scope-bound self-issued HS256 JWT (12h) + code/PIN portal. | `security.py:21-27,51-94,179-235`, `cli.py:20-46`, `.env.example` |
| **P0** | VAPT report, SOC 2 Type II, ISO 27001, signed DPIA, executed BAA/DPA, SBOM, subprocessor register, breach runbook. The readiness endpoint checks config flags, not third-party assurance. | `sales.py:181-230`, `docs/PRODUCTION_DEPLOYMENT_CHECKLIST.md:22-30` |
| **P0** | `restore-db`, PITR, RPO/RTO commitment, replicated DB/failover, K8s/Helm, air-gapped installer, load test, DR rehearsal. Only `backup-db` exists. | `cli.py:49-64,158-160`, `PRODUCTION_CHECKLIST.md:33,60` |
| **P1** | Terminology server / SNOMED CT / ICD-10/11 / LOINC value-set validation; ABDM HIU client, gateway registration, delivery worker, JWT/mTLS callback verification; DHIS2/OpenHIE/OpenHIM; inbound `MedicationAdministration`; published CapabilityStatement/IG; FHIR/HL7 conformance suite (`conformance/` has only `abdm`). | `interoperability.py:445-634`, `docs/MEDICATION_ADHERENCE_LAYER.md:257` |
| **P1** | Versioned migrations (only ad-hoc `ALTER TABLE`), tenant provisioning CLI, legacy-EMR mapping tool, bulk backfill, onboarding wizard, installer/air-gapped bundle, training records. | `db.py:908-929`, `cli.py:148-241` |
| **P1** | Validation protocol/results, ethics approval, clinical safety case/hazard log, SaMD classification memo, clinical governance charter, adverse-event/post-market surveillance workflow. | `docs/PUBLIC_SECTOR_INDIA_AND_GLOBAL_DEPLOYMENT_PLAN.md:89,94,110,184-186` |
| **P2** | Baseline/endline export, comparator site, de-identified analytics, TCO/ROI calculator, board dashboard, published case study. | `docs/PILOT_PLAYBOOK_AND_ROI.md:22-25`, `sales.py:264-274` |
| **P2** | Reusable RFP/RFI response, requirement→evidence matrix, security-questionnaire response, priced BOQ, SLA service-credit schedule, reference-customer packet, GeM/DPGA artefacts. | `docs/PUBLIC_SECTOR_INDIA_AND_GLOBAL_DEPLOYMENT_PLAN.md:322` |

### Overstated claims to correct before any RFP

These are the highest-risk credibility items because they describe roadmap as current state:

1. `README.md:53` — "PostgreSQL multi-facility tenancy".
2. `khai_hospital/billing.py:242` — "Unlimited-scale cluster federation".
3. `docs/B2B_GOVERNMENT_HOSPITAL_CHAIN_PITCH.md:69-71` — group central dashboard and chain governance.

Reword as **roadmap / target architecture**. This costs nothing and prevents misrepresentation in procurement.

### Deployment artefacts that contradict the production checklist

- `docker-compose.yml:10` ships `KHAI_SEED_DEMO: "1"` — demo credentials in the default deployment artefact.
- `.env.example` omits `KHAI_DATA_KEY` and `KHAI_PAYMENT_WEBHOOK_SECRET`, which `config.py:28,56` make mandatory in production.

Ship `KHAI_SEED_DEMO: "0"` as the default and add both secret keys to `.env.example`.

---

## 4. Opportunity backlog

### Tier 1 — High impact, low-to-medium effort (weeks)

1. **Enterprise identity adapter**
   - OIDC (preferred) + SAML 2.0 SSO; enforce MFA for privileged roles.
   - SCIM 2.0 user/group provisioning; map IdP groups → KHAI roles.
   - Joiner–mover–leaver audit events into the append-only log.
   - *Buyer value:* removes the single most common security-review blocker.

2. **Regulatory posture pack (in-product + doc)**
   - `docs/REGULATORY_POSTURE_AND_INTENDED_USE.md`: intended-use register per feature; FDA four-criteria mapping; MDR Rule 11 boundary memo; WHO oversight mapping.
   - `GET /api/admin/regulatory-posture` returning the same secret-free mapping as JSON.
   - Explicit "not a medical device claim / not a certification claim" language guardrails.
   - *Buyer value:* answers "is this a device?" and "will clinicians over-rely?" before procurement asks.

3. **Organization / site / cohort hierarchy**
   - Tenant → site → ward → cohort scoping for all records and tasks.
   - Group-level KPI rollup and per-site comparison; region profile inherited per site.
   - Data-scoping assertions in RBAC checks.
   - *Buyer value:* the difference between a single-hospital tool and a chain/government platform.

4. **Trust & assurance evidence pack**
   - `docs/TRUST_CENTRE_AND_ASSURANCE_EVIDENCE.md`: control→artefact map (CSP, encryption, audit, retention, RBAC, consent), subprocessor list, data-residency statement, RPO/RTO statement, backup/restore drill record.
   - Link from `/api/admin/readiness` and the sales doc.
   - *Buyer value:* turns existing engineering controls into procurement-ready evidence without claiming certification.

5. **Buyer-facing conformance matrix**
   - One page: HL7 v2, FHIR R4 `$everything`, DICOMweb, ABDM rails, US Core/SMART status, terminology bindings, known gaps.
   - *Buyer value:* shortlist and RFP response acceleration.

### Tier 2 — Strategic differentiators (1–3 months)

6. **SMART on FHIR + US Core profile support** — scoped launch, patient context, US Core-conformant resources; unblocks US hospital and health-system deals.

7. **Terminology & value-set layer** — SNOMED CT / LOINC / RxNorm / ICD-10 bindings and validation on ingest; makes suggestions clinically reviewable and auditable.

8. **ABDM rail completion** — HPR/HFR validation, NHCX claims FHIR payloads, UHI service discovery, deeper HIE-CM consent flows. Strong differentiator for Indian government and public-health programs.

9. **Implementation tooling** — integration mapping workbench, synthetic-patient test harness, conformance reports, migration runbooks, and a "day-1 integration checklist." Reduces implementation risk, which is the top chain/government objection.

10. **Clinical governance pack** — intended use, model/algorithm cards, validation protocol, override monitoring, incident reporting, change control (PCCP-style), and post-market surveillance template. Aligns with FDA lifecycle guidance and EU MDR clinical-evaluation expectations.

11. **HA/DR proof** — documented architecture, backup/restore drill evidence, RPO/RTO targets, and a drill-runbook. Directly answers HISO/ENISA procurement questions.

### Tier 3 — Long-horizon bets (3–12 months)

12. **EHDS/EEHRxF readiness roadmap** — import/export component alignment ahead of 2029/2031 obligations.

13. **EU AI Act high-risk QMS** — technical documentation, logging, accuracy/robustness metrics, human-oversight design records.

14. **Sovereign deployment templates** — in-country/VPC/on-prem reference architectures with region-scoped storage and jurisdiction statements.

15. **Non-human identity governance** — scoped service identities for KHAI's own agents/APIs/devices with PAM, revocation, and audit; turns Health-ISAC's emerging concern into a differentiator.

16. **Implementation-partner certification program** — train and certify local integrators; scales government and chain rollout without growing the core team linearly.

---

## 5. Suggested 30-day sequence

### Days 1–3 — zero-risk credibility fixes (DONE)

| Action | File | Status |
|---|---|---|
| Reword three overstated roadmap claims as target state | `README.md`, `khai_hospital/billing.py`, `docs/B2B_GOVERNMENT_HOSPITAL_CHAIN_PITCH.md` | Done |
| Default `KHAI_SEED_DEMO` to `"0"` | `docker-compose.yml` | Done |
| Add `KHAI_DATA_KEY` and `KHAI_PAYMENT_WEBHOOK_SECRET` | `.env.example`, `docker-compose.yml` | Done |
| Add `restore-db` and a restore-drill checklist | `khai_hospital/cli.py`, `PRODUCTION_CHECKLIST.md` | Done |
| Add explicit "not yet evidenced" fields (SSO, tenancy, VAPT, DR, terminology) to readiness | `khai_hospital/sales.py`, `khai_hospital/static/app.js` | Done |
| Fix readiness audit-chain check (`valid` vs `ok`) | `khai_hospital/sales.py` | Done |

These turn the best existing sales asset — `/api/admin/readiness` — into an **honest** procurement tool instead of an optimistic one.

### Weeks 1–4

| Week | Deliverable |
|---|---|
| 1 | Intended-use register + FDA/MDR/WHO mapping doc; conformance matrix; lock down sales language guardrails. |
| 2 | Trust/assurance evidence pack; RPO/RTO statement; subprocessor and residency list; link from readiness endpoint. |
| 3 | OIDC SSO + MFA enforcement + RBAC group mapping behind a feature flag; SCIM design doc. |
| 4 | Tenant/site hierarchy data model + per-site KPI rollup; updated pilot playbook for multi-site rollout. |

**Rule:** ship each as documentation/config first, then code. Never add an autonomous clinical action, inline script/style, or external fetch to close a gap.

---

## 6. What NOT to do

- Do not claim **ISO 27001 / SOC 2 / HITRUST certification** until independently audited; say "evidence-ready / controls mapped."
- Do not claim **FDA clearance**, **CE marking**, or **MDR class** without a conformity pathway.
- Do not say "AI doctor", "autonomous prescribing/dispensing/diagnosis/booking", or "guaranteed outcomes".
- Do not let triage timers become *directives* — keep them as human-owned review tasks to avoid automation-bias and time-critical concerns.
- Do not interpret medical images or raw signals inside KHAI in a way that changes regulatory classification without a device pathway.
- Do not add PHI to sales/CRM flows, and do not transfer patient data to third parties.

---

## 7. Sources consulted

- FDA, *Clinical Decision Support Software — Final Guidance* (6 Jan 2026; reissued 29 Jan 2026) and CDS FAQs / CDRH Town Hall (Mar 2026).
- FDA, *AI-Enabled Devices — Total Product Life Cycle draft guidance* (Jan 2025); *Predetermined Change Control Plans* final guidance.
- European Commission / EUR-Lex, *Regulation (EU) 2017/745 (MDR)*, Annex VIII Rule 11; MDCG 2019-11 rev. (Jun 2025).
- EU, *Regulation (EU) 2024/1689 (AI Act)*, Article 113 application timeline.
- European Commission, *EHDS — Certification of EHR systems* (Mar 2025).
- ONC, *Health IT Certification Program API Resource Guide* (2026); HL7 FHIR US Core STU 6.1; SMART App Launch IG.
- CMS, *Interoperability Implementation Guides / Standards Index* (Nov 2026).
- ABDM / PIB press release (Dec 2026) — ABHA, HPR, HFR, Drug Registry, HIE-CM, NHCX, UHI.
- ENISA, *Procurement guidelines for the cybersecurity of hospitals and healthcare providers* (Jul 2026).
- NZ MoH, *HISO 10029.1:2023 Health Information Security Framework Guidance for Hospitals*.
- NHS England / NHS Digital, *DAPB3051 Identity Verification and Authentication Standard v3.0* (Apr 2025); CAF-aligned DSPT Principle B2 (2025–26).
- Health-ISAC, *A Framework for CISOs to Manage Identity 2.0* (Nov 2025).
- WHO, *Ethics and Governance of Artificial Intelligence for Health*.

---

## 8. Relationship to existing documents

- Internal capability gap tracker (features, skills, evidence; owners and priorities): `docs/CAPABILITY_GAP_REGISTER.md`
- Next-wave opportunities (2026–27 windows, new product ideas, door-opening moves): `docs/NEXT_WAVE_OPPORTUNITIES.md`
- Pitch/proposition: `docs/B2B_GOVERNMENT_HOSPITAL_CHAIN_PITCH.md`
- Sales readiness: `docs/B2B_SALES_READINESS_AND_DEMO_REQUESTS.md`
- Commercial model: `docs/MONETISATION_AND_GO_TO_MARKET.md`
- Pilot measurement: `docs/PILOT_PLAYBOOK_AND_ROI.md`
- Deployment evidence: `docs/PRODUCTION_DEPLOYMENT_CHECKLIST.md`
- Public sector: `docs/PUBLIC_SECTOR_INDIA_AND_GLOBAL_DEPLOYMENT_PLAN.md`
- Safety boundary: `docs/CLINICAL_SAFETY_PATIENT_FLOW_AND_SUSTAINABILITY.md`
