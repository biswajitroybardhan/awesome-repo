# Clinical Governance, Intended Use & Human-Review Evidence

**Owner:** Biswajit Roy Bardhan / KHAI
**Scope:** G-01 / G-02 / G-03 in-product evidence baseline (KHAI Hospital OS v2.1+).

> **Honest attribution & scope:** this design draws on the *publicly documented method* of Prof. Aurel K. Qian (钱琨) — consensus through structured multi-level clinical governance and small-scenario proof before scale. KHAI Hospital OS is an independent implementation; **no endorsement, partnership, or proprietary code is claimed**.

> **Not a certification:** this baseline provides inspectable in-product evidence of intended-use boundaries and recorded human decisions. It is **not** an independent clinical governance committee, regulatory clearance, FDA/EU MDR conformity assessment, VAPT, SOC 2, ISO 27001, or HIMSS/other endorsement. Named local reviewers and a hospital-run committee must ratify intended use and oversight before clinical deployment.

---

## 1. What shipped

| Gap | In-product baseline | Where to inspect |
|---|---|---|
| G-03 Intended-use register | Versioned, function-by-function statement of intended purpose, explicit "not intended for", required human oversight, inputs/outputs, and available audit evidence for five functional areas | `khai_hospital/intended_use.py`; `GET /api/governance/intended-use` (staff RBAC); staff console → Governance |
| G-02 Independent-review evidence | Human proposal decisions now require a non-empty **rationale**; optional review basis/cited source, reviewer display name and role-derived qualification; override reason for `edited`/`rejected`; immutable re-decision guard (`409 already_decided`) | `khai_hospital/governance.py`; `POST /api/proposals/<uid>/decision`; `agent_proposals` columns; append-only `audit_log` |
| G-01 Committee workflow | **Governance workflow software MVP now shipped (non-clinical, ships empty `not_constituted`):** versioned charter draft-to-human ratification, attested membership (no self-appointment), meetings/minutes (approved immutable), agenda items linked to proposals or intended-use revisions, member viewpoints incl. separate `right_to_refuse` + mandatory `minority_views`, chair-only quorum-checked decision register, non-self-reviewed reconsideration with append-only supersession, COI/recusal links on agenda items (G-05), independent review evidence export JSON/CSV (G-02), intended-use revisions draft-to-committee-ratified (G-03). **Still human-external:** actual hospital constitution/appointment, charter adoption under hospital authority, and real meetings. Committee decisions never execute clinical actions. See `docs/GOVERNANCE_COMMITTEE_MVP.md`. | `khai_hospital/committee.py`; `GET/POST /api/governance/committee`; `/api/governance/committees/*`; `/api/governance/intended-use/revisions`; `python -m khai_hospital.cli committee-evidence`; plus existing `GET /api/governance/oversight-evidence` and `GET /api/governance/intended-use` (unchanged) |

All endpoints are staff-authenticated. No PHI is added to sales leads or exported to external services. CSP remains `style-src 'self'`, no inline scripts/styles, `connect-src 'self'`.

## 2. Human decision workflow (unchanged safety boundary)

1. Deterministic agents (`khai_hospital/agents.py`) create evidence-linked `agent_proposals` with `rule_version`, `confidence_note`, and `requires_human_signoff = 1`. Outputs are **decision-support drafts**, never directives.
2. A permitted human (`clinician`, `radiologist_mdt`, `admin`) records `accepted`, `edited`, or `rejected` with a rationale and optional cited basis. Legacy `note` is accepted as the rationale fallback; an empty rationale is rejected with HTTP 400.
3. The decision, rationale, basis, reviewer identity/qualification, override reason, and source evidence are appended to the SHA-256 hash-chained `audit_log` (`action = proposal_<decision>`), and stored on `agent_proposals` for review export.
4. A decided proposal cannot be silently overwritten (HTTP 409). Corrections must be recorded as a new audited event under local governance procedure, not by mutating history.
5. Appointment booking, medication prescribing/dispensing/refills, and diagnosis remain human-explicit actions; nothing in this baseline changes those boundaries.

## 3. Buyer-facing evidence and honest limits

`GET /api/admin/readiness` now includes `clinical_governance`:

- `intended_use_version` and `intended_use_status` (`draft_for_clinical_governance_review`);
- `oversight`: decisions recorded, decisions with rationale / review basis / reviewer qualification, overrides recorded and with reason, distinct deciding accounts, and the audit verification endpoint;
- `limits`: explicit statement that this is in-product evidence only and requires local governance ratification.

`evidence_gaps` remains the authoritative list of enterprise capabilities with explicit evidence status (`sso_scim`, `site_tenancy`, `third_party_assurance`, `ha_dr`, `terminology_conformance`). Passing config checks or having review fields does **not** close those gaps; `ha_dr` has a drill-evidence baseline (`docs/DR_DRILL_EVIDENCE.md`) but stays `not_yet_evidenced` until an operator records a passing restore drill, and never implies HA/failover or certification. Likewise `sso_scim` has in-app IGA lifecycle hooks and `agents:run`-only service identities (`docs/ENTERPRISE_IDENTITY_AND_SERVICE_IDENTITIES.md`) yet stays `not_yet_evidenced` without live IdP federation; service identities cannot decide proposals or sign clinical actions.

### What a hospital still has to do

- Appoint a named governance chair, reviewers, and independent reviewer(s) in the hospital's real governance structure and record their appointments in `governance_members` (the tables ship empty; software does not constitute a committee); record qualifications and conflicts of interest (see `stakeholder_hub.py` COI disclosures and agenda COI links in `docs/GOVERNANCE_COMMITTEE_MVP.md`).
- Ratify or amend the intended-use register for local scope, language, and regulatory jurisdiction; link it to local SOPs and incident/override review cadence.
- Run periodic independent review of overrides and near-misses; retain audit-chain exports under the local records-retention policy.
- Obtain independent VAPT/assurance and local regulatory advice before making conformity or clearance claims.

---

## 4. Data minimisation

`agent_proposals` review fields contain reviewer-entered text and qualification labels. They are **not** exported with sales leads, pilot KPI CSV, or any external request. The oversight summary returns aggregate counts only; full decision detail stays inside authenticated staff views and the append-only audit log.
