"""Deterministic plain-language explanations for released patient-portal results.

No LLM and no generative text: every explanation is a static rule template keyed by
study modality/type, and every source link is resolved from the provenance-tracked
reference catalog. Explanations describe what a kind of test is for in general terms;
they never interpret the patient's own report, assign a diagnosis, or change treatment.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .drug_reference import CATALOG_SOURCES, SEED_CATALOG_ITEMS

RULE_VERSION = "patient-result-explain-r1"

DISCLAIMER = (
    "Plain language, not a diagnosis. Your care team interprets results "
    "in the context of your health and history."
)

PLAIN_LANGUAGE = (
    "This explanation describes the test in general terms. It does not interpret "
    "your report, name a condition, or change your treatment. Ask your care team "
    "what your signed report means for you."
)

# Only provenance-tracked patient-information sources may be linked from the portal.
ALLOWED_SOURCE_TYPES = frozenset({"lab_tests", "procedures", "catalog", "index"})

# First match wins. Keep `what` general: it describes the type of test, not a result.
STUDY_RULES: tuple[dict[str, Any], ...] = (
    {
        "id": "cbc",
        "modalities": frozenset(),
        "terms": ("complete blood count", "cbc"),
        "catalog_name": "Complete Blood Count (CBC)",
        "what": "A complete blood count (CBC) measures different kinds of blood cells.",
    },
    {
        "id": "bmp",
        "modalities": frozenset(),
        "terms": ("basic metabolic panel", "bmp"),
        "catalog_name": "Basic Metabolic Panel (BMP)",
        "what": "A basic metabolic panel (BMP) measures salts, sugar, and other chemistry values in the blood.",
    },
    {
        "id": "hba1c",
        "modalities": frozenset(),
        "terms": ("hba1c", "hemoglobin a1c", "haemoglobin a1c"),
        "catalog_name": "Hemoglobin A1c (HbA1c)",
        "what": "An HbA1c test gives an average picture of blood sugar over the past months.",
    },
    {
        "id": "lipid",
        "modalities": frozenset(),
        "terms": ("lipid panel", "cholesterol"),
        "catalog_name": "Lipid Panel",
        "what": "A lipid panel measures fats, such as cholesterol, in the blood.",
    },
    {
        "id": "spinal_tap",
        "modalities": frozenset({"CSF"}),
        "terms": ("spinal tap", "lumbar puncture", "cerebrospinal fluid"),
        "catalog_name": "Spinal tap (lumbar puncture)",
        "what": "A spinal tap collects a small sample of fluid around the brain and spine for testing.",
    },
    {
        "id": "endoscopy",
        "modalities": frozenset({"ENDOSCOPY", "SCOPE"}),
        "terms": ("endoscopy", "colonoscopy", "gastroscopy", "bronchoscopy"),
        "catalog_name": "Endoscopy",
        "what": "An endoscopy uses a thin, flexible scope to look inside the body.",
    },
    {
        "id": "biopsy",
        "modalities": frozenset({"PATH", "BIOPSY", "CYTO"}),
        "terms": ("biopsy", "pathology", "histopathology", "histopath", "wsi", "cytology"),
        "catalog_name": "Biopsy",
        "what": "A biopsy looks at a small sample of tissue under a microscope.",
    },
    {
        "id": "imaging",
        "modalities": frozenset({"CT", "MRI", "XR", "X-RAY", "XRAY", "US", "ULTRASOUND"}),
        "terms": ("imaging", "x-ray", "xray", "radiograph", "ultrasound", "ct ", "mri ", "scan"),
        "catalog_name": "Imaging tests",
        "what": "Imaging tests make pictures of the body. They help a clinician see structure and changes over time.",
    },
)

GENERIC_RULE: dict[str, Any] = {
    "id": "general",
    "modalities": frozenset(),
    "terms": (),
    "catalog_name": "List of medical tests (index)",
    "what": "A clinician-signed report records what was checked and what the clinician observed.",
}


def _match_rule(result: dict[str, Any]) -> dict[str, Any]:
    modality = str(result.get("modality") or "").strip().upper()
    text = " ".join(str(result.get(key) or "") for key in ("study_type", "department")).lower()
    for rule in STUDY_RULES:
        if modality and modality in rule["modalities"]:
            return rule
        if any(term in text for term in rule["terms"]):
            return rule
    return GENERIC_RULE


_SEED_SOURCES = {source["source_id"]: source for source in CATALOG_SOURCES}
_SEED_ITEMS = {item["name"]: item for item in SEED_CATALOG_ITEMS}


def _safe_source(
    item_name: str, source_name: str, source_type: str, url: str, rights_note: str
) -> dict[str, str] | None:
    cleaned = (url or "").strip()
    if source_type not in ALLOWED_SOURCE_TYPES or not cleaned.startswith("https://"):
        return None
    return {
        "item_name": item_name,
        "source_name": source_name,
        "source_url": cleaned,
        "source_type": source_type,
        "rights_note": rights_note or "",
    }


def _catalog_source(conn: sqlite3.Connection, catalog_name: str) -> dict[str, str] | None:
    """Resolve a link from provenance-tracked catalog metadata.

    Prefer operator-imported catalog rows. If the catalog has not been seeded yet,
    use the shipped metadata/link definitions (no third-party content is copied).
    """
    row = conn.execute(
        """SELECT i.name AS item_name, i.source_url AS item_url,
                  s.source_name, s.source_url, s.source_type, s.license_note
           FROM reference_catalog_items i
           JOIN reference_catalog_sources s ON s.source_id = i.source_id
           WHERE i.name = ? LIMIT 1""",
        (catalog_name,),
    ).fetchone()
    if row:
        found = _safe_source(
            row["item_name"],
            row["source_name"],
            row["source_type"],
            row["item_url"] or row["source_url"],
            row["license_note"],
        )
        if found:
            return found

    item = _SEED_ITEMS.get(catalog_name)
    source = _SEED_SOURCES.get(item["source_id"]) if item else None
    if not item or not source:
        return None
    return _safe_source(
        item["name"],
        source["source_name"],
        source["source_type"],
        item.get("source_url") or source.get("source_url"),
        source.get("license_note"),
    )


def explain_released_results(
    conn: sqlite3.Connection, results: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Build one rule-based explanation per already-released result.

    Callers must pass only clinician-signed results; this helper never reads
    `ai_preread_json`, observations, or any other unreleased clinical text.
    """
    explanations: list[dict[str, Any]] = []
    for result in results:
        rule = _match_rule(result)
        explanations.append(
            {
                "study_uid": result.get("study_uid", ""),
                "rule_id": rule["id"],
                "rule_version": RULE_VERSION,
                "what_it_checks": rule["what"],
                "plain_language": PLAIN_LANGUAGE,
                "disclaimer": DISCLAIMER,
                "source": _catalog_source(conn, rule["catalog_name"]),
            }
        )
    return explanations
