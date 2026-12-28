"""G-22 — Institutional relationship CRM (business-contact-only, strictly no PHI).

Tracks *which door was knocked*: ministry/agency/hospital-group/hospital account
hierarchy, programme membership and engagement stage, and links to existing
business-contact demo leads. It never reads or writes clinical tables, never
stores patient identifiers, and never exports contact names/emails/phones in
aggregate views.
"""

from __future__ import annotations

import csv
import io
import re
import sqlite3
import uuid
from typing import Any

from .db import now_iso
from .security import append_audit

ACCOUNT_TYPES = frozenset({"ministry", "agency", "hospital_group", "hospital", "clinic_network"})
PROGRAMME_STAGES = frozenset({
    "discovery", "scoped_demo", "shadow_diagnostic", "pilot_governance",
    "procurement", "contracted", "paused", "closed",
})

CODE_LIKE_RE = re.compile(r"\b[A-Z]{2,5}\d{2,6}\b")
LONG_DIGITS_RE = re.compile(r"\d{6,}")

CRM_NOTICE = (
    "Institutional relationship bookkeeping only: business-contact account hierarchy, "
    "programme stages and aggregate lead counts. No PHI, no patient-derived payloads, "
    "no individual clinician rankings, and no clinical actions."
)


class CRMError(Exception):
    def __init__(self, message: str, *, code: str = "crm_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _clean(value: Any, limit: int = 200) -> str:
    return str(value or "").strip()[:limit]


def _validate_non_phi_note(note: str, conn: sqlite3.Connection) -> str:
    clean = _clean(note, 500)
    if CODE_LIKE_RE.search(clean) or LONG_DIGITS_RE.search(clean):
        raise CRMError("note appears to contain an identifier; use only non-PHI business text", code="potential_identifier_in_note")
    upper = clean.upper()
    for row in conn.execute("SELECT code FROM patients").fetchall():
        if row["code"] and row["code"].upper() in upper:
            raise CRMError("note contains a participant code; use only non-PHI business text", code="potential_phi_in_note")
    return clean


def _validate_parent(conn: sqlite3.Connection, parent_uid: str, *, self_uid: str = "") -> str:
    parent = str(parent_uid or "").strip()
    if not parent:
        return ""
    if parent == self_uid:
        raise CRMError("account cannot be its own parent", code="invalid_parent")
    seen = {self_uid} if self_uid else set()
    cur = parent
    for _ in range(20):
        if cur in seen:
            raise CRMError("parent hierarchy contains a cycle", code="parent_cycle")
        seen.add(cur)
        row = conn.execute("SELECT parent_uid FROM institutional_accounts WHERE account_uid = ?", (cur,)).fetchone()
        if not row:
            raise CRMError("parent account not found", code="parent_not_found", status=404)
        if not row["parent_uid"]:
            return parent
        cur = row["parent_uid"]
    raise CRMError("parent hierarchy too deep", code="parent_depth_exceeded")


def create_account(
    conn: sqlite3.Connection,
    *,
    name: str,
    account_type: str,
    parent_uid: str = "",
    country_code: str = "",
    owner_team: str = "",
    notes: str = "",
    created_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    clean_name = _clean(name, 160)
    clean_type = str(account_type or "").strip().lower()
    if len(clean_name) < 2:
        raise CRMError("account name is required", code="invalid_name")
    if clean_type not in ACCOUNT_TYPES:
        raise CRMError("invalid account_type", code="invalid_account_type")
    clean_parent = _validate_parent(conn, parent_uid)
    clean_country = _clean(country_code, 8).upper()
    clean_owner = _clean(owner_team, 80)
    clean_notes = _validate_non_phi_note(notes, conn)
    uid = f"ACCT-{uuid.uuid4().hex[:10].upper()}"
    ts = now_iso()
    conn.execute(
        """INSERT INTO institutional_accounts
           (account_uid, name, account_type, parent_uid, country_code, owner_team, notes, created_by, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (uid, clean_name, clean_type, clean_parent or None, clean_country, clean_owner, clean_notes, created_by, ts, ts),
    )
    append_audit(
        conn,
        actor=created_by,
        role="admin",
        action="institutional_account_created",
        resource_type="institutional_account",
        resource_id=uid,
        region_code=region_code,
        detail={"name": clean_name, "account_type": clean_type, "parent_uid": clean_parent},
    )
    return {
        "account_uid": uid,
        "name": clean_name,
        "account_type": clean_type,
        "parent_uid": clean_parent or None,
        "country_code": clean_country,
        "owner_team": clean_owner,
        "created_at": ts,
    }


def get_account(conn: sqlite3.Connection, account_uid: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM institutional_accounts WHERE account_uid = ?", (account_uid,)).fetchone()
    return dict(row) if row else None


def update_account(
    conn: sqlite3.Connection,
    *,
    account_uid: str,
    owner_team: str | None = None,
    notes: str | None = None,
    parent_uid: str | None = None,
    updated_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    existing = get_account(conn, account_uid)
    if not existing:
        raise CRMError("account not found", code="account_not_found", status=404)
    new_owner = _clean(owner_team, 80) if owner_team is not None else existing["owner_team"]
    new_notes = _validate_non_phi_note(notes, conn) if notes is not None else existing["notes"]
    new_parent = _validate_parent(conn, parent_uid, self_uid=account_uid) if parent_uid is not None else (existing["parent_uid"] or "")
    ts = now_iso()
    conn.execute(
        """UPDATE institutional_accounts
           SET owner_team = ?, notes = ?, parent_uid = ?, updated_at = ?
           WHERE account_uid = ?""",
        (new_owner, new_notes, new_parent or None, ts, account_uid),
    )
    append_audit(
        conn,
        actor=updated_by,
        role="admin",
        action="institutional_account_updated",
        resource_type="institutional_account",
        resource_id=account_uid,
        region_code=region_code,
        detail={"owner_team": new_owner, "parent_uid": new_parent, "notes_changed": notes is not None},
    )
    return {
        "account_uid": account_uid,
        "owner_team": new_owner,
        "parent_uid": new_parent or None,
        "updated_at": ts,
    }


def create_programme(
    conn: sqlite3.Connection,
    *,
    account_uid: str,
    name: str,
    stage: str,
    owner: str = "",
    notes: str = "",
    created_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    if not get_account(conn, account_uid):
        raise CRMError("account not found", code="account_not_found", status=404)
    clean_name = _clean(name, 160)
    clean_stage = str(stage or "").strip().lower()
    if len(clean_name) < 2:
        raise CRMError("programme name is required", code="invalid_name")
    if clean_stage not in PROGRAMME_STAGES:
        raise CRMError("invalid programme stage", code="invalid_stage")
    clean_owner = _clean(owner, 80)
    clean_notes = _validate_non_phi_note(notes, conn)
    uid = f"PROG-{uuid.uuid4().hex[:10].upper()}"
    ts = now_iso()
    conn.execute(
        """INSERT INTO institutional_programmes
           (programme_uid, account_uid, name, stage, owner, notes, created_by, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (uid, account_uid, clean_name, clean_stage, clean_owner, clean_notes, created_by, ts, ts),
    )
    append_audit(
        conn,
        actor=created_by,
        role="admin",
        action="institutional_programme_created",
        resource_type="institutional_programme",
        resource_id=uid,
        region_code=region_code,
        detail={"account_uid": account_uid, "name": clean_name, "stage": clean_stage},
    )
    return {
        "programme_uid": uid,
        "account_uid": account_uid,
        "name": clean_name,
        "stage": clean_stage,
        "owner": clean_owner,
        "created_at": ts,
    }


def update_programme_stage(
    conn: sqlite3.Connection,
    *,
    programme_uid: str,
    stage: str,
    note: str = "",
    updated_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM institutional_programmes WHERE programme_uid = ?", (programme_uid,)).fetchone()
    if not row:
        raise CRMError("programme not found", code="programme_not_found", status=404)
    clean_stage = str(stage or "").strip().lower()
    if clean_stage not in PROGRAMME_STAGES:
        raise CRMError("invalid programme stage", code="invalid_stage")
    clean_note = _validate_non_phi_note(note, conn)
    ts = now_iso()
    conn.execute(
        "UPDATE institutional_programmes SET stage = ?, updated_at = ? WHERE programme_uid = ?",
        (clean_stage, ts, programme_uid),
    )
    append_audit(
        conn,
        actor=updated_by,
        role="admin",
        action="institutional_programme_stage_changed",
        resource_type="institutional_programme",
        resource_id=programme_uid,
        region_code=region_code,
        detail={
            "account_uid": row["account_uid"],
            "from_stage": row["stage"],
            "to_stage": clean_stage,
            "note": clean_note,
        },
    )
    return {
        "programme_uid": programme_uid,
        "account_uid": row["account_uid"],
        "from_stage": row["stage"],
        "stage": clean_stage,
        "updated_at": ts,
    }


def link_lead(
    conn: sqlite3.Connection,
    *,
    account_uid: str,
    lead_uid: str,
    linked_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    if not get_account(conn, account_uid):
        raise CRMError("account not found", code="account_not_found", status=404)
    clean_lead = str(lead_uid or "").strip().upper()
    if not conn.execute("SELECT 1 FROM sales_leads WHERE lead_uid = ?", (clean_lead,)).fetchone():
        raise CRMError("lead not found", code="lead_not_found", status=404)
    ts = now_iso()
    cur = conn.execute(
        "INSERT OR IGNORE INTO institutional_lead_links (account_uid, lead_uid, linked_by, created_at) VALUES (?, ?, ?, ?)",
        (account_uid, clean_lead, linked_by, ts),
    )
    if cur.rowcount:
        append_audit(
            conn,
            actor=linked_by,
            role="admin",
            action="institutional_lead_linked",
            resource_type="institutional_account",
            resource_id=account_uid,
            region_code=region_code,
            detail={"lead_uid": clean_lead, "linked": True},
        )
    return {"account_uid": account_uid, "lead_uid": clean_lead, "linked": bool(cur.rowcount)}


def _account_summary(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    uid = row["account_uid"]
    prog_rows = conn.execute(
        "SELECT stage, COUNT(*) AS n FROM institutional_programmes WHERE account_uid = ? GROUP BY stage",
        (uid,),
    ).fetchall()
    return {
        "account_uid": uid,
        "name": row["name"],
        "account_type": row["account_type"],
        "parent_uid": row["parent_uid"] or None,
        "country_code": row["country_code"],
        "owner_team": row["owner_team"],
        "child_accounts": conn.execute(
            "SELECT COUNT(*) FROM institutional_accounts WHERE parent_uid = ?", (uid,)
        ).fetchone()[0],
        "programme_count": sum(r["n"] for r in prog_rows),
        "programmes_by_stage": {r["stage"]: r["n"] for r in prog_rows},
        "linked_lead_count": conn.execute(
            "SELECT COUNT(*) FROM institutional_lead_links WHERE account_uid = ?", (uid,)
        ).fetchone()[0],
        "created_at": row["created_at"],
    }


def list_accounts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM institutional_accounts ORDER BY created_at ASC").fetchall()
    return [_account_summary(conn, r) for r in rows]


def list_programmes(conn: sqlite3.Connection, *, account_uid: str = "") -> list[dict[str, Any]]:
    if account_uid:
        rows = conn.execute(
            "SELECT programme_uid, account_uid, name, stage, owner, created_at, updated_at "
            "FROM institutional_programmes WHERE account_uid = ? ORDER BY created_at ASC",
            (account_uid,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT programme_uid, account_uid, name, stage, owner, created_at, updated_at "
            "FROM institutional_programmes ORDER BY created_at ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def crm_hierarchy_report(conn: sqlite3.Connection) -> dict[str, Any]:
    """PHI-free account hierarchy + stage rollup (no contact details or free-text notes)."""
    accounts = list_accounts(conn)
    by_parent: dict[str | None, list[dict[str, Any]]] = {}
    for a in accounts:
        by_parent.setdefault(a["parent_uid"], []).append(a)

    def build(parent: str | None, depth: int = 0) -> list[dict[str, Any]]:
        if depth > 20:
            return []
        nodes = []
        for a in by_parent.get(parent, []):
            nodes.append({
                "account_uid": a["account_uid"],
                "name": a["name"],
                "account_type": a["account_type"],
                "country_code": a["country_code"],
                "programmes_by_stage": a["programmes_by_stage"],
                "linked_lead_count": a["linked_lead_count"],
                "children": build(a["account_uid"], depth + 1),
            })
        return nodes

    stage_counts: dict[str, int] = {}
    for p in list_programmes(conn):
        stage_counts[p["stage"]] = stage_counts.get(p["stage"], 0) + 1
    return {
        "accounts_total": len(accounts),
        "accounts_by_type": {t: sum(1 for a in accounts if a["account_type"] == t) for t in sorted(ACCOUNT_TYPES)},
        "programmes_total": sum(stage_counts.values()),
        "programmes_by_stage": stage_counts,
        "linked_leads_total": conn.execute("SELECT COUNT(*) FROM institutional_lead_links").fetchone()[0],
        "tree": build(None),
        "phi_free": True,
        "notice": CRM_NOTICE,
    }


def crm_accounts_csv(conn: sqlite3.Connection) -> str:
    """Minimum-necessary PHI-free aggregate export (no contact details or notes)."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["account_uid", "name", "account_type", "parent_uid", "country_code", "programme_count", "linked_lead_count"])
    for a in list_accounts(conn):
        w.writerow([
            a["account_uid"], a["name"], a["account_type"], a["parent_uid"] or "",
            a["country_code"], a["programme_count"], a["linked_lead_count"],
        ])
    w.writerow(["notice", "phi_free", "true", "", "", "", CRM_NOTICE])
    return out.getvalue()
