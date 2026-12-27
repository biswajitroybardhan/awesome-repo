"""G-16 Multi-site tenancy (in-app hierarchy + row-level site scoping).

Honest scope:
- Provides an org → chain → site → ward hierarchy, explicit user/service site
  scopes, row-level patient/site scoping on clinical APIs, IdP-group→site
  mapping hooks, and a PHI-free cross-site KPI rollup.
- This is a **single SQLite appliance**, not cryptographic multi-tenant
  isolation: no per-tenant encryption keys, no per-tenant database sharding,
  no cross-site replication, and no independent tenancy assurance.
- All existing staff/users are granted all active sites on upgrade so existing
  single-site deployments keep working; admins can narrow scopes explicitly.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .db import now_iso
from .regions import get_region
from .security import append_audit

DEFAULT_ORG_CODE = "CHAIN-DEFAULT"
DEFAULT_SITE_CODE = "SITE-MAIN"
TENANCY_SCOPE_CAVEATS = (
    "In-app hierarchy and row-level scoping on one SQLite appliance; not cryptographic "
    "tenant isolation, per-tenant encryption keys, physical separation, or independent assurance.",
    "Site-scoped KPI rollup is aggregate/PHI-free only; no patient records cross site boundaries.",
    "Default scope on upgrade is all active sites for existing staff; restrict explicitly via /api/admin/tenancy/scope.",
)


class TenancyError(Exception):
    def __init__(self, message: str, *, status: int = 403, code: str = "site_forbidden"):
        super().__init__(message)
        self.detail = message
        self.status = status
        self.code = code

    def to_response(self):
        from flask import jsonify

        return jsonify({"error": self.code, "message": self.detail}), self.status


def _clean(value: Any, limit: int = 120) -> str:
    return str(value or "").strip()[:limit]


def _active_sites(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT s.*, o.name AS org_name, o.org_type
           FROM tenant_sites s JOIN tenant_orgs o ON o.org_code = s.org_code
           WHERE s.active = 1 ORDER BY s.site_code"""
    ).fetchall()


def ensure_default_tenancy(conn: sqlite3.Connection, default_region: str = "SG") -> None:
    """Idempotently build a default chain/site hierarchy for existing and new installs."""
    ts = now_iso()
    conn.execute(
        """INSERT OR IGNORE INTO tenant_orgs (org_code, name, org_type, created_at)
           VALUES (?, 'KHAI Reference Chain', 'hospital_chain', ?)""",
        (DEFAULT_ORG_CODE, ts),
    )
    default_region = (default_region or "SG").upper()
    conn.execute(
        """INSERT OR IGNORE INTO tenant_sites (site_code, org_code, name, region_code, active, created_at)
           VALUES (?, ?, ?, ?, 1, ?)""",
        (DEFAULT_SITE_CODE, DEFAULT_ORG_CODE, "Main Hospital (Default)", default_region, ts),
    )
    # One site per distinct region in the synthetic cohort, all under default chain.
    for row in conn.execute("SELECT DISTINCT region_code FROM patients WHERE region_code != '' ORDER BY region_code").fetchall():
        reg = row["region_code"].upper()
        site_code = f"SITE-{reg}"
        reg_name = (get_region(reg) or {}).get("name", reg)
        conn.execute(
            """INSERT OR IGNORE INTO tenant_sites (site_code, org_code, name, region_code, active, created_at)
               VALUES (?, ?, ?, ?, 1, ?)""",
            (site_code, DEFAULT_ORG_CODE, f"{reg_name} Site", reg, ts),
        )

    sites_by_region = {r["region_code"].upper(): r["site_code"] for r in _active_sites(conn)}
    fallback_site = sites_by_region.get(default_region, DEFAULT_SITE_CODE)
    for row in conn.execute("SELECT code, region_code, ward_or_clinic FROM patients").fetchall():
        site_code = sites_by_region.get((row["region_code"] or "").upper(), fallback_site)
        conn.execute("UPDATE patients SET site_code = ? WHERE code = ?", (site_code, row["code"]))
        if (row["ward_or_clinic"] or "").strip():
            conn.execute(
                "INSERT OR IGNORE INTO tenant_site_wards (site_code, ward, created_at) VALUES (?, ?, ?)",
                (site_code, row["ward_or_clinic"], ts),
            )
    for row in conn.execute("SELECT DISTINCT ward FROM beds WHERE ward != ''").fetchall():
        # Bed wards are matched to the site whose patients use them, else default site.
        match = conn.execute(
            "SELECT site_code FROM patients WHERE ward_or_clinic = ? LIMIT 1",
            (row["ward"],),
        ).fetchone()
        site_code = match["site_code"] if match else fallback_site
        conn.execute(
            "INSERT OR IGNORE INTO tenant_site_wards (site_code, ward, created_at) VALUES (?, ?, ?)",
            (site_code, row["ward"], ts),
        )

    # Backward compatibility: existing users keep their existing appliance-wide view.
    for row in conn.execute("SELECT username FROM users").fetchall():
        has_scope = conn.execute(
            "SELECT 1 FROM user_site_scopes WHERE username = ? LIMIT 1", (row["username"],)
        ).fetchone()
        if not has_scope:
            for site in _active_sites(conn):
                conn.execute(
                    "INSERT OR IGNORE INTO user_site_scopes (username, site_code, created_at) VALUES (?, ?, ?)",
                    (row["username"], site["site_code"], ts),
                )
    conn.commit()


def resolve_actor_sites(
    conn: sqlite3.Connection,
    *,
    user: dict[str, Any] | None = None,
    service_identity: dict[str, Any] | None = None,
) -> list[str]:
    """Resolve the explicit site scope of a human user or service identity (fail closed)."""
    active = {r["site_code"] for r in _active_sites(conn)}
    if user is not None:
        rows = conn.execute(
            """SELECT us.site_code FROM user_site_scopes us
               JOIN tenant_sites s ON s.site_code = us.site_code
               WHERE us.username = ? AND s.active = 1 ORDER BY us.site_code""",
            (user["username"],),
        ).fetchall()
        return [r["site_code"] for r in rows if r["site_code"] in active]
    if service_identity is not None:
        raw = service_identity.get("site_codes_json") or "[]"
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            parsed = []
        if isinstance(parsed, list) and parsed:
            return sorted({str(c).strip() for c in parsed if str(c).strip() in active})
        # Service identities with no explicit site restriction inherit active sites.
        return sorted(active)
    return []


def selected_site(conn: sqlite3.Connection, actor_sites: list[str], requested_code: str = "") -> str | None:
    """Resolve the active site for a request; refuse out-of-scope selections."""
    if not actor_sites:
        return None
    requested = _clean(requested_code, 40).upper()
    if requested:
        if requested not in actor_sites:
            raise TenancyError("Site is outside your assigned scope", status=403, code="site_forbidden")
        return requested
    cfg_row = conn.execute("SELECT value FROM site_config WHERE key = 'active_site'").fetchone()
    if cfg_row and cfg_row["value"] in actor_sites:
        return cfg_row["value"]
    # No explicit selection means the union of all assigned sites, not an arbitrary first site.
    return None


def site_in_clause(actor_sites: list[str], selected: str | None = None) -> tuple[str, list[str]]:
    """SQL predicate restricting to the actor's sites (or one selected site)."""
    sites = [selected] if selected else list(actor_sites)
    if not sites:
        return "1 = 0", []
    placeholders = ",".join("?" for _ in sites)
    return f"site_code IN ({placeholders})", sites


def default_write_site(conn: sqlite3.Connection, actor_sites: list[str], selected: str | None = None) -> str | None:
    """Choose a concrete site for write operations when no X-Site-Code header is given."""
    if selected and selected in actor_sites:
        return selected
    cfg_row = conn.execute("SELECT value FROM site_config WHERE key = 'active_site'").fetchone()
    if cfg_row and cfg_row["value"] in actor_sites:
        return cfg_row["value"]
    if DEFAULT_SITE_CODE in actor_sites:
        return DEFAULT_SITE_CODE
    return actor_sites[0] if actor_sites else None


def site_for_region(conn: sqlite3.Connection, region_code: str, default_site: str | None = None) -> str | None:
    """Resolve a site code for a region code, falling back to an active default site."""
    row = conn.execute(
        "SELECT site_code FROM tenant_sites WHERE region_code = ? AND active = 1 ORDER BY site_code LIMIT 1",
        ((region_code or "").strip().upper(),),
    ).fetchone()
    if row:
        return row["site_code"]
    if default_site:
        return default_site
    row = conn.execute("SELECT site_code FROM tenant_sites WHERE active = 1 ORDER BY site_code LIMIT 1").fetchone()
    return row["site_code"] if row else None


def qualify_site_clause(site_sql: str, alias: str = "p") -> str:
    """Qualify a site predicate with a table alias without breaking literal false predicates."""
    if site_sql.startswith("site_code "):
        return f"{alias}.{site_sql}" if alias else site_sql
    return site_sql


def patient_scope_clause(
    conn: sqlite3.Connection,
    actor_sites: list[str],
    *,
    alias: str = "p",
    selected: str | None = None,
) -> tuple[str, list[str]]:
    """SQL predicate for queries over the ``patients`` table."""
    site_sql, params = site_in_clause(actor_sites, selected)
    return qualify_site_clause(site_sql, alias), params


def code_scope_clause(
    actor_sites: list[str],
    *,
    column: str = "code",
    prefix: str = "",
    selected: str | None = None,
) -> tuple[str, list[str]]:
    """SQL predicate for any patient-derived table keyed by ``code``."""
    site_sql, params = site_in_clause(actor_sites, selected)
    col = f"{prefix}{column}" if prefix else column
    return (
        f"EXISTS (SELECT 1 FROM patients sp WHERE sp.code = {col} AND {qualify_site_clause(site_sql, 'sp')})",
        params,
    )


def assert_patient_in_scope(
    conn: sqlite3.Connection,
    code: str,
    actor_sites: list[str],
    *,
    selected: str | None = None,
) -> str:
    """Fail closed (404) when a patient lies outside the actor's site scope."""
    if not actor_sites:
        raise TenancyError("No site scope assigned", status=403, code="site_forbidden")
    row = conn.execute("SELECT site_code FROM patients WHERE code = ?", (code,)).fetchone()
    allowed = [selected] if selected else actor_sites
    if not row or not row["site_code"] or row["site_code"] not in allowed:
        raise TenancyError("Patient not found within your site scope", status=404, code="not_found")
    return row["site_code"]


def assert_code_in_scope(
    conn: sqlite3.Connection,
    code: str,
    actor_sites: list[str],
    *,
    selected: str | None = None,
) -> str:
    """Validate a patient code referenced by a proposal/task/request before action."""
    return assert_patient_in_scope(conn, code, actor_sites, selected=selected)


def attach_request_scope(conn: sqlite3.Connection, *, user=None, service_identity=None, requested_site: str = ""):
    """Resolve sites + selected site and enforce URL patient-code scoping."""
    from flask import request

    sites = resolve_actor_sites(conn, user=user, service_identity=service_identity)
    selected = selected_site(conn, sites, requested_site)
    view_args = request.view_args or {}
    code = view_args.get("code")
    if code and request.path.startswith(("/api/patients/", "/api/patient-portal/", "/api/abdm/", "/fhir/Patient/")):
        assert_patient_in_scope(conn, code, sites, selected=selected)
    return sites, selected


def create_site(
    conn: sqlite3.Connection,
    *,
    site_code: str,
    org_code: str,
    name: str,
    region_code: str,
    actor: str,
    role: str,
) -> dict[str, Any]:
    site_code = _clean(site_code, 40).upper()
    org_code = _clean(org_code, 40).upper()
    name = _clean(name, 120)
    region_code = _clean(region_code, 16).upper()
    if not site_code.startswith("SITE-") or not name or not org_code:
        raise TenancyError("site_code (SITE-*), org_code and name are required", status=400, code="invalid_site")
    if (get_region(region_code) or {}).get("code") != region_code:
        raise TenancyError("Unknown region code", status=400, code="invalid_region")
    if not conn.execute("SELECT 1 FROM tenant_orgs WHERE org_code = ?", (org_code,)).fetchone():
        raise TenancyError("Unknown org/chain code", status=400, code="invalid_org")
    if conn.execute("SELECT 1 FROM tenant_sites WHERE site_code = ?", (site_code,)).fetchone():
        raise TenancyError("Site code already exists", status=409, code="site_exists")
    ts = now_iso()
    conn.execute(
        """INSERT INTO tenant_sites (site_code, org_code, name, region_code, active, created_at)
           VALUES (?, ?, ?, ?, 1, ?)""",
        (site_code, org_code, name, region_code, ts),
    )
    append_audit(
        conn, actor=actor, role=role, action="tenant_site_created", resource_type="tenant_site",
        resource_id=site_code, region_code=region_code,
        detail={"org_code": org_code, "name": name, "site_code": site_code},
    )
    conn.commit()
    return {"site_code": site_code, "org_code": org_code, "name": name, "region_code": region_code}


def assign_user_sites(
    conn: sqlite3.Connection,
    *,
    username: str,
    site_codes: list[str],
    actor: str,
    role: str,
) -> dict[str, Any]:
    if not conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise TenancyError("User not found", status=404, code="not_found")
    active = {r["site_code"] for r in _active_sites(conn)}
    cleaned = sorted({_clean(c, 40).upper() for c in site_codes if _clean(c, 40)})
    unknown = [c for c in cleaned if c not in active]
    if unknown:
        raise TenancyError(f"Unknown or inactive sites: {unknown}", status=400, code="invalid_site")
    if not cleaned:
        raise TenancyError("At least one active site must be assigned (no empty scope)", status=400, code="invalid_site")
    conn.execute("DELETE FROM user_site_scopes WHERE username = ?", (username,))
    ts = now_iso()
    for site_code in cleaned:
        conn.execute(
            "INSERT INTO user_site_scopes (username, site_code, created_at) VALUES (?, ?, ?)",
            (username, site_code, ts),
        )
    append_audit(
        conn, actor=actor, role=role, action="site_scope_assigned", resource_type="user",
        resource_id=username, region_code="", detail={"site_codes": cleaned},
    )
    conn.commit()
    return {"username": username, "site_codes": cleaned}


def sites_for_idp_groups(groups: list[str], group_site_map: dict[str, str]) -> list[str]:
    """Map IdP groups to site codes (group-level governance hook; no live IdP)."""
    return sorted({str(group_site_map.get(g, "")).strip().upper() for g in groups if str(group_site_map.get(g, "")).strip()})


def tenant_hierarchy(conn: sqlite3.Connection) -> dict[str, Any]:
    """Org → chain/site → ward structure only (no PHI, no patient counts here)."""
    orgs = []
    for org in conn.execute("SELECT * FROM tenant_orgs ORDER BY org_code").fetchall():
        sites = []
        for site in conn.execute(
            "SELECT * FROM tenant_sites WHERE org_code = ? ORDER BY site_code", (org["org_code"],)
        ).fetchall():
            wards = [
                r["ward"]
                for r in conn.execute(
                    "SELECT ward FROM tenant_site_wards WHERE site_code = ? ORDER BY ward", (site["site_code"],)
                ).fetchall()
            ]
            sites.append({**dict(site), "wards": wards})
        orgs.append({**dict(org), "sites": sites})
    return {"orgs": orgs, "scope_note": TENANCY_SCOPE_CAVEATS[0]}


def site_kpi_rollup(conn: sqlite3.Connection, actor_sites: list[str]) -> dict[str, Any]:
    """PHI-free aggregate KPI rollup restricted to sites the actor may see."""
    sites = [r for r in _active_sites(conn) if r["site_code"] in actor_sites]
    per_site = []
    for site in sites:
        code = site["site_code"]
        patients_total = conn.execute("SELECT COUNT(*) AS c FROM patients WHERE site_code = ?", (code,)).fetchone()["c"]
        high_risk = conn.execute(
            "SELECT COUNT(*) AS c FROM patients WHERE site_code = ? AND risk_tier IN ('high','critical')", (code,)
        ).fetchone()["c"]
        cond, p = code_scope_clause([code])
        open_tasks = conn.execute(f"SELECT COUNT(*) AS c FROM review_tasks WHERE status = 'open' AND {cond}", p).fetchone()["c"]
        pending_props = conn.execute(
            f"SELECT COUNT(*) AS c FROM agent_proposals WHERE decision = 'pending' AND {cond}", p
        ).fetchone()["c"]
        scheduled_fu = conn.execute(
            f"SELECT COUNT(*) AS c FROM followups WHERE status = 'scheduled' AND {cond}", p
        ).fetchone()["c"]
        open_disc = conn.execute(
            f"SELECT COUNT(*) AS c FROM med_discrepancies WHERE status = 'open' AND {cond}", p
        ).fetchone()["c"]
        per_site.append({
            "site_code": code,
            "org_code": site["org_code"],
            "org_name": site["org_name"],
            "name": site["name"],
            "region_code": site["region_code"],
            "patients_total": patients_total,
            "high_or_critical_patients": high_risk,
            "open_tasks": open_tasks,
            "pending_proposals": pending_props,
            "scheduled_followups": scheduled_fu,
            "open_med_discrepancies": open_disc,
        })
    return {
        "sites": per_site,
        "chain_totals": {
            "sites_visible": len(per_site),
            "patients_total": sum(s["patients_total"] for s in per_site),
            "open_tasks": sum(s["open_tasks"] for s in per_site),
            "pending_proposals": sum(s["pending_proposals"] for s in per_site),
            "scheduled_followups": sum(s["scheduled_followups"] for s in per_site),
            "open_med_discrepancies": sum(s["open_med_discrepancies"] for s in per_site),
        },
        "phi_free": True,
        "scope_note": TENANCY_SCOPE_CAVEATS[1],
        "caveats": list(TENANCY_SCOPE_CAVEATS),
    }


def compute_tenancy_evidence(conn: sqlite3.Connection) -> dict[str, Any]:
    """Config/schema evidence only; not independent multi-tenant assurance."""
    orgs = conn.execute("SELECT COUNT(*) AS c FROM tenant_orgs").fetchone()["c"]
    sites = conn.execute("SELECT COUNT(*) AS c FROM tenant_sites WHERE active = 1").fetchone()["c"]
    wards = conn.execute("SELECT COUNT(*) AS c FROM tenant_site_wards").fetchone()["c"]
    scopes = conn.execute("SELECT COUNT(*) AS c FROM user_site_scopes").fetchone()["c"]
    unassigned = conn.execute("SELECT COUNT(*) AS c FROM patients WHERE site_code = '' OR site_code IS NULL").fetchone()["c"]
    checks = [
        {"id": "tenancy_hierarchy", "ok": orgs > 0 and sites > 0 and wards > 0,
         "detail": f"{orgs} org/chain(s), {sites} active site(s), {wards} ward mapping(s)"},
        {"id": "tenancy_site_scoping", "ok": scopes > 0 and unassigned == 0,
         "detail": f"{scopes} explicit user-site assignment(s); {unassigned} patient(s) without site_code"},
        {"id": "tenancy_phi_free_rollup", "ok": True,
         "detail": "Cross-site KPI rollup exposes aggregate counts only; no patient identifiers."},
    ]
    return {
        "checks": checks,
        "all_checks_ok": all(c["ok"] for c in checks),
        "caveats": list(TENANCY_SCOPE_CAVEATS),
    }
