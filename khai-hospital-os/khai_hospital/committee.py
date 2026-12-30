"""G-01/G-02/G-03/G-05: human-run governance committee records (non-clinical).

KHAI never convenes, chairs, appoints, decides, ratifies, or executes anything.
Every record is a human attestation written by an authenticated staff user.

Hard boundaries:
- Committee decisions are governance records only. They **never** update
  ``agent_proposals.decision``, create/modify medication orders, prescribe,
  dispense, diagnose, book appointments, or touch patient tables.
- No patient identifiers are stored or exported: payloads are never copied by
  key (explicit column allowlists), all free-text fields are screened against
  local patient codes, ``agent_proposals.code``/``evidence_json`` are never read
  into committee records, and exports re-check the serialized payload.
- Audit-log ``detail`` carries identifiers, enum states, counts and SHA-256
  digests only (no member names, rationale text, or patient identifiers).
- Software checks enforce recorded procedural rules only (quorum of recorded
  positions, no self-appointment, no self-review of reconsideration, human
  conflict/recusal review before decision, separation of independent reviewer).
  They do not make legal conflict determinations, accredit committees, or grant
  regulatory clearance.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
import uuid
from typing import Any

from .db import now_iso
from .governance import compute_decision_conflict_context
from .intended_use import INTENDED_USE_VERSION, get_intended_use_register
from .security import append_audit

COMMITTEE_VERSION = "governance-committee-v1"

MEMBER_ROLES = frozenset({
    "chair", "co_chair", "secretary", "member", "independent_reviewer", "lay_representative",
})
DECISION_CHAIR_ROLES = frozenset({"chair", "co_chair"})
TOPIC_KINDS = frozenset({"proposal_review", "intended_use", "policy", "safety_signal", "other"})
POSITIONS = frozenset({"support", "oppose", "abstain", "right_to_refuse"})
DECISIONS = frozenset({"approved", "rejected", "deferred", "amendment_requested"})
REVIEW_OUTCOMES = frozenset({"concurs", "concurs_with_conditions", "non_concurrence_override", "abstained"})
RECON_REVIEW_DECISIONS = frozenset({"accepted_for_reconsideration", "declined"})
RESOLVED_RECUSAL_STATUSES = frozenset({"recused", "no_recusal_required"})

_FUNCTION_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
_PATIENT_TOKEN_RE = re.compile(r"(?i)\b(?:SGP|CHN|AUS|IND|MRN|UHID)\d{2,}\b")

NOTICE = (
    "Human governance record only. KHAI does not convene, chair, appoint, decide, "
    "or accredit a committee. Committee decisions never execute clinical actions "
    "(no order, dispense, prescription, diagnosis, proposal sign-off, or booking "
    "is changed or created). Records are not regulatory clearance, certification, "
    "or an independent audit."
)


class GovernanceError(ValueError):
    def __init__(self, message: str, *, code: str = "bad_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _clean(value: Any, limit: int = 300) -> str:
    return str(value or "").strip()[:limit]


def _ack(value: Any) -> bool:
    return value is True or str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _require_ack(payload: dict[str, Any], key: str) -> None:
    if not _ack(payload.get(key)):
        raise GovernanceError(
            f"Explicit human confirmation '{key}' is required.",
            code="attestation_required",
            status=403,
        )


def _local_patient_codes(conn: sqlite3.Connection) -> list[str]:
    try:
        rows = conn.execute("SELECT code FROM patients").fetchall()
    except sqlite3.OperationalError:
        return []
    return [str(r["code"]) for r in rows if r["code"] and len(str(r["code"])) >= 3]


def _contains_patient_identifier(text: str, codes: list[str]) -> bool:
    if not text:
        return False
    if _PATIENT_TOKEN_RE.search(text):
        return True
    lowered = text.lower()
    return any(code.lower() in lowered for code in codes)


def _phi_guard(conn: sqlite3.Connection, *texts: Any) -> None:
    codes = _local_patient_codes(conn)
    for value in texts:
        s = str(value or "")
        if _contains_patient_identifier(s, codes):
            raise GovernanceError(
                "Patient identifiers or PHI are not allowed in governance committee records.",
                code="phi_not_allowed",
                status=400,
            )


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _audit_digest(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _audit(
    conn: sqlite3.Connection, *, actor: str, role: str, action: str,
    resource_type: str, resource_id: str, region_code: str, detail: dict[str, Any],
) -> None:
    append_audit(
        conn, actor=actor, role=role, action=action, resource_type=resource_type,
        resource_id=resource_id, region_code=region_code, detail=detail,
    )


def _require_manager_role(role: str) -> None:
    if role not in {"admin", "coordinator"}:
        raise GovernanceError("Only admin or coordinator may manage committee records.", code="forbidden", status=403)


def _require_admin_role(role: str) -> None:
    if role != "admin":
        raise GovernanceError("Only an admin may ratify a committee charter.", code="forbidden", status=403)


def _active_user(conn: sqlite3.Connection, username: str):
    row = conn.execute(
        "SELECT username, role FROM users WHERE username = ? AND active = 1", (username,)
    ).fetchone()
    if not row:
        raise GovernanceError(
            f"Username '{username}' is not an active user account.",
            code="unknown_username", status=400,
        )
    return row


def _get_committee_row(conn: sqlite3.Connection, committee_uid: str):
    row = conn.execute(
        "SELECT * FROM governance_committees WHERE committee_uid = ?", (committee_uid,)
    ).fetchone()
    if not row:
        raise GovernanceError("Committee not found.", code="not_found", status=404)
    return row


def _get_meeting_row(conn: sqlite3.Connection, meeting_uid: str):
    row = conn.execute(
        "SELECT * FROM governance_meetings WHERE meeting_uid = ?", (meeting_uid,)
    ).fetchone()
    if not row:
        raise GovernanceError("Meeting not found.", code="not_found", status=404)
    return row


def _get_agenda_item_row(conn: sqlite3.Connection, agenda_item_uid: str):
    row = conn.execute(
        "SELECT * FROM governance_agenda_items WHERE agenda_item_uid = ?", (agenda_item_uid,)
    ).fetchone()
    if not row:
        raise GovernanceError("Agenda item not found.", code="not_found", status=404)
    return row


def _get_decision_row(conn: sqlite3.Connection, decision_uid: str):
    row = conn.execute(
        "SELECT * FROM governance_decisions WHERE decision_uid = ?", (decision_uid,)
    ).fetchone()
    if not row:
        raise GovernanceError("Committee decision not found.", code="not_found", status=404)
    return row


def _ratified_charter(conn: sqlite3.Connection, committee_uid: str):
    return conn.execute(
        """SELECT * FROM governance_charters
           WHERE committee_uid = ? AND status = 'ratified'
           ORDER BY version DESC LIMIT 1""",
        (committee_uid,),
    ).fetchone()


def _active_membership(conn: sqlite3.Connection, committee_uid: str, username: str):
    return conn.execute(
        """SELECT * FROM governance_members
           WHERE committee_uid = ? AND username = ? AND status = 'active'
           ORDER BY rowid DESC LIMIT 1""",
        (committee_uid, username),
    ).fetchone()


def _recusal_state(conn: sqlite3.Connection, agenda_item_uid: str) -> tuple[set[str], int, int]:
    rows = conn.execute(
        "SELECT subject_username, recusal_status FROM governance_agenda_coi_links WHERE agenda_item_uid = ?",
        (agenda_item_uid,),
    ).fetchall()
    recused = {r["subject_username"] for r in rows if r["recusal_status"] == "recused"}
    under_review = sum(1 for r in rows if r["recusal_status"] == "under_review")
    return recused, under_review, len(rows)


def _public_charter(row) -> dict[str, Any]:
    return {
        "charter_uid": row["charter_uid"],
        "committee_uid": row["committee_uid"],
        "version": int(row["version"]),
        "charter_text": row["charter_text"],
        "quorum_members": int(row["quorum_members"]),
        "independent_member_required": bool(row["independent_member_required"]),
        "status": row["status"],
        "ratified_by": row["ratified_by"],
        "ratified_at": row["ratified_at"],
        "ratification_basis": row["ratification_basis"],
        "attestation": bool(row["attestation"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


def _public_member(row) -> dict[str, Any]:
    return {
        "member_uid": row["member_uid"],
        "committee_uid": row["committee_uid"],
        "username": row["username"],
        "member_role": row["member_role"],
        "qualification": row["qualification"],
        "is_independent": bool(row["is_independent"]),
        "independence_attested": bool(row["independence_attested"]),
        "term_start": row["term_start"],
        "term_end": row["term_end"],
        "status": row["status"],
        "appointed_by": row["appointed_by"],
        "attestation": bool(row["attestation"]),
        "created_at": row["created_at"],
        "ended_at": row["ended_at"],
    }


def _public_meeting(row) -> dict[str, Any]:
    return {
        "meeting_uid": row["meeting_uid"],
        "committee_uid": row["committee_uid"],
        "title": row["title"],
        "scheduled_at": row["scheduled_at"],
        "status": row["status"],
        "opened_by": row["opened_by"],
        "opened_at": row["opened_at"],
        "closed_by": row["closed_by"],
        "closed_at": row["closed_at"],
        "minutes_text": row["minutes_text"],
        "minutes_status": row["minutes_status"],
        "minutes_approved_by": row["minutes_approved_by"],
        "minutes_approved_at": row["minutes_approved_at"],
        "minutes_attestation": bool(row["minutes_attestation"]),
    }


def _public_agenda_item(row) -> dict[str, Any]:
    return {
        "agenda_item_uid": row["agenda_item_uid"],
        "committee_uid": row["committee_uid"],
        "meeting_uid": row["meeting_uid"],
        "item_number": int(row["item_number"]),
        "title": row["title"],
        "topic_kind": row["topic_kind"],
        "proposal_uid": row["proposal_uid"],
        "intended_use_revision_uid": row["intended_use_revision_uid"],
        "summary": row["summary"],
        "status": row["status"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


def _public_link(row) -> dict[str, Any]:
    return {
        "link_uid": row["link_uid"],
        "agenda_item_uid": row["agenda_item_uid"],
        "subject_username": row["subject_username"],
        "link_kind": row["link_kind"],
        "disclosure_id": row["disclosure_id"],
        "engagement_id": row["engagement_id"],
        "recusal_status": row["recusal_status"],
        "decided_by": row["decided_by"],
        "decided_at": row["decided_at"],
        "rationale": row["rationale"],
        "attestation": bool(row["attestation"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


def _public_position(row) -> dict[str, Any]:
    return {
        "position_uid": row["position_uid"],
        "agenda_item_uid": row["agenda_item_uid"],
        "username": row["username"],
        "position": row["position"],
        "statement": row["statement"],
        "recorded_at": row["recorded_at"],
    }


def _public_decision(row) -> dict[str, Any]:
    return {
        "decision_uid": row["decision_uid"],
        "agenda_item_uid": row["agenda_item_uid"],
        "committee_uid": row["committee_uid"],
        "charter_uid": row["charter_uid"],
        "charter_version": int(row["charter_version"]),
        "decision": row["decision"],
        "rationale": row["rationale"],
        "basis": row["basis"],
        "views_summary": row["views_summary"],
        "minority_views": row["minority_views"],
        "decided_by": row["decided_by"],
        "recorded_by": row["recorded_by"],
        "decided_at": row["decided_at"],
        "quorum_present": int(row["quorum_present"]),
        "positions_considered": int(row["positions_considered"]),
        "support_count": int(row["support_count"]),
        "oppose_count": int(row["oppose_count"]),
        "abstain_count": int(row["abstain_count"]),
        "right_to_refuse_count": int(row["refusal_count"]),
        "coi_review_confirmed": bool(row["coi_review_confirmed"]),
        "coi_review_note": row["coi_review_note"],
        "reconsideration_of": row["reconsideration_of"],
        "reconsideration_request_uid": row["reconsideration_request_uid"],
        "superseded_by": row["superseded_by"],
        "clinical_action_executed": False,
        "attestation": bool(row["attestation"]),
        "created_at": row["created_at"],
        "notice": NOTICE,
    }


def _public_review(row) -> dict[str, Any]:
    try:
        conflict_summary = json.loads(row["conflict_summary_json"] or "{}")
    except (TypeError, ValueError):
        conflict_summary = {}
    return {
        "review_uid": row["review_uid"],
        "decision_uid": row["decision_uid"],
        "committee_uid": row["committee_uid"],
        "reviewer_username": row["reviewer_username"],
        "reviewer_account_role": row["reviewer_account_role"],
        "member_role": row["member_role"],
        "reviewer_qualification": row["reviewer_qualification"],
        "review_date": row["review_date"],
        "cited_basis": row["cited_basis"],
        "review_rationale": row["review_rationale"],
        "review_outcome": row["review_outcome"],
        "override_rationale": row["override_rationale"],
        "reviewer_conflict_review_required": bool(row["reviewer_conflict_review_required"]),
        "conflict_context_summary": conflict_summary,
        "attestation": bool(row["attestation"]),
        "recorded_at": row["recorded_at"],
    }


def _safe_conflict_summary(ctx: dict[str, Any], *, reviewer_recusal_status: str = "not_assessed") -> dict[str, Any]:
    """PHI-free COI summary: identifiers, enum types/statuses and counts only (no free text)."""
    disclosures = ctx.get("active_disclosures") or []
    engagements = ctx.get("linked_engagements") or []
    return {
        "disclosure_count": int(ctx.get("disclosure_count", 0)),
        "engagement_count": int(ctx.get("engagement_count", 0)),
        "conflict_review_required": bool(ctx.get("conflict_review_required")),
        "disclosure_ids": [str(d.get("disclosure_id") or "") for d in disclosures],
        "relationship_types": sorted({str(d.get("relationship_type") or "") for d in disclosures if d.get("relationship_type")}),
        "engagement_ids": [str(e.get("engagement_id") or "") for e in engagements],
        "engagement_statuses": sorted({str(e.get("status") or "") for e in engagements if e.get("status")}),
        "reviewer_recusal_status": reviewer_recusal_status,
    }


def _reviewer_recusal_status(conn: sqlite3.Connection, agenda_item_uid: str, username: str) -> str:
    rows = conn.execute(
        "SELECT recusal_status FROM governance_agenda_coi_links WHERE agenda_item_uid = ? AND subject_username = ?",
        (agenda_item_uid, username),
    ).fetchall()
    if not rows:
        return "not_linked"
    statuses = {r["recusal_status"] for r in rows}
    if "recused" in statuses:
        return "recused"
    if "under_review" in statuses:
        return "under_review"
    return "no_recusal_required"


def _public_recon_request(row) -> dict[str, Any]:
    return {
        "request_uid": row["request_uid"],
        "decision_uid": row["decision_uid"],
        "agenda_item_uid": row["agenda_item_uid"],
        "reason": row["reason"],
        "new_evidence_basis": row["new_evidence_basis"],
        "requested_by": row["requested_by"],
        "requested_at": row["requested_at"],
        "status": row["status"],
        "reviewed_by": row["reviewed_by"],
        "reviewed_at": row["reviewed_at"],
        "review_decision": row["review_decision"],
        "review_rationale": row["review_rationale"],
        "consumed_by_decision_uid": row["consumed_by_decision_uid"],
        "attestation": bool(row["attestation"]),
    }


def _public_iu_revision(row) -> dict[str, Any]:
    return {
        "revision_uid": row["revision_uid"],
        "function_id": row["function_id"],
        "version_label": row["version_label"],
        "name": row["name"],
        "intended_use": row["intended_use"],
        "not_intended_for": row["not_intended_for"],
        "human_oversight": row["human_oversight"],
        "supersedes_version": row["supersedes_version"],
        "status": row["status"],
        "ratified_decision_uid": row["ratified_decision_uid"],
        "ratified_by": row["ratified_by"],
        "ratified_at": row["ratified_at"],
        "attestation": bool(row["attestation"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "notice": (
            "Local intended-use governance record only. Ratification by a local human "
            "committee is not FDA clearance, EU MDR conformity, or regulatory approval."
        ),
    }


# ---------------------------------------------------------------------------
# G-01: committee, versioned charter, named membership
# ---------------------------------------------------------------------------

def create_committee(
    conn: sqlite3.Connection, *, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    name = _clean(payload.get("name"), 200)
    purpose = _clean(payload.get("purpose"), 1000)
    if not name or not purpose:
        raise GovernanceError("name and purpose are required.")
    _phi_guard(conn, name, purpose)
    uid = _uid("cmte")
    ts = now_iso()
    conn.execute(
        "INSERT INTO governance_committees (committee_uid, name, purpose, status, created_by, created_at) VALUES (?, ?, ?, 'active', ?, ?)",
        (uid, name, purpose, actor, ts),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_committee_created",
        resource_type="governance_committee", resource_id=uid, region_code=region_code,
        detail={"committee_uid": uid, "status": "active"},
    )
    return {
        "committee_uid": uid, "name": name, "purpose": purpose, "status": "active",
        "created_by": actor, "created_at": ts, "phi_free": True, "notice": NOTICE,
    }


def create_charter(
    conn: sqlite3.Connection, *, committee_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    committee = _get_committee_row(conn, committee_uid)
    if committee["status"] != "active":
        raise GovernanceError("Committee is archived.", code="committee_archived", status=409)
    charter_text = _clean(payload.get("charter_text"), 8000)
    if len(charter_text) < 20:
        raise GovernanceError("charter_text must state the committee charter (at least 20 characters).")
    _phi_guard(conn, charter_text)
    raw_quorum = payload.get("quorum_members", 3)
    if isinstance(raw_quorum, bool):
        raise GovernanceError("quorum_members must be an integer >= 2.")
    try:
        quorum = int(raw_quorum)
    except (TypeError, ValueError):
        raise GovernanceError("quorum_members must be an integer >= 2.") from None
    if quorum < 2 or quorum > 100:
        raise GovernanceError("quorum_members must be between 2 and 100.")
    independent_required = 0 if payload.get("independent_member_required") is False else 1
    next_v = int(conn.execute(
        "SELECT COALESCE(MAX(version), 0) + 1 AS v FROM governance_charters WHERE committee_uid = ?",
        (committee_uid,),
    ).fetchone()["v"])
    uid = _uid("cht")
    conn.execute(
        """INSERT INTO governance_charters
           (charter_uid, committee_uid, version, charter_text, quorum_members, independent_member_required,
            status, attestation, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, 'draft', 0, ?, ?)""",
        (uid, committee_uid, next_v, charter_text, quorum, independent_required, actor, now_iso()),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_charter_drafted",
        resource_type="governance_charter", resource_id=uid, region_code=region_code,
        detail={"charter_uid": uid, "committee_uid": committee_uid, "version": next_v, "quorum_members": quorum},
    )
    row = conn.execute("SELECT * FROM governance_charters WHERE charter_uid = ?", (uid,)).fetchone()
    return _public_charter(row)


def ratify_charter(
    conn: sqlite3.Connection, *, charter_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_admin_role(role)
    row = conn.execute("SELECT * FROM governance_charters WHERE charter_uid = ?", (charter_uid,)).fetchone()
    if not row:
        raise GovernanceError("Charter not found.", code="not_found", status=404)
    if row["status"] != "draft":
        raise GovernanceError("Only a draft charter version can be ratified.", code="charter_not_draft", status=409)
    _require_ack(payload, "attestation")
    basis = _clean(payload.get("ratification_basis"), 1500)
    if not basis:
        raise GovernanceError("ratification_basis is required.")
    _phi_guard(conn, basis)
    ts = now_iso()
    conn.execute(
        "UPDATE governance_charters SET status = 'superseded' WHERE committee_uid = ? AND status = 'ratified'",
        (row["committee_uid"],),
    )
    conn.execute(
        """UPDATE governance_charters
           SET status = 'ratified', ratified_by = ?, ratified_at = ?, ratification_basis = ?, attestation = 1
           WHERE charter_uid = ?""",
        (actor, ts, basis, charter_uid),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_charter_ratified",
        resource_type="governance_charter", resource_id=charter_uid, region_code=region_code,
        detail={
            "charter_uid": charter_uid, "committee_uid": row["committee_uid"],
            "version": int(row["version"]), "quorum_members": int(row["quorum_members"]),
            "basis_sha256": _audit_digest(basis), "status": "ratified",
        },
    )
    return _public_charter(conn.execute("SELECT * FROM governance_charters WHERE charter_uid = ?", (charter_uid,)).fetchone())


def add_member(
    conn: sqlite3.Connection, *, committee_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    committee = _get_committee_row(conn, committee_uid)
    if committee["status"] != "active":
        raise GovernanceError("Committee is archived.", code="committee_archived", status=409)
    username = _clean(payload.get("username"), 120)
    if not username:
        raise GovernanceError("username is required.")
    if username == actor:
        raise GovernanceError(
            "A member cannot appoint themselves; a different human must record the appointment.",
            code="self_appointment_not_allowed", status=403,
        )
    _active_user(conn, username)
    member_role = _clean(payload.get("member_role") or "member", 40)
    if member_role not in MEMBER_ROLES:
        raise GovernanceError(f"member_role must be one of {sorted(MEMBER_ROLES)}.")
    qualification = _clean(payload.get("qualification"), 200)
    if not qualification:
        raise GovernanceError("qualification is required.")
    _phi_guard(conn, qualification)
    is_independent = 1 if _ack(payload.get("is_independent")) else 0
    independence_attested = 0
    if is_independent:
        _require_ack(payload, "independence_attestation")
        independence_attested = 1
    _require_ack(payload, "attestation")
    if _active_membership(conn, committee_uid, username):
        raise GovernanceError(
            "User already has an active membership on this committee.",
            code="already_active_member", status=409,
        )
    uid = _uid("mem")
    conn.execute(
        """INSERT INTO governance_members
           (member_uid, committee_uid, username, member_role, qualification, is_independent,
            independence_attested, term_start, term_end, status, appointed_by, attestation, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, 1, ?)""",
        (
            uid, committee_uid, username, member_role, qualification, is_independent,
            independence_attested, _clean(payload.get("term_start"), 40) or now_iso()[:10],
            _clean(payload.get("term_end"), 40), actor, now_iso(),
        ),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_member_appointed",
        resource_type="governance_member", resource_id=uid, region_code=region_code,
        detail={
            "member_uid": uid, "committee_uid": committee_uid, "member_role": member_role,
            "is_independent": bool(is_independent), "status": "active",
        },
    )
    return _public_member(conn.execute("SELECT * FROM governance_members WHERE member_uid = ?", (uid,)).fetchone())


def end_member(
    conn: sqlite3.Connection, *, member_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    row = conn.execute("SELECT * FROM governance_members WHERE member_uid = ?", (member_uid,)).fetchone()
    if not row:
        raise GovernanceError("Member record not found.", code="not_found", status=404)
    if row["status"] != "active":
        raise GovernanceError("Membership is not active.", code="membership_not_active", status=409)
    _require_ack(payload, "attestation")
    reason = _clean(payload.get("reason"), 1000)
    if not reason:
        raise GovernanceError("reason is required to end a membership.")
    _phi_guard(conn, reason)
    ts = now_iso()
    conn.execute(
        "UPDATE governance_members SET status = 'ended', ended_at = ? WHERE member_uid = ?",
        (ts, member_uid),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_member_ended",
        resource_type="governance_member", resource_id=member_uid, region_code=region_code,
        detail={
            "member_uid": member_uid, "committee_uid": row["committee_uid"], "status": "ended",
            "reason_sha256": _audit_digest(reason),
        },
    )
    return _public_member(conn.execute("SELECT * FROM governance_members WHERE member_uid = ?", (member_uid,)).fetchone())


# ---------------------------------------------------------------------------
# G-01: meetings, minutes, agenda items
# ---------------------------------------------------------------------------

def create_meeting(
    conn: sqlite3.Connection, *, committee_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    _get_committee_row(conn, committee_uid)
    title = _clean(payload.get("title"), 250)
    if not title:
        raise GovernanceError("title is required.")
    _phi_guard(conn, title)
    uid = _uid("mtg")
    conn.execute(
        """INSERT INTO governance_meetings
           (meeting_uid, committee_uid, title, scheduled_at, status, minutes_status, created_by, created_at)
           VALUES (?, ?, ?, ?, 'scheduled', 'not_recorded', ?, ?)""",
        (uid, committee_uid, title, _clean(payload.get("scheduled_at"), 40) or now_iso(), actor, now_iso()),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_meeting_scheduled",
        resource_type="governance_meeting", resource_id=uid, region_code=region_code,
        detail={"meeting_uid": uid, "committee_uid": committee_uid, "status": "scheduled"},
    )
    return _public_meeting(conn.execute("SELECT * FROM governance_meetings WHERE meeting_uid = ?", (uid,)).fetchone())


def transition_meeting(
    conn: sqlite3.Connection, *, meeting_uid: str, action_kind: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    row = _get_meeting_row(conn, meeting_uid)
    ts = now_iso()
    if action_kind == "open":
        if row["status"] not in {"scheduled", "closed"}:
            raise GovernanceError("Only scheduled or closed meetings can be opened.", code="invalid_meeting_state", status=409)
        was_closed = row["status"] == "closed"
        conn.execute(
            "UPDATE governance_meetings SET status = 'open', opened_by = ?, opened_at = ? WHERE meeting_uid = ?",
            (actor, ts, meeting_uid),
        )
        audit_action = "governance_meeting_reopened" if was_closed else "governance_meeting_opened"
        new_status = "open"
    elif action_kind == "close":
        if row["status"] != "open":
            raise GovernanceError("Only an open meeting can be closed.", code="invalid_meeting_state", status=409)
        _require_ack(payload, "attestation")
        conn.execute(
            "UPDATE governance_meetings SET status = 'closed', closed_by = ?, closed_at = ? WHERE meeting_uid = ?",
            (actor, ts, meeting_uid),
        )
        audit_action = "governance_meeting_closed"
        new_status = "closed"
    else:
        raise GovernanceError("Unknown meeting transition.")
    _audit(
        conn, actor=actor, role=role, action=audit_action,
        resource_type="governance_meeting", resource_id=meeting_uid, region_code=region_code,
        detail={"meeting_uid": meeting_uid, "status": new_status},
    )
    return _public_meeting(conn.execute("SELECT * FROM governance_meetings WHERE meeting_uid = ?", (meeting_uid,)).fetchone())


def save_minutes(
    conn: sqlite3.Connection, *, meeting_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    row = _get_meeting_row(conn, meeting_uid)
    if row["status"] not in {"open", "closed"}:
        raise GovernanceError("Minutes can only be recorded for an open or closed meeting.", code="meeting_not_started", status=409)
    if row["minutes_status"] == "approved":
        raise GovernanceError(
            "Approved minutes are immutable; record any correction in a new meeting record.",
            code="minutes_already_approved", status=409,
        )
    text = _clean(payload.get("minutes_text"), 16000)
    if not text:
        raise GovernanceError("minutes_text is required and must record views/dissent heard.")
    _phi_guard(conn, text)
    if _ack(payload.get("approve")):
        _require_ack(payload, "attestation")
        conn.execute(
            """UPDATE governance_meetings
               SET minutes_text = ?, minutes_status = 'approved', minutes_approved_by = ?,
                   minutes_approved_at = ?, minutes_attestation = 1
               WHERE meeting_uid = ?""",
            (text, actor, now_iso(), meeting_uid),
        )
        new_status = "approved"
    else:
        conn.execute(
            "UPDATE governance_meetings SET minutes_text = ?, minutes_status = 'draft' WHERE meeting_uid = ?",
            (text, meeting_uid),
        )
        new_status = "draft"
    _audit(
        conn, actor=actor, role=role,
        action="governance_minutes_approved" if new_status == "approved" else "governance_minutes_drafted",
        resource_type="governance_meeting", resource_id=meeting_uid, region_code=region_code,
        detail={
            "meeting_uid": meeting_uid, "minutes_status": new_status, "minutes_sha256": _audit_digest(text),
        },
    )
    return _public_meeting(conn.execute("SELECT * FROM governance_meetings WHERE meeting_uid = ?", (meeting_uid,)).fetchone())


def create_intended_use_revision(
    conn: sqlite3.Connection, *, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    function_id = _clean(payload.get("function_id"), 64)
    if not _FUNCTION_ID_RE.match(function_id):
        raise GovernanceError("function_id must be a lowercase snake_case identifier (3-64 chars).")
    name = _clean(payload.get("name"), 200)
    intended_use = _clean(payload.get("intended_use"), 1500)
    not_intended_for = _clean(payload.get("not_intended_for"), 1500)
    human_oversight = _clean(payload.get("human_oversight"), 1500)
    if not (name and intended_use and not_intended_for and human_oversight):
        raise GovernanceError("name, intended_use, not_intended_for and human_oversight are all required.")
    _phi_guard(conn, name, intended_use, not_intended_for, human_oversight)
    version_label = _clean(payload.get("version_label"), 80) or f"{now_iso()[:10]}.local.{uuid.uuid4().hex[:6]}"
    supersedes = _clean(payload.get("supersedes_version"), 80) or INTENDED_USE_VERSION
    uid = _uid("iur")
    conn.execute(
        """INSERT INTO intended_use_revisions
           (revision_uid, function_id, version_label, name, intended_use, not_intended_for,
            human_oversight, supersedes_version, status, attestation, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft', 0, ?, ?)""",
        (uid, function_id, version_label, name, intended_use, not_intended_for, human_oversight, supersedes, actor, now_iso()),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_intended_use_revision_drafted",
        resource_type="intended_use_revision", resource_id=uid, region_code=region_code,
        detail={"revision_uid": uid, "function_id": function_id, "version_label": version_label, "status": "draft"},
    )
    return _public_iu_revision(conn.execute("SELECT * FROM intended_use_revisions WHERE revision_uid = ?", (uid,)).fetchone())


def create_agenda_item(
    conn: sqlite3.Connection, *, committee_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    _get_committee_row(conn, committee_uid)
    meeting_uid = _clean(payload.get("meeting_uid"), 80)
    meeting = _get_meeting_row(conn, meeting_uid)
    if meeting["committee_uid"] != committee_uid:
        raise GovernanceError("Meeting belongs to a different committee.", code="meeting_committee_mismatch")
    if meeting["status"] not in {"scheduled", "open"}:
        raise GovernanceError("Agenda items cannot be added to a closed meeting.", code="meeting_closed", status=409)
    title = _clean(payload.get("title"), 250)
    summary = _clean(payload.get("summary"), 2000)
    if not title:
        raise GovernanceError("title is required.")
    _phi_guard(conn, title, summary)
    proposal_uid = _clean(payload.get("proposal_uid"), 80)
    iu_revision_uid = _clean(payload.get("intended_use_revision_uid"), 80)
    topic_kind = _clean(payload.get("topic_kind"), 40)
    if not topic_kind:
        if proposal_uid:
            topic_kind = "proposal_review"
        elif iu_revision_uid:
            topic_kind = "intended_use"
        else:
            topic_kind = "other"
    if topic_kind not in TOPIC_KINDS:
        raise GovernanceError(f"topic_kind must be one of {sorted(TOPIC_KINDS)}.")
    if proposal_uid:
        # Deliberately read only non-PHI proposal metadata keys; never select `code` or evidence.
        prop = conn.execute(
            "SELECT proposal_uid FROM agent_proposals WHERE proposal_uid = ?", (proposal_uid,)
        ).fetchone()
        if not prop:
            raise GovernanceError("Linked proposal_uid not found.", code="proposal_not_found", status=404)
    if iu_revision_uid:
        rev = conn.execute(
            "SELECT status FROM intended_use_revisions WHERE revision_uid = ?", (iu_revision_uid,)
        ).fetchone()
        if not rev:
            raise GovernanceError("intended_use_revision_uid not found.", code="iu_revision_not_found", status=404)
        if rev["status"] != "draft":
            raise GovernanceError("Only a draft intended-use revision can be placed on an agenda.", code="iu_revision_not_draft", status=409)
    item_number = int(conn.execute(
        "SELECT COALESCE(MAX(item_number), 0) + 1 AS n FROM governance_agenda_items WHERE meeting_uid = ?",
        (meeting_uid,),
    ).fetchone()["n"])
    uid = _uid("agi")
    conn.execute(
        """INSERT INTO governance_agenda_items
           (agenda_item_uid, committee_uid, meeting_uid, item_number, title, topic_kind,
            proposal_uid, intended_use_revision_uid, summary, status, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)""",
        (uid, committee_uid, meeting_uid, item_number, title, topic_kind, proposal_uid, iu_revision_uid, summary, actor, now_iso()),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_agenda_item_added",
        resource_type="governance_agenda_item", resource_id=uid, region_code=region_code,
        detail={"agenda_item_uid": uid, "committee_uid": committee_uid, "topic_kind": topic_kind, "item_number": item_number},
    )
    return _public_agenda_item(conn.execute("SELECT * FROM governance_agenda_items WHERE agenda_item_uid = ?", (uid,)).fetchone())


# ---------------------------------------------------------------------------
# G-05: COI / engagement links to specific agenda items and human recusal records
# ---------------------------------------------------------------------------

def link_coi_to_agenda(
    conn: sqlite3.Connection, *, agenda_item_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    item = _get_agenda_item_row(conn, agenda_item_uid)
    subject = _clean(payload.get("subject_username"), 120)
    if not subject:
        raise GovernanceError("subject_username is required.")
    if not _active_membership(conn, item["committee_uid"], subject):
        raise GovernanceError(
            "subject_username must be an active member of this committee.",
            code="not_committee_member", status=400,
        )
    link_kind = _clean(payload.get("link_kind"), 30)
    disclosure_id = ""
    engagement_id = ""
    if link_kind == "disclosure":
        disclosure_id = _clean(payload.get("disclosure_id"), 80)
        row = conn.execute(
            "SELECT disclosure_id, username FROM conflict_disclosures WHERE disclosure_id = ?",
            (disclosure_id,),
        ).fetchone()
        if not row:
            raise GovernanceError("Conflict disclosure not found.", code="disclosure_not_found", status=404)
        if row["username"] != subject:
            raise GovernanceError(
                "Disclosure belongs to a different user than subject_username.",
                code="disclosure_subject_mismatch",
            )
    elif link_kind == "engagement":
        engagement_id = _clean(payload.get("engagement_id"), 80)
        row = conn.execute(
            "SELECT engagement_id, clinician_username FROM mr_engagements WHERE engagement_id = ?",
            (engagement_id,),
        ).fetchone()
        if not row:
            raise GovernanceError("Engagement not found.", code="engagement_not_found", status=404)
        if row["clinician_username"] != subject:
            raise GovernanceError(
                "Engagement belongs to a different clinician than subject_username.",
                code="engagement_subject_mismatch",
            )
    else:
        raise GovernanceError("link_kind must be 'disclosure' or 'engagement'.")
    rationale = _clean(payload.get("rationale"), 1000)
    _phi_guard(conn, rationale)
    _require_ack(payload, "attestation")
    uid = _uid("coi")
    conn.execute(
        """INSERT INTO governance_agenda_coi_links
           (link_uid, agenda_item_uid, subject_username, link_kind, disclosure_id, engagement_id,
            recusal_status, rationale, attestation, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, 'under_review', ?, 1, ?, ?)""",
        (uid, agenda_item_uid, subject, link_kind, disclosure_id, engagement_id, rationale, actor, now_iso()),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_coi_linked",
        resource_type="governance_agenda_coi_link", resource_id=uid, region_code=region_code,
        detail={
            "link_uid": uid, "agenda_item_uid": agenda_item_uid, "link_kind": link_kind,
            "recusal_status": "under_review",
        },
    )
    return _public_link(conn.execute("SELECT * FROM governance_agenda_coi_links WHERE link_uid = ?", (uid,)).fetchone())


def record_recusal_decision(
    conn: sqlite3.Connection, *, link_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM governance_agenda_coi_links WHERE link_uid = ?", (link_uid,)).fetchone()
    if not row:
        raise GovernanceError("COI link not found.", code="not_found", status=404)
    if actor != row["subject_username"] and role not in {"admin", "coordinator"}:
        raise GovernanceError(
            "Only the linked member (self-recusal) or admin/coordinator may record this recusal decision.",
            code="forbidden", status=403,
        )
    status = _clean(payload.get("recusal_status"), 40)
    if status not in RESOLVED_RECUSAL_STATUSES:
        raise GovernanceError("recusal_status must be 'recused' or 'no_recusal_required'.")
    rationale = _clean(payload.get("rationale"), 1500)
    if not rationale:
        raise GovernanceError("rationale is required for a human recusal decision.")
    _phi_guard(conn, rationale)
    _require_ack(payload, "attestation")
    conn.execute(
        """UPDATE governance_agenda_coi_links
           SET recusal_status = ?, decided_by = ?, decided_at = ?, rationale = ?, attestation = 1
           WHERE link_uid = ?""",
        (status, actor, now_iso(), rationale, link_uid),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_recusal_decision_recorded",
        resource_type="governance_agenda_coi_link", resource_id=link_uid, region_code=region_code,
        detail={
            "link_uid": link_uid, "agenda_item_uid": row["agenda_item_uid"],
            "recusal_status": status, "rationale_sha256": _audit_digest(rationale),
        },
    )
    return _public_link(conn.execute("SELECT * FROM governance_agenda_coi_links WHERE link_uid = ?", (link_uid,)).fetchone())


def agenda_conflict_context(conn: sqlite3.Connection, agenda_item_uid: str) -> dict[str, Any]:
    """Agenda-specific COI review pack for admin/coordinator (PHI-free, no patient codes)."""
    item = _get_agenda_item_row(conn, agenda_item_uid)
    links = conn.execute(
        "SELECT * FROM governance_agenda_coi_links WHERE agenda_item_uid = ? ORDER BY created_at ASC",
        (agenda_item_uid,),
    ).fetchall()
    members = conn.execute(
        "SELECT username FROM governance_members WHERE committee_uid = ? AND status = 'active' ORDER BY username",
        (item["committee_uid"],),
    ).fetchall()
    member_summaries = []
    for m in members:
        ctx = compute_decision_conflict_context(conn, m["username"])
        member_summaries.append({
            "username": m["username"],
            **_safe_conflict_summary(
                ctx, reviewer_recusal_status=_reviewer_recusal_status(conn, agenda_item_uid, m["username"])
            ),
        })
    recused, under_review, total_links = _recusal_state(conn, agenda_item_uid)
    out = {
        "agenda_item_uid": agenda_item_uid,
        "coi_links": [_public_link(l) for l in links],
        "member_conflict_summaries": member_summaries,
        "recused_member_count": len(recused),
        "under_review_link_count": under_review,
        "total_link_count": total_links,
        "phi_free": True,
        "notice": (
            "In-product COI/engagement linkage for agenda review only. Recusal decisions are "
            "recorded by named humans; KHAI makes no automated legal conflict determination."
        ),
    }
    _phi_guard(conn, json.dumps(out, ensure_ascii=False))
    return out


# ---------------------------------------------------------------------------
# G-01: viewpoints / dissent / recorded right-to-refuse
# ---------------------------------------------------------------------------

def _has_open_reconsideration(conn: sqlite3.Connection, agenda_item_uid: str) -> bool:
    row = conn.execute(
        """SELECT r.request_uid FROM governance_reconsideration_requests r
           JOIN governance_decisions d ON d.decision_uid = r.decision_uid
           WHERE d.agenda_item_uid = ? AND d.superseded_by = ''
             AND r.status = 'accepted_for_reconsideration'
           LIMIT 1""",
        (agenda_item_uid,),
    ).fetchone()
    return row is not None


def record_position(
    conn: sqlite3.Connection, *, agenda_item_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    item = _get_agenda_item_row(conn, agenda_item_uid)
    supplied_username = _clean(payload.get("username"), 120)
    if supplied_username and supplied_username != actor:
        raise GovernanceError(
            "A member must record their own position; proxy entry is not allowed.",
            code="cannot_record_for_another_member", status=400,
        )
    membership = _active_membership(conn, item["committee_uid"], actor)
    if not membership:
        raise GovernanceError(
            "Only an active committee member may record a position on this agenda item.",
            code="not_committee_member", status=403,
        )
    recused, _, _ = _recusal_state(conn, agenda_item_uid)
    if actor in recused:
        raise GovernanceError(
            "This member is recorded as recused on this agenda item.",
            code="member_recused", status=403,
        )
    meeting = _get_meeting_row(conn, item["meeting_uid"])
    if meeting["status"] != "open":
        raise GovernanceError("Positions can only be recorded while the meeting is open.", code="meeting_not_open", status=409)
    if item["status"] != "open" and not _has_open_reconsideration(conn, agenda_item_uid):
        raise GovernanceError("Agenda item is already decided.", code="item_already_decided", status=409)
    position = _clean(payload.get("position"), 40)
    if position not in POSITIONS:
        raise GovernanceError(f"position must be one of {sorted(POSITIONS)}.")
    statement = _clean(payload.get("statement"), 2000)
    if not statement:
        raise GovernanceError("statement is required (a viewpoint, dissent reason, or right-to-refuse reason).")
    _phi_guard(conn, statement)
    uid = _uid("pos")
    ts = now_iso()
    conn.execute(
        """INSERT INTO governance_positions (position_uid, agenda_item_uid, username, position, statement, recorded_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (uid, agenda_item_uid, actor, position, statement, ts),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_position_recorded",
        resource_type="governance_position", resource_id=uid, region_code=region_code,
        detail={
            "position_uid": uid, "agenda_item_uid": agenda_item_uid, "position": position,
            "statement_sha256": _audit_digest(statement),
        },
    )
    out = _public_position(conn.execute("SELECT * FROM governance_positions WHERE position_uid = ?", (uid,)).fetchone())
    out["right_to_refuse_recorded"] = position == "right_to_refuse"
    out["notice"] = (
        "Recorded right-to-refuse is preserved and counted separately from support; "
        "it is never treated as approval." if position == "right_to_refuse" else
        "Human viewpoint recorded for committee deliberation only."
    )
    return out


# ---------------------------------------------------------------------------
# G-01: decision register, quorum, reconsideration (immutable history)
# ---------------------------------------------------------------------------

def _active_decision_for_item(conn: sqlite3.Connection, agenda_item_uid: str):
    return conn.execute(
        """SELECT * FROM governance_decisions
           WHERE agenda_item_uid = ? AND superseded_by = ''
           ORDER BY rowid DESC LIMIT 1""",
        (agenda_item_uid,),
    ).fetchone()


def record_decision(
    conn: sqlite3.Connection, *, agenda_item_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    item = _get_agenda_item_row(conn, agenda_item_uid)
    membership = _active_membership(conn, item["committee_uid"], actor)
    if not membership or membership["member_role"] not in DECISION_CHAIR_ROLES:
        raise GovernanceError(
            "Only an active committee chair or co-chair may record a committee decision.",
            code="chair_role_required", status=403,
        )
    supplied_decider = _clean(payload.get("decided_by"), 120)
    if supplied_decider and supplied_decider != actor:
        raise GovernanceError("decided_by must be the authenticated chair recording the decision.")

    committee = _get_committee_row(conn, item["committee_uid"])
    if committee["status"] != "active":
        raise GovernanceError("Committee is archived.", code="committee_archived", status=409)
    charter = _ratified_charter(conn, item["committee_uid"])
    if not charter:
        raise GovernanceError(
            "A human-ratified charter is required before recording committee decisions.",
            code="charter_not_ratified", status=409,
        )
    meeting = _get_meeting_row(conn, item["meeting_uid"])
    if meeting["status"] != "open":
        raise GovernanceError("Decisions can only be recorded in an open meeting.", code="meeting_not_open", status=409)

    decision = _clean(payload.get("decision"), 40)
    if decision not in DECISIONS:
        raise GovernanceError(f"decision must be one of {sorted(DECISIONS)}.")
    rationale = _clean(payload.get("rationale"), 2000)
    basis = _clean(payload.get("basis"), 1500)
    views_summary = _clean(payload.get("views_summary"), 2000)
    minority_views = _clean(payload.get("minority_views"), 2000)
    coi_review_note = _clean(payload.get("coi_review_note"), 1500)
    if not (rationale and basis and views_summary and coi_review_note):
        raise GovernanceError("rationale, basis, views_summary and coi_review_note are all required.")
    _phi_guard(conn, rationale, basis, views_summary, minority_views, coi_review_note)
    _require_ack(payload, "views_heard_confirmed")
    _require_ack(payload, "coi_review_confirmed")
    _require_ack(payload, "attestation")

    recused, under_review, _ = _recusal_state(conn, agenda_item_uid)
    if under_review > 0:
        raise GovernanceError(
            "All linked COI disclosures/engagements must have a human-recorded recusal decision before a committee decision.",
            code="unresolved_coi_review", status=409,
        )

    active_dec = _active_decision_for_item(conn, agenda_item_uid)
    reconsideration_of = _clean(payload.get("reconsideration_of"), 80)
    recon_req_uid = ""
    if active_dec:
        if reconsideration_of != active_dec["decision_uid"]:
            raise GovernanceError(
                "Agenda item already has an active decision; an accepted reconsideration request and reconsideration_of are required.",
                code="decision_already_recorded", status=409,
            )
        req = conn.execute(
            """SELECT * FROM governance_reconsideration_requests
               WHERE decision_uid = ? AND status = 'accepted_for_reconsideration'
               ORDER BY rowid DESC LIMIT 1""",
            (active_dec["decision_uid"],),
        ).fetchone()
        if not req:
            raise GovernanceError(
                "No accepted, unconsumed reconsideration request exists for this decision.",
                code="reconsideration_not_accepted", status=409,
            )
        recon_req_uid = req["request_uid"]
    elif reconsideration_of:
        raise GovernanceError("reconsideration_of does not match an active decision on this item.")

    # Latest position per active, non-recused member (append-only history preserved).
    pos_rows = conn.execute(
        """SELECT p.* FROM governance_positions p
           WHERE p.agenda_item_uid = ?
           ORDER BY p.rowid ASC""",
        (agenda_item_uid,),
    ).fetchall()
    latest_by_user: dict[str, sqlite3.Row] = {}
    for p in pos_rows:
        latest_by_user[p["username"]] = p

    voters: dict[str, sqlite3.Row] = {}
    independent_present = False
    for username, p in latest_by_user.items():
        if username in recused:
            continue
        m = _active_membership(conn, item["committee_uid"], username)
        if not m:
            continue
        voters[username] = p
        if m["is_independent"] and m["independence_attested"]:
            independent_present = True

    quorum_present = len(voters)
    if quorum_present < int(charter["quorum_members"]):
        raise GovernanceError(
            f"Quorum not met: {quorum_present} non-recused members with recorded positions, requires {int(charter['quorum_members'])}.",
            code="quorum_not_met", status=409,
        )
    if charter["independent_member_required"] and not independent_present:
        raise GovernanceError(
            "Charter requires an active independent member with a recorded position on this item.",
            code="independent_member_absent", status=409,
        )

    support_count = sum(1 for p in voters.values() if p["position"] == "support")
    oppose_count = sum(1 for p in voters.values() if p["position"] == "oppose")
    abstain_count = sum(1 for p in voters.values() if p["position"] == "abstain")
    refusal_count = sum(1 for p in voters.values() if p["position"] == "right_to_refuse")
    if (oppose_count + refusal_count) > 0 and not minority_views:
        raise GovernanceError(
            "minority_views is required whenever opposition or a right-to-refuse is recorded.",
            code="dissent_summary_required", status=400,
        )

    uid = _uid("dec")
    ts = now_iso()
    conn.execute(
        """INSERT INTO governance_decisions
           (decision_uid, agenda_item_uid, committee_uid, charter_uid, charter_version, decision,
            rationale, basis, views_summary, minority_views, decided_by, recorded_by, decided_at,
            quorum_present, positions_considered, support_count, oppose_count, abstain_count, refusal_count,
            coi_review_confirmed, coi_review_note, reconsideration_of, reconsideration_request_uid,
            superseded_by, clinical_action_executed, attestation, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, '', 0, 1, ?)""",
        (
            uid, agenda_item_uid, item["committee_uid"], charter["charter_uid"], int(charter["version"]),
            decision, rationale, basis, views_summary, minority_views, actor, actor, ts,
            quorum_present, len(pos_rows), support_count, oppose_count, abstain_count, refusal_count,
            coi_review_note, reconsideration_of, recon_req_uid, ts,
        ),
    )
    if active_dec:
        # Preserve original text/rationale/basis/votes immutably; set supersession pointer only.
        conn.execute(
            "UPDATE governance_decisions SET superseded_by = ? WHERE decision_uid = ? AND superseded_by = ''",
            (uid, active_dec["decision_uid"]),
        )
        conn.execute(
            "UPDATE governance_reconsideration_requests SET status = 'consumed', consumed_by_decision_uid = ? WHERE request_uid = ?",
            (uid, recon_req_uid),
        )
        _audit(
            conn, actor=actor, role=role, action="governance_decision_superseded",
            resource_type="governance_decision", resource_id=active_dec["decision_uid"], region_code=region_code,
            detail={
                "superseded_decision_uid": active_dec["decision_uid"], "superseded_by": uid,
                "original_decision": active_dec["decision"],
            },
        )

    conn.execute(
        "UPDATE governance_agenda_items SET status = 'decided' WHERE agenda_item_uid = ?",
        (agenda_item_uid,),
    )

    # G-03: intended-use revision transitions only via linked human committee decision.
    if item["intended_use_revision_uid"]:
        rev = conn.execute(
            "SELECT * FROM intended_use_revisions WHERE revision_uid = ?",
            (item["intended_use_revision_uid"],),
        ).fetchone()
        if rev and rev["status"] == "draft":
            if decision == "approved":
                conn.execute(
                    "UPDATE intended_use_revisions SET status = 'superseded' WHERE function_id = ? AND status = 'ratified'",
                    (rev["function_id"],),
                )
                conn.execute(
                    """UPDATE intended_use_revisions
                       SET status = 'ratified', ratified_decision_uid = ?, ratified_by = ?, ratified_at = ?, attestation = 1
                       WHERE revision_uid = ?""",
                    (uid, actor, ts, rev["revision_uid"]),
                )
            elif decision == "rejected":
                conn.execute(
                    "UPDATE intended_use_revisions SET status = 'rejected' WHERE revision_uid = ?",
                    (rev["revision_uid"],),
                )

    _audit(
        conn, actor=actor, role=role, action="governance_decision_recorded",
        resource_type="governance_decision", resource_id=uid, region_code=region_code,
        detail={
            "decision_uid": uid, "agenda_item_uid": agenda_item_uid, "committee_uid": item["committee_uid"],
            "charter_version": int(charter["version"]), "decision": decision,
            "quorum_present": quorum_present, "support_count": support_count, "oppose_count": oppose_count,
            "abstain_count": abstain_count, "right_to_refuse_count": refusal_count,
            "reconsideration_of": reconsideration_of, "rationale_sha256": _audit_digest(rationale),
            "clinical_action_executed": 0,
        },
    )
    return _public_decision(_get_decision_row(conn, uid))


def request_reconsideration(
    conn: sqlite3.Connection, *, decision_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    dec = _get_decision_row(conn, decision_uid)
    if dec["superseded_by"]:
        raise GovernanceError("Decision is already superseded.", code="decision_already_superseded", status=409)
    open_req = conn.execute(
        """SELECT 1 FROM governance_reconsideration_requests
           WHERE decision_uid = ? AND status IN ('pending', 'accepted_for_reconsideration') LIMIT 1""",
        (decision_uid,),
    ).fetchone()
    if open_req:
        raise GovernanceError(
            "An open reconsideration request already exists for this decision.",
            code="reconsideration_already_open", status=409,
        )
    reason = _clean(payload.get("reason"), 2000)
    basis = _clean(payload.get("new_evidence_basis"), 2000)
    if not reason or not basis:
        raise GovernanceError("reason and new_evidence_basis are required.")
    _phi_guard(conn, reason, basis)
    _require_ack(payload, "attestation")
    uid = _uid("rec")
    ts = now_iso()
    conn.execute(
        """INSERT INTO governance_reconsideration_requests
           (request_uid, decision_uid, agenda_item_uid, reason, new_evidence_basis,
            requested_by, requested_at, status, attestation)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 1)""",
        (uid, decision_uid, dec["agenda_item_uid"], reason, basis, actor, ts),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_reconsideration_requested",
        resource_type="governance_reconsideration_request", resource_id=uid, region_code=region_code,
        detail={
            "request_uid": uid, "decision_uid": decision_uid, "status": "pending",
            "reason_sha256": _audit_digest(reason),
        },
    )
    row = conn.execute("SELECT * FROM governance_reconsideration_requests WHERE request_uid = ?", (uid,)).fetchone()
    return _public_recon_request(row)


def review_reconsideration(
    conn: sqlite3.Connection, *, request_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    _require_manager_role(role)
    row = conn.execute("SELECT * FROM governance_reconsideration_requests WHERE request_uid = ?", (request_uid,)).fetchone()
    if not row:
        raise GovernanceError("Reconsideration request not found.", code="not_found", status=404)
    if row["requested_by"] == actor:
        raise GovernanceError(
            "Requester cannot review their own reconsideration request.",
            code="self_review_not_allowed", status=403,
        )
    if row["status"] != "pending":
        raise GovernanceError("Reconsideration request is not pending.", code="reconsideration_already_reviewed", status=409)
    dec = _get_decision_row(conn, row["decision_uid"])
    if dec["superseded_by"]:
        raise GovernanceError("Decision is already superseded.", code="decision_already_superseded", status=409)
    review_decision = _clean(payload.get("review_decision"), 50)
    if review_decision not in RECON_REVIEW_DECISIONS:
        raise GovernanceError(f"review_decision must be one of {sorted(RECON_REVIEW_DECISIONS)}.")
    rationale = _clean(payload.get("review_rationale"), 1500)
    if not rationale:
        raise GovernanceError("review_rationale is required.")
    _phi_guard(conn, rationale)
    _require_ack(payload, "attestation")
    conn.execute(
        """UPDATE governance_reconsideration_requests
           SET status = ?, reviewed_by = ?, reviewed_at = ?, review_decision = ?, review_rationale = ?, attestation = 1
           WHERE request_uid = ?""",
        (review_decision, actor, now_iso(), review_decision, rationale, request_uid),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_reconsideration_reviewed",
        resource_type="governance_reconsideration_request", resource_id=request_uid, region_code=region_code,
        detail={
            "request_uid": request_uid, "decision_uid": row["decision_uid"],
            "review_decision": review_decision, "rationale_sha256": _audit_digest(rationale),
        },
    )
    return _public_recon_request(
        conn.execute("SELECT * FROM governance_reconsideration_requests WHERE request_uid = ?", (request_uid,)).fetchone()
    )


# ---------------------------------------------------------------------------
# G-02: per-decision independent review evidence
# ---------------------------------------------------------------------------

def _excluded_review_authors(conn: sqlite3.Connection, dec, item) -> set[str]:
    """Usernames an independent reviewer must be distinct from (honest derivation)."""
    excluded = {dec["decided_by"], dec["recorded_by"], item["created_by"]} - {""}
    if item["intended_use_revision_uid"]:
        rev = conn.execute(
            "SELECT created_by FROM intended_use_revisions WHERE revision_uid = ?",
            (item["intended_use_revision_uid"],),
        ).fetchone()
        if rev and rev["created_by"]:
            excluded.add(rev["created_by"])
    if item["proposal_uid"]:
        prop = conn.execute(
            "SELECT decided_by FROM agent_proposals WHERE proposal_uid = ?", (item["proposal_uid"],)
        ).fetchone()
        if prop and prop["decided_by"]:
            excluded.add(prop["decided_by"])
    return excluded


def record_independent_review(
    conn: sqlite3.Connection, *, decision_uid: str, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    dec = _get_decision_row(conn, decision_uid)
    reviewer = actor  # Never accept a spoofed reviewer_username from payload.
    supplied = _clean(payload.get("reviewer_username"), 120)
    if supplied and supplied != actor:
        raise GovernanceError("reviewer_username must be the authenticated caller.", code="reviewer_spoofing", status=400)
    membership = _active_membership(conn, dec["committee_uid"], reviewer)
    if not membership or not membership["is_independent"] or not membership["independence_attested"]:
        raise GovernanceError(
            "Reviewer must be an active committee member with human-attested independence.",
            code="not_independent_reviewer", status=403,
        )
    item = _get_agenda_item_row(conn, dec["agenda_item_uid"])
    excluded_authors = _excluded_review_authors(conn, dec, item)
    if reviewer in excluded_authors:
        raise GovernanceError(
            "Independent reviewer must be distinct from the decision-maker, recorder, agenda/intended-use author, and linked proposal decider.",
            code="reviewer_not_independent", status=403,
        )
    recused, _, _ = _recusal_state(conn, dec["agenda_item_uid"])
    if reviewer in recused:
        raise GovernanceError("Reviewer is recused on the linked agenda item.", code="member_recused", status=403)
    if _reviewer_recusal_status(conn, dec["agenda_item_uid"], reviewer) == "under_review":
        raise GovernanceError(
            "Reviewer's own COI link on this agenda item is still under review.",
            code="reviewer_coi_under_review", status=409,
        )

    outcome = _clean(payload.get("review_outcome"), 50)
    if outcome not in REVIEW_OUTCOMES:
        raise GovernanceError(f"review_outcome must be one of {sorted(REVIEW_OUTCOMES)}.")
    qualification = _clean(payload.get("reviewer_qualification"), 200) or membership["qualification"]
    review_date = _clean(payload.get("review_date"), 40) or now_iso()
    cited_basis = _clean(payload.get("cited_basis"), 1500)
    review_rationale = _clean(payload.get("review_rationale"), 2000)
    override_rationale = _clean(payload.get("override_rationale"), 2000)
    if not (qualification and cited_basis and review_rationale):
        raise GovernanceError("reviewer_qualification, cited_basis and review_rationale are required.")
    if outcome != "concurs" and not override_rationale:
        raise GovernanceError(
            "override_rationale (or non-concurrence/abstention reason) is required unless outcome is 'concurs'.",
            code="override_rationale_required",
        )
    _phi_guard(conn, qualification, review_date, cited_basis, review_rationale, override_rationale)
    _require_ack(payload, "attestation")

    ctx = compute_decision_conflict_context(conn, reviewer)
    ctx_sha = hashlib.sha256(json.dumps(ctx, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    safe_summary = _safe_conflict_summary(
        ctx, reviewer_recusal_status=_reviewer_recusal_status(conn, dec["agenda_item_uid"], reviewer)
    )
    _phi_guard(conn, json.dumps(safe_summary, ensure_ascii=False))
    user_role_row = conn.execute("SELECT role FROM users WHERE username = ?", (reviewer,)).fetchone()
    reviewer_account_role = str(user_role_row["role"]) if user_role_row else ""
    uid = _uid("irev")
    conn.execute(
        """INSERT INTO governance_independent_reviews
           (review_uid, decision_uid, committee_uid, reviewer_username, reviewer_account_role, member_role,
            reviewer_qualification, review_date, cited_basis, review_rationale, review_outcome, override_rationale,
            reviewer_conflict_review_required, conflict_summary_json, conflict_context_sha256, attestation, recorded_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
        (
            uid, decision_uid, dec["committee_uid"], reviewer, reviewer_account_role, membership["member_role"],
            qualification, review_date, cited_basis, review_rationale, outcome, override_rationale,
            1 if ctx["conflict_review_required"] else 0, json.dumps(safe_summary, ensure_ascii=False),
            ctx_sha, now_iso(),
        ),
    )
    _audit(
        conn, actor=actor, role=role, action="governance_independent_review_recorded",
        resource_type="governance_independent_review", resource_id=uid, region_code=region_code,
        detail={
            "review_uid": uid, "decision_uid": decision_uid, "review_outcome": outcome,
            "rationale_sha256": _audit_digest(review_rationale),
        },
    )
    return _public_review(conn.execute("SELECT * FROM governance_independent_reviews WHERE review_uid = ?", (uid,)).fetchone())


# ---------------------------------------------------------------------------
# Read views, PHI-free summary and per-decision evidence export
# ---------------------------------------------------------------------------

def committee_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    def scalar(sql: str, params: tuple = ()) -> int:
        return int(conn.execute(sql, params).fetchone()[0] or 0)

    ratified_committees = scalar(
        "SELECT COUNT(DISTINCT committee_uid) FROM governance_charters WHERE status = 'ratified'"
    )
    committees_total = scalar("SELECT COUNT(*) FROM governance_committees WHERE status = 'active'")
    independent_committees = scalar(
        """SELECT COUNT(DISTINCT committee_uid) FROM governance_members
           WHERE status = 'active' AND is_independent = 1 AND independence_attested = 1"""
    )
    return {
        "version": COMMITTEE_VERSION,
        "generated_at": now_iso(),
        "committees": committees_total,
        "committees_with_ratified_charter": ratified_committees,
        "ratified_charters": scalar("SELECT COUNT(*) FROM governance_charters WHERE status = 'ratified'"),
        "active_members": scalar("SELECT COUNT(*) FROM governance_members WHERE status = 'active'"),
        "committees_with_attested_independent_member": independent_committees,
        "meetings_total": scalar("SELECT COUNT(*) FROM governance_meetings"),
        "meetings_open": scalar("SELECT COUNT(*) FROM governance_meetings WHERE status = 'open'"),
        "minutes_approved": scalar("SELECT COUNT(*) FROM governance_meetings WHERE minutes_status = 'approved'"),
        "agenda_items_total": scalar("SELECT COUNT(*) FROM governance_agenda_items"),
        "positions_recorded": scalar("SELECT COUNT(*) FROM governance_positions"),
        "right_to_refuse_recorded": scalar("SELECT COUNT(*) FROM governance_positions WHERE position = 'right_to_refuse'"),
        "decisions_total": scalar("SELECT COUNT(*) FROM governance_decisions"),
        "active_decisions": scalar("SELECT COUNT(*) FROM governance_decisions WHERE superseded_by = ''"),
        "superseded_decisions": scalar("SELECT COUNT(*) FROM governance_decisions WHERE superseded_by != ''"),
        "independent_reviews_total": scalar("SELECT COUNT(*) FROM governance_independent_reviews"),
        "decisions_with_independent_review": scalar(
            "SELECT COUNT(DISTINCT decision_uid) FROM governance_independent_reviews"
        ),
        "non_concurrence_reviews": scalar(
            "SELECT COUNT(*) FROM governance_independent_reviews WHERE review_outcome != 'concurs'"
        ),
        "coi_links_total": scalar("SELECT COUNT(*) FROM governance_agenda_coi_links"),
        "coi_links_under_review": scalar(
            "SELECT COUNT(*) FROM governance_agenda_coi_links WHERE recusal_status = 'under_review'"
        ),
        "recusal_records": scalar(
            "SELECT COUNT(*) FROM governance_agenda_coi_links WHERE recusal_status = 'recused'"
        ),
        "reconsideration_requests_total": scalar("SELECT COUNT(*) FROM governance_reconsideration_requests"),
        "reconsideration_pending": scalar(
            "SELECT COUNT(*) FROM governance_reconsideration_requests WHERE status = 'pending'"
        ),
        "intended_use_revisions_draft": scalar("SELECT COUNT(*) FROM intended_use_revisions WHERE status = 'draft'"),
        "intended_use_revisions_ratified": scalar("SELECT COUNT(*) FROM intended_use_revisions WHERE status = 'ratified'"),
        "local_committee_workflow_present": committees_total > 0 and ratified_committees > 0,
        "hospital_constituted_committee_verified": False,
        "independent_committee_accreditation": False,
        "regulatory_clearance": False,
        "clinical_actions_executed": 0,
        "constitution_status": (
            "not_constituted" if committees_total == 0
            else ("local_charter_ratified_records_only" if ratified_committees > 0 else "draft_charter_only")
        ),
        "phi_free": True,
        "notice": NOTICE,
    }


def list_committees(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute("SELECT * FROM governance_committees ORDER BY created_at DESC, committee_uid").fetchall()
    items = []
    for r in rows:
        items.append({
            "committee_uid": r["committee_uid"],
            "name": r["name"],
            "purpose": r["purpose"],
            "status": r["status"],
            "created_by": r["created_by"],
            "created_at": r["created_at"],
            "ratified_charter_version": (
                int(_ratified_charter(conn, r["committee_uid"])["version"])
                if _ratified_charter(conn, r["committee_uid"]) else None
            ),
            "active_members": int(conn.execute(
                "SELECT COUNT(*) FROM governance_members WHERE committee_uid = ? AND status = 'active'",
                (r["committee_uid"],),
            ).fetchone()[0]),
        })
    return {"committees": items, "phi_free": True, "notice": NOTICE}


def get_committee_detail(conn: sqlite3.Connection, committee_uid: str) -> dict[str, Any]:
    c = _get_committee_row(conn, committee_uid)
    charters = conn.execute(
        "SELECT * FROM governance_charters WHERE committee_uid = ? ORDER BY version DESC", (committee_uid,)
    ).fetchall()
    members = conn.execute(
        "SELECT * FROM governance_members WHERE committee_uid = ? ORDER BY status, member_role, username", (committee_uid,)
    ).fetchall()
    meetings = conn.execute(
        "SELECT * FROM governance_meetings WHERE committee_uid = ? ORDER BY created_at DESC", (committee_uid,)
    ).fetchall()
    agenda = conn.execute(
        "SELECT * FROM governance_agenda_items WHERE committee_uid = ? ORDER BY created_at DESC", (committee_uid,)
    ).fetchall()
    return {
        "committee": {
            "committee_uid": c["committee_uid"], "name": c["name"], "purpose": c["purpose"],
            "status": c["status"], "created_by": c["created_by"], "created_at": c["created_at"],
        },
        "charters": [_public_charter(ch) for ch in charters],
        "members": [_public_member(m) for m in members],
        "meetings": [_public_meeting(m) for m in meetings],
        "agenda_items": [_public_agenda_item(a) for a in agenda],
        "phi_free": True,
        "notice": NOTICE,
    }


def get_agenda_item_detail(conn: sqlite3.Connection, agenda_item_uid: str) -> dict[str, Any]:
    item = _get_agenda_item_row(conn, agenda_item_uid)
    positions = conn.execute(
        "SELECT * FROM governance_positions WHERE agenda_item_uid = ? ORDER BY rowid ASC", (agenda_item_uid,)
    ).fetchall()
    links = conn.execute(
        "SELECT * FROM governance_agenda_coi_links WHERE agenda_item_uid = ? ORDER BY created_at ASC", (agenda_item_uid,)
    ).fetchall()
    decisions = conn.execute(
        "SELECT * FROM governance_decisions WHERE agenda_item_uid = ? ORDER BY rowid ASC", (agenda_item_uid,)
    ).fetchall()
    reviews = conn.execute(
        """SELECT r.* FROM governance_independent_reviews r
           JOIN governance_decisions d ON d.decision_uid = r.decision_uid
           WHERE d.agenda_item_uid = ? ORDER BY r.rowid ASC""",
        (agenda_item_uid,),
    ).fetchall()
    return {
        "agenda_item": _public_agenda_item(item),
        "positions": [_public_position(p) for p in positions],
        "coi_links": [_public_link(l) for l in links],
        "decisions": [_public_decision(d) for d in decisions],
        "independent_reviews": [_public_review(r) for r in reviews],
        "phi_free": True,
        "notice": NOTICE,
    }


def get_decision_evidence(conn: sqlite3.Connection, decision_uid: str) -> dict[str, Any]:
    dec = _get_decision_row(conn, decision_uid)
    item = _get_agenda_item_row(conn, dec["agenda_item_uid"])
    reviews = conn.execute(
        "SELECT * FROM governance_independent_reviews WHERE decision_uid = ? ORDER BY rowid ASC", (decision_uid,)
    ).fetchall()
    positions = conn.execute(
        "SELECT username, position, statement, recorded_at FROM governance_positions WHERE agenda_item_uid = ? ORDER BY rowid ASC",
        (dec["agenda_item_uid"],),
    ).fetchall()
    links = conn.execute(
        "SELECT subject_username, recusal_status FROM governance_agenda_coi_links WHERE agenda_item_uid = ?",
        (dec["agenda_item_uid"],),
    ).fetchall()
    recon = conn.execute(
        "SELECT * FROM governance_reconsideration_requests WHERE decision_uid = ? ORDER BY rowid ASC", (decision_uid,)
    ).fetchall()
    public_reviews = [_public_review(r) for r in reviews]
    excluded_authors = _excluded_review_authors(conn, dec, item)
    independent_review_ok = bool(public_reviews) and all(
        rv["attestation"]
        and rv["reviewer_username"] not in excluded_authors
        and not _contains_patient_identifier(json.dumps(rv, ensure_ascii=False), _local_patient_codes(conn))
        for rv in public_reviews
    )
    dissent_and_refusals = [
        {"username": p["username"], "position": p["position"], "statement": p["statement"], "recorded_at": p["recorded_at"]}
        for p in positions if p["position"] in {"oppose", "right_to_refuse"}
    ]
    out = {
        "version": "governance-decision-evidence-v1",
        "generated_at": now_iso(),
        "decision": _public_decision(dec),
        "agenda_item": {
            "agenda_item_uid": item["agenda_item_uid"],
            "committee_uid": item["committee_uid"],
            "item_number": int(item["item_number"]),
            "title": item["title"],
            "topic_kind": item["topic_kind"],
            "proposal_uid": item["proposal_uid"],
            "intended_use_revision_uid": item["intended_use_revision_uid"],
        },
        "positions": [
            {"username": p["username"], "position": p["position"], "statement": p["statement"], "recorded_at": p["recorded_at"]}
            for p in positions
        ],
        "dissent_and_refusal_positions": dissent_and_refusals,
        "coi_and_recusal_summary": {
            "coi_review_confirmed": bool(dec["coi_review_confirmed"]),
            "linked_coi_count": len(links),
            "recused_subject_usernames": sorted({l["subject_username"] for l in links if l["recusal_status"] == "recused"}),
            "no_recusal_required_count": sum(1 for l in links if l["recusal_status"] == "no_recusal_required"),
        },
        "independent_reviews": public_reviews,
        "independent_review": independent_review_ok,
        "independent_review_recorded": independent_review_ok,
        "independent_review_derivation": (
            "Derived true only when at least one attested independent review exists and every reviewer "
            "differs from decision-maker, recorder, agenda/intended-use author, and linked proposal decider."
        ),
        "reconsideration_requests": [
            {
                "request_uid": r["request_uid"],
                "status": r["status"],
                "requested_at": r["requested_at"],
                "review_decision": r["review_decision"],
                "reviewed_at": r["reviewed_at"],
                "consumed_by_decision_uid": r["consumed_by_decision_uid"],
            }
            for r in recon
        ],
        "phi_free": True,
        "clinical_action_executed": False,
        "notice": NOTICE,
    }
    text = json.dumps(out, ensure_ascii=False)
    if _contains_patient_identifier(text, _local_patient_codes(conn)):
        raise GovernanceError("Export PHI check failed closed.", code="export_phi_guard", status=500)
    return out


def list_decision_evidence(conn: sqlite3.Connection, *, committee_uid: str = "", limit: int = 100) -> dict[str, Any]:
    limit = max(1, min(int(limit or 100), 500))
    if committee_uid:
        rows = conn.execute(
            "SELECT decision_uid FROM governance_decisions WHERE committee_uid = ? ORDER BY rowid DESC LIMIT ?",
            (committee_uid, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT decision_uid FROM governance_decisions ORDER BY rowid DESC LIMIT ?", (limit,)
        ).fetchall()
    decisions = [get_decision_evidence(conn, r["decision_uid"]) for r in rows]
    out = {
        "version": "governance-decision-evidence-v1",
        "generated_at": now_iso(),
        "count": len(decisions),
        "decisions": decisions,
        "phi_free": True,
        "clinical_action_executed": False,
        "notice": NOTICE,
    }
    if _contains_patient_identifier(json.dumps(out, ensure_ascii=False), _local_patient_codes(conn)):
        raise GovernanceError("Export PHI check failed closed.", code="export_phi_guard", status=500)
    return out


def decision_evidence_csv(evidence: dict[str, Any]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([
        "decision_uid", "committee_uid", "agenda_item_uid", "charter_version", "decision",
        "decided_by", "decided_at", "decision_rationale", "decision_basis", "views_summary",
        "minority_views", "dissent_and_refusal_statements", "quorum_present", "support_count", "oppose_count",
        "abstain_count", "right_to_refuse_count", "coi_review_confirmed", "coi_review_note",
        "recused_subjects_count", "reconsideration_of", "superseded_by",
        "independent_review", "independent_review_recorded", "review_uid", "reviewer_username",
        "reviewer_account_role", "member_role", "reviewer_qualification",
        "review_date", "review_cited_basis", "review_rationale", "review_outcome",
        "override_rationale", "reviewer_conflict_review_required", "reviewer_conflict_summary",
        "review_attestation", "clinical_action_executed", "notice",
    ])
    for entry in evidence.get("decisions", []):
        d = entry["decision"]
        item = entry["agenda_item"]
        reviews = entry["independent_reviews"] or [None]
        dissent_txt = " | ".join(
            f"{p['username']} ({p['position']}): {p['statement']}"
            for p in entry.get("dissent_and_refusal_positions", [])
        )
        coi_sum = entry.get("coi_and_recusal_summary", {})
        for r in reviews:
            w.writerow([
                d["decision_uid"], d["committee_uid"], item["agenda_item_uid"], d["charter_version"],
                d["decision"], d["decided_by"], d["decided_at"], d["rationale"], d["basis"],
                d["views_summary"], d["minority_views"], dissent_txt, d["quorum_present"], d["support_count"],
                d["oppose_count"], d["abstain_count"], d["right_to_refuse_count"],
                int(d["coi_review_confirmed"]), d["coi_review_note"],
                len(coi_sum.get("recused_subject_usernames", [])),
                d["reconsideration_of"], d["superseded_by"],
                int(entry["independent_review"]), int(entry["independent_review_recorded"]),
                r["review_uid"] if r else "",
                r["reviewer_username"] if r else "",
                r["reviewer_account_role"] if r else "",
                r["member_role"] if r else "",
                r["reviewer_qualification"] if r else "",
                r["review_date"] if r else "",
                r["cited_basis"] if r else "",
                r["review_rationale"] if r else "",
                r["review_outcome"] if r else "",
                r["override_rationale"] if r else "",
                int(r["reviewer_conflict_review_required"]) if r else "",
                json.dumps(r["conflict_context_summary"], sort_keys=True, ensure_ascii=False) if r else "",
                int(r["attestation"]) if r else "",
                0,
                NOTICE,
            ])
    return buf.getvalue()


def get_intended_use_revisions_view(conn: sqlite3.Connection) -> dict[str, Any]:
    revisions = conn.execute(
        "SELECT * FROM intended_use_revisions ORDER BY created_at DESC, rowid DESC"
    ).fetchall()
    ratified_by_fn = {}
    for r in revisions:
        if r["status"] == "ratified" and r["function_id"] not in ratified_by_fn:
            ratified_by_fn[r["function_id"]] = r
    effective = []
    for base_fn in get_intended_use_register()["functions"]:
        fid = base_fn["function_id"]
        if fid in ratified_by_fn:
            r = ratified_by_fn.pop(fid)
            effective.append({
                **_public_iu_revision(r),
                "origin": "local_committee_ratified_revision",
            })
        else:
            effective.append({**base_fn, "origin": "static_baseline_draft"})
    for r in ratified_by_fn.values():
        effective.append({**_public_iu_revision(r), "origin": "local_committee_ratified_revision"})
    return {
        "base_register": get_intended_use_register(),
        "base_status_unchanged": True,
        "local_ratified_count": sum(1 for r in revisions if r["status"] == "ratified"),
        "draft_count": sum(1 for r in revisions if r["status"] == "draft"),
        "revisions": [_public_iu_revision(r) for r in revisions],
        "effective_local_view": effective,
        "regulatory_clearance": False,
        "phi_free": True,
        "notice": (
            "Static baseline register is unchanged. Locally ratified revisions reflect recorded "
            "human committee decisions only and are not regulatory clearance or certification."
        ),
    }
