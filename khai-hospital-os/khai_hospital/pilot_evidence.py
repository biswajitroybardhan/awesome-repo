"""G-12 — PHI-free baseline/endline pilot snapshots and comparator deltas.

Stores only the aggregate operational KPIs produced by
``compute_pilot_outcome_report``; no patient codes, clinical notes, rationale
text or individual clinician identifiers are persisted or exported. A
comparison is an observational operational signal, not a controlled clinical
study, risk-adjusted outcome analysis, or validation of clinical efficacy.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import uuid
from typing import Any

from .agents import compute_pilot_outcome_report
from .db import now_iso
from .security import append_audit

VALID_PHASES = {"baseline", "endline", "checkpoint"}

# Positive means "higher is better"; negative means "lower is better".
KPI_DIRECTION: dict[str, int] = {
    "weekly_record_completeness_pct": 1,
    "median_time_to_review_hours": -1,
    "medication_discrepancies_total": 0,
    "medication_discrepancy_resolution_pct": 1,
    "internet_hospital_followups_total": 0,
    "internet_hospital_followups_completed": 1,
    "clinician_override_rate_pct": -1,
}

COMPARISON_NOTICE = (
    "Observational operational comparison of de-identified appliance-wide KPI snapshots only. "
    "Not a controlled study, risk-adjusted clinical outcome, comparator-site validation, "
    "or evidence of clinical efficacy. Do not use to rank individual clinicians."
)


def _digest(kpis: dict[str, Any]) -> str:
    canonical = json.dumps(kpis, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _row_to_snapshot(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "snapshot_uid": row["snapshot_uid"],
        "label": row["label"],
        "phase": row["phase"],
        "scope": row["scope"],
        "kpis": json.loads(row["kpis_json"] or "{}"),
        "kpi_digest": row["kpi_digest"],
        "note": row["note"],
        "recorded_by": row["recorded_by"],
        "created_at": row["created_at"],
    }


def record_pilot_snapshot(
    conn: sqlite3.Connection,
    *,
    label: str,
    phase: str,
    note: str = "",
    recorded_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    """Capture an immutable, PHI-free KPI snapshot with a SHA-256 content digest."""
    clean_label = str(label or "").strip()[:120]
    clean_phase = str(phase or "").strip().lower()
    clean_note = str(note or "").strip()[:500]
    if not clean_label:
        raise ValueError("label is required")
    if clean_phase not in VALID_PHASES:
        raise ValueError("phase must be baseline, endline, or checkpoint")
    report = compute_pilot_outcome_report(conn)
    kpis = {k: report["kpis"].get(k) for k in KPI_DIRECTION}
    digest = _digest(kpis)
    uid = f"PSNAP-{uuid.uuid4().hex[:10].upper()}"
    ts = now_iso()
    conn.execute(
        """INSERT INTO pilot_snapshots
           (snapshot_uid, label, phase, scope, kpis_json, kpi_digest, note, recorded_by, created_at)
           VALUES (?, ?, ?, 'appliance_wide', ?, ?, ?, ?, ?)""",
        (uid, clean_label, clean_phase, json.dumps(kpis, sort_keys=True), digest, clean_note, recorded_by, ts),
    )
    append_audit(
        conn,
        actor=recorded_by,
        role="pilot_lead",
        action="pilot_snapshot_recorded",
        resource_type="pilot_snapshot",
        resource_id=uid,
        region_code=region_code,
        detail={"label": clean_label, "phase": clean_phase, "kpi_digest": digest, "note": clean_note},
    )
    return {
        "snapshot_uid": uid,
        "label": clean_label,
        "phase": clean_phase,
        "scope": "appliance_wide",
        "kpis": kpis,
        "kpi_digest": digest,
        "note": clean_note,
        "recorded_by": recorded_by,
        "created_at": ts,
    }


def list_pilot_snapshots(conn: sqlite3.Connection, *, phase: str = "") -> list[dict[str, Any]]:
    if phase:
        rows = conn.execute(
            "SELECT * FROM pilot_snapshots WHERE phase = ? ORDER BY created_at ASC", (phase,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM pilot_snapshots ORDER BY created_at ASC").fetchall()
    return [_row_to_snapshot(r) for r in rows]


def get_pilot_snapshot(conn: sqlite3.Connection, snapshot_uid: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM pilot_snapshots WHERE snapshot_uid = ?", (snapshot_uid,)).fetchone()
    return _row_to_snapshot(row) if row else None


def compare_pilot_snapshots(
    conn: sqlite3.Connection, *, baseline_uid: str, endline_uid: str
) -> dict[str, Any]:
    """Compute PHI-free KPI deltas between two stored snapshots."""
    baseline = get_pilot_snapshot(conn, baseline_uid)
    endline = get_pilot_snapshot(conn, endline_uid)
    if not baseline or not endline:
        raise KeyError("snapshot_not_found")
    deltas: dict[str, Any] = {}
    for key, direction in KPI_DIRECTION.items():
        b, e = baseline["kpis"].get(key), endline["kpis"].get(key)
        if isinstance(b, (int, float)) and isinstance(e, (int, float)):
            delta = round(float(e) - float(b), 2)
            improved = None if direction == 0 else (delta > 0 if direction > 0 else delta < 0)
            deltas[key] = {"baseline": b, "endline": e, "delta": delta, "improved": improved}
        else:
            deltas[key] = {"baseline": b, "endline": e, "delta": None, "improved": None}
    def safe_meta(snap: dict[str, Any]) -> dict[str, Any]:
        # Operator free-text notes and usernames are excluded from comparator exports.
        return {
            k: snap[k]
            for k in ("snapshot_uid", "label", "phase", "scope", "kpis", "kpi_digest", "created_at")
        }

    return {
        "baseline": safe_meta(baseline),
        "endline": safe_meta(endline),
        "deltas": deltas,
        "notice": COMPARISON_NOTICE,
        "phi_free": True,
    }


def pilot_snapshots_csv(comparison: dict[str, Any] | None = None, snapshots: list[dict[str, Any]] | None = None) -> str:
    """Export a minimum-necessary, PHI-free CSV of snapshots and optional deltas."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["section", "snapshot_uid", "phase", "label", "metric", "value", "digest"])
    for snap in snapshots or []:
        for k, v in snap["kpis"].items():
            w.writerow(["snapshot", snap["snapshot_uid"], snap["phase"], snap["label"], k, v, snap["kpi_digest"]])
    if comparison:
        b, e = comparison["baseline"], comparison["endline"]
        for k, d in comparison["deltas"].items():
            w.writerow(["baseline", b["snapshot_uid"], b["phase"], b["label"], k, d["baseline"], b["kpi_digest"]])
            w.writerow(["endline", e["snapshot_uid"], e["phase"], e["label"], k, d["endline"], e["kpi_digest"]])
            w.writerow(["delta", b["snapshot_uid"], "->", e["snapshot_uid"], k, d["delta"], ""])
        w.writerow(["notice", "", "", "", "comparison_notice", comparison["notice"], ""])
    return out.getvalue()
