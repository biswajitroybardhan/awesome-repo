"""Administrative CLI for production bootstrap, staff creation, and encrypted DB backups."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import uuid
from pathlib import Path

from .abdm import list_outbox, run_conformance
from .config import load_config
from .db import connect, get_schema_status, init_db, now_iso
from .dr_readiness import default_drill_report_path, evaluate_dr_readiness, run_restore_drill
from .drug_reference import import_usda_fooddata, import_who_eml_csv, seed_reference_catalog
from .jurisdictions import (
    JURISDICTION_PACKS,
    build_jurisdiction_pack,
    jurisdiction_pack_csv,
    list_jurisdiction_packs,
)
from .procurement import build_procurement_matrix, procurement_matrix_csv
from .legacy_import import LegacyImportError, import_legacy_csv, list_import_batches, preview_mapping
from .medication_adherence import run_adherence_sweep
from .onboarding import (
    OnboardingError,
    build_installer_manifest,
    get_onboarding_checklist,
    verify_installer_bundle,
)
from .security import append_audit, hash_password, verify_audit_chain
from .supply_chain import build_sbom
from .sustainability import run_retention


def _write_text_lf(path: Path, content: str) -> None:
    """Write UTF-8 text with LF-only line endings on every platform (incl. Windows CSV exports)."""
    path.write_bytes(content.encode("utf-8"))


def cmd_create_admin(args: argparse.Namespace) -> int:
    cfg = load_config()
    pw = args.password or ""
    if len(pw) < 12 or len(pw.encode("utf-8")) > 1024:
        print("Error: password must be 12-1024 characters", file=sys.stderr)
        return 1
    conn = connect(cfg["DB_PATH"])
    init_db(conn)
    ts = now_iso()
    existing = conn.execute(
        "SELECT username, token_version FROM users WHERE username = ?",
        (args.username,),
    ).fetchone()
    next_tv = int(existing["token_version"] or 1) + 1 if existing else 1
    try:
        pw_hash = hash_password(pw)
    except ValueError:
        print("Error: password must be 12-1024 characters", file=sys.stderr)
        conn.close()
        return 1
    conn.execute(
        """INSERT INTO users (username, display_name, role, department, password_hash, active, created_at, token_version)
           VALUES (?, ?, 'admin', 'Digital Health IT', ?, 1, ?, ?)
           ON CONFLICT(username) DO UPDATE SET password_hash = excluded.password_hash, active = 1, token_version = ?""",
        (args.username, args.display_name, pw_hash, ts, next_tv, next_tv),
    )
    append_audit(
        conn,
        actor="cli",
        role="admin",
        action="admin_provisioned",
        resource_type="user",
        resource_id=args.username,
        region_code=cfg["DEFAULT_REGION"],
        detail={"rotated_existing": bool(existing), "other_sessions_revoked": bool(existing)},
    )
    conn.commit()
    conn.close()
    print(f"Provisioned admin user '{args.username}'.")
    return 0


def cmd_backup_db(args: argparse.Namespace) -> int:
    cfg = load_config()
    src = Path(cfg["DB_PATH"])
    if not src.exists():
        print(f"Error: database not found at {src}", file=sys.stderr)
        return 1
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Use SQLite online backup API for consistent WAL-safe snapshots.
    src_conn = connect(str(src))
    dst_conn = connect(str(out))
    src_conn.backup(dst_conn)
    dst_conn.close()
    src_conn.close()
    print(f"WAL-consistent database backup written to {out}")
    return 0


def cmd_restore_db(args: argparse.Namespace) -> int:
    """Restore a WAL-consistent backup into a target database, with safety checks.

    The application must be stopped before restoring. The target is never
    overwritten without --force, and a staged copy is verified before swap.
    """
    cfg = load_config()
    src = Path(args.source)
    if not src.exists():
        print(f"Error: backup not found at {src}", file=sys.stderr)
        return 1

    target = Path(args.target or cfg["DB_PATH"])
    if target.resolve() == src.resolve():
        print("Error: source and target must be different files", file=sys.stderr)
        return 1
    if target.exists() and not args.force:
        print(f"Error: target {target} already exists; pass --force to overwrite", file=sys.stderr)
        return 1

    # Reject non-SQLite files before opening them as a database.
    with src.open("rb") as fh:
        if fh.read(16) != b"SQLite format 3\x00":
            print("Error: backup does not have a SQLite file header", file=sys.stderr)
            return 1

    # Validate the backup before touching the target.
    try:
        src_conn = connect(str(src))
        try:
            integrity = str(src_conn.execute("PRAGMA integrity_check").fetchone()[0])
            tables = {r[0] for r in src_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            src_conn.close()
    except Exception as exc:  # noqa: BLE001 - malformed backup must fail cleanly
        print(f"Error: unreadable backup: {exc}", file=sys.stderr)
        return 1
    if integrity != "ok":
        print(f"Error: backup failed integrity_check: {integrity}", file=sys.stderr)
        return 1
    if "audit_log" not in tables:
        print("Error: backup is not a KHAI database (audit_log table missing)", file=sys.stderr)
        return 1

    target.parent.mkdir(parents=True, exist_ok=True)
    stage = target.with_name(f"{target.name}.restore-{uuid.uuid4().hex[:8]}")
    try:
        src_conn = connect(str(src))
        stage_conn = connect(str(stage))
        try:
            src_conn.backup(stage_conn)
            stage_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            stage_conn.close()
            src_conn.close()

        stage_conn = connect(str(stage))
        try:
            staged_integrity = str(stage_conn.execute("PRAGMA integrity_check").fetchone()[0])
            audit = verify_audit_chain(stage_conn)
        finally:
            stage_conn.close()
        if staged_integrity != "ok":
            raise RuntimeError(f"staged copy failed integrity_check: {staged_integrity}")

        os.replace(stage, target)
        # A stale WAL/SHM from the old database must never be replayed onto the restored one.
        for suffix in ("-wal", "-shm"):
            stale = Path(str(target) + suffix)
            if stale.exists():
                stale.unlink()
    except Exception as exc:  # noqa: BLE001 - CLI must report and exit non-zero
        for suffix in ("", "-wal", "-shm"):
            leftover = Path(str(stage) + suffix)
            if leftover.exists():
                leftover.unlink()
        print(f"Error: restore failed: {exc}", file=sys.stderr)
        return 1

    # Record the restore in the restored database's own append-only audit chain.
    conn = connect(str(target))
    try:
        append_audit(
            conn,
            actor="cli",
            role="admin",
            action="database_restored",
            resource_type="database",
            resource_id=target.name,
            region_code=cfg["DEFAULT_REGION"],
            detail={
                "source": src.name,
                "integrity_check": staged_integrity,
                "audit_chain_valid": bool(audit.get("valid")),
            },
        )
        conn.commit()
    finally:
        conn.close()

    print(json.dumps({
        "ok": True,
        "source": str(src),
        "target": str(target),
        "integrity_check": staged_integrity,
        "audit_chain_valid": bool(audit.get("valid")),
        "audit_chain_entries": audit.get("checked", 0),
        "restored_at": now_iso(),
        "note": "Application must be stopped during restore. Run verify-audit and smoke tests before go-live.",
    }, indent=2, sort_keys=True))
    return 0


def cmd_verify_audit(_args: argparse.Namespace) -> int:
    cfg = load_config()
    conn = connect(cfg["DB_PATH"])
    res = verify_audit_chain(conn)
    conn.close()
    print(res)
    return 0 if res["valid"] else 1


def cmd_retention(args: argparse.Namespace) -> int:
    cfg = load_config()
    conn = connect(cfg["DB_PATH"])
    init_db(conn)
    res = run_retention(
        conn,
        actor="cli",
        role="admin",
        region_code=cfg["DEFAULT_REGION"],
        days=args.days,
        hl7_days=args.hl7_days,
        dry_run=not args.execute,
    )
    conn.close()
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


def cmd_abdm_conformance(args: argparse.Namespace) -> int:
    res = run_conformance(args.fixtures)
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0 if res.get("ok") else 1


def cmd_abdm_outbox(args: argparse.Namespace) -> int:
    cfg = load_config()
    conn = connect(cfg["DB_PATH"])
    init_db(conn)
    rows = list_outbox(conn, status=args.status, limit=args.limit)
    conn.close()
    print(json.dumps({"messages": rows}, indent=2, sort_keys=True))
    return 0


def cmd_import_who_eml(args: argparse.Namespace) -> int:
    cfg = load_config()
    conn = connect(cfg["DB_PATH"])
    init_db(conn)
    try:
        res = import_who_eml_csv(
            conn,
            csv_path=args.file,
            list_version=args.version,
            license_note=args.license_note,
            source_url=args.source_url,
            section_col=args.section_col,
            name_col=args.name_col,
            formulation_col=args.formulation_col,
            imported_by=args.imported_by,
            notes=args.notes or "",
            list_name=getattr(args, 'list_name', 'WHO_EML'),
            drug_type=getattr(args, 'drug_type', 'human'),
        )
    except Exception as e:
        conn.close()
        print(json.dumps({"error": str(e)}, indent=2), file=sys.stderr)
        return 1
    conn.close()
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


def cmd_meds_sweep(_args: argparse.Namespace) -> int:
    cfg = load_config()
    conn = connect(cfg["DB_PATH"])
    init_db(conn)
    res = run_adherence_sweep(conn, actor="cli_scheduler", role="coordinator", region_code=cfg["DEFAULT_REGION"])
    conn.close()
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


def cmd_drill_restore(args: argparse.Namespace) -> int:
    """Run a staged restore drill and write an auditable evidence report.

    The drill restores into a separate target DB (never the live DB) and records
    integrity + audit-chain verification. This is local evidence only; it is not
    HA/failover/replication or independent assurance.
    """
    cfg = load_config()
    report_path = args.report or str(default_drill_report_path(cfg["DB_PATH"]))
    target = args.target
    if not target:
        target = str(Path(report_path).with_name(f"dr-drill-restore-{uuid.uuid4().hex[:8]}.db"))
    try:
        report = run_restore_drill(
            source_backup=args.source,
            target_db=target,
            report_path=report_path,
            app_name=cfg["APP_NAME"],
            app_version=cfg["VERSION"],
            actor="cli",
            region_code=cfg.get("DEFAULT_REGION", "SG"),
            rpo_minutes_target=int(cfg.get("DR_RPO_MINUTES") or 0),
            rto_minutes_target=int(cfg.get("DR_RTO_MINUTES") or 0),
            backup_created_at=args.backup_created_at,
        )
    except Exception as exc:  # noqa: BLE001 - report failure cleanly
        print(json.dumps({"ok": False, "error": str(exc), "report_path": str(report_path)}, indent=2), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def cmd_dr_readiness(args: argparse.Namespace) -> int:
    cfg = load_config()
    if args.report:
        cfg["DR_DRILL_REPORT_PATH"] = args.report
    result = evaluate_dr_readiness(cfg)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["evidence_gap"]["status"] == "evidenced" else 2


def cmd_go_live_status(args: argparse.Namespace) -> int:
    """PHI-free operator go-live bundle: readiness + DR + security.txt + webhook config status."""
    from .assurance import compute_control_evidence_map
    from .sales import compute_buyer_readiness

    cfg = load_config()
    conn = connect(cfg["DB_PATH"])
    init_db(conn)
    try:
        readiness = compute_buyer_readiness(conn, cfg)
        control = compute_control_evidence_map(readiness["readiness_checks"], readiness["evidence_gaps"])
    finally:
        conn.close()
    dr = evaluate_dr_readiness(cfg)
    contact = str(cfg.get("SECURITY_CONTACT") or "").strip()
    base = str(cfg.get("PUBLIC_BASE_URL") or "").strip()
    payload = {
        "kind": "khai_go_live_status_v1",
        "generated_at": now_iso(),
        "phi_free": True,
        "app": {"name": cfg.get("APP_NAME"), "version": cfg.get("VERSION"), "env": cfg.get("ENV")},
        "readiness": {
            "score": readiness.get("readiness_score", {}),
            "failed_checks": [c["id"] for c in readiness.get("readiness_checks", []) if not c.get("ok")],
            "evidence_gaps": [{"id": g["id"], "status": g["status"]} for g in readiness.get("evidence_gaps", [])],
        },
        "control_evidence": {
            "status_counts": control.get("status_counts", {}),
            "not_ready_controls": [
                {"id": c["id"], "status": c["status"]} for c in control.get("controls", []) if c.get("status") not in ("implemented_in_app", "implemented_config_verified")
            ],
        },
        "dr_drill": {
            "status": (dr.get("evidence_gap") or {}).get("status"),
            "ok": dr.get("ok"),
            "report_path_configured": bool(str(cfg.get("DR_DRILL_REPORT_PATH") or "").strip()),
            "targets_configured": bool(cfg.get("DR_RPO_MINUTES") and cfg.get("DR_RTO_MINUTES")),
        },
        "security_txt": {
            "contact_configured": bool(contact) and contact != "mailto:security@example.invalid",
            "public_https_base_url": base.lower().startswith("https://") and not base.lower().startswith(("https://127.0.0.1", "https://localhost")),
            "policy_configured": bool(str(cfg.get("SECURITY_POLICY_URL") or "").strip()),
        },
        "webhooks": {
            "generic_webhook_secret_configured": bool(str(cfg.get("PAYMENT_WEBHOOK_SECRET") or "").strip())
            and str(cfg.get("PAYMENT_WEBHOOK_SECRET") or "") != "dev-webhook-secret-change-in-prod",
            "stripe_configured": bool(cfg.get("STRIPE_SECRET_KEY")) and bool(cfg.get("STRIPE_WEBHOOK_SECRET")),
            "razorpay_configured": bool(cfg.get("RAZORPAY_KEY_ID")) and bool(cfg.get("RAZORPAY_KEY_SECRET")) and bool(cfg.get("RAZORPAY_WEBHOOK_SECRET")),
        },
        "limits": "Configuration/readiness snapshot only. Not external assurance, not HA/failover proof, and not clinical/regulatory clearance.",
    }
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        _write_text_lf(out, json.dumps(payload, indent=2, sort_keys=False) + "\n")
        print(f"Wrote PHI-free go-live status to {out}")
    else:
        print(json.dumps(payload, indent=2, sort_keys=False))
    score = payload["readiness"]["score"]
    return 0 if score.get("passed") == score.get("total") and score.get("total") else 2


def cmd_sbom(args: argparse.Namespace) -> int:
    cfg = load_config()
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = build_sbom(
        requirements_path=Path(__file__).resolve().parent.parent / "requirements.txt",
        app_name=cfg["APP_NAME"],
        app_version=cfg["VERSION"],
        notes=(
            "Runtime Python dependency inventory for CRA/NIS2 procurement evidence. "
            "Does not include OS packages; generate an image SBOM separately for container deployments."
        ),
    )
    body = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    _write_text_lf(out, body)
    props = {p.get("name"): p.get("value") for p in (payload.get("metadata", {}).get("properties") or []) if isinstance(p, dict)}
    incomplete = str(props.get("khai:sbom_incomplete", "false")).lower() == "true"
    warnings = []
    if not bool(props.get("khai:requirements_found", "true") == "true"):
        warnings.append("requirements_file_not_found")
    unknown = int(str(props.get("khai:components_unknown_version", "0")) or "0")
    if unknown > 0:
        warnings.append("component_versions_unknown")
    if int(str(props.get("khai:components_declared", "0")) or "0") == 0:
        warnings.append("no_components_declared")
    print(json.dumps(
        {
            "ok": True,
            "output": str(out),
            "components": len(payload.get("components", [])),
            "format": "CycloneDX-JSON-1.5",
            "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            "incomplete": incomplete,
            "warnings": warnings,
        },
        indent=2,
    ))
    return 0


def main() -> int:
    # UTF-8 output is required for PHI-free JSON/CSV exports on Windows consoles.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m khai_hospital.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_admin = sub.add_parser("create-admin", help="Provision or rotate a production admin account")
    p_admin.add_argument("--username", required=True)
    p_admin.add_argument("--display-name", default="Hospital Administrator")
    p_admin.add_argument("--password", required=True)
    p_admin.set_defaults(func=cmd_create_admin)

    p_bak = sub.add_parser("backup-db", help="Create a WAL-consistent SQLite backup")
    p_bak.add_argument("--output", required=True)
    p_bak.set_defaults(func=cmd_backup_db)

    p_restore = sub.add_parser("restore-db", help="Restore a verified backup (stop the app first)")
    p_restore.add_argument("--source", required=True, help="Backup file produced by backup-db")
    p_restore.add_argument("--target", default=None, help="Database file to restore into (default: configured DB_PATH)")
    p_restore.add_argument("--force", action="store_true", help="Overwrite an existing target database")
    p_restore.set_defaults(func=cmd_restore_db)

    p_aud = sub.add_parser("verify-audit", help="Verify SHA-256 audit hash chain integrity")
    p_aud.set_defaults(func=cmd_verify_audit)

    p_ret = sub.add_parser("retention", help="Preview or execute data-retention archival")
    p_ret.add_argument("--days", type=int, default=None, help="Retention window for observations/day records")
    p_ret.add_argument("--hl7-days", type=int, default=None, help="Retention window for raw HL7 inbox messages")
    p_ret.add_argument("--execute", action="store_true", help="Actually delete (default is a dry-run preview)")
    p_ret.set_defaults(func=cmd_retention)

    p_med = sub.add_parser("meds-sweep", help="Extend schedules and escalate missed or mistimed doses")
    p_med.set_defaults(func=cmd_meds_sweep)

    p_abdm = sub.add_parser("abdm-conformance", help="Validate ABDM fixtures and the ECDH/AES-GCM round-trip")
    p_abdm.add_argument("--fixtures", default=None, help="Fixture directory (defaults to conformance/abdm)")
    p_abdm.set_defaults(func=cmd_abdm_conformance)

    p_abdm_out = sub.add_parser("abdm-outbox", help="List queued ABDM callback/data-push messages")
    p_abdm_out.add_argument("--status", default=None, help="Filter by status: queued, sent, failed")
    p_abdm_out.add_argument("--limit", type=int, default=100)
    p_abdm_out.set_defaults(func=cmd_abdm_outbox)

    p_who = sub.add_parser("import-who-eml", help="Import WHO EML/EMLc/EMLvet-style CSV into drug reference tables")
    p_who.add_argument("--file", required=True, help="Path to CSV")
    p_who.add_argument("--version", required=True, help="e.g. 2025_24th or 2024_vet")
    p_who.add_argument("--license-note", default="WHO Model List of Essential Medicines (see WHO terms).")
    p_who.add_argument("--source-url", default="https://www.who.int/groups/expert-committee-on-selection-and-use-of-essential-medicines/essential-medicines-lists")
    p_who.add_argument("--section-col", default="section")
    p_who.add_argument("--name-col", default="name")
    p_who.add_argument("--formulation-col", default="formulation")
    p_who.add_argument("--imported-by", default="cli")
    p_who.add_argument("--notes", default="")
    p_who.add_argument("--list-name", default="WHO_EML", help="e.g. WHO_EML, WHO_EMLc, WHO_EMLvet")
    p_who.add_argument("--drug-type", default="human", help="human|veterinary|reference")
    p_who.set_defaults(func=cmd_import_who_eml)

    def cmd_seed_reference_catalog(args: argparse.Namespace) -> int:
        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            res = seed_reference_catalog(conn, imported_by=args.imported_by)
        finally:
            conn.close()
        print(json.dumps(res, indent=2))
        return 0

    p_rc = sub.add_parser("seed-reference-catalog", help="Seed reference catalog metadata: medical tests/procedures + nutrition sources (links/provenance only)")
    p_rc.add_argument("--imported-by", default="cli")
    p_rc.set_defaults(func=cmd_seed_reference_catalog)

    p_drill = sub.add_parser("drill-restore", help="Run a staged restore drill and write a DR evidence report")
    p_drill.add_argument("--source", required=True, help="Backup file produced by backup-db")
    p_drill.add_argument("--target", default=None, help="Isolated drill DB target (default: unique file beside report)")
    p_drill.add_argument("--report", default=None, help="Report JSON output path (default: dr_drill_report.json beside DB)")
    p_drill.add_argument("--backup-created-at", default=None, help="Optional ISO-8601 UTC backup timestamp for measured RPO")
    p_drill.set_defaults(func=cmd_drill_restore)

    p_dr = sub.add_parser("dr-readiness", help="Evaluate RPO/RTO targets and latest recorded restore drill")
    p_dr.add_argument("--report", default=None, help="Override drill report JSON path")
    p_dr.set_defaults(func=cmd_dr_readiness)

    p_golive = sub.add_parser("go-live-status", help="PHI-free go-live bundle (readiness, DR drill, security.txt, webhook config)")
    p_golive.add_argument("--output", default=None, help="Optional JSON output path")
    p_golive.set_defaults(func=cmd_go_live_status)

    p_sbom = sub.add_parser("sbom", help="Export a CycloneDX JSON SBOM (Python deps) for CRA/NIS2 procurement")
    p_sbom.add_argument("--output", required=True, help="Output JSON path")
    p_sbom.set_defaults(func=cmd_sbom)

    def cmd_schema_status(_args: argparse.Namespace) -> int:
        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            res = get_schema_status(conn)
        finally:
            conn.close()
        print(json.dumps(res, indent=2))
        return 0 if not res["pending_versions"] else 1

    p_schema = sub.add_parser("schema-status", help="Inspect versioned SQLite schema migrations (G-09)")
    p_schema.set_defaults(func=cmd_schema_status)

    def cmd_import_usda(args: argparse.Namespace) -> int:
        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            res = import_usda_fooddata(
                conn,
                file_path=args.file,
                source_version=args.version or "",
                imported_by=args.imported_by,
                notes=args.notes or "",
                license_note=args.license_note,
                max_rows=args.max_rows or 0,
            )
        finally:
            conn.close()
        print(json.dumps(res, indent=2))
        return 0

    p_usda = sub.add_parser("import-usda-fooddata", help="Import USDA FoodData Central JSON/CSV into reference catalog (provenance-tracked)")
    p_usda.add_argument("--file", required=True, help="Path to USDA FoodData Central JSON/CSV download")
    p_usda.add_argument("--version", default="", help="Dataset version/release label")
    p_usda.add_argument("--license-note", default="USDA FoodData Central (U.S. Government public domain where applicable; verify specific dataset terms).")
    p_usda.add_argument("--imported-by", default="cli")
    p_usda.add_argument("--notes", default="")
    p_usda.add_argument("--max-rows", type=int, default=0, help="Optional limit for testing")
    p_usda.set_defaults(func=cmd_import_usda)

    def cmd_legacy_map_preview(args: argparse.Namespace) -> int:
        try:
            print(json.dumps(preview_mapping(args.mapping), indent=2))
        except LegacyImportError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        return 0

    p_legacy_map = sub.add_parser("legacy-map-preview", help="Print a frozen legacy-EMR mapping profile (G-09)")
    p_legacy_map.add_argument("--mapping", default="legacy-emr-v1")
    p_legacy_map.set_defaults(func=cmd_legacy_map_preview)

    def cmd_legacy_import(args: argparse.Namespace) -> int:
        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            try:
                report = import_legacy_csv(
                    conn,
                    file_path=args.file,
                    mapping_version=args.mapping,
                    source_label=args.source_label,
                    operator=args.operator,
                    execute=bool(args.execute),
                    max_rows=args.max_rows,
                    region_code=cfg["DEFAULT_REGION"],
                    shadow_mode=bool(cfg.get("SHADOW_MODE")),
                )
            except LegacyImportError as exc:
                print(f"Error [{exc.code}]: {exc}", file=sys.stderr)
                return 1
        finally:
            conn.close()
        text = json.dumps(report, indent=2)
        if args.report:
            Path(args.report).parent.mkdir(parents=True, exist_ok=True)
            _write_text_lf(Path(args.report), text + "\n")
        print(text)
        return 0

    p_legacy = sub.add_parser("legacy-import", help="Versioned legacy-EMR CSV backfill (dry-run by default; G-09)")
    p_legacy.add_argument("--file", required=True, help="UTF-8 CSV with minimum-necessary mapped columns")
    p_legacy.add_argument("--mapping", default="legacy-emr-v1", help="Frozen mapping profile version")
    p_legacy.add_argument("--source-label", default="legacy_emr", help="Non-PHI source system label")
    p_legacy.add_argument("--operator", default="cli", help="Operator identifier for audit")
    p_legacy.add_argument("--report", default=None, help="Optional PHI-free JSON report path")
    p_legacy.add_argument("--max-rows", type=int, default=10000)
    p_legacy.add_argument("--execute", action="store_true", help="Apply the backfill (default is dry-run preview)")
    p_legacy.set_defaults(func=cmd_legacy_import)

    def cmd_legacy_batches(_args: argparse.Namespace) -> int:
        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            print(json.dumps({"batches": list_import_batches(conn)}, indent=2))
        finally:
            conn.close()
        return 0

    p_batches = sub.add_parser("legacy-import-batches", help="List PHI-free legacy backfill batch records")
    p_batches.set_defaults(func=cmd_legacy_batches)

    def cmd_installer_manifest(args: argparse.Namespace) -> int:
        manifest = build_installer_manifest(args.root)
        text = json.dumps(manifest, indent=2)
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            _write_text_lf(out, text + "\n")
            print(f"Wrote PHI-free air-gap manifest ({manifest['file_count']} files) to {out}")
        else:
            print(text)
        return 0

    p_manifest = sub.add_parser("installer-manifest", help="Generate PHI-free SHA-256 air-gap bundle manifest (G-14)")
    p_manifest.add_argument("--root", default=None, help="Bundle root directory (default: repository root)")
    p_manifest.add_argument("--output", default=None, help="Optional manifest output path")
    p_manifest.set_defaults(func=cmd_installer_manifest)

    def cmd_installer_verify(args: argparse.Namespace) -> int:
        try:
            manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
            result = verify_installer_bundle(args.root, manifest)
        except (OSError, ValueError, OnboardingError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1

    p_verify = sub.add_parser("installer-verify", help="Verify a local bundle against a G-14 manifest")
    p_verify.add_argument("--manifest", required=True)
    p_verify.add_argument("--root", required=True, help="Extracted bundle root directory")
    p_verify.set_defaults(func=cmd_installer_verify)

    def cmd_onboarding_checklist(_args: argparse.Namespace) -> int:
        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            print(json.dumps(get_onboarding_checklist(conn), indent=2))
        finally:
            conn.close()
        return 0

    p_checklist = sub.add_parser("onboarding-checklist", help="Print manual G-14 onboarding sign-off status")
    p_checklist.set_defaults(func=cmd_onboarding_checklist)

    def cmd_rfp_matrix(args: argparse.Namespace) -> int:
        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            matrix = build_procurement_matrix(conn, cfg)
        finally:
            conn.close()
        text = procurement_matrix_csv(matrix) if args.format == "csv" else json.dumps(matrix, indent=2)
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            _write_text_lf(out, text + ("\n" if args.format == "json" else ""))
            print(f"Wrote PHI-free {args.format} RFP/RFI evidence matrix to {out}")
        else:
            print(text, end="" if args.format == "csv" else "\n")
        return 0

    p_rfp = sub.add_parser("rfp-matrix", help="Export PHI-free G-21 requirement→evidence matrix")
    p_rfp.add_argument("--format", choices=("json", "csv"), default="json")
    p_rfp.add_argument("--output", default=None)
    p_rfp.set_defaults(func=cmd_rfp_matrix)

    def cmd_jurisdiction_pack(args: argparse.Namespace) -> int:
        code = str(args.region or "").strip().upper()
        if code == "ALL":
            result = list_jurisdiction_packs()
            text = json.dumps(result, indent=2)
            suffix = "all"
        elif code in JURISDICTION_PACKS:
            cfg = load_config()
            conn = connect(cfg["DB_PATH"])
            init_db(conn)
            try:
                pack = build_jurisdiction_pack(code, conn, cfg)
            finally:
                conn.close()
            text = jurisdiction_pack_csv(pack) if args.format == "csv" else json.dumps(pack, indent=2)
            suffix = code.lower()
        else:
            print(f"Error: unknown region '{args.region}' (expected CN, SG, AU, or ALL)", file=sys.stderr)
            return 1
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            _write_text_lf(out, text + ("\n" if args.format == "json" else ""))
            print(f"Wrote PHI-free draft {suffix} jurisdiction pack ({args.format}) to {out}")
        else:
            print(text, end="" if args.format == "csv" else "\n")
        return 0

    p_jur = sub.add_parser("jurisdiction-pack", help="Export PHI-free draft G-26 regional compliance mapping")
    p_jur.add_argument("--region", required=True, help="CN, SG, AU, or ALL")
    p_jur.add_argument("--format", choices=("json", "csv"), default="json")
    p_jur.add_argument("--output", default=None)
    p_jur.set_defaults(func=cmd_jurisdiction_pack)

    def cmd_evidence_sources(args: argparse.Namespace) -> int:
        import tempfile

        from cryptography.fernet import Fernet

        from . import create_app
        from .evidence_sources import validate_all_sources

        with tempfile.TemporaryDirectory() as tmp:
            app = create_app({
                "DATA_DIR": tmp,
                "DB_PATH": os.path.join(tmp, "evidence.db"),
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "evidence-source-check-only-32bytes",
                "SEED_DEMO": False,
            })
            result = validate_all_sources(app=app)
        text = json.dumps(result, indent=2)
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            _write_text_lf(out, text + "\n")
            print(f"Wrote PHI-free evidence-source validation report to {out}")
        else:
            print(text)
        return 0 if not result["unresolved"] else 1

    p_ev = sub.add_parser("evidence-sources", help="Validate all G-21/G-26 cited inspectable sources")
    p_ev.add_argument("--output", default=None)
    p_ev.set_defaults(func=cmd_evidence_sources)

    def cmd_acr_draft(args: argparse.Namespace) -> int:
        from .accessibility import acr_draft_csv, build_acr_draft

        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            draft = build_acr_draft(conn, cfg)
        finally:
            conn.close()
        text = acr_draft_csv(draft) if args.format == "csv" else json.dumps(draft, indent=2)
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            _write_text_lf(out, text + ("\n" if args.format == "json" else ""))
            print(f"Wrote PHI-free draft ACR/VPAT worksheet ({args.format}) to {out}")
        else:
            print(text, end="" if args.format == "csv" else "\n")
        return 0

    p_acr = sub.add_parser("acr-draft", help="Export PHI-free N-03 draft ACR/VPAT worksheet (not conformance)")
    p_acr.add_argument("--format", choices=("json", "csv"), default="json")
    p_acr.add_argument("--output", default=None)
    p_acr.set_defaults(func=cmd_acr_draft)

    def cmd_counsel_review_summary(args: argparse.Namespace) -> int:
        from .counsel_review import counsel_review_summary

        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            summary = counsel_review_summary(conn)
        finally:
            conn.close()
        text = json.dumps(summary, indent=2)
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            _write_text_lf(out, text + "\n")
            print(f"Wrote PHI-free counsel review summary to {out}")
        else:
            print(text)
        return 0

    p_cr = sub.add_parser("counsel-review-summary", help="Show PHI-free counsel/DPO review status for procurement/jurisdiction drafts")
    p_cr.add_argument("--output", default=None)
    p_cr.set_defaults(func=cmd_counsel_review_summary)

    def cmd_committee_evidence(args: argparse.Namespace) -> int:
        from .committee import committee_summary, decision_evidence_csv, list_decision_evidence

        cfg = load_config()
        conn = connect(cfg["DB_PATH"])
        init_db(conn)
        try:
            summary = committee_summary(conn)
            evidence = list_decision_evidence(conn, committee_uid=args.committee_uid or "", limit=args.limit)
        finally:
            conn.close()
        if args.format == "csv":
            text = decision_evidence_csv(evidence)
            suffix = ""
        else:
            text = json.dumps({"summary": summary, "evidence": evidence}, indent=2)
            suffix = "\n"
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True, exist_ok=True)
            _write_text_lf(out, text + suffix)
            print(f"Wrote PHI-free committee evidence export ({args.format}) to {out}")
        else:
            print(text, end=suffix)
        return 0

    p_ce = sub.add_parser("committee-evidence", help="Export PHI-free governance committee summary and decision review evidence (non-clinical)")
    p_ce.add_argument("--committee-uid", default="")
    p_ce.add_argument("--limit", type=int, default=100)
    p_ce.add_argument("--format", choices=("json", "csv"), default="json")
    p_ce.add_argument("--output", default=None)
    p_ce.set_defaults(func=cmd_committee_evidence)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
