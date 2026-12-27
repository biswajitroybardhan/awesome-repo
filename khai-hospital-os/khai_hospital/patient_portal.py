"""Secure patient portal and patient-engagement layer.

This module exposes a deliberately narrow, patient-scoped view of the hospital
record. It is subordinate to the same consent, audit, entitlement, and
clinician-in-the-loop rules as the staff application:

* A patient receives a high-entropy access code plus a six-digit PIN from an
  authorised staff member. Only the SHA-256 digest of the access code and a
  PBKDF2 hash of the PIN are stored.
* Portal sessions are short-lived JWTs scoped to one patient code. They cannot
  be used against staff APIs.
* Patients may see their own medication instructions and dose schedule,
  clinician-signed diagnostic reports, follow-up appointments, care-gap prompts,
  and general education. They never see AI pre-reads, draft reports, other
  patients, or staff-only queues.
* Check-ins, refill requests, appointment requests, and medication self-reports
  create auditable human review work. Nothing is prescribed, diagnosed,
  refilled, or scheduled autonomously.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

import jwt

from .billing import check_entitlement, check_patient_feature_entitlement
from .db import now_iso
from .medication_adherence import adherence_metrics, list_doses, plan_snapshot, record_dose
from .result_explanations import RULE_VERSION as RESULT_EXPLANATION_RULE_VERSION
from .result_explanations import explain_released_results
from .security import append_audit, hash_password, sha256_hex, verify_password

PORTAL_RULE_VERSION = "patient-portal-r1"
PORTAL_SESSION_SCOPE = "patient_portal"
LOGIN_WINDOW_MINUTES = 15
MAX_LOGIN_FAILURES = 5

# Local, conservative slot-suggestion policy. This is NOT a live EMR calendar:
# it checks scheduled follow-ups and pending suggested slots in this appliance.
APPOINTMENT_SLOT_CAPACITY = 3
APPOINTMENT_SLOT_HOURS = {
    "any": (10, 11, 9, 14, 15, 16, 17, 18),
    "morning": (9, 10, 11),
    "afternoon": (14, 15, 16),
    "evening": (17, 18),
}
APPOINTMENT_WINDOW_LABELS = {
    "any": "any clinic window",
    "morning": "morning (09:00-12:00)",
    "afternoon": "afternoon (14:00-17:00)",
    "evening": "evening (17:00-19:00)",
}
APPOINTMENT_AVAILABILITY_BASIS = (
    "Local availability check against scheduled follow-ups and pending suggested slots "
    f"(capacity {APPOINTMENT_SLOT_CAPACITY} per hour); not a live hospital EMR calendar."
)

# Seeded only when KHAI_SEED_DEMO=1. The demo access is intentionally listed in
# the documentation so evaluators can open the portal without staff intervention.
DEMO_PORTAL_CODE = "khai-portal-demo-SGP01-2026"
DEMO_PORTAL_PIN = "246810"

SAFETY_NOTICE = (
    "This portal supports your care team; it is not an emergency service and "
    "does not provide a diagnosis. For chest pain, severe breathlessness, "
    "fainting, sudden weakness, severe bleeding, or thoughts of self-harm, "
    "contact local emergency services now."
)

SYMPTOM_LABELS: dict[str, str] = {
    "chest_pain": "Chest pain or pressure",
    "breathlessness": "Severe breathlessness",
    "fainting": "Fainting or loss of consciousness",
    "confusion": "New confusion",
    "one_sided_weakness": "Sudden weakness or numbness on one side",
    "severe_bleeding": "Severe or uncontrolled bleeding",
    "self_harm": "Thoughts of self-harm",
    "fever": "Fever",
    "cough": "Cough",
    "sore_throat": "Sore throat",
    "nausea": "Nausea or vomiting",
    "diarrhoea": "Diarrhoea",
    "headache": "Headache",
    "dizziness": "Dizziness",
    "rash": "Rash",
    "swelling": "Swelling",
    "low_appetite": "Poor appetite",
    "tiredness": "Unusual tiredness",
    "pain": "Pain",
    "other": "Other symptom",
}

EMERGENCY_SYMPTOMS = {
    "chest_pain",
    "breathlessness",
    "fainting",
    "confusion",
    "one_sided_weakness",
    "severe_bleeding",
    "self_harm",
}

EDUCATION_LIBRARY: dict[str, dict[str, Any]] = {
    "hypertension": {
        "title": "Blood pressure: everyday checks",
        "summary": "Measure at the same time, sit quietly for five minutes, and record the reading. Bring your log to your next review.",
        "checklist": [
            "Use a validated upper-arm cuff and the correct cuff size.",
            "Rest for five minutes before measuring; keep feet flat and back supported.",
            "Do not adjust medicines on your own; report repeated high or low readings.",
        ],
    },
    "diabetes_t2": {
        "title": "Diabetes: meals, glucose and foot care",
        "summary": "Consistent meals, activity, and glucose records help your care team spot patterns. Check your feet daily for cuts or blisters.",
        "checklist": [
            "Record glucose with the context (fasting, before or after food).",
            "Carry a fast sugar source if you are at risk of low glucose.",
            "Report repeated lows, persistent thirst, or a foot wound promptly.",
        ],
    },
    "prediabetes": {
        "title": "Prediabetes: small, sustainable changes",
        "summary": "Regular activity, fibre-rich meals, and gradual weight change can reduce progression risk. Your care team can set realistic goals with you.",
        "checklist": [
            "Aim for regular movement you can maintain.",
            "Choose water over sugary drinks most of the time.",
            "Keep scheduled follow-up tests; do not self-diagnose from one reading.",
        ],
    },
    "ckd_stage3": {
        "title": "Kidney health: protect what is working",
        "summary": "Kidney function is monitored over time. Avoid unprescribed painkillers and ask before starting supplements or new medicines.",
        "checklist": [
            "Keep blood pressure and glucose reviews up to date.",
            "Ask your clinician before using NSAIDs or herbal supplements.",
            "Report swelling, reduced urine, or persistent nausea.",
        ],
    },
    "pulmonary_nodule": {
        "title": "Lung nodule follow-up",
        "summary": "Most small nodules are monitored rather than treated immediately. Keep imaging appointments and report new cough, blood, or breathlessness.",
        "checklist": [
            "Attend the surveillance scan your clinician recommends.",
            "Do not smoke; ask for cessation support if needed.",
            "Seek urgent care for coughing blood or worsening breathlessness.",
        ],
    },
    "general": {
        "title": "Getting the most from your care plan",
        "summary": "Keep medication, symptom, and appointment information together. Ask questions when instructions are unclear.",
        "checklist": [
            "Use the medication card as a reminder, not as a replacement for the label.",
            "Report side effects before changing a dose.",
            "Keep your contact details and preferred language up to date.",
        ],
    },
}


class PortalError(Exception):
    """A safe, API-ready patient-portal error."""

    def __init__(self, message: str, *, status: int = 400, code: str = "bad_request", extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.extra = extra or {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _is_expired(value: Any) -> bool:
    parsed = _parse_dt(value)
    return bool(parsed and parsed <= _utcnow())


def _patient(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM patients WHERE code = ?", ((code or "").upper(),)).fetchone()
    if not row:
        raise PortalError("Patient not found", status=404, code="not_found")
    return row


def _active_consent(conn: sqlite3.Connection, code: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM consents WHERE code = ? AND status = 'active' ORDER BY id DESC LIMIT 1",
        (code.upper(),),
    ).fetchone()


def require_feature(conn: sqlite3.Connection, feature: str = "patient_portal") -> None:
    allowed, reason = check_entitlement(conn, feature=feature)
    if not allowed:
        raise PortalError(reason, status=402, code="entitlement_required")


def _audit(
    conn: sqlite3.Connection,
    *,
    actor: str,
    role: str,
    action: str,
    resource_type: str,
    resource_id: str,
    region_code: str,
    detail: dict[str, Any] | None = None,
) -> None:
    append_audit(
        conn,
        actor=actor,
        role=role,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        region_code=region_code or "SG",
        detail=detail or {},
    )


def _create_task(
    conn: sqlite3.Connection,
    *,
    code: str,
    task_type: str,
    owner_role: str,
    priority: str,
    title: str,
    detail: str,
    sla_hours: int,
) -> str:
    task_uid = f"PTT-{uuid.uuid4().hex[:10].upper()}"
    conn.execute(
        """INSERT INTO review_tasks
           (task_uid, code, task_type, owner_role, priority, title, detail, status,
            sla_due_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)""",
        (
            task_uid,
            code.upper(),
            task_type,
            owner_role,
            priority,
            title[:200],
            detail[:4000],
            _iso(_utcnow() + timedelta(hours=max(1, sla_hours))),
            now_iso(),
        ),
    )
    return task_uid


def _record_login(conn: sqlite3.Connection, token_uid: str, success: bool, ip_address: str = "") -> None:
    conn.execute(
        """INSERT INTO patient_portal_login_events
           (token_uid, success, ip_hash, attempted_at)
           VALUES (?, ?, ?, ?)""",
        (
            token_uid,
            1 if success else 0,
            sha256_hex((ip_address or "").strip())[:32],
            now_iso(),
        ),
    )


def issue_access(
    conn: sqlite3.Connection,
    *,
    code: str,
    actor: str,
    role: str,
    region_code: str,
    label: str = "",
    ttl_hours: int = 72,
    pin: str | None = None,
    allow_consumer_entitlement: bool = False,
) -> dict[str, Any]:
    """Issue a one-time-display access code and PIN for a consented patient."""
    code = (code or "").strip().upper()
    patient = _patient(conn, code)
    if not _active_consent(conn, code):
        raise PortalError(
            "Active patient consent is required before portal access can be issued",
            status=403,
            code="consent_required",
        )
    if allow_consumer_entitlement:
        ok, reason = check_patient_feature_entitlement(conn, code, "patient_portal")
        if not ok:
            raise PortalError(reason, status=402, code="entitlement_required")
    else:
        require_feature(conn, "patient_portal")

    try:
        ttl = max(1, min(720, int(ttl_hours)))
    except (TypeError, ValueError):
        raise PortalError("ttl_hours must be an integer between 1 and 720") from None

    raw_pin = str(pin or "").strip()
    if raw_pin and (not raw_pin.isdigit() or not 4 <= len(raw_pin) <= 8):
        raise PortalError("PIN must be 4 to 8 digits")
    if not raw_pin:
        raw_pin = f"{secrets.randbelow(900000) + 100000:06d}"

    access_code = f"khai-pt-{secrets.token_urlsafe(24)}"
    token_uid = f"PPT-{uuid.uuid4().hex[:10].upper()}"
    expires_at = _iso(_utcnow() + timedelta(hours=ttl))
    ts = now_iso()
    conn.execute(
        """INSERT INTO patient_portal_tokens
           (token_uid, code, token_digest, pin_hash, label, status, expires_at,
            created_by, created_at)
           VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?)""",
        (
            token_uid,
            code,
            sha256_hex(access_code),
            hash_password(raw_pin),
            (label or "Patient portal").strip()[:80],
            expires_at,
            actor,
            ts,
        ),
    )
    _audit(
        conn,
        actor=actor,
        role=role,
        action="patient_portal_access_issued",
        resource_type="patient_portal_token",
        resource_id=token_uid,
        region_code=region_code,
        detail={"code": code, "label": label[:80], "expires_at": expires_at},
    )
    return {
        "ok": True,
        "code": code,
        "token_uid": token_uid,
        "access_code": access_code,
        "pin": raw_pin,
        "label": (label or "Patient portal").strip()[:80],
        "expires_at": expires_at,
        "patient_code": patient["code"],
        "notice": "Give the access code and PIN to the patient through a verified channel. They are shown only once.",
    }


def seed_demo_access(conn: sqlite3.Connection, code: str = "SGP01") -> None:
    """Create the documented demo portal access once, only in seeded environments."""
    digest = sha256_hex(DEMO_PORTAL_CODE)
    if conn.execute("SELECT 1 FROM patient_portal_tokens WHERE token_digest = ?", (digest,)).fetchone():
        return
    if not conn.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
        return
    if not _active_consent(conn, code):
        return
    ts = now_iso()
    expires_at = _iso(_utcnow() + timedelta(days=30))
    conn.execute(
        """INSERT INTO patient_portal_tokens
           (token_uid, code, token_digest, pin_hash, label, status, expires_at,
            created_by, created_at)
           VALUES (?, ?, ?, ?, 'Demo patient portal', 'active', ?, 'system_seed', ?)""",
        (
            "PPT-DEMO-SGP01",
            code,
            digest,
            hash_password(DEMO_PORTAL_PIN),
            expires_at,
            ts,
        ),
    )
    _audit(
        conn,
        actor="system_seed",
        role="admin",
        action="patient_portal_demo_access_seeded",
        resource_type="patient_portal_token",
        resource_id="PPT-DEMO-SGP01",
        region_code="SG",
        detail={"code": code, "expires_at": expires_at},
    )


def authenticate_access(
    conn: sqlite3.Connection,
    *,
    access_code: str,
    pin: str,
    ip_address: str = "",
    region_code: str = "SG",
) -> sqlite3.Row:
    """Validate an access code + PIN, with a small persistent lockout window."""
    access_code = (access_code or "").strip()
    pin = str(pin or "").strip()
    if not access_code or not pin:
        raise PortalError("Access code and PIN are required", status=401, code="invalid_credentials")

    row = conn.execute(
        "SELECT * FROM patient_portal_tokens WHERE token_digest = ?",
        (sha256_hex(access_code),),
    ).fetchone()
    if not row:
        raise PortalError("Invalid access code or PIN", status=401, code="invalid_credentials")

    if row["status"] != "active" or _is_expired(row["expires_at"]):
        raise PortalError("This portal access has expired", status=401, code="access_expired")

    cutoff = _iso(_utcnow() - timedelta(minutes=LOGIN_WINDOW_MINUTES))
    failures = conn.execute(
        """SELECT COUNT(*) AS c FROM patient_portal_login_events
           WHERE token_uid = ? AND success = 0 AND attempted_at >= ?""",
        (row["token_uid"], cutoff),
    ).fetchone()["c"]
    if failures >= MAX_LOGIN_FAILURES:
        raise PortalError(
            "Too many failed attempts. Ask your care team for a new access code.",
            status=429,
            code="too_many_attempts",
        )

    if not verify_password(pin, row["pin_hash"]):
        _record_login(conn, row["token_uid"], False, ip_address)
        conn.commit()
        raise PortalError("Invalid access code or PIN", status=401, code="invalid_credentials")

    if not _active_consent(conn, row["code"]):
        raise PortalError(
            "The patient consent for portal access is not active",
            status=403,
            code="consent_required",
        )

    _record_login(conn, row["token_uid"], True, ip_address)
    conn.execute(
        "UPDATE patient_portal_tokens SET last_used_at = ? WHERE token_uid = ?",
        (now_iso(), row["token_uid"]),
    )
    _audit(
        conn,
        actor=f"patient:{row['code']}",
        role="patient",
        action="patient_portal_login",
        resource_type="patient_portal_token",
        resource_id=row["token_uid"],
        region_code=region_code or "SG",
        detail={"code": row["code"]},
    )
    conn.commit()
    return row


def issue_session(code: str, token_uid: str, secret: str, ttl_hours: int = 2) -> str:
    now = _utcnow()
    payload = {
        "sub": f"portal:{code.upper()}",
        "name": f"Patient {code.upper()}",
        "role": "patient",
        "scope": PORTAL_SESSION_SCOPE,
        "code": code.upper(),
        "token_uid": token_uid,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=max(1, int(ttl_hours)))).timestamp()),
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_session(token: str, secret: str) -> dict[str, Any] | None:
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"])
    except Exception:
        return None
    if claims.get("scope") != PORTAL_SESSION_SCOPE or not claims.get("code") or not claims.get("token_uid"):
        return None
    return claims


def validate_session(conn: sqlite3.Connection, claims: dict[str, Any]) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM patient_portal_tokens WHERE token_uid = ?",
        (claims.get("token_uid"),),
    ).fetchone()
    if not row or row["status"] != "active" or _is_expired(row["expires_at"]):
        raise PortalError("Portal session is no longer valid", status=401, code="invalid_session")
    if str(claims.get("code") or "").upper() != row["code"].upper():
        raise PortalError("Portal session does not match this record", status=401, code="invalid_session")
    _patient(conn, row["code"])
    if not _active_consent(conn, row["code"]):
        raise PortalError("Patient consent is no longer active", status=403, code="consent_required")
    return row


def revoke_access(
    conn: sqlite3.Connection,
    *,
    token_uid: str,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM patient_portal_tokens WHERE token_uid = ?", (token_uid,)).fetchone()
    if not row:
        raise PortalError("Portal access not found", status=404, code="not_found")
    conn.execute(
        "UPDATE patient_portal_tokens SET status = 'revoked', revoked_at = ? WHERE token_uid = ?",
        (now_iso(), token_uid),
    )
    _audit(
        conn,
        actor=actor,
        role=role,
        action="patient_portal_access_revoked",
        resource_type="patient_portal_token",
        resource_id=token_uid,
        region_code=region_code,
        detail={"code": row["code"]},
    )
    return {"ok": True, "token_uid": token_uid, "status": "revoked"}


def revoke_all_for_patient(
    conn: sqlite3.Connection,
    *,
    code: str,
    actor: str,
    role: str,
    region_code: str,
) -> int:
    count = conn.execute(
        "SELECT COUNT(*) AS c FROM patient_portal_tokens WHERE code = ? AND status = 'active'",
        (code.upper(),),
    ).fetchone()["c"]
    if count:
        conn.execute(
            "UPDATE patient_portal_tokens SET status = 'revoked', revoked_at = ? WHERE code = ? AND status = 'active'",
            (now_iso(), code.upper()),
        )
        _audit(
            conn,
            actor=actor,
            role=role,
            action="patient_portal_access_bulk_revoked",
            resource_type="patient_portal_token",
            resource_id=code.upper(),
            region_code=region_code,
            detail={"code": code.upper(), "count": count, "reason": "consent_revoked"},
        )
    return count


def _patient_profile(patient: sqlite3.Row) -> dict[str, Any]:
    try:
        conditions = json.loads(patient["conditions_json"] or "[]")
    except (TypeError, ValueError):
        conditions = []
    return {
        "code": patient["code"],
        "age_band": patient["age_band"],
        "sex": patient["sex"],
        "ward_or_clinic": patient["ward_or_clinic"],
        "region_code": patient["region_code"],
        "conditions": conditions,
        "assigned_clinician": patient["assigned_clinician"],
        "risk_tier": patient["risk_tier"],
    }


def _home_readings(conn: sqlite3.Connection, crypto: Any, code: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT date, completeness, updated_at, payload_enc FROM day_records WHERE code = ? ORDER BY date DESC LIMIT 7",
        (code,),
    ).fetchall()
    readings: list[dict[str, Any]] = []
    for row in rows:
        try:
            record = crypto.decrypt_json(row["payload_enc"])
        except Exception:
            continue
        vitals = record.get("vitals") if isinstance(record, dict) else {}
        if not isinstance(vitals, dict):
            vitals = {}
        readings.append(
            {
                "date": row["date"],
                "completeness": row["completeness"],
                "updated_at": row["updated_at"],
                "systolic": vitals.get("bp_sys"),
                "diastolic": vitals.get("bp_dia"),
                "pulse": vitals.get("pulse"),
                "glucose": vitals.get("glucose"),
                "glucose_context": vitals.get("glucose_context"),
                "weight": vitals.get("weight"),
                "note": str(record.get("note") or "")[:300] if isinstance(record, dict) else "",
            }
        )
    return readings


def _patient_adherence(conn: sqlite3.Connection, code: str) -> dict[str, Any]:
    metrics = adherence_metrics(conn, days=7)
    for item in metrics.get("per_patient", []):
        if item.get("code") == code:
            return item
    return {
        "code": code,
        "due": 0,
        "on_time": 0,
        "late": 0,
        "skipped": 0,
        "missed": 0,
        "held": 0,
        "high_alert_missed": 0,
        "adherence_pct": 0.0,
        "on_time_pct": 0.0,
    }


def _medications(conn: sqlite3.Connection, code: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for plan in plan_snapshot(conn, code=code, active_only=True):
        items.append(
            {
                "order_uid": plan["order_uid"],
                "medication_name": plan["medication_name"],
                "dose": plan["dose"],
                "frequency": plan["frequency"],
                "route": plan.get("route", ""),
                "food_relation": plan.get("food_relation", ""),
                "instruction": plan.get("instruction", ""),
                "high_alert": bool(plan.get("high_alert")),
                "needs_review": bool(plan.get("needs_review")),
                "next_dose_local": plan.get("next_dose_local", ""),
                "next_dose_slot": plan.get("next_dose_slot", ""),
                "days_supply": plan.get("days_supply"),
                "times": plan.get("times", []),
            }
        )
    return items


def _doses(conn: sqlite3.Connection, code: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for dose in list_doses(conn, code=code, hours_ahead=48, hours_back=48):
        items.append(
            {
                "id": dose["id"],
                "order_uid": dose["order_uid"],
                "medication_name": dose["medication_name"],
                "dose": dose["dose"],
                "scheduled_local": dose["scheduled_local"],
                "window_local": dose["window_local"],
                "status": dose["status"],
                "timing": dose["timing"],
                "overdue": bool(dose["overdue"]),
                "high_alert": bool(dose["high_alert"]),
                "can_confirm": bool(dose["can_confirm"]),
            }
        )
    return items


def _results(conn: sqlite3.Connection, code: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT study_uid, modality, study_type, department, signed_at, clinician_report, signed_by
           FROM diagnostic_studies
           WHERE code = ? AND status = 'signed_off' AND clinician_report <> ''
           ORDER BY signed_at DESC LIMIT 20""",
        (code,),
    ).fetchall()
    return [
        {
            "study_uid": row["study_uid"],
            "modality": row["modality"],
            "study_type": row["study_type"],
            "department": row["department"],
            "released_at": row["signed_at"],
            "report": row["clinician_report"],
            "signed_by": row["signed_by"],
            "release_note": "Released after clinician sign-off. AI pre-reads and draft reports are not shown here.",
        }
        for row in rows
    ]


def _followups(conn: sqlite3.Connection, code: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT followup_uid, channel, followup_type, scheduled_for, status, summary
           FROM followups WHERE code = ? ORDER BY scheduled_for DESC LIMIT 20""",
        (code,),
    ).fetchall()
    return [dict(row) for row in rows]


def _requests(conn: sqlite3.Connection, code: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT r.request_uid, r.request_type, r.order_uid, r.status, r.requested_for,
                 r.preferred_window, r.mode, r.reason, r.resolution_note, r.created_at,
                 r.updated_at, r.suggested_for, r.suggested_window, r.confirmed_by_role,
                 r.confirmed_at, r.followup_uid, o.medication_name
          FROM patient_requests r
          LEFT JOIN med_orders o ON o.order_uid = r.order_uid
          WHERE r.code = ? ORDER BY r.id DESC LIMIT 30""",
        (code,),
    ).fetchall()
    return [dict(row) for row in rows]


def _checkins(conn: sqlite3.Connection, code: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT checkin_uid, symptoms_json, severity, urgency, response_text, status,
                  created_at, reviewed_at
           FROM patient_checkins WHERE code = ? ORDER BY id DESC LIMIT 20""",
        (code,),
    ).fetchall()
    items = []
    for row in rows:
        try:
            symptoms = json.loads(row["symptoms_json"] or "[]")
        except (TypeError, ValueError):
            symptoms = []
        items.append(
            {
                "checkin_uid": row["checkin_uid"],
                "symptoms": [
                    SYMPTOM_LABELS.get(str(symptom), str(symptom).replace("_", " "))
                    for symptom in symptoms
                ],
                "severity": row["severity"],
                "urgency": row["urgency"],
                "response_text": row["response_text"],
                "status": row["status"],
                "created_at": row["created_at"],
                "reviewed_at": row["reviewed_at"],
            }
        )
    return items


def _care_gaps(
    conn: sqlite3.Connection,
    *,
    code: str,
    patient: sqlite3.Row,
    meds: list[dict[str, Any]],
    adherence: dict[str, Any],
    readings: list[dict[str, Any]],
    followups: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    active_orders = conn.execute(
        "SELECT order_uid, medication_name FROM med_orders WHERE code = ? AND status = 'active'",
        (code,),
    ).fetchall()
    planned = {med["order_uid"] for med in meds}
    for order in active_orders:
        if order["order_uid"] not in planned:
            gaps.append(
                {
                    "gap_code": "medication_plan_missing",
                    "title": f"Medication instructions need review: {order['medication_name']}",
                    "detail": "This active medicine does not yet have a complete administration plan. Ask your pharmacist before changing how you take it.",
                    "priority": "high",
                    "action": "Contact your pharmacy or care team.",
                }
            )
    for med in meds:
        if med["needs_review"]:
            gaps.append(
                {
                    "gap_code": "medication_plan_review",
                    "title": f"Confirm instructions: {med['medication_name']}",
                    "detail": "Your care team has flagged the timing or food instructions for pharmacist review.",
                    "priority": "medium",
                    "action": "Check the medication card and ask your pharmacist if anything is unclear.",
                }
            )

    if not readings:
        gaps.append(
            {
                "gap_code": "home_readings_missing",
                "title": "No recent home readings",
                "detail": "There are no home blood pressure, glucose, or weight readings in the portal yet.",
                "priority": "medium",
                "action": "Log a reading when you next measure at home.",
            }
        )

    if int(adherence.get("missed") or 0) > 0:
        gaps.append(
            {
                "gap_code": "missed_doses",
                "title": "Missed doses in the last 7 days",
                "detail": f"{int(adherence['missed'])} scheduled dose(s) were not confirmed. This may be a recording gap rather than a missed medicine.",
                "priority": "high" if int(adherence.get("high_alert_missed") or 0) else "medium",
                "action": "Review your medicine card and tell your care team if you are having trouble taking it.",
            }
        )

    now = _utcnow()
    future_followups = []
    for followup in followups:
        due = _parse_dt(followup.get("scheduled_for"))
        if followup.get("status") == "scheduled" and due and due < now:
            gaps.append(
                {
                    "gap_code": "followup_overdue",
                    "title": "Follow-up appointment is overdue",
                    "detail": "A scheduled review time has passed. Your care team may need to contact you.",
                    "priority": "high",
                    "action": "Request a new appointment or contact your coordinator.",
                }
            )
        elif followup.get("status") == "scheduled" and due and due >= now:
            future_followups.append(followup)
    if patient["risk_tier"] in ("high", "critical") and not future_followups:
        gaps.append(
            {
                "gap_code": "followup_not_scheduled",
                "title": "No upcoming follow-up on file",
                "detail": "Your record is flagged for closer review, but no future follow-up is currently scheduled.",
                "priority": "medium",
                "action": "Use the appointment request form or contact your care team.",
            }
        )

    # Refill prompt: use the most recent dispense and the plan's days supply.
    for med in meds:
        days_supply = med.get("days_supply")
        if not days_supply:
            continue
        row = conn.execute(
            "SELECT dispensed_at FROM med_dispenses WHERE order_uid = ? ORDER BY id DESC LIMIT 1",
            (med["order_uid"],),
        ).fetchone()
        dispensed = _parse_dt(row["dispensed_at"]) if row else None
        if dispensed and (now - dispensed).days >= max(1, int(days_supply) - 5):
            gaps.append(
                {
                    "gap_code": "refill_due",
                    "title": f"Refill may be due: {med['medication_name']}",
                    "detail": "The recorded supply may be running low. This is a prompt, not an automatic refill.",
                    "priority": "medium",
                    "action": "Send a refill request for pharmacist review.",
                }
            )

    # Keep the portal focused: highest priority first, then stable order.
    rank = {"high": 0, "medium": 1, "low": 2}
    gaps.sort(key=lambda item: rank.get(item["priority"], 3))
    seen = set()
    unique = []
    for gap in gaps:
        if gap["gap_code"] in seen:
            continue
        seen.add(gap["gap_code"])
        unique.append(gap)
    return unique[:8]


def _education(patient: sqlite3.Row) -> list[dict[str, Any]]:
    try:
        conditions = json.loads(patient["conditions_json"] or "[]")
    except (TypeError, ValueError):
        conditions = []
    items = []
    for condition in conditions:
        card = EDUCATION_LIBRARY.get(str(condition))
        if card and card["title"] not in {item["title"] for item in items}:
            items.append({**card, "for_condition": str(condition)})
    if not items:
        items.append({**EDUCATION_LIBRARY["general"], "for_condition": "general"})
    return items[:4]


def build_portal_summary(conn: sqlite3.Connection, crypto: Any, code: str) -> dict[str, Any]:
    code = code.upper()
    patient = _patient(conn, code)
    consent = _active_consent(conn, code)
    if not consent:
        raise PortalError("Patient consent is not active", status=403, code="consent_required")
    readings = _home_readings(conn, crypto, code)
    meds = _medications(conn, code)
    doses = _doses(conn, code)
    adherence = _patient_adherence(conn, code)
    followups = _followups(conn, code)
    results = _results(conn, code)
    requests = _requests(conn, code)
    checkins = _checkins(conn, code)
    gaps = _care_gaps(
        conn,
        code=code,
        patient=patient,
        meds=meds,
        adherence=adherence,
        readings=readings,
        followups=followups,
    )
    return {
        "rule_version": PORTAL_RULE_VERSION,
        "generated_at": now_iso(),
        "patient": _patient_profile(patient),
        "consent": {
            "purpose": consent["purpose"],
            "version": consent["consent_version"],
            "granted_at": consent["granted_at"],
            "language": consent["language"],
        },
        "home_readings": readings,
        "medications": meds,
        "doses": doses,
        "adherence": adherence,
        "results": results,
        "result_explanations": explain_released_results(conn, results),
        "result_explanation_rule_version": RESULT_EXPLANATION_RULE_VERSION,
        "followups": followups,
        "requests": requests,
        "checkins": checkins,
        "care_gaps": gaps,
        "education": _education(patient),
        "safety_notice": SAFETY_NOTICE,
        "emergency_note": "If you think this is an emergency, do not wait for the portal. Call local emergency services.",
    }


def submit_checkin(
    conn: sqlite3.Connection,
    *,
    code: str,
    body: dict[str, Any],
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    code = code.upper()
    _patient(conn, code)
    if not _active_consent(conn, code):
        raise PortalError("Patient consent is not active", status=403, code="consent_required")

    raw_symptoms = body.get("symptoms") or []
    if isinstance(raw_symptoms, str):
        raw_symptoms = [raw_symptoms]
    symptoms = []
    for item in raw_symptoms if isinstance(raw_symptoms, list) else []:
        key = str(item).strip().lower().replace(" ", "_")[:40]
        if key and key in SYMPTOM_LABELS and key not in symptoms:
            symptoms.append(key)
    notes = str(body.get("notes") or "").strip()[:1000]
    if not symptoms and not notes:
        raise PortalError("Choose at least one symptom or add a short note")

    try:
        severity = max(1, min(5, int(body.get("severity") or 2)))
    except (TypeError, ValueError):
        raise PortalError("severity must be a number from 1 to 5") from None

    def _optional_int(name: str, minimum: int, maximum: int) -> int | None:
        value = body.get(name)
        if value in (None, ""):
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            raise PortalError(f"{name} must be a number") from None
        if not minimum <= parsed <= maximum:
            raise PortalError(f"{name} is outside the accepted range")
        return parsed

    temperature = body.get("temperature_c")
    if temperature not in (None, ""):
        try:
            temperature = round(float(temperature), 1)
        except (TypeError, ValueError):
            raise PortalError("temperature_c must be a number") from None
        if not 30 <= temperature <= 45:
            raise PortalError("temperature_c is outside the accepted range")
    else:
        temperature = None
    spo2 = _optional_int("spo2", 50, 100)
    systolic = _optional_int("systolic", 50, 300)
    diastolic = _optional_int("diastolic", 20, 200)

    red_flag = any(symptom in EMERGENCY_SYMPTOMS for symptom in symptoms)
    if spo2 is not None and spo2 < 92:
        red_flag = True
    if systolic is not None and (systolic < 90 or systolic >= 180):
        red_flag = True
    if diastolic is not None and diastolic >= 120:
        red_flag = True
    if temperature is not None and (temperature >= 39.0 or temperature < 35.0):
        red_flag = True

    urgency = "urgent" if red_flag or severity >= 4 else "high" if severity == 3 else "medium"
    sla_hours = 1 if urgency == "urgent" else 4 if urgency == "high" else 24
    if red_flag:
        response = (
            "Your symptoms may need emergency assessment. Call your local emergency number or go to the nearest "
            "emergency department now. Do not wait for a portal reply. If you are with someone, tell them how you feel. "
            "This check-in has also been sent to your care team."
        )
        if "self_harm" in symptoms:
            response += " If you may harm yourself, contact local emergency services or a crisis line and stay with someone you trust."
    elif urgency == "high":
        response = (
            "Your check-in has been sent for clinician review within 4 hours. If your symptoms get worse, seek urgent "
            "care instead of waiting for the portal. This is not a diagnosis."
        )
    else:
        response = (
            "Your check-in has been sent for review. Continue your agreed care plan and seek care if symptoms worsen. "
            "This is not a diagnosis and does not replace a clinical assessment."
        )

    checkin_uid = f"CHK-{uuid.uuid4().hex[:10].upper()}"
    task_uid = _create_task(
        conn,
        code=code,
        task_type="patient_symptom_checkin",
        owner_role="clinician",
        priority=urgency,
        title=f"Patient symptom check-in ({urgency}): {code}",
        detail=(
            f"Symptoms: {', '.join(SYMPTOM_LABELS.get(item, item) for item in symptoms) or 'free-text only'}. "
            f"Severity: {severity}/5. Vitals entered: temp={temperature or 'not given'}, "
            f"SpO2={spo2 if spo2 is not None else 'not given'}, BP={systolic or '?'}/{diastolic or '?'}. "
            f"Patient note: {notes or 'none'}. Review within SLA. Portal check-ins are not diagnoses."
        ),
        sla_hours=sla_hours,
    )
    ts = now_iso()
    conn.execute(
        """INSERT INTO patient_checkins
           (checkin_uid, code, symptoms_json, severity, temperature_c, spo2, systolic, diastolic,
            notes, urgency, emergency, response_text, status, task_uid, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)""",
        (
            checkin_uid,
            code,
            json.dumps(symptoms),
            severity,
            temperature,
            spo2,
            systolic,
            diastolic,
            notes,
            urgency,
            1 if red_flag else 0,
            response,
            task_uid,
            ts,
        ),
    )
    _audit(
        conn,
        actor=actor,
        role=role,
        action="patient_symptom_checkin_submitted",
        resource_type="patient_checkin",
        resource_id=checkin_uid,
        region_code=region_code,
        detail={"code": code, "urgency": urgency, "emergency": red_flag, "task_uid": task_uid},
    )
    return {
        "ok": True,
        "checkin_uid": checkin_uid,
        "task_uid": task_uid,
        "urgency": urgency,
        "emergency": red_flag,
        "response": response,
        "sla_hours": sla_hours,
        "notice": "This check-in is not a diagnosis. A clinician will review it; emergency symptoms need emergency care now.",
    }


def create_refill_request(
    conn: sqlite3.Connection,
    *,
    code: str,
    body: dict[str, Any],
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    code = code.upper()
    _patient(conn, code)
    order_uid = str(body.get("order_uid") or "").strip()
    if not order_uid:
        raise PortalError("order_uid is required")
    order = conn.execute(
        "SELECT * FROM med_orders WHERE order_uid = ? AND code = ?",
        (order_uid, code),
    ).fetchone()
    if not order:
        raise PortalError("Medication order not found", status=404, code="not_found")
    if order["status"] != "active":
        raise PortalError("Only an active medicine can be requested for refill")

    existing = conn.execute(
        """SELECT request_uid FROM patient_requests
           WHERE code = ? AND request_type = 'refill' AND order_uid = ?
             AND status IN ('submitted', 'acknowledged') LIMIT 1""",
        (code, order_uid),
    ).fetchone()
    if existing:
        raise PortalError(
            "A refill request for this medicine is already waiting for review",
            status=409,
            code="duplicate_request",
        )

    note = str(body.get("note") or "").strip()[:800]
    request_uid = f"REQ-{uuid.uuid4().hex[:10].upper()}"
    task_uid = _create_task(
        conn,
        code=code,
        task_type="patient_refill_request",
        owner_role="pharmacist",
        priority="high",
        title=f"Refill request: {order['medication_name']}",
        detail=(
            f"Patient requested a refill for {order['medication_name']} ({order['dose']}, {order['frequency']}). "
            f"Patient note: {note or 'none'}. Review supply, indication, and safety before approving. "
            "This is a request only; no refill has been authorised."
        ),
        sla_hours=24,
    )
    ts = now_iso()
    conn.execute(
        """INSERT INTO patient_requests
           (request_uid, code, request_type, order_uid, status, reason, task_uid, created_at, updated_at)
           VALUES (?, ?, 'refill', ?, 'submitted', ?, ?, ?, ?)""",
        (request_uid, code, order_uid, note, task_uid, ts, ts),
    )
    _audit(
        conn,
        actor=actor,
        role=role,
        action="patient_refill_requested",
        resource_type="patient_request",
        resource_id=request_uid,
        region_code=region_code,
        detail={"code": code, "order_uid": order_uid, "task_uid": task_uid},
    )
    return {
        "ok": True,
        "request_uid": request_uid,
        "task_uid": task_uid,
        "status": "submitted",
        "message": "Your refill request has been sent to the pharmacy for human review. It is not approved automatically.",
    }


def _slot_load(
    conn: sqlite3.Connection,
    slot_iso: str,
    *,
    code: str = "",
    exclude_request_uid: str = "",
) -> dict[str, Any]:
    """Count local booked follow-ups and pending suggestions for one hour slot."""
    booked = int(conn.execute(
        "SELECT COUNT(*) AS n FROM followups WHERE scheduled_for = ? AND status = 'scheduled'",
        (slot_iso,),
    ).fetchone()["n"])
    pending_sql = (
        "SELECT COUNT(*) AS n FROM patient_requests "
        "WHERE suggested_for = ? AND status IN ('submitted', 'acknowledged')"
    )
    pending_params: list[Any] = [slot_iso]
    if exclude_request_uid:
        pending_sql += " AND request_uid != ?"
        pending_params.append(exclude_request_uid)
    pending = int(conn.execute(pending_sql, pending_params).fetchone()["n"])
    patient_booked = 0
    patient_pending = 0
    if code:
        patient_booked = int(conn.execute(
            "SELECT COUNT(*) AS n FROM followups WHERE code = ? AND scheduled_for = ? AND status = 'scheduled'",
            (code, slot_iso),
        ).fetchone()["n"])
        patient_pending_sql = (
            "SELECT COUNT(*) AS n FROM patient_requests "
            "WHERE code = ? AND suggested_for = ? AND status IN ('submitted', 'acknowledged')"
        )
        patient_pending_params: list[Any] = [code, slot_iso]
        if exclude_request_uid:
            patient_pending_sql += " AND request_uid != ?"
            patient_pending_params.append(exclude_request_uid)
        patient_pending = int(conn.execute(patient_pending_sql, patient_pending_params).fetchone()["n"])
    conflict = (
        (booked + pending) >= APPOINTMENT_SLOT_CAPACITY
        or patient_booked > 0
        or patient_pending > 0
    )
    return {
        "booked": booked,
        "pending": pending,
        "patient_booked": patient_booked,
        "patient_pending": patient_pending,
        "conflict": conflict,
    }


def _candidate_appointment_slots(
    conn: sqlite3.Connection,
    requested_for: str,
    window: str,
    *,
    code: str = "",
    limit: int = 3,
    exclude_request_uid: str = "",
) -> list[dict[str, Any]]:
    """Return available, conflict-checked weekday slots; never books."""
    window = (window or "any").strip().lower()
    hours = APPOINTMENT_SLOT_HOURS.get(window, APPOINTMENT_SLOT_HOURS["any"])
    label = APPOINTMENT_WINDOW_LABELS.get(window, APPOINTMENT_WINDOW_LABELS["any"])
    now = _utcnow()
    day = (requested_for or "").strip()
    try:
        base = date.fromisoformat(day) if day else now.date() + timedelta(days=1)
    except ValueError:
        base = now.date() + timedelta(days=1)
    if base < now.date():
        base = now.date() + timedelta(days=1)

    candidates: list[dict[str, Any]] = []
    for offset in range(21):
        day_value = base + timedelta(days=offset)
        if day_value.weekday() >= 5:  # weekdays only
            continue
        for hour in hours:
            start = datetime.combine(day_value, datetime.min.time(), tzinfo=timezone.utc).replace(hour=hour)
            if start <= now + timedelta(minutes=60):
                continue
            slot_iso = _iso(start)
            load = _slot_load(conn, slot_iso, code=code, exclude_request_uid=exclude_request_uid)
            if load["conflict"]:
                continue
            candidates.append({
                "suggested_for": slot_iso,
                "suggested_window": window,
                "suggested_window_label": label,
                "suggested_end_hour": f"{(hour + 1) % 24:02d}:00",
                "booked": load["booked"],
                "pending": load["pending"],
                "available": True,
            })
            if len(candidates) >= max(1, limit):
                return candidates
    return candidates


def suggest_appointment_slots(
    conn: sqlite3.Connection,
    *,
    code: str,
    requested_for: str = "",
    window: str = "any",
    limit: int = 3,
) -> dict[str, Any]:
    """Read-only conflict-aware slot preview for the authenticated patient."""
    requested_for = (requested_for or "").strip()
    if requested_for:
        try:
            if date.fromisoformat(requested_for) < _utcnow().date():
                raise PortalError("requested_for cannot be in the past")
        except ValueError:
            raise PortalError("requested_for must use YYYY-MM-DD") from None
    window = (window or "any").strip().lower()
    if window not in APPOINTMENT_SLOT_HOURS:
        raise PortalError("preferred_window must be any, morning, afternoon, or evening")
    slots = _candidate_appointment_slots(conn, requested_for, window, code=code, limit=limit)
    return {
        "ok": True,
        "suggested_slots": slots,
        "availability_basis": APPOINTMENT_AVAILABILITY_BASIS,
        "note": "Suggested slots only; nothing is booked until you explicitly confirm a slot or a coordinator confirms it.",
    }


def _suggest_appointment_slot(
    conn: sqlite3.Connection,
    requested_for: str,
    window: str,
    *,
    code: str = "",
    exclude_request_uid: str = "",
) -> dict[str, Any]:
    """Suggest a conflict-checked slot (plus alternatives); never books automatically."""
    candidates = _candidate_appointment_slots(
        conn,
        requested_for,
        window,
        code=code,
        limit=3,
        exclude_request_uid=exclude_request_uid,
    )
    if not candidates:
        raise PortalError(
            "No appointment slots are currently available for that date and window; please choose another date or window.",
            status=409,
            code="no_slot_available",
        )
    primary = candidates[0]
    return {
        **primary,
        "alternatives": [c["suggested_for"] for c in candidates[1:]],
        "available_slots": candidates,
        "availability_basis": APPOINTMENT_AVAILABILITY_BASIS,
        "suggestion_note": (
            "Suggested slot only; no appointment is booked until you confirm this exact slot "
            "or a coordinator confirms it."
        ),
    }


def create_appointment_request(
    conn: sqlite3.Connection,
    *,
    code: str,
    body: dict[str, Any],
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    code = code.upper()
    _patient(conn, code)
    requested_for = str(body.get("requested_for") or "").strip()
    if requested_for:
        try:
            parsed_date = date.fromisoformat(requested_for)
        except ValueError:
            raise PortalError("requested_for must use YYYY-MM-DD") from None
        if parsed_date < _utcnow().date():
            raise PortalError("requested_for cannot be in the past")
    window = str(body.get("preferred_window") or "any").strip().lower()
    if window not in ("any", "morning", "afternoon", "evening"):
        raise PortalError("preferred_window must be any, morning, afternoon, or evening")
    mode = str(body.get("mode") or "in_person").strip().lower()
    if mode not in ("in_person", "video", "phone"):
        raise PortalError("mode must be in_person, video, or phone")
    reason = str(body.get("reason") or "").strip()[:800]
    if not requested_for and not reason:
        raise PortalError("Choose a preferred date or describe what you need")

    chosen_slot = str(body.get("suggested_for") or "").strip()
    if chosen_slot:
        offered = _candidate_appointment_slots(conn, requested_for, window, code=code, limit=8)
        chosen = next((c for c in offered if c["suggested_for"] == chosen_slot), None)
        if chosen is None:
            raise PortalError(
                "That suggested slot is no longer available; choose one of the currently offered slots.",
                status=409,
                code="slot_unavailable",
                extra={"available_slots": offered, "availability_basis": APPOINTMENT_AVAILABILITY_BASIS},
            )
        suggestion = {
            **chosen,
            "alternatives": [c["suggested_for"] for c in offered if c["suggested_for"] != chosen_slot][:3],
            "available_slots": offered[:3],
            "availability_basis": APPOINTMENT_AVAILABILITY_BASIS,
            "suggestion_note": (
                "Suggested slot only; no appointment is booked until you confirm this exact slot "
                "or a coordinator confirms it."
            ),
        }
    else:
        suggestion = _suggest_appointment_slot(conn, requested_for, window, code=code)
    request_uid = f"REQ-{uuid.uuid4().hex[:10].upper()}"
    task_uid = _create_task(
        conn,
        code=code,
        task_type="patient_appointment_request",
        owner_role="coordinator",
        priority="medium",
        title=f"Appointment request ({mode}): {code}",
        detail=(
            f"Preferred date: {requested_for or 'not specified'}; window: {window}; mode: {mode}. "
            f"Patient reason: {reason or 'not specified'}. "
            f"Suggested slot (not booked): {suggestion['suggested_for']} {suggestion['suggested_window_label']}. "
            "Patient may confirm this suggested slot in the portal, or staff may confirm/schedule. No appointment is booked until explicitly confirmed."
        ),
        sla_hours=24,
    )
    ts = now_iso()
    conn.execute(
        """INSERT INTO patient_requests
           (request_uid, code, request_type, status, requested_for, preferred_window, mode,
            reason, task_uid, suggested_for, suggested_window, created_at, updated_at)
           VALUES (?, ?, 'appointment', 'submitted', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            request_uid,
            code,
            requested_for or None,
            window,
            mode,
            reason,
            task_uid,
            suggestion["suggested_for"],
            suggestion["suggested_window"],
            ts,
            ts,
        ),
    )
    _audit(
        conn,
        actor=actor,
        role=role,
        action="patient_appointment_requested",
        resource_type="patient_request",
        resource_id=request_uid,
        region_code=region_code,
        detail={
            "code": code,
            "requested_for": requested_for,
            "mode": mode,
            "task_uid": task_uid,
            "suggested_for": suggestion["suggested_for"],
            "suggested_window": suggestion["suggested_window"],
        },
    )
    return {
        "ok": True,
        "request_uid": request_uid,
        "task_uid": task_uid,
        "status": "submitted",
        "suggested_slot": suggestion,
        "message": "Suggested slot ready for your review. A coordinator can also confirm it. No appointment is booked until you explicitly confirm the slot (or a coordinator confirms it).",
    }


def record_patient_dose(
    conn: sqlite3.Connection,
    *,
    code: str,
    dose_id: int,
    action: str,
    notes: str,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    code = code.upper()
    event = conn.execute(
        "SELECT * FROM med_dose_events WHERE id = ? AND code = ?",
        (dose_id, code),
    ).fetchone()
    if not event:
        raise PortalError("Dose not found", status=404, code="not_found")
    try:
        result = record_dose(
            conn,
            dose_id,
            action=action,
            actor=actor,
            role=role,
            region_code=region_code,
            method="patient_reported",
            notes=notes,
        )
    except PermissionError as exc:
        raise PortalError(str(exc), status=403, code="forbidden") from None
    except ValueError as exc:
        raise PortalError(str(exc)) from None
    return result


def list_staff_overview(
    conn: sqlite3.Connection,
    *,
    code: str | None = None,
) -> dict[str, Any]:
    code = (code or "").strip().upper() or None
    params: list[Any] = []
    token_sql = (
        "SELECT token_uid, code, label, status, expires_at, last_used_at, created_by, created_at, revoked_at "
        "FROM patient_portal_tokens WHERE 1 = 1"
    )
    if code:
        token_sql += " AND code = ?"
        params.append(code)
    token_sql += " ORDER BY id DESC LIMIT 100"
    tokens = [dict(row) for row in conn.execute(token_sql, params).fetchall()]

    check_params: list[Any] = []
    check_sql = (
        "SELECT checkin_uid, code, symptoms_json, severity, urgency, emergency, notes, response_text, "
        "status, task_uid, created_at, reviewed_at FROM patient_checkins WHERE 1 = 1"
    )
    if code:
        check_sql += " AND code = ?"
        check_params.append(code)
    check_sql += " ORDER BY id DESC LIMIT 100"
    checkins = []
    for row in conn.execute(check_sql, check_params).fetchall():
        item = dict(row)
        try:
            item["symptoms"] = json.loads(item.pop("symptoms_json") or "[]")
        except (TypeError, ValueError):
            item["symptoms"] = []
        item["emergency"] = bool(item.get("emergency"))
        checkins.append(item)

    request_params: list[Any] = []
    request_sql = (
        "SELECT r.*, o.medication_name FROM patient_requests r "
        "LEFT JOIN med_orders o ON o.order_uid = r.order_uid WHERE 1 = 1"
    )
    if code:
        request_sql += " AND r.code = ?"
        request_params.append(code)
    request_sql += " ORDER BY r.id DESC LIMIT 100"
    requests = [dict(row) for row in conn.execute(request_sql, request_params).fetchall()]

    return {
        "tokens": tokens,
        "checkins": checkins,
        "requests": requests,
        "counts": {
            "active_tokens": sum(1 for token in tokens if token["status"] == "active"),
            "open_checkins": sum(1 for checkin in checkins if checkin["status"] == "new"),
            "open_requests": sum(
                1 for request in requests if request["status"] in ("submitted", "acknowledged", "scheduled")
            ),
        },
    }


def _appointment_followup_channel(mode: str, followup_channel: str = "") -> str:
    channel = (followup_channel or "").strip().lower()
    if not channel:
        channel = "internet_hospital_video" if str(mode or "in_person") in ("video", "phone") else "in_person"
    if channel not in ("internet_hospital_video", "in_person", "phone"):
        raise PortalError("followup_channel must be internet_hospital_video, in_person, or phone")
    return channel


def _normalize_scheduled_for(value: str) -> str:
    try:
        parsed_sched = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError as exc:
        raise PortalError("scheduled_for must be ISO datetime (e.g. 2026-12-20T10:00:00Z)") from exc
    if parsed_sched.tzinfo is None:
        parsed_sched = parsed_sched.replace(tzinfo=timezone.utc)
    if parsed_sched < _utcnow() - timedelta(minutes=5):
        raise PortalError("scheduled_for cannot be in the past")
    return _iso(parsed_sched)


def _schedule_appointment_request(
    conn: sqlite3.Connection,
    *,
    row: sqlite3.Row,
    actor: str,
    role: str,
    region_code: str,
    scheduled_for: str,
    followup_channel: str,
    note: str,
) -> dict[str, Any]:
    allowed, reason = check_entitlement(conn, feature="internet_hospital")
    if not allowed:
        raise PortalError(reason, status=402, code="entitlement_required")
    scheduled_for = _normalize_scheduled_for(scheduled_for)
    channel = _appointment_followup_channel(row["mode"], followup_channel)
    existing = conn.execute(
        "SELECT followup_uid FROM followups WHERE code = ? AND scheduled_for = ? AND status = 'scheduled' AND summary LIKE ? LIMIT 1",
        (row["code"], scheduled_for, f"%{row['request_uid']}%"),
    ).fetchone()
    if existing:
        followup_uid = existing["followup_uid"]
        followup_status = "existing"
    else:
        followup_uid = f"FUP-{uuid.uuid4().hex[:8].upper()}"
        ts = now_iso()
        msgs = [{
            "at": ts,
            "sender": actor,
            "text": f"Appointment confirmed for request {row['request_uid']}. {note or row['reason'] or ''}".strip(),
            "read_by_patient": False,
        }]
        conn.execute(
            """INSERT INTO followups (followup_uid, code, channel, followup_type, scheduled_for, status, clinician, summary, messages_json, created_at)
               VALUES (?, ?, ?, ?, ?, 'scheduled', ?, ?, ?, ?)""",
            (
                followup_uid,
                row["code"],
                channel,
                "appointment_request",
                scheduled_for,
                actor,
                f"Confirmed from {row['request_uid']}: {str(row['reason'] or 'Patient appointment request')[:300]}",
                json.dumps(msgs),
                ts,
            ),
        )
        followup_status = "created"
        _audit(
            conn,
            actor=actor,
            role=role,
            action="followup_scheduled_from_request",
            resource_type="followup",
            resource_id=followup_uid,
            region_code=region_code,
            detail={"code": row["code"], "request_uid": row["request_uid"], "scheduled_for": scheduled_for, "channel": channel, "confirmed_by_role": role},
        )
    return {"followup_uid": followup_uid, "followup_status": followup_status, "scheduled_for": scheduled_for, "channel": channel}


def confirm_appointment_request_by_patient(
    conn: sqlite3.Connection,
    *,
    code: str,
    request_uid: str,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Patient explicitly confirms a suggested appointment slot. No autonomous booking."""
    if role != "patient":
        raise PortalError("Only the patient can confirm this appointment slot", status=403, code="forbidden")
    code = code.upper()
    row = conn.execute("SELECT * FROM patient_requests WHERE request_uid = ? AND code = ?", (request_uid, code)).fetchone()
    if not row:
        raise PortalError("Request not found", status=404, code="not_found")
    if row["request_type"] != "appointment":
        raise PortalError("Only appointment requests can be confirmed here")
    if row["status"] == "scheduled":
        return {
            "ok": True,
            "request_uid": request_uid,
            "status": "scheduled",
            "followup_uid": row["followup_uid"] or "",
            "scheduled_for": row["suggested_for"] or row["requested_for"] or "",
            "message": "This appointment is already confirmed.",
        }
    if row["status"] not in ("submitted", "acknowledged"):
        raise PortalError("This appointment request cannot be confirmed in its current state", status=409, code="invalid_state")

    suggested_for = str(row["suggested_for"] or "").strip()
    suggested_window = str(row["suggested_window"] or "any").strip().lower() or "any"
    if not suggested_for:
        requested = str(row["requested_for"] or "").strip()
        window = str(row["preferred_window"] or "any").strip().lower()
        suggestion = _suggest_appointment_slot(conn, requested, window, code=code, exclude_request_uid=request_uid)
        suggested_for = suggestion["suggested_for"]
        suggested_window = suggestion["suggested_window"]
        conn.execute(
            "UPDATE patient_requests SET suggested_for = ?, suggested_window = ?, updated_at = ? WHERE request_uid = ? AND status IN ('submitted','acknowledged')",
            (suggested_for, suggested_window, now_iso(), request_uid),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM patient_requests WHERE request_uid = ? AND code = ?", (request_uid, code)).fetchone()
        if not row:
            raise PortalError("Request not found", status=404, code="not_found")
        if row["status"] == "scheduled":
            return {
                "ok": True,
                "request_uid": request_uid,
                "status": "scheduled",
                "followup_uid": row["followup_uid"] or "",
                "scheduled_for": row["suggested_for"] or suggested_for,
                "message": "This appointment is already confirmed.",
            }
        if row["status"] not in ("submitted", "acknowledged"):
            raise PortalError("This appointment request cannot be confirmed in its current state", status=409, code="invalid_state")
    else:
        # Never silently substitute a different slot: if the displayed slot went
        # stale or conflicted, re-suggest and require a fresh explicit confirmation.
        parsed_slot = _parse_dt(suggested_for)
        if parsed_slot is not None and parsed_slot.tzinfo is None:
            parsed_slot = parsed_slot.replace(tzinfo=timezone.utc)
        if (
            parsed_slot is None
            or parsed_slot < _utcnow() - timedelta(minutes=5)
            or _slot_load(conn, suggested_for, code=code, exclude_request_uid=request_uid)["conflict"]
        ):
            requested = str(row["requested_for"] or "").strip()
            window = str(row["preferred_window"] or suggested_window).strip().lower()
            fresh = _suggest_appointment_slot(conn, requested, window, code=code, exclude_request_uid=request_uid)
            now_ts = now_iso()
            conn.execute(
                "UPDATE patient_requests SET suggested_for = ?, suggested_window = ?, updated_at = ? WHERE request_uid = ? AND status IN ('submitted','acknowledged')",
                (fresh["suggested_for"], fresh["suggested_window"], now_ts, request_uid),
            )
            _audit(
                conn,
                actor=actor,
                role=role,
                action="patient_appointment_slot_resuggested",
                resource_type="patient_request",
                resource_id=request_uid,
                region_code=region_code,
                detail={"previous_slot": suggested_for, "suggested_slot": fresh["suggested_for"]},
            )
            conn.commit()
            raise PortalError(
                "That suggested slot is no longer available. Review the newly suggested slot and confirm it explicitly.",
                status=409,
                code="slot_unavailable",
                extra={"suggested_slot": fresh},
            )

    scheduling = _schedule_appointment_request(
        conn,
        row=row,
        actor=actor,
        role=role,
        region_code=region_code,
        scheduled_for=suggested_for,
        followup_channel="",
        note="Patient confirmed suggested slot in portal.",
    )
    ts = now_iso()
    cur = conn.execute(
        """UPDATE patient_requests
           SET status = 'scheduled', resolution_note = ?, suggested_for = ?, confirmed_by_role = ?, confirmed_at = ?, followup_uid = ?, updated_at = ?
           WHERE request_uid = ? AND code = ? AND status IN ('submitted','acknowledged')""",
        (
            "Confirmed by patient from suggested slot.",
            scheduling["scheduled_for"],
            role,
            ts,
            scheduling["followup_uid"],
            ts,
            request_uid,
            code,
        ),
    )
    if cur.rowcount < 1:
        latest = conn.execute("SELECT * FROM patient_requests WHERE request_uid = ? AND code = ?", (request_uid, code)).fetchone()
        if latest and latest["status"] == "scheduled":
            return {
                "ok": True,
                "request_uid": request_uid,
                "status": "scheduled",
                "followup_uid": latest["followup_uid"] or scheduling["followup_uid"],
                "scheduled_for": latest["suggested_for"] or scheduling["scheduled_for"],
                "message": "This appointment is already confirmed.",
            }
        raise PortalError("This appointment request cannot be confirmed in its current state", status=409, code="invalid_state")
    if row["task_uid"]:
        conn.execute(
            """UPDATE review_tasks SET status = 'resolved', resolved_by = ?, resolution_note = ?, resolved_at = ?
               WHERE task_uid = ? AND status = 'open'""",
            (actor, "Patient confirmed suggested appointment slot", ts, row["task_uid"]),
        )
    _audit(
        conn,
        actor=actor,
        role=role,
        action="patient_appointment_confirmed",
        resource_type="patient_request",
        resource_id=request_uid,
        region_code=region_code,
        detail={"code": code, "scheduled_for": scheduling["scheduled_for"], "followup_uid": scheduling["followup_uid"]},
    )
    return {
        "ok": True,
        "request_uid": request_uid,
        "status": "scheduled",
        "scheduled_for": scheduling["scheduled_for"],
        "followup_uid": scheduling["followup_uid"],
        "followup_status": scheduling["followup_status"],
        "message": "Appointment confirmed for the suggested slot. Your care team can see the confirmed follow-up.",
    }


def resolve_request(
    conn: sqlite3.Connection,
    *,
    request_uid: str,
    status: str,
    note: str,
    actor: str,
    role: str,
    region_code: str,
    scheduled_for: str = "",
    followup_channel: str = "",
) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM patient_requests WHERE request_uid = ?", (request_uid,)).fetchone()
    if not row:
        raise PortalError("Request not found", status=404, code="not_found")
    allowed_roles = {
        "refill": {"pharmacist", "clinician", "admin"},
        "appointment": {"coordinator", "clinician", "admin"},
    }[row["request_type"]]
    if role not in allowed_roles:
        raise PortalError(f"Role '{role}' cannot resolve this request", status=403, code="forbidden")
    status = (status or "").strip().lower()
    if status not in ("acknowledged", "scheduled", "completed", "declined"):
        raise PortalError("status must be acknowledged, scheduled, completed, or declined")
    note = (note or "").strip()[:1000]
    scheduled_for = (scheduled_for or "").strip()
    followup_uid = ""
    followup_status = ""
    if row["request_type"] == "appointment" and status == "scheduled":
        if not scheduled_for:
            # Prefer suggested slot (or requested date) but still require explicit staff confirmation by calling this endpoint.
            suggested = str(row["suggested_for"] or "").strip()
            requested = str(row["requested_for"] or "").strip()
            if suggested:
                scheduled_for = suggested
            elif requested:
                scheduled_for = f"{requested}T10:00:00Z"
            else:
                scheduled_for = _iso(_utcnow() + timedelta(days=1))
        scheduling = _schedule_appointment_request(
            conn,
            row=row,
            actor=actor,
            role=role,
            region_code=region_code,
            scheduled_for=scheduled_for,
            followup_channel=followup_channel,
            note=note,
        )
        followup_uid = scheduling["followup_uid"]
        followup_status = scheduling["followup_status"]
        scheduled_for = scheduling["scheduled_for"]
    ts = now_iso()
    conn.execute(
        """UPDATE patient_requests
           SET status = ?, resolution_note = ?, suggested_for = CASE WHEN ? != '' THEN ? ELSE suggested_for END,
               confirmed_by_role = CASE WHEN ? = 'scheduled' AND ? != '' THEN ? ELSE confirmed_by_role END,
               confirmed_at = CASE WHEN ? = 'scheduled' AND ? != '' THEN ? ELSE confirmed_at END,
               followup_uid = CASE WHEN ? != '' THEN ? ELSE followup_uid END,
               updated_at = ?
           WHERE request_uid = ?""",
        (
            status,
            note,
            scheduled_for,
            scheduled_for,
            status,
            followup_uid,
            role,
            status,
            followup_uid,
            ts,
            followup_uid,
            followup_uid,
            ts,
            request_uid,
        ),
    )
    if status in ("completed", "declined") and row["task_uid"]:
        conn.execute(
            """UPDATE review_tasks SET status = 'resolved', resolved_by = ?, resolution_note = ?, resolved_at = ?
               WHERE task_uid = ? AND status = 'open'""",
            (actor, note or f"Patient request {status}", ts, row["task_uid"]),
        )
    _audit(
        conn,
        actor=actor,
        role=role,
        action=f"patient_request_{status}",
        resource_type="patient_request",
        resource_id=request_uid,
        region_code=region_code,
        detail={"code": row["code"], "request_type": row["request_type"], "note": note, "scheduled_for": scheduled_for, "followup_uid": followup_uid},
    )
    result: dict[str, Any] = {"ok": True, "request_uid": request_uid, "status": status}
    if followup_uid:
        result["followup_uid"] = followup_uid
        result["followup_status"] = followup_status
        result["scheduled_for"] = scheduled_for
        result["message"] = "Appointment request marked scheduled and follow-up created after staff confirmation. No automatic booking occurred."
    return result


def review_checkin(
    conn: sqlite3.Connection,
    *,
    checkin_uid: str,
    note: str,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Close a patient check-in after human review and resolve its task."""
    row = conn.execute("SELECT * FROM patient_checkins WHERE checkin_uid = ?", (checkin_uid,)).fetchone()
    if not row:
        raise PortalError("Check-in not found", status=404, code="not_found")
    if role not in ("clinician", "admin"):
        raise PortalError("Only a clinician or admin can review a symptom check-in", status=403, code="forbidden")
    note = (note or "").strip()[:1000]
    if not note:
        raise PortalError("A short review note is required")
    ts = now_iso()
    conn.execute(
        "UPDATE patient_checkins SET status = 'reviewed', reviewed_by = ?, reviewed_at = ? WHERE checkin_uid = ?",
        (actor, ts, checkin_uid),
    )
    if row["task_uid"]:
        conn.execute(
            """UPDATE review_tasks SET status = 'resolved', resolved_by = ?, resolution_note = ?, resolved_at = ?
               WHERE task_uid = ? AND status = 'open'""",
            (actor, note, ts, row["task_uid"]),
        )
    _audit(
        conn,
        actor=actor,
        role=role,
        action="patient_symptom_checkin_reviewed",
        resource_type="patient_checkin",
        resource_id=checkin_uid,
        region_code=region_code,
        detail={"code": row["code"], "task_uid": row["task_uid"], "note": note},
    )
    return {"ok": True, "checkin_uid": checkin_uid, "status": "reviewed"}
