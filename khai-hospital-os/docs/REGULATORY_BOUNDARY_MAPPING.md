# G-04 — Regulatory boundary mapping (working draft for local legal/clinical review)

**Status:** draft engineering/regulatory *mapping*, **not** legal advice, regulatory clearance, certification, or a submission to any authority. The deploying hospital/clinic and its named regulatory counsel must ratify or reject every line.

> **Honest attribution:** this mapping references only the *publicly documented engagement method* of Prof. Aurel K. Qian (钱琨) as an institutional-governance lens; no endorsement, partnership, or proprietary code is claimed.

## 1. FDA clinical decision support (CDS) guidance — four criteria
The current FDA CDS guidance (final guidance, Sept 2022, updated Jan 2026) generally treats non-device CDS as meeting four criteria. KHAI's product boundary is *designed* around these criteria; design intent is not a regulatory determination.

| Criterion | KHAI design position | Inspectable product evidence | Open items before any claim |
|---|---|---|---|
| 1. Not intended to diagnose, cure, mitigate, treat, or prevent disease | Agent output is a **proposal** requiring named human sign-off; intended-use register lists `not_intended_for` per function. | `khai_hospital/intended_use.py`, `GET /api/governance/intended-use`, `docs/CLINICAL_GOVERNANCE_AND_INTENDED_USE.md` | Local ratification of intended-use wording by hospital counsel/clinical governance. |
| 2. Does not perform or display a device-automated diagnosis | No autonomous diagnosis, prescription, dispense, refill, booking, or image interpretation by KHAI. Toolkit calculators/playbooks are reference tools with documented inputs and no automated order execution. | `khai_hospital/agents.py`, `khai_hospital/patient_portal.py`, `clinical_toolkit.py` | Confirm no integrated third-party module introduces automated classification. |
| 3. HCP can independently review the basis, not rely primarily on the output | Rationale, basis, evidence list, confidence note, reviewer qualification, override reason, and `409 already_decided` guard. | `GET /api/governance/oversight-evidence`, `POST /api/proposals/<uid>/decision`, `docs/CLINICAL_GOVERNANCE_AND_INTENDED_USE.md` | Usability/human-factors study with actual clinicians; display clarity sign-off. |
| 4. HCP can choose to override or reject without penalty | `accepted`/`edited`/`rejected` with mandatory rationale; k-anonymised aggregate override telemetry explicitly not used for individual ranking or discipline. | `GET /api/governance/human-factors`, `docs/CONTROL_EVIDENCE_MAP.md` (C-02) | Written hospital policy prohibiting punitive use of override metrics. |

## 2. EU MDR Rule 11 boundary memo (draft)
Under EU MDR Annex VIII Rule 11, software intended to provide information used to take decisions with diagnosis or therapeutic purposes is generally Class IIa, unless it may cause death/irreversible deterioration (Class III) or serious deterioration/surgical intervention (Class IIb); software for administrative support or general wellness is outside the MDR.

- **KHAI's intended boundary:** administrative/clinical-operations coordination layer wrapping existing HIS/EMR/LIS/PACS, with decision-support *proposals* that a licensed human reviews and signs. This is a **design argument for remaining outside the device scope**, not a notified-body opinion.
- **Why it is not evidence of classification:** actual classification depends on the concrete claims, intended purpose, and clinical workflow in each deployment. Attaching KHAI to an automated dose/order path, or marketing it as diagnosing or prioritising individual patients for treatment, would change the analysis.
- **Controls supporting the boundary:** versioned intended use (`G-03`), human sign-off/override capture (`G-02`), observe-only shadow evaluation (`N-05`), strict patient-explicit appointment confirmation, and explicit prohibition on autonomous clinical actions.
- **Open items:** qualified EU regulatory consultant memo, claim review of all sales collateral, and per-deployment intended-purpose statement.

## 3. WHO / institutional oversight mapping
WHO guidance on AI in health and hospital governance emphasises human accountability, transparency, data protection, risk management, and lifecycle monitoring. KHAI's in-app mapping:

| Oversight expectation | In-app artefact | Still required (organisational) |
|---|---|---|
| Named accountable owner and independent review | Reviewer qualification + rationale + basis recorded per decision; `/api/governance/oversight-evidence` | Appoint a clinical governance chair, committee charter, minutes, recorded dissent (`G-01`, skill `S-03`). |
| Transparent intended use and claims | `GET /api/governance/intended-use` | Local ratification and promotional-claim review. |
| Data minimisation and privacy | Consent/entitlement, minimum-necessary exports, PHI-free rollup/shadow/sales telemetry | Signed DPIA, BAA/DPA, jurisdictional packs (`G-18`, `G-26`). |
| Prospective evidence before autonomy | Observe-only shadow mode with 30–60 day acceptance/override data (`N-05`) | Real local pilot data, override review, and explicit human governance decision before any expanded scope. |
| Security & lifecycle accountability | Strict CSP, audit hash chain, disclosure policy, CRA Art. 14 baseline, SBOM CLI (`G-18`, `N-02`) | Independent VAPT/SOC 2/ISO 27001 and named security owner (`S-04`). |

## 4. Statements that must never appear in buyer material
- "FDA-cleared", "CE-marked / MDR Class IIa certified", "WHO-endorsed", "HIMSS-endorsed", or "Prof. Qian / SenseCare endorses KHAI".
- "Autonomous prescription/refill/dispensing/booking" or "AI reads imaging".
- "Guaranteed clinical outcomes", "zero risk", or "HIPAA/PDPA/PIPL compliant" as a blanket claim without a signed, jurisdiction-specific assessment.

**Rule of truth:** `/api/admin/readiness` `evidence_gaps` (`third_party_assurance`, `terminology_conformance`, `sso_scim`, `ha_dr`) remain `not_yet_evidenced` until genuine external evidence is recorded.
