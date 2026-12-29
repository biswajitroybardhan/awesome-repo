"""N-07 — Federated multi-site PHI-free aggregate benchmarking (local-only).

Each site computes its own aggregate metrics locally and suppresses small cells
(``k_threshold``, default 5). Only the resulting PHI-free aggregate JSON is
exported for operator-mediated combination; **no patient-level record, patient
code, drug name, prescriber name, or clinical free text ever leaves a site**.
There is no network transfer or central patient-data store: submissions are
imported/exported by the operator.

This is a statistical aggregation aid, not cryptographic/privacy-preserving
computation (MPC/DP), not regulatory anonymisation certification, and not a
validated clinical quality measure.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from typing import Any

from .db import now_iso
from .security import append_audit

METRICS = (
    "patient_count",
    "active_med_order_count",
    "pending_proposal_count",
    "resolved_task_count",
    "dispense_count",
    "audit_entry_count",
    "paper_marker_count",
)
SITE_CODE_RE = re.compile(r"^[A-Z0-9_-]{1,32}$")
PERIOD_RE = re.compile(r"^[A-Z0-9_-]{1,24}$")
FORBIDDEN_TEXT = ("SGP01", "CHN01", "AUS01", "IND01", "Amoxicillin", "Metformin")
NOTICE = (
    "PHI-free aggregate benchmarking only. Small cells are suppressed and at "
    "least two sites are required for a chain rollup. No patient-level data is "
    "transferred or centrally stored. Not differential privacy, MPC, "
    "anonymisation certification, or a validated clinical quality measure."
)


class BenchmarkError(ValueError):
    def __init__(self, message: str, *, code: str = "bad_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _clean(value: Any, limit: int = 120) -> str:
    return str(value or "").strip().upper()[:limit]


def _k(value: Any) -> int:
    try:
        k = int(value)
    except (TypeError, ValueError) as exc:
        raise BenchmarkError("k_threshold must be an integer.") from exc
    return max(2, min(k, 50))


def _suppress(metrics: dict[str, int], k: int) -> tuple[dict[str, int | None], list[str]]:
    clean, suppressed = {}, []
    for key in METRICS:
        val = int(metrics.get(key, 0))
        if val < k:
            clean[key] = None
            suppressed.append(key)
        else:
            clean[key] = val
    return clean, suppressed


def aggregate_site_metrics(
    conn: sqlite3.Connection, *, site_code: str, k_threshold: int = 5
) -> dict[str, Any]:
    """Compute strictly aggregate local metrics; never reads patient identifiers into output."""
    site = _clean(site_code)
    if not SITE_CODE_RE.match(site):
        raise BenchmarkError("Invalid site_code.")
    known = conn.execute("SELECT 1 FROM tenant_sites WHERE site_code = ? AND active = 1", (site,)).fetchone()
    if not known:
        raise BenchmarkError("Unknown or inactive site_code.", code="not_found", status=404)
    k = _k(k_threshold)
    raw = {
        "patient_count": conn.execute("SELECT COUNT(*) AS n FROM patients WHERE site_code = ?", (site,)).fetchone()["n"],
        "active_med_order_count": conn.execute("SELECT COUNT(*) AS n FROM med_orders WHERE status = 'active'").fetchone()["n"],
        "pending_proposal_count": conn.execute("SELECT COUNT(*) AS n FROM agent_proposals WHERE decision IS NULL OR decision = 'pending'").fetchone()["n"],
        "resolved_task_count": conn.execute("SELECT COUNT(*) AS n FROM review_tasks WHERE status = 'resolved'").fetchone()["n"],
        "dispense_count": conn.execute("SELECT COUNT(*) AS n FROM med_dispenses").fetchone()["n"],
        "audit_entry_count": conn.execute("SELECT COUNT(*) AS n FROM audit_log").fetchone()["n"],
        "paper_marker_count": conn.execute("SELECT COUNT(*) AS n FROM continuity_paper_markers").fetchone()["n"],
    }
    clean, suppressed = _suppress(raw, k)
    return {
        "site_code": site,
        "k_threshold": k,
        "metrics": clean,
        "suppressed_cells": suppressed,
        "phi_free": True,
        "no_patient_level_data": True,
        "notice": NOTICE,
    }


def prepare_submission(
    conn: sqlite3.Connection, *, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    """Compute and store one site's PHI-free aggregate submission locally."""
    if role != "admin":
        raise BenchmarkError("Only an admin may prepare a benchmark submission.", status=403)
    site_code = _clean(payload.get("site_code"))
    period = _clean(payload.get("period"), 24)
    if not PERIOD_RE.match(period):
        raise BenchmarkError("Period must be a short label such as '2026-Q4'.")
    k = _k(payload.get("k_threshold", 5))
    agg = aggregate_site_metrics(conn, site_code=site_code, k_threshold=k)
    digest = hashlib.sha256(
        json.dumps(agg["metrics"], separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).hexdigest()
    uid = "fbn_" + uuid.uuid4().hex[:16]
    conn.execute(
        """INSERT INTO federated_benchmark_submissions
           (submission_uid, site_code, period, metrics_sha256, metrics_json, k_threshold,
            submitted_by, submitted_role, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (uid, site_code, period, digest,
         json.dumps(agg["metrics"], separators=(",", ":"), sort_keys=True),
         k, actor, role, now_iso()),
    )
    append_audit(
        conn, actor=actor, role=role, action="federated_benchmark_submission_prepared",
        resource_type="federated_benchmark", resource_id=uid,
        region_code=region_code,
        detail={"site_code": site_code, "period": period, "metrics_sha256": digest, "phi_free": True},
    )
    return get_submission(conn, uid)


def _public(row) -> dict[str, Any]:
    return {
        "submission_uid": row["submission_uid"],
        "site_code": row["site_code"],
        "period": row["period"],
        "metrics": json.loads(row["metrics_json"]),
        "metrics_sha256": row["metrics_sha256"],
        "k_threshold": int(row["k_threshold"]),
        "submitted_by": row["submitted_by"],
        "created_at": row["created_at"],
        "phi_free": True,
        "no_patient_level_data": True,
        "notice": NOTICE,
    }


def get_submission(conn: sqlite3.Connection, uid: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM federated_benchmark_submissions WHERE submission_uid = ?", (uid,)
    ).fetchone()
    if not row:
        raise BenchmarkError("Benchmark submission not found.", code="not_found", status=404)
    return _public(row)


def list_submissions(conn: sqlite3.Connection, *, period: str = "", limit: int = 50) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 50), 200))
    if period:
        rows = conn.execute(
            "SELECT * FROM federated_benchmark_submissions WHERE period = ? ORDER BY created_at DESC LIMIT ?",
            (_clean(period, 24), limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM federated_benchmark_submissions ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [_public(r) for r in rows]


def combine_submissions(submissions: list[dict[str, Any]], *, k_threshold: int = 5) -> dict[str, Any]:
    """Combine operator-imported aggregate submissions from distinct sites only.

    Refuses to roll up fewer than two distinct sites and suppresses any metric
    whose aggregate falls below ``k_threshold`` or whose cells were suppressed
    at source.
    """
    if len(submissions) < 2:
        raise BenchmarkError("At least two site submissions are required for a chain rollup.")
    k = _k(k_threshold)
    sites: dict[str, dict[str, Any]] = {}
    for sub in submissions:
        if not isinstance(sub, dict):
            raise BenchmarkError("Each submission must be an object.")
        site = _clean(sub.get("site_code"))
        if not SITE_CODE_RE.match(site):
            raise BenchmarkError("Invalid site_code in submission.")
        metrics = sub.get("metrics")
        if not isinstance(metrics, dict):
            raise BenchmarkError(f"Submission for {site} has no aggregate metrics object.")
        extra = set(metrics) - set(METRICS)
        if extra:
            raise BenchmarkError(f"Submission for {site} contains non-allowlisted metrics.", code="invalid_metric", status=400)
        if site in sites:
            raise BenchmarkError(f"Duplicate site submission for {site}.", code="duplicate_site", status=409)
        sites[site] = metrics
    if len(sites) < 2:
        raise BenchmarkError("At least two distinct sites are required.")

    combined: dict[str, int | None] = {}
    suppressed: list[str] = []
    for key in METRICS:
        vals = [s.get(key) for s in sites.values()]
        if any(v is None for v in vals):
            combined[key] = None
            suppressed.append(key)
            continue
        try:
            total = sum(int(v) for v in vals)
        except (TypeError, ValueError) as exc:
            raise BenchmarkError(f"Non-numeric aggregate value for '{key}'.") from exc
        if total < k:
            combined[key] = None
            suppressed.append(key)
        else:
            combined[key] = total
    payload = {
        "version": "federated-benchmark-v1",
        "site_count": len(sites),
        "sites": sorted(sites),
        "k_threshold": k,
        "combined_metrics": combined,
        "suppressed_cells": suppressed,
        "phi_free": True,
        "no_patient_level_data": True,
        "centralised_phi": False,
        "network_transfer": False,
        "notice": NOTICE,
    }
    text = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    for forbidden in FORBIDDEN_TEXT:
        if forbidden in text:
            raise BenchmarkError("Submission contains forbidden non-aggregate text.", code="phi_detected", status=400)
    return payload


def benchmark_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT site_code, period, COUNT(*) AS n FROM federated_benchmark_submissions "
        "GROUP BY site_code, period ORDER BY site_code, period"
    ).fetchall()
    return {
        "version": "federated-benchmark-v1",
        "submission_count": sum(int(r["n"]) for r in rows),
        "site_period_counts": [
            {"site_code": r["site_code"], "period": r["period"], "count": int(r["n"])} for r in rows
        ],
        "phi_free": True,
        "no_patient_level_data": True,
        "network_transfer": False,
        "notice": NOTICE,
    }
