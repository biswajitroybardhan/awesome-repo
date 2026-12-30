"""B2B sales/demo lead capture and buyer-readiness reporting.

Public lead capture stores only business contact details (no PHI). Admin endpoints
support follow-up workflow. Readiness reporting exposes deployment/safety posture
for procurement due diligence without revealing secrets.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import uuid
from typing import Any

from .assurance import compute_control_evidence_map
from .billing import PLANS
from .db import now_iso
from .dr_readiness import evaluate_dr_readiness
from .governance import compute_governance_evidence
from .identity import compute_identity_evidence
from .security import append_audit, verify_audit_chain
from .shadow import compute_shadow_evidence
from .tenancy import compute_tenancy_evidence

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ALLOWED_STATUS = {"new", "contacted", "qualified", "pilot_scheduled", "won", "lost", "spam"}
_ALLOWED_INTERESTS = {
    "pilot_90_day",
    "hl7_fhir_integration",
    "closed_loop_meds",
    "bedside_toolkit",
    "patient_portal",
    "abdm_integration",
    "on_prem_deployment",
    "enterprise_support",
    "pricing",
}


def _clean(value: Any, limit: int = 200) -> str:
    return str(value or "").strip()[:limit]


def create_demo_lead(conn: sqlite3.Connection, body: dict[str, Any], *, source: str = "web") -> dict[str, Any]:
    org = _clean(body.get("organization"), 160)
    name = _clean(body.get("contact_name"), 120)
    email = _clean(body.get("contact_email"), 200).lower()
    phone = _clean(body.get("contact_phone"), 60)
    country = _clean(body.get("country") or body.get("region_code"), 40).upper()
    role_title = _clean(body.get("role_title"), 120)
    current_system = _clean(body.get("current_system"), 160)
    timeline = _clean(body.get("timeline"), 80)
    message = _clean(body.get("message"), 2000)
    raw_interests = body.get("interests") or []
    if isinstance(raw_interests, str):
        raw_interests = [raw_interests]
    interests = [str(x).strip() for x in raw_interests if str(x).strip() in _ALLOWED_INTERESTS]
    bed_count_raw = body.get("bed_count")
    bed_count = None
    if bed_count_raw not in (None, ""):
        try:
            bed_count = int(bed_count_raw)
        except (TypeError, ValueError):
            raise ValueError("bed_count must be a number")
        if bed_count < 0 or bed_count > 100000:
            raise ValueError("bed_count out of range")

    if len(org) < 2:
        raise ValueError("organization is required")
    if len(name) < 2:
        raise ValueError("contact_name is required")
    if not _EMAIL_RE.match(email):
        raise ValueError("valid contact_email is required")
    if len(message) > 2000:
        raise ValueError("message too long")

    ts = now_iso()
    lead_uid = f"LEAD-{uuid.uuid4().hex[:10].upper()}"
    conn.execute(
        """INSERT INTO sales_leads
           (lead_uid, organization, contact_name, contact_email, contact_phone, country, role_title,
            bed_count, current_system, timeline, interests_json, message, source, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)""",
        (
            lead_uid, org, name, email, phone, country, role_title,
            bed_count, current_system, timeline, json.dumps(interests, ensure_ascii=False),
            message, _clean(source, 40) or "web", ts, ts,
        ),
    )
    append_audit(
        conn,
        actor=f"public:{email}",
        role="public",
        action="sales_lead_created",
        resource_type="sales_lead",
        resource_id=lead_uid,
        region_code=country or "GLOBAL",
        detail={"organization": org, "timeline": timeline, "interests": interests, "source": source},
    )
    return {
        "lead_uid": lead_uid,
        "status": "new",
        "organization": org,
        "contact_email": email,
        "created_at": ts,
        "recommended_quote": recommend_b2b_package(
            {
                "country": country,
                "bed_count": bed_count,
                "interests": interests,
                "current_system": current_system,
            }
        ),
        "next_step": "A KHAI hospital solutions specialist will follow up for a scoped pilot/demo. No PHI was collected.",
    }


def recommend_b2b_package(lead: dict[str, Any]) -> dict[str, Any]:
    """Deterministically size an annual/monthly B2B package + 30-day Shadow Mode pilot quote."""
    from .billing import ADDONS, CURRENCY_BY_REGION, PLANS, convert_price

    country = str(lead.get("country") or "SG").strip().upper()
    region = country if country in CURRENCY_BY_REGION else "US"
    beds = int(lead.get("bed_count") or 0)
    interests = set(lead.get("interests") or [])
    cur_sys = str(lead.get("current_system") or "").lower()

    plan_code = "HOSPITAL_ENTERPRISE" if (beds > 80 or "closed_loop_meds" in interests) else "CLINIC_PRO"
    plan = PLANS[plan_code]
    monthly = convert_price(plan["monthly_usd"], region, annual=False)
    annual = convert_price(plan["monthly_usd"], region, annual=True)

    cur = CURRENCY_BY_REGION[region]
    addons_selected = []
    if beds > 80 or "hl7_fhir_integration" in interests or any(k in cur_sys for k in ("hl7", "epic", "cerner", "his")):
        hl7 = next((a for a in ADDONS if a["code"] == "HL7_PACS_ONBOARDING"), None)
        if hl7:
            addons_selected.append(
                {"code": hl7["code"], "name": hl7["name"], "local_amount": round(hl7["price_usd"] * cur["rate"])}
            )
    return {
        "region_code": region,
        "currency": annual["currency"],
        "symbol": annual["symbol"],
        "recommended_plan_code": plan_code,
        "recommended_plan_name": plan["name"],
        "monthly_rate_local": monthly["monthly_equivalent"],
        "annual_monthly_rate_local": annual["monthly_equivalent"],
        "annual_savings_pct": 15,
        "one_time_addons": addons_selected,
        "entry_motion": "30-day observe-only Shadow Mode diagnostic (zero clinical writes) -> 90-day scoped clinical pilot",
    }


def list_sales_leads(conn: sqlite3.Connection, *, status: str = "", limit: int = 200) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 200), 500))
    params: list[Any] = []
    where = ""
    if status:
        if status not in _ALLOWED_STATUS:
            raise ValueError("invalid status")
        where = "WHERE status = ?"
        params.append(status)
    params.append(limit)
    rows = conn.execute(
        f"""SELECT lead_uid, organization, contact_name, contact_email, contact_phone, country, role_title,
                   bed_count, current_system, timeline, interests_json, message, source, status, created_at, updated_at
            FROM sales_leads {where} ORDER BY created_at DESC LIMIT ?""",
        tuple(params),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["interests"] = json.loads(d.pop("interests_json") or "[]")
        out.append(d)
    return out


def update_sales_lead_status(
    conn: sqlite3.Connection,
    lead_uid: str,
    status: str,
    *,
    actor: str,
    role: str,
    region_code: str,
    note: str = "",
) -> dict[str, Any]:
    status = _clean(status, 40).lower()
    if status not in _ALLOWED_STATUS:
        raise ValueError("invalid status")
    row = conn.execute("SELECT lead_uid, status FROM sales_leads WHERE lead_uid = ?", (lead_uid,)).fetchone()
    if not row:
        raise KeyError("lead not found")
    ts = now_iso()
    conn.execute("UPDATE sales_leads SET status = ?, updated_at = ? WHERE lead_uid = ?", (status, ts, lead_uid))
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="sales_lead_status_updated",
        resource_type="sales_lead",
        resource_id=lead_uid,
        region_code=region_code,
        detail={"from": row["status"], "to": status, "note": _clean(note, 500)},
    )
    return {"lead_uid": lead_uid, "status": status, "updated_at": ts}


def compute_buyer_readiness(conn: sqlite3.Connection, cfg: dict[str, Any]) -> dict[str, Any]:
    """Procurement/due-diligence snapshot. Exposes posture, never secrets."""
    audit = verify_audit_chain(conn)
    audit_ok = bool(audit.get("valid", audit.get("ok")))
    audit_triggers = {
        r["name"]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' "
            "AND name IN ('trg_audit_log_no_update', 'trg_audit_log_no_delete')"
        ).fetchall()
    }
    append_only_ok = audit_triggers == {"trg_audit_log_no_update", "trg_audit_log_no_delete"}
    active_sub = conn.execute(
        "SELECT sub_uid, plan_code, status, region_code, billing_cycle FROM subscriptions WHERE active = 1 ORDER BY updated_at DESC LIMIT 1"
    ).fetchone()
    plan_code = (active_sub["plan_code"] if active_sub else "HOSPITAL_PILOT")
    plan = PLANS.get(plan_code, {})
    features = plan.get("features", {}) if isinstance(plan, dict) else {}
    lead_rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM sales_leads GROUP BY status ORDER BY n DESC"
    ).fetchall()
    lead_counts = {r["status"]: int(r["n"]) for r in lead_rows}
    total_leads = sum(lead_counts.values())

    is_prod = str(cfg.get("ENV", "")).lower() == "production"
    jwt_source = str(cfg.get("JWT_SOURCE") or "")
    data_key_source = str(cfg.get("DATA_KEY_SOURCE") or "")
    webhook_secret = str(cfg.get("PAYMENT_WEBHOOK_SECRET") or "")
    dr = evaluate_dr_readiness(cfg)
    identity_ev = compute_identity_evidence(cfg, conn)
    checks = [
        {
            "id": "https_hsts",
            "label": "HSTS enabled (behind trusted HTTPS)",
            "ok": bool(cfg.get("HSTS_ENABLED")) and bool(cfg.get("HSTS_REQUIRE_HTTPS_ASSUMED")),
            "detail": "Enable only when TLS is terminated correctly in front of app.",
        },
        {
            "id": "demo_mode",
            "label": "Demo seed disabled for production",
            "ok": not bool(cfg.get("SEED_DEMO")),
            "detail": "SEED_DEMO should be false in production deployments.",
        },
        {
            "id": "cors_locked",
            "label": "CORS allowlist explicit (no wildcard)",
            "ok": "*" not in (cfg.get("CORS_ALLOWED_ORIGINS") or []),
            "detail": f"Allowed origins configured: {len(cfg.get('CORS_ALLOWED_ORIGINS') or [])} (same-origin only when empty).",
        },
        {
            "id": "audit_chain",
            "label": "Audit hash-chain verified",
            "ok": audit_ok,
            "detail": f"Entries checked: {audit.get('checked', audit.get('entries', 0))}.",
        },
        {
            "id": "audit_append_only_triggers",
            "label": "Append-only audit_log UPDATE/DELETE triggers installed",
            "ok": append_only_ok and audit_ok,
            "detail": "SQLite triggers forbid in-DB modification/deletion of audit_log; independent hash-chain verification also passes.",
        },
        {
            "id": "rate_limit",
            "label": "Rate limiting configured",
            "ok": bool(cfg.get("RATE_LIMIT_DEFAULT")),
            "detail": str(cfg.get("RATE_LIMIT_DEFAULT") or ""),
        },
        {
            "id": "rate_limit_storage_shared",
            "label": "Rate-limit storage shared across workers (production)",
            "ok": (not is_prod) or bool(cfg.get("RATE_LIMIT_STORAGE_URI")),
            "detail": (
                "Production should set KHAI_RATE_LIMIT_STORAGE_URI to a shared backend (e.g. Redis); "
                "memory:// is per-process only."
            ),
        },
        {
            "id": "abdm_token",
            "label": "ABDM callback token configured (if ABDM enabled)",
            "ok": (not bool(cfg.get("ABDM_ENABLED"))) or bool(cfg.get("ABDM_CALLBACK_TOKEN")),
            "detail": "Required for ABDM callback endpoints in production.",
        },
        {
            "id": "secrets_source",
            "label": "Secrets sourced from environment/vault (production)",
            "ok": (not is_prod) or (jwt_source in {"env", "override"} and data_key_source in {"env", "override"}),
            "detail": "In production, JWT/data keys must not come from local dev files.",
        },
        {
            "id": "webhook_secret",
            "label": "Payment webhook secret is not the development default",
            "ok": webhook_secret != "dev-webhook-secret-change-in-prod",
            "detail": "Configure a strong webhook secret before accepting real payments.",
        },
        {
            "id": "security_contact",
            "label": "Coordinated vulnerability disclosure contact configured",
            "ok": bool((cfg.get("SECURITY_CONTACT") or "").strip()) and (cfg.get("SECURITY_CONTACT") or "").strip() != "mailto:security@example.invalid",
            "detail": "Set KHAI_SECURITY_CONTACT so /.well-known/security.txt is actionable (RFC 9116).",
        },
        {
            "id": "security_public_base_url",
            "label": "Public HTTPS base URL configured for security.txt Canonical/Policy",
            "ok": (
                str(cfg.get("PUBLIC_BASE_URL") or "").strip().lower().startswith("https://")
                and not str(cfg.get("PUBLIC_BASE_URL") or "").strip().lower().startswith(("https://127.0.0.1", "https://localhost"))
            ),
            "detail": "Set KHAI_PUBLIC_BASE_URL to the public HTTPS origin (localhost default is not published as Canonical).",
        },
        *dr["checks"],
        *identity_ev["checks"],
    ]
    passed = sum(1 for c in checks if c["ok"])
    # Capabilities a buyer will ask about that this release cannot evidence yet.
    # Kept separate from readiness_checks so a config pass is never mistaken for
    # independent assurance or an unshipped feature.
    evidence_gaps = [
        {
            "id": "sso_scim",
            "label": "Enterprise SSO / SCIM",
            "status": "not_yet_evidenced",
            "detail": (
                "Local scrypt passwords (legacy PBKDF2 hashes upgraded on login) and self-issued scope-bound JWT remain the authentication path. In-app IGA lifecycle hooks "
                "(group→role mapping, provision/deprovision, session revocation, identity audit CSV) and scoped, expiring "
                "service identities are implemented, but OIDC/SAML federation, MFA enforcement, SCIM 2.0 endpoints, and a "
                "live IdP integration test are not. See /api/admin/identity/evidence and docs/ENTERPRISE_IDENTITY_AND_SERVICE_IDENTITIES.md."
            ),
        },
        {
            "id": "site_tenancy",
            "label": "Multi-site tenancy (in-app baseline)",
            "status": "evidenced" if compute_tenancy_evidence(conn)["all_checks_ok"] else "not_yet_evidenced",
            "detail": (
                "Org/chain→site→ward hierarchy, explicit user/service site scopes, row-level site scoping on "
                "clinical APIs, IdP-group→site mapping hooks, and a PHI-free cross-site KPI rollup are implemented "
                "and tested (docs/MULTI_SITE_TENANCY_AND_SHADOW_MODE.md). This is one SQLite appliance: not "
                "cryptographic tenant isolation, per-tenant encryption keys, physical separation, replication, "
                "or independent assurance."
            ),
        },
        {
            "id": "third_party_assurance",
            "label": "Third-party assurance (VAPT / SOC 2 / ISO 27001)",
            "status": "not_yet_evidenced",
            "detail": "Controls are implemented and mapped, but no independent audit report or certificate is held in this repo.",
        },
        dr["evidence_gap"],
        {
            "id": "terminology_conformance",
            "label": "Terminology & profile conformance",
            "status": "not_yet_evidenced",
            "detail": (
                "LOINC/UCUM/RxNorm coding, synthetic conformance fixtures and an honestly labelled draft "
                "GET /fhir/metadata CapabilityStatement listing implemented surfaces are bundled; no "
                "terminology server, external US Core/SMART/ABDM validator reports, or conformance-certified "
                "CapabilityStatement exists."
            ),
        },
        {
            "id": "accessibility_conformance",
            "label": "WCAG 2.1 AA / EN 301 549 / NHS DTAC conformance (ACR/VPAT)",
            "status": "not_yet_evidenced",
            "detail": (
                "Draft self-assessment and keyboard-only Playwright E2E assertions exist; no ACR/VPAT with "
                "assistive-technology user testing, independent accessibility evaluation, or signed conformance "
                "claim is held. See docs/ACCESSIBILITY_SELF_ASSESSMENT.md and docs/ACR_VPAT_DRAFT.md."
            ),
        },
    ]
    return {
        "generated_at": now_iso(),
        "control_evidence_map": compute_control_evidence_map(checks, evidence_gaps),
        "app": {"name": cfg.get("APP_NAME"), "version": cfg.get("VERSION"), "env": cfg.get("ENV")},
        "deployment_posture": {
            "demo_seed_enabled": bool(cfg.get("SEED_DEMO")),
            "hsts_enabled": bool(cfg.get("HSTS_ENABLED")),
            "coep_enabled": bool(cfg.get("COEP_ENABLED")),
            "cors_allowlist_count": len(cfg.get("CORS_ALLOWED_ORIGINS") or []),
            "rate_limit_default": cfg.get("RATE_LIMIT_DEFAULT"),
            "max_content_length_bytes": cfg.get("MAX_CONTENT_LENGTH"),
            "abdm_enabled": bool(cfg.get("ABDM_ENABLED")),
            "default_region": cfg.get("DEFAULT_REGION"),
        },
        "security_controls": {
            "csp": "strict self-only (no unsafe-inline/eval)",
            "password_hashing": "scrypt (N=16384, r=8, p=1; legacy PBKDF2-SHA256 hashes upgraded on login)",
            "staff_jwt": "HS256 bound to issuer/audience/scope with token_version revocation",
            "login_protection": "per-IP and per-account throttling, constant-work unknown-user verification, failed-login audit",
            "field_encryption": "Fernet (AES-128-CBC + HMAC-SHA256)",
            "audit_log": "append-only hash chain enforced by SQLite UPDATE/DELETE triggers",
            "rbac": "role-based API enforcement",
            "patient_portal": "scoped token + consent/entitlement checks",
        },
        "active_subscription": dict(active_sub) if active_sub else None,
        "active_plan_features": features,
        "sales_pipeline": {"total_leads": total_leads, "by_status": lead_counts},
        "readiness_checks": checks,
        "readiness_score": {"passed": passed, "total": len(checks), "percent": round((passed / len(checks)) * 100)},
        "evidence_gaps": evidence_gaps,
        "evidence_summary": {
            "evidenced": sum(1 for g in evidence_gaps if g["status"] == "evidenced"),
            "not_yet_evidenced": sum(1 for g in evidence_gaps if g["status"] != "evidenced"),
        },
        "audit_chain": {"ok": audit_ok, "entries": audit.get("checked", audit.get("entries", 0))},
        "dr_readiness": {"targets": dr["targets"], "latest_drill": dr["latest_drill"]},
        "enterprise_identity": identity_ev,
        "clinical_governance": compute_governance_evidence(conn),
        "shadow_mode": compute_shadow_evidence(cfg["SHADOW_DB_PATH"], cfg),
        "tenancy": compute_tenancy_evidence(conn),
        "commercial_model": "B2B hospital/clinic SaaS + implementation/support; no PHI resale; no ads.",
        "clinical_safety": "Decision support only; human review/sign-off required for clinical actions.",
    }


def pilot_metrics_csv(report: dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["section", "metric", "value"])
    for k, v in (report.get("kpis") or {}).items():
        w.writerow(["kpi", k, v])
    for k, v in (report.get("pilot_targets") or {}).items():
        w.writerow(["target", k, v])
    w.writerow(["meta", "generated_at", report.get("generated_at", "")])
    w.writerow(["meta", "cohort_size", report.get("cohort_size", "")])
    return out.getvalue()


def sales_leads_csv(leads: list[dict[str, Any]]) -> str:
    """Export business-contact leads as CSV (no PHI)."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([
        "lead_uid", "created_at", "status", "organization", "contact_name", "contact_email",
        "contact_phone", "country", "role_title", "bed_count", "timeline", "current_system", "interests", "source", "message",
    ])
    for lead in leads:
        interests = lead.get("interests") or []
        if isinstance(interests, list):
            interests = ", ".join(str(x) for x in interests)
        w.writerow([
            lead.get("lead_uid", ""),
            lead.get("created_at", ""),
            lead.get("status", ""),
            lead.get("organization", ""),
            lead.get("contact_name", ""),
            lead.get("contact_email", ""),
            lead.get("contact_phone", ""),
            lead.get("country", ""),
            lead.get("role_title", ""),
            lead.get("bed_count", ""),
            lead.get("timeline", ""),
            lead.get("current_system", ""),
            interests,
            lead.get("source", ""),
            lead.get("message", ""),
        ])
    return out.getvalue()
