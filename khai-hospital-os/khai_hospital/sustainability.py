"""Operational sustainability: storage footprint, data lifecycle, and sync health.

The goal is long-lived deployments on modest hardware: know what data you
hold, archive or purge it on a documented schedule, and detect stale
offline-first devices before they silently stop contributing records.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import now_iso
from .security import append_audit

DEFAULT_RETENTION_DAYS = 365
DEFAULT_HL7_RETENTION_DAYS = 90
STALE_SYNC_DAYS = 7

_TRACKED_TABLES = (
    "patients",
    "observations",
    "day_records",
    "diagnostic_studies",
    "med_orders",
    "med_dispenses",
    "agent_proposals",
    "review_tasks",
    "hl7_inbox",
    "audit_log",
)


def _cutoff(days: int) -> str:
    return (
        (datetime.now(timezone.utc) - timedelta(days=days))
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _policy_int(conn: sqlite3.Connection, key: str, default: int) -> int:
    row = conn.execute("SELECT value FROM site_config WHERE key = ?", (key,)).fetchone()
    if not row:
        return default
    try:
        return max(1, int(row["value"]))
    except (TypeError, ValueError):
        return default


def _db_bytes(conn: sqlite3.Connection) -> int:
    page_size = conn.execute("PRAGMA page_size").fetchone()[0]
    page_count = conn.execute("PRAGMA page_count").fetchone()[0]
    return int(page_size) * int(page_count)


def _table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in _TRACKED_TABLES:
        try:
            counts[table] = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"]
        except sqlite3.Error:
            counts[table] = 0
    return counts


def _archive_candidates(conn: sqlite3.Connection, retention_days: int, hl7_days: int) -> dict[str, Any]:
    record_cutoff = _cutoff(retention_days)
    hl7_cutoff = _cutoff(hl7_days)
    return {
        "record_cutoff": record_cutoff,
        "hl7_cutoff": hl7_cutoff,
        "observations": conn.execute(
            "SELECT COUNT(*) AS c FROM observations WHERE observed_at < ?", (record_cutoff,)
        ).fetchone()["c"],
        "day_records": conn.execute(
            "SELECT COUNT(*) AS c FROM day_records WHERE updated_at < ?", (record_cutoff,)
        ).fetchone()["c"],
        "hl7_inbox": conn.execute(
            "SELECT COUNT(*) AS c FROM hl7_inbox WHERE received_at < ?", (hl7_cutoff,)
        ).fetchone()["c"],
        "audit_log_retained_forever": True,
    }


def _sync_health(conn: sqlite3.Connection) -> dict[str, Any]:
    stale_cutoff = _cutoff(STALE_SYNC_DAYS)
    last_sync = {
        row["code"]: row["last"]
        for row in conn.execute("SELECT code, MAX(updated_at) AS last FROM day_records GROUP BY code").fetchall()
    }
    devices = conn.execute("SELECT token_id, code, device_id, active FROM sync_devices").fetchall()
    active_devices = 0
    stale_devices = 0
    for device in devices:
        if not device["active"]:
            continue
        active_devices += 1
        last = last_sync.get(device["code"])
        if not last or last < stale_cutoff:
            stale_devices += 1
    patients_total = conn.execute("SELECT COUNT(*) AS c FROM patients").fetchone()["c"]
    patients_with_sync = len(last_sync)
    return {
        "active_sync_devices": active_devices,
        "stale_sync_devices": stale_devices,
        "stale_after_days": STALE_SYNC_DAYS,
        "patients_total": patients_total,
        "patients_with_sync_records": patients_with_sync,
        "sync_coverage_pct": round((patients_with_sync / patients_total) * 100, 1) if patients_total else 0.0,
    }


def compute_sustainability_report(conn: sqlite3.Connection) -> dict[str, Any]:
    retention_days = _policy_int(conn, "retention_days", DEFAULT_RETENTION_DAYS)
    hl7_days = _policy_int(conn, "hl7_retention_days", DEFAULT_HL7_RETENTION_DAYS)
    counts = _table_counts(conn)
    candidates = _archive_candidates(conn, retention_days, hl7_days)
    sync_health = _sync_health(conn)
    db_bytes = _db_bytes(conn)

    recommendations: list[str] = []
    candidate_total = candidates["observations"] + candidates["day_records"] + candidates["hl7_inbox"]
    if candidate_total:
        recommendations.append(
            f"{candidate_total} records exceed the retention policy. Preview retention, export if required, then purge."
        )
    if sync_health["stale_sync_devices"]:
        recommendations.append(
            f"{sync_health['stale_sync_devices']} active sync device(s) have no record within "
            f"{STALE_SYNC_DAYS} days. Re-consent or deactivate them to keep the cohort complete."
        )
    if db_bytes > 50 * 1024 * 1024:
        recommendations.append(
            "Database exceeds 50 MB. Schedule archival and verify WAL checkpointing/backups on the host."
        )
    if not recommendations:
        recommendations.append("Storage, retention, and sync health are within policy. No action required.")

    return {
        "generated_at": now_iso(),
        "policy": {
            "retention_days": retention_days,
            "hl7_retention_days": hl7_days,
            "stale_sync_days": STALE_SYNC_DAYS,
            "audit_log_immutable": True,
        },
        "storage": {
            "db_bytes": db_bytes,
            "db_megabytes": round(db_bytes / (1024 * 1024), 2),
            "table_row_counts": counts,
            "journal_mode": conn.execute("PRAGMA journal_mode").fetchone()[0],
        },
        "archive_candidates": candidates,
        "sync_health": sync_health,
        "recommendations": recommendations,
    }


def storage_metrics(conn: sqlite3.Connection) -> dict[str, float]:
    """Small numeric subset for Prometheus /metrics."""
    retention_days = _policy_int(conn, "retention_days", DEFAULT_RETENTION_DAYS)
    hl7_days = _policy_int(conn, "hl7_retention_days", DEFAULT_HL7_RETENTION_DAYS)
    candidates = _archive_candidates(conn, retention_days, hl7_days)
    sync_health = _sync_health(conn)
    return {
        "db_bytes": float(_db_bytes(conn)),
        "archive_candidates": float(
            candidates["observations"] + candidates["day_records"] + candidates["hl7_inbox"]
        ),
        "stale_sync_devices": float(sync_health["stale_sync_devices"]),
        "sync_coverage_pct": float(sync_health["sync_coverage_pct"]),
    }


def run_retention(
    conn: sqlite3.Connection,
    actor: str = "cli",
    role: str = "admin",
    region_code: str = "SG",
    days: int | None = None,
    hl7_days: int | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Preview or execute retention for observations, day records, and HL7 inbox.

    The hash-chained audit log is never purged, preserving tamper-evident history.
    """
    retention_days = days or _policy_int(conn, "retention_days", DEFAULT_RETENTION_DAYS)
    hl7_retention = hl7_days or _policy_int(conn, "hl7_retention_days", DEFAULT_HL7_RETENTION_DAYS)
    preview = _archive_candidates(conn, retention_days, hl7_retention)
    deleted = {"observations": 0, "day_records": 0, "hl7_inbox": 0}

    if not dry_run:
        deleted["observations"] = conn.execute(
            "DELETE FROM observations WHERE observed_at < ?", (preview["record_cutoff"],)
        ).rowcount
        deleted["day_records"] = conn.execute(
            "DELETE FROM day_records WHERE updated_at < ?", (preview["record_cutoff"],)
        ).rowcount
        deleted["hl7_inbox"] = conn.execute(
            "DELETE FROM hl7_inbox WHERE received_at < ?", (preview["hl7_cutoff"],)
        ).rowcount
        append_audit(
            conn,
            actor=actor,
            role=role,
            action="retention_executed",
            resource_type="site",
            resource_id=region_code,
            region_code=region_code,
            detail={
                "retention_days": retention_days,
                "hl7_retention_days": hl7_retention,
                "deleted": deleted,
                "audit_log_retained": True,
            },
        )
        conn.commit()

    return {
        "dry_run": dry_run,
        "retention_days": retention_days,
        "hl7_retention_days": hl7_retention,
        "cutoffs": {"records": preview["record_cutoff"], "hl7": preview["hl7_cutoff"]},
        "candidates": {
            "observations": preview["observations"],
            "day_records": preview["day_records"],
            "hl7_inbox": preview["hl7_inbox"],
        },
        "deleted": deleted,
        "audit_log_retained_forever": True,
    }
