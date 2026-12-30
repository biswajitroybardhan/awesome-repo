# KHAI Hospital OS — Capability Gap Register

**Owner:** Biswajit Roy Bardhan / KHAI
**Baseline:** verified against the repository at commit `54fd336` (`origin/master`).
**Status:** working tracker — internal use. Do **not** send this document to a buyer as a proof artefact; the buyer-facing, authoritative statement is `/api/admin/readiness` and its `evidence_gaps` field.

> **Honest attribution & scope:** this register was derived by comparing KHAI with the *publicly documented engagement method* of Prof. Aurel K. Qian (钱琨) — former Fudan Zhongshan Hospital information leader, HIMSS APAC Advisory Board member, Co-Founder/CMO of SenseCare. It references **method only**: no endorsement, partnership, or proprietary code is claimed. Her approach is used as a lens for what an institutional buyer will expect, not as a credibility claim.

> **Safety guardrail:** every item below must be delivered as documentation, configuration, governance workflow, or evidence. Nothing in this register authorises autonomous refill, dispense, prescribe, diagnose or booking, image interpretation by KHAI, PHI monetisation, browser external fetches, or inline scripts/styles.

---

## 1. Baseline — already present, not gaps

| Area | Evidence in repo |
|---|---|
| Brownfield interoperability | `interoperability.py` (HL7 v2 MLLP + GB18030 + ACK, FHIR R4 `$everything`, DICOMweb, `khai-sync-v2`), `abdm.py` (HIP encrypted FHIR exchange) |
| Safety-gated action | `agents.py` proposals with `Accept`/`Edit`/`Reject` and `clinician_override_rate_pct`; draft/sign-off medical orders; explicit patient slot confirmation |
| Audit & security | SHA-256 hash-chained append-only audit + `/api/audit/verify`, Fernet field encryption, strict self-only CSP, deny-by-default CORS, rate limiting, RBAC/consent |
| Clinician toolkit | `clinical_toolkit.py` — 47 calculators, 16 emergency playbooks, 38-rhythm ECG library, HMAC-signed drills, daily cases |
| Workforce incentives (partial) | `stakeholder_hub.py` — COI disclosures, engagement logs, six server-derived compliant incentive programs with event audit |
| Buyer evidence | `sales.py` — secret-free `/api/admin/readiness`, explicit `evidence_gaps`, `/api/pilot/metrics.csv`, no-PHI lead capture and CSV export |
| Clinical governance evidence | `intended_use.py` versioned intended-use register, `governance.py` rationale/basis/qualification/override-reason capture, `409 already_decided` guard, aggregate oversight evidence (see `docs/CLINICAL_GOVERNANCE_AND_INTENDED_USE.md`) |
| Backup/restore | `cli.py` — `backup-db` and staged, integrity-checked, auditable `restore-db`; quarterly drill checklist in `PRODUCTION_CHECKLIST.md` |

**Honest summary:** KHAI is a strong single-tenant SQLite appliance with local passwords and strong in-product safety evidence. The clinical-safety story is real; the enterprise-assurance and institutional-governance story is mostly roadmap.

---

## 2. Gap register — features & tools

Status values: **Missing** · **Partial** · **Planned** · **Done**. Owners are *proposed roles* — assign named people before work starts.

### A. Governance & consensus infrastructure (highest value)

| ID | Gap | Why it matters | Proposed owner | Priority | Status |
|---|---|---|---|---|---|
| G-01 | AI/clinical governance committee module: charter, membership, agenda, minutes, proposal queue, independent reviewer, decision register, reconsideration, recorded right-to-refuse | Prof. Qian's central mechanism was a committee-like structure where decisions pass through management levels and every viewpoint is heard before execution | Clinical Governance Lead (to appoint) | P0 | Partial (**software workflow MVP shipped** in `khai_hospital/committee.py`, migration `0021_governance_committee`, `/api/governance/committee*` and `/api/governance/committees/*`, staff console Governance card, `docs/GOVERNANCE_COMMITTEE_MVP.md`: versioned draft→human-ratified charter, attested membership with anti-self-appointment, meetings/minutes draft→approved-immutable, agenda items linking proposals or intended-use revisions, member viewpoints including separate `right_to_refuse` + mandatory `minority_views` on dissent/refusal, chair-only decision register with ratified-charter quorum + attested independent-member presence, reconsideration requests with non-self review and append-only supersession preserving original decisions; **external human work still required**: real hospital appointment/constitution of named members and chair, local charter ratification, legal/accreditation recognition — tables ship empty (`not_constituted`) and committee decisions never execute clinical actions or change `agent_proposals.decision`) |
| G-02 | Independent-review evidence: reviewer identity/qualifications, review date, cited basis, override rationale, exportable per decision | Human oversight must be *demonstrable*, not just asserted | Clinical Governance Lead | P0 | Partial (proposal-level rationale/basis/qualification/override + hash-chained `audit_log` and aggregate `GET /api/governance/oversight-evidence` still shipped; **new committee independent-review evidence MVP**: `governance_independent_reviews` + `POST /api/governance/committee/decisions/<uid>/independent-review` and per-decision JSON/CSV export (`.../decisions/<uid>/evidence`, `.../evidence.csv`, bulk `.../evidence-export[.csv]`, CLI `committee-evidence`) capturing reviewer username, account/committee role, qualification, review date, cited basis, rationale, `override_rationale` (required for non-`concurs` outcomes), PHI-free COI/recusal summary, dissent/refusal statements and `independent_review` derived honestly from reviewer distinct from decider/recorder/agenda-or-revision author/linked proposal decider + attested independence; **external human work still required**: genuine independent reviewer appointment and real non-concurrence review by qualified hospital reviewers) |
| G-03 | Intended-use register: function-by-function intended purpose, versioned, exposed in-product | FDA CDS guidance and EU MDR Rule 11 treat intended purpose and promotional claims as evidence questions | Product Owner + Regulatory Lead | P0 | Baseline shipped and extended (`khai_hospital/intended_use.py` static baseline `GET /api/governance/intended-use` unchanged as `draft_for_clinical_governance_review`; **new** persisted versioned `intended_use_revisions` via `POST/GET /api/governance/intended-use/revisions` that enter `draft`, link to an agenda item and ratify or reject **only** through a quorum-valid human committee `governance_decisions` record with `ratified_by`/`ratified_at`/linked decision UID, supersession history preserved; still local governance records only — not regulatory clearance) |
| G-04 | FDA four-criteria mapping, EU MDR Rule 11 boundary memo, WHO oversight mapping | Regulators and procurement ask for the mapping, not just the design intent | Regulatory Lead | P0 | Partial (engineering draft `docs/REGULATORY_BOUNDARY_MAPPING.md` maps in-product evidence to FDA CDS criteria, MDR Rule 11 boundary and WHO oversight expectations with explicit "not clearance" limits; local legal/clinical ratification and claim review still required) |
| G-05 | Link COI disclosures and stakeholder engagements to specific committee agenda items | COI data exists but is not attached to the decision it could bias | Clinical Governance Lead | P1 | Partial (proposal-level `compute_decision_conflict_context` and `GET /api/governance/decision-conflicts/<proposal_uid>` retained; **new agenda-specific linkage**: `governance_agenda_coi_links` links a specific `agenda_item_uid` to an existing `conflict_disclosures.disclosure_id` or `mr_engagements.engagement_id` (subject ownership verified) for a named committee member, plus auto-surfaced member COI summary at `GET /api/governance/committee/agenda-items/<uid>/conflicts`; human-recorded recusal decisions (`recused` or `no_recusal_required` + rationale + attestation; self-recusal or admin/coordinator) at `POST .../coi-links/<link_uid>/recusal`; decision finalization blocked (`409 unresolved_coi_review`) while any linked COI is `under_review` or without `coi_review_confirmed` + `coi_review_note`, recused members blocked from voting/reviewing (`403 member_recused`) and excluded from quorum; no automated legal conflict determination — local recusal policy and named human review remain external) |

### B. Shared language & standards

| ID | Gap | Why it matters | Proposed owner | Priority | Status |
|---|---|---|---|---|---|
| G-06 | Enterprise data dictionary / metadata catalogue: canonical indicator definitions, owners, lineage, versioning, local-field mapping | She standardised the vocabulary *before* integrating systems; without it, "consensus" is impossible | Interop Lead | P0 | Partial (draft v0.1 `docs/ENTERPRISE_DATA_DICTIONARY.md` defines current dashboard/pilot/tenancy/governance indicators with owners, lineage, privacy class and k≥5 suppression; local-field mapping to external EMRs still required) |
| G-07 | Terminology server bindings: LOINC / UCUM / SNOMED CT / ICD-10/11 value-set validation | Already reported as `not_yet_evidenced` by `/api/admin/readiness` | Interop Lead | P1 | Missing |
| G-08 | Published conformance matrix / CapabilityStatement: US Core STU 6.1, SMART App Launch, ABDM HPR/HFR/NHCX/UHI, HL7 v2, DICOMweb | Buyers shortlist on profiles, not on "we support FHIR" | Interop Lead | P1 | Partial (draft `docs/INTEROPERABILITY_CONFORMANCE_MATRIX.md`, honest draft `GET /fhir/metadata` CapabilityStatement listing implemented surfaces only, synthetic PHI-free fixtures in `conformance/fixtures/` + `tools/validate_conformance_fixtures.py`; `terminology_conformance` remains `not_yet_evidenced`, no external validator reports or profile certification) |
| G-09 | Legacy-EMR mapping tool, bulk backfill, versioned migrations | Current schema changes are ad-hoc `ALTER TABLE` | Engineering Lead | P1 | Partial (`schema_migrations` with 21 versioned migrations + operator-run `legacy-emr-v1` CSV backfill CLI: dry-run default, PHI-header rejection, idempotent additive patients/observations, PHI-free batch ledger and audit; no site-specific EMR dictionaries, free-text clinical mapping, or terminology-server validation) |
| G-10 | Standards-contribution pipeline: draft spec → external review → published version | She co-authored a Shanghai Health Commission standard — that is how one hospital's practice became a scalable standard | Product Owner | P2 | Missing |

### C. Small-scenario proof (POC) tooling

| ID | Gap | Why it matters | Proposed owner | Priority | Status |
|---|---|---|---|---|---|
| G-11 | POC harness with pre-registered test cases and acceptance criteria | Productises the rigorous 3-week POC discipline that won her vendor selection | Product Owner | P1 | Done (functional in-repo baseline: `tools/poc_harness.py` + `docs/POC_HARNESS.md`, 6 pre-registered acceptance cases, PHI-free JSON report; site-specific clinical POC execution and sign-off still required — not clinical validation) |
| G-12 | Baseline/endline export, comparator site, de-identified analytics | Required to turn a demo into quantitative adoption evidence | Data/Pilot Lead | P2 | Partial (in-product PHI-free baseline/endline/checkpoint KPI snapshots with SHA-256 digests, observational deltas and CSV export at `/api/pilot/snapshots`, `/api/pilot/snapshot-compare`, `/api/pilot/baseline-endline.csv`; appliance-wide scope only — no comparator site, risk adjustment, or clinical outcome validation) |
| G-13 | TCO/ROI calculator, board dashboard, published case study | Roadmap P2; executive buyers need the business case | Sales Lead | P2 | Partial (`khai_hospital/finance.py`: PHI-free assumption-driven `tco-model-v1` with conservative/base/optimistic savings realisation, discounted cashflow, saved scenarios/CSV and admin board dashboard; no buyer-supplied local pricing, measured baseline/endline business case, or published case study) |
| G-14 | Onboarding wizard, air-gapped installer, training records | Roadmap P1; reduces deployment friction | Engineering Lead | P1 | Partial (`khai_hospital/onboarding.py`: manual 8-step sign-off checklist, PHI-free SHA-256 air-gap bundle manifest + verifier CLI, and shared training-record ledger; no signed ISO/VM image, auto-installer, or guided browser wizard) |

### D. Enterprise identity & tenancy

| ID | Gap | Why it matters | Proposed owner | Priority | Status |
|---|---|---|---|---|---|
| G-15 | OIDC/SAML SSO, MFA policy, SCIM 2.0, JIT provisioning, IdP-group→role mapping, token revocation, IGA/JML audit export | Near-universal procurement requirement; `sso_scim` remains `not_yet_evidenced`. Baseline now exists: admin-only provisioning/deprovisioning hooks with group→role mapping and hashed external IDs, staff JWT session revocation (`token_version`), identity audit CSV, and honest SSO/SCIM planning flags (`docs/ENTERPRISE_IDENTITY_AND_SERVICE_IDENTITIES.md`). No OIDC/SAML protocol, MFA enforcement, SCIM 2.0 endpoint, or live IdP test. | Security Lead | P0 | Partial (hooks only; no live SSO/SCIM) |
| G-16 | Org → chain → site → ward hierarchy, row-level scoping, cross-site KPI rollup, group-level governance | Chains and governments buy per-site and govern centrally; current model is flat | Engineering Lead | P0 | Partial (in-app hierarchy + explicit user/service site scopes + `X-Site-Code` selection + site-filtered clinical APIs/sweeps + IdP-group→site mapping hook + PHI-free chain rollup, with `site_tenancy` now `evidenced` in `/api/admin/readiness`; single SQLite appliance with no cryptographic tenant isolation, per-tenant keys, physical separation, or independent assurance — `docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md`) |
| G-17 | Scoped, expiring, auditable service identities for KHAI's own agents | Implemented: `service_identities` table + admin issue/list/revoke endpoints, SHA-256 token digest storage, TTL cap, `agents:run`-only scope, hash-chained audit on issuance/use/revocation; service tokens cannot decide proposals or access admin endpoints (`docs/ENTERPRISE_IDENTITY_AND_SERVICE_IDENTITIES.md`). | Security Lead | P1 | Addressed (in-app baseline; no external IdP/secret manager rotation) |

### E. Assurance & procurement evidence

| ID | Gap | Why it matters | Proposed owner | Priority | Status |
|---|---|---|---|---|---|
| G-18 | VAPT report, SOC 2 Type II / ISO 27001, signed DPIA, executed BAA/DPA, SBOM, subprocessor register, breach runbook | Config checks are not independent assurance; reported `not_yet_evidenced`. Baseline now exists: `SECURITY.md`, `/.well-known/security.txt`, CRA Art. 14 runbook + incident template, and a built-in CycloneDX Python-deps SBOM CLI (no image/OS SBOM, no VAPT/certification). | Security Lead | P0 | Partial (baseline only; no independent assurance) |
| G-19 | Control→evidence map for buyers | Converts existing strong controls into answerable questionnaire responses | Security Lead | P0 | Baseline shipped (`khai_hospital/assurance.py`, `GET /api/admin/control-evidence-map`, `control_evidence_map` in `/api/admin/readiness`, `docs/CONTROL_EVIDENCE_MAP.md`): 15 controls with inspectable endpoints/docs, live config-check status and linked evidence gaps. Explicitly not independent assurance or certification. |
| G-20 | RPO/RTO statement, failover/replication, load test, **completed and recorded restore drill** | Baseline now exists: operator-declared `KHAI_DR_RPO_MINUTES`/`KHAI_DR_RTO_MINUTES`, `cli drill-restore` staged verified drill + report, `cli dr-readiness`, four `ha_dr` checks in `/api/admin/readiness` (`docs/DR_DRILL_EVIDENCE.md`), and explicit outage/continuity bookkeeping with PHI-free paper-fallback markers and auditable reconnect reconciliation (`N-08`, `docs/CONTINUITY_AND_OUTAGE_MODE.md`). No failover/replication/PITR, no load-tested end-to-end RTO, and no operator drill report is bundled; `ha_dr` stays `not_yet_evidenced` until a real drill is recorded. | DevOps Lead | P1 | Partial (drill-evidence and continuity-bookkeeping baseline only; no HA/failover or offline clinical replay) |
| G-21 | RFP/RFI response library, requirement-evidence matrix, security questionnaire, priced BOQ, SLA credits, reference packet, GeM/DPGA artefacts | Tender readiness, especially public sector | Sales Lead | P2 | Partial (`khai_hospital/procurement.py`, `rfp-matrix-v1` 13-row requirement-evidence matrix with data-driven live readiness statuses/claim limits, PHI-free build/config/schema fingerprint, and named human counsel/DPO review record (`0017_counsel_review`, admin record endpoint) deriving `independent_legal_review` per scope; `/api/admin/procurement/matrix[.csv]`, CLI `rfp-matrix`; no priced BOQ, SLA credits, completed tender submission, reference packet, GeM/DPGA artefacts, or external legal sign-off) |
| G-22 | Institutional relationship CRM: account hierarchy by ministry/agency/hospital group, programme membership, engagement stage | Current `sales_leads` is business-contact-only - it cannot track *which door* was knocked | Sales Lead | P1 | Partial (`khai_hospital/institutional_crm.py`: admin-only ministry/agency/hospital-group/hospital/clinic-network hierarchy, programme stages, business-lead links, PHI-free hierarchy report/CSV and audit trail; no external CRM sync, ministry procurement workflow, or named buyer accounts pre-loaded) |

### F. Workforce readiness & incentives (partial)

| ID | Gap | Why it matters | Proposed owner | Priority | Status |
|---|---|---|---|---|---|
| G-23 | Role-based curricula, competency assessment, training records/certificates, refresher tracking | Toolkit drills exist, but completion and competence are not recorded | Clinical Governance Lead | P1 | Partial (frozen safety/governance curricula for 5 staff roles, server-graded assessments with human attestation, internal certificate records, CSV export and refresher due/overdue report; no site-specific clinical competency validation, regulatory accreditation, or LMS integration) |
| G-24 | Contribution-to-asset attribution: which clinician authored which rule/knowledge item, linked to audit and reward | She explicitly named "how do we allocate the return for innovation to our contributors?" as a first-order problem | Product Owner | P1 | Partial (`0018_contribution_attribution` + `khai_hospital/attribution.py` + admin record/list/summary endpoints; named human attestation, PHI-free/contributor-name-free audit detail, no IP/royalty/entitlement calculation; legal/HR/reward policy remains external) |
| G-25 | Incentive approval/disbursement workflow | Currently points events only, with server-derived metrics and no payout/authorisation step | Clinical Governance Lead | P2 | Partial (`0019_incentive_approval_workflow` + `khai_hospital/incentives.py` + admin request/review/disbursement endpoints; explicit human COI attestation, requester!=approver!=disburser segregation, no payment execution, prohibited per-prescription/recommendation/volume metrics; local legal/compliance review and actual payout rails remain external) |

### G. Jurisdiction packs & rails

| ID | Gap | Why it matters | Proposed owner | Priority | Status |
|---|---|---|---|---|---|
| G-26 | CN / SG / AU local compliance packs (PIPL/DSL/CAC; Singapore PDPA/HCSA; Privacy Act / My Health Record; HISO 10029.1:2023 is NZ guidance cross-reference only, not SG law) | Only generic guidance, not local packs | Regional Lead | P1 | Partial (`khai_hospital/jurisdictions.py` draft `jurisdiction-pack-v1` packs for CN/SG/AU + admin JSON/CSV + `jurisdiction-pack` CLI; control-to-topic mappings carry explicit claim limits, NZ-HISO cross-reference note, live readiness gap context, PHI-free fingerprint, and per-region named human counsel/DPO review record (`0017_counsel_review`) deriving `independent_legal_review`; `conformance_status` stays `unassessed_draft_mapping`; local counsel/DPO review, DPIA/filings and site workflow evidence remain external) |
| G-27 | ABDM HIU client, gateway registration, delivery worker, mTLS/JWT callback verification | HIP side exists; HIU side does not | Interop Lead | P1 | Missing |
| G-28 | US Core / SMART conformance evidence, NHCX, UHI | Market-specific rail expectations | Interop Lead | P1 | Missing |

### H. Paper-prescription digitisation (manual only)

| ID | Gap | Why it matters | Proposed owner | Priority | Status |
|---|---|---|---|---|---|
| G-29 | Handwritten/paper prescription capture without autonomous interpretation | Paper prescriptions remain common; unsafe OCR or image interpretation can cause medication errors | Clinical Governance Lead + Pharmacist Lead | P1 | Partial (`khai_hospital/prescription_review.py`, migration `0016_prescription_transcription`, `/api/prescription-review/*`, `docs/PRESCRIPTION_TRANSCRIPTION_WORKSPACE.md`: local-only image intake with MIME/size/SHA-256 checks and authorisation acknowledgement, human-typed structured transcription, independent second-reviewer line-by-line attestation, illegible escalation, PHI-free audit and aggregate summary; **no OCR, no handwriting/image interpretation, no medication-order creation/dispensing**; off by default in production; local SOP, site-specific clinical validation and named governance sign-off still external) |

---

## 3. Missing skills (organisational capabilities)

| ID | Missing skill | Why it matters | Proposed owner | Priority | Status |
|---|---|---|---|---|---|
| S-01 | Standards authorship / committee facilitation | Turning hospital practice into a published standard is the scaling mechanism, not a byproduct | Product Owner | P1 | Missing |
| S-02 | Regulatory translation — regulator ↔ engineer ↔ clinician | Needed to write intended-use and boundary memos without overclaiming | Regulatory Lead | P0 | Missing |
| S-03 | Clinical governance chairmanship — running independent review and documenting dissent | A committee module without a chair is theatre | Clinical Governance Lead | P0 | Missing |
| S-04 | Procurement & assurance liaison — security questionnaires, VAPT/SOC2/ISO evidence | Deals stall when assurance questions arrive after the demo | Sales Lead + Security Lead | P0 | Missing |
| S-05 | DR drill conductor / RPO-RTO owner | A CLI command is not an operational capability | DevOps Lead | P1 | Missing |
| S-06 | Clinician-reviewed regional localisation (zh-CN, SG, AU terminology and workflow QA) | Safety claims must hold in the local clinical language | Regional Clinical Lead | P1 | Missing |
| S-07 | Institutional relationship building with hospital 一把手 and ministry programme channels | Her entry was a government talent programme plus a top-down hospital mandate, not an IT tender | Product Owner | P0 | Missing |

---

## 4. Deliberately **not** gaps — do not add

These would weaken the boundary that makes KHAI defensible:

- Autonomous refill, dispense, prescribe, diagnose or booking.
- KHAI interpreting medical images or raw signals to change clinical classification.
- PHI in sales/CRM flows, PHI resale, or advertising.
- Browser external fetches or inline scripts/styles (preserve `connect-src 'self'` and `style-src 'self'`).
- Unreviewed high-risk outputs presented as directives rather than human-reviewable options.

---

## 5. Recommended order (cheapest, highest credibility first)

1. **G-03, G-04, G-19, G-08** — intended-use register, FDA/MDR/WHO mapping, control→evidence map, conformance matrix. Documentation only, zero code risk, immediately usable in procurement.
2. **G-01, G-02, S-03** — governance committee software MVP is now shipped (`khai_hospital/committee.py`); **still external**: appoint a real named hospital chair/members, constitute and ratify the local charter, and link to local SOPs. Links proposals, COI disclosures and audit into one reviewable non-clinical record.
3. **G-06, G-07** — data dictionary and terminology bindings.
4. **G-15, G-16** — SSO/SCIM and site hierarchy.
5. **G-18, G-20, S-04, S-05** — assurance pack, VAPT, completed restore drill, named owners.
6. **G-11 to G-13, G-22, S-01, S-07** — POC/ROI kit, institutional CRM, standards and relationship capability.

This matches the 30-day sequence in [`WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md`](WHAT_ELSE_COULD_BE_DONE_RESEARCH_AND_ROADMAP.md): ship each as documentation/config first, then code.

**Rule of truth:** `/api/admin/readiness` remains authoritative for what is evidenced. When a gap closes, update both this register and the endpoint in the same change; never mark an item Done on the strength of a document alone where independent assurance is required.

**External handoff register:** [`EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md`](EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md) lists every blocker that repository code cannot clear (owner, required evidence artefact, verification point and open blocker), stating explicitly that no external evidence has been fabricated and `not_yet_evidenced` items remain unevidenced.

**Companion backlog:** [`NEXT_WAVE_OPPORTUNITIES.md`](NEXT_WAVE_OPPORTUNITIES.md) tracks twelve new, time-sensitive opportunities not listed here (HIMSS AI Outcomes Framework, CRA Article 14, accessibility conformance, shadow mode, human-factors telemetry, and others). Items promoted into delivery are added to this register.

---

## 6. Sources consulted for the engagement-method lens

- [HIT Expert — 钱琨博士：做AI时代医工融合的探路者](https://www.hit180.com/78005.html) — org restructuring, top-down mandate, consensus-building, national new-infrastructure project.
- [HIT Expert — 数据中台是迈向"未来医院"的第一步](https://www.hit180.com/62598.html) — Shanghai Health Commission standard, vendor POC, Shanghai talent programme.
- [Forbes China / Tencent — 跨界力推医学数字化迭代](https://news.qq.com/rain/a/20230427A08BUB00) — talent programme, provincial/national projects, "investor model".
- [HIMSSCast — Hospital AI is only as ready as its workforce](https://himsscast.buzzsprout.com/728309/episodes/19626721-himsscast-hospital-ai-is-only-as-ready-as-its-workforce) — HIMSS + government governance infrastructure, incentives, small-scenario evidence.
- [HIMSS APAC Advisory Board](https://www.himss.org/who-we-are/leadership-advisory-board), [NTU iAIM 2026](https://event.ntu.edu.sg/iAIM/pages/speakers), [Talking HealthTech 640](https://www.talkinghealthtech.com/podcast/640-himss26-how-asia-pacific-is-driving-healthcare-collaboration-digital-excellence-ai-adoption) — Singapore/Australia professional channels.
