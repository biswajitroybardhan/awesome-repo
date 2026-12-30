"""N-03 — Draft ACR / VPAT worksheet (NOT a conformance claim or certification).

This module publishes a structured, PHI-free *draft* accessibility conformance
worksheet for the patient portal and staff console. Ratings reflect only in-repo
automated keyboard/DOM checks; anything requiring manual assistive-technology
evaluation is explicitly ``Partially Supports`` or ``Does Not Support`` /
``Not Evaluated``. ``accessibility_conformance`` in ``/api/admin/readiness``
therefore remains ``not_yet_evidenced``.
"""

from __future__ import annotations

import csv
import io
import sqlite3
from typing import Any

from .fingerprints import build_fingerprint
from .sales import compute_buyer_readiness

ACR_VERSION = "acr-vpat-draft-v1"
CONFORMANCE_STATUS = "draft_not_conformance"
NOTICE = (
    "DRAFT internal ACR/VPAT worksheet based on automated keyboard/DOM checks "
    "only. NOT a completed ACR/VPAT, NOT WCAG 2.1 AA / EN 301 549 / NHS DTAC "
    "conformance, NOT assistive-technology user testing, and NOT certification "
    "or endorsement. A qualified assessor and assistive-technology users must "
    "evaluate every 'Partially Supports' / 'Not Evaluated' row before any buyer "
    "submission."
)

# Frozen WCAG 2.1 AA / EN 301 549 v3.2.1 topic rows with honest draft ratings.
DRAFT_CRITERIA: list[dict[str, str]] = [
    {
        "id": "WCAG-1.1.1", "criterion": "Non-text Content (A)", "level": "A",
        "surface": "Portal + staff console",
        "rating": "Partially Supports",
        "observation": "Native buttons carry explicit aria-label/aria-pressed in the slot confirmation flow; icon-only secondary controls and generated charts have not been fully audited.",
        "inspectable_sources": ["static/portal.js", "tests/test_ui_e2e.py"],
    },
    {
        "id": "WCAG-1.3.1", "criterion": "Info and Relationships (A)", "level": "A",
        "surface": "Portal + staff console",
        "rating": "Partially Supports",
        "observation": "E2E asserts <h1>, <main> and labelled controls on /portal and /; full staff-console landmark/table semantics have not been audited.",
        "inspectable_sources": ["tests/test_ui_e2e.py", "static/portal.html"],
    },
    {
        "id": "WCAG-1.4.3", "criterion": "Contrast (Minimum) (AA)", "level": "AA",
        "surface": "All surfaces + PDFs",
        "rating": "Not Evaluated",
        "observation": "Formal contrast ratio measurement across every state and generated PDF has not been performed.",
        "inspectable_sources": ["static/styles.css"],
    },
    {
        "id": "WCAG-1.4.4", "criterion": "Resize Text (AA)", "level": "AA",
        "surface": "Portal + staff console",
        "rating": "Partially Supports",
        "observation": "Automated 400%-zoom / 320px horizontal-overflow assertion passes on /portal; manual text-spacing and reflow checks on all staff tabs remain.",
        "inspectable_sources": ["tests/test_ui_e2e.py", "static/styles.css"],
    },
    {
        "id": "WCAG-2.1.1", "criterion": "Keyboard (A)", "level": "A",
        "surface": "Portal slot-confirmation flow",
        "rating": "Partially Supports",
        "observation": "Keyboard-only Playwright assertions pass for suggested-slot selection and explicit confirmation; full staff Command Center keyboard walkthrough remains.",
        "inspectable_sources": ["tests/test_ui_e2e.py", "static/portal.js"],
    },
    {
        "id": "WCAG-2.1.2", "criterion": "No Keyboard Trap (A)", "level": "A",
        "surface": "Portal slot-confirmation flow",
        "rating": "Partially Supports",
        "observation": "Confirmation uses a native button with no modal focus trap; no full-screen keyboard trap audit across all tabs yet.",
        "inspectable_sources": ["static/portal.js"],
    },
    {
        "id": "WCAG-2.4.1", "criterion": "Bypass Blocks (A)", "level": "A",
        "surface": "All surfaces",
        "rating": "Not Evaluated",
        "observation": "Skip-link presence and focus order across every page have not been systematically assessed.",
        "inspectable_sources": ["static/portal.html", "static/index.html"],
    },
    {
        "id": "WCAG-2.4.7", "criterion": "Focus Visible (AA)", "level": "AA",
        "surface": "Portal + staff console",
        "rating": "Partially Supports",
        "observation": ":focus-visible styling exists in styles.css; contrast and visibility across high-contrast/forced-colors modes not yet tested.",
        "inspectable_sources": ["static/styles.css"],
    },
    {
        "id": "WCAG-3.3.1", "criterion": "Error Identification (A)", "level": "A",
        "surface": "Portal + staff console",
        "rating": "Not Evaluated",
        "observation": "Form error text and programmatic association have not been audited across all workflows.",
        "inspectable_sources": ["static/portal.js"],
    },
    {
        "id": "WCAG-3.3.2", "criterion": "Labels or Instructions (A)", "level": "A",
        "surface": "Portal slot-confirmation flow",
        "rating": "Partially Supports",
        "observation": "Confirmation button label states that it books the exact slot immediately; broader form-instruction audit outstanding.",
        "inspectable_sources": ["static/portal.js", "tests/test_ui_e2e.py"],
    },
    {
        "id": "WCAG-4.1.2", "criterion": "Name, Role, Value (A)", "level": "A",
        "surface": "Portal slot-confirmation flow",
        "rating": "Partially Supports",
        "observation": "aria-pressed / aria-live / native button names asserted in E2E; screen-reader speech itself has not been tested with assistive technology.",
        "inspectable_sources": ["static/portal.js", "tests/test_ui_e2e.py"],
    },
    {
        "id": "EN301549-10", "criterion": "EN 301 549 v3.2.1 PDF / document accessibility", "level": "AA",
        "surface": "Emergency Card PDF + printable reports",
        "rating": "Does Not Support (Not Evaluated)",
        "observation": "Tagged-PDF / PDF-UA status has not been assessed; do not claim accessible PDFs.",
        "inspectable_sources": ["docs/PATIENT_PORTAL_ENGAGEMENT.md", "tests/test_ui_e2e.py"],
    },
    {
        "id": "NHS-DTAC", "criterion": "NHS DTAC usability & accessibility domain", "level": "Procurement",
        "surface": "Whole product",
        "rating": "Not Evaluated",
        "observation": "No DTAC assessment, assistive-technology user testing, or usability study exists.",
        "inspectable_sources": ["docs/AU_AND_NHS_PROCUREMENT_ALIGNMENT.md"],
    },
]

EXTERNAL_STEPS = [
    "Qualified accessibility assessor to complete a dated WCAG 2.1 AA / EN 301 549 v3.2.1 ACR/VPAT across /portal and the staff console (axe + manual keyboard + screen-reader passes).",
    "Recruit assistive-technology users (screen reader, switch, magnifier, voice control) to test high-risk flows: slot confirmation, medication review, vitals check-in.",
    "Audit color contrast, target sizes, text spacing, error identification, forced-colors mode and generated PDFs/tagged documents.",
    "Localise aria-label/help text and repeat accessibility QA in clinician-reviewed languages (S-06).",
    "Publish the signed ACR/VPAT with scope, method, and remediated/unremediated items — without claiming certification, endorsement, or DTAC conformance.",
]


def build_acr_draft(conn: sqlite3.Connection, cfg: dict[str, Any]) -> dict[str, Any]:
    cfg2 = dict(cfg)
    cfg2.setdefault("SHADOW_DB_PATH", "")
    readiness = compute_buyer_readiness(conn, cfg2)
    gap = next((g for g in readiness["evidence_gaps"] if g["id"] == "accessibility_conformance"), None)
    ratings: dict[str, int] = {}
    for row in DRAFT_CRITERIA:
        ratings[row["rating"]] = ratings.get(row["rating"], 0) + 1
    return {
        "acr_version": ACR_VERSION,
        "standard_reference": "WCAG 2.1 AA / EN 301 549 v3.2.1 (current EU legal reference; v4.1.1/WCAG 2.2 not cited in OJ)",
        "conformance_status": CONFORMANCE_STATUS,
        "independent_assessment": False,
        "assistive_technology_user_testing": False,
        "readiness_gap": {"id": "accessibility_conformance", "status": gap["status"] if gap else "not_yet_evidenced"},
        "rating_counts": ratings,
        "criteria": DRAFT_CRITERIA,
        "external_steps": EXTERNAL_STEPS,
        "fingerprint": build_fingerprint(cfg, conn),
        "phi_free": True,
        "notice": NOTICE,
    }


def acr_draft_csv(draft: dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow([
        "criterion_id", "criterion", "level", "surface", "draft_rating", "observation",
        "inspectable_sources", "conformance_status", "notice",
    ])
    for c in draft["criteria"]:
        w.writerow([
            c["id"], c["criterion"], c["level"], c["surface"], c["rating"], c["observation"],
            "; ".join(c["inspectable_sources"]), draft["conformance_status"], NOTICE,
        ])
    return out.getvalue()
