"""Administrative CLI for production bootstrap, staff creation, and encrypted DB backups."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .config import load_config
from .db import connect, init_db, now_iso
from .medication_adherence import run_adherence_sweep
from .security import append_audit, hash_password, verify_audit_chain
from .sustainability import run_retention


def cmd_create_admin(args: argparse.Namespace) -> int:
    cfg = load_config()
    if len(args.password) < 12:
        print("Error: password must be at least 12 characters", file=sys.stderr)
        return 1
    conn = connect(cfg["DB_PATH"])
    init_db(conn)
    ts = now_iso()
    conn.execute(
        """INSERT INTO users (username, display_name, role, department, password_hash, active, created_at)
           VALUES (?, ?, 'admin', 'Digital Health IT', ?, 1, ?)
           ON CONFLICT(username) DO UPDATE SET password_hash = excluded.password_hash, active = 1""",
        (args.username, args.display_name, hash_password(args.password), ts),
    )
    append_audit(
        conn,
        actor="cli",
        role="admin",
        action="admin_provisioned",
        resource_type="user",
        resource_id=args.username,
        region_code=cfg["DEFAULT_REGION"],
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


def cmd_meds_sweep(_args: argparse.Namespace) -> int:
    cfg = load_config()
    conn = connect(cfg["DB_PATH"])
    init_db(conn)
    res = run_adherence_sweep(conn, actor="cli_scheduler", role="coordinator", region_code=cfg["DEFAULT_REGION"])
    conn.close()
    print(json.dumps(res, indent=2, sort_keys=True))
    return 0


def main() -> int:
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

    p_aud = sub.add_parser("verify-audit", help="Verify SHA-256 audit hash chain integrity")
    p_aud.set_defaults(func=cmd_verify_audit)

    p_ret = sub.add_parser("retention", help="Preview or execute data-retention archival")
    p_ret.add_argument("--days", type=int, default=None, help="Retention window for observations/day records")
    p_ret.add_argument("--hl7-days", type=int, default=None, help="Retention window for raw HL7 inbox messages")
    p_ret.add_argument("--execute", action="store_true", help="Actually delete (default is a dry-run preview)")
    p_ret.set_defaults(func=cmd_retention)

    p_med = sub.add_parser("meds-sweep", help="Extend schedules and escalate missed or mistimed doses")
    p_med.set_defaults(func=cmd_meds_sweep)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
