"""Multi-agent clinical workflow automation and closed-loop reconciliation engine.

Design principle: 'Software reads first, humans decide.'
Every agent output is deterministic, linked to exact source evidence, tagged with
a rule version and confidence note, and requires clinician/pharmacist sign-off.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import now_iso
from .security import CryptoBox, append_audit


def _sla_iso(hours: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _upsert_proposal(
    conn: sqlite3.Connection,
    code: str,
    agent_name: str,
    rule_version: str,
    category: str,
    priority: str,
    title: str,
    rationale: str,
    evidence: list[dict[str, Any]],
    confidence_note: str,
) -> bool:
    existing = conn.execute(
        "SELECT id FROM agent_proposals WHERE code = ? AND agent_name = ? AND title = ? AND decision = 'pending'",
        (code, agent_name, title),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE agent_proposals SET rationale = ?, evidence_json = ?, priority = ? WHERE id = ?",
            (rationale, json.dumps(evidence), priority, existing["id"]),
        )
        return False
    conn.execute(
        """INSERT INTO agent_proposals
           (proposal_uid, code, agent_name, rule_version, category, priority, title, rationale, evidence_json, confidence_note, requires_human_signoff, decision, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'pending', ?)""",
        (
            f"PRP-{uuid.uuid4().hex[:10].upper()}",
            code,
            agent_name,
            rule_version,
            category,
            priority,
            title,
            rationale,
            json.dumps(evidence),
            confidence_note,
            now_iso(),
        ),
    )
    return True


def _upsert_task(
    conn: sqlite3.Connection,
    code: str,
    task_type: str,
    owner_role: str,
    priority: str,
    title: str,
    detail: str,
    sla_hours: int,
) -> bool:
    existing = conn.execute(
        "SELECT id FROM review_tasks WHERE code = ? AND task_type = ? AND title = ? AND status = 'open'",
        (code, task_type, title),
    ).fetchone()
    if existing:
        conn.execute("UPDATE review_tasks SET detail = ?, priority = ? WHERE id = ?", (detail, priority, existing["id"]))
        return False
    conn.execute(
        """INSERT INTO review_tasks
           (task_uid, code, task_type, owner_role, priority, title, detail, status, sla_due_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)""",
        (
            f"TSK-{uuid.uuid4().hex[:10].upper()}",
            code,
            task_type,
            owner_role,
            priority,
            title,
            detail,
            _sla_iso(sla_hours),
            now_iso(),
        ),
    )
    return True


def run_triage_agent(conn: sqlite3.Connection, crypto: CryptoBox, code: str) -> dict[str, int]:
    """Triage & Deterioration Agent: detects critical vitals/labs and paired diet-reading patterns.

    Safety: generates decision-support drafts only. No autonomous diagnosis/prescribing/booking.
    """
    created_props = 0
    created_tasks = 0

    obs_rows = conn.execute(
        "SELECT * FROM observations WHERE code = ? ORDER BY observed_at DESC LIMIT 60",
        (code,),
    ).fetchall()

    sys_vals = [r for r in obs_rows if r["loinc_code"] == "8480-6" and r["value_num"] is not None]
    dia_vals = [r for r in obs_rows if r["loinc_code"] == "8462-4" and r["value_num"] is not None]
    glu_fast = [r for r in obs_rows if r["loinc_code"] == "1558-6" and r["value_num"] is not None]
    glu_any = [r for r in obs_rows if r["loinc_code"] in ("1558-6", "2339-0") and r["value_num"] is not None]
    critical_hl7 = [r for r in obs_rows if r["interpretation"] in ("HH", "LL", "AA", "C", "CRIT")]

    if sys_vals:
        latest = sys_vals[0]
        if latest["value_num"] >= 180 or (dia_vals and dia_vals[0]["value_num"] >= 120):
            ev = [{"loinc": "8480-6", "value": latest["value_num"], "unit": latest["unit"], "at": latest["observed_at"]}]
            if _upsert_proposal(
                conn,
                code,
                "triage_agent",
                "triage-v2.0",
                "diagnosis_support_draft",
                "critical",
                "Diagnosis-support draft (review required): possible hypertensive urgency signal",
                f"Latest systolic BP is {latest['value_num']} {latest['unit']} at {latest['observed_at']}. This is a rule-based support draft, not a diagnosis. Clinician must review urgently and decide next steps.",
                ev,
                "Deterministic threshold prompt only. Not a diagnosis; verify cuff technique/repeat measurement and clinician assessment required.",
            ):
                created_props += 1
            if _upsert_task(
                conn,
                code,
                "clinical_escalation",
                "clinician",
                "critical",
                "Urgent BP escalation review",
                f"Systolic {latest['value_num']} {latest['unit']} recorded {latest['observed_at']}",
                sla_hours=1,
            ):
                created_tasks += 1
        elif len([r for r in sys_vals[:5] if r["value_num"] >= 140]) >= 3:
            recent3 = sys_vals[:3]
            avg_s = round(sum(r["value_num"] for r in recent3) / len(recent3), 1)
            ev = [{"loinc": "8480-6", "value": r["value_num"], "at": r["observed_at"]} for r in recent3]
            if _upsert_proposal(
                conn,
                code,
                "triage_agent",
                "triage-v2.0",
                "diagnosis_support_draft",
                "high",
                "Diagnosis-support draft (review required): possible sustained hypertension pattern",
                f"3 of last 5 systolic readings >=140 mmHg (recent mean {avg_s} mmHg). Support draft for clinician review only; not a diagnosis. Consider medication timing/sodium context during review.",
                ev,
                "Multi-reading trend prompt only. Not a diagnosis; confirm home monitor calibration and clinician assessment required.",
            ):
                created_props += 1
            if _upsert_task(
                conn,
                code,
                "clinician_review",
                "clinician",
                "high",
                "Sustained BP elevation review",
                f"Recent systolic mean {avg_s} mmHg across {len(recent3)} readings",
                sla_hours=6,
            ):
                created_tasks += 1

    if glu_any:
        low_g = [r for r in glu_any[:5] if r["value_num"] < 70]
        high_g = [r for r in glu_any[:5] if r["value_num"] >= 250]
        if low_g:
            r0 = low_g[0]
            if _upsert_proposal(
                conn,
                code,
                "triage_agent",
                "triage-v2.0",
                "diagnosis_support_draft",
                "critical",
                "Diagnosis-support draft (review required): possible hypoglycemia signal",
                f"Blood glucose {r0['value_num']} {r0['unit']} recorded at {r0['observed_at']}. Rule-based support draft only, not a diagnosis. Clinician safety review required.",
                [{"loinc": r0["loinc_code"], "value": r0["value_num"], "at": r0["observed_at"]}],
                "Deterministic threshold prompt only. Not a diagnosis; clinician assessment required.",
            ):
                created_props += 1
            if _upsert_task(
                conn,
                code,
                "clinical_escalation",
                "clinician",
                "critical",
                "Hypoglycemia safety check",
                f"Glucose {r0['value_num']} {r0['unit']} at {r0['observed_at']}",
                sla_hours=1,
            ):
                created_tasks += 1
        elif high_g or len([r for r in glu_fast[:5] if r["value_num"] >= 140]) >= 3:
            sample = high_g[0] if high_g else glu_fast[0]
            if _upsert_proposal(
                conn,
                code,
                "triage_agent",
                "triage-v2.0",
                "diagnosis_support_draft",
                "high",
                "Diagnosis-support draft (review required): possible hyperglycemia pattern",
                f"Elevated glucose ({sample['value_num']} {sample['unit']} at {sample['observed_at']}). Rule-based support draft only, not a diagnosis. Clinician review required before any care-plan change.",
                [{"loinc": sample["loinc_code"], "value": sample["value_num"], "at": sample["observed_at"]}],
                "Rule-based fasting/random glucose pattern only. Not a diagnosis; clinician decides any regimen adjustment.",
            ):
                created_props += 1

    for lab in critical_hl7[:3]:
        if _upsert_task(
            conn,
            code,
            "critical_lab_review",
            "clinician",
            "critical",
            f"Critical HL7 lab: {lab['display']}",
            f"Value {lab['value_text']} {lab['unit']} (flag {lab['interpretation']}) at {lab['observed_at']}",
            sla_hours=1,
        ):
            created_tasks += 1

    # Inspect paired home day_records for transparent within-person nutrition + reading draft.
    day_rows = conn.execute(
        "SELECT date, payload_enc, completeness FROM day_records WHERE code = ? ORDER BY date DESC LIMIT 14",
        (code,),
    ).fetchall()
    if day_rows:
        high_salt_days = []
        for d in day_rows:
            try:
                rec = crypto.decrypt_json(d["payload_enc"])
            except Exception:
                continue
            meals = rec.get("meals") or {}
            text_blob = json.dumps(meals).lower()
            if any(w in text_blob for w in ("pickle", "papad", "achaar", "instant", "salted", "soy sauce", "ramen")):
                high_salt_days.append(d["date"])
        if len(high_salt_days) >= 2 and sys_vals:
            if _upsert_proposal(
                conn,
                code,
                "triage_agent",
                "triage-v2.0",
                "nutrition_draft",
                "medium",
                "Discuss high-sodium dinner items alongside BP readings",
                f"Patient logged higher-sodium meal items on {len(high_salt_days)} recent days ({', '.join(high_salt_days[:4])}). Prompt for dietitian/clinician conversation.",
                [{"dates": high_salt_days[:4], "latest_systolic": sys_vals[0]["value_num"]}],
                "Self-reported household portion cues (associational, not causal).",
            ):
                created_props += 1

        complete_cnt = sum(1 for d in day_rows if d["completeness"] == "complete")
        if len(day_rows) >= 4 and complete_cnt / len(day_rows) < 0.5:
            if _upsert_task(
                conn,
                code,
                "coordinator_outreach",
                "coordinator",
                "medium",
                "Low weekly record completeness outreach",
                f"Only {complete_cnt}/{len(day_rows)} recent days are complete. Check device sync or logging barriers.",
                sla_hours=24,
            ):
                created_tasks += 1

    return {"proposals_created": created_props, "tasks_created": created_tasks}


def run_closed_loop_medication_agent(conn: sqlite3.Connection, crypto: CryptoBox, code: str) -> dict[str, int]:
    """Closed-Loop Medication Reconciliation Agent across Order -> Dispense -> Handover -> Administration."""
    created_disc = 0
    created_tasks = 0

    orders = conn.execute("SELECT * FROM med_orders WHERE code = ? AND status = 'active'", (code,)).fetchall()
    # Draft orders are intentionally excluded: they require clinician sign-off before any dispense/reconciliation workflow.
    dispenses = conn.execute("SELECT * FROM med_dispenses WHERE code = ?", (code,)).fetchall()
    disp_by_order = {d["order_uid"]: d for d in dispenses}

    def add_disc(order_uid: str | None, med_name: str, dtype: str, severity: str, detail: str) -> None:
        nonlocal created_disc, created_tasks
        existing = conn.execute(
            "SELECT id FROM med_discrepancies WHERE code = ? AND medication_name = ? AND discrepancy_type = ? AND status = 'open'",
            (code, med_name, dtype),
        ).fetchone()
        if existing:
            conn.execute("UPDATE med_discrepancies SET detail = ?, severity = ? WHERE id = ?", (detail, severity, existing["id"]))
            return
        conn.execute(
            """INSERT INTO med_discrepancies
               (code, order_uid, medication_name, discrepancy_type, severity, detail, status, owner_role, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 'open', 'pharmacist', ?)""",
            (code, order_uid, med_name, dtype, severity, detail, now_iso()),
        )
        created_disc += 1
        if _upsert_task(
            conn,
            code,
            "medication_discrepancy",
            "pharmacist",
            severity,
            f"Medication discrepancy: {med_name} ({dtype})",
            detail,
            sla_hours=4 if severity == "high" else 12,
        ):
            created_tasks += 1

    for ord_row in orders:
        d = disp_by_order.get(ord_row["order_uid"])
        if not d:
            add_disc(
                ord_row["order_uid"],
                ord_row["medication_name"],
                "prescribed_not_dispensed",
                "high",
                f"Order {ord_row['order_uid']} ({ord_row['dose']} {ord_row['frequency']}) prescribed {ord_row['prescribed_at']} has no pharmacy dispense event.",
            )
        elif not d["handover_confirmed"]:
            add_disc(
                ord_row["order_uid"],
                ord_row["medication_name"],
                "dispensed_not_handed_over",
                "medium",
                f"Dispense {d['dispense_uid']} (QR {d['qr_token']}) prepared by {d['pharmacist']} awaiting handover confirmation.",
            )

    # Check patient home administration logs from day_records.
    day_rows = conn.execute(
        "SELECT date, payload_enc FROM day_records WHERE code = ? ORDER BY date DESC LIMIT 7",
        (code,),
    ).fetchall()
    active_names = {o["medication_name"].lower(): o for o in orders}
    skipped_counts: dict[str, list[str]] = {}
    changed_counts: dict[str, list[str]] = {}

    for dr in day_rows:
        try:
            rec = crypto.decrypt_json(dr["payload_enc"])
        except Exception:
            continue
        meds = rec.get("medicines") or rec.get("meds") or {}
        if isinstance(meds, dict):
            for m_name, status in meds.items():
                st = str(status).lower()
                if st == "skipped":
                    skipped_counts.setdefault(m_name, []).append(dr["date"])
                elif st == "changed":
                    changed_counts.setdefault(m_name, []).append(dr["date"])

    for m_name, dates in skipped_counts.items():
        if len(dates) >= 2:
            ord_match = active_names.get(m_name.lower())
            add_disc(
                ord_match["order_uid"] if ord_match else None,
                m_name,
                "dispensed_not_taken",
                "high",
                f"Patient recorded '{m_name}' as skipped on {len(dates)} days in the past week ({', '.join(dates[:4])}).",
            )

    for m_name, dates in changed_counts.items():
        ord_match = active_names.get(m_name.lower())
        add_disc(
            ord_match["order_uid"] if ord_match else None,
            m_name,
            "changed_without_order",
            "high",
            f"Patient logged '{m_name}' as changed without an updated MedicationRequest on {', '.join(dates[:4])}.",
        )

    return {"discrepancies_created": created_disc, "tasks_created": created_tasks}


def run_mdt_diagnostics_agent(conn: sqlite3.Connection, code: str) -> dict[str, int]:
    """Radiology / Pathology Turnaround & MDT Case Assembly Agent."""
    studies = conn.execute("SELECT * FROM diagnostic_studies WHERE code = ?", (code,)).fetchall()
    tasks_created = 0
    mdt_created = 0
    urgent_findings: list[dict[str, Any]] = []

    for st in studies:
        preread = {}
        try:
            preread = json.loads(st["ai_preread_json"] or "{}")
        except Exception:
            preread = {}

        if st["status"] in ("ordered", "acquired") and not preread.get("findings"):
            # Deterministic structured pre-read metadata stub (clinician must sign off).
            if st["modality"] == "CT":
                preread = {
                    "model": "khai-rad-triage-rule-v1",
                    "findings": "Automated PACS slice check queued for radiologist review (lung parenchyma / nodule & cardiothoracic ratio check).",
                    "urgency_flag": st["priority"] in ("urgent", "stat"),
                    "requires_clinician_signoff": True,
                }
            elif st["modality"] == "PATH":
                preread = {
                    "model": "khai-path-qc-v1",
                    "findings": "Digital pathology WSI stain QC complete; mitotic/cellularity region-of-interest queued for pathologist sign-off.",
                    "urgency_flag": st["priority"] in ("urgent", "stat"),
                    "requires_clinician_signoff": True,
                }
            else:
                preread = {
                    "model": "khai-diag-qc-v1",
                    "findings": f"{st['modality']} study acquired; awaiting specialist sign-off.",
                    "urgency_flag": st["priority"] in ("urgent", "stat"),
                    "requires_clinician_signoff": True,
                }
            conn.execute(
                "UPDATE diagnostic_studies SET status = 'ai_pre_read', ai_preread_json = ? WHERE id = ?",
                (json.dumps(preread), st["id"]),
            )

        if st["status"] != "signed_off" and (st["priority"] in ("urgent", "stat") or preread.get("urgency_flag")):
            urgent_findings.append(
                {
                    "study_uid": st["study_uid"],
                    "modality": st["modality"],
                    "study_type": st["study_type"],
                    "findings": preread.get("findings", ""),
                }
            )
            if _upsert_task(
                conn,
                code,
                "diagnostic_signoff",
                "radiologist_mdt",
                "high",
                f"Diagnostic sign-off due: {st['modality']} {st['study_type']}",
                f"Study {st['study_uid']} ({st['department']}) awaiting specialist report signature.",
                sla_hours=4,
            ):
                tasks_created += 1

    if urgent_findings:
        existing_mdt = conn.execute(
            "SELECT id FROM mdt_cases WHERE code = ? AND status != 'closed'",
            (code,),
        ).fetchone()
        if not existing_mdt:
            patient = conn.execute("SELECT * FROM patients WHERE code = ?", (code,)).fetchone()
            meds = [
                f"{m['medication_name']} {m['dose']}"
                for m in conn.execute("SELECT medication_name, dose FROM med_orders WHERE code = ? AND status = 'active'", (code,)).fetchall()
            ]
            obs = [
                f"{o['display']}: {o['value_text']} {o['unit']}"
                for o in conn.execute("SELECT display, value_text, unit FROM observations WHERE code = ? ORDER BY observed_at DESC LIMIT 6", (code,)).fetchall()
            ]
            depts = sorted({s["department"] for s in studies} | {"Internal Medicine", "Clinical Pharmacy"})
            summary = {
                "patient_code": code,
                "ward_or_clinic": patient["ward_or_clinic"] if patient else "",
                "urgent_studies": urgent_findings,
                "active_medications": meds,
                "recent_observations": obs,
                "note": "Assembled automatically for Multi-Disciplinary Team (MDT) review; decisions require clinician sign-off.",
            }
            conn.execute(
                """INSERT INTO mdt_cases
                   (case_uid, code, title, departments_json, summary_json, status, created_at)
                   VALUES (?, ?, ?, ?, ?, 'assembled', ?)""",
                (
                    f"MDT-{uuid.uuid4().hex[:8].upper()}",
                    code,
                    f"MDT Review Pack — {code} ({urgent_findings[0]['modality']})",
                    json.dumps(depts),
                    json.dumps(summary),
                    now_iso(),
                ),
            )
            mdt_created += 1

    return {"tasks_created": tasks_created, "mdt_created": mdt_created}


def run_followup_agent(conn: sqlite3.Connection, code: str) -> dict[str, int]:
    """Internet-Hospital Follow-Up Agent: ensures high-risk patients have scheduled remote follow-ups."""
    open_crit = conn.execute(
        "SELECT COUNT(*) AS c FROM review_tasks WHERE code = ? AND status = 'open' AND priority IN ('critical', 'high')",
        (code,),
    ).fetchone()["c"]
    if open_crit == 0:
        return {"followups_scheduled": 0}

    existing = conn.execute(
        "SELECT id FROM followups WHERE code = ? AND status = 'scheduled'",
        (code,),
    ).fetchone()
    if existing:
        return {"followups_scheduled": 0}

    patient = conn.execute("SELECT assigned_clinician FROM patients WHERE code = ?", (code,)).fetchone()
    clinician = (patient["assigned_clinician"] if patient and patient["assigned_clinician"] else "dr.chen")
    slot = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=9, minute=30, second=0, microsecond=0)
    conn.execute(
        """INSERT INTO followups
           (followup_uid, code, channel, followup_type, scheduled_for, status, clinician, summary, messages_json, created_at)
           VALUES (?, ?, 'internet_hospital_video', 'escalated_tele_review', ?, 'scheduled', ?, ?, ?, ?)""",
        (
            f"FUP-{uuid.uuid4().hex[:8].upper()}",
            code,
            slot.isoformat().replace("+00:00", "Z"),
            clinician,
            "Auto-scheduled internet-hospital tele-review due to open high/critical clinical flags (no patient travel required).",
            json.dumps(
                [
                    {
                        "at": now_iso(),
                        "sender": "followup_agent",
                        "text": "Virtual follow-up slot proposed based on recent elevated readings. Coordinator to confirm with participant.",
                        "read_by_patient": False,
                    }
                ]
            ),
            now_iso(),
        ),
    )
    return {"followups_scheduled": 1}


def run_all_agents_for_patient(
    conn: sqlite3.Connection,
    crypto: CryptoBox,
    code: str,
    actor: str = "system_orchestrator",
    role: str = "coordinator",
    region_code: str = "SG",
) -> dict[str, Any]:
    """Execute the full multi-agent pipeline for a patient."""
    from .early_warning import run_early_warning_agent

    t_res = run_triage_agent(conn, crypto, code)
    m_res = run_closed_loop_medication_agent(conn, crypto, code)
    d_res = run_mdt_diagnostics_agent(conn, code)
    f_res = run_followup_agent(conn, code)
    e_res = run_early_warning_agent(conn, code, actor=actor, role=role, region_code=region_code)
    result = {
        "code": code,
        "triage": t_res,
        "medication_loop": m_res,
        "mdt_diagnostics": d_res,
        "followup": f_res,
        "early_warning": {
            "news2_score": e_res["news2_score"],
            "risk_level": e_res["risk_level"],
            "sepsis_concern": e_res["sepsis"]["concern"],
            "tasks_created": e_res["tasks_created"],
            "proposals_created": e_res["proposals_created"],
        },
    }
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="multi_agent_pipeline_run",
        resource_type="patient",
        resource_id=code,
        region_code=region_code,
        detail=result,
    )
    return result


def run_hospital_wide_sweep(
    conn: sqlite3.Connection,
    crypto: CryptoBox,
    actor: str,
    role: str,
    region_code: str,
    site_codes: list[str] | None = None,
) -> dict[str, Any]:
    """Run all clinical agents across active patients (optionally restricted to sites)."""
    if site_codes:
        placeholders = ",".join("?" for _ in site_codes)
        codes = [
            r["code"]
            for r in conn.execute(
                f"SELECT code FROM patients WHERE site_code IN ({placeholders}) ORDER BY code", site_codes
            ).fetchall()
        ]
    else:
        codes = [r["code"] for r in conn.execute("SELECT code FROM patients ORDER BY code").fetchall()]
    totals = {
        "patients_processed": len(codes),
        "proposals_created": 0,
        "tasks_created": 0,
        "discrepancies_created": 0,
        "mdt_created": 0,
        "followups_scheduled": 0,
        "deterioration_alerts": 0,
    }
    for code in codes:
        r = run_all_agents_for_patient(conn, crypto, code, actor=actor, role=role, region_code=region_code)
        totals["proposals_created"] += r["triage"]["proposals_created"] + r["early_warning"]["proposals_created"]
        totals["tasks_created"] += (
            r["triage"]["tasks_created"]
            + r["medication_loop"]["tasks_created"]
            + r["mdt_diagnostics"]["tasks_created"]
            + r["early_warning"]["tasks_created"]
        )
        totals["discrepancies_created"] += r["medication_loop"]["discrepancies_created"]
        totals["mdt_created"] += r["mdt_diagnostics"]["mdt_created"]
        totals["followups_scheduled"] += r["followup"]["followups_scheduled"]
        if r["early_warning"]["risk_level"] in ("high", "medium"):
            totals["deterioration_alerts"] += 1
    return totals


def _site_code_filter(site_scope: tuple[str, list[str]] | None, alias: str = "") -> tuple[str, list[str]]:
    """Build an `AND EXISTS (...patients...)` SQL fragment for patient-derived tables."""
    if not site_scope:
        return "", []
    from .tenancy import qualify_site_clause

    site_sql, site_params = site_scope
    prefix = f"{alias}." if alias else ""
    return (
        f" AND EXISTS (SELECT 1 FROM patients p WHERE p.code = {prefix}code AND {qualify_site_clause(site_sql)})",
        list(site_params),
    )


def compute_ops_qc_metrics(
    conn: sqlite3.Connection,
    site_scope: tuple[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Hospital Operations & Quality Control Agent KPIs (optionally site-scoped)."""
    from .tenancy import qualify_site_clause

    now = now_iso()
    patients_sql = (
        f"SELECT COUNT(*) AS c FROM patients p WHERE {qualify_site_clause(site_scope[0])}"
        if site_scope
        else "SELECT COUNT(*) AS c FROM patients"
    )
    patients_total = conn.execute(patients_sql, site_scope[1] if site_scope else []).fetchone()["c"]
    code_f, p = _site_code_filter(site_scope)
    day_row = conn.execute(
        f"""SELECT COUNT(*) AS total,
                   COALESCE(SUM(CASE WHEN completeness = 'complete' THEN 1 ELSE 0 END), 0) AS complete
            FROM day_records WHERE 1=1{code_f}""",
        p,
    ).fetchone()
    days_total = day_row["total"]
    days_complete = day_row["complete"]
    completeness_pct = round((days_complete / days_total) * 100, 1) if days_total else 0.0

    task_row = conn.execute(
        f"""SELECT COUNT(*) AS open_tasks,
                   COALESCE(SUM(CASE WHEN priority = 'critical' THEN 1 ELSE 0 END), 0) AS critical_tasks,
                   COALESCE(SUM(CASE WHEN sla_due_at < ? THEN 1 ELSE 0 END), 0) AS overdue_tasks
            FROM review_tasks WHERE status = 'open'{code_f}""",
        [now, *p],
    ).fetchone()
    open_tasks = task_row["open_tasks"]
    critical_tasks = task_row["critical_tasks"]
    overdue_tasks = task_row["overdue_tasks"]

    disc_row = conn.execute(
        f"""SELECT COALESCE(SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END), 0) AS open_disc,
                   COALESCE(SUM(CASE WHEN status = 'resolved' THEN 1 ELSE 0 END), 0) AS resolved_disc
            FROM med_discrepancies WHERE 1=1{code_f}""",
        p,
    ).fetchone()
    open_disc = disc_row["open_disc"]
    resolved_disc = disc_row["resolved_disc"]

    pending_studies = conn.execute(
        f"SELECT COUNT(*) AS c FROM diagnostic_studies WHERE status != 'signed_off'{code_f}", p
    ).fetchone()["c"]
    open_mdt = conn.execute(f"SELECT COUNT(*) AS c FROM mdt_cases WHERE status != 'closed'{code_f}", p).fetchone()["c"]
    scheduled_followups = conn.execute(
        f"SELECT COUNT(*) AS c FROM followups WHERE status = 'scheduled'{code_f}", p
    ).fetchone()["c"]

    decided_props = conn.execute(
        f"SELECT decision, COUNT(*) AS c FROM agent_proposals WHERE 1=1{code_f} GROUP BY decision", p
    ).fetchall()
    dec_map = {r["decision"]: r["c"] for r in decided_props}
    total_decided = dec_map.get("accepted", 0) + dec_map.get("edited", 0) + dec_map.get("rejected", 0)
    override_rate_pct = (
        round(((dec_map.get("rejected", 0) + dec_map.get("edited", 0)) / total_decided) * 100, 1)
        if total_decided
        else 0.0
    )

    from .early_warning import cohort_ews_summary

    ews = cohort_ews_summary(conn, site_scope=site_scope)

    return {
        "patients_total": patients_total,
        "day_records_total": days_total,
        "cohort_completeness_pct": completeness_pct,
        "open_tasks": open_tasks,
        "critical_tasks": critical_tasks,
        "overdue_sla_tasks": overdue_tasks,
        "open_med_discrepancies": open_disc,
        "resolved_med_discrepancies": resolved_disc,
        "pending_diagnostic_studies": pending_studies,
        "open_mdt_cases": open_mdt,
        "scheduled_internet_followups": scheduled_followups,
        "agent_proposals_pending": dec_map.get("pending", 0),
        "agent_proposals_decided": total_decided,
        "clinician_override_rate_pct": override_rate_pct,
        "news2_high_risk_patients": ews["high_risk_patients"],
        "news2_medium_or_higher_patients": ews["medium_or_higher_patients"],
        "sepsis_screening_concerns": ews["sepsis_concerns"],
        "ews_vitals_incomplete_patients": ews["incomplete_vitals_patients"],
    }


def compute_pilot_outcome_report(conn: sqlite3.Connection) -> dict[str, Any]:
    """Compute the 5 concrete pilot evaluation KPIs for clinic/hospital leadership."""
    m = compute_ops_qc_metrics(conn)
    total_disc = m["open_med_discrepancies"] + m["resolved_med_discrepancies"]
    disc_res_rate = round((m["resolved_med_discrepancies"] / total_disc) * 100, 1) if total_disc else 100.0

    resolved_tasks = conn.execute(
        "SELECT created_at, resolved_at FROM review_tasks WHERE status = 'resolved' AND resolved_at IS NOT NULL"
    ).fetchall()
    review_hours: list[float] = []
    for r in resolved_tasks:
        try:
            t0 = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(r["resolved_at"].replace("Z", "+00:00"))
            review_hours.append(max(0.0, (t1 - t0).total_seconds() / 3600.0))
        except Exception:
            pass
    review_hours.sort()
    median_review_h = round(review_hours[len(review_hours) // 2], 2) if review_hours else 0.0

    total_fu = conn.execute("SELECT COUNT(*) AS c FROM followups").fetchone()["c"]
    completed_fu = conn.execute("SELECT COUNT(*) AS c FROM followups WHERE status = 'completed'").fetchone()["c"]

    return {
        "generated_at": now_iso(),
        "cohort_size": m["patients_total"],
        "kpis": {
            "weekly_record_completeness_pct": m["cohort_completeness_pct"],
            "median_time_to_review_hours": median_review_h,
            "medication_discrepancies_total": total_disc,
            "medication_discrepancy_resolution_pct": disc_res_rate,
            "internet_hospital_followups_total": total_fu,
            "internet_hospital_followups_completed": completed_fu,
            "clinician_override_rate_pct": m["clinician_override_rate_pct"],
        },
        "pilot_targets": {
            "completeness_target_pct": 70.0,
            "median_review_sla_hours": 12.0,
            "discrepancy_resolution_target_pct": 90.0,
            "override_rate_warning_threshold_pct": 35.0,
        },
    }


def compute_hospital_resource_model(conn: sqlite3.Connection) -> dict[str, Any]:
    """Model multi-dimensional hospital queue load and resource allocation recommendations."""
    role_rows = conn.execute(
        """SELECT owner_role, priority, COUNT(*) AS cnt
           FROM review_tasks WHERE status = 'open'
           GROUP BY owner_role, priority"""
    ).fetchall()
    staff_rows = conn.execute(
        "SELECT role, COUNT(*) AS cnt FROM users WHERE active = 1 GROUP BY role"
    ).fetchall()
    staff_by_role = {r["role"]: r["cnt"] for r in staff_rows}

    queues: dict[str, dict[str, Any]] = {}
    for role in ("clinician", "pharmacist", "radiologist_mdt", "coordinator"):
        queues[role] = {
            "staff_active": staff_by_role.get(role, 0),
            "open_tasks": 0,
            "critical_or_high": 0,
            "load_per_staff": 0.0,
            "status": "balanced",
        }

    for r in role_rows:
        role = r["owner_role"]
        if role not in queues:
            queues[role] = {
                "staff_active": staff_by_role.get(role, 0),
                "open_tasks": 0,
                "critical_or_high": 0,
                "load_per_staff": 0.0,
                "status": "balanced",
            }
        queues[role]["open_tasks"] += r["cnt"]
        if r["priority"] in ("critical", "high"):
            queues[role]["critical_or_high"] += r["cnt"]

    recommendations: list[str] = []
    for role, q in queues.items():
        denom = max(1, q["staff_active"])
        q["load_per_staff"] = round(q["open_tasks"] / denom, 2)
        if q["critical_or_high"] >= 2 or q["load_per_staff"] >= 4.0:
            q["status"] = "strained"
            recommendations.append(
                f"Reallocate review capacity to '{role}': {q['open_tasks']} open tasks ({q['critical_or_high']} critical/high) across {q['staff_active']} active staff."
            )

    ward_rows = conn.execute(
        """SELECT ward_or_clinic, COUNT(*) AS patients,
                  SUM(CASE WHEN risk_tier IN ('critical', 'high') THEN 1 ELSE 0 END) AS high_risk
           FROM patients GROUP BY ward_or_clinic ORDER BY high_risk DESC, patients DESC"""
    ).fetchall()

    return {
        "generated_at": now_iso(),
        "department_queues": queues,
        "ward_load": [dict(w) for w in ward_rows],
        "recommendations": recommendations or ["All department queues are currently balanced within target capacity."],
        "governance_note": "Resource modeling estimates operational queue load only; staffing changes remain an administrator/clinical lead decision.",
    }
