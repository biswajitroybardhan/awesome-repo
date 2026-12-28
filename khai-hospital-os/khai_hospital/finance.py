"""G-13 / G-22 — PHI-free TCO/ROI planning model and board oversight dashboard.

Honest boundary:
- All financial inputs are **operator-supplied assumptions**. Outputs are a
  transparent scenario model for internal planning, NOT validated ROI, a
  guaranteed saving, a clinical outcome, or a board-approved business case.
- Savings are never derived from PHI, patient counts, individual clinician
  productivity, or clinical outcome claims. Costs stay fixed across scenarios;
  only the assumed realisation of savings varies.
- Stored scenarios and the board dashboard are strictly aggregate and PHI-free:
  no patient codes, no business-contact personal data, no payment secrets.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import uuid
from typing import Any

from .agents import compute_pilot_outcome_report
from .billing import PLANS
from .db import now_iso
from .security import append_audit

MODEL_VERSION = "tco-model-v1"
DISCLAIMER = (
    "Assumption-driven planning model only. All figures come from operator-entered "
    "inputs; no validated ROI, guaranteed savings, clinical outcome evidence, or "
    "board approval is implied. Financial and clinical sign-off remains with the "
    "buyer's named owners (G-13/G-22)."
)
BOARD_NOTICE = (
    "PHI-free aggregate oversight view combining modelled financial assumptions, "
    "operational pilot KPIs, and honest readiness evidence gaps. Not a clinical "
    "validation, tender certification, or board-approved business case."
)

# key: (min, max, label)
ASSUMPTION_BOUNDS: dict[str, tuple[float, float, str]] = {
    "beds": (10.0, 10000.0, "Hospital bed count"),
    "affected_staff_fte": (1.0, 5000.0, "Staff FTE in scope"),
    "loaded_hourly_cost_usd": (5.0, 500.0, "Loaded hourly staff cost (USD)"),
    "hours_saved_per_fte_per_week": (0.0, 20.0, "Assumed hours saved per FTE per week"),
    "weeks_per_year": (40.0, 52.0, "Working weeks per year"),
    "annual_licence_usd": (0.0, 50000000.0, "Annual licence fee (USD)"),
    "one_time_implementation_usd": (0.0, 50000000.0, "One-time implementation cost (USD)"),
    "annual_support_usd": (0.0, 50000000.0, "Annual support cost (USD)"),
    "baseline_annual_manual_cost_usd": (0.0, 50000000.0, "Current annual manual-process spend (USD)"),
    "avoided_manual_cost_pct": (0.0, 100.0, "Assumed avoided manual spend (%)"),
    "realisation_factor_pct": (0.0, 100.0, "Assumed realisation of modelled savings (%)"),
    "discount_rate_pct": (0.0, 30.0, "Annual discount rate (%)"),
    "horizon_years": (1.0, 10.0, "Evaluation horizon (years)"),
}

DEFAULT_ASSUMPTIONS: dict[str, float] = {
    "beds": 300,
    "affected_staff_fte": 20,
    "loaded_hourly_cost_usd": 45,
    "hours_saved_per_fte_per_week": 1.5,
    "weeks_per_year": 48,
    "annual_licence_usd": 60000,
    "one_time_implementation_usd": 30000,
    "annual_support_usd": 12000,
    "baseline_annual_manual_cost_usd": 150000,
    "avoided_manual_cost_pct": 10,
    "realisation_factor_pct": 60,
    "discount_rate_pct": 5,
    "horizon_years": 3,
}

# Scenario multiplier applies to assumed savings realisation only, never to costs.
SCENARIO_MULTIPLIERS: dict[str, float] = {
    "conservative": 0.5,
    "base": 1.0,
    "optimistic": 1.5,
}


class FinanceError(Exception):
    def __init__(self, message: str, *, code: str = "finance_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def normalise_assumptions(raw: dict[str, Any] | None) -> dict[str, float]:
    """Validate and coerce operator-supplied assumptions with strict bounds."""
    source = raw or {}
    unknown = set(source) - set(ASSUMPTION_BOUNDS) - {"plan_code"}
    if unknown:
        raise FinanceError(f"unknown assumption keys: {', '.join(sorted(unknown))}", code="unknown_assumption")
    out: dict[str, float] = {}
    for key, (lo, hi, _label) in ASSUMPTION_BOUNDS.items():
        value = source.get(key, DEFAULT_ASSUMPTIONS[key])
        try:
            num = float(value)
        except (TypeError, ValueError) as exc:
            raise FinanceError(f"invalid numeric assumption: {key}", code="invalid_assumption") from exc
        if num != num or num < lo or num > hi:  # NaN or out of bounds
            raise FinanceError(f"assumption out of bounds: {key}", code="assumption_out_of_bounds")
        out[key] = num
    plan_code = str(source.get("plan_code") or "").strip().upper()
    if plan_code and plan_code not in PLANS:
        raise FinanceError("unknown plan_code", code="unknown_plan_code")
    if plan_code:
        out["plan_code"] = plan_code  # type: ignore[assignment]
    return out  # type: ignore[return-value]


def assumption_catalog() -> dict[str, Any]:
    return {
        "model_version": MODEL_VERSION,
        "assumptions": [
            {"key": k, "label": label, "min": lo, "max": hi, "default": DEFAULT_ASSUMPTIONS[k]}
            for k, (lo, hi, label) in ASSUMPTION_BOUNDS.items()
        ],
        "scenario_multipliers_on_savings": SCENARIO_MULTIPLIERS,
        "available_plan_codes": sorted(PLANS),
        "disclaimer": DISCLAIMER,
        "phi_free": True,
    }


def _scenario_result(assumptions: dict[str, float], name: str, multiplier: float) -> dict[str, Any]:
    years = int(assumptions["horizon_years"])
    discount = assumptions["discount_rate_pct"] / 100.0
    realisation = min(1.0, (assumptions["realisation_factor_pct"] / 100.0) * multiplier)
    annual_staff_savings = (
        assumptions["affected_staff_fte"]
        * assumptions["hours_saved_per_fte_per_week"]
        * assumptions["weeks_per_year"]
        * assumptions["loaded_hourly_cost_usd"]
        * realisation
    )
    annual_manual_avoided = (
        assumptions["baseline_annual_manual_cost_usd"]
        * (assumptions["avoided_manual_cost_pct"] / 100.0)
        * min(1.0, multiplier)
    )
    annual_savings = round(annual_staff_savings + annual_manual_avoided, 2)
    recurring_cost = round(assumptions["annual_licence_usd"] + assumptions["annual_support_usd"], 2)
    one_time_cost = round(assumptions["one_time_implementation_usd"], 2)

    yearly: list[dict[str, Any]] = []
    cum_discounted_benefit = 0.0
    cum_discounted_cost = 0.0
    payback_months: float | None = None
    running_net = 0.0
    prev_running_net = 0.0
    for year in range(1, years + 1):
        cost = one_time_cost + recurring_cost if year == 1 else recurring_cost
        benefit = annual_savings
        factor = (1.0 + discount) ** (year - 1)
        disc_cost = round(cost / factor, 2)
        disc_benefit = round(benefit / factor, 2)
        disc_net = round(disc_benefit - disc_cost, 2)
        cum_discounted_benefit += disc_benefit
        cum_discounted_cost += disc_cost
        running_net += benefit - cost
        if payback_months is None and running_net >= 0 and (benefit - cost) > 0:
            # Linear interpolation within the year when payback is reached mid-year.
            gap = prev_running_net
            gain = benefit - cost
            payback_months = round(((year - 1) + (-gap / gain)) * 12, 1)
        prev_running_net = running_net
        yearly.append({
            "year": year,
            "assumed_cost_usd": round(cost, 2),
            "assumed_benefit_usd": round(benefit, 2),
            "net_benefit_usd": round(benefit - cost, 2),
            "discounted_cost_usd": disc_cost,
            "discounted_benefit_usd": disc_benefit,
            "discounted_net_usd": disc_net,
        })
    total_cost = round(cum_discounted_cost, 2)
    total_benefit = round(cum_discounted_benefit, 2)
    total_net = round(total_benefit - total_cost, 2)
    roi_pct = round((total_net / total_cost) * 100, 1) if total_cost > 0 else None
    return {
        "scenario": name,
        "effective_savings_realisation_pct": round(realisation * 100, 1),
        "annual_staff_time_savings_usd": round(annual_staff_savings, 2),
        "annual_manual_cost_avoidance_usd": round(annual_manual_avoided, 2),
        "annual_recurring_cost_usd": recurring_cost,
        "one_time_implementation_cost_usd": one_time_cost,
        "total_discounted_cost_usd": total_cost,
        "total_discounted_benefit_usd": total_benefit,
        "total_discounted_net_usd": total_net,
        "roi_pct": roi_pct,
        "benefit_cost_ratio": round(total_benefit / total_cost, 2) if total_cost > 0 else None,
        "payback_months": payback_months,
        "yearly": yearly,
    }


def compute_tco_roi(raw_assumptions: dict[str, Any] | None = None) -> dict[str, Any]:
    assumptions = normalise_assumptions(raw_assumptions)
    scenarios = {
        name: _scenario_result(assumptions, name, mult)
        for name, mult in SCENARIO_MULTIPLIERS.items()
    }
    return {
        "model_version": MODEL_VERSION,
        "generated_at": now_iso(),
        "assumptions": assumptions,
        "scenarios": scenarios,
        "phi_free": True,
        "disclaimer": DISCLAIMER,
        "caveats": [
            "All savings are user-supplied assumptions, not measured or guaranteed outcomes.",
            "Excludes hardware, networking, downtime, training backfill, currency FX and tax unless added to the inputs.",
            "No clinical outcome, mortality, readmission, or length-of-stay benefit is claimed.",
            "No PHI, patient-derived payload, or individual clinician ranking is used.",
        ],
    }


def save_tco_scenario(
    conn: sqlite3.Connection,
    *,
    label: str,
    assumptions: dict[str, Any] | None,
    created_by: str,
    region_code: str = "GLOBAL",
) -> dict[str, Any]:
    clean_label = str(label or "").strip()[:120]
    if len(clean_label) < 3:
        raise FinanceError("label must be at least 3 characters", code="invalid_label")
    result = compute_tco_roi(assumptions)
    uid = f"TCO-{uuid.uuid4().hex[:10].upper()}"
    ts = result["generated_at"]
    summary = {
        k: {
            key: v
            for key, v in sc.items()
            if key != "yearly"
        }
        for k, sc in result["scenarios"].items()
    }
    conn.execute(
        """INSERT INTO tco_scenarios
           (scenario_uid, label, model_version, assumptions_json, summary_json, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            uid,
            clean_label,
            MODEL_VERSION,
            json.dumps(result["assumptions"], sort_keys=True, separators=(",", ":")),
            json.dumps(summary, sort_keys=True, separators=(",", ":")),
            created_by,
            ts,
        ),
    )
    append_audit(
        conn,
        actor=created_by,
        role="admin",
        action="tco_scenario_saved",
        resource_type="tco_scenario",
        resource_id=uid,
        region_code=region_code,
        detail={
            "label": clean_label,
            "model_version": MODEL_VERSION,
            "horizon_years": result["assumptions"]["horizon_years"],
            "base_roi_pct": summary["base"]["roi_pct"],
            "phi_free": True,
        },
    )
    return {
        "scenario_uid": uid,
        "label": clean_label,
        "model_version": MODEL_VERSION,
        "assumptions": result["assumptions"],
        "summary": summary,
        "created_by": created_by,
        "created_at": ts,
        "phi_free": True,
        "disclaimer": DISCLAIMER,
    }


def list_tco_scenarios(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT scenario_uid, label, model_version, assumptions_json, summary_json, created_by, created_at "
        "FROM tco_scenarios ORDER BY created_at DESC"
    ).fetchall()
    return [
        {
            "scenario_uid": r["scenario_uid"],
            "label": r["label"],
            "model_version": r["model_version"],
            "assumptions": json.loads(r["assumptions_json"]),
            "summary": json.loads(r["summary_json"]),
            "created_by": r["created_by"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def get_tco_scenario(conn: sqlite3.Connection, scenario_uid: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM tco_scenarios WHERE scenario_uid = ?", (scenario_uid,)).fetchone()
    if not row:
        return None
    return {
        "scenario_uid": row["scenario_uid"],
        "label": row["label"],
        "model_version": row["model_version"],
        "assumptions": json.loads(row["assumptions_json"]),
        "summary": json.loads(row["summary_json"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "phi_free": True,
        "disclaimer": DISCLAIMER,
    }


def tco_scenarios_csv(scenarios: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["scenario_uid", "label", "model_version", "scenario", "metric", "value", "created_at"])
    for s in scenarios:
        for name, summary in (s.get("summary") or {}).items():
            for metric, value in summary.items():
                w.writerow([s["scenario_uid"], s["label"], s["model_version"], name, metric, value, s["created_at"]])
        w.writerow([s["scenario_uid"], s["label"], s["model_version"], "notice", "disclaimer", DISCLAIMER, s["created_at"]])
    return out.getvalue()


def compute_board_dashboard(conn: sqlite3.Connection, cfg: dict[str, Any]) -> dict[str, Any]:
    """PHI-free board oversight view: financial model + operational KPIs + honest gaps."""
    from .continuity import get_active_outage
    from .institutional_crm import crm_hierarchy_report
    from .onboarding import onboarding_summary
    from .sales import compute_buyer_readiness

    readiness = compute_buyer_readiness(conn, cfg)
    pilot = compute_pilot_outcome_report(conn)
    scenarios = list_tco_scenarios(conn)
    crm = crm_hierarchy_report(conn)
    onboarding = onboarding_summary(conn)
    lead_rows = conn.execute("SELECT status, COUNT(*) AS n FROM sales_leads GROUP BY status").fetchall()
    sub = conn.execute(
        "SELECT plan_code, status, monthly_amount, currency FROM subscriptions WHERE active = 1 ORDER BY id DESC LIMIT 1"
    ).fetchone()
    active_outage = get_active_outage(conn)
    gaps = [
        {"id": g["id"], "label": g["label"], "status": g["status"]}
        for g in readiness["evidence_gaps"]
    ]
    return {
        "generated_at": now_iso(),
        "phi_free": True,
        "notice": BOARD_NOTICE,
        "financial_model": {
            "model_version": MODEL_VERSION,
            "saved_scenario_count": len(scenarios),
            "latest_scenario": scenarios[0] if scenarios else None,
            "assumption_catalog_keys": sorted(ASSUMPTION_BOUNDS),
            "disclaimer": DISCLAIMER,
        },
        "operational_pilot_kpis": {
            "cohort_size": pilot["cohort_size"],
            "kpis": pilot["kpis"],
            "pilot_targets": pilot["pilot_targets"],
            "note": "De-identified appliance-wide operational counts; not clinical outcome validation.",
        },
        "readiness": {
            "score": readiness["readiness_score"],
            "evidence_summary": readiness["evidence_summary"],
            "evidence_gaps": gaps,
            "audit_chain": readiness["audit_chain"],
        },
        "commercial": {
            "pipeline_total": sum(r["n"] for r in lead_rows),
            "pipeline_by_status": {r["status"]: r["n"] for r in lead_rows},
            "active_subscription": {
                "plan_code": sub["plan_code"],
                "status": sub["status"],
                "monthly_amount": sub["monthly_amount"],
                "currency": sub["currency"],
            } if sub else None,
            "note": "Business-contact pipeline only; no PHI or patient-derived data.",
            "institutional_crm": {
                "accounts_total": crm["accounts_total"],
                "accounts_by_type": crm["accounts_by_type"],
                "programmes_total": crm["programmes_total"],
                "programmes_by_stage": crm["programmes_by_stage"],
                "linked_leads_total": crm["linked_leads_total"],
                "note": "Institutional account hierarchy and programme stages only; no personal contact details or PHI.",
            },
        },
        "operational_posture": {
            "shadow_mode": bool(cfg.get("SHADOW_MODE")),
            "outage_active": bool(active_outage),
            "clinical_actions_auto_replayed": 0,
            "onboarding_and_training": onboarding,
        },
        "governance_reminders": [
            "No autonomous prescribing, dispensing, diagnosing, or booking is enabled.",
            "Readiness evidence_gaps remain authoritative; modelled ROI and docs do not promote any gap.",
            "Named human owners, independent assurance, live SSO/SCIM, DR drill and 30–60 day shadow data remain external.",
        ],
    }
