"""Clinical governance helpers (human oversight evidence, not certification)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .db import now_iso
from .intended_use import INTENDED_USE_VERSION
from .security import append_audit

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
        "limits": (
            "In-product human-review evidence only. Not an independent clinical governance "
            "committee, VAPT, certification, or regulatory clearance. The local hospital must "
            "appoint named reviewers and ratify intended use before clinical deployment."
        ),
    }
