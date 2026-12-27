"""Real-time bed, capacity, and patient-flow coordination.

Models the publicly documented 'bed board / control centre' pattern: one
operational picture of occupancy, ED boarding, discharge readiness, and
capacity escalation. Every escalation is a human-owned review task.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from .agents import _upsert_task
from .db import now_iso
from .security import append_audit

BED_STATUSES = ("available", "occupied", "cleaning", "blocked")
ED_BOARDING_LIMIT_HOURS = 4.0
OCCUPANCY_WARN_PCT = 85.0


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _hours_since(value: str | None) -> float:
    parsed = _parse_ts(value)
    if not parsed:
        return 0.0
    return round(max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds() / 3600.0), 1)


def _bed_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["occupied_hours"] = _hours_since(item.get("occupied_since")) if item["status"] == "occupied" else 0.0
    return item


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def compute_capacity_metrics(conn: sqlite3.Connection, site_code: str | None = None) -> dict[str, Any]:
    if site_code:
        bed_rows = conn.execute(
            """SELECT * FROM beds WHERE ward IN (SELECT ward FROM tenant_site_wards WHERE site_code = ?)
               ORDER BY ward, bed_label""",
            (site_code,),
        ).fetchall()
    else:
        bed_rows = conn.execute("SELECT * FROM beds ORDER BY ward, bed_label").fetchall()
    rows = [_bed_row(r) for r in bed_rows]
    total = len(rows)
    occupied = sum(1 for b in rows if b["status"] == "occupied")
    available = sum(1 for b in rows if b["status"] == "available")
    cleaning = sum(1 for b in rows if b["status"] == "cleaning")
    blocked = sum(1 for b in rows if b["status"] == "blocked")
    staffed = total - blocked
    occupancy_pct = round((occupied / staffed) * 100, 1) if staffed else 0.0

    ed_boarders = [
        b for b in rows if b["bed_type"] == "ED" and b["status"] == "occupied" and b["patient_code"]
    ]
    ed_over_limit = [b for b in ed_boarders if b["occupied_hours"] >= ED_BOARDING_LIMIT_HOURS]

    today = _today()
    discharge_ready = [
        b
        for b in rows
        if b["status"] == "occupied"
        and b["expected_discharge"]
        and b["expected_discharge"] <= today
        and not (b["discharge_barrier"] or "").strip()
    ]

    wards: dict[str, dict[str, int]] = {}
    for bed in rows:
        ward = wards.setdefault(bed["ward"], {"total": 0, "occupied": 0, "available": 0, "cleaning": 0, "blocked": 0})
        ward["total"] += 1
        ward[bed["status"]] += 1
    for ward in wards.values():
        staffed_ward = ward["total"] - ward["blocked"]
        ward["occupancy_pct"] = round((ward["occupied"] / staffed_ward) * 100, 1) if staffed_ward else 0.0

    return {
        "generated_at": now_iso(),
        "totals": {
            "beds": total,
            "occupied": occupied,
            "available": available,
            "cleaning": cleaning,
            "blocked": blocked,
            "staffed_beds": staffed,
        },
        "occupancy_pct": occupancy_pct,
        "occupancy_warn_threshold_pct": OCCUPANCY_WARN_PCT,
        "ed_boarders": ed_boarders,
        "ed_boarders_over_limit": ed_over_limit,
        "ed_boarding_limit_hours": ED_BOARDING_LIMIT_HOURS,
        "discharge_ready": discharge_ready,
        "wards": wards,
    }


def get_flow_board(conn: sqlite3.Connection) -> dict[str, Any]:
    beds = [
        _bed_row(r)
        for r in conn.execute(
            """SELECT b.*, p.ward_or_clinic AS patient_ward, p.risk_tier AS patient_risk
               FROM beds b LEFT JOIN patients p ON p.code = b.patient_code
               ORDER BY b.ward, b.bed_label"""
        ).fetchall()
    ]
    return {"beds": beds, "metrics": compute_capacity_metrics(conn)}


def _require_bed(conn: sqlite3.Connection, bed_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM beds WHERE id = ?", (bed_id,)).fetchone()
    if not row:
        raise KeyError(f"Bed {bed_id} not found")
    return row


def assign_bed(
    conn: sqlite3.Connection,
    bed_id: int,
    code: str,
    expected_discharge: str = "",
    actor: str = "coordinator",
    role: str = "coordinator",
    region_code: str = "SG",
) -> dict[str, Any]:
    bed = _require_bed(conn, bed_id)
    if bed["status"] not in ("available", "cleaning"):
        raise ValueError(f"Bed {bed['ward']} / {bed['bed_label']} is {bed['status']}, not assignable")
    code = (code or "").strip().upper()
    patient = conn.execute("SELECT code FROM patients WHERE code = ?", (code,)).fetchone()
    if not patient:
        raise KeyError(f"Patient {code} not found")

    ts = now_iso()
    # Transfer safety: release any other bed still linked to this patient.
    conn.execute(
        """UPDATE beds SET status = 'cleaning', patient_code = NULL, occupied_since = NULL,
                  expected_discharge = NULL, discharge_barrier = 'Transfer to another bed', updated_at = ?
           WHERE patient_code = ? AND id != ?""",
        (ts, code, bed_id),
    )
    conn.execute(
        """UPDATE beds SET status = 'occupied', patient_code = ?, occupied_since = ?,
                  expected_discharge = ?, discharge_barrier = '', updated_at = ?
           WHERE id = ?""",
        (code, ts, (expected_discharge or "").strip(), ts, bed_id),
    )
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="bed_assigned",
        resource_type="bed",
        resource_id=str(bed_id),
        region_code=region_code,
        detail={"ward": bed["ward"], "bed_label": bed["bed_label"], "code": code, "expected_discharge": expected_discharge},
    )
    conn.commit()
    return {"ok": True, "bed_id": bed_id, "code": code, "status": "occupied"}


def discharge_bed(
    conn: sqlite3.Connection,
    bed_id: int,
    barrier: str = "",
    actor: str = "coordinator",
    role: str = "coordinator",
    region_code: str = "SG",
) -> dict[str, Any]:
    bed = _require_bed(conn, bed_id)
    if bed["status"] != "occupied":
        raise ValueError("Only occupied beds can be discharged")
    code = bed["patient_code"]
    ts = now_iso()
    conn.execute(
        """UPDATE beds SET status = 'cleaning', patient_code = NULL, occupied_since = NULL,
                  expected_discharge = NULL, discharge_barrier = ?, updated_at = ?
           WHERE id = ?""",
        ((barrier or "Awaiting housekeeping").strip(), ts, bed_id),
    )
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="bed_discharged",
        resource_type="bed",
        resource_id=str(bed_id),
        region_code=region_code,
        detail={"ward": bed["ward"], "bed_label": bed["bed_label"], "code": code, "barrier": barrier},
    )
    conn.commit()
    return {"ok": True, "bed_id": bed_id, "code": code, "status": "cleaning"}


def release_bed(
    conn: sqlite3.Connection,
    bed_id: int,
    actor: str = "coordinator",
    role: str = "coordinator",
    region_code: str = "SG",
) -> dict[str, Any]:
    bed = _require_bed(conn, bed_id)
    if bed["status"] not in ("cleaning", "blocked"):
        raise ValueError("Only cleaning or blocked beds can be released")
    ts = now_iso()
    conn.execute(
        """UPDATE beds SET status = 'available', patient_code = NULL, occupied_since = NULL,
                  expected_discharge = NULL, discharge_barrier = '', updated_at = ?
           WHERE id = ?""",
        (ts, bed_id),
    )
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="bed_released",
        resource_type="bed",
        resource_id=str(bed_id),
        region_code=region_code,
        detail={"ward": bed["ward"], "bed_label": bed["bed_label"]},
    )
    conn.commit()
    return {"ok": True, "bed_id": bed_id, "status": "available"}


def block_bed(
    conn: sqlite3.Connection,
    bed_id: int,
    reason: str,
    actor: str = "coordinator",
    role: str = "coordinator",
    region_code: str = "SG",
) -> dict[str, Any]:
    bed = _require_bed(conn, bed_id)
    if bed["status"] == "occupied":
        raise ValueError("Discharge or transfer the patient before blocking this bed")
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A block reason is required")
    conn.execute(
        "UPDATE beds SET status = 'blocked', discharge_barrier = ?, updated_at = ? WHERE id = ?",
        (reason, now_iso(), bed_id),
    )
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="bed_blocked",
        resource_type="bed",
        resource_id=str(bed_id),
        region_code=region_code,
        detail={"ward": bed["ward"], "bed_label": bed["bed_label"], "reason": reason},
    )
    conn.commit()
    return {"ok": True, "bed_id": bed_id, "status": "blocked"}


def run_capacity_agent(
    conn: sqlite3.Connection,
    actor: str = "system_orchestrator",
    role: str = "coordinator",
    region_code: str = "SG",
) -> dict[str, Any]:
    """Raise coordinator-owned tasks for occupancy, ED boarding, and discharge flow."""
    m = compute_capacity_metrics(conn)
    tasks_created = 0

    fallback = conn.execute("SELECT code FROM patients ORDER BY code LIMIT 1").fetchone()
    fallback_code = fallback["code"] if fallback else None

    if m["occupancy_pct"] >= OCCUPANCY_WARN_PCT and m["totals"]["occupied"] and fallback_code:
        priority = "critical" if m["occupancy_pct"] >= 95.0 else "high"
        created = _upsert_task(
            conn,
            code=fallback_code,
            task_type="capacity_escalation",
            owner_role="coordinator",
            priority=priority,
            title="Capacity escalation: occupancy above safe threshold",
            detail=(
                f"Occupancy is {m['occupancy_pct']}% across {m['totals']['staffed_beds']} staffed beds "
                f"(warning threshold {OCCUPANCY_WARN_PCT}%). Available beds: {m['totals']['available']}; "
                f"cleaning: {m['totals']['cleaning']}; blocked: {m['totals']['blocked']}. "
                "Open the discharge lounge / escalate to the on-call operations manager."
            ),
            sla_hours=2,
        )
        tasks_created += 1 if created else 0

    for bed in m["ed_boarders_over_limit"]:
        if not bed.get("patient_code"):
            continue
        created = _upsert_task(
            conn,
            code=bed["patient_code"],
            task_type="ed_boarding_review",
            owner_role="coordinator",
            priority="critical",
            title=f"ED boarding exceeds {ED_BOARDING_LIMIT_HOURS:g} hours ({bed['bed_label']})",
            detail=(
                f"Patient has been in {bed['ward']} / {bed['bed_label']} for "
                f"{bed['occupied_hours']} hours. Escalate admission, transfer, or discharge decision."
            ),
            sla_hours=1,
        )
        tasks_created += 1 if created else 0

    for bed in m["discharge_ready"]:
        if not bed.get("patient_code"):
            continue
        created = _upsert_task(
            conn,
            code=bed["patient_code"],
            task_type="discharge_flow",
            owner_role="coordinator",
            priority="medium",
            title=f"Discharge readiness review — {bed['patient_code']}",
            detail=(
                f"Expected discharge date {bed['expected_discharge']} has arrived and no barrier is recorded "
                f"({bed['ward']} / {bed['bed_label']}). Confirm discharge and release the bed."
            ),
            sla_hours=8,
        )
        tasks_created += 1 if created else 0

    append_audit(
        conn,
        actor=actor,
        role=role,
        action="capacity_agent_run",
        resource_type="site",
        resource_id=region_code,
        region_code=region_code,
        detail={
            "occupancy_pct": m["occupancy_pct"],
            "ed_boarders_over_limit": len(m["ed_boarders_over_limit"]),
            "discharge_ready": len(m["discharge_ready"]),
            "tasks_created": tasks_created,
        },
    )
    conn.commit()
    return {
        "occupancy_pct": m["occupancy_pct"],
        "ed_boarders_over_limit": len(m["ed_boarders_over_limit"]),
        "discharge_ready": len(m["discharge_ready"]),
        "tasks_created": tasks_created,
    }
