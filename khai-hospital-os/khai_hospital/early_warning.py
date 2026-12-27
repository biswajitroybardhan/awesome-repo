"""NEWS2 early-warning scoring and sepsis screening prompts.

This module implements the publicly documented National Early Warning Score
(NEWS2) aggregation pattern and a deterministic sepsis *screening prompt*.
It is decision support only: every alert is a proposal/task that must be
reviewed by a clinician. It is not a diagnosis and not a standalone device.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .agents import _upsert_proposal, _upsert_task
from .db import now_iso
from .security import append_audit

RULE_VERSION = "news2-r1"

# LOINC codes commonly emitted by HIS/LIS/vital-sign integrations.
_LOINC = {
    "resp_rate": {"9279-1"},
    "spo2": {"2708-6", "59408-5"},
    "systolic": {"8480-6"},
    "pulse": {"8867-4"},
    "temperature": {"8310-5"},
    "consciousness": {"67775-7"},
}

_KEYWORDS = {
    "resp_rate": ("respiratory rate", "resp rate", "respiration"),
    "spo2": ("oxygen saturation", "spo2", "o2 saturation", "o2 sat"),
    "systolic": ("systolic blood pressure", "systolic bp", "sbp"),
    "pulse": ("heart rate", "pulse"),
    "temperature": ("body temperature", "temperature", "temp"),
    "consciousness": ("level of consciousness", "consciousness", "acvpu", "alert"),
}

PARAM_LABELS = {
    "resp_rate": "Respiration rate",
    "spo2": "SpO2 (Scale 1)",
    "systolic": "Systolic blood pressure",
    "pulse": "Pulse",
    "temperature": "Temperature",
    "consciousness": "Consciousness (ACVPU)",
}

PARAM_UNITS = {
    "resp_rate": "/min",
    "spo2": "%",
    "systolic": "mm[Hg]",
    "pulse": "/min",
    "temperature": "Cel",
    "consciousness": "",
}


def _to_float(value_num: Any, value_text: Any) -> float | None:
    if value_num is not None:
        try:
            return float(value_num)
        except (TypeError, ValueError):
            return None
    try:
        return float(str(value_text).strip())
    except (TypeError, ValueError):
        return None


def _acvpu(value_text: Any) -> str | None:
    text = str(value_text or "").strip().upper()
    if not text:
        return None
    if text.startswith("A") or text in ("0", "ALERT"):
        return "A"
    for letter in ("C", "V", "P", "U"):
        if text.startswith(letter):
            return letter
    return None


def _match_parameter(row: sqlite3.Row) -> str | None:
    loinc = str(row["loinc_code"] or "").strip()
    for param, codes in _LOINC.items():
        if loinc in codes:
            return param
    display = str(row["display"] or "").lower()
    for param, words in _KEYWORDS.items():
        if any(word in display for word in words):
            return param
    return None


def extract_latest_vitals(rows: list[sqlite3.Row]) -> dict[str, dict[str, Any]]:
    """Return the most recent value for each NEWS2 parameter present in rows."""
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:  # Caller supplies newest-first rows.
        param = _match_parameter(row)
        if not param or param in latest:
            continue
        if param == "consciousness":
            value: Any = _acvpu(row["value_text"])
            if not value:
                continue
        else:
            value = _to_float(row["value_num"], row["value_text"])
            if value is None:
                continue
        latest[param] = {
            "value": value,
            "unit": PARAM_UNITS.get(param, ""),
            "observed_at": row["observed_at"],
            "observation_id": row["id"],
            "source": row["source"],
        }
    return latest


def _points_resp_rate(value: float) -> int:
    if value <= 8:
        return 3
    if value <= 11:
        return 1
    if value <= 20:
        return 0
    if value <= 24:
        return 2
    return 3


def _points_spo2(value: float) -> int:
    if value <= 91:
        return 3
    if value <= 93:
        return 2
    if value <= 95:
        return 1
    return 0


def _points_systolic(value: float) -> int:
    if value <= 90:
        return 3
    if value <= 100:
        return 2
    if value <= 110:
        return 1
    if value <= 219:
        return 0
    return 3


def _points_pulse(value: float) -> int:
    if value <= 40:
        return 3
    if value <= 50:
        return 1
    if value <= 90:
        return 0
    if value <= 110:
        return 1
    if value <= 130:
        return 2
    return 3


def _points_temperature(value: float) -> int:
    if value <= 35.0:
        return 3
    if value <= 36.0:
        return 1
    if value <= 38.0:
        return 0
    if value <= 39.0:
        return 1
    return 2


def _points_consciousness(value: str) -> int:
    return 0 if value == "A" else 3


_SCORERS = {
    "resp_rate": _points_resp_rate,
    "spo2": _points_spo2,
    "systolic": _points_systolic,
    "pulse": _points_pulse,
    "temperature": _points_temperature,
    "consciousness": _points_consciousness,
}


def score_vitals(vitals: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Aggregate NEWS2 points, risk band, and sepsis screening flags."""
    components: list[dict[str, Any]] = []
    total = 0
    any_three = False
    missing: list[str] = []
    for param in PARAM_LABELS:
        entry = vitals.get(param)
        if not entry:
            missing.append(param)
            continue
        value = entry["value"]
        points = _SCORERS[param](value)
        total += points
        any_three = any_three or points == 3
        components.append(
            {
                "parameter": param,
                "label": PARAM_LABELS[param],
                "value": value,
                "unit": entry.get("unit", ""),
                "points": points,
                "observed_at": entry.get("observed_at"),
                "observation_id": entry.get("observation_id"),
            }
        )

    if total >= 7:
        risk_level, risk_label = "high", "High risk — urgent senior review"
    elif total >= 5:
        risk_level, risk_label = "medium", "Medium risk — urgent ward review"
    elif any_three:
        risk_level, risk_label = "low_medium", "Low-medium risk — single red parameter"
    else:
        risk_level, risk_label = "low", "Low risk — routine monitoring"

    systolic = vitals.get("systolic", {}).get("value")
    resp_rate = vitals.get("resp_rate", {}).get("value")
    pulse = vitals.get("pulse", {}).get("value")
    temperature = vitals.get("temperature", {}).get("value")

    red_flags: list[str] = []
    if systolic is not None and systolic <= 90:
        red_flags.append("systolic_blood_pressure_90_or_less")
    if resp_rate is not None and resp_rate >= 25:
        red_flags.append("respiratory_rate_25_or_more")
    if pulse is not None and pulse >= 130:
        red_flags.append("pulse_130_or_more")
    if total >= 7:
        red_flags.append("news2_7_or_more")

    infection_suspected = temperature is not None and (temperature >= 38.0 or temperature < 36.0)
    sepsis_concern = bool(red_flags) and (infection_suspected or total >= 7)

    return {
        "news2_score": total,
        "risk_level": risk_level,
        "risk_label": risk_label,
        "any_parameter_three": any_three,
        "complete": not missing,
        "missing_parameters": missing,
        "components": components,
        "sepsis": {
            "infection_suspected": bool(infection_suspected),
            "red_flags": red_flags,
            "concern": sepsis_concern,
            "note": (
                "Deterministic screening prompt only. Suspected sepsis requires immediate clinician "
                "assessment, cultures, and the local sepsis bundle."
            ),
        },
        "rule_version": RULE_VERSION,
    }


def assess_rows(code: str, rows: list[sqlite3.Row]) -> dict[str, Any]:
    vitals = extract_latest_vitals(rows)
    result = score_vitals(vitals)
    result.update(
        {
            "code": code,
            "assessed_at": now_iso(),
            "vitals": {
                param: {
                    "value": entry["value"],
                    "unit": entry.get("unit", ""),
                    "observed_at": entry.get("observed_at"),
                }
                for param, entry in vitals.items()
            },
        }
    )
    return result


def assess_patient(conn: sqlite3.Connection, code: str) -> dict[str, Any]:
    code = code.upper()
    if not conn.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
        raise KeyError(f"Patient {code} not found")
    rows = conn.execute(
        "SELECT * FROM observations WHERE code = ? ORDER BY observed_at DESC, id DESC LIMIT 200",
        (code,),
    ).fetchall()
    return assess_rows(code, rows)


def cohort_ews_summary(
    conn: sqlite3.Connection,
    site_scope: tuple[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Compact cohort-level deterioration summary using batched observation lookup."""
    if site_scope:
        from .tenancy import qualify_site_clause

        site_where = qualify_site_clause(site_scope[0])
        codes = [
            r["code"]
            for r in conn.execute(
                f"SELECT code FROM patients p WHERE {site_where} ORDER BY code",
                site_scope[1],
            ).fetchall()
        ]
        obs_rows = conn.execute(
            f"""SELECT o.code, o.source, o.loinc_code, o.display, o.value_num, o.value_text, o.unit, o.observed_at, o.id
                FROM observations o
                JOIN patients p ON p.code = o.code
                WHERE {site_where}
                ORDER BY o.code, o.observed_at DESC, o.id DESC""",
            site_scope[1],
        ).fetchall()
    else:
        codes = [r["code"] for r in conn.execute("SELECT code FROM patients ORDER BY code").fetchall()]
        obs_rows = conn.execute(
            """SELECT code, source, loinc_code, display, value_num, value_text, unit, observed_at, id
               FROM observations
               ORDER BY code, observed_at DESC, id DESC"""
        ).fetchall()

    obs_by_code: dict[str, list[sqlite3.Row]] = {}
    for row in obs_rows:
        bucket = obs_by_code.setdefault(row["code"], [])
        if len(bucket) < 200:
            bucket.append(row)

    counts = {"low": 0, "low_medium": 0, "medium": 0, "high": 0}
    sepsis_concerns = 0
    incomplete = 0
    for code in codes:
        res = assess_rows(code, obs_by_code.get(code, []))
        counts[res["risk_level"]] = counts.get(res["risk_level"], 0) + 1
        sepsis_concerns += 1 if res["sepsis"]["concern"] else 0
        incomplete += 0 if res["complete"] else 1
    return {
        "patients_assessed": len(codes),
        "risk_counts": counts,
        "high_risk_patients": counts["high"],
        "medium_or_higher_patients": counts["medium"] + counts["high"],
        "sepsis_concerns": sepsis_concerns,
        "incomplete_vitals_patients": incomplete,
        "rule_version": RULE_VERSION,
    }


def run_early_warning_agent(
    conn: sqlite3.Connection,
    code: str,
    actor: str = "system_orchestrator",
    role: str = "clinician",
    region_code: str = "SG",
) -> dict[str, Any]:
    """Persist a NEWS2 assessment and raise human-review tasks when risk is elevated."""
    res = assess_patient(conn, code)
    conn.execute(
        """INSERT INTO ews_assessments
           (code, news2_score, risk_level, sepsis_concern, parameters_json, assessed_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            res["code"],
            res["news2_score"],
            res["risk_level"],
            1 if res["sepsis"]["concern"] else 0,
            json.dumps({"components": res["components"], "sepsis": res["sepsis"], "missing": res["missing_parameters"]}),
            res["assessed_at"],
        ),
    )

    component_txt = ", ".join(
        f"{c['label']}={c['value']}{c['unit']} (+{c['points']})" for c in res["components"]
    ) or "no scored vitals available"
    missing_txt = ", ".join(PARAM_LABELS[p] for p in res["missing_parameters"]) or "none"
    sepsis_txt = ", ".join(res["sepsis"]["red_flags"]) or "none"

    tasks_created = 0
    proposals_created = 0
    risk = res["risk_level"]
    if risk in ("high", "medium", "low_medium"):
        priority = "critical" if risk == "high" else ("high" if risk == "medium" else "medium")
        owner = "clinician"
        sla = 1 if risk == "high" else (4 if risk == "medium" else 8)
        created = _upsert_task(
            conn,
            code=res["code"],
            task_type="deterioration_review",
            owner_role=owner,
            priority=priority,
            title=f"NEWS2 {res['news2_score']} — {res['risk_label']}",
            detail=(
                f"NEWS2={res['news2_score']} ({risk}). Components: {component_txt}. "
                f"Missing parameters: {missing_txt}. Sepsis red flags: {sepsis_txt}. "
                "Clinician review and escalation decision required."
            ),
            sla_hours=sla,
        )
        tasks_created += 1 if created else 0
        if risk in ("high", "medium"):
            created_prop = _upsert_proposal(
                conn,
                code=res["code"],
                agent_name="Early Warning & Sepsis Agent",
                rule_version=RULE_VERSION,
                category="deterioration",
                priority=priority,
                title=f"Deterioration alert: NEWS2 {res['news2_score']} ({risk})",
                rationale=(
                    f"Deterministic NEWS2 aggregation scored {res['news2_score']} from {len(res['components'])} "
                    f"measured parameters. Sepsis screening concern: {res['sepsis']['concern']}."
                ),
                evidence=[c for c in res["components"]],
                confidence_note="Rule-based score; requires clinician assessment. Not a diagnosis.",
            )
            proposals_created += 1 if created_prop else 0

    append_audit(
        conn,
        actor=actor,
        role=role,
        action="early_warning_assessed",
        resource_type="patient",
        resource_id=res["code"],
        region_code=region_code,
        detail={
            "news2_score": res["news2_score"],
            "risk_level": risk,
            "sepsis_concern": res["sepsis"]["concern"],
            "tasks_created": tasks_created,
        },
    )
    res.update({"tasks_created": tasks_created, "proposals_created": proposals_created})
    return res
