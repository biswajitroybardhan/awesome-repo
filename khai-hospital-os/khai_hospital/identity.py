"""Enterprise identity helpers (G-15/G-17): local auth fallback, IGA hooks, service identities.

Honest scope: this module provides *in-app* identity lifecycle hooks (SCIM-style
provision/deprovision, group→role mapping, session revocation) and scoped,
expiring, auditable service identities for non-clinical authoritativeness
(`agents:run` only). It does NOT implement OIDC/SAML federation, MFA
enforcement, a live SCIM 2.0 endpoint, or external identity-provider calls.
No browser external fetch is introduced; CSP and self-only boundaries stay intact.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import now_iso
from .security import ROLES, append_audit, sha256_hex

SERVICE_TOKEN_PREFIX = "khai_svc_"
SERVICE_SCOPES = frozenset({"agents:run"})
SCOPE_DESCRIPTIONS = {
    "agents:run": "Trigger read-only agent orchestration that drafts proposals/tasks only; never signs, prescribes, dispenses, or books.",
}
IDENTITY_AUDIT_ACTIONS = frozenset({
    "staff_login",
    "staff_account_provisioned",
    "staff_sessions_revoked",
    "password_rotated",
    "idp_user_provisioned",
    "idp_user_updated",
    "idp_user_deprovisioned",
    "service_identity_issued",
    "service_identity_used",
    "service_identity_revoked",
})


def _parse_iso(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _external_id_digest(provider: str, external_id: str, secret: str) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        f"{provider}|{external_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _normalize_scopes(raw: Any) -> list[str]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = [s.strip() for s in raw.split(",") if s.strip()]
    if not isinstance(raw, (list, tuple, set)):
        return []
    scopes = []
    for item in raw:
        if isinstance(item, str) and item.strip() in SERVICE_SCOPES and item.strip() not in scopes:
            scopes.append(item.strip())
    return sorted(scopes)


def issue_service_identity(
    conn: sqlite3.Connection,
    *,
    name: str,
    scopes: Any,
    ttl_minutes: int,
    created_by: str,
    actor_role: str,
    region_code: str,
    max_ttl_minutes: int = 1440,
    site_codes: Any = None,
) -> dict[str, Any]:
    """Issue a scoped, expiring service identity; return the bearer token once."""
    clean_name = (name or "").strip()
    if not clean_name or len(clean_name) > 80 or not clean_name.replace("_", "").replace("-", "").isalnum():
        raise ValueError("name must be 1-80 alphanumeric/_/- characters")
    clean_scopes = _normalize_scopes(scopes)
    if not clean_scopes:
        raise ValueError(f"at least one valid scope required: {sorted(SERVICE_SCOPES)}")
    try:
        ttl = int(ttl_minutes)
    except (TypeError, ValueError):
        raise ValueError("ttl_minutes must be an integer")
    if ttl <= 0 or ttl > max(1, int(max_ttl_minutes)):
        raise ValueError(f"ttl_minutes must be between 1 and {max(1, int(max_ttl_minutes))}")

    existing = conn.execute("SELECT id FROM service_identities WHERE name = ?", (clean_name,)).fetchone()
    if existing:
        raise ValueError("service identity name already exists; revoke or rotate explicitly")

    token = SERVICE_TOKEN_PREFIX + secrets.token_urlsafe(32)
    digest = sha256_hex(token)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(minutes=ttl)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    created_at = now_iso()
    from .tenancy import TenancyError

    clean_sites: list[str] = []
    if site_codes:
        raw_sites = site_codes if isinstance(site_codes, (list, tuple, set)) else [site_codes]
        active_sites = {r["site_code"] for r in conn.execute("SELECT site_code FROM tenant_sites WHERE active = 1").fetchall()}
        clean_sites = sorted({str(c).strip().upper() for c in raw_sites if str(c).strip()})
        unknown = [c for c in clean_sites if c not in active_sites]
        if unknown:
            raise TenancyError(f"Unknown or inactive site codes: {unknown}", status=400, code="invalid_site")
    cur = conn.execute(
        """INSERT INTO service_identities
           (name, token_digest, scopes_json, expires_at, active, created_at, created_by, last_used_at, use_count, revoked_at, site_codes_json)
           VALUES (?, ?, ?, ?, 1, ?, ?, NULL, 0, NULL, ?)""",
        (clean_name, digest, json.dumps(clean_scopes), expires_at, created_at, created_by, json.dumps(clean_sites)),
    )
    identity_id = int(cur.lastrowid)
    append_audit(
        conn,
        actor=created_by,
        role=actor_role,
        action="service_identity_issued",
        resource_type="service_identity",
        resource_id=clean_name,
        region_code=region_code,
        detail={"scopes": clean_scopes, "expires_at": expires_at, "ttl_minutes": ttl, "site_codes": clean_sites},
    )
    conn.commit()
    return {
        "id": identity_id,
        "name": clean_name,
        "token": token,
        "scopes": clean_scopes,
        "expires_at": expires_at,
        "created_at": created_at,
        "site_codes": clean_sites,
        "notice": "Store this token securely; only its SHA-256 digest is retained and it is shown once.",
    }


def authenticate_service_token(
    conn: sqlite3.Connection,
    token: str,
    required_scope: str,
) -> dict[str, Any] | None:
    """Authenticate a scoped, unexpired service token and record audited use."""
    if not token or not token.startswith(SERVICE_TOKEN_PREFIX) or len(token) < 32:
        return None
    row = conn.execute(
        "SELECT * FROM service_identities WHERE token_digest = ?",
        (sha256_hex(token),),
    ).fetchone()
    if row is None or not row["active"] or row["revoked_at"]:
        return None
    expires = _parse_iso(row["expires_at"])
    if expires is None or datetime.now(timezone.utc) >= expires:
        return None
    try:
        scopes = json.loads(row["scopes_json"])
    except Exception:
        return None
    if not isinstance(scopes, list) or required_scope not in scopes:
        return None

    at = now_iso()
    conn.execute(
        "UPDATE service_identities SET last_used_at = ?, use_count = use_count + 1 WHERE id = ?",
        (at, row["id"]),
    )
    append_audit(
        conn,
        actor=f"svc:{row['name']}",
        role="service_identity",
        action="service_identity_used",
        resource_type="service_identity",
        resource_id=row["name"],
        region_code="",
        detail={"scope": required_scope, "use_count": int(row["use_count"]) + 1},
    )
    conn.commit()
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "scopes": scopes,
        "expires_at": row["expires_at"],
        "site_codes_json": row["site_codes_json"],
        "actor": f"svc:{row['name']}",
        "role": "service_identity",
    }


def revoke_service_identity(
    conn: sqlite3.Connection,
    *,
    identity_id: int,
    actor: str,
    actor_role: str,
    region_code: str,
    reason: str = "",
) -> bool:
    row = conn.execute("SELECT name, active FROM service_identities WHERE id = ?", (identity_id,)).fetchone()
    if row is None:
        return False
    now = now_iso()
    conn.execute(
        "UPDATE service_identities SET active = 0, revoked_at = ? WHERE id = ?",
        (now, identity_id),
    )
    append_audit(
        conn,
        actor=actor,
        role=actor_role,
        action="service_identity_revoked",
        resource_type="service_identity",
        resource_id=row["name"],
        region_code=region_code,
        detail={"reason": (reason or "")[:500]},
    )
    conn.commit()
    return True


def list_service_identities(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Metadata only; never returns token digests or plaintext tokens."""
    rows = conn.execute(
        """SELECT id, name, scopes_json, expires_at, active, created_at, created_by,
                  last_used_at, use_count, revoked_at
           FROM service_identities ORDER BY id DESC"""
    ).fetchall()
    out = []
    for r in rows:
        try:
            scopes = json.loads(r["scopes_json"])
        except Exception:
            scopes = []
        out.append({
            "id": r["id"],
            "name": r["name"],
            "scopes": scopes,
            "expires_at": r["expires_at"],
            "active": bool(r["active"]),
            "created_at": r["created_at"],
            "created_by": r["created_by"],
            "last_used_at": r["last_used_at"],
            "use_count": r["use_count"],
            "revoked_at": r["revoked_at"],
        })
    return out


def map_idp_groups_to_role(groups: Any, group_role_map: dict[str, str]) -> str | None:
    if not isinstance(group_role_map, dict):
        return None
    if isinstance(groups, str):
        try:
            groups = json.loads(groups)
        except Exception:
            groups = [groups]
    if not isinstance(groups, (list, tuple, set)):
        return None
    for group in groups:
        if isinstance(group, str) and group.strip() in group_role_map:
            role = str(group_role_map[group.strip()]).strip()
            if role in ROLES:
                return role
    return None


def provision_idp_user(
    conn: sqlite3.Connection,
    *,
    external_id: str,
    username: str,
    display_name: str,
    role: str | None,
    department: str,
    groups: Any,
    group_role_map: dict[str, str],
    actor: str,
    actor_role: str,
    region_code: str,
    secret: str,
    provider: str = "oidc",
    group_site_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """SCIM-style JIT/provisioning hook; maps IdP groups to strictly validated roles."""
    ext = (external_id or "").strip()
    uname = (username or "").strip()
    dname = (display_name or "").strip()
    dept = (department or "General Medicine").strip()
    mapped_role = map_idp_groups_to_role(groups, group_role_map)
    final_role = (role or "").strip() or mapped_role or ""
    if not ext or not uname or not dname or final_role not in ROLES:
        raise ValueError("external_id, username, display_name and a valid mapped role are required")
    if mapped_role and final_role != mapped_role:
        raise ValueError("requested role conflicts with IdP group→role mapping")
    ext_hash = _external_id_digest(provider, ext, secret)
    groups_list = groups if isinstance(groups, list) else ([groups] if groups else [])
    from .tenancy import TenancyError, sites_for_idp_groups

    mapped_sites = sites_for_idp_groups([str(g) for g in groups_list], group_site_map or {})
    active_sites = {r["site_code"] for r in conn.execute("SELECT site_code FROM tenant_sites WHERE active = 1").fetchall()}
    if mapped_sites:
        unknown_sites = [c for c in mapped_sites if c not in active_sites]
        if unknown_sites:
            raise TenancyError(f"IdP group mapped to unknown/inactive site(s): {unknown_sites}", status=400, code="invalid_site")
    existing = conn.execute(
        "SELECT username, active FROM users WHERE identity_provider = ? AND external_id_hash = ?",
        (provider, ext_hash),
    ).fetchone()
    action = "idp_user_updated" if existing else "idp_user_provisioned"
    if existing and existing["username"] != uname:
        raise ValueError("external_id is already bound to a different username")
    conn.execute(
        """INSERT INTO users
           (username, display_name, role, department, password_hash, active, created_at,
            identity_provider, external_id_hash, idp_groups_json, token_version)
           VALUES (?, ?, ?, ?, 'idp_managed_no_local_password', 1, ?, ?, ?, ?, 1)
           ON CONFLICT(username) DO UPDATE SET
             display_name = excluded.display_name,
             role = excluded.role,
             department = excluded.department,
             active = 1,
             identity_provider = excluded.identity_provider,
             external_id_hash = excluded.external_id_hash,
             idp_groups_json = excluded.idp_groups_json,
             token_version = token_version + 1""",
        (uname, dname, final_role, dept, now_iso(), provider, ext_hash, json.dumps(groups_list)),
    )
    append_audit(
        conn,
        actor=actor,
        role=actor_role,
        action=action,
        resource_type="user",
        resource_id=uname,
        region_code=region_code,
        detail={
            "identity_provider": provider,
            "assigned_role": final_role,
            "group_mapping_applied": bool(mapped_role),
            "group_site_mapping_applied": bool(mapped_sites),
            "site_codes": mapped_sites,
            "department": dept,
        },
    )
    if mapped_sites:
        conn.execute("DELETE FROM user_site_scopes WHERE username = ?", (uname,))
        effective_sites = mapped_sites
    else:
        # No IdP group→site mapping configured: inherit the appliance-wide active sites,
        # consistent with locally provisioned staff; explicit scopes can still be set by admins.
        effective_sites = sorted(active_sites)
    for site_code in effective_sites:
        conn.execute(
            "INSERT OR IGNORE INTO user_site_scopes (username, site_code, created_at) VALUES (?, ?, ?)",
            (uname, site_code, now_iso()),
        )
    conn.commit()
    return {
        "username": uname, "role": final_role, "provider": provider,
        "action": action, "site_codes": effective_sites,
    }


def revoke_user_sessions(
    conn: sqlite3.Connection,
    *,
    username: str,
    actor: str,
    actor_role: str,
    region_code: str,
    reason: str = "",
    all_users: bool = False,
) -> dict[str, Any]:
    """Invalidate outstanding staff JWTs by bumping users.token_version."""
    if all_users:
        cur = conn.execute("UPDATE users SET token_version = token_version + 1 WHERE active = 1")
        target = "all_active_users"
    else:
        uname = (username or "").strip()
        if not uname:
            raise ValueError("username or all_users is required")
        cur = conn.execute("UPDATE users SET token_version = token_version + 1 WHERE username = ?", (uname,))
        if cur.rowcount == 0:
            raise ValueError("user not found")
        target = uname
    append_audit(
        conn,
        actor=actor,
        role=actor_role,
        action="staff_sessions_revoked",
        resource_type="session",
        resource_id=target,
        region_code=region_code,
        detail={"reason": (reason or "")[:500], "affected_users": int(cur.rowcount)},
    )
    conn.commit()
    return {"ok": True, "target": target, "affected_users": int(cur.rowcount)}


def deprovision_idp_user(
    conn: sqlite3.Connection,
    *,
    username: str,
    actor: str,
    actor_role: str,
    region_code: str,
    reason: str = "",
) -> dict[str, Any]:
    """JML leaver hook: deactivate account and immediately revoke its JWT sessions."""
    uname = (username or "").strip()
    row = conn.execute("SELECT username, active FROM users WHERE username = ?", (uname,)).fetchone()
    if row is None:
        raise ValueError("user not found")
    now = now_iso()
    conn.execute(
        "UPDATE users SET active = 0, token_version = token_version + 1, idp_deprovisioned_at = ? WHERE username = ?",
        (now, uname),
    )
    append_audit(
        conn,
        actor=actor,
        role=actor_role,
        action="idp_user_deprovisioned",
        resource_type="user",
        resource_id=uname,
        region_code=region_code,
        detail={"reason": (reason or "")[:500], "sessions_revoked": True},
    )
    conn.commit()
    return {"ok": True, "username": uname, "active": False, "sessions_revoked": True}


def compute_identity_evidence(cfg: dict[str, Any], conn: sqlite3.Connection) -> dict[str, Any]:
    """Aggregate, PHI-free identity evidence; never claims live SSO/SCIM/VAPT."""
    users = conn.execute(
        "SELECT COUNT(*) AS total, SUM(CASE WHEN active = 1 THEN 1 ELSE 0 END) AS active, "
        "SUM(CASE WHEN identity_provider != 'local' THEN 1 ELSE 0 END) AS idp_managed "
        "FROM users"
    ).fetchone()
    svc = conn.execute(
        "SELECT COUNT(*) AS total, SUM(CASE WHEN active = 1 THEN 1 ELSE 0 END) AS active, "
        "SUM(CASE WHEN active = 1 AND expires_at < ? THEN 1 ELSE 0 END) AS expired "
        "FROM service_identities",
        (now_iso(),),
    ).fetchone()
    group_map = cfg.get("IDP_GROUP_ROLE_MAP") or {}
    sso_enabled = bool(cfg.get("SSO_ENABLED"))
    sso_provider = str(cfg.get("SSO_PROVIDER") or "").strip().lower()
    scim_enabled = bool(cfg.get("SCIM_ENABLED"))
    sso_config_ready = (
        sso_enabled
        and sso_provider in {"oidc", "saml"}
        and bool(str(cfg.get("SSO_ISSUER") or "").strip())
        and bool(str(cfg.get("SSO_CLIENT_ID") or "").strip())
    )
    checks = [
        {
            "id": "identity_local_auth_available",
            "label": "Local scrypt staff authentication remains available",
            "ok": True,
            "detail": (
                "Local scrypt password login (upgrading legacy PBKDF2 hashes on sign-in) and scope-bound "
                "JWT session issuance remain the default fallback; no external IdP is required to operate."
            ),
        },
        {
            "id": "identity_session_revocation",
            "label": "Staff JWT session revocation control implemented",
            "ok": True,
            "detail": "token_version claim is verified on every request and can be bumped per user or globally by admins.",
        },
        {
            "id": "identity_service_scopes",
            "label": "Service identities are scoped, expiring, hashed, and audited",
            "ok": True,
            "detail": (
                f"Allowed scopes: {sorted(SERVICE_SCOPES)}; only agents:run is honoured, cannot decide proposals or access admin endpoints; "
                f"TTL capped at {cfg.get('SERVICE_IDENTITY_TTL_MINUTES', 60)} minutes."
            ),
        },
        {
            "id": "identity_idp_config_honest",
            "label": "SSO/SCIM config flags do not claim live federation",
            "ok": not (sso_enabled and not sso_config_ready),
            "detail": (
                "SSO/SCIM flags are recorded for planning only; no OIDC/SAML protocol exchange, MFA enforcement, or SCIM 2.0 endpoint is active."
                if not sso_enabled and not scim_enabled
                else (
                    "SSO enabled flag set but provider/issuer/client_id incomplete; federation is not active."
                    if not sso_config_ready
                    else "SSO/SCIM flags set for planning; no live IdP federation or protocol exchange is implemented in this release."
                )
            ),
        },
    ]
    return {
        "local_auth_intact": True,
        "service_identities": {
            "total": int(svc["total"] or 0),
            "active": int(svc["active"] or 0),
            "expired": int(svc["expired"] or 0),
            "allowed_scopes": sorted(SERVICE_SCOPES),
        },
        "users": {
            "total": int(users["total"] or 0),
            "active": int(users["active"] or 0),
            "idp_managed": int(users["idp_managed"] or 0),
        },
        "idp_config": {
            "sso_enabled": sso_enabled,
            "sso_provider": sso_provider,
            "sso_config_ready": bool(sso_config_ready),
            "mfa_required_configured": bool(cfg.get("MFA_REQUIRED")),
            "scim_enabled_flag": scim_enabled,
            "group_role_mapping_count": len(group_map) if isinstance(group_map, dict) else 0,
        },
        "checks": checks,
        "limits": (
            "In-app identity lifecycle hooks and scoped service identities only. No OIDC/SAML federation, MFA enforcement, "
            "live SCIM 2.0 endpoint, external IdP test, or independent IGA assurance; sso_scim remains not_yet_evidenced."
        ),
    }


def identity_audit_csv(conn: sqlite3.Connection, limit: int = 1000) -> str:
    """IGA/JML-oriented audit export: identity metadata only, no PHI/secrets."""
    placeholders = ",".join("?" for _ in IDENTITY_AUDIT_ACTIONS)
    rows = conn.execute(
        f"""SELECT at, actor, role, action, resource_type, resource_id, region_code
            FROM audit_log WHERE action IN ({placeholders}) ORDER BY id DESC LIMIT ?""",
        (*sorted(IDENTITY_AUDIT_ACTIONS), max(1, min(int(limit), 10000))),
    ).fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["at", "actor", "role", "action", "resource_type", "resource_id", "region_code"])
    for r in rows:
        w.writerow([r[k] or "" for k in ("at", "actor", "role", "action", "resource_type", "resource_id", "region_code")])
    return out.getvalue()
