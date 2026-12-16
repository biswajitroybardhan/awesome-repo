"""Patient-beneficial self-care, caregiver circle, QR verification, and portable tools.

Safety rules:
- All patient-logged vitals route through deterministic triage prompts (no autonomous diagnosis).
- Caregiver Circle digests only expose consent-scoped adherence & escalation alerts (no AI drafts).
- QR dispense verification checks ownership against the authenticated patient code.
- Tele-consult credit consumption logs an auditable transaction and never auto-books slots.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import uuid
from typing import Any

from .agents import run_triage_agent
from .db import now_iso
from .interoperability import LOINC_MAP, build_fhir_everything
from .medication_adherence import adherence_metrics
from .security import CryptoBox, append_audit, sha256_hex


def record_portal_vitals(
    conn: sqlite3.Connection,
    crypto: CryptoBox,
    code: str,
    payload: dict[str, Any],
    region_code: str,
) -> dict[str, Any]:
    """Allow an authenticated portal patient to log home BP, pulse, glucose, weight, and note."""
    code = code.upper()
    day_str = str(payload.get("date") or now_iso()[:10]).strip()
    if len(day_str) != 10 or day_str[4] != "-" or day_str[7] != "-":
        raise ValueError("date must be YYYY-MM-DD")

    def _opt_num(key: str, lo: float, hi: float) -> float | None:
        val = payload.get(key)
        if val in (None, ""):
            return None
        try:
            num = float(val)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} must be numeric") from exc
        if num < lo or num > hi:
            raise ValueError(f"{key} must be between {lo} and {hi}")
        return num

    bp_sys = _opt_num("bp_sys", 50, 300)
    bp_dia = _opt_num("bp_dia", 20, 200)
    pulse = _opt_num("pulse", 25, 250)
    glucose = _opt_num("glucose", 20, 900)
    weight = _opt_num("weight", 15, 400)
    g_ctx = str(payload.get("glucose_context") or "fasting").strip().lower()
    note = str(payload.get("note") or "").strip()[:500]

    if all(v is None for v in (bp_sys, bp_dia, pulse, glucose, weight)):
        raise ValueError("Enter at least one measurement (BP, pulse, glucose, or weight).")

    rec = {
        "date": day_str,
        "code": code,
        "meals": payload.get("meals") or {},
        "medicines": payload.get("medicines") or {},
        "vitals": {
            "bp_sys": bp_sys,
            "bp_dia": bp_dia,
            "pulse": pulse,
            "glucose": glucose,
            "glucose_context": g_ctx,
            "weight": weight,
        },
        "note": note,
        "source": "patient_portal",
    }
    ts = now_iso()
    enc = crypto.encrypt_json(rec)
    conn.execute(
        """INSERT INTO day_records (code, date, device_id, payload_enc, completeness, updated_at)
           VALUES (?, ?, 'patient-portal-web', ?, 'partial', ?)
           ON CONFLICT(code, date) DO UPDATE SET
           payload_enc = excluded.payload_enc, updated_at = excluded.updated_at""",
        (code, day_str, enc, ts),
    )

    obs_ts = f"{day_str}T{ts[11:19]}Z"
    mappings: list[tuple[str, float | None]] = [
        ("bp_sys", bp_sys),
        ("bp_dia", bp_dia),
        ("pulse", pulse),
        ("weight", weight),
        ("glucose_fasting" if "fast" in g_ctx else "glucose_post", glucose),
    ]
    for k, val in mappings:
        if val is None:
            continue
        loinc, display, unit = LOINC_MAP[k]
        interp = "N"
        if k == "bp_sys" and val >= 180:
            interp = "HH"
        elif k == "bp_sys" and val >= 140:
            interp = "H"
        elif "glucose" in k and val < 70:
            interp = "LL"
        elif "glucose" in k and val >= 250:
            interp = "HH"
        conn.execute(
            """INSERT INTO observations
               (code, source, loinc_code, display, value_num, value_text, unit, interpretation, observed_at, raw_ref, created_at)
               VALUES (?, 'patient_portal', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (code, loinc, display, val, str(val), unit, interp, obs_ts, day_str, ts),
        )

    triage_res = run_triage_agent(conn, crypto, code)
    urgent_notice = ""
    if (bp_sys and bp_sys >= 180) or (bp_dia and bp_dia >= 120) or (glucose is not None and (glucose < 70 or glucose >= 300)):
        urgent_notice = (
            "Your reading crossed a safety review threshold and has been flagged for your clinician. "
            "If you feel unwell, have chest pain, dizziness, or confusion, seek urgent medical care now."
        )

    append_audit(
        conn,
        actor=f"patient:{code}",
        role="patient",
        action="portal_vitals_recorded",
        resource_type="day_record",
        resource_id=f"{code}:{day_str}",
        region_code=region_code,
        detail={"date": day_str, "triage_tasks": triage_res.get("tasks_created", 0)},
    )
    return {"ok": True, "date": day_str, "triage": triage_res, "urgent_notice": urgent_notice}


def get_portal_trends(conn: sqlite3.Connection, crypto: CryptoBox, code: str) -> dict[str, Any]:
    """Compute descriptive 14-day home measurement trends and non-diagnostic prompts for the patient."""
    code = code.upper()
    rows = conn.execute(
        "SELECT date, completeness, payload_enc FROM day_records WHERE code = ? ORDER BY date DESC LIMIT 14",
        (code,),
    ).fetchall()
    sys_list, dia_list, glu_list, wt_list = [], [], [], []
    complete_days = 0
    for r in rows:
        if r["completeness"] == "complete":
            complete_days += 1
        try:
            rec = crypto.decrypt_json(r["payload_enc"])
        except Exception:
            continue
        vit = rec.get("vitals") or {}
        if vit.get("bp_sys") not in (None, ""):
            sys_list.append(float(vit["bp_sys"]))
        if vit.get("bp_dia") not in (None, ""):
            dia_list.append(float(vit["bp_dia"]))
        if vit.get("glucose") not in (None, ""):
            glu_list.append(float(vit["glucose"]))
        if vit.get("weight") not in (None, ""):
            wt_list.append(float(vit["weight"]))

    def _avg(vals: list[float]) -> float | None:
        return round(sum(vals) / len(vals), 1) if vals else None

    adh = adherence_metrics(conn, days=7)
    pt_adh = next((p for p in adh.get("per_patient", []) if p.get("code") == code), None)
    prompts: list[str] = []
    avg_sys = _avg(sys_list)
    if avg_sys is not None and avg_sys >= 140:
        prompts.append(f"Recent average systolic BP is {avg_sys} mmHg across {len(sys_list)} checks — bring this log to your clinician.")
    avg_glu = _avg(glu_list)
    if avg_glu is not None and avg_glu >= 140:
        prompts.append(f"Recent average blood sugar is {avg_glu} mg/dL across {len(glu_list)} checks — review meal timing with your care team.")
    if rows and complete_days < 4:
        prompts.append("Logging food, medicines, and one vital together helps your doctor spot patterns faster.")
    if not prompts:
        prompts.append("Keep recording consistently so your care team has an accurate picture between visits.")

    return {
        "code": code,
        "days_logged_14d": len(rows),
        "complete_days_14d": complete_days,
        "avg_bp_sys": avg_sys,
        "avg_bp_dia": _avg(dia_list),
        "avg_glucose": avg_glu,
        "latest_weight": wt_list[0] if wt_list else None,
        "adherence_7d_pct": pt_adh["adherence_pct"] if pt_adh else 0.0,
        "prompts": prompts,
        "disclaimer": "Descriptive summary of your own logged entries — not a medical diagnosis.",
    }


def verify_dispense_qr_for_patient(
    conn: sqlite3.Connection,
    code: str,
    qr_token: str,
    region_code: str,
) -> dict[str, Any]:
    """Verify a pharmacy bag QR token belongs to this patient and confirm handover."""
    code = code.upper()
    qr = (qr_token or "").strip().upper()
    if not qr:
        raise ValueError("qr_token is required")
    disp = conn.execute(
        """SELECT d.*, o.medication_name, o.dose
           FROM med_dispenses d
           JOIN med_orders o ON o.order_uid = d.order_uid
           WHERE d.code = ? AND UPPER(d.qr_token) = ?""",
        (code, qr),
    ).fetchone()
    if not disp:
        raise LookupError("QR token does not match any dispensed medicine for your record.")

    ts = now_iso()
    already = bool(disp["handover_confirmed"])
    if not already:
        conn.execute(
            "UPDATE med_dispenses SET handover_confirmed = 1, handover_at = ?, handover_by = ? WHERE dispense_uid = ?",
            (ts, f"patient:{code}", disp["dispense_uid"]),
        )
        conn.execute(
            """UPDATE med_discrepancies
               SET status = 'resolved', resolved_by = ?, resolution_note = 'Patient QR scan verified', resolved_at = ?
               WHERE order_uid = ? AND discrepancy_type = 'dispensed_not_handed_over' AND status = 'open'""",
            (f"patient:{code}", ts, disp["order_uid"]),
        )
        append_audit(
            conn,
            actor=f"patient:{code}",
            role="patient",
            action="patient_qr_handover_verified",
            resource_type="med_dispense",
            resource_id=disp["dispense_uid"],
            region_code=region_code,
            detail={"qr_token": qr, "medication": disp["medication_name"]},
        )
    return {
        "ok": True,
        "already_confirmed": already,
        "dispense_uid": disp["dispense_uid"],
        "medication_name": disp["medication_name"],
        "dose": disp["dose"],
        "qr_token": disp["qr_token"],
    }


CAREGIVER_SCOPES = ("adherence", "urgent_alerts", "urgent_readings", "medication_status")
DEFAULT_CAREGIVER_SCOPES = CAREGIVER_SCOPES


def _normalise_caregiver_scopes(scopes: list[str] | tuple[str, ...] | None) -> list[str]:
    """Only patient-approved categories may be shared with a caregiver profile."""
    if scopes is None:
        return sorted(DEFAULT_CAREGIVER_SCOPES)
    if isinstance(scopes, str) or not isinstance(scopes, (list, tuple)):
        raise ValueError("consent_scopes must be a list of approved categories")
    cleaned: set[str] = set()
    for scope in scopes:
        if not isinstance(scope, str) or scope not in CAREGIVER_SCOPES:
            raise ValueError(f"Unknown caregiver consent scope: {scope}")
        cleaned.add(scope)
    return sorted(cleaned)


def _decode_caregiver_scopes(raw: str | None) -> list[str]:
    try:
        parsed = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [s for s in parsed if s in CAREGIVER_SCOPES]


def issue_caregiver_invite(
    conn: sqlite3.Connection,
    code: str,
    caregiver_name: str,
    relationship: str,
    actor: str,
    region_code: str,
    consent_scopes: list[str] | None = None,
) -> dict[str, Any]:
    """Authorize a family caregiver profile with explicitly consented digest categories."""
    code = code.upper()
    name = (caregiver_name or "").strip()
    rel = (relationship or "Family").strip()
    if len(name) < 2:
        raise ValueError("caregiver_name is required")
    scopes = _normalise_caregiver_scopes(consent_scopes)
    consent = conn.execute(
        "SELECT id FROM consents WHERE code = ? AND status = 'active' LIMIT 1",
        (code,),
    ).fetchone()
    if not consent:
        raise PermissionError("Active patient consent is required before adding a caregiver.")

    cg_uid = f"CG-{uuid.uuid4().hex[:8].upper()}"
    raw_code = f"khai-cg-{secrets.token_urlsafe(12)}"
    ts = now_iso()
    conn.execute(
        """INSERT INTO patient_caregivers
           (caregiver_uid, code, caregiver_name, relationship, consent_scopes_json,
            token_digest, status, created_by, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)""",
        (cg_uid, code, name, rel, json.dumps(scopes), sha256_hex(raw_code), actor, ts, ts),
    )
    append_audit(
        conn,
        actor=actor,
        role="caregiver_admin",
        action="caregiver_invite_issued",
        resource_type="patient_caregiver",
        resource_id=cg_uid,
        region_code=region_code,
        detail={"code": code, "relationship": rel, "consent_scopes": scopes},
    )
    return {
        "caregiver_uid": cg_uid,
        "code": code,
        "caregiver_name": name,
        "relationship": rel,
        "consent_scopes": scopes,
        "caregiver_code": raw_code,
    }


def list_caregivers(conn: sqlite3.Connection, code: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT caregiver_uid, code, caregiver_name, relationship, consent_scopes_json,
                  status, created_at, updated_at, revoked_at
           FROM patient_caregivers WHERE code = ? ORDER BY id DESC""",
        (code.upper(),),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["consent_scopes"] = _decode_caregiver_scopes(item.pop("consent_scopes_json", None))
        result.append(item)
    return result


def _active_caregiver(conn: sqlite3.Connection, code: str, caregiver_uid: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM patient_caregivers WHERE caregiver_uid = ? AND code = ?",
        ((caregiver_uid or "").strip().upper(), code.upper()),
    ).fetchone()
    if not row:
        raise LookupError("Caregiver profile not found")
    return row


def update_caregiver_scopes(
    conn: sqlite3.Connection,
    code: str,
    caregiver_uid: str,
    consent_scopes: list[str],
    actor: str,
    region_code: str,
) -> dict[str, Any]:
    """Patient narrows or widens one profile's consented categories. Audit records both sets."""
    row = _active_caregiver(conn, code, caregiver_uid)
    if row["status"] != "active":
        raise PermissionError("Only active caregiver profiles can be updated")
    previous = _decode_caregiver_scopes(row["consent_scopes_json"])
    scopes = _normalise_caregiver_scopes(consent_scopes)
    ts = now_iso()
    conn.execute(
        "UPDATE patient_caregivers SET consent_scopes_json = ?, updated_at = ? WHERE id = ?",
        (json.dumps(scopes), ts, row["id"]),
    )
    append_audit(
        conn,
        actor=actor,
        role="caregiver_admin",
        action="caregiver_consent_updated",
        resource_type="patient_caregiver",
        resource_id=row["caregiver_uid"],
        region_code=region_code,
        detail={"code": code.upper(), "previous_scopes": previous, "consent_scopes": scopes},
    )
    return {"caregiver_uid": row["caregiver_uid"], "consent_scopes": scopes, "updated_at": ts}


def revoke_caregiver_access(
    conn: sqlite3.Connection,
    code: str,
    caregiver_uid: str,
    actor: str,
    region_code: str,
) -> dict[str, Any]:
    """Patient revokes a single caregiver profile without affecting the others."""
    row = _active_caregiver(conn, code, caregiver_uid)
    if row["status"] != "active":
        return {"caregiver_uid": row["caregiver_uid"], "status": row["status"], "already_revoked": True}
    ts = now_iso()
    conn.execute(
        "UPDATE patient_caregivers SET status = 'revoked', revoked_at = ?, updated_at = ? WHERE id = ?",
        (ts, ts, row["id"]),
    )
    scopes = _decode_caregiver_scopes(row["consent_scopes_json"])
    append_audit(
        conn,
        actor=actor,
        role="caregiver_admin",
        action="caregiver_access_revoked",
        resource_type="patient_caregiver",
        resource_id=row["caregiver_uid"],
        region_code=region_code,
        detail={"code": code.upper(), "consent_scopes": scopes},
    )
    return {"caregiver_uid": row["caregiver_uid"], "status": "revoked"}


def revoke_caregivers_for_patient(conn: sqlite3.Connection, code: str) -> int:
    ts = now_iso()
    cur = conn.execute(
        "UPDATE patient_caregivers SET status = 'revoked', revoked_at = ?, updated_at = ? WHERE code = ? AND status = 'active'",
        (ts, ts, code.upper()),
    )
    return cur.rowcount


def get_caregiver_digest(conn: sqlite3.Connection, raw_caregiver_code: str) -> dict[str, Any]:
    """Return a privacy-filtered digest containing only the categories the patient shared."""
    digest = sha256_hex((raw_caregiver_code or "").strip())
    cg = conn.execute(
        "SELECT * FROM patient_caregivers WHERE token_digest = ? AND status = 'active'",
        (digest,),
    ).fetchone()
    if not cg:
        raise PermissionError("Invalid or revoked caregiver access code")

    code = cg["code"]
    consent = conn.execute("SELECT 1 FROM consents WHERE code = ? AND status = 'active' LIMIT 1", (code,)).fetchone()
    if not consent:
        raise PermissionError("Patient consent is no longer active")

    scopes = _decode_caregiver_scopes(cg["consent_scopes_json"])
    allowed = set(scopes)
    result: dict[str, Any] = {
        "caregiver_uid": cg["caregiver_uid"],
        "caregiver_name": cg["caregiver_name"],
        "relationship": cg["relationship"],
        "patient_code": code,
        "consent_scopes": scopes,
    }

    if "adherence" in allowed:
        adh = adherence_metrics(conn, days=7)
        pt_adh = next((p for p in adh.get("per_patient", []) if p.get("code") == code), None)
        result["adherence_7d_pct"] = pt_adh["adherence_pct"] if pt_adh else 0.0
        result["high_alert_missed_7d"] = pt_adh["high_alert_missed"] if pt_adh else 0

    if "urgent_alerts" in allowed:
        result["urgent_open_checkins"] = [
            dict(r) for r in conn.execute(
                "SELECT checkin_uid, urgency, emergency, status, created_at FROM patient_checkins "
                "WHERE code = ? AND status != 'reviewed' AND urgency IN ('urgent', 'high') ORDER BY id DESC LIMIT 5",
                (code,),
            ).fetchall()
        ]

    if "medication_status" in allowed:
        result["open_medication_discrepancies"] = conn.execute(
            "SELECT COUNT(*) AS c FROM med_discrepancies WHERE code = ? AND status = 'open'",
            (code,),
        ).fetchone()["c"]

    if "urgent_readings" in allowed:
        latest_bp = conn.execute(
            "SELECT value_num, observed_at, interpretation FROM observations "
            "WHERE code = ? AND loinc_code = '8480-6' ORDER BY observed_at DESC LIMIT 1",
            (code,),
        ).fetchone()
        result["latest_systolic_bp"] = dict(latest_bp) if latest_bp else None

    result["privacy_note"] = (
        "Caregiver view shows only the categories the patient shared; clinical drafts and AI pre-reads are excluded."
    )
    return result


def get_teleconsult_credits(conn: sqlite3.Connection, code: str) -> int:
    row = conn.execute("SELECT teleconsult_credits FROM patient_credits WHERE code = ?", (code.upper(),)).fetchone()
    return int(row["teleconsult_credits"]) if row else 0


def add_teleconsult_credits(conn: sqlite3.Connection, code: str, delta: int) -> int:
    code = code.upper()
    cur = get_teleconsult_credits(conn, code)
    new_val = max(0, cur + int(delta))
    conn.execute(
        """INSERT INTO patient_credits (code, teleconsult_credits, updated_at)
           VALUES (?, ?, ?)
           ON CONFLICT(code) DO UPDATE SET teleconsult_credits = excluded.teleconsult_credits, updated_at = excluded.updated_at""",
        (code, new_val, now_iso()),
    )
    return new_val


def consume_teleconsult_credit(conn: sqlite3.Connection, code: str, reason: str, region_code: str) -> int:
    cur = get_teleconsult_credits(conn, code)
    if cur <= 0:
        raise ValueError("No tele-consult credits remaining; purchase a Care Pack or upgrade plan.")
    new_val = add_teleconsult_credits(conn, code, -1)
    append_audit(
        conn,
        actor=f"patient:{code.upper()}",
        role="patient",
        action="teleconsult_credit_reserved",
        resource_type="patient_credits",
        resource_id=code.upper(),
        region_code=region_code,
        detail={"remaining": new_val, "reason": reason[:120]},
    )
    return new_val


def build_patient_portable_fhir(conn: sqlite3.Connection, code: str) -> dict[str, Any]:
    """Export a patient-safe FHIR R4 $everything bundle (strips draft AI CarePlans and unsigned reports)."""
    bundle = build_fhir_everything(conn, code.upper())
    safe_entries = []
    for entry in bundle.get("entry", []):
        res = entry.get("resource") or {}
        rtype = res.get("resourceType")
        if rtype == "CarePlan" and res.get("status") == "draft":
            continue
        if rtype == "DiagnosticReport" and res.get("status") != "final":
            continue
        if rtype in ("Task", "RiskAssessment"):
            continue
        safe_entries.append(entry)
    bundle["entry"] = safe_entries
    bundle["total"] = len(safe_entries)
    return bundle
