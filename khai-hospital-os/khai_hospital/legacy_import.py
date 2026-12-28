"""G-09 — Versioned legacy-EMR CSV mapping and backfill (dry-run by default).

Design boundary:
- Explicit, frozen mapping profiles (``legacy-emr-v1``); no heuristic column guessing.
- Minimum-necessary input: CSVs with PHI-like headers (name, MRN, DOB, phone,
  national ID, address, ...) are rejected before any row is parsed.
- Dry-run by default. ``--execute`` requires a clean validation pass, an operator
  label, no active continuity outage, and SHADOW_MODE off.
- Idempotent, additive-only backfill into ``patients`` and ``observations``.
  Existing rows are never overwritten; no EWS, agent, proposal, order, or review
  task is generated. ``clinical_actions`` is always zero.
- Batch records and audit entries contain only aggregate counts, error codes,
  mapping version, and source-file SHA-256 — never patient codes or values.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import now_iso
from .interoperability import LOINC_MAP
from .security import append_audit

CODE_RE = re.compile(r"^[A-Z0-9_-]{3,24}$")
REGION_RE = re.compile(r"^[A-Z]{2,3}$")
LOINC_RE = re.compile(r"^\d{4,5}-\d$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")

FORBIDDEN_HEADER_TOKENS = (
    "name", "mrn", "dob", "birth", "phone", "mobile", "email", "address",
    "nric", "ic_no", "ic_number", "aadhaar", "passport", "national_id",
    "ssn", "biometric", "photo", "diagnosis_text", "clinical_note",
)

BACKFILL_NOTICE = (
    "Additive, idempotent legacy-EMR backfill of pseudonymous cohort codes and "
    "mapped observations only. No PHI columns accepted, no clinical actions, "
    "no EWS/agent runs, no auto-overwrite of existing records. This is a data "
    "mapping tool, not certified EMR interoperability or clinical validation."
)

MAPPING_PROFILES: dict[str, dict[str, Any]] = {
    "legacy-emr-v1": {
        "version": "legacy-emr-v1",
        "description": "Minimum-necessary cohort code + mapped numeric observation backfill",
        "required_columns": ("participant_code", "observed_at", "loinc_code", "value_num", "unit"),
        "optional_columns": ("age_band", "sex", "ward_or_clinic", "region_code"),
        "default_age_band": "40_49",
        "default_sex": "unknown",
        "default_ward": "Outpatient Chronic Care",
        "default_region": "SG",
        "allowed_age_bands": frozenset({"0_9", "10_19", "20_29", "30_39", "40_49", "50_59", "60_69", "70_plus", "unknown"}),
        "allowed_sex": frozenset({"male", "female", "other", "unknown"}),
        "allowed_units": frozenset({"mm[Hg]", "/min", "mg/dL", "kg", "%", "Cel", "bpm"}),
        "loinc_display": {loinc: display for loinc, (display, _, _) in LOINC_MAP.items()},
    },
}


class LegacyImportError(Exception):
    def __init__(self, message: str, *, code: str = "legacy_import_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def get_mapping_profile(version: str) -> dict[str, Any]:
    profile = MAPPING_PROFILES.get(str(version or "").strip())
    if not profile:
        raise LegacyImportError(
            f"unknown mapping profile '{version}'; available: {', '.join(MAPPING_PROFILES)}",
            code="unknown_mapping_version",
        )
    return profile


def _normalise_timestamp(value: str) -> str | None:
    text = str(value or "").strip()
    if DATE_RE.match(text):
        return f"{text}T00:00:00Z"
    if ISO_RE.match(text):
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return None


def _valid_number(value: str) -> float | None:
    try:
        num = float(str(value or "").strip())
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _safe_error(message: str) -> str:
    """Single-line error code without raw values (no PHI leakage in logs)."""
    return re.sub(r"[^a-z0-9_:-]", "_", message.lower().strip())[:80]


def preview_mapping(version: str) -> dict[str, Any]:
    profile = get_mapping_profile(version)
    return {
        "mapping_version": profile["version"],
        "description": profile["description"],
        "required_columns": list(profile["required_columns"]),
        "optional_columns": list(profile["optional_columns"]),
        "forbidden_header_tokens": list(FORBIDDEN_HEADER_TOKENS),
        "allowed_age_bands": sorted(profile["allowed_age_bands"]),
        "allowed_sex": sorted(profile["allowed_sex"]),
        "allowed_units": sorted(profile["allowed_units"]),
        "loinc_display": dict(profile["loinc_display"]),
        "notice": BACKFILL_NOTICE,
    }


def import_legacy_csv(
    conn: sqlite3.Connection,
    *,
    file_path: str | Path,
    mapping_version: str,
    source_label: str = "legacy_emr",
    operator: str = "cli",
    execute: bool = False,
    max_rows: int = 10000,
    region_code: str = "GLOBAL",
    shadow_mode: bool = False,
) -> dict[str, Any]:
    profile = get_mapping_profile(mapping_version)
    path = Path(file_path)
    if not path.is_file():
        raise LegacyImportError("CSV file not found", code="file_not_found", status=404)
    if max_rows < 1 or max_rows > 50000:
        raise LegacyImportError("max_rows must be between 1 and 50000", code="invalid_max_rows")
    raw = path.read_bytes()
    source_sha256 = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise LegacyImportError("CSV must be UTF-8 encoded", code="invalid_encoding") from exc
    reader = csv.DictReader(text.splitlines())
    headers = [str(h or "").strip() for h in (reader.fieldnames or [])]
    lowered = [h.lower() for h in headers]
    if not headers:
        raise LegacyImportError("CSV has no header row", code="missing_header")
    for h in lowered:
        if any(tok in h for tok in FORBIDDEN_HEADER_TOKENS):
            raise LegacyImportError(
                "CSV contains a PHI-like header; only the published minimum-necessary columns are allowed",
                code="phi_columns_not_allowed",
            )
    missing = [c for c in profile["required_columns"] if c not in lowered]
    if missing:
        raise LegacyImportError(
            f"CSV missing required mapped columns: {', '.join(missing)}",
            code="missing_required_columns",
        )
    if len(lowered) != len(set(lowered)):
        raise LegacyImportError("CSV contains duplicate header names", code="duplicate_headers")

    if execute:
        if shadow_mode:
            raise LegacyImportError("observe-only shadow mode forbids backfill writes", code="shadow_mode_read_only", status=403)
        from .continuity import get_active_outage

        if get_active_outage(conn):
            raise LegacyImportError("active outage pauses clinical writes", code="continuity_outage_active", status=409)

    existing_patients = {r["code"] for r in conn.execute("SELECT code FROM patients").fetchall()}
    existing_obs = {
        (r["code"], r["loinc_code"], r["observed_at"])
        for r in conn.execute(
            "SELECT code, loinc_code, observed_at FROM observations WHERE source = 'legacy_emr_backfill'"
        ).fetchall()
    }

    planned_patients: dict[str, dict[str, Any]] = {}
    planned_obs: list[tuple[Any, ...]] = []
    errors: list[dict[str, Any]] = []
    skipped_reasons: dict[str, int] = {}
    seen_in_file_obs: set[tuple[str, str, str]] = set()
    row_count = 0

    def skip(reason: str) -> None:
        skipped_reasons[reason] = skipped_reasons.get(reason, 0) + 1

    for row_num, row in enumerate(reader, start=2):
        if row_num - 2 >= max_rows:
            break
        row_count += 1
        if None in row:
            errors.append({"row": row_num, "code": "extra_columns"})
            continue
        values = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
        try:
            code = values.get("participant_code", "").upper()
            if not CODE_RE.match(code):
                raise LegacyImportError("Invalid participant code", code="invalid_participant_code")
            ts = _normalise_timestamp(values.get("observed_at", ""))
            if not ts:
                raise LegacyImportError("Invalid observed_at", code="invalid_observed_at")
            loinc = values.get("loinc_code", "").strip()
            if not LOINC_RE.match(loinc):
                raise LegacyImportError("Invalid LOINC code", code="invalid_loinc_code")
            num = _valid_number(values.get("value_num", ""))
            if num is None:
                raise LegacyImportError("Invalid numeric value", code="invalid_value_num")
            unit = values.get("unit", "").strip()
            if unit not in profile["allowed_units"]:
                raise LegacyImportError("Unsupported UCUM unit", code="unsupported_ucum_unit")
            age_band = values.get("age_band") or profile["default_age_band"]
            if age_band not in profile["allowed_age_bands"]:
                raise LegacyImportError("Invalid age band", code="invalid_age_band")
            sex = (values.get("sex") or profile["default_sex"]).lower()
            if sex not in profile["allowed_sex"]:
                raise LegacyImportError("Invalid sex", code="invalid_sex")
            ward = (values.get("ward_or_clinic") or profile["default_ward"]).strip()[:120]
            reg = (values.get("region_code") or profile["default_region"]).strip().upper()
            if not REGION_RE.match(reg):
                raise LegacyImportError("Invalid region code", code="invalid_region_code")
        except LegacyImportError as exc:
            if len(errors) < 50:
                errors.append({"row": row_num, "code": _safe_error(exc.code)})
            continue

        key = (code, loinc, ts)
        if key in existing_obs or key in seen_in_file_obs:
            skip("duplicate_observation")
            continue
        seen_in_file_obs.add(key)
        if code not in existing_patients and code not in planned_patients:
            planned_patients[code] = {
                "code": code,
                "age_band": age_band,
                "sex": sex,
                "ward": ward,
                "region": reg,
            }
        display = profile["loinc_display"].get(loinc, f"Mapped LOINC {loinc}")
        planned_obs.append((code, "legacy_emr_backfill", loinc, display, num, unit, ts))

    if errors and execute:
        raise LegacyImportError(
            "validation errors found; refusing --execute (fix CSV and re-run dry-run first)",
            code="validation_errors",
        )

    batch_uid = f"LEG-{uuid.uuid4().hex[:10].upper()}"
    phase = "applied" if execute else "dry_run"
    inserted_patients = 0
    inserted_obs = 0
    if execute:
        ts_now = now_iso()
        for p in planned_patients.values():
            cur = conn.execute(
                """INSERT OR IGNORE INTO patients
                   (code, age_band, sex, ward_or_clinic, region_code, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (p["code"], p["age_band"], p["sex"], p["ward"], p["region"], ts_now, ts_now),
            )
            inserted_patients += cur.rowcount
        for obs in planned_obs:
            conn.execute(
                """INSERT INTO observations
                   (code, source, loinc_code, display, value_num, unit, observed_at, raw_ref, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (*obs, source_label[:120], ts_now),
            )
            inserted_obs += 1
        report: dict[str, Any] = {
            "batch_uid": batch_uid,
            "phase": phase,
            "mapping_version": profile["version"],
            "source_label": str(source_label or "legacy_emr").strip()[:120],
            "source_sha256": source_sha256,
            "row_count": row_count,
            "inserted_patients": inserted_patients,
            "inserted_observations": inserted_obs,
            "skipped": sum(skipped_reasons.values()),
            "skipped_reasons": skipped_reasons,
            "error_count": len(errors),
            "error_codes": sorted({e["code"] for e in errors}),
            "operator": operator,
            "recorded_at": ts_now,
            "clinical_actions": 0,
            "phi_free": True,
            "notice": BACKFILL_NOTICE,
        }
        conn.execute(
            """INSERT INTO legacy_import_batches
               (batch_uid, mapping_version, source_label, source_sha256, phase, row_count,
                inserted_patients, inserted_observations, skipped, errors_json, report_json, operator, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                batch_uid,
                profile["version"],
                report["source_label"],
                source_sha256,
                phase,
                row_count,
                inserted_patients,
                inserted_obs,
                report["skipped"],
                json.dumps(errors, separators=(",", ":"), sort_keys=True),
                json.dumps(report, separators=(",", ":"), sort_keys=True),
                operator,
                ts_now,
            ),
        )
        append_audit(
            conn,
            actor=operator,
            role="admin",
            action="legacy_emr_backfill_applied",
            resource_type="legacy_import_batch",
            resource_id=batch_uid,
            region_code=region_code,
            detail={
                "mapping_version": profile["version"],
                "source_sha256": source_sha256,
                "row_count": row_count,
                "inserted_patients": inserted_patients,
                "inserted_observations": inserted_obs,
                "skipped": report["skipped"],
                "error_count": len(errors),
                "clinical_actions": 0,
            },
        )
        conn.commit()
    else:
        report = {
            "batch_uid": batch_uid,
            "phase": phase,
            "mapping_version": profile["version"],
            "source_label": str(source_label or "legacy_emr").strip()[:120],
            "source_sha256": source_sha256,
            "row_count": row_count,
            "would_insert_patients": len(planned_patients),
            "would_insert_observations": len(planned_obs),
            "skipped_reasons": skipped_reasons,
            "error_count": len(errors),
            "error_codes": sorted({e["code"] for e in errors}),
            "errors_preview": errors[:20],
            "operator": operator,
            "clinical_actions": 0,
            "phi_free": True,
            "notice": BACKFILL_NOTICE,
            "execute_required": True,
        }
    return report


def list_import_batches(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT batch_uid, mapping_version, source_label, source_sha256, phase, row_count, "
        "inserted_patients, inserted_observations, skipped, operator, created_at "
        "FROM legacy_import_batches ORDER BY created_at DESC"
    ).fetchall()
    return [dict(r) for r in rows]
