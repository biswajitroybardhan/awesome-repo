"""Drug reference import (WHO EML CSV, etc.) and search helpers.

Data is reference/decision-support only. All imports must include provenance (source, version, license).
Do not import datasets you do not have rights to use/distribute.
"""

from __future__ import annotations

import csv
import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def import_who_eml_csv(
    conn,
    *,
    csv_path: str | Path,
    list_version: str,
    license_note: str = "WHO Model List of Essential Medicines (see WHO terms).",
    source_url: str = "https://www.who.int/groups/expert-committee-on-selection-and-use-of-essential-medicines/essential-medicines-lists",
    section_col: str = "section",
    name_col: str = "name",
    formulation_col: str = "formulation",
    imported_by: str = "system",
    notes: str = "",
) -> dict[str, Any]:
    """Import a simple WHO EML CSV.

    Expected columns (configurable): section, name, formulation (optional).
    Each row becomes/updates a drug_master entry (by canonical name, case-insensitive match on name)
    and adds a drug_formulary_flags row for list_name='WHO_EML' with list_version.
    """
    p = Path(csv_path)
    if not p.exists():
        raise FileNotFoundError(f"CSV not found: {p}")
    digest = _sha256_file(p)
    batch_id = f"DRUGBATCH-{uuid.uuid4().hex[:12].upper()}"
    now = _iso(_utcnow())
    conn.execute(
        """INSERT INTO drug_import_batches
           (batch_id, source, source_version, license_note, file_name, file_sha256,
            row_count, inserted_count, skipped_count, error_count, imported_by, imported_at, notes)
           VALUES (?, 'WHO_EML', ?, ?, ?, ?, 0, 0, 0, 0, ?, ?, ?)""",
        (batch_id, list_version.strip(), license_note.strip(), p.name, digest, imported_by, now, notes[:500]),
    )
    conn.commit()

    inserted = 0
    skipped = 0
    errors = 0
    row_count = 0

    with p.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            row_count += 1
            try:
                raw_name = (row.get(name_col) or "").strip()
                if not raw_name:
                    skipped += 1
                    continue
                section = (row.get(section_col) or "").strip()
                formulation = (row.get(formulation_col) or "").strip()
                canonical = raw_name
                # find existing by exact case-insensitive match in drug_names (generic/canonical) or drug_master
                existing = conn.execute(
                    """SELECT dm.drug_id FROM drug_master dm
                       WHERE lower(dm.canonical_name) = lower(?)
                       LIMIT 1""",
                    (canonical,),
                ).fetchone()
                if not existing:
                    existing = conn.execute(
                        """SELECT dn.drug_id FROM drug_names dn
                           WHERE lower(dn.name) = lower(?) AND dn.name_type IN ('generic','canonical')
                           LIMIT 1""",
                        (canonical,),
                    ).fetchone()
                if existing:
                    drug_id = existing["drug_id"]
                else:
                    drug_id = f"DRUG-{uuid.uuid4().hex[:14].upper()}"
                    conn.execute(
                        """INSERT INTO drug_master (drug_id, canonical_name, drug_type, status, created_at, updated_at)
                           VALUES (?, ?, 'reference', 'active', ?, ?)""",
                        (drug_id, canonical, now, now),
                    )
                    conn.execute(
                        """INSERT OR IGNORE INTO drug_names (drug_id, name, name_type, language, country, source)
                           VALUES (?, ?, 'generic', 'en', '', 'WHO_EML')""",
                        (drug_id, canonical),
                    )
                    inserted += 1

                conn.execute(
                    """INSERT INTO drug_formulary_flags
                       (drug_id, list_name, list_version, formulation_note, section, source_url, batch_id, imported_at)
                       VALUES (?, 'WHO_EML', ?, ?, ?, ?, ?, ?)""",
                    (drug_id, list_version.strip(), formulation, section, source_url.strip(), batch_id, now),
                )
                conn.execute(
                    """INSERT OR IGNORE INTO drug_external_refs
                       (drug_id, source, source_id_or_url, license_note, fetched_at, raw_hash, batch_id)
                       VALUES (?, 'WHO_EML', ?, ?, ?, '', ?)""",
                    (drug_id, source_url.strip(), license_note.strip(), now, batch_id),
                )
            except Exception:
                errors += 1
                continue

    conn.execute(
        """UPDATE drug_import_batches
           SET row_count=?, inserted_count=?, skipped_count=?, error_count=?
           WHERE batch_id=?""",
        (row_count, inserted, skipped, errors, batch_id),
    )
    conn.commit()
    return {
        "batch_id": batch_id,
        "source": "WHO_EML",
        "source_version": list_version.strip(),
        "file": p.name,
        "file_sha256": digest,
        "row_count": row_count,
        "inserted_count": inserted,
        "skipped_count": skipped,
        "error_count": errors,
    }


def search_drugs(conn, *, q: str, limit: int = 30) -> list[dict[str, Any]]:
    q = (q or "").strip()
    if len(q) < 2:
        return []
    limit = max(1, min(int(limit), 100))
    like = f"%{q.lower()}%"
    rows = conn.execute(
        """SELECT DISTINCT dm.drug_id, dm.canonical_name, dm.status
           FROM drug_master dm
           LEFT JOIN drug_names dn ON dn.drug_id = dm.drug_id
           WHERE lower(dm.canonical_name) LIKE ? OR lower(dn.name) LIKE ?
           ORDER BY dm.canonical_name
           LIMIT ?""",
        (like, like, limit),
    ).fetchall()
    out = []
    for r in rows:
        did = r["drug_id"]
        flags = conn.execute(
            """SELECT list_name, list_version, section, formulation_note
               FROM drug_formulary_flags
               WHERE drug_id = ?
               ORDER BY imported_at DESC
               LIMIT 5""",
            (did,),
        ).fetchall()
        names = conn.execute(
            """SELECT name, name_type, country, source FROM drug_names WHERE drug_id = ? ORDER BY name_type, name LIMIT 15""",
            (did,),
        ).fetchall()
        out.append(
            {
                "drug_id": did,
                "canonical_name": r["canonical_name"],
                "status": r["status"],
                "formulary_flags": [dict(x) for x in flags],
                "names": [dict(x) for x in names],
            }
        )
    return out


def drug_reference_meta(conn) -> dict[str, Any]:
    total = conn.execute("SELECT COUNT(*) AS n FROM drug_master").fetchone()["n"]
    batches = conn.execute(
        """SELECT batch_id, source, source_version, file_name, imported_at, row_count, inserted_count
           FROM drug_import_batches ORDER BY imported_at DESC LIMIT 20"""
    ).fetchall()
    return {
        "drug_master_count": int(total),
        "recent_import_batches": [dict(x) for x in batches],
    }
