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
    list_name: str = "WHO_EML",
    drug_type: str = "human",
) -> dict[str, Any]:
    """Import a simple WHO EML/EMLc/EMLvet-style CSV.

    Expected columns (configurable): section, name, formulation (optional).
    Each row becomes/updates a drug_master entry (by canonical name, case-insensitive match on name)
    and adds a drug_formulary_flags row for list_name (e.g. WHO_EML/WHO_EMLc/WHO_EMLvet) with list_version.
    drug_type: human|veterinary|reference.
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
           VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?, ?, ?)""",
        (batch_id, list_name.strip() or 'WHO_EML', list_version.strip(), license_note.strip(), p.name, digest, imported_by, now, notes[:500]),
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
                           VALUES (?, ?, ?, 'active', ?, ?)""",
                        (drug_id, canonical, (drug_type or 'reference').strip().lower(), now, now),
                    )
                    conn.execute(
                        """INSERT OR IGNORE INTO drug_names (drug_id, name, name_type, language, country, source)
                           VALUES (?, ?, 'generic', 'en', '', ?)""",
                        (drug_id, canonical, list_name.strip() or 'WHO_EML'),
                    )
                    inserted += 1

                conn.execute(
                    """INSERT INTO drug_formulary_flags
                       (drug_id, list_name, list_version, formulation_note, section, source_url, batch_id, imported_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (drug_id, list_name.strip() or 'WHO_EML', list_version.strip(), formulation, section, source_url.strip(), batch_id, now),
                )
                conn.execute(
                    """INSERT OR IGNORE INTO drug_external_refs
                       (drug_id, source, source_id_or_url, license_note, fetched_at, raw_hash, batch_id)
                       VALUES (?, ?, ?, ?, ?, '', ?)""",
                    (drug_id, list_name.strip() or 'WHO_EML', source_url.strip(), license_note.strip(), now, batch_id),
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
        "source": list_name.strip() or "WHO_EML",
        "source_version": list_version.strip(),
        "drug_type": (drug_type or "reference").strip().lower(),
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

# --- Medical test/procedure reference catalog (metadata/provenance only) ---

CATALOG_SOURCES = [
    {
        "source_id": "medlineplus_lab_tests",
        "source_name": "MedlinePlus",
        "source_url": "https://medlineplus.gov/lab-tests/",
        "source_type": "lab_tests",
        "description": "A-Z lab test directory covering blood, urine, and stool tests.",
        "coverage_notes": "Examples: CBC, BMP, HbA1c, lipid panel. Includes specimen types (blood/urine/stool) and patient-facing test explanations.",
        "license_note": "MedlinePlus/NLM content; link/reference metadata only. Do not bulk-copy without rights/terms compliance.",
        "access_note": "Use as reference link/catalog metadata; fetch or copy content only under applicable terms.",
    },
    {
        "source_id": "msd_manual_consumer_procedures",
        "source_name": "MSD Manual Consumer Version",
        "source_url": "https://www.msdmanuals.com/home/special-subjects/common-medical-tests",
        "source_type": "procedures",
        "description": "Catalogs procedures including imaging, endoscopy, biopsy, and spinal tap.",
        "coverage_notes": "Procedure categories: imaging, endoscopy, biopsy, spinal tap (lumbar puncture) and other common medical tests/procedures.",
        "license_note": "MSD Manual content; link/reference metadata only. Do not bulk-copy without rights/terms compliance.",
        "access_note": "Use as reference link/catalog metadata; fetch or copy content only under applicable terms.",
    },
    {
        "source_id": "wikipedia_list_of_medical_tests",
        "source_name": "Wikipedia",
        "source_url": "https://en.wikipedia.org/wiki/List_of_medical_tests",
        "source_type": "index",
        "description": "List of medical tests maps tests to ICD codes, sample types, and clinical branches.",
        "coverage_notes": "Maps tests to ICD codes, sample types, and clinical branches; useful as an index/crosswalk reference (verify codes against authoritative sources).",
        "license_note": "Wikipedia content under CC BY-SA/other terms as applicable; attribute and comply with license when reusing text. Store metadata/links here.",
        "access_note": "Reference/index only; verify clinical codes against authoritative coding systems.",
    },
    {
        "source_id": "quest_lab_test_menu",
        "source_name": "Lab Test Menu (Quest Diagnostics)",
        "source_url": "https://testdirectory.questdiagnostics.com/test/home",
        "source_type": "catalog",
        "description": "Alphabetical lookup with CPT codes organized by category (chemistry, hematology, endocrinology, etc.).",
        "coverage_notes": "Alphabetical lookup; CPT codes; categories include chemistry, hematology, endocrinology, etc. (availability varies by lab/region).",
        "license_note": "Quest Diagnostics catalog; link/reference metadata only. Do not bulk-copy without rights/terms compliance.",
        "access_note": "Use as reference link/catalog metadata; CPT codes require appropriate licensing for reuse/distribution.",
    },
    {
        "source_id": "usda_fooddata_central",
        "source_name": "USDA FoodData Central",
        "source_url": "https://fdc.nal.usda.gov/",
        "source_type": "nutrition_database",
        "description": "USDA food composition database with free CSV/JSON downloads.",
        "coverage_notes": "Free CSV/JSON downloads cross-referenced with international databases (McCance and Widdowson, FSANZ NUTTAB, CNF). Macronutrient/food composition reference.",
        "license_note": "USDA FoodData Central data is generally public domain (U.S. Government work); verify specific dataset terms before redistribution.",
        "access_note": "Use downloads/API per USDA terms; store provenance when importing records.",
    },
    {
        "source_id": "nutrola_nutrition",
        "source_name": "Nutrola",
        "source_url": "",
        "source_type": "nutrition_database",
        "description": "Nutrition reference source offering free CSV/JSON downloads cross-referenced with international databases.",
        "coverage_notes": "Free CSV/JSON downloads cross-referenced with international databases (McCance and Widdowson, FSANZ NUTTAB, CNF).",
        "license_note": "Verify Nutrola license/terms before bulk import or redistribution.",
        "access_note": "Metadata/provenance only until rights are confirmed.",
    },
    {
        "source_id": "fitscale_nutrition",
        "source_name": "FitScale",
        "source_url": "",
        "source_type": "nutrition_database",
        "description": "Nutrition reference source offering free CSV/JSON downloads cross-referenced with international databases.",
        "coverage_notes": "Free CSV/JSON downloads cross-referenced with international databases (McCance and Widdowson, FSANZ NUTTAB, CNF).",
        "license_note": "Verify FitScale license/terms before bulk import or redistribution.",
        "access_note": "Metadata/provenance only until rights are confirmed.",
    },
    {
        "source_id": "macronutrientcalculator_cost_rankings",
        "source_name": "macronutrientcalculator.org",
        "source_url": "https://www.macronutrientcalculator.org/",
        "source_type": "nutrition_cost_reference",
        "description": "Macronutrient/protein cost ranking reference.",
        "coverage_notes": "Cost rankings (Feb 2026) rate dry lentils ($0.83/30g protein), whey isolate ($0.81), and eggs ($1.36) as budget-excellent sources.",
        "license_note": "Website content; store reference metadata/facts provided by user; verify terms before bulk copying.",
        "access_note": "Reference metadata only; confirm current pricing before clinical/patient budgeting use.",
    },
]

SEED_CATALOG_ITEMS = [
    {"source_id": "medlineplus_lab_tests", "item_type": "panel", "name": "Complete Blood Count (CBC)", "code_system": "", "code_value": "", "specimen_type": "blood", "category": "hematology", "clinical_branch": "laboratory medicine", "description": "Blood test panel (reference catalog entry).", "source_url": "https://medlineplus.gov/lab-tests/complete-blood-count-cbc/"},
    {"source_id": "medlineplus_lab_tests", "item_type": "panel", "name": "Basic Metabolic Panel (BMP)", "code_system": "", "code_value": "", "specimen_type": "blood", "category": "chemistry", "clinical_branch": "laboratory medicine", "description": "Blood chemistry panel (reference catalog entry).", "source_url": "https://medlineplus.gov/lab-tests/basic-metabolic-panel-bmp/"},
    {"source_id": "medlineplus_lab_tests", "item_type": "test", "name": "Hemoglobin A1c (HbA1c)", "code_system": "", "code_value": "", "specimen_type": "blood", "category": "endocrinology", "clinical_branch": "laboratory medicine", "description": "Blood glucose control test (reference catalog entry).", "source_url": "https://medlineplus.gov/lab-tests/hemoglobin-a1c-hba1c-test/"},
    {"source_id": "medlineplus_lab_tests", "item_type": "panel", "name": "Lipid Panel", "code_system": "", "code_value": "", "specimen_type": "blood", "category": "chemistry", "clinical_branch": "laboratory medicine", "description": "Cholesterol/lipid blood panel (reference catalog entry).", "source_url": "https://medlineplus.gov/lab-tests/lipid-panel/"},
    {"source_id": "medlineplus_lab_tests", "item_type": "category", "name": "Blood tests (A-Z directory)", "specimen_type": "blood", "category": "laboratory", "clinical_branch": "laboratory medicine", "description": "Directory category covering blood tests.", "source_url": "https://medlineplus.gov/lab-tests/"},
    {"source_id": "medlineplus_lab_tests", "item_type": "category", "name": "Urine tests (A-Z directory)", "specimen_type": "urine", "category": "laboratory", "clinical_branch": "laboratory medicine", "description": "Directory category covering urine tests.", "source_url": "https://medlineplus.gov/lab-tests/"},
    {"source_id": "medlineplus_lab_tests", "item_type": "category", "name": "Stool tests (A-Z directory)", "specimen_type": "stool", "category": "laboratory", "clinical_branch": "laboratory medicine", "description": "Directory category covering stool tests.", "source_url": "https://medlineplus.gov/lab-tests/"},
    {"source_id": "msd_manual_consumer_procedures", "item_type": "category", "name": "Imaging tests", "specimen_type": "", "category": "imaging", "clinical_branch": "radiology", "description": "Procedure category (reference catalog entry).", "source_url": "https://www.msdmanuals.com/home/special-subjects/common-medical-tests"},
    {"source_id": "msd_manual_consumer_procedures", "item_type": "category", "name": "Endoscopy", "specimen_type": "", "category": "endoscopy", "clinical_branch": "gastroenterology/procedures", "description": "Procedure category (reference catalog entry).", "source_url": "https://www.msdmanuals.com/home/special-subjects/common-medical-tests"},
    {"source_id": "msd_manual_consumer_procedures", "item_type": "category", "name": "Biopsy", "specimen_type": "", "category": "biopsy", "clinical_branch": "pathology/procedures", "description": "Procedure category (reference catalog entry).", "source_url": "https://www.msdmanuals.com/home/special-subjects/common-medical-tests"},
    {"source_id": "msd_manual_consumer_procedures", "item_type": "procedure", "name": "Spinal tap (lumbar puncture)", "specimen_type": "cerebrospinal fluid", "category": "diagnostic procedure", "clinical_branch": "neurology", "description": "Procedure reference catalog entry.", "source_url": "https://www.msdmanuals.com/home/special-subjects/common-medical-tests"},
    {"source_id": "wikipedia_list_of_medical_tests", "item_type": "index", "name": "List of medical tests (index)", "specimen_type": "", "category": "index", "clinical_branch": "multiple", "description": "Index mapping tests to ICD codes, sample types, and clinical branches (verify against authoritative sources).", "source_url": "https://en.wikipedia.org/wiki/List_of_medical_tests"},
    {"source_id": "quest_lab_test_menu", "item_type": "category", "name": "Chemistry (lab test menu category)", "specimen_type": "", "category": "chemistry", "clinical_branch": "laboratory medicine", "description": "Catalog category (reference metadata only).", "source_url": "https://testdirectory.questdiagnostics.com/test/home"},
    {"source_id": "quest_lab_test_menu", "item_type": "category", "name": "Hematology (lab test menu category)", "specimen_type": "", "category": "hematology", "clinical_branch": "laboratory medicine", "description": "Catalog category (reference metadata only).", "source_url": "https://testdirectory.questdiagnostics.com/test/home"},
    {"source_id": "quest_lab_test_menu", "item_type": "category", "name": "Endocrinology (lab test menu category)", "specimen_type": "", "category": "endocrinology", "clinical_branch": "laboratory medicine", "description": "Catalog category (reference metadata only).", "source_url": "https://testdirectory.questdiagnostics.com/test/home"},
    {"source_id": "usda_fooddata_central", "item_type": "convention", "name": "Macronutrient energy convention", "specimen_type": "", "category": "nutrition", "clinical_branch": "dietetics", "description": "Protein and carbs provide 4 kcal/g; fat provides 9 kcal/g (universal convention across reference tables).", "source_url": "https://fdc.nal.usda.gov/"},
    {"source_id": "usda_fooddata_central", "item_type": "cross_reference", "name": "International food composition databases (McCance and Widdowson, FSANZ NUTTAB, CNF)", "specimen_type": "", "category": "nutrition_database_crosswalk", "clinical_branch": "dietetics", "description": "Free CSV/JSON downloads cross-referenced across USDA FoodData Central, Nutrola, FitScale and international databases (McCance and Widdowson, FSANZ NUTTAB, CNF).", "source_url": "https://fdc.nal.usda.gov/"},
    {"source_id": "macronutrientcalculator_cost_rankings", "item_type": "cost_ranking", "name": "Budget protein sources (Feb 2026)", "specimen_type": "", "category": "nutrition_cost", "clinical_branch": "dietetics", "description": "Dry lentils ($0.83/30g protein), whey isolate ($0.81), and eggs ($1.36) rated budget-excellent protein sources (Feb 2026 cost rankings).", "source_url": "https://www.macronutrientcalculator.org/"},
]


def seed_reference_catalog(conn, *, imported_by: str = "system") -> dict[str, Any]:
    """Seed known medical test/procedure reference sources and example metadata items.
    Stores provenance/links/metadata only; no bulk third-party content copying."""
    now = _iso(_utcnow())
    batch_id = f"rcat_{uuid.uuid4().hex[:12]}"
    src_n = 0
    item_n = 0
    for s in CATALOG_SOURCES:
        conn.execute(
            """INSERT INTO reference_catalog_sources
               (source_id, source_name, source_url, source_type, description, coverage_notes, license_note, access_note, metadata_json, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(source_id) DO UPDATE SET
                 source_name=excluded.source_name, source_url=excluded.source_url, source_type=excluded.source_type,
                 description=excluded.description, coverage_notes=excluded.coverage_notes, license_note=excluded.license_note,
                 access_note=excluded.access_note, metadata_json=excluded.metadata_json, updated_at=excluded.updated_at""",
            (s["source_id"], s["source_name"], s["source_url"], s["source_type"], s["description"], s["coverage_notes"], s["license_note"], s["access_note"], json.dumps({"seeded_by": imported_by}, ensure_ascii=False), now, now),
        )
        src_n += 1
    for it in SEED_CATALOG_ITEMS:
        item_id = f"rci_{hashlib.sha256((it['source_id']+'|'+it['name']+'|'+it.get('item_type','')).encode('utf-8')).hexdigest()[:16]}"
        conn.execute(
            """INSERT INTO reference_catalog_items
               (item_id, source_id, item_type, name, code_system, code_value, specimen_type, category, clinical_branch, description, source_url, metadata_json, imported_at, batch_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(item_id) DO UPDATE SET
                 name=excluded.name, item_type=excluded.item_type, specimen_type=excluded.specimen_type, category=excluded.category,
                 clinical_branch=excluded.clinical_branch, description=excluded.description, source_url=excluded.source_url,
                 metadata_json=excluded.metadata_json, imported_at=excluded.imported_at, batch_id=excluded.batch_id""",
            (item_id, it["source_id"], it.get("item_type", "test"), it["name"], it.get("code_system", ""), it.get("code_value", ""), it.get("specimen_type", ""), it.get("category", ""), it.get("clinical_branch", ""), it.get("description", ""), it.get("source_url", ""), json.dumps({"seeded": True}, ensure_ascii=False), now, batch_id),
        )
        item_n += 1
    conn.execute(
        """INSERT INTO drug_import_batches
           (batch_id, source, source_version, license_note, file_name, file_sha256,
            row_count, inserted_count, skipped_count, error_count, imported_by, imported_at, notes)
           VALUES (?, 'REFERENCE_CATALOG_SEED', ?, ?, '', '', ?, ?, 0, 0, ?, ?, ?)""",
        (batch_id, now[:10], "Reference source metadata/links only; see per-source license notes.", len(SEED_CATALOG_ITEMS), item_n, imported_by, now, "Seeded MedlinePlus/MSD/Wikipedia/Lab Test Menu catalog metadata"),
    )
    conn.commit()
    return {"batch_id": batch_id, "sources_seeded": src_n, "items_seeded": item_n}


def search_reference_catalog(conn, *, q: str = "", source_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
    qn = (q or "").strip().lower()
    limit = max(1, min(200, int(limit or 50)))
    params = []
    where = []
    if source_id:
        where.append("i.source_id = ?")
        params.append(source_id)
    if qn:
        like = f"%{qn}%"
        where.append("(lower(i.name) LIKE ? OR lower(i.category) LIKE ? OR lower(i.specimen_type) LIKE ? OR lower(i.code_value) LIKE ? OR lower(i.description) LIKE ?)")
        params.extend([like, like, like, like, like])
    sql = """SELECT i.item_id, i.source_id, s.source_name, i.item_type, i.name, i.code_system, i.code_value,
                    i.specimen_type, i.category, i.clinical_branch, i.description, i.source_url, i.imported_at
             FROM reference_catalog_items i JOIN reference_catalog_sources s ON s.source_id = i.source_id"""
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY i.name LIMIT ?"
    params.append(limit)
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def reference_catalog_meta(conn) -> dict[str, Any]:
    counts = conn.execute("SELECT (SELECT COUNT(*) FROM reference_catalog_sources) AS sources, (SELECT COUNT(*) FROM reference_catalog_items) AS items").fetchone()
    sources = conn.execute("SELECT source_id, source_name, source_url, source_type, description, coverage_notes, license_note, access_note, updated_at FROM reference_catalog_sources ORDER BY source_name").fetchall()
    return {"source_count": counts["sources"] if counts else 0, "item_count": counts["items"] if counts else 0, "sources": [dict(r) for r in sources]}

def import_usda_fooddata(
    conn,
    *,
    file_path: str | Path,
    source_version: str = "",
    imported_by: str = "system",
    notes: str = "",
    license_note: str = "USDA FoodData Central (U.S. Government public domain where applicable; verify specific dataset terms).",
    max_rows: int = 0,
) -> dict[str, Any]:
    """Import a USDA FoodData Central JSON or CSV download into reference_catalog_items (metadata/provenance).

    Supports common FDC JSON shapes (FoundationFoods/SRLegacyFoods/BrandedFoods/foods lists)
    and CSV files with at least fdc_id/description columns. Stores nutrient details in metadata_json.
    Reference data only; no clinical directive. Do not import datasets you lack rights to use.
    """
    p = Path(file_path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    digest = _sha256_file(p)
    batch_id = f"usdafdc_{uuid.uuid4().hex[:12]}"
    now = _iso(_utcnow())
    # Ensure source exists
    conn.execute(
        """INSERT INTO reference_catalog_sources
           (source_id, source_name, source_url, source_type, description, coverage_notes, license_note, access_note, metadata_json, created_at, updated_at)
           VALUES ('usda_fooddata_central','USDA FoodData Central','https://fdc.nal.usda.gov/','nutrition_database',
                   'USDA food composition database with free CSV/JSON downloads.',
                   'Cross-referenced with international databases (McCance and Widdowson, FSANZ NUTTAB, CNF). Macronutrient energy: protein/carbs 4 kcal/g, fat 9 kcal/g.',
                   ?, 'Use downloads/API per USDA terms; store provenance when importing records.', ?, ?, ?)
           ON CONFLICT(source_id) DO UPDATE SET license_note=excluded.license_note, updated_at=excluded.updated_at""",
        (license_note, json.dumps({"imported_by": imported_by}, ensure_ascii=False), now, now),
    )
    conn.execute(
        """INSERT INTO drug_import_batches
           (batch_id, source, source_version, license_note, file_name, file_sha256,
            row_count, inserted_count, skipped_count, error_count, imported_by, imported_at, notes)
           VALUES (?, 'USDA_FOODDATA_CENTRAL', ?, ?, ?, ?, 0, 0, 0, 0, ?, ?, ?)""",
        (batch_id, (source_version or "").strip(), license_note, p.name, digest, imported_by, now, (notes or "")[:500]),
    )
    conn.commit()

    rows = []
    if p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            for k in ("FoundationFoods", "SRLegacyFoods", "BrandedFoods", "SurveyFoods", "foods", "Foods"):
                if isinstance(data.get(k), list):
                    rows = data[k]
                    break
            if not rows and "fdcId" in data:
                rows = [data]
    else:
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))

    inserted = skipped = errors = row_count = 0
    for row in rows:
        if max_rows and row_count >= max_rows:
            break
        row_count += 1
        try:
            if isinstance(row, dict):
                fdc_id = str(row.get("fdcId") or row.get("fdc_id") or row.get("FDC_ID") or "").strip()
                desc = str(row.get("description") or row.get("Description") or row.get("lowercaseDescription") or "").strip()
                data_type = str(row.get("dataType") or row.get("data_type") or "").strip()
                category = row.get("foodCategory") or row.get("brandedFoodCategory") or row.get("food_category") or ""
                if isinstance(category, dict):
                    category = category.get("description") or category.get("name") or ""
                category = str(category or "").strip()
                nutrients = []
                raw_n = row.get("foodNutrients") or row.get("food_nutrients") or []
                if isinstance(raw_n, list):
                    for n in raw_n[:60]:
                        if not isinstance(n, dict):
                            continue
                        nutrient = n.get("nutrient") or {}
                        name = n.get("name") or nutrient.get("name") or n.get("nutrientName") or ""
                        amount = n.get("amount") if "amount" in n else n.get("value")
                        unit = n.get("unitName") or nutrient.get("unitName") or n.get("unit_name") or ""
                        if name:
                            nutrients.append({"name": str(name), "amount": amount, "unit": str(unit)})
                meta = {"fdc_id": fdc_id, "data_type": data_type, "category": category, "nutrients": nutrients}
            else:
                skipped += 1
                continue
            if not desc:
                skipped += 1
                continue
            item_id = f"fdc_{fdc_id}" if fdc_id else f"fdc_{hashlib.sha256((desc+data_type).encode('utf-8')).hexdigest()[:16]}"
            conn.execute(
                """INSERT INTO reference_catalog_items
                   (item_id, source_id, item_type, name, code_system, code_value, specimen_type, category, clinical_branch, description, source_url, metadata_json, imported_at, batch_id)
                   VALUES (?, 'usda_fooddata_central', 'food', ?, 'USDA_FDC', ?, '', ?, 'nutrition', ?, ?, ?, ?, ?)
                   ON CONFLICT(item_id) DO UPDATE SET
                     name=excluded.name, code_value=excluded.code_value, category=excluded.category, description=excluded.description,
                     source_url=excluded.source_url, metadata_json=excluded.metadata_json, imported_at=excluded.imported_at, batch_id=excluded.batch_id""",
                (item_id, desc[:300], fdc_id, category[:120], f"USDA FoodData Central food record ({data_type or 'food'})".strip(), f"https://fdc.nal.usda.gov/fdc-app.html#/food-details/{fdc_id}/nutrients" if fdc_id else "https://fdc.nal.usda.gov/", json.dumps(meta, ensure_ascii=False)[:20000], now, batch_id),
            )
            inserted += 1
        except Exception:
            errors += 1
        if row_count % 500 == 0:
            conn.commit()
    conn.execute(
        """UPDATE drug_import_batches SET row_count=?, inserted_count=?, skipped_count=?, error_count=? WHERE batch_id=?""",
        (row_count, inserted, skipped, errors, batch_id),
    )
    conn.commit()
    return {
        "batch_id": batch_id,
        "source": "USDA_FOODDATA_CENTRAL",
        "source_version": (source_version or "").strip(),
        "file": p.name,
        "file_sha256": digest,
        "row_count": row_count,
        "inserted_count": inserted,
        "skipped_count": skipped,
        "error_count": errors,
    }
