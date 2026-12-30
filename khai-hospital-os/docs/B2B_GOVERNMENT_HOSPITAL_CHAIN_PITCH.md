# KHAI Hospital OS — B2B / Government / Hospital Chain Implementation Pitch

Owner: **Biswajit Roy Bardhan / KHAI**

This is the presentation brief for selling and implementing KHAI Hospital OS to hospital groups, government health systems, and multi-site hospital chains. It is designed to be used as a 12–15 slide deck, a leave-behind solution brief, and a discovery script.

> **Positioning line:**  
> **KHAI is a safety-gated care operating layer that turns existing HIS/EMR/LIS/PACS data into clinician-owned, auditable action — without ripping out systems, without autonomous medicine, and without monetising patient data.**

> **Remember:** Do not claim “world’s first”. Claim a **differentiated combination**: closed-loop workflow + strict human sign-off + brownfield interoperability + live procurement evidence + measurable 90-day outcomes.

---

## 1. The one-slide executive thesis

### Problem

Hospitals do not lack data. They lack **safe, measurable follow-through** between visits, wards, pharmacies, and home.

- EMRs capture documentation but rarely coordinate between-visit action.
- AI copilots generate text but create clinical-liability and hallucination concerns.
- Patient apps increase engagement but often bypass clinical governance.
- Integration projects are slow, expensive, and hard to prove.
- Procurement asks for security/privacy evidence after the demo, delaying deals.

### KHAI answer

 KHAI sits **between the EMR and the patient/home**:

1. Ingest existing HL7 v2, FHIR R4, DICOMweb, ABDM/national-rail data.
2. Convert it into **drafts, requests, tasks, and proposals**.
3. Require **explicit clinician/pharmacist/coordinator/patient confirmation** for any clinical or booking action.
4. Measure the result with live KPIs and exportable CSV evidence.
5. Present the security/procurement posture directly in the product.

### Why this is unique

| Market default | KHAI difference |
|---|---|
| Replace the EMR | **Wrap and activate the existing EMR** |
| Autonomous AI suggestions | **Decision support only; every action human-owned** |
| Static security PDF | **Live, secret-free buyer-readiness endpoint** |
| Pilot success by anecdote | **Baseline + 90-day KPI telemetry + CSV** |
| Patient portal as a separate app | **Portal requests feed staff-owned workflow** |
| PHI/data as monetisation | **B2B SaaS/implementation/SLA revenue only** |

---

## 2. Audience-specific messaging

### A. Hospital chain / private hospital group

**Buyer:** CIO, CMIO, Chief Pharmacist, COO, Group Medical Director.

**What they care about:**

- Standardising care across sites without ripping out each site’s HIS.
- Reducing avoidable readmissions and medication discrepancies.
- Giving central quality teams visibility without micromanaging clinicians.
- Proving value site-by-site before group-wide rollout.
- Governing RBAC, entitlements, regions, and audit centrally.

**Pitch:**

> “Start with one chronic-care or post-discharge pathway in one site. Measure completeness, review time, medication discrepancy resolution, remote follow-ups, and clinician override rate in 90 days. If the numbers hold, replicate the same workflow across the chain with shared governance and regional configuration.”

**Implementation hook:**

- Site 1: proving pilot (current release).
- Sites 2–5: workflow replication (target state — facility tenancy is on the roadmap).
- Group: central dashboard, cross-site audit, role and entitlement governance (target state; current release is single-site, with per-deployment audit and RBAC).

> **Honesty guardrail:** describe cross-site governance as the rollout target, not a shipped capability. See [`WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md`](WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md) for the verified current state.

> **Internal capability tracker:** [`CAPABILITY_GAP_REGISTER.md`](CAPABILITY_GAP_REGISTER.md) lists missing/partial features, skills and evidence with proposed owners and priorities. **Internal use only — do not send to buyers.** Use `/api/admin/readiness` for buyer-facing status.

---

### B. Government / public health system

**Buyer:** Ministry/state health department, national digital health mission, public hospital authority, donor-funded program.

**What they care about:**

- Sovereign/on-prem deployment and data residency.
- ABDM / national health stack alignment.
- Consent, auditability, minimum-necessary data, no resale of patient data.
- Local language and jurisdiction-specific workflow.
- Open standards and auditable procurement.
- Scalable district-to-state rollout.

**Pitch:**

> “KHAI is not an EMR replacement mandate. It is a thin, auditable care-operations layer that can sit on top of existing public systems, support ABDM/FHIR rails, and give district teams measurable follow-through for chronic care, post-discharge, and medication safety.”

**Implementation hook:**

- District pilot → state replication → national rail adapter.
- DPPA/DPDP/consent records and audit dossier support.
- Local language QA and implementation partner certification.

See: `docs/PUBLIC_SECTOR_INDIA_AND_GLOBAL_DEPLOYMENT_PLAN.md`.

---

### C. B2B hospital / clinic

**Buyer:** Hospital CEO, CIO, CMIO, Pharmacist-in-Chief, Quality lead.

**What they care about:**

- Fast time-to-value.
- No disruption to existing clinical systems.
- Clear pricing and entitlement boundaries.
- Defensible clinical-safety story.
- Evidence for board approval.

**Pitch:**

> “We do not ask you to trust autonomous AI. We give your clinicians evidence-linked proposals and tasks, require sign-off, and measure whether the workflow improves review time, medication reconciliation, and follow-up completion.”

**Implementation hook:**

- `COMMUNITY_OPEN` district/public pilot.
- `CLINIC_PRO` outpatient/polyclinic loop.
- `HOSPITAL_ENTERPRISE` smart hospital/MDT suite.
- `CLUSTER_NATIONAL` sovereign rail.

---

## 3. Major hurdles KHAI solves

| # | Major hurdle | Why it hurts | KHAI solution | Proof in product |
|---|---|---|---|---|
| 1 | **Legacy HIS/EMR lock-in** | Hospitals cannot rip and replace. | Brownfield HL7 v2, FHIR R4, DICOMweb, ABDM adapters act as middleware. | `/api/hl7/ingest`, `/fhir/Patient/<code>/$everything`, `/api/dicomweb/studies`, `/api/interop/validate-rail/<code>` |
| 2 | **Clinician trust and liability** | Clinicians reject opaque autonomous recommendations. | All outputs are drafts/requests/tasks/proposals; no autonomous prescribe, dispense, diagnose, or book. | Human review tasks, audited sign-off, `agent_proposals` override metrics |
| 3 | **Medication leakage between visit and home** | Prescribed-not-dispensed, dispensed-not-handed-over, skipped doses. | Five-checkpoint closed-loop medication workflow with QR handover and discrepancy escalation. | `/api/medications/adherence/sweep`, medication workspace, discrepancy reports |
| 4 | **Patient follow-up collapse** | Patients disappear after discharge; staff call manually. | Portal check-ins, refill requests, appointment requests with **explicit patient confirmation** of suggested slots. | `/api/portal/appointments/<request_uid>/confirm`, portal workflow, audit entries |
| 5 | **Alert fatigue** | More alerts mean more silence. | Bounded, evidence-linked tasks with SLA timers; overrides are measured. | `median review time`, `clinician override rate`, `/api/pilot/metrics` |
| 6 | **Fragmented MDT workflow** | Radiology/pathology/specialist decisions are scattered. | MDT case packs, structured study metadata, named specialist sign-off. | `/api/mdt/workspace`, `/api/studies`, sign-off audit |
| 7 | **No measurable ROI** | Pilots end in anecdotes. | Baseline + 90-day KPI targets + CSV export for board packs. | `GET /api/pilot/metrics`, `GET /api/pilot/metrics.csv` |
| 8 | **Slow procurement/security review** | Security evidence arrives after technical interest fades. | Live buyer-readiness snapshot and audit-chain verification. | `GET /api/admin/readiness`, `GET /api/audit/verify` |
| 9 | **Data residency and consent** | Public-sector deals stall on sovereignty. | Regional profiles, consent-scoped portal, field encryption, on-prem/sovereign design. | `docs/PUBLIC_SECTOR_INDIA_AND_GLOBAL_DEPLOYMENT_PLAN.md`, region switch APIs |
| 10 | **Multi-site governance** | Chains cannot scale one-off configs. | RBAC, region profiles, entitlements, audited subscription/invoice ledger. | `/api/billing/workspace`, `/api/billing/subscribe`, `402 entitlement_required` |
| 11 | **Ethical AI concern** | Boards fear PHI resale, ads, and opaque models. | No PHI resale, no ads, no third-party training; deterministic grounded guide with medical-advice refusal. | Commercial boundary + safety docs + strict CSP/no external fetches |
| 12 | **Bed/capacity pressure** | Discharge and flow decisions are reactive. | Bed board, ED boarding time, discharge readiness, coordinator escalation. | `/api/flow/board`, `/api/flow/escalate` |
| 13 | **Data retention burden** | Raw streams grow forever. | Retention policy, dry-run archive, purge, audit log never purged. | `/api/admin/sustainability`, retention CLI |

---

## 4. The unique product story

### “Safety-gated care operating layer”

Describe KHAI as **three layers**, not a chatbot:

1. **Interop layer**  
   HL7 v2 / FHIR R4 / DICOMweb / ABDM and national rails bring existing data in.

2. **Workflow layer**  
   Agents convert data into clinician-owned review tasks, medication checks, MDT packs, follow-up requests, and bed-flow escalations.

3. **Evidence layer**  
   Buyer readiness, hash-chain audit, KPI telemetry, CSV exports, and entitlement/billing make it governable and sellable.

### The safety ladder

Use this phrase in the deck:

> “KHAI automates the **work around the decision**, not the **clinical decision itself**.”

| Allowed | Not allowed |
|---|---|
| Draft order for clinician review | Autonomous prescribing |
| Refill request for pharmacist approval | Autonomous dispensing |
| Suggested appointment slot for patient confirmation | Autonomous booking |
| Diagnosis support draft | Autonomous diagnosis |
| Review task with SLA | Silent autonomous action |
| Evidence-linked guide | Free hallucinated medical advice |

### Ethical monetisation

> “We sell software, integration, implementation, and support. We do not sell patient data, do not run ads, and do not train third-party models on patient records.”

This is a **commercial advantage** in government and hospital-chain procurement.

---

## 5. 15-minute live demo script

Use the seeded demo environment. Do not paste real patient data into any demo form.

| Time | Show | Say |
|---|---|---|
| 0:00–1:30 | Landing page + storefront | “Two audiences: consumer/family self-serve and hospital B2B. Today we focus on institutional rollout.” |
| 1:30–3:00 | Public B2B demo request | “Lead capture is business-contact-only. No PHI. It is rate-limited and audited.” |
| 3:00–5:00 | Hospital sign-in + dashboard | “This is a command center across patients, medication, MDT, flow, and operations.” |
| 5:00–7:00 | Patient record + one-page PDF + Guide | “One-page clinician brief and deterministic grounded guide. No hallucinated advice.” |
| 7:00–9:00 | Medication workspace + adherence sweep | “Five-checkpoint closed loop. We detect breaks and create human-owned review work.” |
| 9:00–10:30 | Patient portal request + explicit confirm | “Appointment is a suggested slot until the patient confirms. No autonomous booking.” |
| 10:30–11:30 | HL7/FHIR/DICOMweb/ABDM validation | “We activate existing systems; we do not require a rip-and-replace.” |
| 11:30–13:00 | Buyer readiness + audit verify | “Procurement evidence is live, secret-free, and backed by an append-only hash chain.” |
| 13:00–14:00 | Pilot KPIs + CSV | “Board-ready evidence: baseline, 90-day targets, and CSV export.” |
| 14:00–15:00 | Ask | “Approve a 90-day proving pilot in one pathway, then replicate across sites.” |

### Demo endpoints to reference

- `POST /api/sales/demo-request`
- `GET /api/admin/readiness`
- `GET /api/sales/leads.csv`
- `GET /api/pilot/metrics`
- `GET /api/pilot/metrics.csv`
- `GET /api/audit/verify`
- `/api/portal/appointments/<request_uid>/confirm`

---

## 6. Slide deck outline

### Slide 1 — Title

**KHAI Hospital OS**  
*Safety-gated care operations for hospitals, chains, and public health systems*

Subtitle: “Activate the EMR you already have. Measure outcomes in 90 days.”

---

### Slide 2 — The real hospital problem

- Data exists; follow-through breaks.
- Discharge → home is a blind spot.
- Medication handover leaks.
- Clinicians distrust opaque AI.
- Procurement wants proof before rollout.
- EMR replacement is too risky.

---

### Slide 3 — KHAI positioning

**Not an EMR replacement. Not an autonomous AI doctor.**  
**A clinician-in-the-loop care operating layer.**

- Ingest
- Propose
- Route
- Confirm
- Audit
- Measure

---

### Slide 4 — Architecture in one picture

```text
HIS / EMR / LIS / PACS / National Rail
        ↓  HL7 v2 / FHIR R4 / DICOMweb / ABDM
KHAI Interop Layer
        ↓
Agents + Workflow Engine
        ↓  drafts / requests / tasks / proposals
Clinician · Pharmacist · Coordinator · Patient
        ↓  explicit human confirmation
Audit + KPI + Entitlement + Buyer Readiness
```

---

### Slide 5 — Unique differentiators

1. Safety-gated autonomy ladder.
2. Five-checkpoint medication closed loop.
3. Brownfield-first interoperability.
4. Live buyer-readiness evidence.
5. 90-day KPI proof pack.
6. No PHI monetisation.
7. Chain/government governance built in.

---

### Slide 6 — Clinical safety

Show the allowed/not-allowed table from section 4.

Closing line:

> “Automation stops at the door of the clinical decision. The human owns the decision.”

---

### Slide 7 — Interoperability

- HL7 v2 MLLP/GB18030/ACK.
- FHIR R4 `$everything` export.
- DICOMweb PACS ingest.
- ABDM / national-rail adapters.
- FHIR rail conformance validator.
- Region profiles: CN, SG, AU, IN, EU, US.

---

### Slide 8 — Medication and patient engagement

- Order → Dispense + QR → Handover → Administration → Pharmacist review.
- Refill sweep creates review work, not automatic refills.
- Portal check-ins, readings, caregiver scopes.
- Appointment requests create a suggested slot; patient explicitly confirms.
- Consent-scoped access and one-click revocation.

---

### Slide 9 — Governance, privacy, procurement

- RBAC: admin, coordinator, clinician, pharmacist, radiologist_mdt.
- Envelope encryption for sensitive fields.
- scrypt (N=16384, r=8, p=1) authentication with legacy PBKDF2-HMAC-SHA256 upgrade on login and scope-bound HS256 staff JWTs.
- SHA-256 hash-chained audit log.
- Strict self-only CSP; no inline scripts/styles; no external fetches.
- Secret-free `/api/admin/readiness`.
- MSA/DPA/SLA templates require local counsel.

---

### Slide 10 — 90-day proving pilot

| KPI | Target |
|---|---|
| Weekly record completeness | ≥ 70% |
| Median time to critical review | ≤ 12 hours |
| Medication discrepancy resolution | ≥ 90% |
| Remote follow-ups without travel | Tracked |
| Clinician override rate | < 35% |

---

### Slide 11 — Rollout roadmap

```text
Days 0–30   Baseline + one pathway + integrations
Days 31–60  Live workflow + human review + weekly KPI review
Days 61–90  Board evidence + SLA/ROI case + scale decision
Quarter 2   Replicate to additional sites / districts
```

---

### Slide 12 — Commercial model

- `COMMUNITY_OPEN`: district/public pilot.
- `CLINIC_PRO`: outpatient/polyclinic loop.
- `HOSPITAL_ENTERPRISE`: smart hospital/MDT suite.
- `CLUSTER_NATIONAL`: sovereign rail.
- Add-ons: brownfield onboarding, tele-gateway, localisation/compliance dossier.

See `docs/MONETISATION_AND_GO_TO_MARKET.md`.

---

### Slide 13 — The ask

> “Approve one 90-day proving pilot in a chronic-care or post-discharge pathway. Name a physician champion, pharmacist, coordinator, and IT lead. We will deliver baseline, live KPIs, buyer-readiness evidence, and a scale decision.”

---

## 7. Objection handling

| Objection | Response |
|---|---|
| “Is this an EMR replacement?” | “No. It wraps existing HIS/EMR/LIS/PACS and turns data into governed workflow.” |
| “Does KHAI prescribe or diagnose?” | “No. It produces drafts, requests, tasks, and proposals. Humans sign off.” |
| “Will it increase alert fatigue?” | “We measure override rate and review time; tasks are bounded, evidence-linked, and owned.” |
| “Will you train models on our patient data?” | “No. Revenue is B2B SaaS/implementation/support. No PHI resale, ads, or third-party training.” |
| “Can we deploy on-prem / in-country?” | “The sovereign/chain tier is designed for on-prem or VPC deployment with regional adapters and data-residency planning.” |
| “How do we prove value?” | “Baseline in weeks 1–2, live KPIs in-product, CSV export for the board pack.” |
| “How do we handle legal liability?” | “Decision-support boundary, explicit human confirmation, audit chain, and counsel-reviewed local contracts. Not a regulatory certification claim.” |
| “What if clinicians reject it?” | “Override rate is a KPI. We tune workflow with the physician champion before scaling.” |
| “How fast can we start?” | “A single-site pilot can begin after integration scoping, named owners, and data-sharing approval.” |

---

## 8. Discovery questions

Ask these before presenting pricing:

1. Which EMR/HIS/LIS/PACS do you use at each site?
2. What is the biggest between-visit failure: medication, follow-up, readmission, or MDT delay?
3. Who owns clinical sign-off today?
4. What is your current review-time or no-show baseline?
5. Which regulator/framework drives procurement: ABDM/DPDP, PDPA/HCSA, GDPR/EHDS, HIPAA, Privacy Act?
6. Is the first deployment a single clinic, a hospital, a chain, or a state program?
7. What evidence does the board need to approve scale?
8. What is the target pathway for the 90-day pilot?

---

## 9. Proposal structure for a buyer

Use this as your written proposal skeleton:

1. **Executive summary** — one pathway, one site, 90 days.
2. **Current-state problem** — baseline metrics and named failure points.
3. **KHAI scope** — interop, workflow, safety boundary, roles.
4. **Implementation plan** — days 0–30, 31–60, 61–90.
5. **Governance** — RBAC, consent, audit, data residency.
6. **Success criteria** — five KPIs with targets.
7. **Evidence deliverables** — buyer readiness JSON/UI, audit verification, pilot CSV.
8. **Commercial quote** — tier + add-ons + local taxes/implementation.
9. **Scale option** — additional sites/districts/national rail.
10. **Legal** — MSA/DPA/SLA template with local counsel review.

---

## 10. Proof pack to send after the demo

- `docs/B2B_SALES_READINESS_AND_DEMO_REQUESTS.md`
- `docs/WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md`
- `docs/MONETISATION_AND_GO_TO_MARKET.md`
- `docs/PILOT_PLAYBOOK_AND_ROI.md`
- `docs/B2B_MSA_DPA_SLA_TEMPLATE.md`
- `docs/PRODUCTION_DEPLOYMENT_CHECKLIST.md`
- `docs/PUBLIC_SECTOR_INDIA_AND_GLOBAL_DEPLOYMENT_PLAN.md`
- `docs/CLINICAL_SAFETY_PATIENT_FLOW_AND_SUSTAINABILITY.md`
- `docs/MEDICATION_ADHERENCE_LAYER.md`

Live proof:

- `/api/admin/readiness`
- `/api/audit/verify`
- `/api/pilot/metrics.csv`
- `/api/sales/leads.csv`
- `/api/interop/validate-rail/<code>`

---

## 11. Language guardrails for sales

### Say this

- “Decision support with explicit human confirmation.”
- “Safety-gated workflow automation.”
- “Brownfield-first; works with existing systems.”
- “Live procurement evidence.”
- “90-day measurable pilot.”
- “No PHI resale, no ads.”
- “Templates require local counsel review.”

### Do not say this

- “AI doctor.”
- “Autonomous prescribing/dispensing/diagnosis/booking.”
- “HIPAA/GDPR/PDPA certified” unless formal certification evidence exists.
- “Guaranteed clinical outcomes.”
- “We train on your patient data.”
- “Replace your EMR in 90 days.”

---

## 12. Closing message

> **Hospitals do not need another dashboard. They need a safe, auditable way to close the loop between clinical intent and patient reality. KHAI does that with the EMR they already have, with humans in control, and with evidence a board or government can inspect.**

**Next step:** submit a no-PHI demo request, run the 15-minute demo, then scope one 90-day proving pilot.
