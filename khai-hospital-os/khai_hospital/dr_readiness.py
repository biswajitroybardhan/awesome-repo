"""DR/BCP evidence helpers (G-20): RPO/RTO targets + recorded restore drill.

This module produces inspectable local evidence only. It does NOT provide HA,
replication, failover, or independent assurance. A restore drill is a staged,
verified restore into a separate target; it never overwrites the live DB unless
an operator explicitly uses restore-db --force.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import connect
from .security import append_audit, verify_audit_chain


def _iso_utc(dt: datetime | None = None) -> str:
    dt = dt or datetime.now(timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def default_drill_report_path(db_path: str) -> Path:
    p = Path(db_path)
    return p.with_name("dr_drill_report.json")


def load_drill_report(path: str | Path | None) -> dict[str, Any] | None:
    if not path:
        return None
    p = Path(path)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"_invalid": True, "path": str(p), "error": "unreadable_json"}
    if not isinstance(data, dict):
        return {"_invalid": True, "path": str(p), "error": "invalid_format"}
    data.setdefault("path", str(p))
    return data


def evaluate_dr_readiness(cfg: dict[str, Any]) -> dict[str, Any]:
    """Compute DR evidence status from config + latest drill report (no secrets)."""
    rpo = max(0, _safe_int(cfg.get("DR_RPO_MINUTES"), 0))
    rto = max(0, _safe_int(cfg.get("DR_RTO_MINUTES"), 0))
    report_path = str(cfg.get("DR_DRILL_REPORT_PATH") or "").strip() or str(
        default_drill_report_path(str(cfg.get("DB_PATH") or "khai_hospital.db"))
    )
    report = load_drill_report(report_path)
    invalid = bool(report and report.get("_invalid"))
    report_ok = bool(report) and not invalid and bool(report.get("ok"))
    integrity_ok = report_ok and str(report.get("integrity_check")) == "ok"
    audit_ok = report_ok and bool(report.get("audit_chain_valid")) is True
    measured_rpo = report.get("measured_rpo_minutes") if report_ok else None
    measured_rto = report.get("measured_rto_minutes") if report_ok else None
    rpo_met = bool(report_ok and rpo > 0 and measured_rpo is not None and _safe_int(measured_rpo, 10**9) <= rpo)
    rto_met = bool(report_ok and rto > 0 and measured_rto is not None and _safe_int(measured_rto, 10**9) <= rto)
    targets_configured = rpo > 0 and rto > 0

    checks = [
        {
            "id": "dr_targets_configured",
            "label": "RPO/RTO recovery targets configured",
            "ok": targets_configured,
            "detail": (
                f"Configured RPO={rpo} min, RTO={rto} min." if targets_configured
                else "Set KHAI_DR_RPO_MINUTES and KHAI_DR_RTO_MINUTES to declared recovery objectives."
            ),
        },
        {
            "id": "dr_restore_drill_recorded",
            "label": "Restore drill recorded (verified backup restore)",
            "ok": report_ok and integrity_ok and audit_ok,
            "detail": (
                f"Latest drill {report.get('completed_at', 'unknown')} source={report.get('source_backup_name', 'unknown')} "
                f"integrity={report.get('integrity_check')} audit_chain_valid={report.get('audit_chain_valid')}."
                if report_ok
                else (
                    f"Drill report unreadable/invalid at {report_path}." if invalid
                    else f"No valid drill report found at {report_path}. Run: python -m khai_hospital.cli drill-restore --source <backup.db> --report {report_path}"
                )
            ),
        },
        {
            "id": "dr_rpo_met",
            "label": "Measured RPO within configured target",
            "ok": rpo_met,
            "detail": (
                f"Measured RPO {measured_rpo} min (basis: {report.get('rpo_basis', 'unknown')}) <= target {rpo} min." if rpo_met
                else (
                    "Configure RPO target and record a drill with measured RPO." if not targets_configured
                    else f"Measured RPO {measured_rpo!r} min; target {rpo} min; drill {'missing' if not report_ok else 'did not meet target'}."
                )
            ),
        },
        {
            "id": "dr_rto_met",
            "label": "Measured restore/RTO within configured target",
            "ok": rto_met,
            "detail": (
                f"Measured restore time {measured_rto} min <= target {rto} min." if rto_met
                else (
                    "Configure RTO target and record a drill with measured restore time." if not targets_configured
                    else f"Measured restore time {measured_rto!r} min; target {rto} min; drill {'missing' if not report_ok else 'did not meet target'}."
                )
            ),
        },
    ]

    gap = {
        "id": "ha_dr",
        "label": "HA / DR evidence (RPO / RTO)",
        "status": "evidenced" if all(c["ok"] for c in checks) else "not_yet_evidenced",
        "detail": (
            "Documented RPO/RTO targets and a recorded staged restore drill with integrity/audit verification are present. "
            "This is local drill evidence only; it is not HA/failover/replication or independent assurance."
            if all(c["ok"] for c in checks)
            else "WAL backup/restore exists. Configure RPO/RTO and record a passing restore drill report to evidence recovery objectives; HA/failover remains unevidenced."
        ),
    }
    return {
        "targets": {"rpo_minutes": rpo, "rto_minutes": rto, "configured": targets_configured},
        "report_path": report_path,
        "latest_drill": None if (not report or invalid) else {
            "ok": report_ok,
            "completed_at": report.get("completed_at"),
            "source_backup_name": report.get("source_backup_name"),
            "source_backup_sha256": report.get("source_backup_sha256"),
            "integrity_check": report.get("integrity_check"),
            "audit_chain_valid": report.get("audit_chain_valid"),
            "measured_rpo_minutes": measured_rpo,
            "rpo_basis": report.get("rpo_basis"),
            "measured_rto_minutes": measured_rto,
            "target_db_name": report.get("target_db_name"),
            "app_version": report.get("app_version"),
        },
        "checks": checks,
        "evidence_gap": gap,
    }


def run_restore_drill(
    *,
    source_backup: str,
    target_db: str,
    report_path: str,
    app_name: str,
    app_version: str,
    actor: str = "cli",
    region_code: str = "SG",
    rpo_minutes_target: int = 0,
    rto_minutes_target: int = 0,
    backup_created_at: str | None = None,
) -> dict[str, Any]:
    """Run a staged restore drill into target_db and write an evidence report.

    Safety: refuses to use a target that looks like the source; caller should pass
    a dedicated drill target (never the live production DB path while running).
    The restored drill DB is left in place for inspection; it is a drill artifact.
    """
    src = Path(source_backup)
    target = Path(target_db)
    report = Path(report_path)
    if not src.exists():
        raise FileNotFoundError(f"backup not found: {src}")
    if target.resolve() == src.resolve():
        raise ValueError("source and target must be different files")
    with src.open("rb") as fh:
        if fh.read(16) != b"SQLite format 3\x00":
            raise ValueError("backup does not have a SQLite file header")

    started = datetime.now(timezone.utc)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Use a unique staged file then atomically move into the drill target.
    stage = target.with_name(f"{target.name}.drill-{uuid.uuid4().hex[:8]}")
    try:
        # Open backup read-only so the drill never mutates the source artifact.
        src_conn = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True)
        stage_conn = connect(str(stage))
        try:
            src_conn.backup(stage_conn)
            stage_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            stage_conn.close()
            src_conn.close()

        stage_conn = connect(str(stage))
        try:
            integrity = str(stage_conn.execute("PRAGMA integrity_check").fetchone()[0])
            audit = verify_audit_chain(stage_conn)
            tables = [r[0] for r in stage_conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        finally:
            stage_conn.close()
        if integrity != "ok":
            raise RuntimeError(f"restored drill copy failed integrity_check: {integrity}")
        if not bool(audit.get("valid")):
            raise RuntimeError(f"restored drill copy audit chain invalid: {audit}")

        os.replace(stage, target)
        for suffix in ("-wal", "-shm"):
            stale = Path(str(target) + suffix)
            if stale.exists():
                stale.unlink()
    except Exception:
        for suffix in ("", "-wal", "-shm"):
            leftover = Path(str(stage) + suffix)
            if leftover.exists():
                leftover.unlink()
        raise

    finished = datetime.now(timezone.utc)
    measured_rto_minutes = max(0, int(round((finished - started).total_seconds() / 60.0)))
    # Prefer an operator-supplied backup timestamp from the scheduler log;
    # otherwise use the backup file's mtime and label that basis honestly.
    measured_rpo_minutes = None
    rpo_basis = "unavailable"
    if backup_created_at:
        try:
            bdt = datetime.fromisoformat(str(backup_created_at).replace("Z", "+00:00"))
            if bdt.tzinfo is None:
                bdt = bdt.replace(tzinfo=timezone.utc)
            measured_rpo_minutes = max(0, int(round((started - bdt.astimezone(timezone.utc)).total_seconds() / 60.0)))
            rpo_basis = "operator_supplied_backup_created_at"
        except Exception:
            pass
    if measured_rpo_minutes is None:
        try:
            bdt = datetime.fromtimestamp(src.stat().st_mtime, tz=timezone.utc)
            measured_rpo_minutes = max(0, int(round((started - bdt).total_seconds() / 60.0)))
            rpo_basis = "backup_file_mtime"
        except Exception:
            pass

    # Record the drill in the restored drill DB's own audit chain (artifact only).
    conn = connect(str(target))
    try:
        append_audit(
            conn,
            actor=actor,
            role="admin",
            action="dr_restore_drill_completed",
            resource_type="database",
            resource_id=target.name,
            region_code=region_code,
            detail={
                "source_backup_name": src.name,
                "integrity_check": integrity,
                "audit_chain_valid": bool(audit.get("valid")),
                "measured_rto_minutes": measured_rto_minutes,
                "measured_rpo_minutes": measured_rpo_minutes,
            },
        )
        conn.commit()
    finally:
        conn.close()

    report_payload = {
        "ok": True,
        "kind": "khai_restore_drill_report_v1",
        "app_name": app_name,
        "app_version": app_version,
        "started_at": _iso_utc(started),
        "completed_at": _iso_utc(finished),
        "source_backup_name": src.name,
        "source_backup_sha256": _file_sha256(src),
        "target_db_name": target.name,
        "integrity_check": integrity,
        "audit_chain_valid": bool(audit.get("valid")),
        "audit_chain_entries": int(audit.get("checked", audit.get("entries", 0)) or 0),
        "table_count": len(tables),
        "measured_rto_minutes": measured_rto_minutes,
        "measured_rpo_minutes": measured_rpo_minutes,
        "rpo_basis": rpo_basis,
        "rpo_target_minutes": max(0, _safe_int(rpo_minutes_target, 0)),
        "rto_target_minutes": max(0, _safe_int(rto_minutes_target, 0)),
        "limits": (
            "Staged restore drill evidence only. Not HA/failover/replication and not independent assurance. "
            "Run against an isolated drill target while production is stopped or unaffected."
        ),
    }
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(report_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report_payload["report_path"] = str(report)
    return report_payload
