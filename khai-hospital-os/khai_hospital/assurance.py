"""G-19: Control-to-evidence map for procurement questionnaires (honest, inspectable).

Every entry points to an artefact a buyer can inspect in this repository or a
running instance. Passing configuration checks is *not* independent assurance;
no certification, endorsement, or regulatory clearance is claimed here.
"""

from __future__ import annotations

from typing import Any

from .db import now_iso

CONTROL_CATALOGUE: tuple[dict[str, Any], ...] = (
    {
        "id": "C-01",
        "domain": "Clinical governance",
        "control": "Versioned intended-use boundary and non-autonomous decision support",
        "implementation": "khai_hospital/intended_use.py",
        "evidence": [
            "GET /api/governance/intended-use",
            "docs/CLINICAL_GOVERNANCE_AND_INTENDED_USE.md",
        ],
        "status": "implemented_in_app",
        "limitations": "Draft for local clinical governance ratification; not FDA/EU MDR clearance.",
    },
    {
        "id": "C-02",
        "domain": "Clinical governance",
        "control": "Human review/sign-off with rationale, basis, qualification, and override data",
        "implementation": "khai_hospital/governance.py",
        "evidence": [
            "POST /api/proposals/<uid>/decision (409 already_decided)",
            "GET /api/governance/oversight-evidence",
            "GET /api/governance/human-factors (k-anonymised, PHI-free)",
            "GET /api/audit/verify",
        ],
        "status": "implemented_in_app",
        "limitations": "In-product review evidence only; no independent committee chair or external audit.",
    },
    {
        "id": "C-03",
        "domain": "Patient safety",
        "control": "Patient-explicit appointment slot confirmation; no agent booking",
        "implementation": "khai_hospital/patient_portal.py, static/portal.js",
        "evidence": [
            "GET /api/portal/appointments/suggestions",
            "POST /api/portal/appointments/confirm (role == patient)",
            "tests/test_ui_e2e.py",
        ],
        "status": "implemented_in_app",
        "limitations": "Capacity is local-only (not a live hospital EMR calendar); no silent slot substitution.",
    },
    {
        "id": "C-03b",
        "domain": "Clinical governance",
        "control": "Human-only committee workflow records (charter/membership/agenda/minutes/positions/COI-recusal/independent-review/decision/reconsideration) with PHI-free exports; never executes clinical actions",
        "implementation": "khai_hospital/committee.py, khai_hospital/db.py (0021_governance_committee)",
        "evidence": [
            "GET /api/governance/committee/summary",
            "GET /api/governance/intended-use/revisions",
            "GET /api/governance/committee/evidence-export",
            "python -m khai_hospital.cli committee-evidence --format json",
            "docs/GOVERNANCE_COMMITTEE_MVP.md",
            "docs/EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md",
        ],
        "status": "implemented_in_app",
        "limitations": "Software workflow only; ships not_constituted with zero committees/members/decisions. No hospital-appointed committee/chair, no independent accreditation, no regulatory clearance, and no real shadow/pilot data evidenced in repo.",
    },
    {
        "id": "C-04",
        "domain": "Access control",
        "control": "Role-based access, minimum-necessary consent/entitlement, scoped portal tokens",
        "implementation": "khai_hospital/security.py, khai_hospital/patient_portal.py",
        "evidence": [
            "GET /api/admin/readiness (security_controls)",
            "tests/test_hospital_os.py (RBAC and consent tests)",
        ],
        "status": "implemented_in_app",
        "limitations": "Local scrypt passwords (legacy PBKDF2 upgrade path) and scope-bound self-issued JWT; no MFA or external IdP federation (see C-12).",
    },
    {
        "id": "C-05",
        "domain": "Auditability",
        "control": "Append-only SHA-256 hash-chained audit log with SQLite UPDATE/DELETE triggers",
        "implementation": "khai_hospital/security.py (append_audit, verify_audit_chain), khai_hospital/db.py (0022_append_only_audit_triggers)",
        "evidence": [
            "GET /api/audit",
            "GET /api/audit/verify",
            "GET /api/admin/readiness (readiness_checks: audit_chain, audit_append_only_triggers)",
        ],
        "status": "implemented_in_app",
        "check_ids": ["audit_chain", "audit_append_only_triggers"],
        "limitations": "Local appliance log; no WORM storage or independent log escrow.",
    },
    {
        "id": "C-06",
        "domain": "Cryptography",
        "control": "Fernet field encryption; environment/vault-sourced production secrets",
        "implementation": "khai_hospital/config.py, khai_hospital/db.py",
        "evidence": [
            "GET /api/admin/readiness (readiness_checks: secrets_source, webhook_secret)",
            ".env.example",
        ],
        "status": "config_dependent",
        "check_ids": ["secrets_source", "webhook_secret"],
        "limitations": "No HSM/KMS envelope encryption or per-tenant keys.",
    },
    {
        "id": "C-07",
        "domain": "Browser security",
        "control": "Strict self-only CSP, no inline scripts/styles, no external browser fetches",
        "implementation": "khai_hospital/app.py (CSP headers), khai_hospital/static/*",
        "evidence": [
            "GET / (Content-Security-Policy header)",
            "tests/test_ui_e2e.py (zero console errors, no external requests)",
        ],
        "status": "implemented_in_app",
        "limitations": "Browser controls only; does not substitute for server-side assurance.",
    },
    {
        "id": "C-08",
        "domain": "Transport & abuse controls",
        "control": "HSTS behind trusted TLS, explicit CORS allowlist, rate limiting",
        "implementation": "khai_hospital/config.py, khai_hospital/app.py",
        "evidence": [
            "GET /api/admin/readiness (readiness_checks: https_hsts, cors_locked, rate_limit)",
            "PRODUCTION_CHECKLIST.md",
        ],
        "status": "config_dependent",
        "check_ids": ["https_hsts", "cors_locked", "rate_limit", "rate_limit_storage_shared"],
        "limitations": "TLS termination, DNS and certificates are operator-provisioned.",
    },
    {
        "id": "C-09",
        "domain": "Continuity",
        "control": "Backup, integrity-checked staged restore, operator-declared RPO/RTO and drill report",
        "implementation": "khai_hospital/cli.py, khai_hospital/dr_readiness.py",
        "evidence": [
            "python -m khai_hospital.cli drill-restore / dr-readiness",
            "GET /api/admin/readiness (dr_readiness)",
            "docs/DR_DRILL_EVIDENCE.md",
        ],
        "status": "config_dependent",
        "check_ids": ["dr_targets_configured", "dr_restore_drill_recorded", "dr_rpo_met", "dr_rto_met"],
        "limitations": "No HA/failover, replication, PITR, or load-tested RTO; ha_dr stays not_yet_evidenced until a real operator drill report exists.",
    },
    {
        "id": "C-10",
        "domain": "Multi-site tenancy",
        "control": "Org/chain/site/ward hierarchy, fail-closed site scopes, PHI-free chain rollup",
        "implementation": "khai_hospital/tenancy.py, khai_hospital/security.py",
        "evidence": [
            "GET /api/admin/tenancy/hierarchy, /rollup, /evidence",
            "GET /api/admin/readiness (tenancy, evidence_gaps: site_tenancy)",
            "docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md",
        ],
        "status": "implemented_in_app",
        "limitations": "One SQLite appliance with in-app row-level scoping; not cryptographic tenant isolation or per-tenant keys.",
    },
    {
        "id": "C-11",
        "domain": "Safe evaluation",
        "control": "Observe-only shadow mode with read-only source DB and zero clinical actions",
        "implementation": "khai_hospital/shadow.py, khai_hospital/app.py",
        "evidence": [
            "GET /api/shadow/status, /api/shadow/audit/verify",
            "GET /api/admin/readiness (shadow_mode)",
            "docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md",
        ],
        "status": "implemented_in_app",
        "limitations": "Evaluation sandbox only; 30-60 day local acceptance/override data still required.",
    },
    {
        "id": "C-12",
        "domain": "Enterprise identity",
        "control": "OIDC/SAML SSO, MFA, SCIM 2.0, JIT provisioning and live IdP test",
        "implementation": "khai_hospital/identity.py (IGA hooks only), docs/ENTERPRISE_IDENTITY_AND_SERVICE_IDENTITIES.md",
        "evidence": [
            "GET /api/admin/identity/evidence",
            "GET /api/admin/readiness (enterprise_identity, evidence_gaps: sso_scim)",
        ],
        "status": "not_yet_evidenced",
        "limitations": "Provisioning hooks and scoped service identities are in-app; no live federation/MFA/SCIM protocol implementation.",
    },
    {
        "id": "C-13",
        "domain": "Independent assurance",
        "control": "VAPT, SOC 2 Type II / ISO 27001, signed DPIA, executed BAA/DPA",
        "implementation": "SECURITY.md, incident/CRA Art. 14 runbook (baseline only)",
        "evidence": [
            "GET /api/admin/readiness (evidence_gaps: third_party_assurance)",
            "SECURITY.md",
        ],
        "status": "not_yet_evidenced",
        "limitations": "No independent audit report, penetration test, or certificate is held in this repo.",
    },
    {
        "id": "C-14",
        "domain": "Standards & terminology",
        "control": "LOINC/UCUM/SNOMED/ICD terminology server, US Core/SMART conformance, CapabilityStatement",
        "implementation": "interoperability.py, abdm.py (message/fixture support only)",
        "evidence": [
            "GET /api/admin/readiness (evidence_gaps: terminology_conformance)",
            "docs/INTEROPERABILITY_CONFORMANCE_MATRIX.md (draft)",
        ],
        "status": "not_yet_evidenced",
        "limitations": "No terminology server binding, US Core/SMART test, or published CapabilityStatement; see draft matrix for honest gaps.",
    },
    {
        "id": "C-15",
        "domain": "Vulnerability handling",
        "control": "Coordinated disclosure contact, security.txt Canonical/Policy, CRA Art. 14 runbook",
        "implementation": "SECURITY.md, /.well-known/security.txt, docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md",
        "evidence": [
            "GET /.well-known/security.txt",
            "GET /api/admin/readiness (readiness_checks: security_contact, security_public_base_url)",
        ],
        "status": "config_dependent",
        "check_ids": ["security_contact", "security_public_base_url"],
        "limitations": "Operational duty; not an independent CRA conformity assessment.",
    },
)


def compute_control_evidence_map(
    checks: list[dict[str, Any]], evidence_gaps: list[dict[str, Any]]
) -> dict[str, Any]:
    """Resolve current control statuses against live readiness checks and gaps."""
    by_check = {c["id"]: bool(c["ok"]) for c in checks}
    by_gap = {g["id"]: g for g in evidence_gaps}
    gap_for_control = {
        "C-09": "ha_dr",
        "C-10": "site_tenancy",
        "C-11": None,
        "C-12": "sso_scim",
        "C-13": "third_party_assurance",
        "C-14": "terminology_conformance",
    }
    controls: list[dict[str, Any]] = []
    for item in CONTROL_CATALOGUE:
        row = dict(item)
        if row["status"] == "config_dependent":
            check_ids = row.get("check_ids") or []
            row["checks_passed"] = sum(1 for cid in check_ids if by_check.get(cid))
            row["checks_total"] = len(check_ids)
            row["status"] = "implemented_config_verified" if all(by_check.get(cid) for cid in check_ids) else "config_required"
        gap_id = gap_for_control.get(row["id"])
        if gap_id and gap_id in by_gap:
            row["related_evidence_gap"] = {
                "id": gap_id,
                "status": by_gap[gap_id]["status"],
            }
        controls.append(row)
    counts: dict[str, int] = {}
    for row in controls:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "generated_at": now_iso(),
        "control_count": len(controls),
        "status_counts": counts,
        "controls": controls,
        "notice": (
            "Inspectable control-to-evidence map for buyer questionnaires. "
            "'implemented_in_app' and 'implemented_config_verified' describe product/configuration "
            "controls only; passing configuration checks is not independent assurance. "
            "'not_yet_evidenced' items require external work or independent assessment. "
            "Nothing here is certification, regulatory clearance, or endorsement."
        ),
    }
