"""N-05 Shadow mode / observe-only deployment (strictly read-only against clinical data).

Design boundary:
- The clinical SQLite database is opened with ``mode=ro`` + ``PRAGMA query_only=ON``.
- Deterministic analysis runs against live clinical data but writes **only** to a
  separate sandbox queue database (``khai_shadow.db`` by default), with its own
  append-only SHA-256 audit hash chain.
- Proposals in the sandbox queue contain no raw patient identifiers or clinical
  values (only pseudonymous code digests and non-PHI rule/source references).
- ``clinical_actions`` is always zero; the source database SHA-256 is recorded
  before and after every sweep to evidence that nothing was mutated.
- When ``SHADOW_MODE=1``, the app's before-request guard refuses every mutating
  clinical API endpoint, so no HL7/FHIR ingest, ordering, dispensing, booking,
  proposal decision, or task resolution can occur.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

from .db import now_iso
from .early_warning import assess_rows

SHADOW_RULE_VERSION = "shadow-observe-only-v1"
SHADOW_NOTE = (
    "Observe-only shadow deployment: proposals are queued in an isolated sandbox "
    "for human acceptance/override analysis. Zero clinical actions are taken."
)
SHADOW_ALLOWED_POST_PATHS = frozenset({
    "/api/auth/login",
})
SHADOW_ALLOWED_PREFIXES = ("/api/shadow/",)
SHADOW_REVIEW_DECISIONS = frozenset({"accepted", "rejected", "edited"})
GENESIS_HASH = "GENESIS_00000000000000000000000000000000"


class ShadowError(Exception):
    def __init__(self, message: str, *, status: int = 400, code: str = "shadow_error"):
        super().__init__(message)
        self.status = status
        self.code = code


def _clean(value: Any, limit: int = 500) -> str:
    return str(value or "").strip()[:limit]


def _code_digest(code: str) -> str:
    """Pseudonymous, non-reversible queue key (no raw patient code in shadow DB)."""
    return hashlib.sha256(f"khai-shadow-v1|{code}".encode("utf-8")).hexdigest()


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, ensure_ascii=False)


def sha256_source_db(db_path: str) -> str:
    """Hash the main SQLite file and any active WAL/shm sidecars."""
    h = hashlib.sha256()
    base = Path(db_path)
    for path in (base, Path(str(base) + "-wal"), Path(str(base) + "-shm")):
        if not path.exists():
            continue
        h.update(path.name.encode("utf-8"))
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
    return h.hexdigest()


def open_readonly(db_path: str) -> sqlite3.Connection:
    """Open the clinical database strictly read-only (no journal/WAL creation)."""
    resolved = Path(db_path).resolve().as_posix()
    uri = f"file:{urllib.parse.quote(resolved)}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def init_shadow_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS shadow_runs (
            run_uid TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            actor TEXT NOT NULL,
            role TEXT NOT NULL,
            region_code TEXT NOT NULL,
            source_db_sha256_before TEXT NOT NULL,
            source_db_sha256_after TEXT NOT NULL,
            source_db_unchanged INTEGER NOT NULL DEFAULT 0,
            proposals_created INTEGER NOT NULL DEFAULT 0,
            clinical_actions INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS shadow_proposals (
            proposal_uid TEXT PRIMARY KEY,
            run_uid TEXT NOT NULL REFERENCES shadow_runs(run_uid),
            rule_version TEXT NOT NULL,
            category TEXT NOT NULL,
            priority TEXT NOT NULL,
            code_digest TEXT NOT NULL,
            title TEXT NOT NULL,
            rationale TEXT NOT NULL,
            evidence_json TEXT NOT NULL,
            confidence_note TEXT NOT NULL,
            suggested_action TEXT NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'pending',
            review_rationale TEXT NOT NULL DEFAULT '',
            reviewer_role TEXT NOT NULL DEFAULT '',
            reviewed_at TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS shadow_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            at TEXT NOT NULL,
            actor TEXT NOT NULL,
            role TEXT NOT NULL,
            action TEXT NOT NULL,
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            detail_json TEXT NOT NULL,
            prev_hash TEXT NOT NULL,
            entry_hash TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_shadow_proposals_run ON shadow_proposals(run_uid);
        CREATE INDEX IF NOT EXISTS idx_shadow_proposals_status ON shadow_proposals(review_status);

        CREATE TRIGGER IF NOT EXISTS trg_shadow_audit_no_update
        BEFORE UPDATE ON shadow_audit
        BEGIN
            SELECT RAISE(ABORT, 'shadow_audit is append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS trg_shadow_audit_no_delete
        BEFORE DELETE ON shadow_audit
        BEGIN
            SELECT RAISE(ABORT, 'shadow_audit is append-only');
        END;
        """
    )
    conn.commit()


def _shadow_audit_hash(at: str, actor: str, role: str, action: str, resource_type: str,
                       resource_id: str, detail_json: str, prev_hash: str) -> str:
    payload = "|".join([at, actor, role, action, resource_type, resource_id, detail_json, prev_hash])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def append_shadow_audit(conn: sqlite3.Connection, *, actor: str, role: str, action: str,
                        resource_type: str, resource_id: str, detail: dict[str, Any] | None = None) -> str:
    last = conn.execute("SELECT entry_hash FROM shadow_audit ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = last["entry_hash"] if last else GENESIS_HASH
    at = now_iso()
    detail_json = _json_dumps(detail or {})
    entry_hash = _shadow_audit_hash(at, actor, role, action, resource_type, resource_id, detail_json, prev_hash)
    conn.execute(
        """INSERT INTO shadow_audit
           (at, actor, role, action, resource_type, resource_id, detail_json, prev_hash, entry_hash)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (at, actor, role, action, resource_type, resource_id, detail_json, prev_hash, entry_hash),
    )
    return entry_hash


def verify_shadow_audit_chain(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute("SELECT * FROM shadow_audit ORDER BY id ASC").fetchall()
    expected_prev = GENESIS_HASH
    for row in rows:
        if row["prev_hash"] != expected_prev:
            return {"valid": False, "checked": len(rows), "broken_at_id": row["id"], "reason": "prev_hash mismatch"}
        recomputed = _shadow_audit_hash(
            row["at"], row["actor"], row["role"], row["action"], row["resource_type"],
            row["resource_id"], row["detail_json"], row["prev_hash"],
        )
        if not hmac.compare_digest(recomputed, row["entry_hash"]):
            return {"valid": False, "checked": len(rows), "broken_at_id": row["id"], "reason": "entry_hash mismatch"}
        expected_prev = row["entry_hash"]
    return {"valid": True, "checked": len(rows), "head_hash": expected_prev}


def compute_shadow_proposals(source_conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Derive non-authoritative review proposals from a read-only clinical connection.

    No raw patient codes, values, or free-text clinical notes are emitted. Every
    proposal carries a ``suggested_action`` of ``human_review_required`` only.
    """
    proposals: list[dict[str, Any]] = []
    codes = [r["code"] for r in source_conn.execute("SELECT code FROM patients ORDER BY code").fetchall()]

    def add(code: str, category: str, priority: str, title: str, rationale: str, evidence: dict[str, Any]):
        proposals.append({
            "rule_version": SHADOW_RULE_VERSION,
            "category": category,
            "priority": priority,
            "code_digest": _code_digest(code),
            "title": title,
            "rationale": rationale,
            "evidence_json": _json_dumps({"phi_free": True, **evidence}),
            "confidence_note": "Deterministic rule-based observation; requires independent human review.",
            "suggested_action": "human_review_required",
        })

    for code in codes:
        obs_rows = source_conn.execute(
            "SELECT * FROM observations WHERE code = ? ORDER BY observed_at DESC, id DESC LIMIT 200",
            (code,),
        ).fetchall()
        ews = assess_rows(code, obs_rows)
        ews_risk = ews.get("risk_level", "low")
        if ews_risk in ("medium", "high"):
            add(
                code,
                "deterioration_review",
                "high" if ews_risk == "high" else "medium",
                f"NEWS2 {ews_risk} deterioration signal observed",
                "Read-only NEWS2 observation crossed the review threshold; no alert was actioned.",
                {"source": "observations", "rule": f"news2_risk={ews_risk}", "params_scored": sorted(ews.get("vitals", {}).keys())},
            )
        elif ews.get("sepsis", {}).get("concern"):
            add(
                code,
                "sepsis_screening_review",
                "high",
                "Sepsis screening concern observed",
                "Read-only sepsis screen flagged a review signal; no clinical action taken.",
                {"source": "observations", "rule": "sepsis_screening_concern"},
            )

        open_tasks = source_conn.execute(
            "SELECT COUNT(*) AS c FROM review_tasks WHERE code = ? AND status = 'open' AND priority IN ('critical', 'high')",
            (code,),
        ).fetchone()["c"]
        scheduled_fu = source_conn.execute(
            "SELECT COUNT(*) AS c FROM followups WHERE code = ? AND status = 'scheduled'",
            (code,),
        ).fetchone()["c"]
        if open_tasks > 0 and scheduled_fu == 0:
            add(
                code,
                "followup_review",
                "medium",
                "Follow-up gap observed alongside open high-priority tasks",
                "Coordinator review suggested; no follow-up was scheduled in shadow mode.",
                {"source": "review_tasks,followups", "rule": "open_high_tasks_without_scheduled_followup"},
            )

        open_disc = source_conn.execute(
            "SELECT COUNT(*) AS c FROM med_discrepancies WHERE code = ? AND status = 'open'",
            (code,),
        ).fetchone()["c"]
        if open_disc > 0:
            add(
                code,
                "medication_reconciliation_review",
                "medium",
                "Open medication discrepancy observed",
                "Pharmacist review suggested; no order, refill, or dispense was created.",
                {"source": "med_discrepancies", "rule": "open_discrepancy"},
            )

        pending_studies = source_conn.execute(
            "SELECT COUNT(*) AS c FROM diagnostic_studies WHERE code = ? AND status != 'signed_off'",
            (code,),
        ).fetchone()["c"]
        if pending_studies > 0:
            add(
                code,
                "diagnostic_signoff_review",
                "medium",
                "Unsigned diagnostic study observed",
                "Specialist sign-off suggested; KHAI did not interpret the study.",
                {"source": "diagnostic_studies", "rule": "awaiting_specialist_signoff"},
            )

    pending_hl7 = source_conn.execute(
        "SELECT COUNT(*) AS c FROM hl7_inbox WHERE status IN ('received', 'pending')"
    ).fetchone()["c"]
    if pending_hl7 > 0:
        add(
            "SITE_FEED",
            "interop_feed_review",
            "low",
            "Unacknowledged inbound HL7 messages observed",
            "Interface review suggested; shadow mode does not write to clinical tables.",
            {"source": "hl7_inbox", "rule": "pending_inbound_messages"},
        )
    return proposals


def run_shadow_sweep(
    *,
    source_db_path: str,
    shadow_db_path: str,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Read the clinical DB, compute observe-only proposals, write only to shadow DB."""
    source_before = sha256_source_db(source_db_path)
    source = open_readonly(source_db_path)
    try:
        proposals = compute_shadow_proposals(source)
    finally:
        source.close()
    source_after = sha256_source_db(source_db_path)
    unchanged = hmac.compare_digest(source_before, source_after)
    if not unchanged:
        raise ShadowError(
            "Clinical database changed during an observe-only sweep; no shadow proposals were queued.",
            status=409,
            code="source_mutated_during_shadow_sweep",
        )

    run_uid = f"SHADOW-{uuid.uuid4().hex[:10].upper()}"
    at = now_iso()
    shadow = connect_shadow_db(shadow_db_path)
    try:
        shadow.execute(
            """INSERT INTO shadow_runs
               (run_uid, started_at, finished_at, actor, role, region_code,
                source_db_sha256_before, source_db_sha256_after, source_db_unchanged,
                proposals_created, clinical_actions, note)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 0, ?)""",
            (
                run_uid, at, at, _clean(actor, 80), _clean(role, 40), _clean(region_code, 16),
                source_before, source_after, len(proposals), SHADOW_NOTE,
            ),
        )
        for prop in proposals:
            shadow.execute(
                """INSERT INTO shadow_proposals
                   (proposal_uid, run_uid, rule_version, category, priority, code_digest,
                    title, rationale, evidence_json, confidence_note, suggested_action, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f"SPROP-{uuid.uuid4().hex[:10].upper()}", run_uid, prop["rule_version"],
                    prop["category"], prop["priority"], prop["code_digest"], prop["title"],
                    prop["rationale"], prop["evidence_json"], prop["confidence_note"],
                    prop["suggested_action"], at,
                ),
            )
        append_shadow_audit(
            shadow, actor=_clean(actor, 80), role=_clean(role, 40),
            action="shadow_sweep_observed", resource_type="shadow_run", resource_id=run_uid,
            detail={"proposals_created": len(proposals), "clinical_actions": 0, "source_db_unchanged": True},
        )
        shadow.commit()
    finally:
        shadow.close()
    return {
        "run_uid": run_uid,
        "proposals_created": len(proposals),
        "clinical_actions": 0,
        "source_db_unchanged": True,
        "source_db_sha256": source_before,
        "note": SHADOW_NOTE,
    }


def connect_shadow_db(shadow_db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(shadow_db_path, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    init_shadow_db(conn)
    return conn


def list_shadow_proposals(shadow_db_path: str, *, limit: int = 100, status: str = "") -> list[dict[str, Any]]:
    conn = connect_shadow_db(shadow_db_path)
    try:
        params: list[Any] = []
        where = ""
        if status:
            where = "WHERE review_status = ?"
            params.append(status)
        params.append(max(1, min(limit, 500)))
        rows = conn.execute(
            f"""SELECT * FROM shadow_proposals {where}
                ORDER BY CASE review_status WHEN 'pending' THEN 0 ELSE 1 END,
                         CASE priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                         created_at DESC
                LIMIT ?""",
            params,
        ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["evidence"] = json.loads(item.pop("evidence_json") or "{}")
            out.append(item)
        return out
    finally:
        conn.close()


def review_shadow_proposal(
    shadow_db_path: str,
    proposal_uid: str,
    *,
    decision: str,
    rationale: str,
    reviewer_role: str,
    actor: str,
) -> dict[str, Any]:
    """Record human acceptance/override evidence in the sandbox queue only."""
    if decision not in SHADOW_REVIEW_DECISIONS:
        raise ShadowError("decision must be accepted, rejected, or edited", status=400, code="invalid_decision")
    rationale = _clean(rationale, 500)
    if len(rationale) < 8:
        raise ShadowError("A rationale of at least 8 characters is required", status=400, code="rationale_required")
    conn = connect_shadow_db(shadow_db_path)
    try:
        row = conn.execute("SELECT * FROM shadow_proposals WHERE proposal_uid = ?", (proposal_uid,)).fetchone()
        if not row:
            raise ShadowError("Shadow proposal not found", status=404, code="not_found")
        if row["review_status"] != "pending":
            raise ShadowError("Shadow proposal already reviewed", status=409, code="already_reviewed")
        at = now_iso()
        conn.execute(
            """UPDATE shadow_proposals SET review_status = ?, review_rationale = ?,
               reviewer_role = ?, reviewed_at = ? WHERE proposal_uid = ?""",
            (decision, rationale, _clean(reviewer_role, 40), at, proposal_uid),
        )
        append_shadow_audit(
            conn, actor=_clean(actor, 80), role=_clean(reviewer_role, 40),
            action="shadow_proposal_reviewed", resource_type="shadow_proposal", resource_id=proposal_uid,
            detail={"decision": decision, "rationale": rationale, "clinical_actions": 0},
        )
        conn.commit()
        return {"ok": True, "proposal_uid": proposal_uid, "review_status": decision, "clinical_actions": 0}
    finally:
        conn.close()


def compute_shadow_evidence(shadow_db_path: str, cfg: dict[str, Any]) -> dict[str, Any]:
    """Aggregate, PHI-free shadow-mode evidence for procurement and oversight."""
    if not cfg.get("SHADOW_MODE") and not Path(shadow_db_path).exists():
        return {
            "active": False,
            "mode": "observe_only_sandbox",
            "clinical_actions_total": 0,
            "source_db_unchanged_runs": 0,
            "runs": 0,
            "proposals_pending": 0,
            "proposals_by_status": {},
            "proposals_by_category": {},
            "acceptance_and_override_data": {"accepted": 0, "edited": 0, "rejected": 0},
            "queue_phi_free": True,
            "audit_chain": {"valid": True, "checked": 0},
            "caveats": [
                "Observe-only sandbox; no clinical action, prescribing, dispensing, booking, or ingest is executed.",
                "Not a 30-60 day prospective validation or regulatory clearance; evidence must be gathered per deployment.",
                "The clinical SQLite database is opened read-only and SHA-256 verified per sweep; separate shadow queue holds non-PHI proposals.",
            ],
        }
    conn = connect_shadow_db(shadow_db_path)
    try:
        runs = conn.execute("SELECT COUNT(*) AS c, SUM(source_db_unchanged) AS unchanged FROM shadow_runs").fetchone()
        pending = conn.execute("SELECT COUNT(*) AS c FROM shadow_proposals WHERE review_status = 'pending'").fetchone()["c"]
        by_status = {
            r["review_status"]: r["c"]
            for r in conn.execute("SELECT review_status, COUNT(*) AS c FROM shadow_proposals GROUP BY review_status").fetchall()
        }
        by_category = {
            r["category"]: r["c"]
            for r in conn.execute("SELECT category, COUNT(*) AS c FROM shadow_proposals GROUP BY category").fetchall()
        }
        chain = verify_shadow_audit_chain(conn)
        return {
            "active": bool(cfg.get("SHADOW_MODE")),
            "mode": "observe_only_sandbox",
            "clinical_actions_total": 0,
            "source_db_unchanged_runs": int(runs["unchanged"] or 0),
            "runs": int(runs["c"] or 0),
            "proposals_pending": pending,
            "proposals_by_status": by_status,
            "proposals_by_category": by_category,
            "acceptance_and_override_data": {
                "accepted": by_status.get("accepted", 0),
                "edited": by_status.get("edited", 0),
                "rejected": by_status.get("rejected", 0),
            },
            "queue_phi_free": True,
            "audit_chain": chain,
            "caveats": [
                "Observe-only sandbox; no clinical action, prescribing, dispensing, booking, or ingest is executed.",
                "Not a 30-60 day prospective validation or regulatory clearance; evidence must be gathered per deployment.",
                "The clinical SQLite database is opened read-only and SHA-256 verified per sweep; separate shadow queue holds non-PHI proposals.",
            ],
        }
    finally:
        conn.close()
