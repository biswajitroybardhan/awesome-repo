"""G-21 — RFP/RFI requirement→evidence matrix and honest questionnaire answers.

This module converts *inspectable, in-repo controls* and the authoritative
``/api/admin/readiness`` output into a PHI-free tender response matrix. It
never promotes an external evidence gap: an unmet item is reported as
``external_not_yet_evidenced`` or ``not_built`` with an explicit claim limit.

No pricing, SLA credit schedule, BOQ, or legal commitment is generated here;
those are buyer/owner-supplied commercial inputs (see
``docs/RFP_RFI_RESPONSE_LIBRARY.md``).
"""

from __future__ import annotations

import csv
import io
import sqlite3
from typing import Any

from .counsel_review import get_counsel_review
from .db import get_schema_status
from .fingerprints import build_fingerprint
from .sales import compute_buyer_readiness

PROCUREMENT_NOTICE = (
    "Internal RFP/RFI drafting aid derived from live in-product controls and "
    "/api/admin/readiness. Not a completed tender submission, certification, "
    "independent assurance, legal advice, or commercial offer. Named owner and "
    "buyer/legal sign-off are required before use in any procurement."
)

# id, category, requirement, inspectable sources, readiness check id (optional),
# gap id (optional), default honest buyer answer, claim limit
REQUIREMENT_MATRIX: list[dict[str, Any]] = [
    {
        "id": "RFI-01",
        "category": "Clinical safety",
        "requirement": "No autonomous prescribing, dispensing, refill approval, diagnosis, or booking; all high-risk outputs require named human review.",
        "sources": ["agents.py", "docs/CLINICAL_GOVERNANCE_AND_INTENDED_USE.md", "tools/poc_harness.py"],
        "check_id": None,
        "gap_id": None,
        "answer": "Implemented: agent sweeps create pending human-review proposals only; medication orders use draft/sign-off; appointment slots require explicit patient confirmation.",
        "claim_limit": "Software control evidence on a synthetic/appliance baseline; not a clinical safety certification or outcome guarantee.",
    },
    {
        "id": "RFI-02",
        "category": "Clinical safety",
        "requirement": "Versioned intended-use register and human decision rationale/basis/override capture with tamper-evident audit.",
        "sources": ["GET /api/governance/intended-use", "GET /api/governance/oversight-evidence", "khai_hospital/committee.py", "docs/GOVERNANCE_COMMITTEE_MVP.md", "docs/REGULATORY_BOUNDARY_MAPPING.md"],
        "check_id": "audit_chain",
        "gap_id": None,
        "answer": "Implemented: versioned intended-use baseline plus draft-to-committee-ratified intended-use revisions, written rationale/basis required on decisions, local governance committee workflow records (charter, membership, agenda, minutes, viewpoints/right-to-refuse, decision register, reconsideration, independent review, COI/recusal links), and SHA-256 hash-chained append-only audit.",
        "claim_limit": "Local human governance software records only; ships with zero pre-constituted committees (default not_constituted) and never executes clinical actions. Not a hospital-appointed committee, accreditation, FDA clearance, EU MDR conformity, or regulatory approval.",
    },
    {
        "id": "RFI-03",
        "category": "Clinical safety",
        "requirement": "Observe-only shadow deployment with zero clinical actions and acceptance/override evidence before enabling human-signed actions.",
        "sources": ["khai_hospital/shadow.py", "/api/shadow/*", "docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md"],
        "check_id": None,
        "gap_id": None,
        "answer": "Implemented: read-only source DB (mode=ro + query_only), SHA-256 before/after each sweep, isolated hash-chained proposal queue, 403 write guard.",
        "claim_limit": "30–60 days of real site acceptance/override data and named clinical governance sign-off remain external.",
    },
    {
        "id": "RFI-04",
        "category": "Privacy & data protection",
        "requirement": "No PHI in sales/CRM/board exports; no PHI resale, advertising, or third-party image transfer; field encryption and consent scopes.",
        "sources": ["sales.py", "finance.py", "institutional_crm.py", "GET /api/admin/control-evidence-map"],
        "check_id": "audit_chain",
        "gap_id": None,
        "answer": "Implemented: business-contact-only lead capture, PHI-free board/pilot/CRM exports, Fernet field encryption, per-caregiver consent scopes, local-only image handling.",
        "claim_limit": "Control evidence only; signed DPIA, BAA/DPA, and jurisdiction-specific legal review remain external.",
    },
    {
        "id": "RFI-05",
        "category": "Browser & API security",
        "requirement": "Strict self-only CSP, no inline scripts/styles, self-only connect-src, deny-by-default CORS, rate limiting, RBAC.",
        "sources": ["app.py", "security.py", "tools/poc_harness.py", "tests/test_ui_e2e.py"],
        "check_id": "cors_locked",
        "gap_id": None,
        "answer": "Implemented and tested: style-src 'self', connect-src 'self', no external browser fetches or inline scripts/styles; RBAC deny-by-default and Flask-Limiter.",
        "claim_limit": "Configuration/test evidence; not a penetration-test result.",
    },
    {
        "id": "RFI-06",
        "category": "Interoperability",
        "requirement": "HL7 v2 MLLP + GB18030 ACK, FHIR R4, DICOMweb, versioned schema migrations, synthetic conformance fixtures.",
        "sources": ["interoperability.py", "conformance/fixtures/", "tools/validate_conformance_fixtures.py", "GET /fhir/metadata"],
        "check_id": None,
        "gap_id": "terminology_conformance",
        "answer": "Implemented brownfield adapters, 21 versioned migrations, synthetic PHI-free fixtures (4/4 structural checks) and an honestly labelled draft CapabilityStatement.",
        "claim_limit": "Not US Core STU 6.1 / SMART / ABDM / DICOMweb certification; no external terminology server or validator reports.",
    },
    {
        "id": "RFI-07",
        "category": "Identity & access",
        "requirement": "Enterprise SSO/SAML/OIDC, MFA enforcement, SCIM 2.0 provisioning, group→role mapping, token revocation, IGA audit export.",
        "sources": ["GET /api/admin/identity/evidence", "docs/ENTERPRISE_IDENTITY_AND_SERVICE_IDENTITIES.md"],
        "check_id": None,
        "gap_id": "sso_scim",
        "answer": "Partial: local scrypt (legacy PBKDF2 upgrade) + scope-bound self-issued JWT, IGA lifecycle hooks, group→role mapping, JWT session revocation and scoped service identities; live SSO/MFA/SCIM not implemented.",
        "claim_limit": "sso_scim remains not_yet_evidenced; planning flags do not enable federation.",
    },
    {
        "id": "RFI-08",
        "category": "Multi-site tenancy",
        "requirement": "Org→chain→site→ward hierarchy, site scoping, PHI-free chain KPI rollup.",
        "sources": ["tenancy.py", "GET /api/admin/tenancy/rollup", "docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md"],
        "check_id": None,
        "gap_id": "site_tenancy",
        "answer": "Implemented in-app hierarchy, explicit user/service site scopes, X-Site-Code fail-closed scoping and PHI-free aggregate rollup.",
        "claim_limit": "Single SQLite appliance: not cryptographic tenant isolation, per-tenant keys, physical separation, or independent assurance.",
    },
    {
        "id": "RFI-09",
        "category": "Assurance & compliance",
        "requirement": "Independent VAPT, SOC 2 Type II / ISO 27001, signed DPIA, executed BAA/DPA, SBOM, subprocessor register, CRA Art. 14 runbook.",
        "sources": ["GET /api/admin/control-evidence-map", "SECURITY.md", "/.well-known/security.txt", "python -m khai_hospital.cli sbom"],
        "check_id": "security_contact",
        "gap_id": "third_party_assurance",
        "answer": "Partial: 15-control evidence map, security disclosure policy/security.txt, CRA Art. 14 runbook/template, and Python-deps CycloneDX SBOM; no independent audit report or certificate held.",
        "claim_limit": "third_party_assurance remains not_yet_evidenced; config checks and self-assessments are not independent assurance.",
    },
    {
        "id": "RFI-10",
        "category": "Resilience",
        "requirement": "Declared RPO/RTO, verified backup/restore drill, outage/continuity workflow with human reconciliation.",
        "sources": ["python -m khai_hospital.cli backup-db|drill-restore|dr-readiness", "khai_hospital/continuity.py", "docs/DR_DRILL_EVIDENCE.md"],
        "check_id": None,
        "gap_id": "ha_dr",
        "answer": "Partial: WAL-safe backup, staged integrity-checked restore drill + readiness checks, and PHI-free paper-fallback markers with mandatory human reconciliation; no failover or auto-replay.",
        "claim_limit": "ha_dr becomes evidenced only after the operator declares targets and records a passing drill; still not HA/failover/replication or end-to-end RTO.",
    },
    {
        "id": "RFI-11",
        "category": "Accessibility",
        "requirement": "WCAG 2.1 AA / EN 301 549 / NHS DTAC usability and accessibility conformance evidence (ACR/VPAT).",
        "sources": ["docs/ACCESSIBILITY_SELF_ASSESSMENT.md", "docs/ACR_VPAT_DRAFT.md", "docs/AU_AND_NHS_PROCUREMENT_ALIGNMENT.md", "/api/admin/accessibility/acr-draft", "tests/test_ui_e2e.py"],
        "check_id": None,
        "gap_id": "accessibility_conformance",
        "partial_status": "partial_documented_not_certified",
        "answer": "Partial: keyboard-only Playwright assertions and honest draft self-assessment; no ACR/VPAT or assistive-tech user testing yet.",
        "claim_limit": "Do not claim WCAG/EN 301 549/DTAC conformance or certification.",
    },
    {
        "id": "RFI-12",
        "category": "Workforce readiness",
        "requirement": "Role-based curricula, competency assessment, training records/certificates, refresher tracking.",
        "sources": ["khai_hospital/onboarding.py", "/api/admin/training/*", "docs/ONBOARDING_AND_TRAINING_RECORDS.md"],
        "check_id": None,
        "gap_id": None,
        "answer": "Implemented: 5 frozen role curricula, server-graded safety assessments with human attestation, internal certificate records, refresher due/overdue report and air-gap manifest verifier.",
        "claim_limit": "Internal training records only; not clinical licences, regulatory accreditation, or a signed offline appliance image.",
    },
    {
        "id": "RFI-13",
        "category": "Commercial & procurement",
        "requirement": "Institutional account hierarchy, business-contact pipeline, TCO/ROI planning model, board dashboard.",
        "sources": ["khai_hospital/institutional_crm.py", "khai_hospital/finance.py", "docs/TCO_ROI_MODEL_AND_BOARD_DASHBOARD.md"],
        "check_id": None,
        "gap_id": None,
        "answer": "Implemented: PHI-free institutional CRM hierarchy/programme stages, assumption-driven TCO/ROI scenarios with CSV export, and aggregate board dashboard.",
        "claim_limit": "Modelled assumptions only; not validated ROI, a board-approved business case, or a published buyer case study.",
    },
]


def build_procurement_matrix(conn: sqlite3.Connection, cfg: dict[str, Any]) -> dict[str, Any]:
    """Resolve frozen tender requirements against live config checks and evidence gaps."""
    readiness = compute_buyer_readiness(conn, cfg)
    checks = {c["id"]: bool(c["ok"]) for c in readiness["readiness_checks"]}
    gaps = {g["id"]: g["status"] for g in readiness["evidence_gaps"]}
    schema = get_schema_status(conn)
    rows: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for item in REQUIREMENT_MATRIX:
        gap_id = item["gap_id"]
        check_id = item["check_id"]
        if gap_id and gaps.get(gap_id) != "evidenced":
            # Status is driven by live /api/admin/readiness gap state plus the
            # frozen row's partial_status — never by a hardcoded requirement ID.
            status = item.get("partial_status", "external_not_yet_evidenced")
        elif check_id and not checks.get(check_id, False):
            status = "config_check_pending"
        else:
            status = "evidenced_in_product"
        row = {
            "id": item["id"],
            "category": item["category"],
            "requirement": item["requirement"],
            "status": status,
            "live_evidence": {
                "check_id": check_id,
                "check_ok": checks.get(check_id) if check_id else None,
                "gap_id": gap_id,
                "gap_status": gaps.get(gap_id) if gap_id else None,
                "schema_applied_count": schema["applied_count"],
            },
            "inspectable_sources": item["sources"],
            "honest_buyer_answer": item["answer"],
            "claim_limit": item["claim_limit"],
        }
        rows.append(row)
        counts[status] = counts.get(status, 0) + 1
    fingerprint = build_fingerprint(cfg, conn)
    counsel = get_counsel_review(conn, "rfp-matrix-v1")
    return {
        "matrix_version": "rfp-matrix-v1",
        "generated_at": readiness["generated_at"],
        "fingerprint": fingerprint,
        "counsel_review": counsel,
        "independent_legal_review": counsel["independent_legal_review"],
        "authoritative_readiness": {
            "evidence_summary": readiness["evidence_summary"],
            "evidence_gaps": [{"id": g["id"], "status": g["status"]} for g in readiness["evidence_gaps"]],
        },
        "status_counts": counts,
        "rows": rows,
        "phi_free": True,
        "notice": PROCUREMENT_NOTICE,
    }


def procurement_matrix_csv(matrix: dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    fp = matrix.get("fingerprint", {})
    counsel = matrix.get("counsel_review", {})
    w.writerow([
        "requirement_id", "category", "requirement", "status", "check_id", "check_ok",
        "gap_id", "gap_status", "honest_buyer_answer", "claim_limit", "inspectable_sources",
        "build_sha256", "config_sha256", "schema_current_version",
        "counsel_review_status", "independent_legal_review", "notice",
    ])
    for r in matrix["rows"]:
        ev = r["live_evidence"]
        w.writerow([
            r["id"], r["category"], r["requirement"], r["status"],
            ev["check_id"] or "", ev["check_ok"], ev["gap_id"] or "", ev["gap_status"] or "",
            r["honest_buyer_answer"], r["claim_limit"], "; ".join(r["inspectable_sources"]),
            fp.get("build_sha256", ""), fp.get("config_sha256", ""), fp.get("schema_current_version", ""),
            counsel.get("status", "not_reviewed"), matrix.get("independent_legal_review", False),
            PROCUREMENT_NOTICE,
        ])
    return out.getvalue()
