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
