# Governance Committee MVP (G-01 / G-02 / G-03 / G-05)

**Module:** `khai_hospital/committee.py`
**Migration:** `0021_governance_committee` (schema version 21)
**Status:** In-product human-governance workflow software (non-clinical). Ships **empty** — zero committees, zero charters, zero members, zero decisions.

> **Honest boundary statement**
> - KHAI does **not** convene, chair, appoint, accredit, or run a hospital governance committee. A named human committee must be constituted by the hospital outside the software and its records entered by named staff.
> - Default state is honestly `not_constituted` (`GET /api/governance/committee/summary` → `constitution_status: "not_constituted"`, `hospital_constituted_committee_verified: false`, `independent_committee_accreditation: false`, `regulatory_clearance: false`).
> - Committee decisions are **governance records only**. Recording or ratifying a committee decision **never** updates `agent_proposals.decision`, creates/modifies/signs/dispenses medication orders, prescribes, diagnoses, books appointments, or changes patient state. `clinical_action_executed` is always `0`/`false`.
> - Clinical proposal decisions remain separate: `POST /api/proposals/<proposal_uid>/decision` with clinician/admin RBAC and human sign-off.
> - Nothing here is regulatory clearance (FDA/EU MDR/ABDM/HSA/TGA/NMPA), independent accreditation, certification, or legal advice. See [`EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md`](EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md) for the owner/artefact/blocker register of external human work. "Prof. Aurel K. Qian" / SenseCare is referenced as a public *method* inspiration only — no endorsement, partnership, or proprietary code is claimed.

---

## 1. Shipped capabilities mapped to gaps

| Gap | In-product software MVP | Remaining external human/institutional requirement |
|---|---|---|
| **G-01** Committee workflow | `governance_committees`, versioned `governance_charters` (draft → admin-ratified with `ratification_basis` + `attestation`; prior ratified charter becomes `superseded`), `governance_members` (username, role, qualification, `is_independent` + `independence_attestation`, active/ended; **self-appointment refused** with `403`), `governance_meetings` (scheduled → open → closed, reopen supported; minutes `not_recorded` → `draft` → `approved` immutable with attestation), `governance_agenda_items` (link `proposal_uid` or `intended_use_revision_uid`, `topic_kind`), `governance_positions` (member's **own** position only: `support`, `oppose`, `abstain`, `right_to_refuse` with statement), `governance_decisions` (chair/co-chair member only; requires ratified charter, open meeting, quorum of non-recused active members' latest positions, attested independent member present if charter requires it, `minority_views` mandatory whenever `oppose` or `right_to_refuse` exists, `views_heard_confirmed`, `coi_review_confirmed` + note, `attestation`), `governance_reconsideration_requests` (reason + new evidence basis, requester cannot self-review, `accepted_for_reconsideration` consumed once; new decision row links `reconsideration_of` and sets `superseded_by` on the original **without** altering original rationale/votes/text). | Hospital must formally appoint a chair, members and independent reviewers; adopt and ratify a local charter under hospital authority; run real meetings; maintain minutes retention and legal recognition. |
| **G-02** Independent-review evidence | `governance_independent_reviews` linked to `decision_uid`: reviewer username (always the authenticated caller, spoofing rejected), account role, committee `member_role`, qualification, review date, cited basis, review rationale, `review_outcome` (`concurs`, `concurs_with_conditions`, `non_concurrence_override`, `abstained`), `override_rationale` (mandatory unless `concurs`), attestation, PHI-free `conflict_context_summary` and `reviewer_conflict_review_required` flag. Export per decision as **JSON** or **CSV** and bulk JSON/CSV export. `independent_review` is derived honestly: true only if ≥1 attested review exists and every reviewer's username differs from the decision-maker, recorder, agenda-item author, intended-use revision author and linked proposal `decided_by`. | Independent reviewers must be genuinely independent humans appointed by the hospital, with real review authority and organizational separation from proposers. |
| **G-03** Intended-use register versioning | Static baseline (`khai_hospital/intended_use.py`, `GET /api/governance/intended-use`, version `2026-12-23.v1`) remains unchanged and `draft_for_clinical_governance_review`. New `intended_use_revisions` table: `POST /api/governance/intended-use/revisions` creates a `draft` revision (`function_id`, `version_label`, `name`, `intended_use`, `not_intended_for`, `human_oversight`, `supersedes_version`). Link it to an agenda item (`topic_kind: "intended_use"`), then record a human committee decision: `approved` sets `status = 'ratified'` with `ratified_decision_uid`, `ratified_by`, `ratified_at`, marks prior ratified revision for that function `superseded`; `rejected` marks `rejected`. `GET /api/governance/intended-use/revisions` returns `base_register` (unchanged), `revisions` (full history) and `effective_local_view` (latest locally ratified revision per function with `origin: "local_committee_ratified_revision"`, else `origin: "static_baseline_draft"`). | Local clinical governance and regulatory affairs must review whether local ratified intended use changes regulatory classification or requires notification/clearance in the target jurisdiction. |
| **G-05** COI and stakeholder engagement links to agenda items | `governance_agenda_coi_links` explicitly attaches an agenda item to an existing `conflict_disclosures.disclosure_id` (`link_kind: "disclosure"`) **or** `mr_engagements.engagement_id` (`link_kind: "engagement"`), with ownership check (`subject_username` must own the disclosure / be the clinician on the engagement and be an active member of that committee). Each link starts `under_review` with attestation. `POST /api/governance/committee/coi-links/<link_uid>/recusal` records human decision `recused` or `no_recusal_required` (rationale + attestation required; allowed by the linked member for self-recusal or admin/coordinator). `GET /api/governance/committee/agenda-items/<uid>/conflicts` (admin/coordinator) returns links plus auto-surfaced PHI-free conflict summaries (`compute_decision_conflict_context` counts/types/statuses, no free-text subject fields) for every active member. | Recusal and conflict-of-interest determinations are human/legal judgments. The software enforces consistency with what a human recorded; it never decides whether a conflict legally exists. |

---

## 2. RBAC and access model

| Action | Allowed roles | Additional rule |
|---|---|---|
| Read summary, list/detail committees, agenda items, intended-use revisions, evidence JSON/CSV exports | Any active staff user (`require_roles()` JWT auth) | Staff-only; not exposed on patient portal, sales, CRM, tender or board endpoints |
| Read agenda COI conflict context (`.../conflicts`) | `admin`, `coordinator` | |
| Create committee, draft charter, appoint/end member, create/open/close meeting, save/approve minutes, create agenda item, create COI link, draft intended-use revision, review reconsideration request | `admin`, `coordinator` | Reviewer of reconsideration cannot be its requester |
| Ratify charter | `admin` | `ratification_basis` + `attestation` required |
| Record own position (`support`/`oppose`/`abstain`/`right_to_refuse`) | Any active staff user | Must be an active committee member, **not** recused on item; meeting must be `open`; cannot supply another `username` |
| Record recusal decision | Linked member (self-recusal) or `admin`/`coordinator` | Rationale + attestation |
| Record committee decision | `admin`/`coordinator` route access **and** active `chair` or `co_chair` member of that committee | `decided_by` (if supplied) must equal authenticated caller; full quorum + COI + dissent rules |
| Record independent review | Any active staff user | Must be active member with `is_independent` and `independence_attested`, not in excluded author/decider set, not recused, no `under_review` COI link on item |
| Request reconsideration | Any active staff user | Decision must be active (not superseded), no open request already; `attestation` required |

Global guard precedence is unchanged and applies automatically to every POST route:
1. `SHADOW_MODE=1` → `403 shadow_mode_read_only` (committee endpoints are **not** allowlisted).
2. Active N-08 continuity outage → `503 continuity_outage_active` (committee endpoints are **not** allowlisted).
3. Unresolved paper markers → `409 pending_reconciliation` (same existing hook).

---

## 3. PHI-free design and export rules

1. **Explicit column allowlists:** committee functions never read `agent_proposals.code`, `evidence_json`, or `rationale` into committee records. Linking a `proposal_uid` checks existence by `proposal_uid` only (`SELECT proposal_uid FROM agent_proposals WHERE proposal_uid = ?`), and independence checks read `decided_by` only. No patient table or medication order table is ever read or written by decision/position/review functions (only `SELECT code FROM patients` inside the local PHI-screening guard).
2. **Text screening (`_phi_guard`):** every free-text field (charter text, purpose, rationale, basis, qualification, title, summary, minutes, position statement, minority views, COI note, intended-use text, review text) is rejected with `400 phi_not_allowed` if it contains an identifier token (`SGP`/`CHN`/`AUS`/`IND`/`MRN`/`UHID` + digits) or any local `patients.code` value (case-insensitive).
3. **PHI-free COI summaries:** auto-surfaced COI context exports contain only counts, disclosure/engagement IDs, relationship types, engagement statuses and recusal status — never free-text engagement `subject` or disclosure `description`.
4. **Audit log detail:** append-only hash-chained `audit_log` entries for committee actions carry only IDs, enum states, counts, `clinical_action_executed: 0`, and SHA-256 digests of free-text rationale/basis/statements (`*_sha256`) — no member names, no free-text rationale, no patient identifiers.
5. **Fail-closed export check:** every JSON evidence export re-serializes and scans the complete payload against local patient codes before returning (`500 export_phi_guard` if any match, never silently redacting).
6. **CSV LF endings:** CSV writers use `lineterminator="\n"`.

---

## 4. API reference

Base paths (all JSON over HTTPS; JWT Bearer required):

- `GET/POST /api/governance/committee`
- `GET /api/governance/committee/summary`
- `GET /api/governance/committees/<committee_uid>`
- `POST /api/governance/committees/<committee_uid>/charters`
- `POST /api/governance/committee/charters/<charter_uid>/ratify`
- `POST /api/governance/committees/<committee_uid>/members`
- `POST /api/governance/committee/members/<member_uid>/end`
- `POST /api/governance/committees/<committee_uid>/meetings`
- `POST /api/governance/committee/meetings/<meeting_uid>/open`
- `POST /api/governance/committee/meetings/<meeting_uid>/close`
- `POST /api/governance/committee/meetings/<meeting_uid>/minutes` (`{"minutes_text": "...", "approve": true, "attestation": true}`)
- `POST /api/governance/committees/<committee_uid>/agenda-items`
- `GET /api/governance/committee/agenda-items/<agenda_item_uid>` (positions, COI links, all decisions incl. superseded, independent reviews)
- `POST /api/governance/committee/agenda-items/<agenda_item_uid>/positions`
- `POST /api/governance/committee/agenda-items/<agenda_item_uid>/coi-links`
- `GET /api/governance/committee/agenda-items/<agenda_item_uid>/conflicts`
- `POST /api/governance/committee/coi-links/<link_uid>/recusal`
- `POST /api/governance/committee/agenda-items/<agenda_item_uid>/decisions`
- `POST /api/governance/committee/decisions/<decision_uid>/independent-review`
- `GET /api/governance/committee/decisions/<decision_uid>/evidence` (JSON)
- `GET /api/governance/committee/decisions/<decision_uid>/evidence.csv` (per-decision CSV)
- `GET /api/governance/committee/evidence-export` and `.csv` (bulk, optional `?committee_uid=...&limit=...`)
- `POST /api/governance/committee/decisions/<decision_uid>/reconsideration-requests`
- `POST /api/governance/committee/reconsideration-requests/<request_uid>/review`
- `GET/POST /api/governance/intended-use/revisions`
- `GET /api/governance/intended-use` (unchanged static baseline)

### CLI

```
python -m khai_hospital.cli committee-evidence --format json [--output report.json] [--committee-uid <uid>]
python -m khai_hospital.cli committee-evidence --format csv  [--output report.csv]  [--committee-uid <uid>]
```

`--format json` emits `{"summary": ..., "evidence": ...}` (`phi_free: true`, honest default `not_constituted`). `--format csv` emits the decision/independent-review evidence table with LF-only line endings. Both are checked for forbidden PHI strings in CI (`tools/ci_check_reports.py`).

---

## 5. End-to-end human governance sequence (happy path)

1. `coord.lin` (`admin` or `coordinator`) creates committee → `drafts charter` → `admin` ratifies charter with `attestation: true`.
2. Different humans record appointments (`appointed_by != username`): e.g. `admin` appoints `coord.lin` as `chair`, `dr.chen` and `pharm.tan` as `members`, and an attested independent member (e.g. `rad.kumar` or another user) with `is_independent: true, independence_attestation: true`. No one appoints themselves.
3. Coordinator creates meeting, links draft intended-use revision (or existing `proposal_uid` for governance review), opens meeting.
4. Active members each record their **own** position; any `oppose`/`right_to_refuse` statement is preserved verbatim in `positions`.
5. Coordinator links relevant COI disclosures/engagements to the agenda item; linked members record recusal decisions (`recused` or `no_recusal_required`).
6. Chair records committee decision with `minority_views` (if any dissent/refusal), `views_heard_confirmed: true`, `coi_review_confirmed: true` + note, `attestation: true`. Linked draft intended-use revision becomes `ratified` (or `rejected`).
7. An attested independent member (not decider/recorder/author/linked proposal decider, not recused) records independent review; coordinator/admin closes meeting and saves + approves minutes (immutable once approved).
8. Anyone may request reconsideration with new evidence; a **different** manager reviews and accepts; chair records a new linked decision with `reconsideration_of` — original decision text and votes remain intact with `superseded_by` pointing forward.
9. Export evidence (`.../decisions/<uid>/evidence` JSON/CSV or `committee-evidence` CLI) for internal audit — still not external regulatory clearance or accreditation.
