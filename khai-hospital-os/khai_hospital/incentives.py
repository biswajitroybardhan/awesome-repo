"""G-25 — Human-approved incentive workflow (approval + segregated bookkeeping only).

Point events alone never authorise a reward. Every disbursement record requires:
1. an explicit human clinical-governance approval by someone other than the requester,
   with conflict-of-interest attestation and a written reason;
2. a separate named human disbursement bookkeeper (approver cannot disburse);
3. an operator-supplied disbursement reference.

KHAI does **not** execute payments, calculate entitlements, or allow
per-prescription / per-recommendation / per-patient-volume incentives.
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from .db import now_iso
from .security import append_audit

PROHIBITED_METRICS = frozenset({
    "per_prescription", "per_recommendation", "per_diagnosis", "patient_volume",
    "dispense_volume", "refill_volume",
})
REVIEW_DECISIONS = frozenset({"approved_for_disbursement", "rejected"})
COMPLIANCE_NOTE = (
    "No per-prescription, per-recommendation, per-diagnosis, or per-patient-volume "
    "incentives. All rewards require named human clinical-governance approval, "
    "conflict-of-interest disclosure, regulatory/KOLAntikickback review by local "
    "counsel, and segregated disbursement bookkeeping. KHAI never executes payments."
)
NOTICE = (
    "Internal approval/disbursement bookkeeping only. Not a payment gateway, "
    "not an entitlement calculation, not legal advice, and not authorisation to "
    "pay. Local legal/compliance review and named human owners remain external."
)


class IncentiveWorkflowError(ValueError):
    def __init__(self, message: str, *, code: str = "bad_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _clean(value: Any, limit: int = 300) -> str:
    return str(value or "").strip()[:limit]


def _ack(value: Any) -> bool:
    return value is True or str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _public(row) -> dict[str, Any]:
    return {
        "request_uid": row["request_uid"],
        "event_id": row["event_id"],
        "program_id": row["program_id"],
        "username": row["username"],
        "points": int(row["points"]),
        "reward_description": row["reward_description"],
        "status": row["status"],
        "compliance_note": row["compliance_note"],
        "requested_by": row["requested_by"],
        "requested_at": row["requested_at"],
        "reviewed_by": row["reviewed_by"],
        "review_decision": row["review_decision"],
        "review_note": row["review_note"],
        "reviewed_at": row["reviewed_at"],
        "disbursed_by": row["disbursed_by"],
        "disbursed_at": row["disbursed_at"],
        "disbursement_reference": row["disbursement_reference"],
        "payment_execution": False,
        "notice": NOTICE,
    }


def _load(conn: sqlite3.Connection, uid: str):
    row = conn.execute(
        "SELECT * FROM incentive_approval_requests WHERE request_uid = ?", (uid,)
    ).fetchone()
    if not row:
        raise IncentiveWorkflowError("Incentive approval request not found.", code="not_found", status=404)
    return row


def create_approval_request(
    conn: sqlite3.Connection, *, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    if role not in {"admin", "coordinator"}:
        raise IncentiveWorkflowError("Only admin or coordinator may raise an approval request.", status=403)
    event_id = _clean(payload.get("event_id"), 120)
    if not event_id:
        raise IncentiveWorkflowError("event_id is required.")
    event = conn.execute("SELECT * FROM incentive_events WHERE event_id = ?", (event_id,)).fetchone()
    if not event:
        raise IncentiveWorkflowError("Incentive point event not found.", code="not_found", status=404)
    metric = str(event["metric"] or "").strip().lower()
    if metric in PROHIBITED_METRICS:
        raise IncentiveWorkflowError(
            "Incentives tied to prescriptions, recommendations, diagnoses or patient volume are prohibited.",
            code="prohibited_incentive_metric", status=403,
        )
    existing = conn.execute(
        """SELECT 1 FROM incentive_approval_requests WHERE event_id = ?
           AND status NOT IN ('rejected', 'cancelled') LIMIT 1""", (event_id,)
    ).fetchone()
    if existing:
        raise IncentiveWorkflowError(
            "An active approval request already exists for this event.",
            code="duplicate_request", status=409,
        )
    program_id = str(event["program_id"] or "")
    program = conn.execute(
        "SELECT reward_description, compliance_note FROM incentive_programs WHERE program_id = ?", (program_id,)
    ).fetchone()
    if not program:
        raise IncentiveWorkflowError("Incentive program not found.", code="not_found", status=404)

    uid = "inc_" + uuid.uuid4().hex[:16]
    conn.execute(
        """INSERT INTO incentive_approval_requests
           (request_uid, event_id, program_id, username, points, reward_description,
            status, compliance_note, requested_by, requested_at)
           VALUES (?, ?, ?, ?, ?, ?, 'pending_clinical_governance_review', ?, ?, ?)""",
        (uid, event_id, program_id, event["username"], int(event["points"] or 0),
         program["reward_description"], COMPLIANCE_NOTE, actor, now_iso()),
    )
    append_audit(
        conn, actor=actor, role=role, action="incentive_approval_requested",
        resource_type="incentive_approval", resource_id=uid,
        region_code=region_code,
        detail={"event_id": event_id, "status": "pending_clinical_governance_review", "payment_execution": False},
    )
    return _public(_load(conn, uid))


def review_approval_request(
    conn: sqlite3.Connection, *, uid: str, payload: dict[str, Any],
    actor: str, role: str, region_code: str,
) -> dict[str, Any]:
    if role != "admin":
        raise IncentiveWorkflowError("Only an admin clinical-governance reviewer may approve/reject.", status=403)
    row = _load(conn, uid)
    if row["status"] != "pending_clinical_governance_review":
        raise IncentiveWorkflowError("Only pending requests may be reviewed.", code="invalid_state", status=409)
    if actor == row["requested_by"]:
        raise IncentiveWorkflowError(
            "The requester cannot approve their own incentive request.",
            code="segregation_of_duties", status=409,
        )
    decision = str(payload.get("decision") or "").strip()
    if decision not in REVIEW_DECISIONS:
        raise IncentiveWorkflowError("Decision must be approved_for_disbursement or rejected.")
    note = _clean(payload.get("note"), 1000)
    if not note:
        raise IncentiveWorkflowError("A written review rationale is required.")
    if not _ack(payload.get("coi_attestation")):
        raise IncentiveWorkflowError(
            "Explicit conflict-of-interest and compliance attestation is required.",
            code="attestation_required", status=403,
        )
    conn.execute(
        """UPDATE incentive_approval_requests
           SET status = ?, reviewed_by = ?, reviewed_role = ?, review_decision = ?,
               review_note = ?, reviewed_at = ?
           WHERE request_uid = ?""",
        (decision, actor, role, decision, note, now_iso(), uid),
    )
    append_audit(
        conn, actor=actor, role=role, action="incentive_approval_reviewed",
        resource_type="incentive_approval", resource_id=uid,
        region_code=region_code,
        detail={"decision": decision, "segregated_review": True, "payment_execution": False},
    )
    return _public(_load(conn, uid))


def record_disbursement(
    conn: sqlite3.Connection, *, uid: str, payload: dict[str, Any],
    actor: str, role: str, region_code: str,
) -> dict[str, Any]:
    """Record an operator-confirmed payout reference. Never initiates a payment."""
    if role != "admin":
        raise IncentiveWorkflowError("Only an admin bookkeeper may record disbursement.", status=403)
    row = _load(conn, uid)
    if row["status"] != "approved_for_disbursement":
        raise IncentiveWorkflowError("Only approved requests may be marked disbursed.", code="invalid_state", status=409)
    if actor == row["reviewed_by"]:
        raise IncentiveWorkflowError(
            "The approving reviewer cannot also record disbursement; segregation of duties required.",
            code="segregation_of_duties", status=409,
        )
    reference = _clean(payload.get("disbursement_reference"), 120)
    if not reference:
        raise IncentiveWorkflowError("A human-supplied disbursement reference is required.")
    if not _ack(payload.get("attestation")):
        raise IncentiveWorkflowError(
            "Explicit attestation that an authorised human payment was made is required.",
            code="attestation_required", status=403,
        )
    conn.execute(
        """UPDATE incentive_approval_requests
           SET status = 'disbursed', disbursed_by = ?, disbursed_at = ?, disbursement_reference = ?
           WHERE request_uid = ?""",
        (actor, now_iso(), reference, uid),
    )
    append_audit(
        conn, actor=actor, role=role, action="incentive_disbursement_recorded",
        resource_type="incentive_approval", resource_id=uid,
        region_code=region_code,
        detail={"status": "disbursed", "segregated_bookkeeping": True, "payment_execution": False},
    )
    return _public(_load(conn, uid))


def list_approval_requests(conn: sqlite3.Connection, *, limit: int = 50) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 50), 200))
    rows = conn.execute(
        "SELECT * FROM incentive_approval_requests ORDER BY requested_at DESC, rowid DESC LIMIT ?", (limit,)
    ).fetchall()
    return [_public(r) for r in rows]


def incentive_workflow_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    counts = {
        str(r["status"]): int(r["n"])
        for r in conn.execute(
            "SELECT status, COUNT(*) AS n FROM incentive_approval_requests GROUP BY status ORDER BY status"
        ).fetchall()
    }
    return {
        "version": "incentive-approval-v1",
        "status_counts": counts,
        "total": sum(counts.values()),
        "payment_execution": False,
        "prohibited_metrics": sorted(PROHIBITED_METRICS),
        "compliance_note": COMPLIANCE_NOTE,
        "phi_free": True,
        "notice": NOTICE,
    }
