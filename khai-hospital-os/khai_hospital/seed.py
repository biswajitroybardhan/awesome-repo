"""Synthetic non-PHI reference hospital seed data for instant verification and evaluation."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from .agents import run_hospital_wide_sweep
from .billing import ensure_default_subscription
from .db import now_iso
from .security import CryptoBox, append_audit, hash_password, sha256_hex

DEFAULT_STAFF_PASSWORD = "KhaiHospital!2026"
DEMO_SYNC_TOKEN = "khai-demo-device-token-2026-verify"


def seed_demo_hospital(conn: sqlite3.Connection, crypto: CryptoBox, default_region: str = "SG") -> None:
    """Populate initial staff roles, synthetic multi-country patients, meds, studies, and days if empty."""
    existing_users = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    if existing_users > 0:
        return

    ts = now_iso()
    conn.execute(
        "INSERT OR REPLACE INTO site_config (key, value, updated_at) VALUES ('active_region', ?, ?)",
        (default_region, ts),
    )
    ensure_default_subscription(conn, default_region)

    staff = [
        ("admin", "System Administrator", "admin", "Digital Health IT"),
        ("coord.lin", "Coordinator Lin Mei", "coordinator", "Integrated Care"),
        ("dr.chen", "Dr. A. Chen (Internal Medicine)", "clinician", "Internal Medicine"),
        ("pharm.tan", "Pharmacist R. Tan", "pharmacist", "Central Pharmacy"),
        ("rad.kumar", "Dr. S. Kumar (Radiology / MDT)", "radiologist_mdt", "Radiology & Pathology"),
    ]
    pw_hash = hash_password(DEFAULT_STAFF_PASSWORD)
    for uname, dname, role, dept in staff:
        conn.execute(
            "INSERT INTO users (username, display_name, role, department, password_hash, active, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (uname, dname, role, dept, pw_hash, ts),
        )

    patients = [
        ("SGP01", "60_69", "male", "Cardiometabolic Clinic · SG", "SG", ["hypertension", "diabetes_t2"], "dr.chen", "high"),
        ("CHN02", "50_59", "female", "Pulmonary & MDT Ward · CN", "CN", ["pulmonary_nodule", "hypertension"], "dr.chen", "critical"),
        ("AUS03", "70_plus", "male", "Rural Telehealth Hub · AU", "AU", ["diabetes_t2", "ckd_stage3"], "dr.chen", "high"),
        ("IND04", "40_49", "female", "District NCD Clinic · IN", "IN", ["prediabetes", "hypertension"], "dr.chen", "standard"),
    ]
    for code, age, sex, ward, reg, conds, clin, risk in patients:
        conn.execute(
            """INSERT INTO patients (code, age_band, sex, ward_or_clinic, region_code, conditions_json, assigned_clinician, risk_tier, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (code, age, sex, ward, reg, json.dumps(conds), clin, risk, ts, ts),
        )
        conn.execute(
            """INSERT INTO consents (code, region_code, purpose, consent_version, language, status, granted_at, recorded_by)
               VALUES (?, ?, 'hospital_care_and_sync', '2.0', 'en', 'active', ?, 'coord.lin')""",
            (code, reg, ts),
        )

    # Register one compatible khai-sync-v2 mobile device token for SGP01
    conn.execute(
        """INSERT INTO sync_devices (token_digest, token_id, code, device_id, label, consent_version, consent_at, active, created_at)
           VALUES (?, 'DEVTOK-SGP01', 'SGP01', 'android-sgp01-001', 'SGP01 Phone', '2.0', ?, 1, ?)""",
        (sha256_hex(DEMO_SYNC_TOKEN), ts, ts),
    )

    # Seed 6 days of home measurements + food + medicines for SGP01 and IND04
    base_dt = datetime.now(timezone.utc)
    sgp_readings = [
        (5, 148, 92, 152, "taken", "taken", ["oats", "salted_pickle"]),
        (4, 154, 94, 160, "taken", "skipped", ["rice_dal", "papad"]),
        (3, 156, 95, 158, "taken", "skipped", ["noodles", "soy_sauce"]),
        (2, 162, 98, 168, "taken", "changed", ["fish_soup"]),
        (1, 182, 106, 174, "taken", "skipped", ["instant_ramen"]),
        (0, 150, 92, 150, "taken", "taken", ["steamed_greens"]),
    ]
    for offset, sys_v, dia_v, glu_v, med1, med2, foods in sgp_readings:
        d_str = (base_dt - timedelta(days=offset)).strftime("%Y-%m-%d")
        rec = {
            "date": d_str,
            "code": "SGP01",
            "meals": {"breakfast": [foods[0]], "dinner": foods},
            "medicines": {"Amlodipine 5mg": med1, "Metformin 500mg": med2},
            "vitals": {"bp_sys": sys_v, "bp_dia": dia_v, "pulse": 78, "glucose": glu_v, "glucose_context": "fasting", "weight": 74.2},
            "note": "Home cuff check" if offset else "Swelled ankles noted",
        }
        conn.execute(
            "INSERT INTO day_records (code, date, device_id, payload_enc, completeness, updated_at) VALUES ('SGP01', ?, 'android-sgp01-001', ?, 'complete', ?)",
            (d_str, crypto.encrypt_json(rec), ts),
        )
        obs_ts = f"{d_str}T08:00:00Z"
        for loinc, disp, val, unit in [
            ("8480-6", "Systolic blood pressure", sys_v, "mm[Hg]"),
            ("8462-4", "Diastolic blood pressure", dia_v, "mm[Hg]"),
            ("1558-6", "Fasting glucose [Mass/volume] in Serum or Plasma", glu_v, "mg/dL"),
        ]:
            conn.execute(
                """INSERT INTO observations (code, source, loinc_code, display, value_num, value_text, unit, interpretation, observed_at, raw_ref, created_at)
                   VALUES ('SGP01', 'khai_sync_v2', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (loinc, disp, float(val), str(val), unit, "H" if val >= 140 else "N", obs_ts, d_str, ts),
            )

    # Seed Medication Orders & Dispenses demonstrating all closed-loop states
    conn.execute(
        "INSERT INTO med_orders (order_uid, code, medication_name, rxnorm_or_code, dose, frequency, prescriber, status, prescribed_at) VALUES ('ORD-SGP01-1', 'SGP01', 'Amlodipine 5mg', '197361', '5 mg', 'once daily', 'dr.chen', 'active', ?)",
        (ts,),
    )
    conn.execute(
        "INSERT INTO med_dispenses (dispense_uid, order_uid, code, qr_token, quantity, pharmacist, dispensed_at, handover_confirmed, handover_at, handover_by) VALUES ('DSP-SGP01-1', 'ORD-SGP01-1', 'SGP01', 'QR-SG-88412', '30 tabs', 'pharm.tan', ?, 1, ?, 'pharm.tan')",
        (ts, ts),
    )
    conn.execute(
        "INSERT INTO med_orders (order_uid, code, medication_name, rxnorm_or_code, dose, frequency, prescriber, status, prescribed_at) VALUES ('ORD-SGP01-2', 'SGP01', 'Metformin 500mg', '860975', '500 mg', 'twice daily', 'dr.chen', 'active', ?)",
        (ts,),
    )
    conn.execute(
        "INSERT INTO med_dispenses (dispense_uid, order_uid, code, qr_token, quantity, pharmacist, dispensed_at, handover_confirmed, handover_at, handover_by) VALUES ('DSP-SGP01-2', 'ORD-SGP01-2', 'SGP01', 'QR-SG-88413', '60 tabs', 'pharm.tan', ?, 1, ?, 'pharm.tan')",
        (ts, ts),
    )
    # AUS03: prescribed but NOT dispensed yet (will trigger discrepancy)
    conn.execute(
        "INSERT INTO med_orders (order_uid, code, medication_name, rxnorm_or_code, dose, frequency, prescriber, status, prescribed_at) VALUES ('ORD-AUS03-1', 'AUS03', 'Empagliflozin 10mg', '1545653', '10 mg', 'once daily', 'dr.chen', 'active', ?)",
        (ts,),
    )
    # CHN02: dispensed, awaiting handover + CT & Pathology studies for MDT
    conn.execute(
        "INSERT INTO med_orders (order_uid, code, medication_name, rxnorm_or_code, dose, frequency, prescriber, status, prescribed_at) VALUES ('ORD-CHN02-1', 'CHN02', 'Valsartan 80mg', '313572', '80 mg', 'once daily', 'dr.chen', 'active', ?)",
        (ts,),
    )
    conn.execute(
        "INSERT INTO med_dispenses (dispense_uid, order_uid, code, qr_token, quantity, pharmacist, dispensed_at, handover_confirmed) VALUES ('DSP-CHN02-1', 'ORD-CHN02-1', 'CHN02', 'QR-CN-10294', '28 tabs', 'pharm.tan', ?, 0)",
        (ts,),
    )
    conn.execute(
        """INSERT INTO diagnostic_studies (study_uid, code, modality, study_type, department, status, priority, ordered_at, acquired_at, ai_preread_json)
           VALUES ('STD-CHN02-CT', 'CHN02', 'CT', 'Chest CT Low-Dose (Lung Nodule Screen)', 'Radiology', 'ai_pre_read', 'urgent', ?, ?, ?)""",
        (
            ts,
            ts,
            json.dumps(
                {
                    "model": "khai-rad-triage-rule-v1",
                    "findings": "8mm right upper lobe ground-glass nodule flagged for thoracic radiologist verification (slice 114/280). Requires clinician sign-off.",
                    "urgency_flag": True,
                    "requires_clinician_signoff": True,
                }
            ),
        ),
    )
    conn.execute(
        """INSERT INTO diagnostic_studies (study_uid, code, modality, study_type, department, status, priority, ordered_at, acquired_at, ai_preread_json)
           VALUES ('STD-CHN02-PATH', 'CHN02', 'PATH', 'Bronchial Biopsy WSI Histopathology', 'Pathology', 'acquired', 'urgent', ?, ?, '{}')""",
        (ts, ts),
    )

    append_audit(
        conn,
        actor="system_seed",
        role="admin",
        action="hospital_seed_initialized",
        resource_type="site",
        resource_id=default_region,
        region_code=default_region,
        detail={"patients": 4, "note": "Synthetic non-PHI reference hospital cohort"},
    )
    run_hospital_wide_sweep(conn, crypto, actor="system_seed", role="coordinator", region_code=default_region)
    conn.commit()


def seed_medication_adherence(conn: sqlite3.Connection) -> None:
    """Idempotently add administration plans and seven days of dose history.

    The history mixes on-time, late, skipped, and missed doses so the adherence
    KPIs and escalation tasks are meaningful without touching a live database.
    """
    from .medication_adherence import create_plan_from_order, ensure_schedule

    has_orders = conn.execute("SELECT COUNT(*) AS c FROM med_orders").fetchone()["c"] > 0
    if not has_orders:
        return

    plans = {
        "ORD-SGP01-1": {
            "route": "oral",
            "food_relation": "no_relation",
            "dose_amount": "5",
            "dose_unit": "mg",
            "frequency": "once daily",
            "times": ["08:00"],
            "duration_days": 90,
            "days_supply": 30,
        },
        "ORD-SGP01-2": {
            "route": "oral",
            "food_relation": "after_food",
            "dose_amount": "500",
            "dose_unit": "mg",
            "frequency": "twice daily",
            "times": ["08:00", "20:00"],
            "duration_days": 90,
            "days_supply": 30,
        },
        "ORD-CHN02-1": {
            "route": "oral",
            "food_relation": "no_relation",
            "dose_amount": "80",
            "dose_unit": "mg",
            "frequency": "once daily",
            "times": ["08:00"],
            "days_supply": 5,
        },
        # Deliberately incomplete: oral medicine with no food timing. This keeps
        # one pharmacist review task visible in the reference workspace.
        "ORD-AUS03-1": {
            "route": "oral",
            "food_relation": "unspecified",
            "dose_amount": "10",
            "dose_unit": "mg",
            "frequency": "once daily",
            "times": ["08:00"],
        },
    }

    created_plans = 0
    for order_uid, body in plans.items():
        if conn.execute("SELECT 1 FROM med_admin_plans WHERE order_uid = ?", (order_uid,)).fetchone():
            continue
        order = conn.execute("SELECT * FROM med_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        if not order:
            continue
        create_plan_from_order(conn, order, body, created_by="dr.chen", generate=False)
        created_plans += 1

    history = conn.execute("SELECT COUNT(*) AS c FROM med_dose_events").fetchone()["c"] > 0
    if not history:
        ensure_schedule(conn, days_ahead=3)
        local_tz = datetime.now().astimezone().tzinfo
        today = datetime.now().astimezone().date()

        def store_event(order_uid: str, code: str, when: datetime, slot: str, food: str, status: str, late_minutes: int = 0) -> None:
            scheduled = when
            window_start = when - timedelta(minutes=60)
            window_end = when + timedelta(minutes=60)
            taken_at = None
            notes = ""
            if status == "taken":
                taken_at = when
            elif status == "late":
                taken_at = when + timedelta(minutes=late_minutes)
                status = "taken"
            elif status == "skipped":
                notes = "Patient reported nausea; advised to contact clinic."
            elif status == "missed":
                notes = "No confirmation recorded."
            conn.execute(
                """INSERT OR IGNORE INTO med_dose_events
                   (order_uid, code, scheduled_at, window_start, window_end, slot_label,
                    food_relation, status, taken_at, confirmed_by, confirmed_role,
                    confirmation_method, notes, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    order_uid,
                    code,
                    scheduled.replace(microsecond=0).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    window_start.replace(microsecond=0).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    window_end.replace(microsecond=0).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    slot,
                    food,
                    status,
                    taken_at.replace(microsecond=0).astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if taken_at else None,
                    "pharm.tan" if status == "taken" else None,
                    "pharmacist" if status == "taken" else None,
                    "staff_recorded" if status == "taken" else "",
                    notes,
                    now_iso(),
                ),
            )

        def at(day_offset: int, hhmm: str) -> datetime:
            hours, minutes = (int(part) for part in hhmm.split(":"))
            return datetime.combine(today - timedelta(days=day_offset), datetime.min.time(), tzinfo=local_tz).replace(hour=hours, minute=minutes)

        # Amlodipine: one missed dose, one late dose, otherwise on time.
        if conn.execute("SELECT 1 FROM med_orders WHERE order_uid = 'ORD-SGP01-1'").fetchone():
            for days_ago in range(1, 8):
                if days_ago == 1:
                    # An overdue, still-unconfirmed dose keeps one item actionable in
                    # the demo regardless of the time of day it is opened.
                    status = "scheduled"
                elif days_ago == 3:
                    status = "missed"
                elif days_ago == 5:
                    status = "late"
                else:
                    status = "taken"
                store_event("ORD-SGP01-1", "SGP01", at(days_ago, "08:00"), "breakfast", "no_relation", status, late_minutes=75)

        # Metformin: evening dose skipped yesterday, late three days ago, missed five days ago.
        if conn.execute("SELECT 1 FROM med_orders WHERE order_uid = 'ORD-SGP01-2'").fetchone():
            for days_ago in range(1, 8):
                store_event("ORD-SGP01-2", "SGP01", at(days_ago, "08:00"), "breakfast", "after_food", "taken")
                if days_ago == 1:
                    status, late = "skipped", 0
                elif days_ago == 3:
                    status, late = "late", 90
                elif days_ago == 5:
                    status, late = "missed", 0
                else:
                    status, late = "taken", 0
                store_event("ORD-SGP01-2", "SGP01", at(days_ago, "20:00"), "dinner", "after_food", status, late_minutes=late)

        # Valsartan: on time except one late evening-like morning dose.
        if conn.execute("SELECT 1 FROM med_orders WHERE order_uid = 'ORD-CHN02-1'").fetchone():
            for days_ago in range(1, 6):
                status = "late" if days_ago == 2 else "taken"
                store_event("ORD-CHN02-1", "CHN02", at(days_ago, "08:00"), "breakfast", "no_relation", status, late_minutes=75)

    conn.commit()


def seed_operational_layout(conn: sqlite3.Connection) -> None:
    """Idempotently add the reference bed board and complete NEWS2 vital signs.

    Runs on both fresh and existing demo databases so evaluators see the
    patient-flow and early-warning features without resetting their data.
    """
    ts = now_iso()

    if conn.execute("SELECT COUNT(*) AS c FROM beds").fetchone()["c"] == 0:
        def dt_hours_ago(hours: int) -> str:
            return (
                (datetime.now(timezone.utc) - timedelta(hours=hours))
                .replace(microsecond=0)
                .isoformat()
                .replace("+00:00", "Z")
            )

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        layout = [
            ("Cardiology Ward A", "A-01", "inpatient", "occupied", "SGP01", dt_hours_ago(30), today, ""),
            ("Cardiology Ward A", "A-02", "inpatient", "occupied", "CHN02", dt_hours_ago(52), "", ""),
            ("Cardiology Ward A", "A-03", "inpatient", "available", None, None, "", ""),
            ("Cardiology Ward A", "A-04", "inpatient", "cleaning", None, None, "", "Awaiting housekeeping"),
            ("Respiratory Ward B", "B-01", "inpatient", "occupied", "AUS03", dt_hours_ago(20), "", ""),
            ("Respiratory Ward B", "B-02", "inpatient", "available", None, None, "", ""),
            ("Respiratory Ward B", "B-03", "isolation", "blocked", None, None, "", "Negative-pressure maintenance"),
            ("Emergency Department", "ED-01", "ED", "occupied", "IND04", dt_hours_ago(6), "", ""),
            ("Emergency Department", "ED-02", "ED", "available", None, None, "", ""),
            ("Emergency Department", "ED-03", "ED", "available", None, None, "", ""),
            ("Surgical HDU", "H-01", "HDU", "available", None, None, "", ""),
            ("Surgical HDU", "H-02", "HDU", "available", None, None, "", ""),
        ]
        for ward, label, bed_type, status, code, occupied_since, expected_discharge, barrier in layout:
            existing_patient = None
            if code:
                row = conn.execute("SELECT code FROM patients WHERE code = ?", (code,)).fetchone()
                existing_patient = row["code"] if row else None
            conn.execute(
                """INSERT INTO beds
                   (ward, bed_label, bed_type, status, patient_code, occupied_since,
                    expected_discharge, discharge_barrier, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ward,
                    label,
                    bed_type,
                    status if (status != "occupied" or existing_patient) else "available",
                    existing_patient,
                    occupied_since if existing_patient else None,
                    expected_discharge if existing_patient else "",
                    barrier,
                    ts,
                ),
            )

    # Complete NEWS2 parameter sets for the reference cohort (idempotent per patient).
    vitals = {
        "SGP01": [(22, "9279-1", "Respiratory rate", "/min"), (94, "2708-6", "Oxygen saturation", "%"),
                  (182, "8480-6", "Systolic blood pressure", "mm[Hg]"), (96, "8867-4", "Heart rate", "/min"),
                  (37.8, "8310-5", "Body temperature", "Cel")],
        "CHN02": [(26, "9279-1", "Respiratory rate", "/min"), (90, "2708-6", "Oxygen saturation", "%"),
                  (88, "8480-6", "Systolic blood pressure", "mm[Hg]"), (124, "8867-4", "Heart rate", "/min"),
                  (38.6, "8310-5", "Body temperature", "Cel")],
        "AUS03": [(20, "9279-1", "Respiratory rate", "/min"), (96, "2708-6", "Oxygen saturation", "%"),
                  (148, "8480-6", "Systolic blood pressure", "mm[Hg]"), (88, "8867-4", "Heart rate", "/min"),
                  (36.8, "8310-5", "Body temperature", "Cel")],
        "IND04": [(22, "9279-1", "Respiratory rate", "/min"), (95, "2708-6", "Oxygen saturation", "%"),
                  (118, "8480-6", "Systolic blood pressure", "mm[Hg]"), (102, "8867-4", "Heart rate", "/min"),
                  (37.9, "8310-5", "Body temperature", "Cel")],
    }
    for code, params in vitals.items():
        if not conn.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
            continue
        if conn.execute("SELECT 1 FROM observations WHERE code = ? AND source = 'seed_ews' LIMIT 1", (code,)).fetchone():
            continue
        for value, loinc, display, unit in params:
            conn.execute(
                """INSERT INTO observations
                   (code, source, loinc_code, display, value_num, value_text, unit, interpretation, observed_at, raw_ref, created_at)
                   VALUES (?, 'seed_ews', ?, ?, ?, ?, ?, ?, ?, 'seed-ews', ?)""",
                (code, loinc, display, value, str(value), unit, "N", ts, ts),
            )
        # Consciousness (ACVPU) as a text observation.
        acvpu = "V" if code == "CHN02" else "A"
        conn.execute(
            """INSERT INTO observations
               (code, source, loinc_code, display, value_num, value_text, unit, interpretation, observed_at, raw_ref, created_at)
               VALUES (?, 'seed_ews', '67775-7', 'Level of consciousness (ACVPU)', NULL, ?, '', 'N', ?, 'seed-ews', ?)""",
            (code, acvpu, ts, ts),
        )

    seed_medication_adherence(conn)
    from .patient_portal import seed_demo_access

    seed_demo_access(conn, code="SGP01")
    conn.commit()

