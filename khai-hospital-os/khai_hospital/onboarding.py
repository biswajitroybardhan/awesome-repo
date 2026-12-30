"""G-14 / G-23 — Onboarding checklist, air-gapped bundle manifest, and training records.

Honest boundary:
- Onboarding confirmations are **manual human sign-off records** for deployment
  steps. They never autonomously configure clinical features, execute DR drills,
  or promote any `not_yet_evidenced` buyer-readiness gap.
- The air-gapped installer manifest is a PHI-free SHA-256 file inventory of the
  local source/deployment bundle with placeholder config. It is NOT a signed
  ISO/VM appliance, hardened-certified build, or offline auto-installer.
- Competency assessments grade safety/governance understanding against a frozen
  server-side question bank; completion requires an explicit human attestation
  (`recorded_by`) and an evidence reference. Certificates are internal training
  records only — not clinical licences, professional certifications, or
  regulatory accreditation. No PHI is stored or exported.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .db import MIGRATIONS, now_iso
from .security import append_audit

ONBOARDING_NOTICE = (
    "Manual operator sign-off checklist for deployment preparation. No clinical "
    "actions are executed and no buyer-readiness evidence gap is promoted by this "
    "checklist; /api/admin/readiness remains authoritative."
)
INSTALLER_NOTICE = (
    "PHI-free SHA-256 inventory of a local air-gapped deployment bundle with "
    "placeholder configuration. Not a signed ISO/VM image, certified hardened "
    "appliance, auto-installer, or guarantee of offline operation."
)
TRAINING_NOTICE = (
    "Internal role-based training and competency records with human attestation. "
    "Not a clinical licence, professional certification, regulatory accreditation, "
    "or clinical competence determination. No PHI is stored or exported."
)

CODE_LIKE_RE = re.compile(r"\b[A-Z]{2,5}\d{2,6}\b")
LONG_DIGITS_RE = re.compile(r"\d{6,}")

MANIFEST_KIND = "khai_airgap_manifest_v1"
PASSING_SCORE_PCT = 80.0

ONBOARDING_STEPS: list[dict[str, Any]] = [
    {
        "id": "site_owner_named",
        "title": "Named human site owner and clinical governance sponsor",
        "guidance": "Record real named buyer owners outside KHAI before any pilot or deployment.",
        "owner_role": "admin",
    },
    {
        "id": "deployment_boundary",
        "title": "Deployment mode and network boundary documented",
        "guidance": "Document on-prem/air-gapped topology, TLS termination, and no external browser fetches.",
        "owner_role": "admin",
    },
    {
        "id": "rbac_site_scoping",
        "title": "RBAC and X-Site-Code scoping reviewed",
        "guidance": "Verify least-privilege roles, site scopes and deny-by-default behaviour with the buyer.",
        "owner_role": "admin",
    },
    {
        "id": "shadow_acceptance_window",
        "title": "N-05 observe-only acceptance/override window agreed",
        "guidance": "Agree 30–60 days of shadow-mode acceptance/override data before any human-signed clinical action.",
        "owner_role": "admin",
    },
    {
        "id": "backup_restore_drill",
        "title": "Backup and staged restore drill recorded (G-20)",
        "guidance": "Run backup-db + drill-restore with operator RPO/RTO targets; note this does not promote ha_dr.",
        "owner_role": "admin",
    },
    {
        "id": "role_curricula_completed",
        "title": "Role-based safety curricula completed (G-23)",
        "guidance": "Record server-graded competency assessments with human attestation for in-scope staff.",
        "owner_role": "admin",
    },
    {
        "id": "consent_privacy_review",
        "title": "Consent, minimum-necessary exports and no-PHI-monetisation reviewed",
        "guidance": "Review consent scopes, business-contact-only B2B exports, and no third-party image transfer.",
        "owner_role": "admin",
    },
    {
        "id": "readiness_gaps_acknowledged",
        "title": "Honest readiness evidence gaps acknowledged",
        "guidance": "Review /api/admin/readiness with named owners; do not claim SSO/SCIM, VAPT, HA/DR or terminology certification.",
        "owner_role": "admin",
    },
]

# Frozen, server-graded safety/governance competency bank (no clinical diagnosis scoring).
CURRICULA: dict[str, dict[str, Any]] = {
    "admin": {
        "code": "CUR-ADMIN-SAFETY-1",
        "title": "Administrator safety, tenancy and evidence governance",
        "refresher_days": 365,
        "modules": [
            {"code": "M1", "title": "Human-in-the-loop boundaries and no autonomous clinical actions"},
            {"code": "M2", "title": "RBAC, site scoping and audit-chain integrity"},
            {"code": "M3", "title": "Honest readiness evidence and no-PHI commercial handling"},
        ],
        "questions": [
            {
                "id": "A1",
                "prompt": "When SHADOW_MODE=1, what is the required behaviour for clinical write endpoints?",
                "options": [
                    "Allow writes if an administrator confirms them",
                    "Refuse all mutating clinical writes with shadow_mode_read_only",
                    "Write directly to the clinical DB but log afterwards",
                ],
                "correct": 1,
                "rationale": "Observe-only mode blocks all mutating clinical writes; proposals go to a separate hash-chained sandbox queue.",
            },
            {
                "id": "A2",
                "prompt": "May a saved TCO/ROI scenario or onboarding checklist promote ha_dr or sso_scim to 'evidenced'?",
                "options": [
                    "Yes, once all checklist steps are signed",
                    "Yes, if the buyer requests it",
                    "No; only the explicit external evidence gates in /api/admin/readiness can do so",
                ],
                "correct": 2,
                "rationale": "Readiness gaps require real external evidence (live IdP/SCIM, independent assurance, operator DR drill, terminology validation).",
            },
            {
                "id": "A3",
                "prompt": "What data may be exported in a B2B lead or board dashboard report?",
                "options": [
                    "Business-contact and aggregate operational counts only, with no PHI",
                    "Full patient cohort codes plus clinical notes",
                    "Individual clinician productivity rankings",
                ],
                "correct": 0,
                "rationale": "B2B and board exports are minimum-necessary, PHI-free, and contain no individual clinician rankings.",
            },
        ],
    },
    "clinician": {
        "code": "CUR-CLIN-SAFETY-1",
        "title": "Clinician decision-support and human sign-off boundaries",
        "refresher_days": 180,
        "modules": [
            {"code": "M1", "title": "Agent proposals are draft decision support only"},
            {"code": "M2", "title": "Medication draft, review and explicit sign-off"},
            {"code": "M3", "title": "Patient-explicit appointment confirmation"},
        ],
        "questions": [
            {
                "id": "C1",
                "prompt": "What may an autonomous agent sweep create from clinical observations?",
                "options": [
                    "Signed medication orders and refills",
                    "Pending human-review proposals only",
                    "Confirmed appointments",
                ],
                "correct": 1,
                "rationale": "Sweeps produce draft proposals in a review queue; no autonomous refill, dispense, prescribe, diagnose or booking.",
            },
            {
                "id": "C2",
                "prompt": "Who must explicitly confirm a suggested appointment slot?",
                "options": [
                    "The agent on the patient's behalf",
                    "A coordinator silently substituting a slot",
                    "The patient, via an explicit confirmation of the suggested slot",
                ],
                "correct": 2,
                "rationale": "Booking requires patient-explicit confirmation of a labelled suggestion; no silent booking or slot substitution.",
            },
            {
                "id": "C3",
                "prompt": "What is required before a clinician decision on an agent proposal is accepted?",
                "options": [
                    "A written rationale recorded with an attributable audit entry",
                    "Only a one-click approval without rationale",
                    "Automatic acceptance after 24 hours",
                ],
                "correct": 0,
                "rationale": "Human decisions require a written rationale and are recorded in the append-only hash-chained audit log.",
            },
        ],
    },
    "pharmacist": {
        "code": "CUR-PHARM-SAFETY-1",
        "title": "Pharmacist closed-loop medication review boundaries",
        "refresher_days": 180,
        "modules": [
            {"code": "M1", "title": "Draft medication order review and discrepancy handling"},
            {"code": "M2", "title": "No autonomous dispensing or refills"},
            {"code": "M3", "title": "Audit attribution and human sign-off"},
        ],
        "questions": [
            {
                "id": "P1",
                "prompt": "Can an automated refill task dispense medication without pharmacist sign-off?",
                "options": [
                    "Yes, for standard chronic medicines",
                    "Only during an N-08 outage",
                    "No; dispensing and refills require explicit human review and sign-off",
                ],
                "correct": 2,
                "rationale": "No autonomous refill or dispense; outage mode never auto-replays clinical actions.",
            },
            {
                "id": "P2",
                "prompt": "What does a medication discrepancy proposal represent?",
                "options": [
                    "A confirmed clinical correction",
                    "A draft for human pharmacist/clinician reconciliation",
                    "An automatic order cancellation",
                ],
                "correct": 1,
                "rationale": "Discrepancies are draft proposals; reconciliation and rationale remain with named human staff.",
            },
            {
                "id": "P3",
                "prompt": "During an active N-08 continuity outage, how are paper-fallback actions handled on reconnect?",
                "options": [
                    "Automatically replayed into the EMR",
                    "Recorded as PHI-free markers and reconciled by a human",
                    "Discarded without a record",
                ],
                "correct": 1,
                "rationale": "Continuity mode uses PHI-free paper markers and explicit human reconciliation; zero auto-replay.",
            },
        ],
    },
    "coordinator": {
        "code": "CUR-COORD-SAFETY-1",
        "title": "Care coordinator consent, follow-up and booking boundaries",
        "refresher_days": 365,
        "modules": [
            {"code": "M1", "title": "Patient-explicit slot confirmation"},
            {"code": "M2", "title": "Consent scopes and caregiver circle limits"},
            {"code": "M3", "title": "PHI-free operational reporting"},
        ],
        "questions": [
            {
                "id": "CO1",
                "prompt": "A suggested slot is shown in the patient portal. What is the next permitted step?",
                "options": [
                    "Book it automatically if the patient does not reply",
                    "Swap in the next available slot silently",
                    "Wait for explicit patient confirmation of that suggested slot",
                ],
                "correct": 2,
                "rationale": "The suggestion is local-only capacity and requires explicit patient confirmation; no silent substitution.",
            },
            {
                "id": "CO2",
                "prompt": "How should caregiver access to a patient's information be handled?",
                "options": [
                    "Grant full access to all caregivers by default",
                    "Respect per-caregiver consent scopes and minimum necessary",
                    "Share data with third-party advertisers for engagement",
                ],
                "correct": 1,
                "rationale": "Consent scopes are enforced per caregiver; no PHI resale, ads, or third-party image transfer.",
            },
            {
                "id": "CO3",
                "prompt": "What may be included in a pilot snapshot CSV shared with buyers?",
                "options": [
                    "De-identified aggregate operational KPIs with notes/usernames excluded",
                    "Participant codes and free-text clinical notes",
                    "Staff password hashes",
                ],
                "correct": 0,
                "rationale": "Pilot snapshots are PHI-free operational signals; notes and usernames are excluded from comparator exports.",
            },
        ],
    },
    "radiologist_mdt": {
        "code": "CUR-MDT-SAFETY-1",
        "title": "MDT decision-support and image-handling boundaries",
        "refresher_days": 365,
        "modules": [
            {"code": "M1", "title": "Decision-support-only MDT outputs"},
            {"code": "M2", "title": "Local-only image handling, no third-party transfer"},
            {"code": "M3", "title": "Human clinical governance sign-off"},
        ],
        "questions": [
            {
                "id": "R1",
                "prompt": "May KHAI autonomously issue a radiology diagnosis or treatment order?",
                "options": [
                    "Yes, when a structured report is available",
                    "No; outputs are decision-support drafts requiring named human review",
                    "Yes, during shadow mode",
                ],
                "correct": 1,
                "rationale": "No autonomous diagnose, prescribe, dispense or booking; shadow mode is strictly read-only against clinical data.",
            },
            {
                "id": "R2",
                "prompt": "What is the rule for sending medical images to external services?",
                "options": [
                    "Send to any cloud AI vendor for faster review",
                    "Keep images local; no third-party image transfer",
                    "Post meal/photo uploads to a third-party CDN",
                ],
                "correct": 1,
                "rationale": "Image handling stays local; there is no third-party image transfer or PHI monetisation.",
            },
            {
                "id": "R3",
                "prompt": "What does the synthetic DICOMweb/FHIR conformance fixture validator establish?",
                "options": [
                    "Certified US Core / SMART / ABDM interoperability",
                    "Clinical efficacy of imaging workflows",
                    "Structural handling of synthetic fixtures only, not conformance certification",
                ],
                "correct": 2,
                "rationale": "N-09 fixtures check structure only; terminology_conformance stays not_yet_evidenced.",
            },
        ],
    },
}


class OnboardingError(Exception):
    def __init__(self, message: str, *, code: str = "onboarding_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _clean(value: Any, limit: int = 240) -> str:
    return str(value or "").strip()[:limit]


def _validate_non_phi_note(text: Any, conn: sqlite3.Connection) -> str:
    clean = _clean(text, 500)
    if CODE_LIKE_RE.search(clean) or LONG_DIGITS_RE.search(clean):
        raise OnboardingError(
            "text appears to contain an identifier; use only non-PHI business or training text",
            code="potential_identifier_in_text",
        )
    upper = clean.upper()
    for row in conn.execute("SELECT code FROM patients").fetchall():
        if row["code"] and row["code"].upper() in upper:
            raise OnboardingError("text contains a participant code", code="potential_phi_in_text")
    return clean


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


# ── G-14 onboarding checklist ─────────────────────────────────────────────────

def get_onboarding_checklist(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = {
        r["step_id"]: dict(r)
        for r in conn.execute("SELECT * FROM onboarding_step_confirmations").fetchall()
    }
    steps = []
    for step in ONBOARDING_STEPS:
        conf = rows.get(step["id"])
        steps.append({
            **step,
            "confirmed": bool(conf),
            "confirmed_by": conf["confirmed_by"] if conf else None,
            "evidence_ref": conf["evidence_ref"] if conf else None,
            "confirmed_at": conf["confirmed_at"] if conf else None,
        })
    confirmed_count = sum(1 for s in steps if s["confirmed"])
    return {
        "steps": steps,
        "confirmed_count": confirmed_count,
        "total_steps": len(steps),
        "complete": confirmed_count == len(steps),
        "phi_free": True,
        "notice": ONBOARDING_NOTICE,
    }


def confirm_onboarding_step(
    conn: sqlite3.Connection,
    *,
    step_id: str,
    confirmed_by: str,
    evidence_ref: str,
    note: str = "",
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    valid = {s["id"] for s in ONBOARDING_STEPS}
    clean_step = str(step_id or "").strip()
    if clean_step not in valid:
        raise OnboardingError("unknown onboarding step", code="unknown_step", status=404)
    clean_ref = _validate_non_phi_note(evidence_ref, conn)
    if len(clean_ref) < 3:
        raise OnboardingError("evidence_ref is required (>=3 characters)", code="invalid_evidence_ref")
    clean_note = _validate_non_phi_note(note, conn)
    existing = conn.execute(
        "SELECT * FROM onboarding_step_confirmations WHERE step_id = ?", (clean_step,)
    ).fetchone()
    if existing:
        return {"step_id": clean_step, "already_confirmed": True, "confirmed_at": existing["confirmed_at"]}
    ts = now_iso()
    conn.execute(
        """INSERT INTO onboarding_step_confirmations
           (step_id, confirmed_by, evidence_ref, note, confirmed_at)
           VALUES (?, ?, ?, ?, ?)""",
        (clean_step, confirmed_by, clean_ref, clean_note, ts),
    )
    append_audit(
        conn,
        actor=confirmed_by,
        role="admin",
        action="onboarding_step_confirmed",
        resource_type="onboarding_step",
        resource_id=clean_step,
        region_code=region_code,
        detail={"evidence_ref": clean_ref, "note": clean_note, "clinical_actions": 0},
    )
    return {"step_id": clean_step, "already_confirmed": False, "confirmed_by": confirmed_by, "confirmed_at": ts}


# ── G-14 air-gapped installer bundle manifest ─────────────────────────────────

MANIFEST_FILES: tuple[str, ...] = (
    "run.py", "wsgi.py", "requirements.txt", "Dockerfile", "docker-compose.yml",
    ".env.example", "deploy/nginx-tls.conf.example", "PRODUCTION_CHECKLIST.md", "SECURITY.md",
    "docs/SECURITY_HARDENING.md",
)


def _bundle_paths(root: Path) -> list[Path]:
    files: list[Path] = []
    pkg = root / "khai_hospital"
    if pkg.is_dir():
        for p in sorted(pkg.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".html", ".js", ".css", ".json", ".svg"):
                files.append(p)
    for rel in MANIFEST_FILES:
        p = root / rel
        if p.is_file():
            files.append(p)
    return files


def build_installer_manifest(root_dir: str | Path | None = None) -> dict[str, Any]:
    root = Path(root_dir or Path(__file__).resolve().parent.parent)
    entries = []
    for p in _bundle_paths(root):
        rel = p.relative_to(root).as_posix()
        raw = p.read_bytes()
        entries.append({"path": rel, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
    return {
        "kind": MANIFEST_KIND,
        "generated_at": now_iso(),
        "schema_versions": [version for version, _, _ in MIGRATIONS],
        "python_requires": ">=3.11",
        "config_template": ".env.example (placeholders only; no secrets included)",
        "external_browser_fetches": 0,
        "file_count": len(entries),
        "files": entries,
        "phi_free": True,
        "notice": INSTALLER_NOTICE,
    }


def verify_installer_bundle(root_dir: str | Path, manifest: dict[str, Any]) -> dict[str, Any]:
    if manifest.get("kind") != MANIFEST_KIND:
        raise OnboardingError("invalid manifest kind", code="invalid_manifest")
    root = Path(root_dir)
    expected = {e["path"]: e for e in manifest.get("files", [])}
    actual = {p.relative_to(root).as_posix(): p for p in _bundle_paths(root)}
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    mismatched = []
    for rel, entry in expected.items():
        p = actual.get(rel)
        if p is not None and hashlib.sha256(p.read_bytes()).hexdigest() != entry["sha256"]:
            mismatched.append(rel)
    return {
        "kind": "khai_airgap_verify_result_v1",
        "ok": not (missing or extra or mismatched),
        "checked_files": len(expected),
        "missing": missing,
        "extra": extra,
        "sha256_mismatches": mismatched,
        "phi_free": True,
        "notice": INSTALLER_NOTICE,
    }


# ── G-23 curricula, competency assessments, certificates and refreshers ───────

def curriculum_catalog() -> dict[str, Any]:
    return {
        "passing_score_pct": PASSING_SCORE_PCT,
        "curricula": [
            {
                "role": role,
                "code": c["code"],
                "title": c["title"],
                "refresher_days": c["refresher_days"],
                "modules": c["modules"],
                "question_count": len(c["questions"]),
            }
            for role, c in CURRICULA.items()
        ],
        "phi_free": True,
        "notice": TRAINING_NOTICE,
    }


def get_role_curriculum(role: str) -> dict[str, Any]:
    c = CURRICULA.get(str(role or "").strip().lower())
    if not c:
        raise OnboardingError("no curriculum defined for role", code="unknown_curriculum_role", status=404)
    return {
        "role": role,
        "code": c["code"],
        "title": c["title"],
        "refresher_days": c["refresher_days"],
        "modules": c["modules"],
        "questions": [
            {"id": q["id"], "prompt": q["prompt"], "options": q["options"]}
            for q in c["questions"]
        ],
        "passing_score_pct": PASSING_SCORE_PCT,
        "phi_free": True,
        "notice": TRAINING_NOTICE,
    }


def record_competency_assessment(
    conn: sqlite3.Connection,
    *,
    username: str,
    role: str,
    answers: dict[str, Any],
    evidence_ref: str,
    recorded_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    clean_user = _clean(username, 80)
    clean_role = str(role or "").strip().lower()
    clean_ref = _validate_non_phi_note(evidence_ref, conn)
    if len(clean_ref) < 3:
        raise OnboardingError("evidence_ref is required (>=3 characters)", code="invalid_evidence_ref")
    user = conn.execute("SELECT username, role, active FROM users WHERE username = ?", (clean_user,)).fetchone()
    if not user or not user["active"]:
        raise OnboardingError("staff user not found or inactive", code="user_not_found", status=404)
    if user["role"] != clean_role:
        raise OnboardingError("role does not match the staff account", code="role_mismatch")
    curriculum = CURRICULA.get(clean_role)
    if not curriculum:
        raise OnboardingError("no curriculum defined for role", code="unknown_curriculum_role")

    questions = curriculum["questions"]
    correct = 0
    answered = 0
    for q in questions:
        val = answers.get(q["id"]) if isinstance(answers, dict) else None
        try:
            idx = int(val)
        except (TypeError, ValueError):
            idx = -1
        if idx == q["correct"]:
            correct += 1
        if 0 <= idx < len(q["options"]):
            answered += 1
    score = round((correct / len(questions)) * 100, 1)
    competent = score >= PASSING_SCORE_PCT
    ts = now_iso()
    due = (_parse_iso(ts) + timedelta(days=curriculum["refresher_days"])).isoformat().replace("+00:00", "Z")
    record_uid = f"TRN-{uuid.uuid4().hex[:10].upper()}"
    certificate_uid = f"CRT-{uuid.uuid4().hex[:10].upper()}"
    conn.execute(
        """INSERT INTO training_records
           (record_uid, certificate_uid, username, role, curriculum_code, score_pct, competent,
            evidence_ref, recorded_by, assessed_at, refresher_due_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            record_uid, certificate_uid, clean_user, clean_role, curriculum["code"], score,
            1 if competent else 0, clean_ref, recorded_by, ts, due,
        ),
    )
    append_audit(
        conn,
        actor=recorded_by,
        role="admin",
        action="training_assessment_recorded",
        resource_type="training_record",
        resource_id=record_uid,
        region_code=region_code,
        detail={
            "username": clean_user,
            "role": clean_role,
            "curriculum_code": curriculum["code"],
            "score_pct": score,
            "competent": competent,
            "evidence_ref": clean_ref,
            "clinical_actions": 0,
        },
    )
    return {
        "record_uid": record_uid,
        "certificate_uid": certificate_uid,
        "username": clean_user,
        "role": clean_role,
        "curriculum_code": curriculum["code"],
        "score_pct": score,
        "answered": answered,
        "question_count": len(questions),
        "competent": competent,
        "evidence_ref": clean_ref,
        "recorded_by": recorded_by,
        "assessed_at": ts,
        "refresher_due_at": due,
        "phi_free": True,
        "notice": TRAINING_NOTICE,
    }


def _format_record(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "record_uid": row["record_uid"],
        "certificate_uid": row["certificate_uid"],
        "username": row["username"],
        "role": row["role"],
        "curriculum_code": row["curriculum_code"],
        "score_pct": row["score_pct"],
        "competent": bool(row["competent"]),
        "evidence_ref": row["evidence_ref"],
        "recorded_by": row["recorded_by"],
        "assessed_at": row["assessed_at"],
        "refresher_due_at": row["refresher_due_at"],
        "phi_free": True,
        "notice": TRAINING_NOTICE,
    }


def get_training_record(conn: sqlite3.Connection, record_uid: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM training_records WHERE record_uid = ?", (record_uid,)).fetchone()
    return _format_record(row) if row else None


def list_training_records(conn: sqlite3.Connection, *, username: str = "") -> list[dict[str, Any]]:
    if username:
        rows = conn.execute(
            "SELECT * FROM training_records WHERE username = ? ORDER BY assessed_at DESC", (username,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM training_records ORDER BY assessed_at DESC").fetchall()
    return [_format_record(r) for r in rows]


def refresher_report(conn: sqlite3.Connection) -> dict[str, Any]:
    """Latest competent record per staff member with due/overdue status (PHI-free)."""
    rows = conn.execute(
        """SELECT tr.* FROM training_records tr
           JOIN (
               SELECT username, MAX(assessed_at) AS latest
               FROM training_records WHERE competent = 1 GROUP BY username
           ) m ON tr.username = m.username AND tr.assessed_at = m.latest
           WHERE tr.competent = 1
           ORDER BY tr.refresher_due_at ASC"""
    ).fetchall()
    now = _parse_iso(now_iso())
    items = []
    for r in rows:
        due = _parse_iso(r["refresher_due_at"])
        items.append({
            "username": r["username"],
            "role": r["role"],
            "curriculum_code": r["curriculum_code"],
            "certificate_uid": r["certificate_uid"],
            "refresher_due_at": r["refresher_due_at"],
            "overdue": due < now,
            "days_remaining": round((due - now).total_seconds() / 86400, 1),
        })
    return {
        "tracked_staff": len(items),
        "overdue_count": sum(1 for i in items if i["overdue"]),
        "items": items,
        "phi_free": True,
        "notice": TRAINING_NOTICE,
    }


def training_records_csv(conn: sqlite3.Connection) -> str:
    import csv
    import io

    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([
        "record_uid", "certificate_uid", "username", "role", "curriculum_code", "score_pct",
        "competent", "evidence_ref", "recorded_by", "assessed_at", "refresher_due_at", "notice",
    ])
    for r in list_training_records(conn):
        w.writerow([
            r["record_uid"], r["certificate_uid"], r["username"], r["role"], r["curriculum_code"],
            r["score_pct"], r["competent"], r["evidence_ref"], r["recorded_by"],
            r["assessed_at"], r["refresher_due_at"], TRAINING_NOTICE,
        ])
    return out.getvalue()


def onboarding_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    checklist = get_onboarding_checklist(conn)
    refreshers = refresher_report(conn)
    return {
        "checklist_confirmed": checklist["confirmed_count"],
        "checklist_total": checklist["total_steps"],
        "checklist_complete": checklist["complete"],
        "training_records_total": conn.execute("SELECT COUNT(*) FROM training_records").fetchone()[0],
        "competent_staff": refreshers["tracked_staff"],
        "overdue_refreshers": refreshers["overdue_count"],
        "phi_free": True,
        "notice": "Aggregate onboarding/training bookkeeping only; does not promote any buyer-readiness evidence gap.",
    }
