"""G-24 — Named contribution-to-asset attribution (human attestation only).

Attribution records *who authored which clinical rule / knowledge asset* so
governance can trace provenance and discuss contributor recognition. This module
does **not** compute royalties, allocate money, assert intellectual-property
ownership, or create enforceable reward entitlements. All payouts remain a
separate human-gated workflow (G-25).
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from .db import now_iso
from .security import append_audit

ASSET_TYPES = frozenset({"clinical_rule", "knowledge_article", "curriculum_item", "toolkit_calculator"})
CONTRIBUTION_KINDS = frozenset({"authored", "co_authored", "reviewed", "translated"})
NOTICE = (
    "Provenance attribution record only. Not an IP ownership determination, "
    "royalty calculation, employment or contractor entitlement, or payment "
    "authorisation. Reward discussion requires separate named human governance "
    "approval (G-25) and conflict-of-interest disclosure."
)


class AttributionError(ValueError):
    def __init__(self, message: str, *, code: str = "bad_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _clean(value: Any, limit: int = 300) -> str:
    return str(value or "").strip()[:limit]


def _ack(value: Any) -> bool:
    return value is True or str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _public(row) -> dict[str, Any]:
    return {
        "attribution_uid": row["attribution_uid"],
        "asset_type": row["asset_type"],
        "asset_id": row["asset_id"],
        "contributor_name": row["contributor_name"],
        "contributor_role": row["contributor_role"],
        "contribution_kind": row["contribution_kind"],
        "authored_at": row["authored_at"],
        "statement": row["statement"],
        "attestation": bool(row["attestation"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "notice": NOTICE,
    }


def record_attribution(
    conn: sqlite3.Connection, *, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    """Record a named human's authored/reviewed contribution to a non-PHI asset."""
    if role not in {"admin", "coordinator", "clinician", "pharmacist"}:
        raise AttributionError("Only named staff may record attributions.", status=403)
    asset_type = str(payload.get("asset_type") or "").strip()
    asset_id = _clean(payload.get("asset_id"), 120)
    contributor_name = _clean(payload.get("contributor_name"), 120)
    contributor_role = _clean(payload.get("contributor_role"), 120)
    contribution_kind = str(payload.get("contribution_kind") or "").strip()
    authored_at = _clean(payload.get("authored_at"), 40) or now_iso()
    statement = _clean(payload.get("statement"), 1000)
    if asset_type not in ASSET_TYPES:
        raise AttributionError("Unknown asset_type.")
    if not asset_id or not contributor_name or not contributor_role:
        raise AttributionError("asset_id, contributor_name and contributor_role are required.")
    if contribution_kind not in CONTRIBUTION_KINDS:
        raise AttributionError("Unknown contribution_kind.")
    if not _ack(payload.get("attestation")):
        raise AttributionError(
            "Explicit human attestation of authorship/contribution is required.",
            code="attestation_required", status=403,
        )

    uid = "atr_" + uuid.uuid4().hex[:16]
    conn.execute(
        """INSERT INTO contribution_attributions
           (attribution_uid, asset_type, asset_id, contributor_name, contributor_role,
            contribution_kind, authored_at, statement, attestation, created_by, created_role, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
        (uid, asset_type, asset_id, contributor_name, contributor_role,
         contribution_kind, authored_at, statement, actor, role, now_iso()),
    )
    # PHI-free and contributor-name-free audit detail.
    append_audit(
        conn, actor=actor, role=role, action="contribution_attribution_recorded",
        resource_type="contribution_attribution", resource_id=uid,
        region_code=region_code,
        detail={"asset_type": asset_type, "contribution_kind": contribution_kind, "reward_entitlement": False},
    )
    return get_attribution(conn, uid)


def get_attribution(conn: sqlite3.Connection, uid: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM contribution_attributions WHERE attribution_uid = ?", (uid,)
    ).fetchone()
    if not row:
        raise AttributionError("Attribution not found.", code="not_found", status=404)
    return _public(row)


def list_attributions(
    conn: sqlite3.Connection, *, asset_type: str = "", asset_id: str = "", limit: int = 50
) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 50), 200))
    clauses, params = [], []
    if asset_type:
        clauses.append("asset_type = ?")
        params.append(asset_type)
    if asset_id:
        clauses.append("asset_id = ?")
        params.append(asset_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM contribution_attributions{where} ORDER BY created_at DESC, rowid DESC LIMIT ?",
        (*params, limit),
    ).fetchall()
    return [_public(r) for r in rows]


def attribution_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    by_type = {
        str(r["asset_type"]): int(r["n"])
        for r in conn.execute(
            "SELECT asset_type, COUNT(*) AS n FROM contribution_attributions GROUP BY asset_type ORDER BY asset_type"
        ).fetchall()
    }
    return {
        "version": "attribution-v1",
        "by_asset_type": by_type,
        "total": sum(by_type.values()),
        "reward_entitlement": False,
        "phi_free": True,
        "notice": NOTICE,
    }
