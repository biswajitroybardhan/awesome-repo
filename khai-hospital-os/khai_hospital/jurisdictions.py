"""G-26 — CN / SG / AU draft regional compliance mapping packs.

These packs are **internal drafting aids**, not legal advice, not a DPIA, not a
regulatory assessment, and not a claim of compliance or certification. They map
*inspectable in-repo controls* to high-level framework topics so that a named
local counsel / DPO / clinical governance owner can review the deltas.

Every pack is PHI-free, read-only, and never promotes an unresolved
``/api/admin/readiness`` evidence gap to "evidenced".
"""

from __future__ import annotations

import csv
import io
import sqlite3
from typing import Any

from .counsel_review import get_counsel_review
from .fingerprints import build_fingerprint
from .sales import compute_buyer_readiness

JURISDICTION_NOTICE = (
    "Draft internal mapping of software controls to public framework topics. "
    "NOT legal advice, NOT a DPIA, NOT a regulatory determination, and NOT a "
    "claim of compliance, certification, or approval. Named local counsel, DPO, "
    "and clinical governance owners must review current statutory text, "
    "controller/processor roles, and site-specific workflows before any buyer "
    "submission."
)

# Frozen, high-level topic mappings. Framework names are descriptive labels only;
# no clause-level legal opinion, penalty figure, or jurisdiction-specific threshold
# is asserted here.
JURISDICTION_PACKS: dict[str, dict[str, Any]] = {
    "CN": {
        "region_code": "CN",
        "title": "China (mainland) — PIPL / DSL / CAC cross-border data",
        "frameworks": [
            {"name": "PIPL (Personal Information Protection Law)", "scope": "Personal information handling, sensitive personal information (health), separate consent, minimum necessity, cross-border transfer"},
            {"name": "DSL (Data Security Law) / CSL (Cybersecurity Law)", "scope": "Data classification, important data, network and MLPS 2.0 obligations"},
            {"name": "CAC cross-border data transfer rules", "scope": "Security assessment / standard contract / certification routes and local storage expectations; thresholds change — verify current text"},
        ],
        "local_caveats": [
            "Health data is treated as sensitive personal information under PIPL; separate, specific consent and strict minimum-necessity handling are expected.",
            "Cross-border transfer route, localisation duty, and important-data determination depend on the buyer's role, data volumes, and current CAC rules — not on this product.",
            "KHAI ships a local-only browser architecture (connect-src 'self', no external browser fetches), but hosting location, MLPS filing, and CAC filings remain operator/buyer responsibilities.",
            "zh-CN UI strings are marked reviewed for rendering only; clinical safety translation (S-06) is not yet evidenced.",
        ],
        "topics": [
            {
                "id": "CN-01",
                "topic": "Sensitive health data and separate consent",
                "legal_consideration": "Separate, informed consent and purpose limitation for health information; minimum-necessary collection and use.",
                "in_repo_controls": "Per-caregiver consent scopes, portal invite/consent gates, PHI-free sales/CRM/board exports, field encryption",
                "inspectable_sources": ["security.py", "sales.py", "institutional_crm.py", "GET /api/admin/control-evidence-map"],
                "claim_limit": "Control evidence only; local consent wording, legal basis, and PIPL separate-consent UX require local counsel and clinical governance review.",
                "owner_role": "Regional Clinical Lead + local counsel",
            },
            {
                "id": "CN-02",
                "topic": "Cross-border transfer and local storage",
                "legal_consideration": "Determine whether data leaves mainland China and which CAC route applies before any cross-border access or support connection.",
                "in_repo_controls": "Local SQLite appliance deployment, strict self-only CSP, zero third-party browser fetches, no external image transfer, air-gap manifest verifier",
                "inspectable_sources": ["app.py", "khai_hospital/onboarding.py", "docs/ONBOARDING_AND_TRAINING_RECORDS.md"],
                "claim_limit": "Self-contained software architecture only; does not satisfy CAC security assessment, standard contract filing, or localisation obligations.",
                "owner_role": "Operator + local counsel",
            },
            {
                "id": "CN-03",
                "topic": "Data classification, auditability and retention",
                "legal_consideration": "Classification of health/important data, access logging, retention schedules, and breach handling.",
                "in_repo_controls": "Append-only SHA-256 hash-chained audit, RBAC deny-by-default, retention preview/execute CLI, CRA Art. 14 incident record template",
                "inspectable_sources": ["security.py", "python -m khai_hospital.cli retention|verify-audit", "docs/CRA_ARTICLE_14_INCIDENT_RECORD_TEMPLATE.md"],
                "claim_limit": "Does not constitute an MLPS 2.0 filing, important-data determination, or local incident-reporting compliance.",
                "owner_role": "Security Lead + operator",
            },
            {
                "id": "CN-04",
                "topic": "No PHI monetisation and no autonomous clinical action",
                "legal_consideration": "Purpose limitation and human accountability for automated clinical suggestions.",
                "in_repo_controls": "No PHI resale/ads, shadow-mode read-only source DB, pending human-review proposals, explicit patient slot confirmation",
                "inspectable_sources": ["docs/MONETISATION_AND_GO_TO_MARKET.md", "docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md", "tools/poc_harness.py"],
                "claim_limit": "Software controls only; 30–60 days of site shadow-mode acceptance/override evidence and named clinical governance sign-off remain external.",
                "owner_role": "Clinical Governance Lead",
            },
        ],
        "external_requirements": [
            "Named CN local counsel and DPO review of current PIPL/DSL/CAC text and buyer controller/processor roles",
            "CAC cross-border route determination / filing and hosting/localisation decision",
            "MLPS 2.0 assessment and important-data classification if applicable",
            "Clinician-reviewed zh-CN clinical safety copy (S-06) and named site clinical governance owner",
            "Independent VAPT / assurance report (third_party_assurance)",
        ],
    },
    "SG": {
        "region_code": "SG",
        "title": "Singapore — PDPA / HCSA (with NZ HISO 10029.1 cross-reference note)",
        "frameworks": [
            {"name": "PDPA (Personal Data Protection Act 2012, as amended)", "scope": "Consent, purpose limitation, notification, access/correction, protection, retention limitation, data breach notification"},
            {"name": "HCSA (Healthcare Services Act)", "scope": "Licensed healthcare service obligations where the buyer is a licensed service; not a product certification"},
            {"name": "NEHR / national health record context", "scope": "Integration expectations for hospital systems; not presently connected"},
            {"name": "HISO 10029.1:2023 (New Zealand MoH)", "scope": "Cross-reference only — NZ hospital information security framework guidance, NOT a Singapore statute or standard"},
        ],
        "local_caveats": [
            "Framework-hygiene note: earlier internal shorthand 'PDPA + HISO 10029.1' for SG has been corrected. HISO 10029.1:2023 is New Zealand Ministry of Health guidance, not a Singapore statute or standard; treat it as an AU/NZ procurement cross-reference rather than a SG statutory requirement.",
            "PDPA obligations apply to the buyer's organisation and its appointed data intermediary; executed DPA and breach-notification timelines are contract/operator work.",
            "NEHR integration is not implemented; cannot be claimed as connected or conformant.",
        ],
        "topics": [
            {
                "id": "SG-01",
                "topic": "Consent, purpose limitation and minimum-necessary access",
                "legal_consideration": "Consent/notification for collection, use and disclosure; role-scoped minimum-necessary access.",
                "in_repo_controls": "Per-caregiver consent scopes, RBAC deny-by-default, site-scoped X-Site-Code checks, minimum-necessary PHI-free exports",
                "inspectable_sources": ["security.py", "tenancy.py", "GET /api/admin/control-evidence-map"],
                "claim_limit": "Controls only; buyer consent notices, PDPA legal basis and DPA terms require local counsel review.",
                "owner_role": "Regional Clinical Lead + local counsel",
            },
            {
                "id": "SG-02",
                "topic": "Protection, access/correction and retention",
                "legal_consideration": "Reasonable security arrangements, individual access/correction workflows, retention limitation.",
                "in_repo_controls": "Fernet field encryption, scrypt (legacy PBKDF2 upgrade), strict self-only CSP, append-only hash-chained audit, retention CLI, patient portal request flows",
                "inspectable_sources": ["security.py", "app.py", "python -m khai_hospital.cli retention|verify-audit"],
                "claim_limit": "Not a PDPA compliance attestation, PDPC notification, or independent security assessment.",
                "owner_role": "Security Lead + operator",
            },
            {
                "id": "SG-03",
                "topic": "Breach notification and incident record",
                "legal_consideration": "Assess notifiable data breaches under PDPA and coordinate with the buyer's incident process.",
                "in_repo_controls": "Hash-chained audit trail, CRA Art. 14 incident record template, security disclosure policy and security.txt",
                "inspectable_sources": ["docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md", "docs/CRA_ARTICLE_14_INCIDENT_RECORD_TEMPLATE.md"],
                "claim_limit": "Notification decisions and statutory timelines are the buyer/controller's legal responsibility.",
                "owner_role": "Operator + local counsel",
            },
            {
                "id": "SG-04",
                "topic": "Hospital information-security procurement expectations",
                "legal_consideration": "Buyers ask for SSO/MFA, independent assurance, DR evidence, and terminology/profile conformance.",
                "in_repo_controls": "IGA lifecycle hooks and control-evidence map; operator-run backup/restore drill and draft CapabilityStatement",
                "inspectable_sources": ["GET /api/admin/readiness", "GET /api/admin/identity/evidence", "GET /fhir/metadata"],
                "claim_limit": "sso_scim, third_party_assurance, ha_dr, and terminology_conformance remain not_yet_evidenced; HISO 10029.1 is NZ guidance only.",
                "owner_role": "Assurance liaison",
            },
        ],
        "external_requirements": [
            "Executed DPA and buyer PDPA legal-basis / breach-notification review by SG counsel",
            "Independent VAPT and assurance report (third_party_assurance)",
            "Live OIDC/SAML + MFA + SCIM 2.0 integration (sso_scim)",
            "Operator-declared RPO/RTO and passing staged restore drill (ha_dr)",
            "HISO 10029.1:2023 gap review only if pursuing NZ/AU-NZ hospital buyers",
        ],
    },
    "AU": {
        "region_code": "AU",
        "title": "Australia — Privacy Act (APPs) / My Health Record",
        "frameworks": [
            {"name": "Privacy Act 1988 / Australian Privacy Principles (APPs)", "scope": "Collection, use/disclosure, security, access/correction, data breach evaluation"},
            {"name": "My Health Record (My Health Records Act 2012)", "scope": "National ahip/HIU-style health record ecosystem; KHAI is not connected or accredited"},
            {"name": "HISO 10029.1:2023 (NZ MoH) — cross-reference", "scope": "Adjacent AU/NZ hospital procurement security guidance; not Australian law"},
        ],
        "local_caveats": [
            "My Health Record system participation, ahip/HIU onboarding, and ADHA conformance are external accreditation/integration processes — not implemented by this repo.",
            "Privacy Act obligations depend on whether the buyer or operator is an APP entity; this pack does not determine that status.",
            "The draft localisation bundle for AU is not clinician-validated for local clinical terminology (S-06).",
        ],
        "topics": [
            {
                "id": "AU-01",
                "topic": "APP collection, use and disclosure limits",
                "legal_consideration": "Purpose-limited handling, consent where required, and no secondary use of health data for advertising or resale.",
                "in_repo_controls": "No PHI in sales/CRM/board/export surfaces, business-contact-only institutional CRM, consent scopes, PHI-free aggregate rollups",
                "inspectable_sources": ["sales.py", "institutional_crm.py", "finance.py", "GET /api/admin/control-evidence-map"],
                "claim_limit": "Product design constraint only; not an APP compliance assessment or OAIC guidance.",
                "owner_role": "Regional Clinical Lead + local counsel",
            },
            {
                "id": "AU-02",
                "topic": "APP security, access and correction",
                "legal_consideration": "Reasonable steps to protect personal information and support individual access/correction requests.",
                "in_repo_controls": "Fernet field encryption, scrypt (legacy PBKDF2 upgrade), RBAC, strict CSP, append-only hash-chained audit, patient portal flows",
                "inspectable_sources": ["security.py", "app.py", "python -m khai_hospital.cli verify-audit"],
                "claim_limit": "Control evidence only; not a notifiable-data-breach determination or SOC 2 / ISO 27001 certificate.",
                "owner_role": "Security Lead + operator",
            },
            {
                "id": "AU-03",
                "topic": "My Health Record / national interoperability boundary",
                "legal_consideration": "Any connection to My Health Record requires separate authorisation, ahip/HIU onboarding, and conformance testing.",
                "in_repo_controls": "Local HL7 v2 / FHIR R4 / DICOMweb adapters and PHI-free synthetic fixtures; no My Health Record connection",
                "inspectable_sources": ["interoperability.py", "conformance/fixtures/", "GET /fhir/metadata"],
                "claim_limit": "Not My Health Record connected, ADHA-conformant, or certified; terminology_conformance remains not_yet_evidenced.",
                "owner_role": "Interop Lead + local counsel",
            },
            {
                "id": "AU-04",
                "topic": "Enterprise buyer assurance and accessibility",
                "legal_consideration": "Australian hospital buyers request independent assurance, SSO/SCIM, DR, and accessibility evidence (EN 301 549 / WCAG).",
                "in_repo_controls": "Control-evidence map, security disclosure policy, staged DR tooling, keyboard-only E2E checks, draft accessibility self-assessment",
                "inspectable_sources": ["GET /api/admin/readiness", "docs/ACCESSIBILITY_SELF_ASSESSMENT.md", "docs/AU_AND_NHS_PROCUREMENT_ALIGNMENT.md"],
                "claim_limit": "No ACR/VPAT, assistive-tech testing, independent audit, live SSO/SCIM, or completed DR drill yet.",
                "owner_role": "Assurance liaison",
            },
        ],
        "external_requirements": [
            "AU local counsel / privacy officer review of APP entity roles, DPA and breach evaluation",
            "My Health Record / ADHA onboarding and conformance if the buyer requires national-record integration",
            "Independent VAPT / SOC 2 Type II or ISO 27001 (third_party_assurance)",
            "Live OIDC/SAML + MFA + SCIM 2.0 (sso_scim) and operator DR drill (ha_dr)",
            "ACR/VPAT with assistive-tech testing and clinician-reviewed AU clinical copy (S-06)",
        ],
    },
}


def list_jurisdiction_packs() -> dict[str, Any]:
    return {
        "pack_version": "jurisdiction-pack-v1",
        "regions": [
            {
                "region_code": code,
                "title": pack["title"],
                "framework_count": len(pack["frameworks"]),
                "topic_count": len(pack["topics"]),
                "conformance_status": "unassessed_draft_mapping",
            }
            for code, pack in JURISDICTION_PACKS.items()
        ],
        "phi_free": True,
        "notice": JURISDICTION_NOTICE,
    }


def build_jurisdiction_pack(
    region_code: str, conn: sqlite3.Connection, cfg: dict[str, Any]
) -> dict[str, Any]:
    code = str(region_code or "").strip().upper()
    if code not in JURISDICTION_PACKS:
        raise KeyError(f"Unknown jurisdiction pack: {region_code}")
    pack = JURISDICTION_PACKS[code]
    readiness = compute_buyer_readiness(conn, cfg)
    fingerprint = build_fingerprint(cfg, conn)
    counsel = get_counsel_review(conn, f"jurisdiction-pack-v1:{code}")
    return {
        "pack_version": "jurisdiction-pack-v1",
        "region_code": code,
        "title": pack["title"],
        "frameworks": pack["frameworks"],
        "local_caveats": pack["local_caveats"],
        "topics": pack["topics"],
        "external_requirements": pack["external_requirements"],
        "fingerprint": fingerprint,
        "counsel_review": counsel,
        "readiness_context": {
            "evidence_summary": readiness["evidence_summary"],
            "evidence_gaps": [
                {"id": g["id"], "status": g["status"]} for g in readiness["evidence_gaps"]
            ],
        },
        "conformance_status": "unassessed_draft_mapping",
        "independent_legal_review": counsel["independent_legal_review"],
        "phi_free": True,
        "notice": JURISDICTION_NOTICE,
    }


def jurisdiction_pack_csv(pack: dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    fp = pack.get("fingerprint", {})
    counsel = pack.get("counsel_review", {})
    w.writerow([
        "region_code", "topic_id", "topic", "legal_consideration", "in_repo_controls",
        "inspectable_sources", "claim_limit", "owner_role", "conformance_status",
        "build_sha256", "config_sha256", "counsel_review_status", "independent_legal_review", "notice",
    ])
    for t in pack["topics"]:
        w.writerow([
            pack["region_code"], t["id"], t["topic"], t["legal_consideration"],
            t["in_repo_controls"], "; ".join(t["inspectable_sources"]),
            t["claim_limit"], t["owner_role"], pack["conformance_status"],
            fp.get("build_sha256", ""), fp.get("config_sha256", ""),
            counsel.get("status", "not_reviewed"), pack.get("independent_legal_review", False),
            JURISDICTION_NOTICE,
        ])
    return out.getvalue()
