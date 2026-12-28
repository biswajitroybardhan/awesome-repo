"""N-08 — Operator-declared outage / continuity mode with auditable reconciliation.

Safety boundary:
- Declaring an outage pauses *all* mutating clinical endpoints (via the before-request
  guard in ``app.py``); only login and explicit continuity bookkeeping remain writable.
- Staff may record PHI-free paper-fallback markers (category, count, site, short
  operational note) to evidence work done on paper. Markers are **not** clinical
  actions, do not update clinical tables, and never auto-replay on reconnect.
- Reconnect requires an admin to resolve the outage only after every marker has an
  explicit human reconciliation decision (``reconciled_human_review`` or
  ``discarded_by_human``) with a reviewer note. Every step is appended to the
  hash-chained audit log.
- This is a degraded-operations bookkeeping control. It is **not** HA, failover,
  offline EMR synchronisation, DR restore evidence, or clinical validation, and it
  does not promote ``ha_dr`` in ``/api/admin/readiness``.
"""

from __future__ import annotations

import re
import sqlite3
import uuid
from typing import Any

from .db import now_iso
from .security import append_audit

OUTAGE_NOTICE = (
    "Operator-declared outage: clinical writes, ingest, booking, ordering, dispensing "
    "and proposal decisions are paused. Follow the site's paper-fallback procedure and "
    "record PHI-free markers; no action is auto-replayed on reconnect."
)
CONTINUITY_NOTICE = (
    "Continuity bookkeeping only: paper-fallback markers and human reconciliation "
    "records are not clinical actions, not HA/failover, not DR restore evidence, "
    "and do not validate clinical outcomes."
)

PAPER_CATEGORIES = frozenset({
    "paper_medication_administration",
    "paper_clinical_order",
    "paper_lab_or_radiology_request",
    "paper_consent_capture",
    "paper_appointment_request",
    "paper_vitals_charting",
    "paper_other_non_clinical",
})

RECONCILIATION_DECISIONS = frozenset({
    "reconciled_human_review",
    "discarded_by_human",
})

CODE_LIKE_RE = re.compile(r"\b[A-Z]{2,5}\d{2,6}\b")
LONG_DIGITS_RE = re.compile(r"\d{6,}")
SITE_CODE_RE = re.compile(r"^[A-Z0-9_-]{1,24}$")


class ContinuityError(Exception):
    def __init__(self, message: str, *, status: int = 400, code: str = "continuity_error"):
        super().__init__(message)
        self.status = status
        self.code = code


def _clean(value: Any, limit: int = 300) -> str:
    return str(value or "").strip()[:limit]


def _validate_non_phi_note(note: str, conn: sqlite3.Connection) -> str:
    clean = _clean(note, 300)
    if CODE_LIKE_RE.search(clean) or LONG_DIGITS_RE.search(clean):
        raise ContinuityError(
            "note appears to contain an identifier or long digit run; record only non-PHI operational text",
            status=400,
            code="potential_identifier_in_note",
        )
    known = [r["code"] for r in conn.execute("SELECT code FROM patients").fetchall()]
    upper = clean.upper()
    for code in known:
        if code and code.upper() in upper:
            raise ContinuityError(
                "note contains a known participant code; store only non-PHI operational text",
                status=400,
                code="potential_phi_in_note",
            )
    return clean


def _validate_site_code(site_code: str) -> str:
    clean = str(site_code or "").strip().upper()
    if clean and not SITE_CODE_RE.match(clean):
        raise ContinuityError("invalid site_code", status=400, code="invalid_site_code")
    return clean


def get_active_outage(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM continuity_outages WHERE status = 'active' ORDER BY started_at DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def get_outage(conn: sqlite3.Connection, outage_uid: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM continuity_outages WHERE outage_uid = ?", (outage_uid,)).fetchone()
    return dict(row) if row else None


def _outage_counts(conn: sqlite3.Connection, outage_uid: str) -> dict[str, int]:
    rows = conn.execute(
        "SELECT reconciliation_status, COUNT(*) AS n FROM continuity_paper_markers WHERE outage_uid = ? GROUP BY reconciliation_status",
        (outage_uid,),
    ).fetchall()
    counts = {"total": 0, "pending": 0, "reconciled_human_review": 0, "discarded_by_human": 0}
    for r in rows:
        counts[r["reconciliation_status"]] = r["n"]
        counts["total"] += r["n"]
    return counts


def _outage_summary(conn: sqlite3.Connection, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "outage_uid": row["outage_uid"],
        "status": row["status"],
        "reason": row["reason"],
        "site_code": row["site_code"],
        "declared_by": row["declared_by"],
        "started_at": row["started_at"],
        "resolved_at": row["resolved_at"],
        "resolved_by": row["resolved_by"],
        "resolution_note": row["resolution_note"],
        "marker_counts": _outage_counts(conn, row["outage_uid"]),
    }


def declare_outage(
    conn: sqlite3.Connection,
    *,
    reason: str,
    site_code: str = "",
    declared_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    if get_active_outage(conn):
        raise ContinuityError("an outage is already active", status=409, code="outage_already_active")
    clean_reason = _clean(reason, 300)
    if len(clean_reason) < 8:
        raise ContinuityError("reason must be at least 8 characters", status=400, code="invalid_reason")
    clean_site = _validate_site_code(site_code)
    clean_note = _validate_non_phi_note(clean_reason, conn)
    uid = f"OUT-{uuid.uuid4().hex[:10].upper()}"
    ts = now_iso()
    conn.execute(
        """INSERT INTO continuity_outages
           (outage_uid, status, reason, site_code, declared_by, started_at, resolved_at, resolved_by, resolution_note)
           VALUES (?, 'active', ?, ?, ?, ?, NULL, NULL, NULL)""",
        (uid, clean_note, clean_site, declared_by, ts),
    )
    append_audit(
        conn,
        actor=declared_by,
        role="admin",
        action="continuity_outage_declared",
        resource_type="continuity_outage",
        resource_id=uid,
        region_code=region_code,
        detail={"reason": clean_note, "site_code": clean_site, "notice": OUTAGE_NOTICE},
    )
    return _outage_summary(conn, dict(get_outage(conn, uid)))


def log_paper_marker(
    conn: sqlite3.Connection,
    *,
    outage_uid: str,
    category: str,
    site_code: str = "",
    count: int = 1,
    note: str = "",
    recorded_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    outage = get_outage(conn, outage_uid)
    if not outage:
        raise ContinuityError("outage not found", status=404, code="outage_not_found")
    if outage["status"] != "active":
        raise ContinuityError("cannot log markers for a resolved outage", status=409, code="outage_resolved")
    clean_category = str(category or "").strip()
    if clean_category not in PAPER_CATEGORIES:
        raise ContinuityError("invalid paper-fallback category", status=400, code="invalid_category")
    clean_site = _validate_site_code(site_code) or outage["site_code"]
    try:
        qty = int(count)
    except (TypeError, ValueError) as exc:
        raise ContinuityError("count must be an integer", status=400, code="invalid_count") from exc
    if qty < 1 or qty > 500:
        raise ContinuityError("count must be between 1 and 500", status=400, code="invalid_count")
    clean_note = _validate_non_phi_note(note, conn)
    uid = f"PMARK-{uuid.uuid4().hex[:10].upper()}"
    ts = now_iso()
    conn.execute(
        """INSERT INTO continuity_paper_markers
           (marker_uid, outage_uid, category, site_code, count, note, recorded_by, created_at,
            reconciliation_status, reconciled_by, reconciliation_note, reconciled_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, NULL)""",
        (uid, outage_uid, clean_category, clean_site, qty, clean_note, recorded_by, ts),
    )
    append_audit(
        conn,
        actor=recorded_by,
        role="continuity_operator",
        action="continuity_paper_marker_recorded",
        resource_type="continuity_paper_marker",
        resource_id=uid,
        region_code=region_code,
        detail={"outage_uid": outage_uid, "category": clean_category, "site_code": clean_site, "count": qty},
    )
    return {
        "marker_uid": uid,
        "outage_uid": outage_uid,
        "category": clean_category,
        "site_code": clean_site,
        "count": qty,
        "recorded_by": recorded_by,
        "created_at": ts,
        "reconciliation_status": "pending",
        "clinical_actions": 0,
    }


def reconcile_marker(
    conn: sqlite3.Connection,
    *,
    outage_uid: str,
    marker_uid: str,
    decision: str,
    note: str,
    reviewer: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM continuity_paper_markers WHERE marker_uid = ? AND outage_uid = ?",
        (marker_uid, outage_uid),
    ).fetchone()
    if not row:
        raise ContinuityError("marker not found", status=404, code="marker_not_found")
    if row["reconciliation_status"] != "pending":
        raise ContinuityError("marker already reconciled", status=409, code="marker_already_reconciled")
    clean_decision = str(decision or "").strip()
    if clean_decision not in RECONCILIATION_DECISIONS:
        raise ContinuityError("invalid reconciliation decision", status=400, code="invalid_decision")
    clean_note = _validate_non_phi_note(note, conn)
    if len(clean_note) < 5:
        raise ContinuityError("reconciliation note must be at least 5 characters", status=400, code="invalid_note")
    ts = now_iso()
    conn.execute(
        """UPDATE continuity_paper_markers
           SET reconciliation_status = ?, reconciled_by = ?, reconciliation_note = ?, reconciled_at = ?
           WHERE marker_uid = ?""",
        (clean_decision, reviewer, clean_note, ts, marker_uid),
    )
    append_audit(
        conn,
        actor=reviewer,
        role="coordinator",
        action="continuity_marker_reconciled",
        resource_type="continuity_paper_marker",
        resource_id=marker_uid,
        region_code=region_code,
        detail={
            "outage_uid": outage_uid,
            "category": row["category"],
            "count": row["count"],
            "decision": clean_decision,
            "reviewer_note": clean_note,
            "clinical_actions": 0,
        },
    )
    return {
        "marker_uid": marker_uid,
        "outage_uid": outage_uid,
        "reconciliation_status": clean_decision,
        "reconciled_by": reviewer,
        "reconciled_at": ts,
        "clinical_actions": 0,
    }


def resolve_outage(
    conn: sqlite3.Connection,
    *,
    outage_uid: str,
    resolution_note: str,
    resolved_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    outage = get_outage(conn, outage_uid)
    if not outage:
        raise ContinuityError("outage not found", status=404, code="outage_not_found")
    if outage["status"] != "active":
        raise ContinuityError("outage already resolved", status=409, code="outage_resolved")
    counts = _outage_counts(conn, outage_uid)
    if counts["pending"] > 0:
        raise ContinuityError(
            f"reconcile all {counts['pending']} pending paper-fallback markers before resolving",
            status=409,
            code="pending_reconciliation",
        )
    clean_note = _validate_non_phi_note(resolution_note, conn)
    if len(clean_note) < 5:
        raise ContinuityError("resolution note must be at least 5 characters", status=400, code="invalid_note")
    ts = now_iso()
    conn.execute(
        """UPDATE continuity_outages
           SET status = 'resolved', resolved_at = ?, resolved_by = ?, resolution_note = ?
           WHERE outage_uid = ?""",
        (ts, resolved_by, clean_note, outage_uid),
    )
    append_audit(
        conn,
        actor=resolved_by,
        role="admin",
        action="continuity_outage_resolved",
        resource_type="continuity_outage",
        resource_id=outage_uid,
        region_code=region_code,
        detail={
            "resolution_note": clean_note,
            "marker_counts": counts,
            "reconnected": True,
            "clinical_actions_auto_replayed": 0,
        },
    )
    return _outage_summary(conn, dict(get_outage(conn, outage_uid)))


def outage_reconciliation_report(conn: sqlite3.Connection, outage_uid: str) -> dict[str, Any]:
    """PHI-free reconnect reconciliation checklist for committee review."""
    outage = get_outage(conn, outage_uid)
    if not outage:
        raise ContinuityError("outage not found", status=404, code="outage_not_found")
    # Free-text notes are deliberately excluded from the export to stay minimum-necessary.
    markers = [
        {
            "marker_uid": r["marker_uid"],
            "category": r["category"],
            "site_code": r["site_code"],
            "count": r["count"],
            "recorded_by": r["recorded_by"],
            "created_at": r["created_at"],
            "reconciliation_status": r["reconciliation_status"],
            "reconciled_by": r["reconciled_by"],
            "reconciled_at": r["reconciled_at"],
        }
        for r in conn.execute(
            "SELECT * FROM continuity_paper_markers WHERE outage_uid = ? ORDER BY created_at ASC",
            (outage_uid,),
        ).fetchall()
    ]
    return {
        "outage": {
            "outage_uid": outage["outage_uid"],
            "status": outage["status"],
            "reason": outage["reason"],
            "site_code": outage["site_code"],
            "declared_by": outage["declared_by"],
            "started_at": outage["started_at"],
            "resolved_at": outage["resolved_at"],
            "resolved_by": outage["resolved_by"],
        },
        "marker_counts": _outage_counts(conn, outage_uid),
        "markers": markers,
        "clinical_actions_auto_replayed": 0,
        "phi_free": True,
        "notice": CONTINUITY_NOTICE,
        "outage_notice": OUTAGE_NOTICE,
    }


def continuity_status(conn: sqlite3.Connection) -> dict[str, Any]:
    active = get_active_outage(conn)
    counts = _outage_counts(conn, active["outage_uid"]) if active else {"total": 0, "pending": 0}
    return {
        "outage_active": bool(active),
        "outage": _outage_summary(conn, active) if active else None,
        "pending_paper_markers": counts["pending"],
        "clinical_actions_during_outage": 0,
        "clinical_actions_auto_replayed": 0,
        "notice": OUTAGE_NOTICE if active else CONTINUITY_NOTICE,
    }
