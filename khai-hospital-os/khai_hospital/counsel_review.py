"""G-21/G-26: named human legal counsel / DPO review records for buyer drafts.

A recorded review is a governance artefact, **not** legal advice produced by KHAI,
not a certification, and not an automatic promotion of a draft mapping into a
compliance determination. Only an explicitly attested human review with outcome
``reviewed_no_changes`` or ``reviewed_with_changes`` sets
``independent_legal_review: true`` for that exact scope.
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from .db import now_iso
from .security import append_audit

SCOPES = frozenset({
    "rfp-matrix-v1",
    "jurisdiction-pack-v1:CN",
    "jurisdiction-pack-v1:SG",
    "jurisdiction-pack-v1:AU",
})
OUTCOMES = frozenset({
    "reviewed_no_changes",
    "reviewed_with_changes",
    "changes_requested",
    "not_reviewed",
})
CLEARED_OUTCOMES = frozenset({"reviewed_no_changes", "reviewed_with_changes"})
REVIEW_NOTICE = (
    "Legal/counsel review record only. KHAI does not provide legal advice or a "
    "regulatory determination. A human review record does not constitute a "
    "DPIA, certification, independent security audit, or clinical validation."
)


class CounselReviewError(ValueError):
    def __init__(self, message: str, *, code: str = "bad_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _clean(value: Any, limit: int = 300) -> str:
    return str(value or "").strip()[:limit]


def _ack(value: Any) -> bool:
    return value is True or str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def empty_review(scope: str) -> dict[str, Any]:
    return {
        "scope": scope,
        "status": "not_reviewed",
        "independent_legal_review": False,
        "reviewer_name": "",
        "reviewer_role": "",
        "organization": "",
        "reviewed_at": "",
        "scope_notes": "",
        "attestation": False,
        "notice": REVIEW_NOTICE,
    }


def _public(row) -> dict[str, Any]:
    return {
        "scope": row["scope"],
        "status": row["status"],
        "independent_legal_review": bool(row["attestation"]) and row["status"] in CLEARED_OUTCOMES,
        "reviewer_name": row["reviewer_name"],
        "reviewer_role": row["reviewer_role"],
        "organization": row["organization"],
        "reviewed_at": row["reviewed_at"],
        "scope_notes": row["scope_notes"],
        "attestation": bool(row["attestation"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "notice": REVIEW_NOTICE,
    }


def get_counsel_review(conn: sqlite3.Connection, scope: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM counsel_review_records WHERE scope = ? ORDER BY rowid DESC LIMIT 1", (scope,)
    ).fetchone()
    return _public(row) if row else empty_review(scope)


def counsel_review_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    reviews = {scope: get_counsel_review(conn, scope) for scope in sorted(SCOPES)}
    return {
        "version": "counsel-review-v1",
        "reviewed_scopes": sum(1 for r in reviews.values() if r["independent_legal_review"]),
        "total_scopes": len(SCOPES),
        "reviews": reviews,
        "phi_free": True,
        "notice": REVIEW_NOTICE,
    }


def record_counsel_review(
    conn: sqlite3.Connection, *, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    """Persist a named human counsel/DPO review for one frozen draft scope."""
    if role != "admin":
        raise CounselReviewError("Only an admin may record a counsel review.", status=403)
    scope = str(payload.get("scope") or "").strip()
    if scope not in SCOPES:
        raise CounselReviewError(f"Unknown review scope '{scope}'.")
    status = str(payload.get("status") or "").strip()
    if status not in OUTCOMES:
        raise CounselReviewError("Status must be a valid counsel review outcome.")
    reviewer_name = _clean(payload.get("reviewer_name"), 120)
    reviewer_role = _clean(payload.get("reviewer_role"), 120)
    organization = _clean(payload.get("organization"), 160)
    reviewed_at = _clean(payload.get("reviewed_at"), 40) or now_iso()
    scope_notes = _clean(payload.get("scope_notes"), 1000)
    if status != "not_reviewed":
        if not reviewer_name or not reviewer_role:
            raise CounselReviewError("Named reviewer name and role are required.")
        if not _ack(payload.get("attestation")):
            raise CounselReviewError(
                "Explicit human counsel/DPO attestation is required.",
                code="attestation_required", status=403,
            )

    review_id = "crv_" + uuid.uuid4().hex[:16]
    conn.execute(
        """INSERT INTO counsel_review_records
           (review_id, scope, status, reviewer_name, reviewer_role, organization,
            reviewed_at, scope_notes, attestation, created_by, created_role, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (review_id, scope, status, reviewer_name, reviewer_role, organization,
         reviewed_at, scope_notes, 1 if _ack(payload.get("attestation")) else 0,
         actor, role, now_iso()),
    )
    # PHI-free / reviewer-name-free audit detail.
    append_audit(
        conn, actor=actor, role=role, action="counsel_review_recorded",
        resource_type="counsel_review", resource_id=review_id,
        region_code=region_code,
        detail={"scope": scope, "status": status, "independent_legal_review": status in CLEARED_OUTCOMES},
    )
    return get_counsel_review(conn, scope)
