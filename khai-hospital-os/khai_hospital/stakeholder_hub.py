"""Stakeholder / Medical Representative hub.

Compliance-first:
- Transparency: conflict-of-interest disclosures and audit logging.
- MR workload is handled as logged portal engagements (education, formulary info, product queries, training).
- Incentives are for compliant behaviors (training, documentation, safety reporting, adherence follow-up) — NOT per-prescription or per-recommendation kickbacks.
- Decision-support/reference only; no autonomous prescribing.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


DEFAULT_PROGRAMS = [
    {"name": "Education session completed", "stakeholder_kind": "medical_representative", "metric": "education_session", "points": 10, "reward_description": "Recognition for documented educational engagement (no product promotion quota).", "compliance_note": "No per-prescription or per-recommendation incentives. Disclosure required."},
    {"name": "Product/formulary query resolved", "stakeholder_kind": "medical_representative", "metric": "query_resolved", "points": 5, "reward_description": "Recognition for timely, documented response to clinician/pharmacy query.", "compliance_note": "No per-prescription or per-recommendation incentives. Disclosure required."},
    {"name": "Clinician training completed", "stakeholder_kind": "clinician", "metric": "training_completed", "points": 10, "reward_description": "CME/training completion recognition.", "compliance_note": "No per-prescription or per-recommendation incentives. Disclosure required."},
    {"name": "Conflict disclosure submitted", "stakeholder_kind": "all", "metric": "disclosure_submitted", "points": 5, "reward_description": "Transparency recognition for timely disclosure.", "compliance_note": "Disclosure is required for relevant relationships."},
    {"name": "Pharmacovigilance/safety report", "stakeholder_kind": "all", "metric": "safety_report", "points": 15, "reward_description": "Recognition for safety/escalation reporting.", "compliance_note": "Patient safety reporting is encouraged; no prescribing incentive."},
    {"name": "Adherence follow-up documented", "stakeholder_kind": "coordinator", "metric": "adherence_followup", "points": 5, "reward_description": "Recognition for documented patient follow-up workflow.", "compliance_note": "No per-prescription or per-recommendation incentives."},
]

# Hard guardrail: only these non-prescribing behaviors may be rewarded.
# Program, metric, stakeholder kind and points are always server-derived.
COMPLIANT_METRICS = frozenset(p["metric"] for p in DEFAULT_PROGRAMS)


def ensure_default_programs(conn, *, created_by: str = "system") -> int:
    now = _utcnow_iso()
    created = 0
    for p in DEFAULT_PROGRAMS:
        row = conn.execute("SELECT 1 FROM incentive_programs WHERE name = ? AND metric = ?", (p["name"], p["metric"])).fetchone()
        if row:
            continue
        conn.execute(
            """INSERT INTO incentive_programs (program_id, name, stakeholder_kind, metric, reward_description, compliance_note, active, created_at, created_by)
               VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (_uid("prg"), p["name"], p["stakeholder_kind"], p["metric"], p["reward_description"], p["compliance_note"], now, created_by),
        )
        created += 1
    if created:
        conn.commit()
    return created


def list_profiles(conn, *, kind: str = "", status: str = "") -> list[dict[str, Any]]:
    where = []
    params: list[Any] = []
    if kind:
        where.append("kind = ?"); params.append(kind)
    if status:
        where.append("status = ?"); params.append(status)
    sql = "SELECT * FROM stakeholder_profiles"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY created_at DESC, name"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def create_profile(conn, *, kind: str, name: str, organization: str = "", contact_email: str = "", territory: str = "", linked_username: str = "", notes: str = "", created_by: str) -> dict[str, Any]:
    now = _utcnow_iso()
    pid = _uid("stkh")
    conn.execute(
        """INSERT INTO stakeholder_profiles (profile_id, kind, name, organization, contact_email, territory, linked_username, status, notes, created_at, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)""",
        (pid, (kind or "other").strip(), name.strip(), organization.strip(), contact_email.strip(), territory.strip(), linked_username.strip(), notes.strip()[:1000], now, created_by),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM stakeholder_profiles WHERE profile_id = ?", (pid,)).fetchone())


def list_engagements(conn, *, status: str = "") -> list[dict[str, Any]]:
    params: list[Any] = []
    sql = "SELECT * FROM mr_engagements"
    if status:
        sql += " WHERE status = ?"; params.append(status)
    sql += " ORDER BY CASE status WHEN 'requested' THEN 0 WHEN 'scheduled' THEN 1 WHEN 'completed' THEN 2 ELSE 3 END, created_at DESC"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def create_engagement(conn, *, mr_profile_id: str = "", company_name: str = "", clinician_username: str = "", requested_by: str, purpose: str, subject: str = "", details: str = "", scheduled_at: str = "") -> dict[str, Any]:
    now = _utcnow_iso()
    eid = _uid("eng")
    conn.execute(
        """INSERT INTO mr_engagements (engagement_id, mr_profile_id, company_name, clinician_username, requested_by, purpose, subject, details, status, scheduled_at, outcome_notes, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'requested', ?, '', ?, ?)""",
        (eid, mr_profile_id.strip(), company_name.strip(), clinician_username.strip(), requested_by, purpose.strip(), subject.strip()[:200], details.strip()[:2000], scheduled_at.strip(), now, now),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM mr_engagements WHERE engagement_id = ?", (eid,)).fetchone())


def update_engagement(conn, *, engagement_id: str, status: str, outcome_notes: str = "", scheduled_at: str | None = None) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM mr_engagements WHERE engagement_id = ?", (engagement_id,)).fetchone()
    if not row:
        raise KeyError("engagement_not_found")
    now = _utcnow_iso()
    sched = row["scheduled_at"] if scheduled_at is None else scheduled_at.strip()
    conn.execute(
        """UPDATE mr_engagements SET status=?, outcome_notes=?, scheduled_at=?, updated_at=? WHERE engagement_id=?""",
        (status.strip(), outcome_notes.strip()[:2000], sched, now, engagement_id),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM mr_engagements WHERE engagement_id = ?", (engagement_id,)).fetchone())


def list_disclosures(conn, *, username: str = "") -> list[dict[str, Any]]:
    params: list[Any] = []
    sql = "SELECT * FROM conflict_disclosures"
    if username:
        sql += " WHERE username = ?"; params.append(username)
    sql += " ORDER BY disclosed_at DESC, created_at DESC"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def create_disclosure(conn, *, username: str, role: str = "", company_name: str = "", relationship_type: str, description: str = "", amount_range: str = "", expires_at: str = "") -> dict[str, Any]:
    now = _utcnow_iso()
    did = _uid("disc")
    conn.execute(
        """INSERT INTO conflict_disclosures (disclosure_id, username, role, company_name, relationship_type, description, amount_range, status, disclosed_at, expires_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)""",
        (did, username.strip(), role.strip(), company_name.strip(), relationship_type.strip(), description.strip()[:2000], amount_range.strip(), now, expires_at.strip(), now),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM conflict_disclosures WHERE disclosure_id = ?", (did,)).fetchone())


def list_incentive_programs(conn) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT * FROM incentive_programs ORDER BY active DESC, name").fetchall()]


def create_incentive_event(conn, *, program_id: str, username: str, note: str = "", evidence_ref: str = "", created_by: str) -> dict[str, Any]:
    """Record a reward for an approved, non-prescribing behavior only.

    Metric, stakeholder kind and points are derived from the stored program;
    callers cannot inject a custom metric (e.g. prescribing volume) or points.
    """
    now = _utcnow_iso()
    eid = _uid("iev")
    program = conn.execute("SELECT * FROM incentive_programs WHERE program_id = ?", (program_id,)).fetchone()
    if not program or not program["active"] or program["metric"] not in COMPLIANT_METRICS:
        raise ValueError("invalid_program")
    defaults = {p["metric"]: p["points"] for p in DEFAULT_PROGRAMS}
    points_final = max(0, int(defaults.get(program["metric"], 0)))
    conn.execute(
        """INSERT INTO incentive_events (event_id, program_id, username, stakeholder_kind, metric, points, note, evidence_ref, created_at, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (eid, program_id, username.strip(), program["stakeholder_kind"], program["metric"], points_final, note.strip()[:1000], evidence_ref.strip()[:200], now, created_by),
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM incentive_events WHERE event_id = ?", (eid,)).fetchone())


def incentive_summary(conn) -> dict[str, Any]:
    totals = conn.execute(
        """SELECT username, stakeholder_kind, SUM(points) AS points, COUNT(*) AS events
           FROM incentive_events GROUP BY username, stakeholder_kind ORDER BY points DESC, events DESC LIMIT 100"""
    ).fetchall()
    recent = conn.execute("SELECT * FROM incentive_events ORDER BY created_at DESC, event_id DESC LIMIT 50").fetchall()
    return {"leaderboard": [dict(r) for r in totals], "recent_events": [dict(r) for r in recent]}
