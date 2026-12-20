"""Medication administration and adherence layer.

A signed order is not an administration instruction. This module turns each
order into an explicit plan (dose, route, food relation, times, duration) and
materialises a dose-level schedule that staff, patients, or caregivers can
confirm. It then measures on-time intake, food-timing adherence, missed doses,
and refill risk, and raises human-owned follow-up tasks.

Safety boundaries:
- The plan never invents a dose. If the prescriber did not state food timing or
  explicit times for an unusual frequency, the plan is flagged for pharmacist
  review and no schedule is generated.
- Confirmation is a record of what someone reports happened. It is not proof of
  ingestion. High-alert medicines are flagged for independent verification.
- All alerts are prompts for a clinician/pharmacist. Nothing is auto-corrected.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, time, timedelta, timezone
from typing import Any

from .agents import _upsert_task
from .db import now_iso
from .security import append_audit

ADHERENCE_RULE_VERSION = "med-adherence-r1"
DEFAULT_SCHEDULE_DAYS = 3
MARK_MISSED_GRACE_MINUTES = 30
REFILL_WARN_DAYS = 5

ROUTES = ("oral", "sublingual", "buccal", "topical", "inhaled", "injection", "rectal", "other")
FOOD_RELATIONS = ("before_food", "with_food", "after_food", "empty_stomach", "no_relation", "unspecified")
FOOD_RELATED = ("before_food", "with_food", "after_food", "empty_stomach")
FREQUENCY_CODES = ("OD", "BD", "TID", "QID", "HS", "Q6H", "Q8H", "Q12H", "WEEKLY", "CUSTOM")

ROUTE_LABELS = {
    "oral": "by mouth",
    "sublingual": "under the tongue",
    "buccal": "against the cheek",
    "topical": "on the skin",
    "inhaled": "by inhalation",
    "injection": "by injection",
    "rectal": "rectally",
    "other": "as directed",
}

FOOD_LABELS = {
    "before_food": "before food",
    "with_food": "with food",
    "after_food": "after food",
    "empty_stomach": "on an empty stomach",
    "no_relation": "no food timing requirement",
    "unspecified": "food timing not specified",
}

FOOD_INSTRUCTIONS = {
    "before_food": "30 minutes before food",
    "with_food": "with food",
    "after_food": "30 minutes after food",
    "empty_stomach": "on an empty stomach (about 1 hour before food)",
    "no_relation": "at the same time each day",
    "unspecified": "food timing not specified — pharmacist review required",
}

FREQUENCY_LABELS = {
    "OD": "once daily",
    "BD": "twice daily",
    "TID": "three times daily",
    "QID": "four times daily",
    "HS": "at bedtime",
    "Q6H": "every 6 hours",
    "Q8H": "every 8 hours",
    "Q12H": "every 12 hours",
    "WEEKLY": "once weekly",
    "CUSTOM": "at the scheduled times",
}

DEFAULT_MEALS = {"breakfast": "08:00", "lunch": "13:00", "dinner": "20:00", "bedtime": "22:00"}

_FREQ_RULES = (
    (re.compile(r"\bq\s*6\s*h\b|\bevery\s*6\s*hours?\b", re.I), "Q6H"),
    (re.compile(r"\bq\s*8\s*h\b|\bevery\s*8\s*hours?\b", re.I), "Q8H"),
    (re.compile(r"\bq\s*12\s*h\b|\bevery\s*12\s*hours?\b", re.I), "Q12H"),
    (re.compile(r"\bfour\s+times?\s*(a|per)?\s*day\b|\bqid\b|\bqds\b", re.I), "QID"),
    (re.compile(r"\b(three|thrice)\s+times?\s*(a|per)?\s*day\b|\btds\b|\btid\b", re.I), "TID"),
    (re.compile(r"\b(twice|two\s+times?)\s*(a|per)?\s*day\b|\btwice\s+daily\b|\bbd\b|\bbid\b", re.I), "BD"),
    (re.compile(r"\b(at\s+)?bed\s*time\b|\bhs\b|\bnocte\b", re.I), "HS"),
    (re.compile(r"\bweekly\b|\bonce\s+a\s+week\b", re.I), "WEEKLY"),
    (re.compile(r"\bq\s*24\s*h\b", re.I), "OD"),
    (re.compile(r"\b(once|one)\s*(a|per)?\s*day\b|\bonce\s+daily\b|\bod\b|\bdaily\b|\bq24h\b", re.I), "OD"),
)

_INTERVAL_DEFAULTS = {
    "Q6H": ["00:00", "06:00", "12:00", "18:00"],
    "Q8H": ["06:00", "14:00", "22:00"],
    "Q12H": ["08:00", "20:00"],
}

_MEAL_SLOTS = {
    "OD": ("breakfast",),
    "BD": ("breakfast", "dinner"),
    "TID": ("breakfast", "lunch", "dinner"),
    "QID": ("breakfast", "lunch", "dinner", "bedtime"),
    "HS": ("bedtime",),
}

_ADHERENCE_TASK_TYPES = (
    "high_alert_dose_missed",
    "adherence_review",
    "food_timing_counselling",
    "refill_due",
    "med_instruction_review",
)


# ── Time helpers ─────────────────────────────────────────────────────────────


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _local_now() -> datetime:
    return datetime.now().astimezone()


def _config(conn: sqlite3.Connection) -> dict[str, str]:
    return {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM site_config").fetchall()}


def _hhmm_minutes(value: Any, fallback: int) -> int:
    try:
        hh, mm = str(value).strip().split(":")
        hours, minutes = int(hh), int(mm)
        if 0 <= hours <= 23 and 0 <= minutes <= 59:
            return hours * 60 + minutes
    except (TypeError, ValueError):
        pass
    return fallback


def _meal_minutes(conn: sqlite3.Connection) -> dict[str, int]:
    cfg = _config(conn)
    return {
        label: _hhmm_minutes(cfg.get(f"meal_{label}"), _hhmm_minutes(default, 0))
        for label, default in DEFAULT_MEALS.items()
    }


def _parse_times(value: Any) -> list[int]:
    if isinstance(value, (list, tuple)):
        raw = [str(item).strip() for item in value]
    else:
        raw = [item for item in re.split(r"[,;\s]+", str(value or "").strip()) if item]
    minutes: set[int] = set()
    for item in raw:
        if re.fullmatch(r"\d{1,2}:\d{2}", item):
            minutes.add(_hhmm_minutes(item, -1))
    return sorted(value for value in minutes if value >= 0)


def _minutes_hhmm(value: int) -> str:
    value %= 24 * 60
    return f"{value // 60:02d}:{value % 60:02d}"


def _format_local(iso_value: Any) -> str:
    parsed = _parse_dt(iso_value)
    return parsed.astimezone().strftime("%a %d %b %H:%M") if parsed else ""


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _optional_int(value: Any, minimum: int, maximum: int) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Expected an integer value") from exc
    if not minimum <= number <= maximum:
        raise ValueError(f"Value must be between {minimum} and {maximum}")
    return number


def parse_dose(text: Any) -> tuple[str, str]:
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(.*)$", str(text or ""))
    if not match:
        return "", ""
    return match.group(1), match.group(2).strip()


def normalize_frequency(text: Any, times: list[int] | None = None) -> tuple[str, list[int]]:
    raw = str(text or "").strip()
    for pattern, code in _FREQ_RULES:
        if pattern.search(raw):
            return code, list(times or [])
    return "CUSTOM", list(times or [])


# ── Instruction text ─────────────────────────────────────────────────────────


def _frequency_phrase(code: str) -> str:
    return FREQUENCY_LABELS.get(code, "at the scheduled times")


def build_instruction(plan: sqlite3.Row | dict[str, Any], order: sqlite3.Row | dict[str, Any]) -> str:
    if plan["instruction_text"]:
        return str(plan["instruction_text"]).strip()
    amount = str(plan["dose_amount"] or "").strip()
    unit = str(plan["dose_unit"] or "").strip()
    dose = f"{amount} {unit}".strip() or str(order["dose"])
    code = str(plan["frequency_code"] or "CUSTOM")
    if code == "HS":
        timing = "at bedtime"
    else:
        timing = _frequency_phrase(code)
        if code in ("OD", "BD", "TID", "QID"):
            timing = f"{timing} ({FOOD_INSTRUCTIONS.get(plan['food_relation'], '')})"
    route = ROUTE_LABELS.get(plan["route"], "as directed")
    course = f" for {int(plan['duration_days'])} days" if plan["duration_days"] else ""
    high = (
        " High-alert medicine: confirm patient identity and indication before every dose."
        if plan["high_alert"]
        else ""
    )
    return f"Take {dose} {route} {timing}{course}.{high}"


# ── Plan persistence ─────────────────────────────────────────────────────────


def _plan_fields(conn: sqlite3.Connection, order: sqlite3.Row, body: dict[str, Any]) -> dict[str, Any]:
    route = str(body.get("route") or "oral").strip().lower()
    if route not in ROUTES:
        raise ValueError(f"Unsupported route: {route}")
    food = str(body.get("food_relation") or "unspecified").strip().lower()
    if food not in FOOD_RELATIONS:
        raise ValueError(f"Unsupported food relation: {food}")
    times = _parse_times(body.get("times"))
    code, times = normalize_frequency(body.get("frequency") or order["frequency"], times)
    if code == "CUSTOM" and not times:
        times = []

    dose_text = str(body.get("dose_amount") or body.get("dose") or order["dose"] or "").strip()
    amount, unit = parse_dose(dose_text)
    if body.get("dose_unit"):
        unit = str(body["dose_unit"]).strip()

    notes: list[str] = []
    if route == "oral" and food == "unspecified":
        notes.append("food timing not specified for an oral medicine")
    if code == "CUSTOM" and not times:
        notes.append("explicit dose times required for this frequency")
    if code in ("Q6H", "Q8H", "Q12H") and not times:
        times = _parse_times(_INTERVAL_DEFAULTS[code])

    return {
        "route": route,
        "food_relation": food,
        "dose_amount": amount,
        "dose_unit": unit,
        "frequency_code": code,
        "times_minutes": times,
        "duration_days": _optional_int(body.get("duration_days"), 1, 3650),
        "days_supply": _optional_int(body.get("days_supply"), 1, 3650),
        "high_alert": 1 if _truthy(body.get("high_alert")) else 0,
        "instruction_text": str(body.get("instruction_text") or "").strip(),
        "needs_review": 1 if notes else 0,
        "review_note": "; ".join(notes),
    }


def _write_plan(
    conn: sqlite3.Connection,
    order: sqlite3.Row,
    fields: dict[str, Any],
    created_by: str,
    generate: bool = True,
) -> sqlite3.Row:
    ts = now_iso()
    existing = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (order["order_uid"],)).fetchone()
    times_json = json.dumps([_minutes_hhmm(value) for value in fields["times_minutes"]])
    if existing:
        conn.execute(
            """UPDATE med_admin_plans
               SET route = ?, food_relation = ?, dose_amount = ?, dose_unit = ?,
                   frequency_code = ?, times_json = ?, duration_days = ?, days_supply = ?,
                   high_alert = ?, instruction_text = ?, needs_review = ?, review_note = ?,
                   updated_at = ?
               WHERE id = ?""",
            (
                fields["route"],
                fields["food_relation"],
                fields["dose_amount"],
                fields["dose_unit"],
                fields["frequency_code"],
                times_json,
                fields["duration_days"],
                fields["days_supply"],
                fields["high_alert"],
                fields["instruction_text"],
                fields["needs_review"],
                fields["review_note"],
                ts,
                existing["id"],
            ),
        )
    else:
        conn.execute(
            """INSERT INTO med_admin_plans
               (order_uid, code, route, food_relation, dose_amount, dose_unit,
                frequency_code, times_json, duration_days, days_supply, high_alert,
                instruction_text, status, needs_review, review_note, created_by, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?)""",
            (
                order["order_uid"],
                order["code"],
                fields["route"],
                fields["food_relation"],
                fields["dose_amount"],
                fields["dose_unit"],
                fields["frequency_code"],
                times_json,
                fields["duration_days"],
                fields["days_supply"],
                fields["high_alert"],
                fields["instruction_text"],
                fields["needs_review"],
                fields["review_note"],
                created_by,
                ts,
                ts,
            ),
        )

    if fields["needs_review"]:
        _upsert_task(
            conn,
            order["code"],
            "med_instruction_review",
            "pharmacist",
            "high" if fields["high_alert"] else "medium",
            f"Medication instructions incomplete: {order['medication_name']}",
            (
                f"Order {order['order_uid']} ({order['dose']} {order['frequency']}) requires pharmacist "
                f"clarification: {fields['review_note']}. No dose schedule will be generated until the "
                "prescriber or pharmacist completes the administration plan."
            ),
            sla_hours=8,
        )
    else:
        conn.execute(
            """UPDATE review_tasks SET status = 'resolved', resolved_by = ?, resolution_note = ?, resolved_at = ?
               WHERE code = ? AND task_type = 'med_instruction_review' AND status = 'open'""",
            (created_by, "Administration plan completed", ts, order["code"]),
        )
        if generate:
            ensure_schedule(conn, order_uid=order["order_uid"])

    conn.commit()
    return conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (order["order_uid"],)).fetchone()


def create_plan_from_order(
    conn: sqlite3.Connection,
    order: sqlite3.Row,
    body: dict[str, Any] | None = None,
    created_by: str = "clinician",
    generate: bool = True,
) -> sqlite3.Row:
    fields = _plan_fields(conn, order, body or {})
    return _write_plan(conn, order, fields, created_by, generate=generate)


def update_plan(
    conn: sqlite3.Connection,
    order_uid: str,
    body: dict[str, Any],
    actor: str,
    role: str,
    region_code: str = "SG",
) -> dict[str, Any]:
    order = conn.execute("SELECT * FROM med_orders WHERE order_uid = ?", (order_uid,)).fetchone()
    if not order:
        raise KeyError(f"Order {order_uid} not found")
    current = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (order_uid,)).fetchone()
    merged: dict[str, Any] = {}
    if current:
        merged = {
            "route": current["route"],
            "food_relation": current["food_relation"],
            "frequency": order["frequency"],
            "times": json.loads(current["times_json"] or "[]"),
            "duration_days": current["duration_days"],
            "days_supply": current["days_supply"],
            "high_alert": bool(current["high_alert"]),
            "instruction_text": current["instruction_text"],
        }
    merged.update(body or {})
    fields = _plan_fields(conn, order, merged)
    plan = _write_plan(conn, order, fields, actor)

    # Replace only future, not-yet-confirmed doses so edits never rewrite history.
    now = now_iso()
    conn.execute(
        """DELETE FROM med_dose_events
           WHERE order_uid = ? AND status = 'scheduled' AND scheduled_at > ?""",
        (order_uid, now),
    )
    # Do not generate active dose schedules for unsigned draft orders.
    if not fields["needs_review"] and (order["status"] or "") == "active":
        ensure_schedule(conn, order_uid=order_uid)
    conn.commit()

    append_audit(
        conn,
        actor=actor,
        role=role,
        action="medication_plan_updated",
        resource_type="med_order",
        resource_id=order_uid,
        region_code=region_code,
        detail={
            "route": fields["route"],
            "food_relation": fields["food_relation"],
            "frequency_code": fields["frequency_code"],
            "high_alert": bool(fields["high_alert"]),
            "needs_review": bool(fields["needs_review"]),
        },
    )
    return _plan_dict(conn, plan)


def _plan_dict(conn: sqlite3.Connection, plan: sqlite3.Row) -> dict[str, Any]:
    order = conn.execute("SELECT * FROM med_orders WHERE order_uid = ?", (plan["order_uid"],)).fetchone()
    item = dict(plan)
    item["times"] = json.loads(item.get("times_json") or "[]")
    item["high_alert"] = bool(item.get("high_alert"))
    item["needs_review"] = bool(item.get("needs_review"))
    item["instruction"] = build_instruction(plan, order) if order else ""
    return item


# ── Schedule generation ──────────────────────────────────────────────────────


def _slot_specs(conn: sqlite3.Connection, plan: sqlite3.Row) -> list[dict[str, Any]]:
    code = str(plan["frequency_code"] or "CUSTOM")
    food = str(plan["food_relation"] or "unspecified")
    meals = _meal_minutes(conn)
    specs: list[dict[str, Any]] = []

    def meal_slot(label: str) -> None:
        anchor = meals[label]
        if label == "bedtime" or food in ("no_relation", "unspecified"):
            rec, window_start, window_end = anchor, anchor - 60, anchor + 60
        elif food == "before_food":
            rec, window_start, window_end = anchor - 30, anchor - 60, anchor
        elif food == "after_food":
            rec, window_start, window_end = anchor + 30, anchor, anchor + 90
        elif food == "with_food":
            rec, window_start, window_end = anchor, anchor - 30, anchor + 45
        else:  # empty_stomach
            rec, window_start, window_end = anchor - 60, anchor - 90, anchor - 30
        specs.append({"label": label, "rec": rec, "ws": window_start, "we": window_end})

    if code in _MEAL_SLOTS:
        for label in _MEAL_SLOTS[code]:
            meal_slot(label)
    elif code in ("Q6H", "Q8H", "Q12H"):
        times = _parse_times(json.loads(plan["times_json"] or "[]")) or _parse_times(_INTERVAL_DEFAULTS[code])
        for index, minutes in enumerate(times, start=1):
            specs.append({"label": f"dose {index}", "rec": minutes, "ws": minutes - 60, "we": minutes + 60})
    elif code == "WEEKLY":
        specs.append({"label": "weekly", "rec": 9 * 60, "ws": 7 * 60, "we": 13 * 60})
    elif code == "CUSTOM":
        for index, minutes in enumerate(_parse_times(json.loads(plan["times_json"] or "[]")), start=1):
            specs.append({"label": f"dose {index}", "rec": minutes, "ws": minutes - 60, "we": minutes + 60})
    return specs


def ensure_schedule(
    conn: sqlite3.Connection,
    days_ahead: int = DEFAULT_SCHEDULE_DAYS,
    lookback_hours: int = 0,
    order_uid: str | None = None,
) -> int:
    """Materialise idempotent dose events for active, complete plans."""
    now = _local_now()
    # Materialise from the start of today so a server started after a scheduled
    # time still creates the earlier dose and can mark it overdue/missed.
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=max(0, lookback_hours))
    end = now + timedelta(days=max(1, days_ahead))
    sql = (
        "SELECT p.*, o.medication_name, o.dose, o.frequency, o.prescribed_at, o.status AS order_status "
        "FROM med_admin_plans p JOIN med_orders o ON o.order_uid = p.order_uid "
        "WHERE p.status = 'active' AND p.needs_review = 0 AND o.status = 'active'"
    )
    params: list[Any] = []
    if order_uid:
        sql += " AND p.order_uid = ?"
        params.append(order_uid)
    plans = conn.execute(sql, params).fetchall()

    inserted = 0
    for plan in plans:
        course_end = None
        prescribed = _parse_dt(plan["prescribed_at"])
        if prescribed and plan["duration_days"]:
            course_end = prescribed.astimezone() + timedelta(days=int(plan["duration_days"]))
        if course_end and now > course_end:
            conn.execute(
                "UPDATE med_admin_plans SET status = 'completed', updated_at = ? WHERE id = ?",
                (now_iso(), plan["id"]),
            )
            continue

        specs = _slot_specs(conn, plan)
        if not specs:
            continue
        day = start.date()
        last_day = end.date()
        while day <= last_day:
            base = datetime.combine(day, time.min).replace(tzinfo=now.tzinfo)
            for spec in specs:
                if plan["frequency_code"] == "WEEKLY" and day.weekday() != 0:
                    continue
                scheduled = base + timedelta(minutes=spec["rec"])
                if not (start <= scheduled <= end):
                    continue
                if course_end and scheduled > course_end:
                    continue
                window_start = base + timedelta(minutes=spec["ws"])
                window_end = base + timedelta(minutes=spec["we"])
                cursor = conn.execute(
                    """INSERT OR IGNORE INTO med_dose_events
                       (order_uid, code, scheduled_at, window_start, window_end, slot_label,
                        food_relation, status, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'scheduled', ?)""",
                    (
                        plan["order_uid"],
                        plan["code"],
                        _iso(scheduled),
                        _iso(window_start),
                        _iso(window_end),
                        spec["label"],
                        plan["food_relation"],
                        now_iso(),
                    ),
                )
                if cursor.rowcount > 0:
                    inserted += 1
            day += timedelta(days=1)
    conn.commit()
    return inserted


# ── Dose reads ───────────────────────────────────────────────────────────────


def _timing_label(event: sqlite3.Row | dict[str, Any]) -> str:
    if event["status"] != "taken":
        return ""
    taken = _parse_dt(event["taken_at"])
    window_start = _parse_dt(event["window_start"])
    window_end = _parse_dt(event["window_end"])
    if not taken or not window_start or not window_end:
        return "recorded"
    if taken < window_start:
        return "early"
    if taken <= window_end:
        return "on_time"
    return "late"


def _dose_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    plan = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (row["order_uid"],)).fetchone()
    order = conn.execute("SELECT * FROM med_orders WHERE order_uid = ?", (row["order_uid"],)).fetchone()
    item = dict(row)
    item["scheduled_local"] = _format_local(item["scheduled_at"])
    item["window_local"] = f"{_format_local(item['window_start'])} – {_format_local(item['window_end'])}"
    item["timing"] = _timing_label(row)
    item["overdue"] = item["status"] == "scheduled" and bool(
        _parse_dt(item["window_end"]) and _parse_dt(item["window_end"]) < _local_now()
    )
    item["high_alert"] = bool(plan["high_alert"]) if plan else False
    item["instruction"] = build_instruction(plan, order) if plan and order else ""
    item["route"] = plan["route"] if plan else ""
    item["medication_name"] = order["medication_name"] if order else ""
    item["dose"] = (f"{plan['dose_amount']} {plan['dose_unit']}".strip() if plan and plan["dose_amount"] else (order["dose"] if order else ""))
    window_start = _parse_dt(item["window_start"])
    item["can_confirm"] = item["status"] in ("scheduled", "missed") and bool(
        window_start and window_start <= _local_now()
    )
    return item


def list_doses(conn: sqlite3.Connection, code: str | None = None, hours_ahead: int = 24, hours_back: int = 24) -> list[dict[str, Any]]:
    now = _local_now()
    start = _iso(now - timedelta(hours=max(0, hours_back)))
    end = _iso(now + timedelta(hours=max(1, hours_ahead)))
    sql = (
        "SELECT e.* FROM med_dose_events e "
        "WHERE e.scheduled_at >= ? AND e.scheduled_at <= ?"
    )
    params: list[Any] = [start, end]
    if code:
        sql += " AND e.code = ?"
        params.append(code.upper())
    sql += " ORDER BY e.scheduled_at ASC, e.id ASC LIMIT 300"
    return [_dose_dict(conn, row) for row in conn.execute(sql, params).fetchall()]


def plan_snapshot(
    conn: sqlite3.Connection,
    code: str | None = None,
    active_only: bool = True,
) -> list[dict[str, Any]]:
    sql = (
        "SELECT p.*, o.medication_name, o.dose, o.frequency, o.status AS order_status, o.prescribed_at "
        "FROM med_admin_plans p JOIN med_orders o ON o.order_uid = p.order_uid WHERE 1 = 1"
    )
    params: list[Any] = []
    if active_only:
        sql += " AND o.status = 'active'"
    if code:
        sql += " AND p.code = ?"
        params.append(code.upper())
    sql += " ORDER BY p.id DESC"
    items: list[dict[str, Any]] = []
    for plan in conn.execute(sql, params).fetchall():
        item = dict(plan)
        item["times"] = json.loads(item.get("times_json") or "[]")
        item["high_alert"] = bool(item.get("high_alert"))
        item["needs_review"] = bool(item.get("needs_review"))
        item["instruction"] = build_instruction(plan, plan)
        next_dose = conn.execute(
            """SELECT scheduled_at, slot_label, status FROM med_dose_events
               WHERE order_uid = ? AND window_end >= ? AND status IN ('scheduled', 'missed')
               ORDER BY scheduled_at ASC LIMIT 1""",
            (item["order_uid"], now_iso()),
        ).fetchone()
        item["next_dose_at"] = next_dose["scheduled_at"] if next_dose else None
        item["next_dose_local"] = _format_local(next_dose["scheduled_at"]) if next_dose else ""
        item["next_dose_slot"] = next_dose["slot_label"] if next_dose else ""
        items.append(item)
    return items


# ── Adherence analytics ──────────────────────────────────────────────────────


def adherence_metrics(conn: sqlite3.Connection, days: int = 7) -> dict[str, Any]:
    now = _local_now()
    now_utc = _iso(now)
    cutoff = _iso(now - timedelta(days=max(1, days)))
    rows = conn.execute(
        """SELECT e.*, p.food_relation AS plan_food, p.high_alert, o.medication_name
           FROM med_dose_events e
           JOIN med_admin_plans p ON p.order_uid = e.order_uid
           JOIN med_orders o ON o.order_uid = e.order_uid
           WHERE e.window_end >= ? AND e.window_end <= ?
           ORDER BY e.scheduled_at ASC""",
        (cutoff, now_utc),
    ).fetchall()

    totals = {"due": 0, "on_time": 0, "late": 0, "skipped": 0, "missed": 0, "held": 0, "high_alert_missed": 0}
    food = {"due": 0, "on_time": 0, "late": 0, "missed": 0}
    per_order: dict[str, dict[str, Any]] = {}
    per_patient: dict[str, dict[str, Any]] = {}
    missed_24h = 0
    high_alert_missed_24h = 0
    food_deviations = 0
    day_cutoff = _iso(now - timedelta(hours=24))

    for row in rows:
        totals["due"] += 1
        timing = _timing_label(row)
        group = per_order.setdefault(
            row["order_uid"],
            {
                "order_uid": row["order_uid"],
                "code": row["code"],
                "medication_name": row["medication_name"],
                "due": 0,
                "on_time": 0,
                "late": 0,
                "skipped": 0,
                "missed": 0,
                "held": 0,
                "high_alert_missed": 0,
            },
        )
        patient = per_patient.setdefault(
            row["code"],
            {"code": row["code"], "due": 0, "on_time": 0, "late": 0, "skipped": 0, "missed": 0, "held": 0, "high_alert_missed": 0},
        )
        group["due"] += 1
        patient["due"] += 1

        if row["status"] == "taken":
            if timing == "on_time":
                totals["on_time"] += 1
                group["on_time"] += 1
                patient["on_time"] += 1
            else:
                totals["late"] += 1
                group["late"] += 1
                patient["late"] += 1
            if row["plan_food"] in FOOD_RELATED:
                food["due"] += 1
                if timing == "on_time":
                    food["on_time"] += 1
                else:
                    food["late"] += 1
                    food_deviations += 1
        elif row["status"] == "skipped":
            totals["skipped"] += 1
            group["skipped"] += 1
            patient["skipped"] += 1
            if row["window_end"] >= day_cutoff:
                pass
        elif row["status"] == "held":
            totals["held"] += 1
            group["held"] += 1
            patient["held"] += 1
        elif row["status"] in ("missed", "scheduled"):
            # A scheduled dose whose window has closed is effectively missed even
            # before the next sweep flips its status.
            totals["missed"] += 1
            group["missed"] += 1
            patient["missed"] += 1
            if row["high_alert"]:
                totals["high_alert_missed"] += 1
                group["high_alert_missed"] += 1
                patient["high_alert_missed"] += 1
                if row["window_end"] >= day_cutoff:
                    high_alert_missed_24h += 1
            if row["window_end"] >= day_cutoff:
                missed_24h += 1
            if row["plan_food"] in FOOD_RELATED:
                food["due"] += 1
                food["missed"] += 1

    taken = totals["on_time"] + totals["late"]
    denominator = totals["due"] - totals["held"]
    totals["adherence_pct"] = round((taken / denominator) * 100, 1) if denominator else 0.0
    totals["on_time_pct"] = round((totals["on_time"] / denominator) * 100, 1) if denominator else 0.0
    totals["food_timing_pct"] = (
        round((food["on_time"] / food["due"]) * 100, 1) if food["due"] else 0.0
    )
    for group in list(per_order.values()) + list(per_patient.values()):
        group_denominator = group["due"] - group["held"]
        taken = group["on_time"] + group["late"]
        group["adherence_pct"] = round((taken / group_denominator) * 100, 1) if group_denominator else 0.0
        group["on_time_pct"] = round((group["on_time"] / group_denominator) * 100, 1) if group_denominator else 0.0

    # Consecutive misses at the most recent end of each order's history.
    for order_uid, group in per_order.items():
        recent = conn.execute(
            """SELECT status FROM med_dose_events
               WHERE order_uid = ? AND window_end <= ?
               ORDER BY scheduled_at DESC LIMIT 10""",
            (order_uid, now_utc),
        ).fetchall()
        streak = 0
        for event in recent:
            if event["status"] == "missed":
                streak += 1
            else:
                break
        group["consecutive_missed"] = streak

    alerts_open = conn.execute(
        f"""SELECT COUNT(*) AS c FROM review_tasks
            WHERE status = 'open' AND task_type IN ({','.join('?' for _ in _ADHERENCE_TASK_TYPES)})""",
        _ADHERENCE_TASK_TYPES,
    ).fetchone()["c"]

    return {
        "window_days": days,
        "generated_at": now_iso(),
        "rule_version": ADHERENCE_RULE_VERSION,
        "due": totals["due"],
        "on_time": totals["on_time"],
        "late": totals["late"],
        "skipped": totals["skipped"],
        "missed": totals["missed"],
        "held": totals["held"],
        "adherence_pct": totals["adherence_pct"],
        "on_time_pct": totals["on_time_pct"],
        "food_due": food["due"],
        "food_on_time": food["on_time"],
        "food_late": food["late"],
        "food_missed": food["missed"],
        "food_timing_pct": totals["food_timing_pct"],
        "food_timing_deviations": food_deviations,
        "missed_24h": missed_24h,
        "high_alert_missed": totals["high_alert_missed"],
        "high_alert_missed_24h": high_alert_missed_24h,
        "adherence_alerts_open": alerts_open,
        "per_order": list(per_order.values()),
        "per_patient": list(per_patient.values()),
    }


def adherence_summary(conn: sqlite3.Connection) -> dict[str, float]:
    metrics = adherence_metrics(conn, days=7)
    return {
        "med_adherence_pct_7d": float(metrics["adherence_pct"]),
        "med_on_time_pct_7d": float(metrics["on_time_pct"]),
        "missed_doses_7d": float(metrics["missed"]),
        "missed_doses_24h": float(metrics["missed_24h"]),
        "high_alert_missed_doses_24h": float(metrics["high_alert_missed_24h"]),
        "food_timing_deviations_7d": float(metrics["food_timing_deviations"]),
        "adherence_alerts_open": float(metrics["adherence_alerts_open"]),
    }


def adherence_snapshot(conn: sqlite3.Connection, code: str | None = None) -> dict[str, Any]:
    return {
        "metrics": adherence_metrics(conn),
        "doses": list_doses(conn, code=code),
        "plans": plan_snapshot(conn, code=code),
    }


# ── Dose recording and plan control ─────────────────────────────────────────


def record_dose(
    conn: sqlite3.Connection,
    dose_id: int,
    action: str,
    actor: str,
    role: str,
    region_code: str = "SG",
    method: str = "staff_recorded",
    notes: str = "",
) -> dict[str, Any]:
    event = conn.execute("SELECT * FROM med_dose_events WHERE id = ?", (dose_id,)).fetchone()
    if not event:
        raise KeyError(f"Dose {dose_id} not found")
    action = (action or "").strip().lower()
    if action not in ("taken", "skipped", "held"):
        raise ValueError("action must be taken, skipped, or held")
    if event["status"] in ("taken", "skipped", "held"):
        raise ValueError(f"Dose already recorded as {event['status']}")
    if action == "held" and role not in ("clinician", "admin"):
        raise PermissionError("Only a clinician or admin can place a dose on hold")
    notes = (notes or "").strip()
    if action in ("skipped", "held") and not notes:
        raise ValueError("A reason is required when skipping or holding a dose")
    window_start = _parse_dt(event["window_start"])
    if action == "taken" and window_start and _local_now() < window_start:
        raise ValueError("This dose is not due yet; record it once its administration window opens")

    ts = now_iso()
    conn.execute(
        """UPDATE med_dose_events
           SET status = ?, taken_at = ?, confirmed_by = ?, confirmed_role = ?,
               confirmation_method = ?, notes = ?
           WHERE id = ?""",
        (
            action,
            ts if action == "taken" else None,
            actor,
            role,
            (method or "staff_recorded").strip(),
            notes,
            dose_id,
        ),
    )
    updated = conn.execute("SELECT * FROM med_dose_events WHERE id = ?", (dose_id,)).fetchone()
    timing = _timing_label(updated)
    append_audit(
        conn,
        actor=actor,
        role=role,
        action=f"medication_dose_{action}",
        resource_type="med_dose_event",
        resource_id=str(dose_id),
        region_code=region_code,
        detail={"code": event["code"], "order_uid": event["order_uid"], "timing": timing, "notes": notes},
    )
    conn.commit()

    if action == "skipped":
        plan = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (event["order_uid"],)).fetchone()
        if plan and plan["high_alert"]:
            _upsert_task(
                conn,
                event["code"],
                "adherence_review",
                "clinician",
                "high",
                f"High-alert dose skipped: {_med_name(conn, event['order_uid'])}",
                f"Patient/caregiver reported skipping a high-alert dose at {_format_local(event['scheduled_at'])}. "
                f"Reason recorded: {notes}. Review indication and adherence.",
                sla_hours=4,
            )
            conn.commit()

    return {
        "ok": True,
        "dose_id": dose_id,
        "status": action,
        "timing": timing,
        "taken_at": updated["taken_at"],
        "scheduled_at": event["scheduled_at"],
    }


def _med_name(conn: sqlite3.Connection, order_uid: str) -> str:
    row = conn.execute("SELECT medication_name FROM med_orders WHERE order_uid = ?", (order_uid,)).fetchone()
    return row["medication_name"] if row else order_uid


def pause_plan(
    conn: sqlite3.Connection,
    order_uid: str,
    reason: str,
    actor: str,
    role: str,
    region_code: str = "SG",
) -> dict[str, Any]:
    plan = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (order_uid,)).fetchone()
    if not plan:
        raise KeyError(f"Order {order_uid} has no administration plan")
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A pause reason is required")
    ts = now_iso()
    conn.execute(
        "UPDATE med_admin_plans SET status = 'paused', review_note = ?, updated_at = ? WHERE order_uid = ?",
        (reason, ts, order_uid),
    )
    conn.execute(
        """UPDATE med_dose_events SET status = 'held', notes = ?
           WHERE order_uid = ? AND status = 'scheduled' AND scheduled_at > ?""",
        (f"Plan paused: {reason}", order_uid, ts),
    )
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="medication_plan_paused",
        resource_type="med_order",
        resource_id=order_uid,
        region_code=region_code,
        detail={"reason": reason},
    )
    conn.commit()
    return {"ok": True, "order_uid": order_uid, "status": "paused", "reason": reason}


def resume_plan(
    conn: sqlite3.Connection,
    order_uid: str,
    actor: str,
    role: str,
    region_code: str = "SG",
) -> dict[str, Any]:
    plan = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (order_uid,)).fetchone()
    if not plan:
        raise KeyError(f"Order {order_uid} has no administration plan")
    if plan["needs_review"]:
        raise ValueError("Complete the administration plan before resuming")
    conn.execute(
        "UPDATE med_admin_plans SET status = 'active', review_note = '', updated_at = ? WHERE order_uid = ?",
        (now_iso(), order_uid),
    )
    # Remove only the future events that the pause itself placed on hold; keep
    # manually held doses and all historical records intact.
    conn.execute(
        """DELETE FROM med_dose_events
           WHERE order_uid = ? AND status = 'held' AND scheduled_at > ? AND notes LIKE 'Plan paused:%'""",
        (order_uid, now_iso()),
    )
    ensure_schedule(conn, order_uid=order_uid)
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="medication_plan_resumed",
        resource_type="med_order",
        resource_id=order_uid,
        region_code=region_code,
        detail={},
    )
    conn.commit()
    return {"ok": True, "order_uid": order_uid, "status": "active"}


# ── Escalation sweep ─────────────────────────────────────────────────────────


def _open_discrepancy(
    conn: sqlite3.Connection,
    code: str,
    order_uid: str | None,
    medication_name: str,
    discrepancy_type: str,
    severity: str,
    detail: str,
) -> bool:
    existing = conn.execute(
        """SELECT id FROM med_discrepancies
           WHERE code = ? AND medication_name = ? AND discrepancy_type = ? AND status = 'open'""",
        (code, medication_name, discrepancy_type),
    ).fetchone()
    if existing:
        conn.execute("UPDATE med_discrepancies SET detail = ?, severity = ? WHERE id = ?", (detail, severity, existing["id"]))
        return False
    conn.execute(
        """INSERT INTO med_discrepancies
           (code, order_uid, medication_name, discrepancy_type, severity, detail, status, owner_role, created_at)
           VALUES (?, ?, ?, ?, ?, ?, 'open', 'pharmacist', ?)""",
        (code, order_uid, medication_name, discrepancy_type, severity, detail, now_iso()),
    )
    return True


def run_adherence_sweep(
    conn: sqlite3.Connection,
    actor: str = "system_orchestrator",
    role: str = "coordinator",
    region_code: str = "SG",
) -> dict[str, Any]:
    """Extend schedules, mark overdue doses missed, and raise human review tasks."""
    scheduled = ensure_schedule(conn, days_ahead=3)
    now = _local_now()
    cutoff = _iso(now - timedelta(minutes=MARK_MISSED_GRACE_MINUTES))
    overdue = conn.execute(
        "SELECT * FROM med_dose_events WHERE status = 'scheduled' AND window_end < ?",
        (cutoff,),
    ).fetchall()
    if overdue:
        conn.execute(
            "UPDATE med_dose_events SET status = 'missed' WHERE status = 'scheduled' AND window_end < ?",
            (cutoff,),
        )

    high_alert_alerts = 0
    repeated_alerts = 0
    discrepancies = 0
    for event in overdue:
        plan = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (event["order_uid"],)).fetchone()
        if not plan:
            continue
        med = _med_name(conn, event["order_uid"])
        recent = conn.execute(
            """SELECT status FROM med_dose_events
               WHERE order_uid = ? AND window_end <= ? AND id != ?
               ORDER BY scheduled_at DESC LIMIT 5""",
            (event["order_uid"], _iso(now), event["id"]),
        ).fetchall()
        streak = 1
        for item in recent:
            if item["status"] == "missed":
                streak += 1
            else:
                break

        if plan["high_alert"]:
            high_alert_alerts += 1
            created = _upsert_task(
                conn,
                event["code"],
                "high_alert_dose_missed",
                "clinician",
                "critical",
                f"High-alert dose missed: {med} ({_format_local(event['scheduled_at'])})",
                (
                    f"{med} {plan['dose_amount']} {plan['dose_unit']} was due at "
                    f"{_format_local(event['scheduled_at'])} ({event['slot_label']}) and has no recorded "
                    f"administration. Consecutive missed doses: {streak}. Verify patient status and the "
                    "reason, then document the clinical decision."
                ),
                sla_hours=1,
            )
            discrepancies += 1 if _open_discrepancy(
                conn,
                event["code"],
                event["order_uid"],
                med,
                "dose_missed",
                "high",
                f"High-alert dose due {_format_local(event['scheduled_at'])} ({event['slot_label']}) has no recorded administration.",
            ) else 0
            if created:
                high_alert_alerts += 0
        elif streak >= 2:
            repeated_alerts += 1
            _upsert_task(
                conn,
                event["code"],
                "adherence_review",
                "coordinator",
                "high",
                f"Repeated missed doses: {med}",
                (
                    f"{med} has been missed {streak} times in a row, most recently at "
                    f"{_format_local(event['scheduled_at'])} ({event['slot_label']}). Contact the patient/caregiver, "
                    "check supply and side effects, and document the adherence plan."
                ),
                sla_hours=8,
            )
            discrepancies += 1 if _open_discrepancy(
                conn,
                event["code"],
                event["order_uid"],
                med,
                "repeated_missed_doses",
                "high",
                f"{streak} consecutive missed doses, most recently {_format_local(event['scheduled_at'])} ({event['slot_label']}).",
            ) else 0

    # Repeated skips in the last 7 days.
    week_ago = _iso(now - timedelta(days=7))
    skipped = conn.execute(
        """SELECT order_uid, code, COUNT(*) AS c FROM med_dose_events
           WHERE status = 'skipped' AND window_end >= ? GROUP BY order_uid, code HAVING c >= 2""",
        (week_ago,),
    ).fetchall()
    for row in skipped:
        med = _med_name(conn, row["order_uid"])
        _upsert_task(
            conn,
            row["code"],
            "adherence_review",
            "coordinator",
            "medium",
            f"Repeated skipped doses: {med}",
            f"{med} was recorded as skipped {row['c']} times in the last 7 days. Review barriers (cost, side effects, supply, understanding).",
            sla_hours=24,
        )
        discrepancies += 1 if _open_discrepancy(
            conn,
            row["code"],
            row["order_uid"],
            med,
            "dose_skipped",
            "medium",
            f"{row['c']} skipped doses recorded in the last 7 days.",
        ) else 0

    # Food-timing deviations for food-related medicines.
    deviations = conn.execute(
        """SELECT e.order_uid, e.code, o.medication_name, COUNT(*) AS c
           FROM med_dose_events e
           JOIN med_admin_plans p ON p.order_uid = e.order_uid
           JOIN med_orders o ON o.order_uid = e.order_uid
           WHERE e.status = 'taken' AND e.window_end >= ?
             AND p.food_relation IN ('before_food','with_food','after_food','empty_stomach')
             AND (e.taken_at < e.window_start OR e.taken_at > e.window_end)
           GROUP BY e.order_uid, e.code, o.medication_name HAVING c >= 2""",
        (week_ago,),
    ).fetchall()
    food_alerts = 0
    for row in deviations:
        food_alerts += 1
        _upsert_task(
            conn,
            row["code"],
            "food_timing_counselling",
            "pharmacist",
            "medium",
            f"Food-timing counselling: {row['medication_name']}",
            (
                f"{row['medication_name']} was taken outside the prescribed food window on {row['c']} occasions "
                "in the last 7 days. Re-counsel on before/after-food timing and confirm understanding."
            ),
            sla_hours=24,
        )
        discrepancies += 1 if _open_discrepancy(
            conn,
            row["code"],
            row["order_uid"],
            row["medication_name"],
            "food_timing_deviation",
            "medium",
            f"{row['c']} doses taken outside the prescribed food window in the last 7 days.",
        ) else 0

    # Refill risk from structured days supply and the latest dispense.
    refills = conn.execute(
        """SELECT p.order_uid, p.code, p.days_supply, o.medication_name, d.last_dispensed
           FROM med_admin_plans p
           JOIN med_orders o ON o.order_uid = p.order_uid
           JOIN (SELECT order_uid, MAX(dispensed_at) AS last_dispensed FROM med_dispenses GROUP BY order_uid) d
             ON d.order_uid = p.order_uid
           WHERE p.status = 'active' AND p.days_supply IS NOT NULL AND p.days_supply > 0
             AND o.status = 'active'"""
    ).fetchall()
    refill_alerts = 0
    refill_requests_created = 0
    for row in refills:
        dispensed = _parse_dt(row["last_dispensed"])
        if not dispensed:
            continue
        run_out = dispensed.astimezone() + timedelta(days=int(row["days_supply"]))
        days_left = (run_out - now).days
        if days_left <= REFILL_WARN_DAYS:
            refill_alerts += 1
            task_title = f"Refill due: {row['medication_name']} ({row['code']})"
            detail = (
                f"Structured supply covers {row['days_supply']} days from the last dispense "
                f"({_format_local(row['last_dispensed'])}). Estimated days left: {max(0, days_left)}. "
                "Confirm remaining stock and arrange refill before interruption. "
                "This is a review prompt only; do not dispense/refill without pharmacist/clinician review."
            )
            _upsert_task(
                conn,
                row["code"],
                "refill_due",
                "pharmacist",
                "high" if days_left <= 2 else "medium",
                task_title,
                detail,
                sla_hours=24,
            )
            existing_request = conn.execute(
                """SELECT request_uid FROM patient_requests
                   WHERE code = ? AND request_type = 'refill' AND order_uid = ?
                     AND status IN ('submitted', 'acknowledged', 'scheduled') LIMIT 1""",
                (row["code"], row["order_uid"]),
            ).fetchone()
            if not existing_request:
                request_uid = f"REQ-AUTO-{uuid.uuid4().hex[:10].upper()}"
                task_uid_row = conn.execute(
                    """SELECT task_uid FROM review_tasks
                       WHERE code = ? AND task_type = 'refill_due' AND title = ? AND status = 'open'
                       ORDER BY id DESC LIMIT 1""",
                    (row["code"], task_title),
                ).fetchone()
                ts = now_iso()
                conn.execute(
                    """INSERT INTO patient_requests
                       (request_uid, code, request_type, order_uid, status, requested_for, preferred_window, mode,
                        reason, resolution_note, task_uid, created_at, updated_at)
                       VALUES (?, ?, 'refill', ?, 'submitted', NULL, 'any', 'in_person', ?, '', ?, ?, ?)""",
                    (
                        request_uid,
                        row["code"],
                        row["order_uid"],
                        f"System-generated refill review request: estimated {max(0, days_left)} day(s) left. Human review required before any refill/dispense.",
                        task_uid_row["task_uid"] if task_uid_row else None,
                        ts,
                        ts,
                    ),
                )
                refill_requests_created += 1

    totals = {
        "doses_scheduled": scheduled,
        "doses_marked_missed": len(overdue),
        "high_alert_alerts": high_alert_alerts,
        "repeated_miss_alerts": repeated_alerts,
        "food_timing_alerts": food_alerts,
        "refill_alerts": refill_alerts,
        "refill_requests_created": refill_requests_created,
        "discrepancies_created": discrepancies,
    }
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="medication_adherence_sweep",
        resource_type="site",
        resource_id=region_code,
        region_code=region_code,
        detail=totals,
    )
    conn.commit()
    return totals


def instruction_card(conn: sqlite3.Connection, order_uid: str) -> dict[str, Any]:
    plan = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (order_uid,)).fetchone()
    if not plan:
        raise KeyError(f"Order {order_uid} has no administration plan")
    order = conn.execute("SELECT * FROM med_orders WHERE order_uid = ?", (order_uid,)).fetchone()
    upcoming = conn.execute(
        """SELECT scheduled_at, slot_label, window_start, window_end, status
           FROM med_dose_events WHERE order_uid = ? AND window_end >= ?
           ORDER BY scheduled_at ASC LIMIT 5""",
        (order_uid, now_iso()),
    ).fetchall()
    instruction = build_instruction(plan, order)
    next_times = [_format_local(row["scheduled_at"]) for row in upcoming]
    read_aloud = f"Medicine {order['medication_name']}. {instruction}"
    if next_times:
        read_aloud += " Next doses: " + ", ".join(next_times) + "."
    return {
        "order_uid": order_uid,
        "code": order["code"],
        "medication_name": order["medication_name"],
        "dose": f"{plan['dose_amount']} {plan['dose_unit']}".strip() or order["dose"],
        "route": plan["route"],
        "food_relation": plan["food_relation"],
        "frequency": order["frequency"],
        "frequency_code": plan["frequency_code"],
        "times": json.loads(plan["times_json"] or "[]"),
        "high_alert": bool(plan["high_alert"]),
        "duration_days": plan["duration_days"],
        "needs_review": bool(plan["needs_review"]),
        "instruction": instruction,
        "read_aloud": read_aloud,
        "next_doses": [
            {
                "scheduled_at": row["scheduled_at"],
                "local": _format_local(row["scheduled_at"]),
                "slot": row["slot_label"],
                "status": row["status"],
            }
            for row in upcoming
        ],
        "safety_note": (
            "This card describes the signed prescription. It does not replace the label, the pharmacist's "
            "counselling, or the prescriber's instructions. Report side effects or confusion before changing any dose."
        ),
    }
