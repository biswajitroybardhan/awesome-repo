"""Brownfield HL7 v2.x bridge, Greenfield FHIR R4 engine, and khai-sync-v2 mobile gateway."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from .db import now_iso
from .early_warning import assess_patient
from .regions import get_region
from .security import CryptoBox, append_audit

SCHEMA_SYNC_V2 = "khai-sync-v2"
CODE_RE = re.compile(r"^[A-Z0-9_-]{3,24}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

LOINC_MAP = {
    "bp_sys": ("8480-6", "Systolic blood pressure", "mm[Hg]"),
    "bp_dia": ("8462-4", "Diastolic blood pressure", "mm[Hg]"),
    "pulse": ("8867-4", "Heart rate", "/min"),
    "glucose_fasting": ("1558-6", "Fasting glucose [Mass/volume] in Serum or Plasma", "mg/dL"),
    "glucose_post": ("2339-0", "Glucose [Mass/volume] in Blood", "mg/dL"),
    "weight": ("29463-7", "Body weight", "kg"),
}


def decode_hl7_bytes(raw: bytes | str) -> str:
    """Decode MLLP-framed or plain HL7 bytes supporting UTF-8, GB18030 (CN), and Latin-1."""
    if isinstance(raw, bytes):
        raw = raw.lstrip(b"\x0b").rstrip(b"\x1c\r\n")
        for enc in ("utf-8", "gb18030", "latin-1"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")
    return raw.lstrip("\x0b").rstrip("\x1c\r\n")


def build_hl7_ack(control_id: str, receiving_app: str = "LEGACY_HIS", ack_code: str = "AA", text: str = "Accepted") -> str:
    """Build a standard HL7 v2 ACK message for Mirth Connect / Rhapsody interface engines."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return "\r".join(
        [
            f"MSH|^~\\&|KHAI_OS|CENTRAL|{receiving_app}|HIS|{ts}||ACK|{control_id}|P|2.5",
            f"MSA|{ack_code}|{control_id}|{text}",
        ]
    )


def _hl7_ts_to_iso(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) >= 14:
        return f"{digits[0:4]}-{digits[4:6]}-{digits[6:8]}T{digits[8:10]}:{digits[10:12]}:{digits[12:14]}Z"
    if len(digits) >= 8:
        return f"{digits[0:4]}-{digits[4:6]}-{digits[6:8]}T00:00:00Z"
    return now_iso()


def _ensure_patient(
    conn: sqlite3.Connection,
    code: str,
    region_code: str,
    age_band: str = "40_49",
    sex: str = "unknown",
    ward_or_clinic: str = "Outpatient Chronic Care",
) -> None:
    from .tenancy import site_for_region

    ts = now_iso()
    site_code = site_for_region(conn, region_code) or ""
    conn.execute(
        """INSERT INTO patients (code, age_band, sex, ward_or_clinic, region_code, site_code, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(code) DO UPDATE SET
               site_code = CASE WHEN patients.site_code = '' THEN excluded.site_code ELSE patients.site_code END,
               updated_at = excluded.updated_at""",
        (code, age_band, sex, ward_or_clinic, region_code, site_code, ts, ts),
    )


def parse_and_ingest_hl7(
    conn: sqlite3.Connection,
    crypto: CryptoBox,
    raw_hl7: str,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Parse HL7 v2.x pipe-delimited messages (ADT, ORU, ORM) into normalized hospital records."""
    lines = [ln.strip() for ln in re.split(r"[\r\n]+", raw_hl7.strip()) if ln.strip()]
    if not lines or not lines[0].startswith("MSH|"):
        raise ValueError("HL7 v2 message must begin with MSH|")

    msh_fields = lines[0].split("|")
    sending_app = msh_fields[2] if len(msh_fields) > 2 else "LEGACY_HIS"
    msg_type = msh_fields[8] if len(msh_fields) > 8 else "ORU^R01"
    control_id = msh_fields[9] if len(msh_fields) > 9 else f"MSG-{uuid.uuid4().hex[:8]}"

    code = None
    mrn = None
    sex = "unknown"
    ward = "Inpatient / Legacy HIS"
    created_obs = 0
    created_orders = 0
    created_studies = 0
    current_obr_type = ""
    current_modality = "LAB"

    for seg in lines[1:]:
        parts = seg.split("|")
        tag = parts[0]

        if tag == "PID":
            raw_pid = parts[3] if len(parts) > 3 else ""
            pid_val = raw_pid.split("^")[0].strip().upper()
            if pid_val:
                mrn = pid_val
                code = re.sub(r"[^A-Z0-9_-]", "", pid_val)[:16]
                if len(code) < 3:
                    code = f"P{code.zfill(3)}"
            if len(parts) > 8 and parts[8]:
                sex_map = {"M": "male", "F": "female", "O": "other", "U": "unknown"}
                sex = sex_map.get(parts[8].upper(), "unknown")

        elif tag == "PV1":
            if len(parts) > 3 and parts[3]:
                ward = parts[3].replace("^", " / ").strip(" /")

        elif tag == "OBR":
            if not code:
                raise ValueError("PID segment with patient identifier is required before OBR")
            _ensure_patient(conn, code, region_code, sex=sex, ward_or_clinic=ward)
            svc = parts[4] if len(parts) > 4 else ""
            svc_parts = svc.split("^")
            current_obr_type = (svc_parts[1] if len(svc_parts) > 1 else svc_parts[0]) or "Diagnostic Study"
            svc_upper = svc.upper()
            if any(k in svc_upper for k in ("CT", "XR", "XRAY", "MR", "MRI", "US", "RAD")):
                current_modality = "CT" if "CT" in svc_upper else ("MRI" if "MR" in svc_upper else "XR")
                study_uid = f"STD-{uuid.uuid4().hex[:10].upper()}"
                obs_dt = _hl7_ts_to_iso(parts[7] if len(parts) > 7 else "")
                conn.execute(
                    """INSERT INTO diagnostic_studies
                       (study_uid, code, modality, study_type, department, status, priority, ordered_at, acquired_at, ai_preread_json)
                       VALUES (?, ?, ?, ?, 'Radiology', 'acquired', 'urgent', ?, ?, ?)""",
                    (
                        study_uid,
                        code,
                        current_modality,
                        current_obr_type,
                        obs_dt,
                        now_iso(),
                        json.dumps({"source": "hl7_obr", "status": "awaiting_ai_preread"}),
                    ),
                )
                created_studies += 1
            elif any(k in svc_upper for k in ("PATH", "HIST", "BIOPSY")):
                current_modality = "PATH"
                study_uid = f"STD-{uuid.uuid4().hex[:10].upper()}"
                obs_dt = _hl7_ts_to_iso(parts[7] if len(parts) > 7 else "")
                conn.execute(
                    """INSERT INTO diagnostic_studies
                       (study_uid, code, modality, study_type, department, status, priority, ordered_at, acquired_at, ai_preread_json)
                       VALUES (?, ?, 'PATH', ?, 'Pathology', 'acquired', 'urgent', ?, ?, ?)""",
                    (
                        study_uid,
                        code,
                        current_obr_type,
                        obs_dt,
                        now_iso(),
                        json.dumps({"source": "hl7_obr", "status": "awaiting_ai_preread"}),
                    ),
                )
                created_studies += 1
            else:
                current_modality = "LAB"

        elif tag == "OBX":
            if not code:
                raise ValueError("PID segment with patient identifier is required before OBX")
            _ensure_patient(conn, code, region_code, sex=sex, ward_or_clinic=ward)
            obs_id_raw = parts[3] if len(parts) > 3 else "UNKNOWN^Observation"
            id_parts = obs_id_raw.split("^")
            loinc = id_parts[0] or "UNKNOWN"
            display = id_parts[1] if len(id_parts) > 1 else loinc
            raw_val = parts[5] if len(parts) > 5 else ""
            unit = (parts[6].split("^")[0] if len(parts) > 6 else "") or ""
            interp = (parts[8] if len(parts) > 8 else "N") or "N"
            obs_at = _hl7_ts_to_iso(parts[14] if len(parts) > 14 else "")

            val_num = None
            val_text = raw_val
            try:
                val_num = float(raw_val)
            except (TypeError, ValueError):
                pass

            conn.execute(
                """INSERT INTO observations
                   (code, source, loinc_code, display, value_num, value_text, unit, interpretation, observed_at, raw_ref, created_at)
                   VALUES (?, 'hl7_v2', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (code, loinc, display, val_num, val_text, unit, interp.upper(), obs_at, control_id, now_iso()),
            )
            created_obs += 1

        elif tag == "RXO":
            if not code:
                raise ValueError("PID segment required before RXO")
            _ensure_patient(conn, code, region_code, sex=sex, ward_or_clinic=ward)
            med_raw = parts[1] if len(parts) > 1 else "Unknown Medication"
            med_parts = med_raw.split("^")
            rx_code = med_parts[0] if len(med_parts) > 1 else ""
            med_name = med_parts[1] if len(med_parts) > 1 else med_parts[0]
            dose_amt = parts[2] if len(parts) > 2 else ""
            dose_unit = (parts[4].split("^")[0] if len(parts) > 4 else "") or ""
            dose = f"{dose_amt} {dose_unit}".strip() or "standard dose"
            order_uid = f"ORD-{uuid.uuid4().hex[:10].upper()}"
            conn.execute(
                """INSERT INTO med_orders
                   (order_uid, code, medication_name, rxnorm_or_code, dose, frequency, prescriber, status, prescribed_at)
                   VALUES (?, ?, ?, ?, ?, 'daily', ?, 'active', ?)""",
                (order_uid, code, med_name, rx_code, dose, sending_app, now_iso()),
            )
            created_orders += 1

    if not code:
        raise ValueError("No PID segment found in HL7 message")

    _ensure_patient(conn, code, region_code, sex=sex, ward_or_clinic=ward)
    if mrn and mrn != code:
        existing = conn.execute(
            "SELECT id FROM identity_links WHERE code = ? AND system_type = 'HIS_MRN' AND active = 1",
            (code,),
        ).fetchone()
        if not existing:
            conn.execute(
                """INSERT INTO identity_links
                   (code, system_type, external_id_enc, external_id_last4, active, linked_by, created_at)
                   VALUES (?, 'HIS_MRN', ?, ?, 1, ?, ?)""",
                (code, crypto.encrypt_text(mrn), mrn[-4:], actor, now_iso()),
            )

    summary = (
        f"{msg_type} from {sending_app}: patient={code}, "
        f"obs={created_obs}, orders={created_orders}, studies={created_studies}"
    )
    conn.execute(
        """INSERT INTO hl7_inbox
           (message_control_id, message_type, sending_app, code, status, summary, raw_enc, received_at)
           VALUES (?, ?, ?, ?, 'processed', ?, ?, ?)""",
        (control_id, msg_type, sending_app, code, summary, crypto.encrypt_text(raw_hl7), now_iso()),
    )
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="hl7_ingest",
        resource_type="patient",
        resource_id=code,
        region_code=region_code,
        detail={"msg_type": msg_type, "control_id": control_id, "obs": created_obs, "orders": created_orders, "studies": created_studies},
    )
    return {
        "ok": True,
        "code": code,
        "message_control_id": control_id,
        "message_type": msg_type,
        "observations_ingested": created_obs,
        "orders_ingested": created_orders,
        "studies_ingested": created_studies,
        "hl7_ack": build_hl7_ack(control_id, receiving_app=sending_app),
    }


def ingest_fhir_bundle(
    conn: sqlite3.Connection,
    bundle: dict[str, Any],
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Ingest a FHIR R4 Bundle (Patient, Observation, MedicationRequest, DiagnosticReport, Consent)."""
    if bundle.get("resourceType") != "Bundle":
        raise ValueError("Payload resourceType must be 'Bundle'")

    entries = bundle.get("entry") or []
    code = None
    for e in entries:
        res = e.get("resource") or {}
        if res.get("resourceType") == "Patient":
            pid = res.get("id") or ""
            idents = res.get("identifier") or []
            if not pid and idents:
                pid = idents[0].get("value", "")
            pid = re.sub(r"[^A-Za-z0-9_-]", "", pid).upper()[:16]
            if pid:
                code = pid
                _ensure_patient(
                    conn,
                    code,
                    region_code,
                    sex=res.get("gender", "unknown"),
                )
            break

    if not code:
        raise ValueError("FHIR Bundle must contain a Patient resource with an id or identifier")

    counts = {"Observation": 0, "MedicationRequest": 0, "DiagnosticReport": 0, "Consent": 0}
    for e in entries:
        res = e.get("resource") or {}
        rtype = res.get("resourceType")
        if rtype == "Observation":
            coding = ((res.get("code") or {}).get("coding") or [{}])[0]
            loinc = coding.get("code", "UNKNOWN")
            display = coding.get("display") or (res.get("code") or {}).get("text") or loinc
            vq = res.get("valueQuantity") or {}
            val_num = vq.get("value")
            unit = vq.get("unit") or vq.get("code") or ""
            val_text = str(val_num) if val_num is not None else str(res.get("valueString", ""))
            interp_codings = ((res.get("interpretation") or [{}])[0].get("coding") or [{}])
            interp = interp_codings[0].get("code", "N") if interp_codings else "N"
            obs_at = res.get("effectiveDateTime") or now_iso()
            conn.execute(
                """INSERT INTO observations
                   (code, source, loinc_code, display, value_num, value_text, unit, interpretation, observed_at, raw_ref, created_at)
                   VALUES (?, 'fhir_r4', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (code, loinc, display, val_num, val_text, unit, interp, obs_at, res.get("id", ""), now_iso()),
            )
            counts["Observation"] += 1

        elif rtype == "MedicationRequest":
            med_cc = res.get("medicationCodeableConcept") or {}
            coding = (med_cc.get("coding") or [{}])[0]
            med_name = med_cc.get("text") or coding.get("display") or "Medication"
            rx_code = coding.get("code", "")
            dosage = ((res.get("dosageInstruction") or [{}])[0]).get("text", "as directed")
            order_uid = res.get("id") or f"ORD-{uuid.uuid4().hex[:10].upper()}"
            conn.execute(
                """INSERT OR IGNORE INTO med_orders
                   (order_uid, code, medication_name, rxnorm_or_code, dose, frequency, prescriber, status, prescribed_at)
                   VALUES (?, ?, ?, ?, ?, 'daily', ?, ?, ?)""",
                (order_uid, code, med_name, rx_code, dosage, actor, res.get("status", "active"), res.get("authoredOn") or now_iso()),
            )
            counts["MedicationRequest"] += 1

        elif rtype == "DiagnosticReport":
            coding = ((res.get("code") or {}).get("coding") or [{}])[0]
            study_type = (res.get("code") or {}).get("text") or coding.get("display") or "Diagnostic Report"
            study_uid = res.get("id") or f"STD-{uuid.uuid4().hex[:10].upper()}"
            conn.execute(
                """INSERT OR IGNORE INTO diagnostic_studies
                   (study_uid, code, modality, study_type, department, status, priority, ordered_at, acquired_at, ai_preread_json, clinician_report)
                   VALUES (?, ?, 'RAD', ?, 'Diagnostics', 'ai_pre_read', 'routine', ?, ?, ?, ?)""",
                (
                    study_uid,
                    code,
                    study_type,
                    res.get("effectiveDateTime") or now_iso(),
                    now_iso(),
                    json.dumps({"source": "fhir_r4", "conclusion": res.get("conclusion", "")}),
                    res.get("conclusion", ""),
                ),
            )
            counts["DiagnosticReport"] += 1

        elif rtype == "Consent":
            conn.execute(
                """INSERT INTO consents
                   (code, region_code, purpose, consent_version, language, status, granted_at, recorded_by)
                   VALUES (?, ?, 'hospital_care_and_sync', '2.0', 'en', ?, ?, ?)""",
                (code, region_code, res.get("status", "active"), res.get("dateTime") or now_iso(), actor),
            )
            counts["Consent"] += 1

    append_audit(
        conn,
        actor=actor,
        role=role,
        action="fhir_bundle_ingest",
        resource_type="patient",
        resource_id=code,
        region_code=region_code,
        detail=counts,
    )
    return {"ok": True, "code": code, "ingested": counts}


def _record_completeness(rec: dict[str, Any], has_meds: bool) -> str:
    has_food = any(bool((rec.get("meals") or {}).get(m)) for m in ("breakfast", "lunch", "dinner", "snacks"))
    vitals = rec.get("vitals") or {}
    has_reading = any(
        vitals.get(k) not in (None, "", 0)
        for k in ("bp_sys", "bpSys", "glucose", "weight", "pulse")
    )
    meds = rec.get("medicines") or rec.get("meds") or {}
    has_med_log = True if not has_meds else bool(meds)
    if has_food and has_reading and has_med_log:
        return "complete"
    if has_food or has_reading or bool(meds) or bool(rec.get("note")):
        return "partial"
    return "empty"


def ingest_khai_sync_v2(
    conn: sqlite3.Connection,
    crypto: CryptoBox,
    payload: dict[str, Any],
    device_row: sqlite3.Row,
    region_code: str,
) -> dict[str, Any]:
    """Ingest a khai-sync-v2 mobile payload (compatible with Khai Tracker Android)."""
    if payload.get("schema") != SCHEMA_SYNC_V2:
        raise ValueError(f"Unsupported schema; expected {SCHEMA_SYNC_V2}")

    code = (payload.get("code") or "").strip().upper()
    device_id = (payload.get("device_id") or "").strip()
    if code != device_row["code"]:
        raise PermissionError("Token may only write its bound participant code")
    if device_id != device_row["device_id"]:
        raise PermissionError("Token is bound to a different device_id")

    days = payload.get("days")
    if not isinstance(days, dict) or not days or len(days) > 100:
        raise ValueError("days must be a non-empty object of at most 100 entries")

    _ensure_patient(conn, code, region_code)
    has_orders = bool(conn.execute("SELECT 1 FROM med_orders WHERE code = ? AND status = 'active' LIMIT 1", (code,)).fetchone())

    accepted = []
    for day_key, rec in days.items():
        if not DATE_RE.fullmatch(day_key) or not isinstance(rec, dict):
            raise ValueError(f"Invalid day entry for {day_key}")
        comp = _record_completeness(rec, has_orders)
        enc = crypto.encrypt_json(rec)
        ts = now_iso()
        conn.execute(
            """INSERT INTO day_records (code, date, device_id, payload_enc, completeness, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(code, date) DO UPDATE SET
               device_id = excluded.device_id, payload_enc = excluded.payload_enc,
               completeness = excluded.completeness, updated_at = excluded.updated_at""",
            (code, day_key, device_id, enc, comp, ts),
        )

        # Extract clinical measurements (never dietary estimates) into LOINC observations.
        vitals = rec.get("vitals") or {}
        obs_ts = f"{day_key}T08:00:00Z"
        mappings = [
            ("bp_sys", vitals.get("bp_sys") or vitals.get("bpSys")),
            ("bp_dia", vitals.get("bp_dia") or vitals.get("bpDia")),
            ("pulse", vitals.get("pulse")),
            ("weight", vitals.get("weight")),
        ]
        g_val = vitals.get("glucose")
        if g_val not in (None, "", 0):
            g_ctx = str(vitals.get("glucose_context") or vitals.get("glucoseType") or "fasting").lower()
            mappings.append(("glucose_fasting" if "fast" in g_ctx else "glucose_post", g_val))

        for key, val in mappings:
            if val in (None, "", 0):
                continue
            try:
                num = float(val)
            except (TypeError, ValueError):
                continue
            loinc, display, unit = LOINC_MAP[key]
            existing = conn.execute(
                "SELECT id FROM observations WHERE code = ? AND loinc_code = ? AND observed_at = ? AND source = 'khai_sync_v2'",
                (code, loinc, obs_ts),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE observations SET value_num = ?, value_text = ? WHERE id = ?",
                    (num, str(num), existing["id"]),
                )
            else:
                conn.execute(
                    """INSERT INTO observations
                       (code, source, loinc_code, display, value_num, value_text, unit, interpretation, observed_at, raw_ref, created_at)
                       VALUES (?, 'khai_sync_v2', ?, ?, ?, ?, ?, 'N', ?, ?, ?)""",
                    (code, loinc, display, num, str(num), unit, obs_ts, day_key, ts),
                )

        accepted.append(day_key)

    append_audit(
        conn,
        actor=device_row["token_id"],
        role="patient_device",
        action="sync_v2_accepted",
        resource_type="patient",
        resource_id=code,
        region_code=region_code,
        detail={"days": sorted(accepted), "count": len(accepted)},
    )
    return {"status": "ok", "schema": SCHEMA_SYNC_V2, "code": code, "accepted": sorted(accepted)}


def build_fhir_everything(conn: sqlite3.Connection, code: str) -> dict[str, Any]:
    """Generate a complete FHIR R4 Bundle ($everything) for a participant/patient."""
    patient = conn.execute("SELECT * FROM patients WHERE code = ?", (code,)).fetchone()
    if not patient:
        raise KeyError(f"Patient {code} not found")

    region = get_region(patient["region_code"])
    entries: list[dict[str, Any]] = []

    def add(res: dict[str, Any]) -> None:
        entries.append({"fullUrl": f"urn:uuid:{res['resourceType']}-{res['id']}", "resource": res})

    add(
        {
            "resourceType": "Patient",
            "id": code,
            "meta": {"profile": [f"https://khai.hospital/fhir/StructureDefinition/{region['code']}-Patient"]},
            "identifier": [{"system": "https://khai.hospital/participant-code", "value": code}],
            "gender": patient["sex"] if patient["sex"] in ("male", "female", "other", "unknown") else "unknown",
            "extension": [
                {"url": "https://khai.hospital/fhir/age-band", "valueString": patient["age_band"]},
                {"url": "https://khai.hospital/fhir/region-code", "valueString": patient["region_code"]},
            ],
        }
    )

    for c in conn.execute("SELECT * FROM consents WHERE code = ? ORDER BY id DESC", (code,)).fetchall():
        add(
            {
                "resourceType": "Consent",
                "id": f"consent-{c['id']}",
                "status": "active" if c["status"] == "active" else "inactive",
                "scope": {"text": c["purpose"]},
                "patient": {"reference": f"Patient/{code}"},
                "dateTime": c["granted_at"],
            }
        )

    for o in conn.execute("SELECT * FROM observations WHERE code = ? ORDER BY observed_at DESC LIMIT 100", (code,)).fetchall():
        res: dict[str, Any] = {
            "resourceType": "Observation",
            "id": f"obs-{o['id']}",
            "status": "final",
            "code": {"coding": [{"system": "http://loinc.org", "code": o["loinc_code"], "display": o["display"]}]},
            "subject": {"reference": f"Patient/{code}"},
            "effectiveDateTime": o["observed_at"],
        }
        if o["value_num"] is not None:
            res["valueQuantity"] = {
                "value": o["value_num"],
                "unit": o["unit"],
                "system": "http://unitsofmeasure.org",
                "code": o["unit"],
            }
        else:
            res["valueString"] = o["value_text"]
        add(res)

    try:
        ew = assess_patient(conn, code)
    except KeyError:
        ew = None
    if ew:
        component_summary = "; ".join(
            f"{c['label']} {c['value']}{c['unit']} (+{c['points']})" for c in ew["components"]
        ) or "No scored vitals available"
        add(
            {
                "resourceType": "RiskAssessment",
                "id": f"news2-{code}",
                "status": "final",
                "subject": {"reference": f"Patient/{code}"},
                "occurrenceDateTime": ew["assessed_at"],
                "method": {"text": "NEWS2 aggregation with deterministic sepsis screening prompt"},
                "reasonCode": [{"text": f"NEWS2 {ew['news2_score']} — {ew['risk_label']}"}],
                "note": [
                    {
                        "text": (
                            f"Components: {component_summary}. Sepsis red flags: "
                            f"{', '.join(ew['sepsis']['red_flags']) or 'none'}. "
                            "Decision support only; clinician assessment required."
                        )
                    }
                ],
            }
        )

    food_text = {
        "before_food": "before food",
        "with_food": "with food",
        "after_food": "after food",
        "empty_stomach": "on an empty stomach",
        "no_relation": "no food timing requirement",
        "unspecified": "food timing not specified",
    }
    for mo in conn.execute("SELECT * FROM med_orders WHERE code = ?", (code,)).fetchall():
        plan = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (mo["order_uid"],)).fetchone()
        dosage: dict[str, Any] = {"text": f"{mo['dose']} {mo['frequency']}"}
        if plan:
            amount = f"{plan['dose_amount']} {plan['dose_unit']}".strip() or mo["dose"]
            times = json.loads(plan["times_json"] or "[]")
            repeat: dict[str, Any] = {
                "frequency": max(1, len(times)),
                "period": 1,
                "periodUnit": "wk" if plan["frequency_code"] == "WEEKLY" else "d",
            }
            if times:
                repeat["timeOfDay"] = times
            dosage = {
                "text": (
                    f"{amount} {plan['route']} {plan['frequency_code']} "
                    f"({food_text.get(plan['food_relation'], plan['food_relation'])})"
                ),
                "route": {"text": plan["route"]},
                "timing": {
                    "code": {"text": food_text.get(plan["food_relation"], plan["food_relation"])},
                    "repeat": repeat,
                },
                "asNeededBoolean": False,
            }
            if plan["duration_days"]:
                dosage["timing"]["repeat"]["boundsDuration"] = {
                    "value": plan["duration_days"],
                    "unit": "d",
                    "system": "http://unitsofmeasure.org",
                    "code": "d",
                }
        add(
            {
                "resourceType": "MedicationRequest",
                "id": mo["order_uid"],
                "status": mo["status"],
                "intent": "order",
                "medicationCodeableConcept": {
                    "text": mo["medication_name"],
                    "coding": ([{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": mo["rxnorm_or_code"]}] if mo["rxnorm_or_code"] else []),
                },
                "subject": {"reference": f"Patient/{code}"},
                "authoredOn": mo["prescribed_at"],
                "dosageInstruction": [dosage],
            }
        )

    for event in conn.execute(
        "SELECT * FROM med_dose_events WHERE code = ? ORDER BY scheduled_at ASC", (code,)
    ).fetchall():
        plan = conn.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (event["order_uid"],)).fetchone()
        completed = event["status"] == "taken"
        admin: dict[str, Any] = {
            "resourceType": "MedicationAdministration",
            "id": f"admin-{event['id']}",
            "status": "completed" if completed else "not-done",
            "medicationReference": {"reference": f"MedicationRequest/{event['order_uid']}"},
            "subject": {"reference": f"Patient/{code}"},
            "effectiveDateTime": event["taken_at"] or event["scheduled_at"],
            "request": {"reference": f"MedicationRequest/{event['order_uid']}"},
            "note": [{"text": f"Scheduled {event['scheduled_at']} ({event['slot_label']}). {event['notes']}".strip()}],
        }
        if not completed:
            admin["statusReason"] = [{"text": event["status"]}]
        if plan:
            admin["dosage"] = {
                "text": f"{plan['dose_amount']} {plan['dose_unit']}".strip(),
                "route": {"text": plan["route"]},
            }
        add(admin)

    for md in conn.execute("SELECT * FROM med_dispenses WHERE code = ?", (code,)).fetchall():
        add(
            {
                "resourceType": "MedicationDispense",
                "id": md["dispense_uid"],
                "status": "completed" if md["handover_confirmed"] else "in-progress",
                "subject": {"reference": f"Patient/{code}"},
                "authorizingPrescription": [{"reference": f"MedicationRequest/{md['order_uid']}"}],
                "whenHandedOver": md["handover_at"] or md["dispensed_at"],
            }
        )

    for st in conn.execute("SELECT * FROM diagnostic_studies WHERE code = ?", (code,)).fetchall():
        report = {
            "resourceType": "DiagnosticReport",
            "id": st["study_uid"],
            "status": "final" if st["status"] == "signed_off" else "preliminary",
            "code": {"text": f"{st['modality']} — {st['study_type']}"},
            "subject": {"reference": f"Patient/{code}"},
            "effectiveDateTime": st["acquired_at"] or st["ordered_at"],
        }
        # Only a clinician-signed report may populate a FHIR conclusion. AI pre-reads
        # are draft decision support and must never be released as a report result.
        signed_report = (st["clinician_report"] or "").strip()
        if st["status"] == "signed_off" and signed_report:
            report["conclusion"] = signed_report
        add(report)

    for pr in conn.execute("SELECT * FROM agent_proposals WHERE code = ?", (code,)).fetchall():
        add(
            {
                "resourceType": "CarePlan",
                "id": pr["proposal_uid"],
                "status": "active" if pr["decision"] == "accepted" else ("revoked" if pr["decision"] == "rejected" else "draft"),
                "intent": "proposal",
                "title": pr["title"],
                "description": f"{pr['rationale']} ({pr['confidence_note']})",
                "subject": {"reference": f"Patient/{code}"},
                "created": pr["created_at"],
            }
        )

    add(
        {
            "resourceType": "Provenance",
            "id": f"prov-{code}",
            "target": [{"reference": f"Patient/{code}"}],
            "recorded": now_iso(),
            "agent": [{"who": {"display": f"KHAI Hospital OS ({region['fhir_profile']})"}}],
        }
    )

    return {
        "resourceType": "Bundle",
        "id": f"everything-{code}-{uuid.uuid4().hex[:6]}",
        "type": "collection",
        "timestamp": now_iso(),
        "total": len(entries),
        "meta": {"tag": [{"system": "https://khai.hospital/region", "code": region["code"], "display": region["fhir_profile"]}]},
        "entry": entries,
    }


def _dicom_val(obj: dict[str, Any], tag: str, fallback_key: str, default: str = "") -> str:
    if fallback_key in obj and obj[fallback_key]:
        return str(obj[fallback_key]).strip()
    entry = obj.get(tag)
    if isinstance(entry, dict):
        vals = entry.get("Value") or []
        if vals:
            v = vals[0]
            if isinstance(v, dict):
                return str(v.get("Alphabetic") or "").strip()
            return str(v).strip()
    return default


def ingest_dicomweb_study(
    conn: sqlite3.Connection,
    payload: dict[str, Any],
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Ingest DICOMweb QIDO-RS / Orthanc PACS JSON metadata into diagnostic_studies."""
    study_uid = _dicom_val(payload, "0020000D", "study_uid") or f"STD-{uuid.uuid4().hex[:10].upper()}"
    raw_pid = _dicom_val(payload, "00100020", "patient_code")
    code = re.sub(r"[^A-Z0-9_-]", "", raw_pid.upper())[:16]
    if not code or len(code) < 3:
        raise ValueError("DICOMweb PatientID (00100020) or patient_code (3-16 chars) is required")

    modality = _dicom_val(payload, "00080060", "modality", "CT").upper()
    study_type = _dicom_val(payload, "00081030", "study_type", f"{modality} PACS Study")
    priority = str(payload.get("priority") or "urgent").lower()
    dept = "Pathology" if modality in ("SM", "PATH") else "Radiology"
    study_date = _dicom_val(payload, "00080020", "study_date")
    ordered_at = _hl7_ts_to_iso(study_date) if study_date else now_iso()

    _ensure_patient(conn, code, region_code, ward_or_clinic=f"{dept} PACS Feed")
    conn.execute(
        """INSERT INTO diagnostic_studies
           (study_uid, code, modality, study_type, department, status, priority, ordered_at, acquired_at, ai_preread_json)
           VALUES (?, ?, ?, ?, ?, 'acquired', ?, ?, ?, ?)
           ON CONFLICT(study_uid) DO UPDATE SET acquired_at = excluded.acquired_at""",
        (
            study_uid,
            code,
            "PATH" if modality == "SM" else modality,
            study_type,
            dept,
            priority,
            ordered_at,
            now_iso(),
            json.dumps({"source": "dicomweb_pacs", "dicom_study_uid": study_uid}),
        ),
    )
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="dicomweb_study_ingested",
        resource_type="diagnostic_study",
        resource_id=study_uid,
        region_code=region_code,
        detail={"code": code, "modality": modality, "study_type": study_type},
    )
    return {"ok": True, "code": code, "study_uid": study_uid, "modality": modality, "study_type": study_type}


def build_capability_statement() -> dict[str, Any]:
    """Honest FHIR R4 CapabilityStatement listing implemented surfaces only.

    Public, PHI-free metadata. Not a US Core/SMART/ABDM conformance assertion,
    not terminology-server validation, and not certification.
    """
    return {
        "resourceType": "CapabilityStatement",
        "id": "khai-hospital-os",
        "url": "https://khai.hospital/fhir/CapabilityStatement/khai-hospital-os",
        "version": "0.1-draft",
        "name": "KHAIHospitalOSImplementedSurfaces",
        "title": "KHAI Hospital OS — implemented surfaces (draft, not certified)",
        "status": "draft",
        "experimental": True,
        "date": "2026-12-27",
        "publisher": "Biswajit Roy Bardhan / KHAI",
        "kind": "instance",
        "software": {"name": "KHAI Hospital OS", "version": "0.1"},
        "implementation": {
            "description": (
                "Brownfield decision-support layer over existing HIS/EMR/LIS/PACS. "
                "Lists implemented in-product surfaces only; not US Core STU 6.1, "
                "SMART App Launch, NHCX, UHI or ABDM conformance certification."
            )
        },
        "fhirVersion": "4.0.1",
        "format": ["json"],
        "rest": [
            {
                "mode": "server",
                "security": {
                    "cors": False,
                    "description": (
                        "Staff JWT RBAC and site scoping required for clinical endpoints; "
                        "self-only CSP, consent checks and append-only hash-chained audit."
                    ),
                },
                "resource": [
                    {
                        "type": "Patient",
                        "interaction": [],
                        "documentation": "Returned inside the $everything Bundle; no standalone Patient/read or search-type endpoint.",
                        "operation": [{"name": "everything", "definition": "GET /fhir/Patient/<code>/$everything"}],
                    },
                    {
                        "type": "Bundle",
                        "interaction": [{"code": "create"}],
                        "documentation": "POST /fhir/Bundle (ingest); updateCreate=false.",
                        "updateCreate": False,
                    },
                    {
                        "type": "Observation",
                        "documentation": "Returned in $everything; LOINC coding and UCUM units used where mapped.",
                    },
                    {"type": "Consent", "documentation": "Returned in $everything; consent-gated access."},
                    {"type": "Provenance", "documentation": "Returned in $everything."},
                    {
                        "type": "MedicationRequest",
                        "documentation": "Draft/sign-off only inside KHAI workflows; no standalone REST endpoint and no autonomous prescribe or dispense.",
                    },
                ],
            }
        ],
        "documentation": (
            "HL7 v2 MLLP ORU^R01 ingestion and DICOMweb QIDO-RS study ingest are "
            "implemented via /api/interop/*; see docs/INTEROPERABILITY_CONFORMANCE_MATRIX.md."
        ),
    }


def validate_fhir_rail(bundle: dict[str, Any], region_code: str) -> dict[str, Any]:
    """Run structural conformance checks on a FHIR R4 Bundle for target national rails."""
    reg = get_region(region_code)
    entries = bundle.get("entry") or []
    rtypes = [((e.get("resource") or {}).get("resourceType")) for e in entries]
    checks = {
        "is_bundle": bundle.get("resourceType") == "Bundle",
        "has_patient": "Patient" in rtypes,
        "has_consent": "Consent" in rtypes,
        "has_provenance": "Provenance" in rtypes,
        "observations_use_loinc_and_ucum": True,
    }
    for e in entries:
        res = e.get("resource") or {}
        if res.get("resourceType") == "Observation":
            codings = (res.get("code") or {}).get("coding") or []
            if not any(c.get("system") == "http://loinc.org" and c.get("code") for c in codings):
                checks["observations_use_loinc_and_ucum"] = False
            vq = res.get("valueQuantity")
            if vq and vq.get("system") != "http://unitsofmeasure.org":
                checks["observations_use_loinc_and_ucum"] = False

    passed = all(checks.values())
    return {
        "valid": passed,
        "region_code": reg["code"],
        "fhir_profile": reg["fhir_profile"],
        "resource_count": len(entries),
        "checks": checks,
    }
