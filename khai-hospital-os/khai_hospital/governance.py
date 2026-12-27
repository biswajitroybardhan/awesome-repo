"""Clinical governance helpers (human oversight evidence, not certification)."""

from __future__ import annotations

import json
import sqlite3
import statistics
from datetime import datetime
from typing import Any

from .db import now_iso
from .intended_use import INTENDED_USE_VERSION
from .security import append_audit

# N-06: suppress any role/time cell smaller than this so telemetry can never
# identify or rank an individual clinician.
HUMAN_FACTORS_MIN_CELL = 5

REVIEWER_QUALIFICATIONS = {
    "clinician": "licensed_clinician_or_clinical_officer",
    "radiologist_mdt": "radiologist_or_mdt_specialist",
    "pharmacist": "licensed_pharmacist",
    "admin": "authorized_clinical_governance_admin",
}


def _clean(value: Any, limit: int = 500) -> str:
    return str(value or "").strip()[:limit]


def normalize_proposal_decision(body: dict[str, Any], *, role: str, username: str) -> dict[str, Any]:
    """Validate and normalise an auditable human decision on an agent proposal.

    A human reviewer must supply a rationale (the legacy ``note`` field is
    accepted as the rationale fallback). Nothing here authorises autonomous
    clinical action: the recorded decision is evidence of human oversight only.
    """
    decision = _clean(body.get("decision"), 40).lower()
    if decision not in {"accepted", "edited", "rejected"}:
        raise ValueError("decision must be accepted, edited, or rejected")
    note = _clean(body.get("note"), 500)
    rationale = _clean(body.get("rationale") or body.get("reason") or note, 1000)
    if not rationale:
        raise ValueError("rationale is required for an auditable human decision")
    review_basis = _clean(body.get("review_basis") or body.get("basis"), 500)
    reviewer_name = _clean(
        body.get("reviewer_name") or body.get("reviewer_display_name") or username, 120
    )
    reviewer_qualification = _clean(
        body.get("reviewer_qualification") or REVIEWER_QUALIFICATIONS.get(role, "authorized_reviewer"),
        120,
    )
    override_reason = _clean(body.get("override_reason"), 1000)
    if decision in {"edited", "rejected"} and not override_reason:
        override_reason = rationale
    return {
        "decision": decision,
        "note": note,
        "rationale": rationale,
        "review_basis": review_basis,
        "reviewer_name": reviewer_name,
        "reviewer_qualification": reviewer_qualification,
        "override_reason": override_reason,
        "reviewed_at": now_iso(),
    }


def compute_decision_conflict_context(conn: sqlite3.Connection, username: str) -> dict[str, Any]:
    """G-05: attach COI disclosures and logged engagements to a review record.

    This is evidence for a local committee agenda, not an automated conflict
    determination, recusal, or endorsement check.
    """
    user = (username or "").strip()
    if not user:
        return {
            "reviewer": "",
            "active_disclosures": [],
            "linked_engagements": [],
            "disclosure_count": 0,
            "engagement_count": 0,
            "conflict_review_required": False,
            "notice": (
                "No reviewer username recorded; COI/engagement linkage unavailable. "
                "Committee review and any recusal remain human decisions."
            ),
        }
    disclosures = conn.execute(
        """SELECT disclosure_id, company_name, relationship_type, amount_range, disclosed_at, expires_at
           FROM conflict_disclosures
           WHERE username = ? AND status = 'active'
           ORDER BY disclosed_at DESC""",
        (user,),
    ).fetchall()
    engagements = conn.execute(
        """SELECT engagement_id, company_name, purpose, subject, status, scheduled_at
           FROM mr_engagements
           WHERE clinician_username = ? AND status != 'declined'
           ORDER BY created_at DESC""",
        (user,),
    ).fetchall()
    material = [d for d in disclosures if d["relationship_type"] != "none"]
    return {
        "reviewer": user,
        "active_disclosures": [dict(d) for d in disclosures],
        "linked_engagements": [dict(e) for e in engagements],
        "disclosure_count": len(disclosures),
        "engagement_count": len(engagements),
        "conflict_review_required": bool(material or engagements),
        "notice": (
            "In-product COI/engagement linkage for committee agenda review only. "
            "No automated recusal, conflict determination, or clearance is made."
        ),
    }


def record_proposal_decision(
    conn: sqlite3.Connection,
    *,
    proposal_row: dict[str, Any],
    decision: dict[str, Any],
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Persist review rationale/qualification and append it to the audit hash chain."""
    ts = decision["reviewed_at"]
    conflict_context = compute_decision_conflict_context(conn, actor)
    conn.execute(
        """UPDATE agent_proposals
           SET decision = ?, decision_note = ?, decided_by = ?, decided_at = ?,
               review_rationale = ?, review_basis = ?, reviewer_name = ?,
               reviewer_qualification = ?, override_reason = ?
           WHERE proposal_uid = ?""",
        (
            decision["decision"],
            decision["note"],
            actor,
            ts,
            decision["rationale"],
            decision["review_basis"],
            decision["reviewer_name"],
            decision["reviewer_qualification"],
            decision["override_reason"],
            proposal_row["proposal_uid"],
        ),
    )
    detail = {
        "code": proposal_row["code"],
        "agent_name": proposal_row["agent_name"],
        "category": proposal_row["category"],
        "decision": decision["decision"],
        "note": decision["note"],
        "rationale": decision["rationale"],
        "review_basis": decision["review_basis"],
        "reviewer_name": decision["reviewer_name"],
        "reviewer_qualification": decision["reviewer_qualification"],
        "override_reason": decision["override_reason"],
        "reviewed_at": ts,
        "evidence": json.loads(proposal_row["evidence_json"] or "[]"),
        "conflict_context": conflict_context,
    }
    append_audit(
        conn,
        actor=actor,
        role=role,
        action=f"proposal_{decision['decision']}",
        resource_type="agent_proposal",
        resource_id=proposal_row["proposal_uid"],
        region_code=region_code,
        detail=detail,
    )
    return detail


def _iso_delta_minutes(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    try:
        a = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
    except ValueError:
        return None
    minutes = (b - a).total_seconds() / 60.0
    return minutes if minutes >= 0 else None


def compute_human_factors_telemetry(
    conn: sqlite3.Connection, *, min_cell: int = HUMAN_FACTORS_MIN_CELL
) -> dict[str, Any]:
    """N-06: de-identified, k-anonymised automation-bias / human-factors telemetry.

    Answers oversight questions (acceptance without edit, override distribution
    by role, time-to-decision, alert burden) without exposing patient codes,
    individual clinician identities, rationale text, or performance rankings.
    Small cells are suppressed so a single reviewer cannot be reconstructed.
    """
    min_cell = max(2, int(min_cell))
    rows = conn.execute(
        """SELECT proposal_uid, code, category, agent_name, created_at, decided_at,
                  decision, decided_by
           FROM agent_proposals"""
    ).fetchall()
    audit_rows = conn.execute(
        """SELECT resource_id, role, at
           FROM audit_log
           WHERE action IN ('proposal_accepted', 'proposal_edited', 'proposal_rejected')"""
    ).fetchall()
    decision_role = {r["resource_id"]: r["role"] for r in audit_rows}
    decision_audit_at = {r["resource_id"]: r["at"] for r in audit_rows}

    decided = [r for r in rows if r["decision"] != "pending"]
    pending = [r for r in rows if r["decision"] == "pending"]
    n_decided = len(decided)
    accepted = sum(1 for r in decided if r["decision"] == "accepted")
    edited = sum(1 for r in decided if r["decision"] == "edited")
    rejected = sum(1 for r in decided if r["decision"] == "rejected")
    overrides = edited + rejected

    role_counts: dict[str, int] = {}
    for r in decided:
        role = decision_role.get(r["proposal_uid"]) or "unknown"
        role_counts[role] = role_counts.get(role, 0) + 1
    role_breakdown = {role: count for role, count in sorted(role_counts.items()) if count >= min_cell}
    suppressed_role_cells = sum(1 for count in role_counts.values() if count < min_cell)

    durations = [
        d
        for r in decided
        if (d := _iso_delta_minutes(r["created_at"], decision_audit_at.get(r["proposal_uid"]) or r["decided_at"]))
        is not None
    ]
    median_minutes = round(statistics.median(durations), 1) if len(durations) >= min_cell else None

    by_category: dict[str, int] = {}
    patient_counts: dict[str, int] = {}
    for r in rows:
        by_category[r["category"]] = by_category.get(r["category"], 0) + 1
        patient_counts[r["code"]] = patient_counts.get(r["code"], 0) + 1
    visible_categories = {k: v for k, v in sorted(by_category.items()) if v >= min_cell}
    suppressed_category_cells = sum(1 for v in by_category.values() if v < min_cell)
    distinct_patients = len(patient_counts)
    alert_burden = {
        "proposals_total": len(rows),
        "distinct_patients_with_proposals": distinct_patients,
        "mean_proposals_per_patient": round(len(rows) / distinct_patients, 2) if distinct_patients >= min_cell else None,
        "pending_backlog_pct": round(100.0 * len(pending) / len(rows), 1) if len(rows) >= min_cell else None,
        "by_category": visible_categories,
        "suppressed_category_cells": suppressed_category_cells,
    }

    return {
        "generated_at": now_iso(),
        "min_cell_size": min_cell,
        "phi_free": True,
        "individual_clinician_rows": 0,
        "used_for_performance_ranking": False,
        "decisions_total": n_decided,
        "pending_total": len(pending),
        "acceptance_without_edit": accepted,
        "acceptance_without_edit_pct": round(100.0 * accepted / n_decided, 1) if n_decided >= min_cell else None,
        "edit_count": edited,
        "reject_count": rejected,
        "override_count": overrides,
        "override_rate_pct": round(100.0 * overrides / n_decided, 1) if n_decided >= min_cell else None,
        "override_distribution_by_role": role_breakdown,
        "suppressed_role_cells": suppressed_role_cells,
        "timed_decisions": len(durations),
        "median_time_to_decision_minutes": median_minutes,
        "alert_burden": alert_burden,
        "limits": (
            "De-identified aggregate product telemetry only. Cells below the k-anonymity "
            "minimum are suppressed; no per-clinician rows, patient codes, rationale text, "
            "productivity ranking, disciplinary use, clinical validation, or regulatory clearance."
        ),
    }


def compute_governance_evidence(conn: sqlite3.Connection) -> dict[str, Any]:
    """Server-derived oversight evidence from recorded human decisions.

    This is inspectable product evidence (G-02/G-03 baseline), not an
    independent audit, certification, or regulatory clearance.
    """
    rows = conn.execute(
        """SELECT decision, decided_by, review_rationale, review_basis,
                  reviewer_name, reviewer_qualification, override_reason
           FROM agent_proposals WHERE decision != 'pending'"""
    ).fetchall()
    overrides = [r for r in rows if r["decision"] in {"edited", "rejected"}]
    return {
        "generated_at": now_iso(),
        "intended_use_version": INTENDED_USE_VERSION,
        "intended_use_status": "draft_for_clinical_governance_review",
        "oversight": {
            "decisions_recorded": len(rows),
            "decisions_with_rationale": sum(1 for r in rows if (r["review_rationale"] or "").strip()),
            "decisions_with_review_basis": sum(1 for r in rows if (r["review_basis"] or "").strip()),
            "decisions_with_reviewer_qualification": sum(
                1 for r in rows if (r["reviewer_qualification"] or "").strip()
            ),
            "overrides_recorded": len(overrides),
            "overrides_with_reason": sum(1 for r in overrides if (r["override_reason"] or "").strip()),
            "distinct_decided_by": len({(r["decided_by"] or "").strip() for r in rows if (r["decided_by"] or "").strip()}),
            "audit_verification": "GET /api/audit/verify",
        },
        "human_factors": compute_human_factors_telemetry(conn),
        "limits": (
            "In-product human-review evidence only. Not an independent clinical governance "
            "committee, VAPT, certification, or regulatory clearance. The local hospital must "
            "appoint named reviewers and ratify intended use before clinical deployment."
        ),
    }
