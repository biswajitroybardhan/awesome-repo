"""Synthetic scale, SQLite WAL concurrency, and staged DR restore benchmark.

Generates a non-PHI synthetic cohort (default 1,000 patients; pass --patients 25000
for HOSPITAL_ENTERPRISE quota stress testing), exercises concurrent HTTP reads/writes
against a live Waitress/Werkzeug server over WAL SQLite, and executes a real
WAL online backup + dr_readiness restore drill to measure real RTO/integrity.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cryptography.fernet import Fernet
from werkzeug.serving import make_server

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from khai_hospital import create_app
from khai_hospital.db import connect, now_iso
from khai_hospital.dr_readiness import evaluate_dr_readiness, run_restore_drill
from khai_hospital.seed import DEFAULT_STAFF_PASSWORD


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 2)


def _seed_synthetic_scale(db_path: str, target_patients: int) -> None:
    conn = connect(db_path)
    ts = now_iso()
    sites = ("SITE-SG", "SITE-CN", "SITE-AU", "SITE-IN")
    regions = ("SG", "CN", "AU", "IN")
    wards = ("Outpatient Chronic Care", "Cardiology Ward", "Endocrinology", "Telemetry")
    existing = conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
    to_insert = max(0, target_patients - int(existing))
    if to_insert > 0:
        patient_rows = []
        obs_rows = []
        for i in range(to_insert):
            code = f"BM{i + 1:06d}"
            idx = i % 4
            patient_rows.append(
                (
                    code,
                    "50-59",
                    "unknown",
                    wards[idx],
                    regions[idx],
                    '["hypertension"]',
                    "dr.chen",
                    "standard",
                    ts,
                    ts,
                    sites[idx],
                )
            )
            obs_rows.append(
                (
                    code,
                    "benchmark",
                    "8480-6",
                    "Systolic BP",
                    124.0 + (i % 25),
                    "",
                    "mmHg",
                    "N",
                    ts,
                    "bm",
                    ts,
                )
            )
        conn.executemany(
            """INSERT OR IGNORE INTO patients
               (code, age_band, sex, ward_or_clinic, region_code, conditions_json,
                assigned_clinician, risk_tier, created_at, updated_at, site_code)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            patient_rows,
        )
        conn.executemany(
            """INSERT INTO observations
               (code, source, loinc_code, display, value_num, value_text, unit,
                interpretation, observed_at, raw_ref, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            obs_rows,
        )
        conn.commit()
    conn.close()


def _http_json(url: str, *, method: str = "GET", headers: dict[str, str] | None = None, payload: dict | None = None) -> tuple[int, float]:
    t0 = time.perf_counter()
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
            status = int(resp.status)
    except urllib.error.HTTPError as exc:
        exc.read()
        status = int(exc.code)
    return status, (time.perf_counter() - t0) * 1000.0


def run_scale_dr_benchmark(*, patients: int = 1000, concurrency: int = 8, requests_per_worker: int = 6) -> dict:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "scale_bench.db")
        app = create_app(
            {
                "DATA_DIR": tmpdir,
                "DB_PATH": db_path,
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "benchmark-jwt-secret-32-bytes-minimum",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
                "RATE_LIMIT_ENABLED": False,
            }
        )
        _seed_synthetic_scale(db_path, patients)

        server = make_server("127.0.0.1", 0, app, threaded=True)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"
        try:
            # Obtain staff JWT token and portal token once.
            login_req = urllib.request.Request(
                f"{base}/api/auth/login",
                data=json.dumps({"username": "dr.chen", "password": DEFAULT_STAFF_PASSWORD}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(login_req, timeout=10) as r:
                staff_token = json.loads(r.read().decode("utf-8"))["token"]

            pt_req = urllib.request.Request(
                f"{base}/api/portal/login",
                data=json.dumps({"access_code": "khai-portal-demo-SGP01-2026", "pin": "246810"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(pt_req, timeout=10) as r:
                portal_token = json.loads(r.read().decode("utf-8"))["token"]

            staff_headers = {"Authorization": f"Bearer {staff_token}"}
            portal_headers = {"Authorization": f"Bearer {portal_token}"}

            latencies: list[float] = []
            failures: list[str] = []
            lock = threading.Lock()

            def _worker(worker_id: int) -> None:
                local_lats: list[float] = []
                local_fail: list[str] = []
                for step in range(requests_per_worker):
                    if step % 3 == 0:
                        st, ms = _http_json(f"{base}/api/ops/resource-model", headers=staff_headers)
                    elif step % 3 == 1:
                        st, ms = _http_json(f"{base}/api/dashboard", headers=staff_headers)
                    else:
                        st, ms = _http_json(
                            f"{base}/api/portal/readings",
                            method="POST",
                            headers=portal_headers,
                            payload={"bp_sys": 122 + (worker_id % 10), "bp_dia": 78},
                        )
                    local_lats.append(ms)
                    if st >= 400:
                        local_fail.append(f"w{worker_id}-s{step}:HTTP_{st}")
                with lock:
                    latencies.extend(local_lats)
                    failures.extend(local_fail)

            t_conc0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                list(pool.map(_worker, range(concurrency)))
            conc_seconds = round(time.perf_counter() - t_conc0, 3)
        finally:
            server.shutdown()

        # WAL-consistent backup + real staged restore drill.
        backup_path = Path(tmpdir) / "scale_backup.db"
        drill_target = Path(tmpdir) / "scale_restored.db"
        report_path = Path(tmpdir) / "dr_drill_report.json"

        t_bak0 = time.perf_counter()
        src_conn = connect(db_path)
        bak_conn = sqlite3.connect(str(backup_path))
        try:
            src_conn.backup(bak_conn)
        finally:
            bak_conn.close()
            src_conn.close()
        backup_seconds = round(time.perf_counter() - t_bak0, 3)

        t_dr0 = time.perf_counter()
        drill = run_restore_drill(
            source_backup=str(backup_path),
            target_db=str(drill_target),
            report_path=str(report_path),
            app_name="KHAI Hospital OS",
            app_version=str(app.config.get("APP_VERSION", "2.1.0")),
            rpo_minutes_target=60,
            rto_minutes_target=30,
        )
        restore_drill_seconds = round(time.perf_counter() - t_dr0, 3)
        readiness = evaluate_dr_readiness(
            {
                "DB_PATH": db_path,
                "DR_RPO_MINUTES": 60,
                "DR_RTO_MINUTES": 30,
                "DR_DRILL_REPORT_PATH": str(report_path),
            }
        )

        latencies.sort()
        db_size_mb = round(Path(db_path).stat().st_size / (1024.0 * 1024.0), 2)
        return {
            "ok": len(failures) == 0 and bool(drill.get("ok")) and readiness["evidence_gap"]["status"] == "evidenced",
            "patients_seeded": patients,
            "concurrency": concurrency,
            "total_requests": len(latencies),
            "concurrent_wall_seconds": conc_seconds,
            "failures": failures,
            "latency_ms": {
                "p50": _percentile(latencies, 50),
                "p95": _percentile(latencies, 95),
                "p99": _percentile(latencies, 99),
                "max": round(max(latencies), 2) if latencies else 0.0,
            },
            "db_size_mb": db_size_mb,
            "backup_seconds": backup_seconds,
            "restore_drill_seconds": restore_drill_seconds,
            "drill": {
                "integrity_check": drill.get("integrity_check"),
                "audit_chain_valid": drill.get("audit_chain_valid"),
                "measured_rpo_minutes": drill.get("measured_rpo_minutes"),
                "measured_rto_minutes": drill.get("measured_rto_minutes"),
            },
            "ha_dr_status": readiness["evidence_gap"]["status"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="KHAI Hospital OS synthetic scale & DR benchmark")
    parser.add_argument("--patients", type=int, default=1000, help="Synthetic cohort size (e.g. 25000)")
    parser.add_argument("--concurrency", type=int, default=8, help="Concurrent HTTP workers")
    parser.add_argument("--requests-per-worker", type=int, default=6, help="HTTP requests per worker")
    parser.add_argument("--out", default="", help="Optional path to write JSON benchmark report")
    args = parser.parse_args()

    result = run_scale_dr_benchmark(
        patients=max(10, args.patients),
        concurrency=max(1, args.concurrency),
        requests_per_worker=max(1, args.requests_per_worker),
    )
    rendered = json.dumps(result, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
