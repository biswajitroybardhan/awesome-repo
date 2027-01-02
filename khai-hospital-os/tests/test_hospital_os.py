"""Comprehensive API, security, interoperability, and workflow tests for KHAI Hospital OS."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import argparse
import hashlib
import hmac
import io
from contextlib import redirect_stderr, redirect_stdout
import json
import os
import re
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet

from khai_hospital import abdm, create_app
from khai_hospital.billing import sign_webhook_payload
from khai_hospital.cli import cmd_dr_readiness, cmd_drill_restore, cmd_restore_db
from khai_hospital.config import load_config
from khai_hospital.db import connect, init_db, now_iso
from khai_hospital.dr_readiness import evaluate_dr_readiness
from khai_hospital.i18n import EXTRA_STRINGS
from khai_hospital.i18n_native_extra import NATIVE_EXTRA
from khai_hospital.seed import DEFAULT_STAFF_PASSWORD, DEMO_SYNC_TOKEN
from khai_hospital.security import append_audit, hash_password, verify_audit_chain


class HospitalOSTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_hospital.db")
        self.app = create_app(
            {
                "DATA_DIR": self.tmpdir.name,
                "DB_PATH": self.db_path,
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
                "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str) -> str:
        res = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": DEFAULT_STAFF_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    def _auth(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_security_headers_strict_csp(self):
        """Every response must carry the hardened security headers (no unsafe-inline styles)."""
        responses = [self.client.get("/"), self.client.get("/api/meta")]
        try:
            for resp in responses:
                # Consume body so file-backed responses (index.html) release their handle.
                body = resp.get_data(as_text=True)
                self.assertIn(resp.status_code, (200, 201), body)
                self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
                self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")
                self.assertTrue(resp.headers.get("Permissions-Policy"))
                csp = resp.headers.get("Content-Security-Policy", "")
                self.assertIn("default-src 'self'", csp)
                self.assertIn("script-src 'self'", csp)
                self.assertIn("style-src 'self'", csp)
                self.assertNotIn("unsafe-inline", csp)
                self.assertIn("object-src 'none'", csp)
                self.assertIn("frame-ancestors 'none'", csp)
            # API responses must never be cached by browsers or intermediaries.
            self.assertEqual(responses[1].headers.get("Cache-Control"), "no-store")
        finally:
            for resp in responses:
                resp.close()

    def test_health_meta_and_metrics(self):
        r1 = self.client.get("/healthz")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.get_json(), {"status": "ok"})

        r2 = self.client.get("/api/meta")
        self.assertEqual(r2.status_code, 200)
        meta = r2.get_json()
        codes = {r["code"] for r in meta["regions"]}
        self.assertEqual(codes, {"CN", "SG", "AU", "IN", "EU", "US"})
        self.assertIn("zh-CN", meta["i18n"])
        self.assertIn("ar", meta["i18n"])
        self.assertNotIn("owner", meta)
        self.assertNotIn("demo_seeded", meta)

        r3 = self.client.get("/metrics")
        self.assertEqual(r3.status_code, 200)
        self.assertIn("khai_patients_total", r3.get_data(as_text=True))

    def test_i18n_baseline_and_portal_meta(self):
        # The patient portal consumes the same locale bundles as the command center.
        meta = self.client.get("/api/meta").get_json()
        portal_meta = self.client.get("/api/portal/meta").get_json()
        self.assertEqual(portal_meta["i18n"], meta["i18n"])
        required = {
            "ui_hospital_command_center",
            "ui_your_medicines",
            "portal_safety",
            "sym_chest_pain",
            "aria_interface_language",
        }
        for code, bundle in meta["i18n"].items():
            self.assertTrue(required.issubset(bundle["strings"]), code)
            self.assertEqual(bundle["code"], code)
        self.assertEqual(meta["i18n"]["ar"]["dir"], "rtl")
        self.assertTrue(meta["i18n"]["ar"]["reviewed"])
        self.assertTrue(meta["i18n"]["en"]["reviewed"])

        india_locales = {
            "te", "mr", "gu", "bn-IN", "kn", "ml", "pa", "or", "as", "ur",
            "ne", "sa", "kok", "mai", "mni", "brx", "doi", "ks", "sd", "sat",
        }
        for code in india_locales:
            bundle = meta["i18n"][code]
            self.assertEqual(bundle["code"], code)
            self.assertEqual(bundle["dir"], "rtl" if code in {"ur", "sd"} else "ltr")
            self.assertTrue(bundle["reviewed"])
            self.assertNotIn("???", bundle["label"])
            native = NATIVE_EXTRA[code]
            self.assertEqual(set(native), set(EXTRA_STRINGS), code)
            for key, english in EXTRA_STRINGS.items():
                value = bundle["strings"][key]
                self.assertEqual(value, native[key], f"{code}:{key}")
                self.assertNotIn("???", value, f"{code}:{key}")
                if key != "brand":
                    self.assertNotEqual(value, english, f"{code}:{key}")

    def test_rbac_enforcement_and_audit_chain(self):
        # Unauthenticated rejected
        self.assertEqual(self.client.get("/api/dashboard").status_code, 401)

        pharm_tok = self._login("pharm.tan")
        clin_tok = self._login("dr.chen")

        # Pharmacist cannot sign a new MedicationRequest (clinician/admin only)
        r_forbid = self.client.post(
            "/api/medications/orders",
            headers=self._auth(pharm_tok),
            json={"code": "SGP01", "medication_name": "Losartan", "dose": "50 mg"},
        )
        self.assertEqual(r_forbid.status_code, 403)

        # Clinician cannot dispense (pharmacist/admin only)
        r_forbid2 = self.client.post(
            "/api/medications/dispense",
            headers=self._auth(clin_tok),
            json={"order_uid": "ORD-AUS03-1", "quantity": "30 tabs"},
        )
        self.assertEqual(r_forbid2.status_code, 403)

        # Audit hash chain must verify cleanly
        r_verify = self.client.get("/api/audit/verify", headers=self._auth(clin_tok))
        self.assertEqual(r_verify.status_code, 200)
        self.assertTrue(r_verify.get_json()["valid"])

        # Append-only SQLite triggers must block in-DB UPDATE/DELETE tampering.
        conn = connect(self.db_path)
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE audit_log SET action = 'tampered_action' WHERE id = 1")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM audit_log WHERE id = 1")
        # Simulate out-of-band/raw-file tampering by removing the triggers and
        # confirm the hash chain independently detects the altered row.
        conn.execute("DROP TRIGGER trg_audit_log_no_update")
        conn.execute("DROP TRIGGER trg_audit_log_no_delete")
        conn.execute("UPDATE audit_log SET action = 'tampered_action' WHERE id = 1")
        conn.commit()
        conn.close()
        r_tamper = self.client.get("/api/audit/verify", headers=self._auth(clin_tok))
        self.assertFalse(r_tamper.get_json()["valid"])

    def test_b2b_sales_leads_and_buyer_readiness(self):
        """Demo lead capture is business-contact-only, RBAC-protected for follow-up, and audited."""
        r = self.client.post(
            "/api/sales/demo-request",
            json={
                "organization": "Northwell Demo Hospital",
                "contact_name": "Avery Admin",
                "contact_email": "avery@northwell.example",
                "contact_phone": "+1-555-0100",
                "country": "US",
                "role_title": "CMIO",
                "bed_count": 350,
                "interests": ["pilot_90_day", "hl7_fhir_integration", "not_a_real_interest"],
                "timeline": "Pilot this quarter",
                "current_system": "Epic + HL7 v2",
                "message": "90-day chronic-care pilot, no patient data in this form.",
                "source": "unit-test",
            },
        )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        lead = r.get_json()["lead"]
        lead_uid = lead["lead_uid"]
        self.assertTrue(lead_uid.startswith("LEAD-"))
        self.assertEqual(lead["status"], "new")
        self.assertIn("No PHI", lead["next_step"])

        r_bad = self.client.post(
            "/api/sales/demo-request",
            json={"organization": "X", "contact_name": "Y", "contact_email": "bad-email"},
        )
        self.assertEqual(r_bad.status_code, 400)

        self.assertEqual(self.client.get("/api/sales/leads").status_code, 401)
        admin = self._auth(self._login("admin"))
        r_list = self.client.get("/api/sales/leads", headers=admin)
        self.assertEqual(r_list.status_code, 200, r_list.get_data(as_text=True))
        leads = r_list.get_json()["leads"]
        self.assertEqual([x["lead_uid"] for x in leads].count(lead_uid), 1)
        stored = next(x for x in leads if x["lead_uid"] == lead_uid)
        self.assertEqual(stored["interests"], ["pilot_90_day", "hl7_fhir_integration"])
        self.assertEqual(stored["contact_phone"], "+1-555-0100")
        self.assertEqual(stored["timeline"], "Pilot this quarter")
        self.assertEqual(stored["current_system"], "Epic + HL7 v2")

        r_status = self.client.post(
            f"/api/sales/leads/{lead_uid}/status",
            headers=admin,
            json={"status": "qualified", "note": "Budget owner identified"},
        )
        self.assertEqual(r_status.status_code, 200, r_status.get_data(as_text=True))
        self.assertEqual(r_status.get_json()["status"], "qualified")
        self.assertEqual(self.client.post(f"/api/sales/leads/{lead_uid}/status", headers=admin, json={"status": "bogus"}).status_code, 400)
        self.assertEqual(self.client.post("/api/sales/leads/LEAD-MISSING/status", headers=admin, json={"status": "won"}).status_code, 404)

        self.assertEqual(self.client.get("/api/admin/readiness").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/readiness", headers=self._auth(self._login("coord.lin"))).status_code, 403)
        r_ready = self.client.get("/api/admin/readiness", headers=admin)
        self.assertEqual(r_ready.status_code, 200, r_ready.get_data(as_text=True))
        ready = r_ready.get_json()
        self.assertIn("readiness_checks", ready)
        self.assertIn("commercial_model", ready)
        self.assertIn("sales_pipeline", ready)
        self.assertGreaterEqual(ready["sales_pipeline"]["total_leads"], 1)
        self.assertNotIn("JWT_SECRET", json.dumps(ready))
        self.assertNotIn("DATA_KEY", json.dumps(ready))
        # Honest procurement posture: config checks pass, unshipped/unevidenced
        # capabilities are reported separately rather than implied as ready.
        self.assertTrue(ready["audit_chain"]["ok"])
        self.assertGreater(ready["audit_chain"]["entries"], 0)
        gap_ids = {g["id"] for g in ready["evidence_gaps"]}
        self.assertEqual(
            gap_ids,
            {
                "sso_scim", "site_tenancy", "third_party_assurance", "ha_dr",
                "terminology_conformance", "accessibility_conformance",
            },
        )
        # G-16 in-app multi-site baseline is evidenced with explicit isolation caveats;
        # the remaining roadmap gaps stay not_yet_evidenced.
        self.assertEqual(ready["evidence_summary"], {"evidenced": 1, "not_yet_evidenced": 5})
        tenancy_gap = next(g for g in ready["evidence_gaps"] if g["id"] == "site_tenancy")
        self.assertEqual(tenancy_gap["status"], "evidenced")
        self.assertIn("not cryptographic tenant isolation", tenancy_gap["detail"])
        self.assertTrue(all(
            g["status"] == "not_yet_evidenced"
            for g in ready["evidence_gaps"] if g["id"] != "site_tenancy"
        ))

        check_ids = {c["id"] for c in ready["readiness_checks"]}
        self.assertIn("security_contact", check_ids)
        self.assertIn("security_public_base_url", check_ids)
        sec_check = next(c for c in ready["readiness_checks"] if c["id"] == "security_contact")
        # Test config does not set a monitored disclosure contact.
        self.assertFalse(sec_check["ok"])
        base_check = next(c for c in ready["readiness_checks"] if c["id"] == "security_public_base_url")
        # Default localhost PUBLIC_BASE_URL is not a public HTTPS canonical.
        self.assertFalse(base_check["ok"])

        self.assertEqual(self.client.get("/api/pilot/metrics.csv").status_code, 401)
        r_csv = self.client.get("/api/pilot/metrics.csv", headers=admin)
        self.assertEqual(r_csv.status_code, 200, r_csv.get_data(as_text=True))
        self.assertIn("text/csv", r_csv.headers.get("Content-Type", ""))
        self.assertIn("metric,value", r_csv.get_data(as_text=True))

        # Staff-only sales lead CSV export contains business contacts, no PHI columns.
        self.assertEqual(self.client.get("/api/sales/leads.csv").status_code, 401)
        r_lead_csv = self.client.get("/api/sales/leads.csv", headers=admin)
        self.assertEqual(r_lead_csv.status_code, 200, r_lead_csv.get_data(as_text=True))
        self.assertIn("lead_uid,created_at,status,organization", r_lead_csv.get_data(as_text=True))
        self.assertIn("avery@northwell.example", r_lead_csv.get_data(as_text=True))

        audit = self.client.get("/api/audit", headers=admin).get_json()["audit"]
        actions = [a["action"] for a in audit if a["resource_id"] == lead_uid]
        self.assertIn("sales_lead_created", actions)
        self.assertIn("sales_lead_status_updated", actions)

    def test_hl7_v2_ingest_triggers_agents_and_fhir_export(self):
        clin_tok = self._login("dr.chen")
        hl7 = "\n".join(
            [
                "MSH|^~\\&|LEGACY_HIS|ZHONGSHAN_WARD|KHAI_OS|CORE|202612051200||ORU^R01|CTRL777|P|2.5",
                "PID|1||MRN778899^^^HIS||ANON^TEST||19600505|M",
                "PV1|1|I|ICU^02^05",
                "OBR|1|ORD1|RAD1|CT^Chest CT Pulmonary|||202612051100",
                "OBX|1|NM|8480-6^Systolic blood pressure||192|mm[Hg]|90-140|HH|||F|||202612051130",
                "RXO|860975^Metformin 850mg|850||mg",
            ]
        )
        res = self.client.post("/api/hl7/ingest", headers=self._auth(clin_tok), json={"message": hl7})
        self.assertEqual(res.status_code, 201, res.get_data(as_text=True))
        body = res.get_json()
        self.assertEqual(body["code"], "MRN778899")
        self.assertEqual(body["observations_ingested"], 1)
        self.assertEqual(body["orders_ingested"], 1)
        self.assertEqual(body["studies_ingested"], 1)
        self.assertGreaterEqual(body["agents"]["triage"]["tasks_created"], 1)

        # FHIR $everything bundle includes Patient, Observation, MedicationRequest, DiagnosticReport, Consent, Provenance
        fhir_res = self.client.get("/fhir/Patient/MRN778899/$everything", headers=self._auth(clin_tok))
        self.assertEqual(fhir_res.status_code, 200)
        bundle = fhir_res.get_json()
        self.assertEqual(bundle["resourceType"], "Bundle")
        rtypes = {e["resource"]["resourceType"] for e in bundle["entry"]}
        self.assertTrue({"Patient", "Observation", "MedicationRequest", "DiagnosticReport", "CarePlan", "Provenance"}.issubset(rtypes))

    def test_fhir_export_never_promotes_ai_preread_to_conclusion(self):
        """Even a signed-off shell report must not export an AI pre-read as its conclusion."""
        from khai_hospital.patient_tools import build_patient_portable_fhir

        secret = "UNRELEASED_AI_PREREAD_SENTINEL"
        conn = connect(self.db_path)
        try:
            conn.execute(
                """INSERT INTO diagnostic_studies
                   (study_uid, code, modality, study_type, department, status, priority,
                    ordered_at, acquired_at, ai_preread_json, clinician_report, signed_by, signed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    "STD-SGP01-EMPTY-REPORT",
                    "SGP01",
                    "CT",
                    "Chest CT Low-Dose (Lung Nodule Screen)",
                    "RADIOLOGY",
                    "signed_off",
                    "routine",
                    "2026-12-16T00:00:00+00:00",
                    "2026-12-16T00:00:00+00:00",
                    json.dumps({"conclusion": secret}),
                    "",
                    "dr.chen",
                    "2026-12-16T00:00:00+00:00",
                ),
            )
            conn.commit()

            portable = build_patient_portable_fhir(conn, "SGP01")
            self.assertNotIn(secret, json.dumps(portable))
            portable_report = next(
                entry["resource"]
                for entry in portable["entry"]
                if entry["resource"].get("resourceType") == "DiagnosticReport"
                and entry["resource"].get("id") == "STD-SGP01-EMPTY-REPORT"
            )
            self.assertEqual(portable_report["status"], "final")
            self.assertNotIn("conclusion", portable_report)
        finally:
            conn.close()

        # Staff $everything export uses the same builder and is safe too.
        clin_headers = self._auth(self._login("dr.chen"))
        staff_export = self.client.get("/fhir/Patient/SGP01/$everything", headers=clin_headers)
        self.assertEqual(staff_export.status_code, 200)
        self.assertNotIn(secret, staff_export.get_data(as_text=True))

    def test_fhir_bundle_ingest_and_mobile_sync_v2(self):
        coord_tok = self._login("coord.lin")
        bundle = {
            "resourceType": "Bundle",
            "type": "collection",
            "entry": [
                {"resource": {"resourceType": "Patient", "id": "AU555", "gender": "female"}},
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "obs-1",
                        "code": {"coding": [{"system": "http://loinc.org", "code": "1558-6", "display": "Fasting glucose"}]},
                        "valueQuantity": {"value": 58, "unit": "mg/dL"},
                        "effectiveDateTime": "2026-12-05T07:00:00Z",
                    }
                },
            ],
        }
        r_fhir = self.client.post("/fhir/Bundle", headers=self._auth(coord_tok), json=bundle)
        self.assertEqual(r_fhir.status_code, 201)
        self.assertEqual(r_fhir.get_json()["code"], "AU555")
        self.assertGreaterEqual(r_fhir.get_json()["agents"]["triage"]["tasks_created"], 1)

        # Test compatible khai-sync-v2 mobile endpoint using pre-seeded SGP01 token
        sync_payload = {
            "schema": "khai-sync-v2",
            "code": "SGP01",
            "device_id": "android-sgp01-001",
            "days": {
                "2026-12-05": {
                    "date": "2026-12-05",
                    "meals": {"breakfast": ["oats"], "dinner": ["chapati", "dal"]},
                    "medicines": {"Amlodipine 5mg": "taken", "Metformin 500mg": "taken"},
                    "vitals": {"bp_sys": 128, "bp_dia": 82, "glucose": 118, "weight": 73.9},
                    "note": "Synced from Khai Tracker Android",
                }
            },
        }
        r_sync = self.client.post(
            "/api/sync",
            headers={"Authorization": f"Bearer {DEMO_SYNC_TOKEN}"},
            json=sync_payload,
        )
        self.assertEqual(r_sync.status_code, 200, r_sync.get_data(as_text=True))
        self.assertEqual(r_sync.get_json()["accepted"], ["2026-12-05"])

    def test_closed_loop_medication_end_to_end(self):
        clin_tok = self._login("dr.chen")
        pharm_tok = self._login("pharm.tan")

        # 1. Clinician creates a DRAFT order (no autonomous prescribing/dispense). Draft must not trigger active discrepancies.
        r_ord = self.client.post(
            "/api/medications/orders",
            headers=self._auth(clin_tok),
            json={"code": "IND04", "medication_name": "Atorvastatin 20mg", "dose": "20 mg", "frequency": "at bedtime"},
        )
        self.assertEqual(r_ord.status_code, 201)
        order = r_ord.get_json()
        order_uid = order["order_uid"]
        self.assertEqual(order["status"], "draft")
        self.assertTrue(order["requires_signoff"])

        ws_draft = self.client.get("/api/medications/workspace", headers=self._auth(pharm_tok)).get_json()
        self.assertFalse(any(d["order_uid"] == order_uid and d["status"] == "open" for d in ws_draft["discrepancies"]))
        # Draft cannot be dispensed before clinician sign-off.
        r_disp_draft = self.client.post(
            "/api/medications/dispense",
            headers=self._auth(pharm_tok),
            json={"order_uid": order_uid, "quantity": "30 tablets"},
        )
        self.assertEqual(r_disp_draft.status_code, 409)

        # 2. Clinician signs off (human review) -> order becomes active and prescribed_not_dispensed opens.
        r_sign = self.client.post(
            f"/api/medications/orders/{order_uid}/sign",
            headers=self._auth(clin_tok),
            json={"note": "Reviewed indication, dose, and allergies; safe to proceed."},
        )
        self.assertEqual(r_sign.status_code, 200, r_sign.get_data(as_text=True))
        self.assertEqual(r_sign.get_json()["status"], "active")

        ws1 = self.client.get("/api/medications/workspace", headers=self._auth(pharm_tok)).get_json()
        self.assertTrue(any(d["order_uid"] == order_uid and d["discrepancy_type"] == "prescribed_not_dispensed" and d["status"] == "open" for d in ws1["discrepancies"]))

        # 3. Pharmacist dispenses with QR token -> prescribed_not_dispensed closes, dispensed_not_handed_over opens
        r_disp = self.client.post(
            "/api/medications/dispense",
            headers=self._auth(pharm_tok),
            json={"order_uid": order_uid, "quantity": "30 tablets"},
        )
        self.assertEqual(r_disp.status_code, 201)
        disp_uid = r_disp.get_json()["dispense_uid"]

        # 4. Handover confirmed -> dispensed_not_handed_over closes
        r_ho = self.client.post(f"/api/medications/handover/{disp_uid}", headers=self._auth(pharm_tok), json={})
        self.assertEqual(r_ho.status_code, 200)
        ws2 = self.client.get("/api/medications/workspace", headers=self._auth(pharm_tok)).get_json()
        still_open = [d for d in ws2["discrepancies"] if d["order_uid"] == order_uid and d["status"] == "open"]
        self.assertEqual(still_open, [])

    def test_medication_adherence_plans_doses_and_fhir(self):
        clin_tok = self._login("dr.chen")
        pharm_tok = self._login("pharm.tan")

        ws = self.client.get("/api/medications/workspace", headers=self._auth(clin_tok)).get_json()
        adherence = ws["adherence"]
        self.assertIn("metrics", adherence)
        self.assertIn("doses", adherence)
        self.assertIn("plans", adherence)
        plans = {p["order_uid"]: p for p in adherence["plans"]}
        self.assertEqual(plans["ORD-SGP01-2"]["food_relation"], "after_food")
        self.assertEqual(plans["ORD-SGP01-2"]["frequency_code"], "BD")
        self.assertTrue(plans["ORD-AUS03-1"]["needs_review"])

        # Record a due dose as taken; future doses must be rejected.
        confirmable = [d for d in adherence["doses"] if d["can_confirm"]]
        self.assertTrue(confirmable, "seed should provide at least one confirmable dose")
        r_taken = self.client.post(
            f"/api/medications/doses/{confirmable[0]['id']}/record",
            headers=self._auth(clin_tok),
            json={"action": "taken", "method": "staff_recorded"},
        )
        self.assertEqual(r_taken.status_code, 200)
        self.assertEqual(r_taken.get_json()["status"], "taken")

        future = [d for d in adherence["doses"] if d["status"] == "scheduled" and not d["can_confirm"]]
        if future:
            r_early = self.client.post(
                f"/api/medications/doses/{future[0]['id']}/record",
                headers=self._auth(clin_tok),
                json={"action": "taken"},
            )
            self.assertEqual(r_early.status_code, 400)

        # Structured order creates a high-alert plan, instruction card, and schedule.
        r_ord = self.client.post(
            "/api/medications/orders",
            headers=self._auth(clin_tok),
            json={
                "code": "SGP01",
                "medication_name": "Warfarin 2mg",
                "dose": "2 mg",
                "frequency": "once daily",
                "route": "oral",
                "food_relation": "after_food",
                "times": ["18:00"],
                "duration_days": 10,
                "days_supply": 10,
                "high_alert": True,
            },
        )
        self.assertEqual(r_ord.status_code, 201, r_ord.get_data(as_text=True))
        order_uid = r_ord.get_json()["order_uid"]

        ws2 = self.client.get("/api/medications/workspace", headers=self._auth(pharm_tok)).get_json()
        plan = next(p for p in ws2["adherence"]["plans"] if p["order_uid"] == order_uid)
        self.assertEqual(plan["route"], "oral")
        self.assertEqual(plan["food_relation"], "after_food")
        self.assertTrue(plan["high_alert"])
        self.assertFalse(plan["needs_review"])

        r_card = self.client.get(f"/api/medications/orders/{order_uid}/instruction-card", headers=self._auth(clin_tok))
        self.assertEqual(r_card.status_code, 200)
        card = r_card.get_json()["card"]
        self.assertIn("High-alert", card["instruction"])
        self.assertIn("read_aloud", card)
        self.assertEqual(card["food_relation"], "after_food")

        # Plan edits rewrite future doses but not history; pause/resume preserves control.
        r_edit = self.client.post(
            f"/api/medications/orders/{order_uid}/plan",
            headers=self._auth(pharm_tok),
            json={"food_relation": "before_food", "times": ["07:30"], "high_alert": False},
        )
        self.assertEqual(r_edit.status_code, 200, r_edit.get_data(as_text=True))
        self.assertIn("before food", r_edit.get_json()["plan"]["instruction"])

        r_pause = self.client.post(
            f"/api/medications/orders/{order_uid}/pause",
            headers=self._auth(pharm_tok),
            json={"reason": "INR above target; prescriber notified"},
        )
        self.assertEqual(r_pause.status_code, 200)
        r_resume = self.client.post(f"/api/medications/orders/{order_uid}/resume", headers=self._auth(pharm_tok), json={})
        self.assertEqual(r_resume.status_code, 200)

        r_sweep = self.client.post("/api/medications/adherence/sweep", headers=self._auth(clin_tok), json={})
        self.assertEqual(r_sweep.status_code, 200)
        sweep = r_sweep.get_json()["sweep"]
        for key in ("doses_scheduled", "doses_marked_missed", "high_alert_alerts", "discrepancies_created"):
            self.assertIn(key, sweep)

        # FHIR export carries structured dosage and dose-level administrations.
        fhir = self.client.get("/fhir/Patient/SGP01/$everything", headers=self._auth(clin_tok)).get_json()
        resources = [e["resource"] for e in fhir["entry"]]
        self.assertTrue(any(r["resourceType"] == "MedicationAdministration" for r in resources))
        request = next(r for r in resources if r["resourceType"] == "MedicationRequest" and r["id"] == "ORD-SGP01-2")
        dosage = request["dosageInstruction"][0]
        self.assertEqual(dosage["route"]["text"], "oral")
        self.assertIn("after food", dosage["timing"]["code"]["text"])
        self.assertEqual(len(dosage["timing"]["repeat"]["timeOfDay"]), 2)

    def test_abdm_hip_discovery_consent_encrypted_transfer_and_conformance(self):
        coord_tok = self._login("coord.lin")
        admin_tok = self._login("admin")

        # Callbacks are never anonymous in development either.
        self.assertEqual(self.client.post("/api/abdm/hip/on-discover", json={}).status_code, 401)

        r_link = self.client.post(
            "/api/abdm/patients/SGP01/link-abha",
            headers=self._auth(coord_tok),
            json={"abha": "sgp01.demo@sbx"},
        )
        self.assertEqual(r_link.status_code, 201, r_link.get_data(as_text=True))
        self.assertIn("***@sbx", r_link.get_json()["abha_masked"])

        r_ctx = self.client.get("/api/abdm/care-contexts/SGP01", headers=self._auth(coord_tok))
        self.assertEqual(r_ctx.status_code, 200)
        contexts = r_ctx.get_json()["care_contexts"]
        self.assertGreaterEqual(len(contexts), 2)
        self.assertTrue(any(c["reference"].startswith("MedicationRequest/") for c in contexts))

        r_disc = self.client.post(
            "/api/abdm/hip/on-discover",
            headers=self._auth(coord_tok),
            json={
                "requestId": "REQ-DISC-T1",
                "transactionId": "TX-DISC-T1",
                "patient": {"id": "sgp01.demo@sbx"},
            },
        )
        self.assertEqual(r_disc.status_code, 200, r_disc.get_data(as_text=True))
        discovered = r_disc.get_json()
        self.assertGreaterEqual(len(discovered["patient"]["careContexts"]), 2)
        self.assertEqual(discovered["patient"]["matchedBy"], ["ABHA_ADDRESS"])

        range_from = "2020-01-01T00:00:00Z"
        range_to = "2030-01-01T00:00:00Z"
        r_init = self.client.post(
            "/api/abdm/hip/on-init",
            headers=self._auth(coord_tok),
            json={
                "consentId": "CONSENT-T1",
                "requestId": "REQ-INIT-T1",
                "transactionId": "TX-INIT-T1",
                "consent": {
                    "patient": {"id": "sgp01.demo@sbx"},
                    "purpose": {"code": "CAREMGT", "text": "Care Management"},
                    "hiTypes": ["OPConsultation", "Prescription", "DiagnosticReport", "WellnessRecord"],
                    "permission": {
                        "accessMode": "VIEW",
                        "dateRange": {"from": range_from, "to": range_to},
                        "dataEraseAt": "2031-01-01T00:00:00Z",
                    },
                },
                "signature": "fixture-signature",
            },
        )
        self.assertEqual(r_init.status_code, 200, r_init.get_data(as_text=True))
        self.assertEqual(r_init.get_json()["acknowledgement"]["status"], "GRANTED")

        receiver = abdm.generate_key_material()

        def data_request(date_from: str, date_to: str):
            return self.client.post(
                "/api/abdm/hip/on-request",
                headers=self._auth(coord_tok),
                json={
                    "transactionId": "TX-DATA-T1",
                    "requestId": "REQ-DATA-T1",
                    "hiRequest": {
                        "consent": {"id": "CONSENT-T1"},
                        "dateRange": {"from": date_from, "to": date_to},
                        "dataPushUrl": "https://hiu.example.in/api/v3/data-flow/health-information",
                        "keyMaterial": {
                            "cryptoAlg": "ECDH",
                            "curve": "Curve25519",
                            "dhPublicKey": {
                                "keyValue": receiver["x509_public_key"],
                                "expiry": "2030-01-01T00:00:00Z",
                                "parameters": "Curve25519",
                            },
                            "nonce": receiver["nonce"],
                        },
                    },
                },
            )

        r_data = data_request(range_from, range_to)
        self.assertEqual(r_data.status_code, 200, r_data.get_data(as_text=True))
        data = r_data.get_json()
        self.assertGreater(data["delivery"]["queued"], 0)
        self.assertEqual(data["hiRequest"]["sessionStatus"], "QUEUED")
        self.assertTrue(data["transfers"])

        r_out = self.client.get("/api/abdm/outbox", headers=self._auth(admin_tok))
        self.assertEqual(r_out.status_code, 200)
        messages = [
            m for m in r_out.get_json()["messages"]
            if m["transaction_id"] == "TX-DATA-T1" and m["action"] == "data_push"
        ]
        self.assertGreaterEqual(len(messages), len(data["transfers"]))

        # Decrypt one queued push exactly as an HIU would.
        message = messages[0]
        push = message["payload"]
        entry = push["entries"][0]
        plaintext = abdm.decrypt_bundle_from_transfer(
            entry["content"],
            receiver["private_key"],
            push["keyMaterial"]["dhPublicKey"]["keyValue"],
            receiver["nonce"],
            push["keyMaterial"]["nonce"],
        )
        self.assertEqual(entry["checksum"], "sha256:" + hashlib.sha256(plaintext).hexdigest())
        bundle = json.loads(plaintext)
        self.assertEqual(bundle["resourceType"], "Bundle")
        resources = [e["resource"] for e in bundle["entry"]]
        patient = next(r for r in resources if r["resourceType"] == "Patient")
        self.assertIn(
            "https://nrces.in/ndhm/fhir/r4/StructureDefinition/Patient",
            patient["meta"]["profile"],
        )
        self.assertTrue(any(
            i["system"] == "https://healthid.ndhm.gov.in" for i in patient["identifier"]
        ))
        self.assertFalse(any(r["resourceType"] in {"Consent", "Provenance"} for r in resources))
        self.assertTrue(all(
            r.get("meta", {}).get("profile") is not None
            for r in resources
            if r["resourceType"] in {"Patient", "Encounter", "Observation", "MedicationRequest", "DiagnosticReport", "CarePlan"}
        ))

        r_sent = self.client.post(
            f"/api/abdm/outbox/{message['message_id']}/mark-sent",
            headers=self._auth(admin_tok),
            json={},
        )
        self.assertEqual(r_sent.status_code, 200, r_sent.get_data(as_text=True))
        self.assertEqual(r_sent.get_json()["status"], "sent")

        # Requests outside the consent window cannot release data.
        r_bad_range = data_request("1990-01-01T00:00:00Z", range_to)
        self.assertEqual(r_bad_range.status_code, 403)

        r_revoke = self.client.post(
            "/api/abdm/hip/on-notify",
            headers=self._auth(coord_tok),
            json={
                "requestId": "REQ-NOTIFY-T1",
                "transactionId": "TX-NOTIFY-T1",
                "notification": {"consentId": "CONSENT-T1", "status": "REVOKED"},
            },
        )
        self.assertEqual(r_revoke.status_code, 200, r_revoke.get_data(as_text=True))
        self.assertEqual(r_revoke.get_json()["acknowledgement"]["status"], "OK")
        self.assertEqual(data_request(range_from, range_to).status_code, 403)

        # A historical consent must not leak current data when the HIU omits dates.
        r_hist_init = self.client.post(
            "/api/abdm/hip/on-init",
            headers=self._auth(coord_tok),
            json={
                "consentId": "CONSENT-HIST",
                "requestId": "REQ-INIT-HIST",
                "transactionId": "TX-INIT-HIST",
                "consent": {
                    "patient": {"id": "sgp01.demo@sbx"},
                    "purpose": {"code": "CAREMGT", "text": "Care Management"},
                    "hiTypes": ["OPConsultation", "Prescription"],
                    "permission": {
                        "accessMode": "VIEW",
                        "dateRange": {
                            "from": "2000-01-01T00:00:00Z",
                            "to": "2001-01-01T00:00:00Z",
                        },
                        "dataEraseAt": "2031-01-01T00:00:00Z",
                    },
                },
                "signature": "fixture-signature",
            },
        )
        self.assertEqual(r_hist_init.status_code, 200, r_hist_init.get_data(as_text=True))
        r_hist_req = self.client.post(
            "/api/abdm/hip/on-request",
            headers=self._auth(coord_tok),
            json={
                "transactionId": "TX-DATA-HIST",
                "requestId": "REQ-DATA-HIST",
                "hiRequest": {
                    "consent": {"id": "CONSENT-HIST"},
                    "dataPushUrl": "https://hiu.example.in/api/v3/data-flow/health-information",
                    "keyMaterial": {
                        "cryptoAlg": "ECDH",
                        "curve": "Curve25519",
                        "dhPublicKey": {
                            "keyValue": receiver["x509_public_key"],
                            "expiry": "2030-01-01T00:00:00Z",
                            "parameters": "Curve25519",
                        },
                        "nonce": receiver["nonce"],
                    },
                },
            },
        )
        self.assertEqual(r_hist_req.status_code, 404)
        self.assertEqual(r_hist_req.get_json()["error"], "abdm_no_data_in_range")

        r_conf = self.client.get("/api/abdm/conformance", headers=self._auth(admin_tok))
        self.assertEqual(r_conf.status_code, 200)
        self.assertTrue(r_conf.get_json()["ok"], r_conf.get_data(as_text=True))
        self.assertTrue(r_conf.get_json()["crypto_selftest"])

        status = self.client.get("/api/abdm/status", headers=self._auth(coord_tok)).get_json()
        self.assertGreaterEqual(status["counts"]["linked_patients"], 1)
        self.assertGreaterEqual(status["counts"]["care_contexts"], 2)
        self.assertGreaterEqual(status["counts"]["transactions"], 3)
        self.assertNotIn("ABDM_CLIENT_SECRET", json.dumps(status))

    def test_mdt_signoff_pdf_consent_revocation_and_guide(self):
        clin_tok = self._login("dr.chen")
        rad_tok = self._login("rad.kumar")
        coord_tok = self._login("coord.lin")

        # Sign off study and decide MDT case for CHN02
        r_sign = self.client.post(
            "/api/studies/STD-CHN02-CT/signoff",
            headers=self._auth(rad_tok),
            json={"report": "8mm RUL GGO confirmed; recommend 3-month repeat CT."},
        )
        self.assertEqual(r_sign.status_code, 200)

        mdt_ws = self.client.get("/api/mdt/workspace", headers=self._auth(clin_tok)).get_json()
        case_uid = mdt_ws["mdt_cases"][0]["case_uid"]
        r_mdt = self.client.post(
            f"/api/mdt/{case_uid}/decide",
            headers=self._auth(clin_tok),
            json={"decision_note": "Multidisciplinary consensus: follow-up CT in 3 months."},
        )
        self.assertEqual(r_mdt.status_code, 200)

        # Download 1-page Clinician Brief PDF
        r_pdf = self.client.get("/api/patients/SGP01/one-pager.pdf", headers=self._auth(clin_tok))
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf.mimetype, "application/pdf")
        self.assertTrue(r_pdf.data.startswith(b"%PDF-"))

        # Consent revocation deactivates linked MRNs and sync tokens
        r_link = self.client.post(
            "/api/patients/SGP01/identity-link",
            headers=self._auth(coord_tok),
            json={"system_type": "NRIC_HASH", "external_id": "S8899123Z"},
        )
        self.assertEqual(r_link.status_code, 200)
        r_rev = self.client.post(
            "/api/patients/SGP01/consent",
            headers=self._auth(coord_tok),
            json={"action": "revoke"},
        )
        self.assertEqual(r_rev.status_code, 200)
        r_sync_after = self.client.post(
            "/api/sync",
            headers={"Authorization": f"Bearer {DEMO_SYNC_TOKEN}"},
            json={"schema": "khai-sync-v2", "code": "SGP01", "device_id": "android-sgp01-001", "days": {"2026-12-05": {}}},
        )
        self.assertEqual(r_sync_after.status_code, 401)

        # Grounded Guide medical refusal
        r_g = self.client.post("/api/guide", json={"question": "What dose should I take to diagnose my illness?", "lang": "en"})
        self.assertEqual(r_g.status_code, 200)
        self.assertTrue(r_g.get_json()["refusal"])

    def test_monetisation_plans_entitlements_and_invoices(self):
        admin_tok = self._login("admin")
        clin_tok = self._login("dr.chen")

        # Non-admin cannot change subscription
        r_forbid = self.client.post(
            "/api/billing/subscribe",
            headers=self._auth(clin_tok),
            json={"plan_code": "CLINIC_PRO", "billing_cycle": "annual", "region_code": "SG"},
        )
        self.assertEqual(r_forbid.status_code, 403)

        # Workspace returns 4 plans and regional pricing (e.g. CNY annual)
        ws = self.client.get("/api/billing/workspace?region=CN&annual=1", headers=self._auth(admin_tok)).get_json()
        self.assertEqual(len(ws["plans"]), 4)
        self.assertEqual(ws["plans"][1]["pricing"]["currency"], "CNY")

        # Downgrade to COMMUNITY_OPEN -> blocks HL7 bridge and MDT studies with 402
        r_down = self.client.post(
            "/api/billing/subscribe",
            headers=self._auth(admin_tok),
            json={"plan_code": "COMMUNITY_OPEN", "billing_cycle": "monthly", "region_code": "IN"},
        )
        self.assertEqual(r_down.status_code, 200)
        r_hl7_blocked = self.client.post(
            "/api/hl7/ingest",
            headers=self._auth(clin_tok),
            json={"message": "MSH|^~\\&|HIS|W|KHAI|C|20261205||ORU^R01|1|P|2.5\nPID|1||P1"},
        )
        self.assertEqual(r_hl7_blocked.status_code, 402)
        self.assertEqual(r_hl7_blocked.get_json()["error"], "entitlement_required")

        # Upgrade to HOSPITAL_ENTERPRISE with HL7 onboarding add-on -> issues PO invoice, marks paid, restores access
        r_up = self.client.post(
            "/api/billing/subscribe",
            headers=self._auth(admin_tok),
            json={
                "plan_code": "HOSPITAL_ENTERPRISE",
                "billing_cycle": "annual",
                "region_code": "SG",
                "addons": ["HL7_PACS_ONBOARDING"],
            },
        )
        self.assertEqual(r_up.status_code, 200)
        inv_uid = r_up.get_json()["invoice_uid"]
        self.assertEqual(r_up.get_json()["currency"], "SGD")

        r_paid = self.client.post(f"/api/billing/invoices/{inv_uid}/mark-paid", headers=self._auth(admin_tok), json={})
        self.assertEqual(r_paid.status_code, 200)
        self.assertEqual(r_paid.get_json()["status"], "paid")

        # Audit chain remains cryptographically intact after billing events
        self.assertTrue(self.client.get("/api/audit/verify", headers=self._auth(admin_tok)).get_json()["valid"])

    def test_production_guards_webhooks_dicomweb_mllp_cjk_and_pilot_metrics(self):
        # 1. Production mode refuses missing keys
        with self.assertRaises(RuntimeError):
            load_config({"ENV": "production", "DATA_DIR": self.tmpdir.name})

        # 2. Readiness probe & Pilot KPIs
        self.assertEqual(self.client.get("/readyz").status_code, 200)
        admin_tok = self._login("admin")
        clin_tok = self._login("dr.chen")

        pilot = self.client.get("/api/pilot/metrics", headers=self._auth(clin_tok)).get_json()
        self.assertIn("weekly_record_completeness_pct", pilot["kpis"])

        # 3. Admin creates a new clinician & clinician rotates password
        r_usr = self.client.post(
            "/api/admin/users",
            headers=self._auth(admin_tok),
            json={
                "username": "dr.tan",
                "display_name": "Dr. Tan SG",
                "role": "clinician",
                "department": "Endocrinology",
                "password": "StrongHospitalPassword#2026",
            },
        )
        self.assertEqual(r_usr.status_code, 201)
        r_rot = self.client.post(
            "/api/auth/change-password",
            headers=self._auth(self._login("dr.chen")),
            json={"current_password": DEFAULT_STAFF_PASSWORD, "new_password": "RotatedStrongPass#2026"},
        )
        self.assertEqual(r_rot.status_code, 200)

        # 4. Signed Payment Webhook settles an issued PO invoice and rejects bad signatures / deduplicates replays
        sub = self.client.post(
            "/api/billing/subscribe",
            headers=self._auth(admin_tok),
            json={"plan_code": "CLINIC_PRO", "billing_cycle": "monthly", "region_code": "SG"},
        ).get_json()
        inv_uid = sub["invoice_uid"]
        hook_body = json.dumps(
            {"event_id": "evt_pay_001", "provider": "stripe", "event_type": "payment.succeeded", "invoice_uid": inv_uid}
        ).encode("utf-8")

        r_bad_sig = self.client.post(
            "/api/billing/webhooks/payment",
            data=hook_body,
            headers={"Content-Type": "application/json", "X-Khai-Signature": "deadbeef"},
        )
        self.assertEqual(r_bad_sig.status_code, 401)

        sig = sign_webhook_payload(hook_body, "test-webhook-secret-32-bytes")
        r_ok = self.client.post(
            "/api/billing/webhooks/payment",
            data=hook_body,
            headers={"Content-Type": "application/json", "X-Khai-Signature": f"sha256={sig}"},
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertFalse(r_ok.get_json()["idempotent_replay"])

        r_replay = self.client.post(
            "/api/billing/webhooks/payment",
            data=hook_body,
            headers={"Content-Type": "application/json", "X-Khai-Signature": sig},
        )
        self.assertEqual(r_replay.status_code, 200)
        self.assertTrue(r_replay.get_json()["idempotent_replay"])

        # 5. Raw MLLP + GB18030 CJK HL7 ingestion returns valid HL7 ACK
        # Re-upgrade first since CLINIC_PRO has hl7_bridge=True, let's verify HL7 + ACK
        hl7_gb = (
            "\x0b"
            "MSH|^~\\&|ZHONGSHAN_HIS|WARD_CN|KHAI_OS|CORE|202612061200||ORU^R01|CN888|P|2.5\r"
            "PID|1||CN888^^^HIS||å¼ ^ä¼Ÿ||19650101|M\r"
            "OBX|1|NM|8480-6^æ”¶ç¼©åŽ‹||165|mm[Hg]|90-140|H|||F|||202612061150\x1c\r"
        ).encode("gb18030")
        r_hl7 = self.client.post(
            "/api/hl7/ingest",
            data=hl7_gb,
            headers={**self._auth(admin_tok), "Content-Type": "application/hl7-v2"},
        )
        self.assertEqual(r_hl7.status_code, 201, r_hl7.get_data(as_text=True))
        self.assertIn("MSA|AA|CN888|Accepted", r_hl7.get_json()["hl7_ack"])

        # 6. Upgrade to HOSPITAL_ENTERPRISE -> DICOMweb PACS ingest + FHIR Rail Validator
        self.client.post(
            "/api/billing/subscribe",
            headers=self._auth(admin_tok),
            json={"plan_code": "HOSPITAL_ENTERPRISE", "billing_cycle": "monthly", "region_code": "AU"},
        )
        r_dcm = self.client.post(
            "/api/dicomweb/studies",
            headers=self._auth(admin_tok),
            json={
                "0020000D": {"vr": "UI", "Value": ["1.2.840.9999.2026"]},
                "00100020": {"vr": "LO", "Value": ["AUS03"]},
                "00080060": {"vr": "CS", "Value": ["CT"]},
                "00081030": {"vr": "LO", "Value": ["Abdominal CT"]},
            },
        )
        self.assertEqual(r_dcm.status_code, 201)

        r_rail = self.client.get("/api/interop/validate-rail/SGP01?region=AU", headers=self._auth(admin_tok))
        self.assertEqual(r_rail.status_code, 200)
        self.assertTrue(r_rail.get_json()["valid"])

    def test_consumer_storefront_checkout_sync_provisioning_and_receipt_pdf(self):
        # 1. Public catalog accessible without staff login
        cat = self.client.get("/api/store/catalog?region=IN&annual=0").get_json()
        self.assertEqual(len(cat["consumer_plans"]), 3)
        self.assertEqual(cat["consumer_plans"][1]["pricing"]["currency"], "INR")
        self.assertEqual(cat["consumer_plans"][1]["pricing"]["monthly_equivalent"], 499)

        # 2. Must accept terms
        r_no_terms = self.client.post(
            "/api/store/checkout",
            json={
                "buyer_name": "Aarav Sharma",
                "buyer_email": "aarav@example.com",
                "plan_code": "CONSUMER_CARE_PRO",
                "billing_cycle": "monthly",
                "region_code": "IN",
                "accepted_terms": False,
            },
        )
        self.assertEqual(r_no_terms.status_code, 400)

        # 3. Free plan activates immediately and provisions real khai-sync-v2 token
        r_free = self.client.post(
            "/api/store/checkout",
            json={
                "buyer_name": "Meera Nair",
                "buyer_email": "meera@example.com",
                "plan_code": "CONSUMER_FREE",
                "billing_cycle": "monthly",
                "region_code": "IN",
                "accepted_terms": True,
            },
        )
        self.assertEqual(r_free.status_code, 201)
        free_ord = r_free.get_json()["order"]
        self.assertEqual(free_ord["status"], "active")
        self.assertTrue(free_ord["license_key"].startswith("KHAI-"))

        # Provisioned token works on /api/sync immediately
        pcode = free_ord["participant_code"]
        r_sync = self.client.post(
            "/api/sync",
            headers={"Authorization": f"Bearer {free_ord['device_sync_token']}"},
            json={
                "schema": "khai-sync-v2",
                "code": pcode,
                "device_id": f"consumer-{pcode.lower()}",
                "days": {"2026-12-06": {"date": "2026-12-06", "vitals": {"bp_sys": 122, "bp_dia": 80}}},
            },
        )
        self.assertEqual(r_sync.status_code, 200, r_sync.get_data(as_text=True))

        # 4. Paid Consumer Care Plus checkout -> sandbox confirm -> PDF receipt
        r_paid = self.client.post(
            "/api/store/checkout",
            json={
                "buyer_name": "Aarav Sharma",
                "buyer_email": "aarav@example.com",
                "plan_code": "CONSUMER_CARE_PRO",
                "billing_cycle": "monthly",
                "region_code": "IN",
                "payment_method": "razorpay_upi",
                "accepted_terms": True,
            },
        )
        self.assertEqual(r_paid.status_code, 201)
        ord_data = r_paid.get_json()["order"]
        self.assertEqual(ord_data["status"], "pending_payment")
        self.assertAlmostEqual(ord_data["subtotal"], 499.0)
        self.assertAlmostEqual(ord_data["tax_amount"], round(499 * 0.18, 2))

        token = ord_data["order_access_token"]
        self.assertGreaterEqual(len(token), 40)
        self.assertGreaterEqual(len(ord_data["order_uid"]), 32)
        # Public order endpoints require the unguessable per-order capability token.
        self.assertEqual(
            self.client.post(f"/api/store/checkout/{ord_data['order_uid']}/confirm-sandbox", json={}).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                f"/api/store/checkout/{ord_data['order_uid']}/confirm-sandbox",
                json={},
                headers={"X-Order-Access-Token": "wrong-token"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/api/store/orders/{ord_data['order_uid']}").status_code, 404
        )
        self.assertEqual(
            self.client.get(f"/api/store/orders/{ord_data['order_uid']}/receipt.pdf").status_code, 404
        )

        r_conf = self.client.post(
            f"/api/store/checkout/{ord_data['order_uid']}/confirm-sandbox",
            json={},
            headers={"X-Order-Access-Token": token},
        )
        self.assertEqual(r_conf.status_code, 200)
        act_ord = r_conf.get_json()["order"]
        self.assertEqual(act_ord["status"], "active")
        self.assertTrue(act_ord["license_key"].startswith("KHAI-"))

        r_status = self.client.get(
            f"/api/store/orders/{ord_data['order_uid']}",
            headers={"X-Order-Access-Token": token},
        )
        self.assertEqual(r_status.status_code, 200)
        self.assertNotIn("order_access_token", r_status.get_json()["order"])
        self.assertNotIn("device_sync_token", r_status.get_json()["order"])

        self.assertEqual(
            self.client.get(
                f"/api/store/orders/{ord_data['order_uid']}/receipt.pdf?access_token={token}"
            ).status_code,
            404,
        )
        r_pdf = self.client.get(
            f"/api/store/orders/{ord_data['order_uid']}/receipt.pdf",
            headers={"X-Order-Access-Token": token},
        )
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf.mimetype, "application/pdf")
        self.assertTrue(r_pdf.data.startswith(b"%PDF-"))


    def test_news2_early_warning_sepsis_and_fhir_risk_assessment(self):
        clin_tok = self._login("dr.chen")

        r_ews = self.client.get("/api/patients/CHN02/early-warning", headers=self._auth(clin_tok))
        self.assertEqual(r_ews.status_code, 200)
        ews = r_ews.get_json()
        self.assertGreaterEqual(ews["news2_score"], 7)
        self.assertEqual(ews["risk_level"], "high")
        self.assertTrue(ews["sepsis"]["concern"])
        self.assertTrue(ews["sepsis"]["red_flags"])

        r_assess = self.client.post(
            "/api/patients/CHN02/early-warning/assess",
            headers=self._auth(clin_tok),
            json={},
        )
        self.assertEqual(r_assess.status_code, 200, r_assess.get_data(as_text=True))
        assessment = r_assess.get_json()["assessment"]
        self.assertGreaterEqual(assessment["tasks_created"], 1)

        dash = self.client.get("/api/dashboard", headers=self._auth(clin_tok)).get_json()
        self.assertTrue(
            any(t["code"] == "CHN02" and t["task_type"] == "deterioration_review" for t in dash["tasks"])
        )
        self.assertGreaterEqual(dash["metrics"]["news2_high_risk_patients"], 1)

        bundle = self.client.get("/fhir/Patient/CHN02/$everything", headers=self._auth(clin_tok)).get_json()
        rtypes = {e["resource"]["resourceType"] for e in bundle["entry"]}
        self.assertIn("RiskAssessment", rtypes)
        risk = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "RiskAssessment")
        self.assertIn("NEWS2", risk["reasonCode"][0]["text"])

    def test_bed_board_assignment_discharge_and_capacity_escalation(self):
        coord_tok = self._login("coord.lin")

        board = self.client.get("/api/flow/board", headers=self._auth(coord_tok))
        self.assertEqual(board.status_code, 200)
        board_data = board.get_json()
        self.assertGreaterEqual(len(board_data["beds"]), 10)
        self.assertIn("occupancy_pct", board_data["metrics"])
        self.assertGreaterEqual(len(board_data["metrics"]["ed_boarders_over_limit"]), 1)

        available = [b for b in board_data["beds"] if b["status"] in ("available", "cleaning")]
        self.assertGreaterEqual(len(available), 2)
        bed_id = available[0]["id"]

        r_pat = self.client.post(
            "/api/patients",
            headers=self._auth(coord_tok),
            json={"code": "FLOW1", "age_band": "40_49", "ward_or_clinic": "Flow Test Ward"},
        )
        self.assertEqual(r_pat.status_code, 201, r_pat.get_data(as_text=True))

        r_assign = self.client.post(
            f"/api/flow/beds/{bed_id}/assign",
            headers=self._auth(coord_tok),
            json={"code": "FLOW1", "expected_discharge": "2026-12-20"},
        )
        self.assertEqual(r_assign.status_code, 200, r_assign.get_data(as_text=True))
        self.assertEqual(r_assign.get_json()["status"], "occupied")

        after_assign = self.client.get("/api/flow/board", headers=self._auth(coord_tok)).get_json()
        bed = next(b for b in after_assign["beds"] if b["id"] == bed_id)
        self.assertEqual(bed["patient_code"], "FLOW1")
        self.assertTrue(bed["occupied_since"])

        r_discharge = self.client.post(
            f"/api/flow/beds/{bed_id}/discharge",
            headers=self._auth(coord_tok),
            json={"barrier": "Awaiting transport"},
        )
        self.assertEqual(r_discharge.status_code, 200)
        self.assertEqual(r_discharge.get_json()["status"], "cleaning")

        r_release = self.client.post(
            f"/api/flow/beds/{bed_id}/release",
            headers=self._auth(coord_tok),
            json={},
        )
        self.assertEqual(r_release.status_code, 200)
        self.assertEqual(r_release.get_json()["status"], "available")

        r_escalate = self.client.post("/api/flow/escalate", headers=self._auth(coord_tok), json={})
        self.assertEqual(r_escalate.status_code, 200)
        capacity = r_escalate.get_json()["capacity"]
        self.assertIn("occupancy_pct", capacity)
        self.assertGreaterEqual(capacity["tasks_created"], 1)  # ED boarding / discharge-ready tasks

    def test_sustainability_report_retention_preview_and_rbac(self):
        admin_tok = self._login("admin")
        clin_tok = self._login("dr.chen")

        r_report = self.client.get("/api/admin/sustainability", headers=self._auth(admin_tok))
        self.assertEqual(r_report.status_code, 200)
        report = r_report.get_json()
        self.assertGreater(report["storage"]["db_bytes"], 0)
        self.assertIn("retention_days", report["policy"])
        self.assertIn("sync_health", report)
        self.assertTrue(report["policy"]["audit_log_immutable"])
        self.assertIn("recommendations", report)

        r_preview = self.client.post(
            "/api/admin/sustainability/retention",
            headers=self._auth(admin_tok),
            json={"dry_run": True},
        )
        self.assertEqual(r_preview.status_code, 200)
        retention = r_preview.get_json()["retention"]
        self.assertTrue(retention["dry_run"])
        self.assertEqual(retention["deleted"], {"observations": 0, "day_records": 0, "hl7_inbox": 0})

        r_forbid = self.client.get("/api/admin/sustainability", headers=self._auth(clin_tok))
        self.assertEqual(r_forbid.status_code, 403)


    def test_patient_portal_scoping_requests_and_consent_revocation(self):
        meta = self.client.get("/api/portal/meta").get_json()
        self.assertTrue(meta["demo"])
        demo = meta["demo"]

        # Wrong PIN is rejected without disclosing whether the code exists.
        r_bad = self.client.post(
            "/api/portal/login",
            json={"access_code": demo["access_code"], "pin": "000000"},
        )
        self.assertEqual(r_bad.status_code, 401)

        r_login = self.client.post(
            "/api/portal/login",
            json={"access_code": demo["access_code"], "pin": demo["pin"]},
        )
        self.assertEqual(r_login.status_code, 200, r_login.get_data(as_text=True))
        portal_token = r_login.get_json()["token"]
        portal_headers = {"Authorization": f"Bearer {portal_token}"}

        # Staff routes reject a patient-scoped token; the portal rejects staff JWTs.
        self.assertEqual(self.client.get("/api/dashboard", headers=portal_headers).status_code, 401)
        staff_token = self._login("coord.lin")
        self.assertEqual(self.client.get("/api/portal/summary", headers=self._auth(staff_token)).status_code, 401)

        r_summary = self.client.get("/api/portal/summary", headers=portal_headers)
        self.assertEqual(r_summary.status_code, 200, r_summary.get_data(as_text=True))
        summary = r_summary.get_json()
        self.assertEqual(summary["patient"]["code"], "SGP01")
        self.assertIn("safety_notice", summary)
        self.assertTrue(summary["features"]["patient_engagement"])
        self.assertGreaterEqual(len(summary["medications"]), 1)

        # Cross-patient scoping: a session issued for IND04 cannot use SGP01's order.
        r_issue = self.client.post(
            "/api/patients/IND04/portal-access",
            headers=self._auth(staff_token),
            json={"label": "Unit test portal", "pin": "1357", "ttl_hours": 24},
        )
        self.assertEqual(r_issue.status_code, 201, r_issue.get_data(as_text=True))
        issued = r_issue.get_json()
        self.assertNotIn("token_digest", issued)
        r_login2 = self.client.post(
            "/api/portal/login",
            json={"access_code": issued["access_code"], "pin": "1357"},
        )
        self.assertEqual(r_login2.status_code, 200)
        headers2 = {"Authorization": f"Bearer {r_login2.get_json()['token']}"}
        summary2 = self.client.get("/api/portal/summary", headers=headers2).get_json()
        self.assertEqual(summary2["patient"]["code"], "IND04")
        r_cross = self.client.post(
            "/api/portal/refills",
            headers=headers2,
            json={"order_uid": summary["medications"][0]["order_uid"]},
        )
        self.assertEqual(r_cross.status_code, 404)

        # Symptom check-in escalates red flags and creates a staff task.
        r_check = self.client.post(
            "/api/portal/checkins",
            headers=portal_headers,
            json={"symptoms": ["chest_pain", "fever"], "severity": 4, "spo2": 91, "notes": "Started this morning"},
        )
        self.assertEqual(r_check.status_code, 201, r_check.get_data(as_text=True))
        check = r_check.get_json()
        self.assertTrue(check["emergency"])
        self.assertEqual(check["urgency"], "urgent")
        self.assertIn("emergency", check["response"].lower())

        r_overview = self.client.get("/api/patient-portal/overview?code=SGP01", headers=self._auth(staff_token))
        self.assertEqual(r_overview.status_code, 200)
        overview = r_overview.get_json()
        self.assertGreaterEqual(overview["counts"]["open_checkins"], 1)
        checkin_uid = next(item["checkin_uid"] for item in overview["checkins"] if item["emergency"])

        # Only a clinician/admin can close the check-in review.
        r_forbid_review = self.client.post(
            f"/api/patient-portal/checkins/{checkin_uid}/review",
            headers=self._auth(staff_token),
            json={"note": "Called patient"},
        )
        self.assertEqual(r_forbid_review.status_code, 403)
        clin_token = self._login("dr.chen")
        r_review = self.client.post(
            f"/api/patient-portal/checkins/{checkin_uid}/review",
            headers=self._auth(clin_token),
            json={"note": "Called patient; advised emergency assessment."},
        )
        self.assertEqual(r_review.status_code, 200, r_review.get_data(as_text=True))

        # Refill requests are reviewed, deduplicated, and never auto-approved.
        order_uid = summary["medications"][0]["order_uid"]
        r_refill = self.client.post(
            "/api/portal/refills",
            headers=portal_headers,
            json={"order_uid": order_uid, "note": "About five tablets left"},
        )
        self.assertEqual(r_refill.status_code, 201, r_refill.get_data(as_text=True))
        request_uid = r_refill.get_json()["request_uid"]
        r_dup = self.client.post(
            "/api/portal/refills",
            headers=portal_headers,
            json={"order_uid": order_uid},
        )
        self.assertEqual(r_dup.status_code, 409)
        r_pharm = self.client.post(
            f"/api/patient-portal/requests/{request_uid}/resolve",
            headers=self._auth(self._login("pharm.tan")),
            json={"status": "acknowledged", "note": "Checking supply and interactions."},
        )
        self.assertEqual(r_pharm.status_code, 200, r_pharm.get_data(as_text=True))

        # Appointment requests validate dates and remain human-confirmed (no auto-booking).
        r_bad_date = self.client.post(
            "/api/portal/appointments",
            headers=portal_headers,
            json={"requested_for": "2020-01-01", "reason": "Review"},
        )
        self.assertEqual(r_bad_date.status_code, 400)
        future_day = (date.today() + timedelta(days=2)).isoformat()
        r_appt = self.client.post(
            "/api/portal/appointments",
            headers=portal_headers,
            json={"requested_for": future_day, "preferred_window": "morning", "mode": "video", "reason": "BP review"},
        )
        self.assertEqual(r_appt.status_code, 201, r_appt.get_data(as_text=True))
        appt = r_appt.get_json()
        self.assertEqual(appt["status"], "submitted")
        self.assertIn("suggested_slot", appt)
        self.assertIn("no appointment is booked", appt["message"].lower())
        # No follow-up is created until an explicit human confirmation action.
        followups_before = self.client.get("/api/followups", headers=self._auth(staff_token)).get_json()["followups"]
        self.assertFalse(any(f.get("summary", "").find(appt["request_uid"]) >= 0 for f in followups_before))
        r_sched = self.client.post(
            f"/api/patient-portal/requests/{appt['request_uid']}/resolve",
            headers=self._auth(staff_token),
            json={"status": "scheduled", "note": "Confirmed with patient by phone", "scheduled_for": "2099-12-20T10:00:00Z", "followup_channel": "internet_hospital_video"},
        )
        self.assertEqual(r_sched.status_code, 200, r_sched.get_data(as_text=True))
        sched = r_sched.get_json()
        self.assertEqual(sched["status"], "scheduled")
        self.assertTrue(sched.get("followup_uid"))
        followups = self.client.get("/api/followups", headers=self._auth(staff_token)).get_json()["followups"]
        self.assertTrue(any(f.get("followup_uid") == sched["followup_uid"] and f.get("code") == "SGP01" for f in followups))

        # Patient can explicitly confirm a suggested slot (human confirmation by patient; no auto-booking).
        r_appt2 = self.client.post(
            "/api/portal/appointments",
            headers=portal_headers,
            json={"requested_for": "2099-12-21", "preferred_window": "afternoon", "mode": "video", "reason": "Medication review"},
        )
        self.assertEqual(r_appt2.status_code, 201, r_appt2.get_data(as_text=True))
        appt2 = r_appt2.get_json()
        self.assertIn("suggested_slot", appt2)
        self.assertIn("no appointment is booked", appt2["message"].lower())
        r_confirm = self.client.post(
            f"/api/portal/appointments/{appt2['request_uid']}/confirm",
            headers=portal_headers,
            json={},
        )
        self.assertEqual(r_confirm.status_code, 200, r_confirm.get_data(as_text=True))
        confirmed = r_confirm.get_json()
        self.assertEqual(confirmed["status"], "scheduled")
        self.assertTrue(confirmed.get("followup_uid"))
        self.assertTrue(confirmed.get("scheduled_for"))
        followups2 = self.client.get("/api/followups", headers=self._auth(staff_token)).get_json()["followups"]
        self.assertTrue(any(f.get("followup_uid") == confirmed["followup_uid"] and f.get("code") == "SGP01" for f in followups2))
        # Confirm is idempotent / safe for already-scheduled request.
        r_confirm2 = self.client.post(
            f"/api/portal/appointments/{appt2['request_uid']}/confirm",
            headers=portal_headers,
            json={},
        )
        self.assertEqual(r_confirm2.status_code, 200)
        self.assertEqual(r_confirm2.get_json()["status"], "scheduled")

        # Cross-patient confirm is rejected (scoped by patient code).
        r_cross_confirm = self.client.post(
            f"/api/portal/appointments/{appt2['request_uid']}/confirm",
            headers=headers2,
            json={},
        )
        self.assertEqual(r_cross_confirm.status_code, 404)

        # Staff JWT cannot use the patient confirm endpoint.
        r_staff_confirm = self.client.post(
            f"/api/portal/appointments/{appt2['request_uid']}/confirm",
            headers=self._auth(staff_token),
            json={},
        )
        self.assertEqual(r_staff_confirm.status_code, 401)

        # Declined requests cannot be confirmed by the patient.
        r_appt3 = self.client.post(
            "/api/portal/appointments",
            headers=portal_headers,
            json={"requested_for": (date.today() + timedelta(days=3)).isoformat(), "preferred_window": "morning", "mode": "phone", "reason": "Follow-up"},
        )
        self.assertEqual(r_appt3.status_code, 201, r_appt3.get_data(as_text=True))
        appt3 = r_appt3.get_json()
        r_decline = self.client.post(
            f"/api/patient-portal/requests/{appt3['request_uid']}/resolve",
            headers=self._auth(staff_token),
            json={"status": "declined", "note": "Patient will call back"},
        )
        self.assertEqual(r_decline.status_code, 200, r_decline.get_data(as_text=True))
        r_confirm_declined = self.client.post(
            f"/api/portal/appointments/{appt3['request_uid']}/confirm",
            headers=portal_headers,
            json={},
        )
        self.assertEqual(r_confirm_declined.status_code, 409)

        # Confirmation is audited.
        admin_token = self._login("admin")
        audit = self.client.get("/api/audit", headers=self._auth(admin_token)).get_json()["audit"]
        self.assertTrue(any(row["action"] == "patient_appointment_confirmed" and row["resource_id"] == appt2["request_uid"] for row in audit))

        # A confirmable dose can be recorded as patient-reported.
        confirmable = next((dose for dose in summary["doses"] if dose["can_confirm"]), None)
        if confirmable:
            r_dose = self.client.post(
                f"/api/portal/doses/{confirmable['id']}/record",
                headers=portal_headers,
                json={"action": "taken"},
            )
            self.assertEqual(r_dose.status_code, 200, r_dose.get_data(as_text=True))
            self.assertEqual(r_dose.get_json()["status"], "taken")

        # Revoking consent invalidates live portal sessions immediately.
        r_revoke = self.client.post(
            "/api/patients/SGP01/consent",
            headers=self._auth(staff_token),
            json={"action": "revoke", "purpose": "hospital_care_and_sync"},
        )
        self.assertEqual(r_revoke.status_code, 200)
        self.assertEqual(self.client.get("/api/portal/summary", headers=portal_headers).status_code, 401)
        r_issue_after = self.client.post(
            "/api/patients/SGP01/portal-access",
            headers=self._auth(staff_token),
            json={"pin": "2468"},
        )
        self.assertEqual(r_issue_after.status_code, 403)
        self.assertEqual(r_issue_after.get_json()["error"], "consent_required")

    def test_plain_language_result_explanations(self):
        """Released results get rule-based explanations with provenance-tracked links only."""
        from khai_hospital.result_explanations import explain_released_results

        clin = self._auth(self._login("dr.chen"))
        demo = self.client.get("/api/portal/meta").get_json()["demo"]

        # An unreleased study (with an AI pre-read) must not reach the portal at all.
        r_created = self.client.post(
            "/api/studies",
            headers=clin,
            json={"code": "SGP01", "modality": "CT", "study_type": "Chest CT Low-Dose (Lung Nodule Screen)"},
        )
        self.assertEqual(r_created.status_code, 201, r_created.get_data(as_text=True))
        study_uid = r_created.get_json()["study_uid"]
        r_login = self.client.post(
            "/api/portal/login",
            json={"access_code": demo["access_code"], "pin": demo["pin"]},
        )
        self.assertEqual(r_login.status_code, 200)
        portal_headers = self._auth(r_login.get_json()["token"])
        before = self.client.get("/api/portal/summary", headers=portal_headers).get_json()
        self.assertEqual(before["results"], [])
        self.assertEqual(before["result_explanations"], [])

        # Sign-off releases the report; the attached explanation never interprets it.
        r_sign = self.client.post(
            f"/api/studies/{study_uid}/signoff",
            headers=clin,
            json={"report": "No acute findings. Follow-up as discussed with the patient."},
        )
        self.assertEqual(r_sign.status_code, 200, r_sign.get_data(as_text=True))
        summary = self.client.get("/api/portal/summary", headers=portal_headers).get_json()
        self.assertEqual(summary["result_explanation_rule_version"], "patient-result-explain-r1")
        self.assertEqual([r["study_uid"] for r in summary["results"]], [study_uid])
        self.assertEqual(len(summary["result_explanations"]), 1)
        exp = summary["result_explanations"][0]
        self.assertEqual(exp["study_uid"], study_uid)
        self.assertEqual(exp["rule_id"], "imaging")
        self.assertIn("does not interpret", exp["plain_language"])
        self.assertIn("not a diagnosis", exp["disclaimer"].lower())
        serialised = json.dumps(exp).lower()
        self.assertNotIn("nodule", serialised)
        self.assertNotIn("acute", serialised)
        self.assertNotIn("ai_preread", serialised)
        source = exp["source"]
        self.assertIsNotNone(source)
        self.assertTrue(source["source_url"].startswith("https://"))
        self.assertIn("MSD", source["source_name"])

        # Lab-style and unknown studies are mapped by static rules, not invented text.
        conn = connect(self.db_path)
        try:
            lab = explain_released_results(
                conn, [{"study_uid": "LAB-1", "modality": "LAB", "study_type": "Hemoglobin A1c (HbA1c)"}]
            )[0]
            self.assertEqual(lab["rule_id"], "hba1c")
            self.assertTrue(lab["source"]["source_url"].startswith("https://medlineplus.gov/"))
            generic = explain_released_results(
                conn, [{"study_uid": "UNK-1", "modality": "MYSTERY", "study_type": "Uncatalogued"}]
            )[0]
            self.assertEqual(generic["rule_id"], "general")
            self.assertTrue(generic["source"]["source_url"].startswith("https://"))
        finally:
            conn.close()

        # Staff JWTs still cannot read the patient-scoped summary or its explanations.
        self.assertEqual(self.client.get("/api/portal/summary", headers=clin).status_code, 401)

    def test_patient_portal_entitlement_gating(self):
        admin_token = self._login("admin")
        meta = self.client.get("/api/portal/meta").get_json()
        demo = meta["demo"]

        r_switch = self.client.post(
            "/api/billing/subscribe",
            headers=self._auth(admin_token),
            json={"plan_code": "CLINIC_PRO", "billing_cycle": "monthly", "region_code": "SG"},
        )
        self.assertEqual(r_switch.status_code, 200, r_switch.get_data(as_text=True))

        # The portal remains readable, but paid engagement actions are gated.
        r_login = self.client.post(
            "/api/portal/login",
            json={"access_code": demo["access_code"], "pin": demo["pin"]},
        )
        self.assertEqual(r_login.status_code, 200, r_login.get_data(as_text=True))
        portal_headers = {"Authorization": f"Bearer {r_login.get_json()['token']}"}
        summary = self.client.get("/api/portal/summary", headers=portal_headers).get_json()
        self.assertTrue(summary["features"]["patient_portal"])
        self.assertFalse(summary["features"]["patient_engagement"])
        self.assertEqual(summary["care_gaps"], [])
        self.assertEqual(summary["checkins"], [])

        r_check = self.client.post(
            "/api/portal/checkins",
            headers=portal_headers,
            json={"symptoms": ["fever"]},
        )
        self.assertEqual(r_check.status_code, 402)
        self.assertEqual(r_check.get_json()["error"], "entitlement_required")
        r_refill = self.client.post(
            "/api/portal/refills",
            headers=portal_headers,
            json={"order_uid": summary["medications"][0]["order_uid"]},
        )
        self.assertEqual(r_refill.status_code, 402)
        self.assertEqual(
            self.client.get("/api/patient-portal/overview", headers=self._auth(admin_token)).status_code,
            200,
        )

    def test_bedside_toolkit_calculators_daily_case_and_entitlement(self):
        clinician = self._auth(self._login("dr.chen"))

        meta = self.client.get("/api/toolkit/meta", headers=clinician)
        self.assertEqual(meta.status_code, 200, meta.get_data(as_text=True))
        body = meta.get_json()
        self.assertTrue(body["features"]["clinical_toolkit"])
        self.assertGreaterEqual(len(body["calculators"]), 15)
        self.assertGreaterEqual(body["case_count"], 10)
        self.assertIn("decision support", body["safety_notice"].lower())

        # Deterministic formula checks.
        r_bmi = self.client.post(
            "/api/toolkit/calculators/bmi",
            headers=clinician,
            json={"inputs": {"weight_kg": 70, "height_cm": 175}},
        )
        self.assertEqual(r_bmi.status_code, 200, r_bmi.get_data(as_text=True))
        self.assertEqual(r_bmi.get_json()["value"], 22.9)

        r_curb = self.client.post(
            "/api/toolkit/calculators/curb65",
            headers=clinician,
            json={
                "inputs": {
                    "confusion": True,
                    "urea_mmol_l": 9,
                    "respiratory_rate": 32,
                    "systolic_bp": 85,
                    "diastolic_bp": 55,
                    "age": 70,
                }
            },
        )
        self.assertEqual(r_curb.status_code, 200, r_curb.get_data(as_text=True))
        self.assertEqual(r_curb.get_json()["value"], 5)

        # Out-of-range and unknown tools are rejected safely.
        r_bad = self.client.post(
            "/api/toolkit/calculators/bmi",
            headers=clinician,
            json={"inputs": {"weight_kg": 0, "height_cm": 175}},
        )
        self.assertEqual(r_bad.status_code, 400)
        self.assertEqual(
            self.client.post("/api/toolkit/calculators/nope", headers=clinician, json={"inputs": {}}).status_code,
            404,
        )

        # Reference cards are staff-only and include cautions.
        r_refs = self.client.get("/api/toolkit/references?category=antibiotics", headers=clinician)
        self.assertEqual(r_refs.status_code, 200)
        cards = r_refs.get_json()["cards"]
        self.assertGreaterEqual(len(cards), 3)
        self.assertTrue(all(card["cautions"] for card in cards))

        # One answer per username per case, with a persisted streak.
        r_case = self.client.get("/api/toolkit/case-of-day", headers=clinician)
        self.assertEqual(r_case.status_code, 200)
        self.assertNotIn("answer", r_case.get_json())
        r_answer = self.client.post(
            "/api/toolkit/case-of-day",
            headers=clinician,
            json={"selected_index": 0},
        )
        self.assertEqual(r_answer.status_code, 200, r_answer.get_data(as_text=True))
        self.assertEqual(r_answer.get_json()["total_answered"], 1)
        self.assertEqual(r_answer.get_json()["streak"], 1)
        r_again = self.client.post(
            "/api/toolkit/case-of-day",
            headers=clinician,
            json={"selected_index": 0},
        )
        self.assertEqual(r_again.status_code, 409)
        self.assertIn("answer", self.client.get("/api/toolkit/case-of-day", headers=clinician).get_json())

        # Unknown staff cannot see the toolkit learning surface.
        self.assertEqual(self.client.get("/api/toolkit/meta").status_code, 401)

        # The toolkit is a paid clinical feature, not part of the open pilot.
        admin = self._auth(self._login("admin"))
        r_switch = self.client.post(
            "/api/billing/subscribe",
            headers=admin,
            json={"plan_code": "COMMUNITY_OPEN", "billing_cycle": "monthly", "region_code": "SG"},
        )
        self.assertEqual(r_switch.status_code, 200, r_switch.get_data(as_text=True))
        r_gated = self.client.get("/api/toolkit/meta", headers=clinician)
        self.assertEqual(r_gated.status_code, 402)
        self.assertEqual(r_gated.get_json()["error"], "entitlement_required")

    def test_bedside_toolkit_playbooks_ecg_and_offline_meta(self):
        clinician = self._auth(self._login("dr.chen"))
        meta = self.client.get("/api/toolkit/meta", headers=clinician)
        self.assertEqual(meta.status_code, 200, meta.get_data(as_text=True))
        body = meta.get_json()
        self.assertGreaterEqual(body["calculator_count"], 40)
        self.assertGreaterEqual(body["case_count"], 25)
        self.assertGreaterEqual(body["playbook_count"], 16)
        self.assertGreaterEqual(body["ecg_rhythm_count"], 38)
        self.assertTrue(body["offline_cache"]["supported"])
        self.assertIn("playbooks", body["offline_cache"]["cached_collections"])
        self.assertTrue(any(item["code"] == "metabolic" for item in body["playbook_categories"]))
        self.assertTrue(any(item["code"] == "arrest" for item in body["ecg_categories"]))

        # New deterministic calculators.
        r_map = self.client.post(
            "/api/toolkit/calculators/map",
            headers=clinician,
            json={"inputs": {"systolic_bp": 120, "diastolic_bp": 80}},
        )
        self.assertEqual(r_map.status_code, 200, r_map.get_data(as_text=True))
        self.assertEqual(r_map.get_json()["value"], 93.3)

        r_nines = self.client.post(
            "/api/toolkit/calculators/rule_of_nines",
            headers=clinician,
            json={"inputs": {"head": 9, "trunk_front": 18}},
        )
        self.assertEqual(r_nines.status_code, 200, r_nines.get_data(as_text=True))
        self.assertEqual(r_nines.get_json()["value"], 27.0)

        r_sofa = self.client.post(
            "/api/toolkit/calculators/sofa",
            headers=clinician,
            json={
                "inputs": {
                    "respiration": 0,
                    "coagulation": 0,
                    "liver": 0,
                    "cardiovascular": 0,
                    "cns": 0,
                    "renal": 0,
                }
            },
        )
        self.assertEqual(r_sofa.status_code, 200, r_sofa.get_data(as_text=True))
        self.assertEqual(r_sofa.get_json()["value"], 0)

        # Emergency playbooks: staff-only, structured, and category-filterable.
        r_playbooks = self.client.get("/api/toolkit/playbooks", headers=clinician)
        self.assertEqual(r_playbooks.status_code, 200, r_playbooks.get_data(as_text=True))
        playbooks = r_playbooks.get_json()["playbooks"]
        self.assertEqual(len(playbooks), body["playbook_count"])
        self.assertTrue(all(pb["immediate"] and pb["next_steps"] and pb["pitfalls"] for pb in playbooks))
        self.assertTrue(all(pb["source_note"] for pb in playbooks))
        self.assertTrue(any(pb["code"] == "anaphylaxis" for pb in playbooks))
        r_metabolic = self.client.get("/api/toolkit/playbooks?category=metabolic", headers=clinician)
        self.assertEqual(r_metabolic.status_code, 200)
        filtered = r_metabolic.get_json()["playbooks"]
        self.assertTrue(filtered)
        self.assertTrue(all(pb["category"] == "metabolic" for pb in filtered))

        # ECG library and server-graded drill.
        r_rhythms = self.client.get("/api/toolkit/ecg/rhythms", headers=clinician)
        self.assertEqual(r_rhythms.status_code, 200, r_rhythms.get_data(as_text=True))
        rhythms = r_rhythms.get_json()["rhythms"]
        self.assertEqual(len(rhythms), body["ecg_rhythm_count"])
        self.assertTrue(all(r["features"] and r["cautions"] for r in rhythms))
        r_arrest = self.client.get("/api/toolkit/ecg/rhythms?category=arrest", headers=clinician)
        self.assertTrue(r_arrest.get_json()["rhythms"])
        self.assertTrue(all(r["category"] == "arrest" for r in r_arrest.get_json()["rhythms"]))

        r_drill = self.client.get("/api/toolkit/ecg/drill", headers=clinician)
        self.assertEqual(r_drill.status_code, 200, r_drill.get_data(as_text=True))
        drill = r_drill.get_json()
        self.assertIn(".", drill["drill_id"])
        self.assertEqual(len(drill["options"]), 4)
        self.assertNotIn("correct_code", drill)
        self.assertNotIn("answer", drill)
        self.assertEqual(drill["stats"]["attempts"], 0)
        choice = drill["options"][0]["code"]
        r_answer = self.client.post(
            "/api/toolkit/ecg/drill/answer",
            headers=clinician,
            json={"drill_id": drill["drill_id"], "selected": choice},
        )
        self.assertEqual(r_answer.status_code, 200, r_answer.get_data(as_text=True))
        answer = r_answer.get_json()
        self.assertIn("correct", answer)
        self.assertEqual(answer["selected_code"], choice)
        self.assertEqual(answer["attempts"], 1)
        self.assertEqual(answer["correct_attempts"], 1 if answer["correct"] else 0)

        # A tampered token and an unoffered option are both rejected.
        tampered = drill["drill_id"][:-1] + ("a" if drill["drill_id"][-1] != "a" else "b")
        r_tampered = self.client.post(
            "/api/toolkit/ecg/drill/answer",
            headers=clinician,
            json={"drill_id": tampered, "selected": choice},
        )
        self.assertEqual(r_tampered.status_code, 400)
        self.assertEqual(r_tampered.get_json()["error"], "invalid_drill")
        r_bad_choice = self.client.post(
            "/api/toolkit/ecg/drill/answer",
            headers=clinician,
            json={"drill_id": drill["drill_id"], "selected": "not-a-rhythm"},
        )
        self.assertEqual(r_bad_choice.status_code, 400)

        # Attempts are persisted for the accuracy badge, and the next drill rotates.
        second = self.client.get("/api/toolkit/ecg/drill", headers=clinician).get_json()
        self.assertEqual(second["stats"]["attempts"], 1)
        self.assertNotEqual(second["drill_id"], drill["drill_id"])

        # Unauthenticated callers cannot read the new surfaces.
        self.assertEqual(self.client.get("/api/toolkit/playbooks").status_code, 401)
        self.assertEqual(self.client.get("/api/toolkit/ecg/rhythms").status_code, 401)
        self.assertEqual(self.client.get("/api/toolkit/ecg/drill").status_code, 401)

        # All toolkit surfaces share the same entitlement gate.
        admin = self._auth(self._login("admin"))
        r_switch = self.client.post(
            "/api/billing/subscribe",
            headers=admin,
            json={"plan_code": "COMMUNITY_OPEN", "billing_cycle": "monthly", "region_code": "SG"},
        )
        self.assertEqual(r_switch.status_code, 200, r_switch.get_data(as_text=True))
        for path in ("/api/toolkit/playbooks", "/api/toolkit/ecg/rhythms", "/api/toolkit/ecg/drill"):
            gated = self.client.get(path, headers=clinician)
            self.assertEqual(gated.status_code, 402, path)
            self.assertEqual(gated.get_json()["error"], "entitlement_required")

    def test_bedside_toolkit_every_calculator_executes(self):
        """Every declared calculator must accept minimal valid inputs and return a result."""
        clinician = self._auth(self._login("dr.chen"))
        meta = self.client.get("/api/toolkit/meta", headers=clinician).get_json()
        self.assertEqual(len(meta["calculators"]), meta["calculator_count"])
        failures = []
        for spec in meta["calculators"]:
            inputs = {}
            for field in spec["fields"]:
                if field["type"] == "bool":
                    inputs[field["key"]] = False
                elif field["type"] == "select":
                    inputs[field["key"]] = field["options"][0]["value"]
                elif field["type"] == "number":
                    if field.get("required", True) is False:
                        continue
                    value = field.get("min", 1)
                    inputs[field["key"]] = int(value) if field.get("integer") else value
            res = self.client.post(
                f"/api/toolkit/calculators/{spec['code']}",
                headers=clinician,
                json={"inputs": inputs},
            )
            if res.status_code != 200:
                failures.append(f"{spec['code']}: {res.status_code} {res.get_data(as_text=True)[:120]}")
                continue
            body = res.get_json()
            for key in ("value", "unit", "severity", "interpretation", "safety_notice"):
                if key not in body:
                    failures.append(f"{spec['code']}: missing {key}")
        self.assertEqual(failures, [], "Calculator execution failures:\n" + "\n".join(failures))

    def test_patient_beneficial_tools_caregiver_qr_vitals_credits_and_resource_model(self):
        admin = self._auth(self._login("admin"))
        clin = self._auth(self._login("dr.chen"))

        # 1. Resource allocation model endpoint returns queue load & recommendations
        rmod = self.client.get("/api/ops/resource-model", headers=clin)
        self.assertEqual(rmod.status_code, 200)
        self.assertIn("department_queues", rmod.get_json())

        # 2. Consumer buys FAMILY_CARE_CIRCLE + CARE_PACK_3_VISITS -> provisions portal + 6 credits
        r_co = self.client.post(
            "/api/store/checkout",
            json={
                "buyer_name": "Priya Menon",
                "buyer_email": "priya@example.com",
                "plan_code": "FAMILY_CARE_CIRCLE",
                "billing_cycle": "monthly",
                "region_code": "SG",
                "payment_method": "paynow_sg",
                "accepted_terms": True,
                "addons": ["CARE_PACK_3_VISITS"],
            },
        )
        self.assertEqual(r_co.status_code, 201)
        ord_uid = r_co.get_json()["order"]["order_uid"]
        r_conf = self.client.post(
            f"/api/store/checkout/{ord_uid}/confirm-sandbox",
            json={},
            headers={"X-Order-Access-Token": r_co.get_json()["order"]["order_access_token"]},
        )
        self.assertEqual(r_conf.status_code, 200)
        act = r_conf.get_json()["order"]
        self.assertEqual(act["teleconsult_credits"], 6)
        self.assertTrue(act["portal_access_code"].startswith("khai-pt-"))
        pcode = act["participant_code"]

        # Downgrade hospital site to COMMUNITY_OPEN -> paying consumer still retains consumer features!
        self.assertEqual(
            self.client.post(
                "/api/billing/subscribe",
                headers=admin,
                json={"plan_code": "COMMUNITY_OPEN", "billing_cycle": "monthly", "region_code": "SG"},
            ).status_code,
            200,
        )

        # 3. Consumer logs into Patient Portal
        r_plogin = self.client.post(
            "/api/portal/login",
            json={"access_code": act["portal_access_code"], "pin": act["portal_pin"]},
        )
        self.assertEqual(r_plogin.status_code, 200, r_plogin.get_data(as_text=True))
        pt_headers = {"Authorization": f"Bearer {r_plogin.get_json()['token']}"}

        # 4. Log critical BP vitals -> creates triage prompt & returns urgent_notice
        r_vit = self.client.post(
            "/api/portal/readings",
            headers=pt_headers,
            json={"bp_sys": 186, "bp_dia": 110, "glucose": 155, "glucose_context": "fasting", "weight": 68.5},
        )
        self.assertEqual(r_vit.status_code, 201, r_vit.get_data(as_text=True))
        self.assertTrue(r_vit.get_json()["urgent_notice"])

        r_tr = self.client.get("/api/portal/trends", headers=pt_headers)
        self.assertEqual(r_tr.status_code, 200)
        self.assertEqual(r_tr.get_json()["avg_bp_sys"], 186.0)

        # 5. Family Caregiver Circle invite & privacy-filtered digest
        r_cg = self.client.post(
            "/api/portal/caregivers",
            headers=pt_headers,
            json={"caregiver_name": "Arjun Menon", "relationship": "Spouse"},
        )
        self.assertEqual(r_cg.status_code, 201)
        cg_code = r_cg.get_json()["caregiver_code"]
        r_dig = self.client.get("/api/caregiver/summary", headers={"Authorization": f"Bearer {cg_code}"})
        self.assertEqual(r_dig.status_code, 200)
        self.assertEqual(r_dig.get_json()["patient_code"], pcode)
        self.assertEqual(r_dig.get_json()["latest_systolic_bp"]["value_num"], 186.0)

        # 5b. Multi-profile caregiver MVP: a second profile with narrowed consent scopes.
        r_cg2 = self.client.post(
            "/api/portal/caregivers",
            headers=pt_headers,
            json={"caregiver_name": "Mei Lin", "relationship": "Parent", "consent_scopes": ["adherence"]},
        )
        self.assertEqual(r_cg2.status_code, 201, r_cg2.get_data(as_text=True))
        cg2 = r_cg2.get_json()
        self.assertEqual(cg2["consent_scopes"], ["adherence"])
        profiles = self.client.get("/api/portal/caregivers", headers=pt_headers).get_json()["caregivers"]
        self.assertEqual(len(profiles), 2)
        self.assertEqual(sum(1 for p in profiles if p["caregiver_uid"] == cg2["caregiver_uid"]), 1)

        r_dig2 = self.client.get(
            "/api/caregiver/summary",
            headers={"Authorization": f"Bearer {cg2['caregiver_code']}"},
        )
        self.assertEqual(r_dig2.status_code, 200)
        narrow = r_dig2.get_json()
        self.assertIn("adherence_7d_pct", narrow)
        self.assertNotIn("latest_systolic_bp", narrow)
        self.assertNotIn("urgent_open_checkins", narrow)

        # Consent edits are validated and audit-logged; unknown categories are rejected.
        uid2 = cg2["caregiver_uid"]
        r_bad_scope = self.client.post(
            f"/api/portal/caregivers/{uid2}/scopes",
            headers=pt_headers,
            json={"consent_scopes": ["phi_export"]},
        )
        self.assertEqual(r_bad_scope.status_code, 400)
        r_scope = self.client.post(
            f"/api/portal/caregivers/{uid2}/scopes",
            headers=pt_headers,
            json={"consent_scopes": ["urgent_readings"]},
        )
        self.assertEqual(r_scope.status_code, 200)
        self.assertEqual(r_scope.get_json()["consent_scopes"], ["urgent_readings"])
        widened = self.client.get(
            "/api/caregiver/summary",
            headers={"Authorization": f"Bearer {cg2['caregiver_code']}"},
        ).get_json()
        self.assertIn("latest_systolic_bp", widened)
        self.assertNotIn("adherence_7d_pct", widened)

        # Revoking one profile leaves the other caregiver intact.
        self.assertEqual(
            self.client.post(f"/api/portal/caregivers/{uid2}/revoke", headers=pt_headers).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                "/api/caregiver/summary",
                headers={"Authorization": f"Bearer {cg2['caregiver_code']}"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/caregiver/summary",
                headers={"Authorization": f"Bearer {cg_code}"},
            ).status_code,
            200,
        )
        audit_actions = {row["action"] for row in self.client.get("/api/audit", headers=admin).get_json()["audit"]}
        self.assertIn("caregiver_invite_issued", audit_actions)
        self.assertIn("caregiver_consent_updated", audit_actions)
        self.assertIn("caregiver_access_revoked", audit_actions)

        # 6. Reserve teleconsult credit with appointment request
        r_appt = self.client.post(
            "/api/portal/appointments",
            headers=pt_headers,
            json={"preferred_window": "morning", "mode": "video", "reason": "Review high BP log", "use_credit": True},
        )
        self.assertEqual(r_appt.status_code, 201)
        self.assertEqual(r_appt.get_json()["teleconsult_credits_remaining"], 5)

        # 7. Emergency Card PDF & patient-safe Portable FHIR export
        r_ecard = self.client.get("/api/portal/emergency-card.pdf", headers=pt_headers)
        self.assertEqual(r_ecard.status_code, 200)
        self.assertTrue(r_ecard.data.startswith(b"%PDF-"))

        r_pfhir = self.client.get("/api/portal/fhir", headers=pt_headers)
        self.assertEqual(r_pfhir.status_code, 200)
        self.assertEqual(r_pfhir.get_json()["resourceType"], "Bundle")

        # 8. Consent revocation also revokes caregiver access immediately
        self.assertEqual(
            self.client.post(f"/api/patients/{pcode}/consent", headers=admin, json={"action": "revoke"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/caregiver/summary", headers={"Authorization": f"Bearer {cg_code}"}).status_code,
            403,
        )

        # 9. Patient QR bag verification closes CHN02 handover
        self.assertEqual(
            self.client.post(
                "/api/billing/subscribe",
                headers=admin,
                json={"plan_code": "HOSPITAL_ENTERPRISE", "billing_cycle": "monthly", "region_code": "SG"},
            ).status_code,
            200,
        )
        chn_inv = self.client.post(
            "/api/patients/CHN02/portal-access",
            headers=admin,
            json={"label": "CHN02 Portal"},
        ).get_json()
        chn_tok = self.client.post(
            "/api/portal/login",
            json={"access_code": chn_inv["access_code"], "pin": chn_inv["pin"]},
        ).get_json()["token"]
        r_qr = self.client.post(
            "/api/portal/verify-dispense-qr",
            headers={"Authorization": f"Bearer {chn_tok}"},
            json={"qr_token": "QR-CN-10294"},
        )
        self.assertEqual(r_qr.status_code, 200, r_qr.get_data(as_text=True))
        self.assertEqual(r_qr.get_json()["medication_name"], "Valsartan 80mg")


    def test_security_headers_hsts_disabled_by_default(self):
        r = self.client.get("/api/meta")
        self.assertNotIn("Strict-Transport-Security", r.headers)

    def test_security_headers_hsts_enabled(self):
        cfg = {
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "HSTS_ENABLED": True,
            "HSTS_MAX_AGE": 31536000,
            "HSTS_INCLUDE_SUBDOMAINS": True,
        }
        app = create_app(cfg)
        c = app.test_client()
        r = c.get("/api/meta")
        self.assertIn("Strict-Transport-Security", r.headers)
        self.assertIn("max-age=31536000", r.headers["Strict-Transport-Security"])
        self.assertIn("includeSubDomains", r.headers["Strict-Transport-Security"])

    def test_cors_denied_by_default(self):
        r = self.client.get("/api/meta", headers={"Origin": "https://evil.example"})
        self.assertNotIn("Access-Control-Allow-Origin", r.headers)

    def test_cors_allowlist_allows_origin(self):
        cfg = {
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "CORS_ALLOWED_ORIGINS": ["https://app.example"],
        }
        app = create_app(cfg)
        c = app.test_client()
        r = c.get("/api/meta", headers={"Origin": "https://app.example"})
        self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), "https://app.example")
        self.assertEqual(r.headers.get("Vary"), "Origin")

    def test_max_content_length_rejects_large_body(self):
        cfg = {
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "MAX_CONTENT_LENGTH_BYTES": 128,
        }
        app = create_app(cfg)
        c = app.test_client()
        # Effective floor is 2567 bytes (quantum-safe minimum); send larger than that.
        r = c.post("/api/auth/login", data="x" * 4096, content_type="application/json")
        self.assertEqual(r.status_code, 413)

    def test_rate_limit_portal_login_triggers_429(self):
        # Use the existing test client/app (has seeded demo portal access in this setup)
        for i in range(10):
            self.client.post("/api/portal/login", json={"access_code": "nope", "pin": "000000"})
        r = self.client.post("/api/portal/login", json={"access_code": "nope", "pin": "000000"})
        self.assertEqual(r.status_code, 429)
        self.assertEqual((r.get_json() or {}).get("error"), "rate_limited")


    def test_stakeholder_hub_workspace_disclosures_and_compliance(self):
        """Compliance-first MR/stakeholder hub: logged engagements, disclosures, non-prescribing incentives, RBAC/audit."""
        admin = self._auth(self._login("admin"))
        res = self.client.get("/api/stakeholders/workspace", headers=admin)
        self.assertEqual(res.status_code, 200)
        ws = res.get_json()
        self.assertTrue(ws["compliance"]["no_prescription_kickbacks"])
        self.assertTrue(ws["compliance"]["decision_support_only"])
        self.assertGreaterEqual(len(ws["programs"]), 5)

        res = self.client.post("/api/stakeholders/profiles", headers=admin, json={"kind": "medical_representative", "name": "Rep One", "organization": "PharmaCo", "territory": "SG"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["profile"]["kind"], "medical_representative")

        clin = self._auth(self._login("dr.chen"))
        res = self.client.post("/api/stakeholders/engagements", headers=clin, json={"company_name": "PharmaCo", "purpose": "education", "subject": "Formulary education", "details": "Non-promotional clinical education request"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["engagement"]["status"], "requested")
        res = self.client.post("/api/stakeholders/profiles", headers=clin, json={"kind": "pharma_company", "name": "X"})
        self.assertEqual(res.status_code, 403)

        res = self.client.post("/api/stakeholders/disclosures", headers=clin, json={"company_name": "PharmaCo", "relationship_type": "speaker_fee", "description": "CME", "amount_range": "<1000"})
        self.assertEqual(res.status_code, 201)
        res = self.client.post("/api/stakeholders/disclosures", headers=clin, json={"username": "admin", "company_name": "PharmaCo", "relationship_type": "advisory"})
        self.assertEqual(res.status_code, 403)

        res = self.client.post("/api/stakeholders/incentives/events", headers=clin, json={"program_id": ws["programs"][0]["program_id"], "username": "dr.chen", "note": "training completed"})
        self.assertEqual(res.status_code, 403)
        ws2 = self.client.get("/api/stakeholders/workspace", headers=admin).get_json()
        pid = ws2["programs"][0]["program_id"]
        res = self.client.post("/api/stakeholders/incentives/events", headers=admin, json={"program_id": pid, "username": "dr.chen", "note": "training completed"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.get_json()["event"]["username"], "dr.chen")

        # Compliance guardrail: client-supplied metric/points cannot create a kickback.
        program = next(p for p in ws2["programs"] if p["program_id"] == pid)
        from khai_hospital.stakeholder_hub import DEFAULT_PROGRAMS
        expected_points = next(p["points"] for p in DEFAULT_PROGRAMS if p["metric"] == program["metric"])
        res = self.client.post("/api/stakeholders/incentives/events", headers=admin, json={
            "program_id": pid, "username": "dr.chen", "metric": "prescription_volume",
            "points": 100000, "stakeholder_kind": "clinician", "note": "attempted kickback",
        })
        self.assertEqual(res.status_code, 201)
        forced = res.get_json()["event"]
        self.assertEqual(forced["metric"], program["metric"])
        self.assertEqual(forced["points"], expected_points)
        res = self.client.post("/api/stakeholders/incentives/events", headers=admin, json={
            "program_id": "prg_missing", "username": "dr.chen",
        })
        self.assertEqual(res.status_code, 400)

        ws3 = self.client.get("/api/stakeholders/workspace", headers=admin).get_json()
        self.assertTrue(any(p["name"] == "Rep One" for p in ws3["profiles"]))
        self.assertTrue(any(e["subject"] == "Formulary education" for e in ws3["engagements"]))
        self.assertTrue(any(d["relationship_type"] == "speaker_fee" for d in ws3["disclosures"]))
        self.assertTrue(any(e["username"] == "dr.chen" for e in ws3["incentives"]["recent_events"]))
        self.assertTrue(all(e["metric"] != "prescription_volume" for e in ws3["incentives"]["recent_events"]))

        audit = self.client.get("/api/audit", headers=admin).get_json()["audit"]
        actions = {row["action"] for row in audit}
        self.assertIn("stakeholder_profile_created", actions)
        self.assertIn("mr_engagement_created", actions)
        self.assertIn("conflict_disclosure_created", actions)
        self.assertIn("incentive_event_created", actions)

    def test_reference_catalog_meta_search_and_usda_import(self):
        """Reference catalog seeds metadata/links (no bulk copy) and USDA FDC JSON import is provenance-tracked."""
        admin = self._auth(self._login("admin"))
        res = self.client.get("/api/reference/catalog/meta", headers=admin)
        self.assertEqual(res.status_code, 200)
        meta = res.get_json()
        self.assertGreaterEqual(meta["source_count"], 4)
        names = {s["source_name"] for s in meta["sources"]}
        self.assertIn("MedlinePlus", names)
        self.assertIn("MSD Manual Consumer Version", names)
        self.assertIn("Wikipedia", names)
        self.assertTrue(any("Lab Test Menu" in n for n in names))

        res = self.client.get("/api/reference/catalog?q=CBC", headers=admin)
        self.assertEqual(res.status_code, 200)
        rows = res.get_json()["results"]
        self.assertTrue(any("CBC" in (r.get("name") or "") for r in rows))

        from khai_hospital.db import connect
        from khai_hospital.drug_reference import import_usda_fooddata, search_reference_catalog
        import os
        fdc = os.path.join(os.path.dirname(self.db_path), 'fdc.json')
        with open(fdc, 'w', encoding='utf-8') as fh:
            __import__('json').dump({"FoundationFoods":[{"fdcId":1001,"description":"Lentils, dry","dataType":"Foundation","foodCategory":{"description":"Legumes"},"foodNutrients":[{"nutrient":{"name":"Protein","unitName":"g"},"amount":24.6}]}]}, fh)
        conn = connect(self.db_path)
        out = import_usda_fooddata(conn, file_path=fdc, source_version="test-2026", imported_by="admin")
        self.assertEqual(out["inserted_count"], 1)
        found = search_reference_catalog(conn, q="lentil")
        self.assertTrue(any(r["name"] == "Lentils, dry" for r in found))
        conn.close()

    def test_meal_photo_review_local_storage_and_audit(self):
        demo = self.client.get("/api/portal/meta").get_json()["demo"]
        self.assertTrue(demo["code"])
        portal_login = self.client.post(
            "/api/portal/login",
            json={"access_code": demo["access_code"], "pin": demo["pin"]},
        )
        self.assertEqual(portal_login.status_code, 200)
        portal_headers = self._auth(portal_login.get_json()["token"])
        png = b"\x89PNG\r\n\x1a\nlocal-meal-photo"

        def upload(*, consent: str | None, payload: bytes = png):
            return self.client.post(
                "/api/portal/nutrition/analyses",
                headers=portal_headers,
                data={
                    "consent_ack": consent,
                    "notes": "Lunch",
                    "locale": "te",
                    "image": (io.BytesIO(payload), "meal.png", "image/png"),
                },
            )

        self.assertEqual(upload(consent=None).status_code, 403)
        invalid = upload(consent="yes", payload=b"not-an-image")
        self.assertEqual(invalid.status_code, 400)

        created = upload(consent="yes")
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        record = created.get_json()
        self.assertEqual(record["status"], "stored_pending_review")
        self.assertEqual(record["provider"], "none")
        self.assertTrue(record["consent_ack"])
        self.assertEqual(record["scope"], "portal")
        self.assertFalse(record["result"]["estimates_enabled"])
        self.assertIn("not a diagnosis", record["disclaimer"])

        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT image_path, image_sha256 FROM nutrition_analyses WHERE analysis_uid = ?",
                (record["analysis_uid"],),
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNotNone(row)
        stored = os.path.join(self.tmpdir.name, "nutrition_uploads", row["image_path"])
        with open(stored, "rb") as fh:
            self.assertEqual(fh.read(), png)
        self.assertEqual(row["image_sha256"], hashlib.sha256(png).hexdigest())

        listed = self.client.get("/api/portal/nutrition/analyses", headers=portal_headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.get_json()["analyses"][0]["analysis_uid"], record["analysis_uid"])
        detail = self.client.get(
            f"/api/portal/nutrition/analyses/{record['analysis_uid']}", headers=portal_headers
        )
        self.assertEqual(detail.status_code, 200)
        image = self.client.get(
            f"/api/portal/nutrition/analyses/{record['analysis_uid']}/image", headers=portal_headers
        )
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.get_data(), png)
        self.assertIn("no-store", image.headers.get("Cache-Control", ""))
        self.assertEqual(
            self.client.get(f"/api/portal/nutrition/analyses/{record['analysis_uid']}/image").status_code,
            401,
        )

        admin_headers = self._auth(self._login("admin"))
        self.assertEqual(
            self.client.get(f"/api/patients/{demo['code']}/nutrition/analyses", headers=admin_headers).status_code,
            200,
        )
        staff_image = self.client.get(
            f"/api/nutrition/analyses/{record['analysis_uid']}/image", headers=admin_headers
        )
        self.assertEqual(staff_image.status_code, 200)
        self.assertEqual(staff_image.get_data(), png)

        review = self.client.post(
            f"/api/nutrition/analyses/{record['analysis_uid']}/review",
            headers=admin_headers,
            json={"note": "Reviewed by dietitian; no automated estimates used."},
        )
        self.assertEqual(review.status_code, 200, review.get_data(as_text=True))
        reviewed = review.get_json()
        self.assertEqual(reviewed["status"], "reviewed")
        self.assertEqual(reviewed["reviewed_by"], "admin")
        self.assertTrue(reviewed["review_note"])

        audit_actions = {
            row["action"] for row in self.client.get("/api/audit", headers=admin_headers).get_json()["audit"]
        }
        self.assertTrue(
            {"nutrition_upload_stored", "nutrition_image_viewed", "nutrition_reviewed"}.issubset(audit_actions)
        )


class SecurityReadinessN02Tests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "n02.db")
        self.key = Fernet.generate_key().decode("ascii")
        cfg = {
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": self.key,
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "PUBLIC_BASE_URL": "https://khai.example.org",
        }
        self.app = create_app(cfg)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_security_txt_served_without_auth_and_is_actionable_when_configured(self):
        r = self.client.get("/.well-known/security.txt")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/plain", r.headers.get("Content-Type", ""))
        body = r.get_data(as_text=True)
        self.assertIn("Contact: mailto:security@example.invalid", body)
        self.assertIn("Expires:", body)
        self.assertIn("Preferred-Languages: en", body)
        self.assertIn("Policy:", body)
        self.assertIn("Canonical: https://khai.example.org/.well-known/security.txt", body)
        self.assertIn("No patient data / PHI in reports", body)
        self.assertIn("ACTION REQUIRED", body)
        # Canonical is published because this test config sets an explicit https PUBLIC_BASE_URL.
        # RFC 9116: Expires must be present and should be less than a year in the future.
        expires_line = next(line for line in body.splitlines() if line.startswith("Expires:"))
        expires = datetime.fromisoformat(expires_line.split(":", 1)[1].strip().replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        self.assertGreater(expires, now)
        self.assertLessEqual(expires, now + timedelta(days=366))
        self.assertLess(expires, now + timedelta(days=365))
        r2 = self.client.get("/security.txt")
        self.assertEqual(r2.status_code, 200)
        self.assertIn("Contact:", r2.get_data(as_text=True))

    def test_security_txt_uses_configured_contact(self):
        cfg = {
            "DATA_DIR": os.path.join(self.tmpdir.name, "cfg2"),
            "DB_PATH": os.path.join(self.tmpdir.name, "cfg2.db"),
            "DATA_KEY": self.key,
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": False,
            "SECURITY_CONTACT": "mailto:security@khai.health",
            "SECURITY_POLICY_URL": "https://khai.health/security",
            "SECURITY_ACK_URL": "https://khai.health/security/ack",
            "SECURITY_PREFERRED_LANGUAGES": "en, hi",
        }
        app = create_app(cfg)
        c = app.test_client()
        body = c.get("/.well-known/security.txt").get_data(as_text=True)
        self.assertIn("Contact: mailto:security@khai.health", body)
        self.assertIn("Policy: https://khai.health/security", body)
        self.assertIn("Acknowledgments: https://khai.health/security/ack", body)
        self.assertIn("Preferred-Languages: en, hi", body)
        self.assertNotIn("ACTION REQUIRED", body)
        self.assertNotIn("security@example.invalid", body)

    def test_security_txt_omits_localhost_canonical_when_base_url_not_public_https(self):
        cfg = {
            "DATA_DIR": os.path.join(self.tmpdir.name, "cfg3"),
            "DB_PATH": os.path.join(self.tmpdir.name, "cfg3.db"),
            "DATA_KEY": self.key,
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": False,
            "SECURITY_CONTACT": "mailto:security@khai.health",
            "PUBLIC_BASE_URL": "http://127.0.0.1:8080",
        }
        app = create_app(cfg)
        c = app.test_client()
        body = c.get("/.well-known/security.txt").get_data(as_text=True)
        self.assertNotIn("Canonical:", body)
        self.assertNotIn("http://127.0.0.1:8080/.well-known/security.txt", body)
        self.assertIn("KHAI_PUBLIC_BASE_URL", body)

    def test_sbom_cli_generates_cyclonedx_json(self):
        out = os.path.join(self.tmpdir.name, "sbom.cdx.json")
        from khai_hospital.cli import cmd_sbom
        args = argparse.Namespace(output=out)
        with patch.dict(os.environ, {
            "KHAI_DATA_DIR": self.tmpdir.name,
            "KHAI_DB_PATH": self.db_path,
            "KHAI_DATA_KEY": self.key,
            "KHAI_JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "KHAI_PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
        }, clear=False):
            rc = cmd_sbom(args)
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.exists(out))
        with open(out, encoding="utf-8") as fh:
            payload = json.load(fh)
        self.assertEqual(payload["bomFormat"], "CycloneDX")
        self.assertEqual(payload["specVersion"], "1.5")
        self.assertEqual(payload["metadata"]["component"]["name"], "khai-hospital-os")
        names = {c["name"] for c in payload["components"]}
        self.assertIn("flask", names)
        self.assertTrue(payload["serialNumber"].startswith("urn:uuid:"))
        dumped = json.dumps(payload)
        self.assertNotIn("BEGIN PRIVATE KEY", dumped)
        # Baseline SBOM should report completeness/incomplete metadata explicitly.
        props = {p["name"]: p["value"] for p in payload["metadata"]["properties"]}
        self.assertEqual(props.get("khai:sbom_scope"), "python-runtime-dependencies")
        self.assertIn("khai:sbom_incomplete", props)
        self.assertIn("khai:components_declared", props)
        self.assertIn("khai:components_unknown_version", props)
        for comp in payload["components"]:
            self.assertIn("name", comp)
            self.assertIn("bom-ref", comp)
            self.assertIn("purl", comp)
            self.assertIn("version", comp)

    def test_sbom_cli_reports_sha256_and_incomplete_flag(self):
        out = os.path.join(self.tmpdir.name, "sbom2.cdx.json")
        from khai_hospital.cli import cmd_sbom
        args = argparse.Namespace(output=out)
        with patch.dict(os.environ, {
            "KHAI_DATA_DIR": self.tmpdir.name,
            "KHAI_DB_PATH": self.db_path,
            "KHAI_DATA_KEY": self.key,
            "KHAI_JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "KHAI_PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
        }, clear=False):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cmd_sbom(args)
        self.assertEqual(rc, 0)
        result = json.loads(buf.getvalue())
        self.assertTrue(result["ok"])
        self.assertEqual(result["format"], "CycloneDX-JSON-1.5")
        self.assertIn("sha256", result)
        self.assertEqual(len(result["sha256"]), 64)
        self.assertIn("incomplete", result)
        self.assertIsInstance(result.get("warnings"), list)

    def test_sbom_marks_missing_requirements_as_incomplete(self):
        from khai_hospital.supply_chain import build_sbom
        payload = build_sbom(
            requirements_path=Path(self.tmpdir.name) / "missing-requirements.txt",
            app_name="KHAI Hospital OS",
            app_version="2.1.0",
        )
        props = {p["name"]: p["value"] for p in payload["metadata"]["properties"]}
        self.assertEqual(props.get("khai:requirements_found"), "false")
        self.assertEqual(props.get("khai:components_declared"), "0")
        self.assertEqual(props.get("khai:sbom_incomplete"), "true")
        self.assertEqual(payload["components"], [])

    def test_admin_readiness_exposes_security_contact_check(self):
        login = self.client.post("/api/auth/login", json={"username": "admin", "password": "KhaiHospital!2026"})
        self.assertEqual(login.status_code, 200)
        tok = login.get_json()["token"]
        r = self.client.get("/api/admin/readiness", headers={"Authorization": f"Bearer {tok}"})
        self.assertEqual(r.status_code, 200)
        ready = r.get_json()
        sec = next(c for c in ready["readiness_checks"] if c["id"] == "security_contact")
        self.assertFalse(sec["ok"])
        self.assertIn("security.txt", sec["detail"])

        cfg = {
            "DATA_DIR": os.path.join(self.tmpdir.name, "r2"),
            "DB_PATH": os.path.join(self.tmpdir.name, "r2.db"),
            "DATA_KEY": self.key,
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "SECURITY_CONTACT": "mailto:psirt@khai.health",
        }
        app2 = create_app(cfg)
        c2 = app2.test_client()
        tok2 = c2.post("/api/auth/login", json={"username": "admin", "password": "KhaiHospital!2026"}).get_json()["token"]
        ready2 = c2.get("/api/admin/readiness", headers={"Authorization": f"Bearer {tok2}"}).get_json()
        sec2 = next(c for c in ready2["readiness_checks"] if c["id"] == "security_contact")
        self.assertTrue(sec2["ok"])


class ClinicalGovernanceTests(unittest.TestCase):
    """G-01/G-02/G-03 in-product intended-use and auditable human-review evidence."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "DATA_DIR": self.tmpdir.name,
                "DB_PATH": os.path.join(self.tmpdir.name, "test_hospital.db"),
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
                "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str) -> str:
        res = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": DEFAULT_STAFF_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    def _auth(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_intended_use_register_is_versioned_and_rbac_protected(self):
        self.assertEqual(self.client.get("/api/governance/intended-use").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        r = self.client.get("/api/governance/intended-use", headers=clin)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        reg = r.get_json()
        self.assertTrue(reg["version"])
        self.assertEqual(reg["status"], "draft_for_clinical_governance_review")
        self.assertIn("not regulatory clearance, certification", reg["notice"].lower())
        self.assertGreaterEqual(len(reg["functions"]), 5)
        for fn in reg["functions"]:
            for key in ("function_id", "intended_use", "not_intended_for", "human_oversight"):
                self.assertTrue(fn.get(key), f"missing {key} on {fn.get('function_id')}")
        engagement = next(f for f in reg["functions"] if f["function_id"] == "patient_engagement")
        self.assertIn("autonomous diagnosis", engagement["not_intended_for"].lower())
        self.assertIn("appointment booking", engagement["not_intended_for"].lower())

        self.assertEqual(self.client.get("/api/governance/oversight-evidence").status_code, 401)
        self.assertEqual(self.client.get("/api/governance/oversight-evidence", headers=clin).status_code, 200)
        coord = self._auth(self._login("coord.lin"))
        self.assertEqual(self.client.get("/api/governance/oversight-evidence", headers=coord).status_code, 200)

    def test_proposal_decision_requires_rationale_and_records_oversight(self):
        admin = self._auth(self._login("admin"))
        sweep = self.client.post("/api/agents/sweep", headers=admin)
        self.assertEqual(sweep.status_code, 200, sweep.get_data(as_text=True))
        dash = self.client.get("/api/dashboard", headers=admin).get_json()
        pending = [p for p in dash["proposals"] if p["decision"] == "pending"]
        self.assertGreaterEqual(len(pending), 1)
        uid = pending[0]["proposal_uid"]

        bad = self.client.post(
            f"/api/proposals/{uid}/decision",
            headers=admin,
            json={"decision": "accepted", "note": "   "},
        )
        self.assertEqual(bad.status_code, 400)
        self.assertIn("rationale", bad.get_json()["message"].lower())

        r = self.client.post(
            f"/api/proposals/{uid}/decision",
            headers=admin,
            json={
                "decision": "accepted",
                "rationale": "Reviewed vitals and repeat measurement; clinical assessment agrees with prompt.",
                "review_basis": "Bedside repeat BP + local escalation SOP",
                "reviewer_qualification": "licensed_clinician_or_clinical_officer",
            },
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        review = r.get_json()["review"]
        self.assertEqual(review["decision"], "accepted")
        self.assertTrue(review["rationale"])
        self.assertEqual(review["review_basis"], "Bedside repeat BP + local escalation SOP")
        self.assertEqual(review["reviewer_qualification"], "licensed_clinician_or_clinical_officer")

        again = self.client.post(
            f"/api/proposals/{uid}/decision",
            headers=admin,
            json={"decision": "rejected", "rationale": "Attempted silent overwrite"},
        )
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.get_json()["error"], "already_decided")

        verify = self.client.get("/api/audit/verify", headers=admin).get_json()
        self.assertTrue(verify["valid"])
        audit = self.client.get("/api/audit", headers=admin).get_json()["audit"]
        entry = next((a for a in audit if a["action"] == "proposal_accepted" and a["resource_id"] == uid), None)
        self.assertIsNotNone(entry)
        detail = json.loads(entry["detail_json"])
        self.assertEqual(detail.get("review_basis"), "Bedside repeat BP + local escalation SOP")
        self.assertEqual(detail.get("override_reason"), "")
        self.assertTrue(detail.get("rationale"))

        evidence = self.client.get("/api/governance/oversight-evidence", headers=admin).get_json()
        o = evidence["oversight"]
        self.assertEqual(o["decisions_recorded"], 1)
        self.assertEqual(o["decisions_with_rationale"], 1)
        self.assertEqual(o["decisions_with_review_basis"], 1)
        self.assertEqual(o["decisions_with_reviewer_qualification"], 1)
        self.assertIn("not an independent clinical governance committee", evidence["limits"].lower())

    def test_override_reason_recorded_and_aggregate_evidence_phi_free(self):
        clin = self._auth(self._login("dr.chen"))
        self.assertEqual(self.client.post("/api/agents/sweep", headers=clin).status_code, 200)
        pending = [p for p in self.client.get("/api/dashboard", headers=clin).get_json()["proposals"] if p["decision"] == "pending"]
        self.assertGreaterEqual(len(pending), 1)
        r = self.client.post(
            f"/api/proposals/{pending[0]['proposal_uid']}/decision",
            headers=clin,
            json={"decision": "rejected", "note": "Repeat BP normal; no urgency signal after bedside review."},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(
            r.get_json()["review"]["override_reason"],
            "Repeat BP normal; no urgency signal after bedside review.",
        )
        evidence = self.client.get("/api/governance/oversight-evidence", headers=clin).get_json()
        self.assertEqual(evidence["oversight"]["overrides_recorded"], 1)
        self.assertEqual(evidence["oversight"]["overrides_with_reason"], 1)
        self.assertEqual(evidence["oversight"]["distinct_decided_by"], 1)
        self.assertNotIn("SGP01", json.dumps(evidence))

    def test_readiness_includes_clinical_governance_without_secrets(self):
        admin = self._auth(self._login("admin"))
        ready = self.client.get("/api/admin/readiness", headers=admin).get_json()
        gov = ready["clinical_governance"]
        self.assertTrue(gov["intended_use_version"])
        self.assertEqual(gov["intended_use_status"], "draft_for_clinical_governance_review")
        self.assertIn("oversight", gov)
        self.assertIn("not an independent", gov["limits"].lower())
        body = json.dumps(ready)
        self.assertNotIn("JWT_SECRET", body)
        self.assertNotIn("DATA_KEY", body)


class RestoreDbCliTest(unittest.TestCase):
    """restore-db must be staged, verified, auditable, and refuse accidental overwrites."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.backup = os.path.join(self.tmpdir.name, "backup.db")
        self.env = {
            "KHAI_DATA_DIR": self.tmpdir.name,
            "KHAI_DB_PATH": os.path.join(self.tmpdir.name, "live.db"),
            "KHAI_DATA_KEY": Fernet.generate_key().decode("ascii"),
            "KHAI_JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "KHAI_PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
        }
        conn = connect(self.backup)
        init_db(conn)
        append_audit(
            conn,
            actor="test",
            role="admin",
            action="restore_fixture",
            resource_type="test",
            resource_id="backup",
            region_code="SG",
        )
        conn.commit()
        conn.close()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _args(self, target: str, force: bool = False) -> argparse.Namespace:
        return argparse.Namespace(source=self.backup, target=target, force=force)

    def test_restore_into_new_target_and_overwrite_rules(self):
        target = os.path.join(self.tmpdir.name, "restored.db")
        with patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(cmd_restore_db(self._args(target)), 0)
            conn = connect(target)
            chain_valid = verify_audit_chain(conn)["valid"]
            actions = [r[0] for r in conn.execute("SELECT action FROM audit_log ORDER BY id")]
            conn.close()
            self.assertTrue(chain_valid)
            self.assertIn("restore_fixture", actions)
            self.assertEqual(actions.count("database_restored"), 1)

            # Accidental overwrite is refused unless --force is explicit.
            self.assertEqual(cmd_restore_db(self._args(target)), 1)
            self.assertEqual(cmd_restore_db(self._args(target, force=True)), 0)

            conn = connect(target)
            actions = [r[0] for r in conn.execute("SELECT action FROM audit_log ORDER BY id")]
            chain_valid = verify_audit_chain(conn)["valid"]
            conn.close()
            # Each restore starts from the original backup, so the result is
            # the fixture entry plus exactly one new database_restored entry.
            self.assertEqual(actions.count("database_restored"), 1)
            self.assertTrue(chain_valid)

    def test_restore_rejects_invalid_backup(self):
        bad = os.path.join(self.tmpdir.name, "garbage.db")
        with open(bad, "wb") as fh:
            fh.write(b"not a sqlite database")
        target = os.path.join(self.tmpdir.name, "never.db")
        with patch.dict(os.environ, self.env, clear=False):
            args = argparse.Namespace(source=bad, target=target, force=False)
            self.assertEqual(cmd_restore_db(args), 1)
        self.assertFalse(os.path.exists(target))

    def test_restore_refuses_source_equal_to_target(self):
        with patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(cmd_restore_db(self._args(self.backup, force=True)), 1)


class DrRestoreEvidenceTests(unittest.TestCase):
    """G-20: RPO/RTO targets and a staged, verified restore-drill report."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.backup = os.path.join(self.tmpdir.name, "backup.db")
        self.report = os.path.join(self.tmpdir.name, "dr_drill_report.json")
        self.drill_db = os.path.join(self.tmpdir.name, "dr_drill_restore.db")
        self.env = {
            "KHAI_DATA_DIR": self.tmpdir.name,
            "KHAI_DB_PATH": os.path.join(self.tmpdir.name, "live.db"),
            "KHAI_DATA_KEY": Fernet.generate_key().decode("ascii"),
            "KHAI_JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "KHAI_PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "KHAI_DR_RPO_MINUTES": "60",
            "KHAI_DR_RTO_MINUTES": "30",
            "KHAI_DR_DRILL_REPORT_PATH": self.report,
        }
        conn = connect(self.backup)
        init_db(conn)
        append_audit(
            conn,
            actor="test",
            role="admin",
            action="dr_fixture",
            resource_type="test",
            resource_id="backup",
            region_code="SG",
        )
        conn.commit()
        conn.close()
        self.backup_sha = hashlib.sha256(Path(self.backup).read_bytes()).hexdigest()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _drill_args(self, source: str | None = None, target: str | None = None, report: str | None = None):
        return argparse.Namespace(
            source=source or self.backup,
            target=target or self.drill_db,
            report=report or self.report,
            backup_created_at=None,
        )

    def test_drill_restore_is_verified_auditable_and_readiness_reflects_it(self):
        with patch.dict(os.environ, self.env, clear=False):
            # Before a drill: honest "not_yet_evidenced" posture with explicit checks.
            initial = load_config()
            pre = evaluate_dr_readiness(initial)
            self.assertEqual(pre["evidence_gap"]["status"], "not_yet_evidenced")
            self.assertTrue(pre["targets"]["configured"])
            self.assertEqual({c["id"] for c in pre["checks"]}, {
                "dr_targets_configured", "dr_restore_drill_recorded", "dr_rpo_met", "dr_rto_met"
            })
            self.assertEqual(cmd_dr_readiness(argparse.Namespace(report=None)), 2)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cmd_drill_restore(self._drill_args())
            self.assertEqual(rc, 0, buf.getvalue())
            report = json.loads(Path(self.report).read_text(encoding="utf-8"))
            self.assertTrue(report["ok"])
            self.assertEqual(report["kind"], "khai_restore_drill_report_v1")
            self.assertEqual(report["integrity_check"], "ok")
            self.assertTrue(report["audit_chain_valid"])
            self.assertEqual(report["source_backup_sha256"], self.backup_sha)
            self.assertEqual(report["target_db_name"], Path(self.drill_db).name)
            self.assertIn("Not HA/failover/replication", report["limits"])

            # Source backup is untouched; drill DB carries a hash-chained drill audit entry.
            self.assertEqual(hashlib.sha256(Path(self.backup).read_bytes()).hexdigest(), self.backup_sha)
            conn = connect(self.drill_db)
            try:
                actions = [r[0] for r in conn.execute("SELECT action FROM audit_log ORDER BY id")]
                self.assertIn("dr_fixture", actions)
                self.assertIn("dr_restore_drill_completed", actions)
                self.assertTrue(verify_audit_chain(conn)["valid"])
            finally:
                conn.close()

            post = evaluate_dr_readiness(load_config())
            self.assertEqual(post["evidence_gap"]["status"], "evidenced")
            self.assertTrue(all(c["ok"] for c in post["checks"]))
            self.assertEqual(post["latest_drill"]["source_backup_sha256"], self.backup_sha)
            self.assertEqual(cmd_dr_readiness(argparse.Namespace(report=None)), 0)

    def test_drill_restore_rejects_invalid_sources_and_unsafe_target(self):
        bad = os.path.join(self.tmpdir.name, "garbage.db")
        Path(bad).write_bytes(b"not a sqlite database")
        with patch.dict(os.environ, self.env, clear=False):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(cmd_drill_restore(self._drill_args(source=bad)), 1)
                self.assertEqual(cmd_drill_restore(self._drill_args(target=self.backup)), 1)
                self.assertEqual(cmd_drill_restore(self._drill_args(source=os.path.join(self.tmpdir.name, "missing.db"))), 1)
        self.assertFalse(Path(self.report).exists())

    def test_readiness_endpoint_exposes_dr_evidence_with_rbac_and_no_secrets(self):
        app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": os.path.join(self.tmpdir.name, "ready.db"),
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "DR_RPO_MINUTES": 60,
            "DR_RTO_MINUTES": 30,
            "DR_DRILL_REPORT_PATH": self.report,
        })
        client = app.test_client()
        self.assertEqual(client.get("/api/admin/readiness").status_code, 401)
        admin_tok = client.post(
            "/api/auth/login", json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD}
        ).get_json()["token"]
        admin = {"Authorization": f"Bearer {admin_tok}"}
        r = client.get("/api/admin/readiness", headers=admin)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        ready = r.get_json()
        check_ids = {c["id"] for c in ready["readiness_checks"]}
        self.assertTrue({"dr_targets_configured", "dr_restore_drill_recorded", "dr_rpo_met", "dr_rto_met"} <= check_ids)
        self.assertIn("dr_readiness", ready)
        self.assertEqual(ready["dr_readiness"]["targets"], {"rpo_minutes": 60, "rto_minutes": 30, "configured": True})
        gap = next(g for g in ready["evidence_gaps"] if g["id"] == "ha_dr")
        self.assertEqual(gap["status"], "not_yet_evidenced")
        self.assertNotIn("JWT_SECRET", json.dumps(ready))
        self.assertNotIn("DATA_KEY", json.dumps(ready))


class EnterpriseIdentityTests(unittest.TestCase):
    """G-15/G-17: local auth fallback, session revocation, IGA hooks, scoped service identities."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": os.path.join(self.tmpdir.name, "identity.db"),
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "IDP_GROUP_ROLE_MAP": {"khai-admins": "admin", "khai-clinicians": "clinician"},
            "SERVICE_IDENTITY_TTL_MINUTES": 60,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str = "admin") -> str:
        res = self.client.post(
            "/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD}
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    def _auth(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _issue(self, admin: dict[str, str], name: str = "agent-runner", scopes=None, ttl: int = 60) -> dict:
        r = self.client.post(
            "/api/admin/identity/service-identities",
            headers=admin,
            json={"name": name, "scopes": scopes if scopes is not None else ["agents:run"], "ttl_minutes": ttl},
        )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        return r.get_json()

    def test_service_identity_is_scoped_expiring_hashed_and_audited(self):
        admin = self._auth(self._login())
        issued = self._issue(admin)
        token = issued["token"]
        self.assertTrue(token.startswith("khai_svc_"))
        self.assertEqual(issued["scopes"], ["agents:run"])

        # Plaintext token is never stored; only its SHA-256 digest is persisted.
        conn = connect(os.path.join(self.tmpdir.name, "identity.db"))
        try:
            row = conn.execute("SELECT * FROM service_identities WHERE name = ?", ("agent-runner",)).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["token_digest"], hashlib.sha256(token.encode("utf-8")).hexdigest())
            self.assertNotIn(token, json.dumps(dict(row)))
        finally:
            conn.close()

        listed = self.client.get("/api/admin/identity/service-identities", headers=admin).get_json()
        self.assertEqual(listed["allowed_scopes"], ["agents:run"])
        self.assertEqual(len(listed["service_identities"]), 1)
        self.assertNotIn("token", json.dumps(listed))
        self.assertNotIn("token_digest", json.dumps(listed))

        # Service token can sweep (draft proposals/tasks) but cannot reach human-authoritative APIs.
        sweep = self.client.post("/api/agents/sweep", headers=self._auth(token))
        self.assertEqual(sweep.status_code, 200, sweep.get_data(as_text=True))
        self.assertEqual(sweep.get_json()["actor"], "svc:agent-runner")
        self.assertEqual(sweep.get_json()["actor_role"], "service_identity")
        self.assertEqual(self.client.get("/api/admin/users", headers=self._auth(token)).status_code, 401)
        proposal = self.client.get("/api/dashboard", headers=admin).get_json()["proposals"][0]["proposal_uid"]
        self.assertEqual(
            self.client.post(
                f"/api/proposals/{proposal}/decision",
                headers=self._auth(token),
                json={"decision": "accepted", "rationale": "service attempt"},
            ).status_code,
            401,
        )

        audit = self.client.get("/api/audit", headers=admin).get_json()["audit"]
        self.assertIn("service_identity_issued", [a["action"] for a in audit])
        self.assertIn("service_identity_used", [a["action"] for a in audit])
        self.assertIn("svc:agent-runner", [a["actor"] for a in audit])

        # Revocation takes effect immediately, including for a previously valid token.
        revoke = self.client.post(
            f"/api/admin/identity/service-identities/{issued['id']}/revoke",
            headers=admin,
            json={"reason": "scheduled rotation"},
        )
        self.assertEqual(revoke.status_code, 200, revoke.get_data(as_text=True))
        self.assertEqual(self.client.post("/api/agents/sweep", headers=self._auth(token)).status_code, 401)
        self.assertEqual(self.client.post("/api/admin/identity/service-identities/99999/revoke", headers=admin).status_code, 404)

    def test_service_identity_rejects_expiry_and_unknown_scope(self):
        admin = self._auth(self._login())
        issued = self._issue(admin, name="expired-runner")
        token = issued["token"]
        conn = connect(os.path.join(self.tmpdir.name, "identity.db"))
        try:
            conn.execute("UPDATE service_identities SET expires_at = '2020-01-01T00:00:00Z' WHERE id = ?", (issued["id"],))
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(self.client.post("/api/agents/sweep", headers=self._auth(token)).status_code, 401)

        bad_scope = self._issue(admin, name="wrong-scope")
        conn = connect(os.path.join(self.tmpdir.name, "identity.db"))
        try:
            conn.execute("UPDATE service_identities SET scopes_json = '[\"read:evidence\"]' WHERE id = ?", (bad_scope["id"],))
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(self.client.post("/api/agents/sweep", headers=self._auth(bad_scope["token"])).status_code, 401)
        self.assertEqual(self.client.post("/api/agents/sweep", headers=self._auth("khai_svc_bogus")).status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/admin/identity/service-identities",
                headers=admin,
                json={"name": "bad", "scopes": ["prescribe"], "ttl_minutes": 60},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/admin/identity/service-identities",
                headers=admin,
                json={"name": "too-long", "scopes": ["agents:run"], "ttl_minutes": 9999},
            ).status_code,
            400,
        )

    def test_staff_jwt_session_revocation_preserves_local_fallback(self):
        admin = self._auth(self._login())
        token1 = admin["Authorization"][7:]
        r = self.client.post(
            "/api/admin/identity/revoke-sessions",
            headers=admin,
            json={"username": "admin", "reason": "offboarding"},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["affected_users"], 1)
        stale = self.client.get("/api/admin/users", headers=admin)
        self.assertEqual(stale.status_code, 401)
        self.assertEqual(stale.get_json()["error"], "session_revoked")

        token2 = self._login()
        self.assertEqual(self.client.get("/api/admin/users", headers=self._auth(token2)).status_code, 200)
        self.assertEqual(
            self.client.post("/api/admin/identity/revoke-sessions", headers=self._auth(token2), json={}).status_code,
            400,
        )

    def test_idp_provisioning_group_mapping_and_deprovisioning(self):
        admin = self._auth(self._login())
        r = self.client.post(
            "/api/admin/identity/provision",
            headers=admin,
            json={
                "external_id": "idp-ext-98765",
                "username": "idp.nurse",
                "display_name": "IdP Nurse",
                "groups": ["khai-clinicians"],
                "department": "Ward 3",
            },
        )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["role"], "clinician")
        self.assertEqual(r.get_json()["action"], "idp_user_provisioned")

        conn = connect(os.path.join(self.tmpdir.name, "identity.db"))
        try:
            row = conn.execute("SELECT * FROM users WHERE username = ?", ("idp.nurse",)).fetchone()
            self.assertEqual(row["identity_provider"], "oidc")
            self.assertNotEqual(row["external_id_hash"], "idp-ext-98765")
            self.assertEqual(row["password_hash"], "idp_managed_no_local_password")
            self.assertEqual(row["token_version"], 1)
        finally:
            conn.close()

        # IdP-managed accounts cannot use local passwords; a valid mapped JWT works.
        self.assertEqual(
            self.client.post("/api/auth/login", json={"username": "idp.nurse", "password": DEFAULT_STAFF_PASSWORD}).status_code,
            401,
        )
        from khai_hospital.security import issue_jwt
        idp_jwt = issue_jwt(
            {"username": "idp.nurse", "display_name": "IdP Nurse", "role": "clinician", "department": "Ward 3", "token_version": 1},
            "test-jwt-secret-for-unit-tests-only-32bytes",
        )
        self.assertEqual(self.client.get("/api/dashboard", headers=self._auth(idp_jwt)).status_code, 200)

        # Role conflicts with IdP group mapping are refused (no client privilege escalation).
        conflict = self.client.post(
            "/api/admin/identity/provision",
            headers=admin,
            json={"external_id": "idp-ext-98765", "username": "idp.nurse", "display_name": "IdP Nurse", "role": "admin", "groups": ["khai-clinicians"]},
        )
        self.assertEqual(conflict.status_code, 400)

        dep = self.client.post(
            "/api/admin/identity/deprovision",
            headers=admin,
            json={"username": "idp.nurse", "reason": "JML leaver"},
        )
        self.assertEqual(dep.status_code, 200, dep.get_data(as_text=True))
        self.assertTrue(dep.get_json()["sessions_revoked"])
        self.assertEqual(self.client.get("/api/dashboard", headers=self._auth(idp_jwt)).status_code, 401)
        self.assertEqual(self.client.post("/api/admin/identity/deprovision", headers=admin, json={"username": "missing"}).status_code, 400)

    def test_identity_evidence_readiness_rbac_and_iga_csv_are_honest_and_phi_free(self):
        self.assertEqual(self.client.get("/api/admin/identity/evidence").status_code, 401)
        coord = self._auth(self._login("coord.lin"))
        self.assertEqual(self.client.get("/api/admin/identity/evidence", headers=coord).status_code, 403)
        admin = self._auth(self._login())
        ev = self.client.get("/api/admin/identity/evidence", headers=admin).get_json()
        self.assertTrue(ev["local_auth_intact"])
        self.assertEqual(ev["service_identities"]["allowed_scopes"], ["agents:run"])
        self.assertIn("No OIDC/SAML federation", ev["limits"])

        self._issue(admin)
        csv_res = self.client.get("/api/admin/identity/audit.csv", headers=admin)
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("text/csv", csv_res.headers.get("Content-Type", ""))
        body = csv_res.get_data(as_text=True)
        self.assertTrue(body.startswith("at,actor,role,action,resource_type,resource_id,region_code"))
        self.assertIn("service_identity_issued", body)
        self.assertNotIn("khai_svc_", body)
        self.assertNotIn("SGP01", body)
        self.assertNotIn("pbkdf2_sha256", body)

        # Even with planning flags enabled, sso_scim is never claimed as evidenced.
        app2 = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": os.path.join(self.tmpdir.name, "identity2.db"),
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "SSO_ENABLED": True,
            "SSO_PROVIDER": "oidc",
            "SSO_ISSUER": "https://idp.example",
            "SSO_CLIENT_ID": "khai-app",
            "MFA_REQUIRED": True,
            "SCIM_ENABLED": True,
            "IDP_GROUP_ROLE_MAP": {"khai-admins": "admin"},
        })
        c2 = app2.test_client()
        tok = c2.post("/api/auth/login", json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD}).get_json()["token"]
        ready = c2.get("/api/admin/readiness", headers=self._auth(tok)).get_json()
        self.assertIn("enterprise_identity", ready)
        check_ids = {c["id"] for c in ready["readiness_checks"]}
        self.assertTrue({
            "identity_local_auth_available", "identity_session_revocation",
            "identity_service_scopes", "identity_idp_config_honest",
        } <= check_ids)
        gap = next(g for g in ready["evidence_gaps"] if g["id"] == "sso_scim")
        self.assertEqual(gap["status"], "not_yet_evidenced")
        self.assertIn("No OIDC/SAML", ready["enterprise_identity"]["limits"])
        payload = json.dumps(ready)
        self.assertNotIn("JWT_SECRET", payload)
        self.assertNotIn("DATA_KEY", payload)


class SmarterAppointmentSlotTests(unittest.TestCase):
    """Conflict-aware suggested slots + one-tap patient confirmation (no autonomous booking)."""

    def setUp(self):
        HospitalOSTestCase.setUp(self)

    def tearDown(self):
        HospitalOSTestCase.tearDown(self)

    def _login(self, username: str) -> str:
        res = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": DEFAULT_STAFF_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    def _portal_headers(self):
        demo = self.client.get("/api/portal/meta").get_json()["demo"]
        res = self.client.post("/api/portal/login", json={"access_code": demo["access_code"], "pin": demo["pin"]})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return {"Authorization": f"Bearer {res.get_json()['token']}"}

    @staticmethod
    def _weekday_after(days: int) -> str:
        day = date.today() + timedelta(days=days)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        return day.isoformat()

    def test_suggestions_are_read_only_scoped_and_conflict_aware(self):
        portal = self._portal_headers()
        staff = {"Authorization": f"Bearer {self._login('admin')}"}
        self.assertEqual(self.client.get("/api/portal/appointments/suggestions").status_code, 401)
        self.assertEqual(self.client.get("/api/portal/appointments/suggestions", headers=staff).status_code, 401)
        self.assertEqual(self.client.get("/api/portal/appointments/suggestions?requested_for=2020-01-01", headers=portal).status_code, 400)
        self.assertEqual(self.client.get("/api/portal/appointments/suggestions?window=telepathy", headers=portal).status_code, 400)

        target_day = self._weekday_after(6)
        res = self.client.get(
            f"/api/portal/appointments/suggestions?requested_for={target_day}&window=morning",
            headers=portal,
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        data = res.get_json()
        self.assertGreaterEqual(len(data["suggested_slots"]), 2)
        self.assertIn("not a live hospital EMR calendar", data["availability_basis"])
        self.assertIn("until you explicitly confirm", data["note"].lower())
        slots = data["suggested_slots"]
        self.assertTrue(all(s["suggested_for"].startswith(target_day + "T") for s in slots))
        self.assertTrue(all(s["booked"] + s["pending"] < 3 for s in slots))
        self.assertTrue(all(s["suggested_end_hour"] for s in slots))
        # Read-only preview never creates a request or a follow-up.
        self.assertEqual(self.client.get("/api/portal/summary", headers=portal).get_json()["requests"], [])

        saturated = slots[0]["suggested_for"]
        conn = connect(self.db_path)
        try:
            for idx in range(3):
                conn.execute(
                    """INSERT INTO followups
                       (followup_uid, code, channel, followup_type, scheduled_for, status, clinician, summary, messages_json, created_at)
                       VALUES (?, 'SGP01', 'in_person', 'appointment_request', ?, 'scheduled', 'admin', 'capacity test', '[]', ?)""",
                    (f"FUP-CAP{idx}", saturated, "2026-01-01T00:00:00Z"),
                )
            conn.commit()
        finally:
            conn.close()
        again = self.client.get(
            f"/api/portal/appointments/suggestions?requested_for={target_day}&window=morning",
            headers=portal,
        ).get_json()
        self.assertNotIn(saturated, [s["suggested_for"] for s in again["suggested_slots"]])

    def test_choose_offered_slot_and_confirm_in_one_tap(self):
        portal = self._portal_headers()
        staff = {"Authorization": f"Bearer {self._login('admin')}"}
        target_day = self._weekday_after(7)
        offered = self.client.get(
            f"/api/portal/appointments/suggestions?requested_for={target_day}&window=afternoon",
            headers=portal,
        ).get_json()["suggested_slots"]
        chosen = offered[1]["suggested_for"] if len(offered) > 1 else offered[0]["suggested_for"]

        # Arbitrary/forged slots are refused; only offered, capacity-checked slots are accepted.
        forged = self.client.post(
            "/api/portal/appointments",
            headers=portal,
            json={"requested_for": target_day, "preferred_window": "afternoon", "reason": "Review", "suggested_for": "2099-01-01T09:00:00Z"},
        )
        self.assertEqual(forged.status_code, 409)
        self.assertEqual(forged.get_json()["error"], "slot_unavailable")
        self.assertTrue(forged.get_json()["available_slots"])

        created = self.client.post(
            "/api/portal/appointments",
            headers=portal,
            json={"requested_for": target_day, "preferred_window": "afternoon", "reason": "Review", "suggested_for": chosen},
        )
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        appt = created.get_json()
        self.assertEqual(appt["status"], "submitted")
        self.assertEqual(appt["suggested_slot"]["suggested_for"], chosen)
        self.assertIn("no appointment is booked", appt["message"].lower())
        followups_before = self.client.get("/api/followups", headers=staff).get_json()["followups"]
        self.assertFalse(any(f["scheduled_for"] == chosen for f in followups_before))

        # One explicit patient tap books exactly the displayed slot.
        confirmed = self.client.post(
            f"/api/portal/appointments/{appt['request_uid']}/confirm",
            headers=portal,
            json={},
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.get_data(as_text=True))
        self.assertEqual(confirmed.get_json()["status"], "scheduled")
        self.assertEqual(confirmed.get_json()["scheduled_for"], chosen)
        summary = self.client.get("/api/portal/summary", headers=portal).get_json()
        req = next(r for r in summary["requests"] if r["request_uid"] == appt["request_uid"])
        self.assertEqual(req["confirmed_by_role"], "patient")
        self.assertTrue(req["confirmed_at"])
        self.assertTrue(any(f["scheduled_for"] == chosen for f in self.client.get("/api/followups", headers=staff).get_json()["followups"]))
        audit = self.client.get("/api/audit", headers=staff).get_json()["audit"]
        self.assertTrue(any(a["action"] == "patient_appointment_confirmed" and a["resource_id"] == appt["request_uid"] for a in audit))

    def test_stale_suggestion_requires_fresh_explicit_confirmation(self):
        portal = self._portal_headers()
        staff = {"Authorization": f"Bearer {self._login('admin')}"}
        target_day = self._weekday_after(8)
        created = self.client.post(
            "/api/portal/appointments",
            headers=portal,
            json={"requested_for": target_day, "preferred_window": "morning", "reason": "Follow-up"},
        )
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        appt = created.get_json()
        original = appt["suggested_slot"]["suggested_for"]

        # Simulate a suggestion that went stale before the patient tapped confirm.
        conn = connect(self.db_path)
        try:
            conn.execute(
                "UPDATE patient_requests SET suggested_for = '2020-01-01T10:00:00Z' WHERE request_uid = ?",
                (appt["request_uid"],),
            )
            conn.commit()
        finally:
            conn.close()
        stale = self.client.post(
            f"/api/portal/appointments/{appt['request_uid']}/confirm",
            headers=portal,
            json={},
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.get_json()["error"], "slot_unavailable")
        fresh = stale.get_json()["suggested_slot"]
        self.assertNotEqual(fresh["suggested_for"], "2020-01-01T10:00:00Z")
        self.assertGreater(fresh["suggested_for"], "2020-01-01")
        self.assertFalse(any(f["scheduled_for"] == "2020-01-01T10:00:00Z" for f in self.client.get("/api/followups", headers=staff).get_json()["followups"]))
        audit = self.client.get("/api/audit", headers=staff).get_json()["audit"]
        self.assertTrue(any(a["action"] == "patient_appointment_slot_resuggested" and a["resource_id"] == appt["request_uid"] for a in audit))

        # Nothing was booked on the stale request; a fresh tap confirms the new slot.
        reconfirm = self.client.post(
            f"/api/portal/appointments/{appt['request_uid']}/confirm",
            headers=portal,
            json={},
        )
        self.assertEqual(reconfirm.status_code, 200, reconfirm.get_data(as_text=True))
        self.assertEqual(reconfirm.get_json()["scheduled_for"], fresh["suggested_for"])

    def test_conflicted_suggestion_is_not_silently_substituted(self):
        portal = self._portal_headers()
        staff = {"Authorization": f"Bearer {self._login('admin')}"}
        target_day = self._weekday_after(9)
        created = self.client.post(
            "/api/portal/appointments",
            headers=portal,
            json={"requested_for": target_day, "preferred_window": "morning", "reason": "Review"},
        )
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        appt = created.get_json()
        slot = appt["suggested_slot"]["suggested_for"]

        conn = connect(self.db_path)
        try:
            for idx in range(3):
                conn.execute(
                    """INSERT INTO followups
                       (followup_uid, code, channel, followup_type, scheduled_for, status, clinician, summary, messages_json, created_at)
                       VALUES (?, 'SGP01', 'in_person', 'appointment_request', ?, 'scheduled', 'admin', 'capacity test', '[]', ?)""",
                    (f"FUP-CONF{idx}", slot, "2026-01-01T00:00:00Z"),
                )
            conn.commit()
        finally:
            conn.close()

        blocked = self.client.post(
            f"/api/portal/appointments/{appt['request_uid']}/confirm",
            headers=portal,
            json={},
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.get_json()["error"], "slot_unavailable")
        self.assertNotEqual(blocked.get_json()["suggested_slot"]["suggested_for"], slot)
        self.assertEqual(
            self.client.get("/api/portal/summary", headers=portal).get_json()["requests"][0]["status"],
            "submitted",
        )
        self.assertFalse(any(f["scheduled_for"] == slot and "capacity test" not in f["summary"] for f in self.client.get("/api/followups", headers=staff).get_json()["followups"]))


class ShadowModeTests(unittest.TestCase):
    """N-05 observe-only deployment: strict read-only clinical DB + isolated shadow queue."""

    def setUp(self):
        HospitalOSTestCase.setUp(self)

    def tearDown(self):
        HospitalOSTestCase.tearDown(self)

    def _login(self, username: str) -> str:
        res = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": DEFAULT_STAFF_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _shadow_app(self):
        from khai_hospital import create_app

        shadow_db = os.path.join(self.tmpdir.name, "khai_shadow.db")
        app = create_app(
            {
                "DATA_DIR": self.tmpdir.name,
                "DB_PATH": self.db_path,
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
                "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": False,
                "SHADOW_MODE": True,
                "SHADOW_DB_PATH": shadow_db,
            }
        )
        return app, app.test_client(), shadow_db

    def test_shadow_sweep_is_read_only_and_queues_non_phi_proposals(self):
        from khai_hospital.shadow import sha256_source_db

        # Seed a normal appliance first, then switch the same DB into shadow mode.
        admin = self._auth(self._login("admin"))
        self.assertEqual(self.client.post("/api/agents/sweep", headers=admin).status_code, 200)
        conn = connect(self.db_path)
        try:
            before_counts = {
                t: conn.execute(f"SELECT COUNT(*) AS c FROM {t}").fetchone()["c"]
                for t in ("agent_proposals", "review_tasks", "followups", "med_discrepancies", "mdt_cases", "audit_log")
            }
        finally:
            conn.close()

        app, shadow_client, shadow_db = self._shadow_app()
        self.assertEqual(shadow_client.get("/api/shadow/status").status_code, 401)
        tok = self._auth(
            shadow_client.post(
                "/api/auth/login",
                json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD},
            ).get_json()["token"]
        )
        status = shadow_client.get("/api/shadow/status", headers=tok).get_json()
        self.assertTrue(status["active"])
        self.assertEqual(status["clinical_actions_total"], 0)
        self.assertTrue(status["queue_phi_free"])

        pre_sweep_hash = sha256_source_db(self.db_path)
        sweep = shadow_client.post("/api/shadow/sweep", headers=tok)
        self.assertEqual(sweep.status_code, 200, sweep.get_data(as_text=True))
        shadow = sweep.get_json()["shadow"]
        self.assertGreaterEqual(shadow["proposals_created"], 1)
        self.assertEqual(shadow["clinical_actions"], 0)
        self.assertTrue(shadow["source_db_unchanged"])
        self.assertEqual(shadow["source_db_sha256"], pre_sweep_hash)
        self.assertEqual(sha256_source_db(self.db_path), pre_sweep_hash)

        conn = connect(self.db_path)
        try:
            after_counts = {
                t: conn.execute(f"SELECT COUNT(*) AS c FROM {t}").fetchone()["c"]
                for t in before_counts
            }
        finally:
            conn.close()
        self.assertEqual(after_counts, before_counts)

        queue = shadow_client.get("/api/shadow/proposals", headers=tok).get_json()["proposals"]
        self.assertEqual(len(queue), shadow["proposals_created"])
        with open(shadow_db, "rb") as f:
            raw = f.read().decode("utf-8", errors="ignore")
        for code in ("SGP01", "CHN02", "AUS03", "IND04"):
            self.assertNotIn(code, raw)
        self.assertTrue(all(p["suggested_action"] == "human_review_required" for p in queue))
        self.assertTrue(all(p["evidence"]["phi_free"] for p in queue))
        chain = shadow_client.get("/api/shadow/audit/verify", headers=tok).get_json()
        self.assertTrue(chain["valid"])
        self.assertGreaterEqual(chain["checked"], 2)

    def test_shadow_mode_blocks_clinical_writes_and_records_human_override_data(self):
        _app, shadow_client, _shadow_db = self._shadow_app()
        tok = self._auth(
            shadow_client.post(
                "/api/auth/login",
                json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD},
            ).get_json()["token"]
        )
        for method, path, payload in [
            ("post", "/api/agents/sweep", {}),
            ("post", "/api/hl7/ingest", {"payload": "MSH|^~\\&|X|Y|Z|W|20260101||ADT^A01|1|P|2.5"}),
            ("post", "/api/portal/appointments", {"reason": "Review"}),
            ("post", "/api/patients", {"code": "NEW01"}),
            ("post", "/api/medications/dispense", {}),
            ("put", "/api/patients/SGP01/consent", {}),
            ("delete", "/api/audit", None),
        ]:
            fn = getattr(shadow_client, method)
            res = fn(path, headers=tok, json=payload) if payload is not None else fn(path, headers=tok)
            self.assertEqual(res.status_code, 403, (path, res.get_data(as_text=True)))
            self.assertEqual(res.get_json()["error"], "shadow_mode_read_only")

        self.assertEqual(shadow_client.get("/api/dashboard", headers=tok).status_code, 200)
        self.assertEqual(shadow_client.post("/api/shadow/sweep", headers=tok).status_code, 200)
        prop_id = shadow_client.get("/api/shadow/proposals", headers=tok).get_json()["proposals"][0]["proposal_uid"]
        bad = shadow_client.post(
            f"/api/shadow/proposals/{prop_id}/review",
            headers=tok,
            json={"decision": "accepted", "rationale": "short"},
        )
        self.assertEqual(bad.status_code, 400)
        ok = shadow_client.post(
            f"/api/shadow/proposals/{prop_id}/review",
            headers=tok,
            json={"decision": "rejected", "rationale": "Human reviewer disagreed with observation."},
        )
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        self.assertEqual(ok.get_json()["clinical_actions"], 0)
        again = shadow_client.post(
            f"/api/shadow/proposals/{prop_id}/review",
            headers=tok,
            json={"decision": "accepted", "rationale": "Second review attempt should fail."},
        )
        self.assertEqual(again.status_code, 409)
        ev = shadow_client.get("/api/shadow/status", headers=tok).get_json()
        self.assertEqual(ev["acceptance_and_override_data"]["rejected"], 1)
        self.assertTrue(ev["audit_chain"]["valid"])
        self.assertEqual(ev["clinical_actions_total"], 0)

    def test_readiness_exposes_honest_shadow_mode_section(self):
        admin = self._auth(self._login("admin"))
        ready = self.client.get("/api/admin/readiness", headers=admin).get_json()
        self.assertIn("shadow_mode", ready)
        self.assertFalse(ready["shadow_mode"]["active"])
        self.assertEqual(ready["shadow_mode"]["clinical_actions_total"], 0)
        self.assertTrue(ready["shadow_mode"]["queue_phi_free"])


class MultiSiteTenancyTests(unittest.TestCase):
    """G-16: hierarchy, explicit site scopes, PHI-free chain rollup, honest caveats."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "tenancy.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "IDP_GROUP_ROLE_MAP": {"khai-admins": "admin", "khai-clinicians": "clinician"},
            "IDP_GROUP_SITE_MAP": {"sg-site": "SITE-SG", "cn-site": "SITE-CN"},
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str = "admin") -> str:
        res = self.client.post(
            "/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD}
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str, site: str | None = None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {token}"}
        if site:
            headers["X-Site-Code"] = site
        return headers

    def test_hierarchy_scopes_and_site_filtered_clinical_views(self):
        admin = self._auth(self._login("admin"))
        hierarchy = self.client.get("/api/admin/tenancy/hierarchy", headers=admin)
        self.assertEqual(hierarchy.status_code, 200)
        orgs = hierarchy.get_json()["orgs"]
        self.assertEqual(len(orgs), 1)
        sites = {s["site_code"]: s for s in orgs[0]["sites"]}
        self.assertIn("SITE-SG", sites)
        self.assertIn("SITE-CN", sites)
        self.assertTrue(all(sites[code]["wards"] for code in ("SITE-SG", "SITE-CN", "SITE-AU", "SITE-IN")))

        all_patients = self.client.get("/api/patients", headers=admin).get_json()["patients"]
        self.assertEqual({p["code"] for p in all_patients}, {"SGP01", "CHN02", "AUS03", "IND04"})
        self.assertTrue(all(p["site_code"] == "SITE-SG" for p in all_patients if p["code"] == "SGP01"))

        # Narrow coordinator scope to a single site (SG).
        assign = self.client.post(
            "/api/admin/tenancy/scope",
            headers=admin,
            json={"username": "coord.lin", "site_codes": ["SITE-SG"]},
        )
        self.assertEqual(assign.status_code, 200, assign.get_data(as_text=True))
        coord = self._auth(self._login("coord.lin"))
        sg_patients = self.client.get("/api/patients", headers=coord).get_json()["patients"]
        self.assertEqual([p["code"] for p in sg_patients], ["SGP01"])
        dash = self.client.get("/api/dashboard", headers=coord).get_json()
        self.assertEqual(dash["actor_sites"], ["SITE-SG"])
        self.assertEqual(dash["metrics"]["patients_total"], 1)
        self.assertEqual(dash["selected_site"], None)  # union of assigned sites unless selected

        # Out-of-scope explicit selection and URL patient code fail closed.
        forbidden_site = self.client.get("/api/patients", headers=self._auth(coord["Authorization"].split()[1], "SITE-CN"))
        self.assertEqual(forbidden_site.status_code, 403)
        self.assertEqual(forbidden_site.get_json()["error"], "site_forbidden")
        self.assertEqual(self.client.get("/api/patients/CHN02", headers=coord).status_code, 404)
        self.assertEqual(self.client.get("/fhir/Patient/CHN02/$everything", headers=coord).status_code, 404)

        # Site-scoped sweep drafts proposals only for in-scope patients.
        sweep = self.client.post("/api/agents/sweep", headers=coord)
        self.assertEqual(sweep.status_code, 200, sweep.get_data(as_text=True))
        self.assertEqual(sweep.get_json()["site_scope"], ["SITE-SG"])
        props = self.client.get("/api/dashboard", headers=coord).get_json()["proposals"]
        self.assertTrue(all(p["code"] == "SGP01" for p in props))
        self.assertEqual(self.client.post("/api/agents/sweep", headers=admin).status_code, 200)
        cross_site_prop = next(
            p["proposal_uid"] for p in self.client.get("/api/dashboard", headers=admin).get_json()["proposals"]
            if p["code"] != "SGP01"
        )
        scoped_clinician = self.client.post(
            "/api/admin/tenancy/scope", headers=admin,
            json={"username": "dr.chen", "site_codes": ["SITE-SG"]},
        )
        self.assertEqual(scoped_clinician.status_code, 200)
        clin = self._auth(self._login("dr.chen"))
        decision = self.client.post(
            f"/api/proposals/{cross_site_prop}/decision", headers=clin,
            json={"decision": "accepted", "rationale": "Should be blocked by site scope"},
        )
        self.assertEqual(decision.status_code, 404)
        self.assertEqual(decision.get_json()["error"], "not_found")

    def test_chain_rollup_is_phi_free_and_hierarchy_admin_endpoints_audited(self):
        admin = self._auth(self._login("admin"))
        rollup = self.client.get("/api/admin/tenancy/rollup", headers=admin)
        self.assertEqual(rollup.status_code, 200, rollup.get_data(as_text=True))
        data = rollup.get_json()
        self.assertTrue(data["phi_free"])
        self.assertEqual(data["chain_totals"]["sites_visible"], 5)
        self.assertEqual(data["chain_totals"]["patients_total"], 4)
        raw = json.dumps(data)
        for code in ("SGP01", "CHN02", "AUS03", "IND04"):
            self.assertNotIn(code, raw)
        self.assertIn("not cryptographic tenant isolation", data["caveats"][0])

        created = self.client.post(
            "/api/admin/tenancy/sites", headers=admin,
            json={"site_code": "SITE-SEA-02", "org_code": "CHAIN-DEFAULT", "name": "Second SG Site", "region_code": "SG"},
        )
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        dup = self.client.post(
            "/api/admin/tenancy/sites", headers=admin,
            json={"site_code": "SITE-SEA-02", "org_code": "CHAIN-DEFAULT", "name": "Duplicate", "region_code": "SG"},
        )
        self.assertEqual(dup.status_code, 409)
        audit = self.client.get("/api/audit", headers=admin).get_json()["audit"]
        self.assertIn("tenant_site_created", {a["action"] for a in audit})
        self.assertIn("chain_rollup_viewed", {a["action"] for a in audit})

        ev = self.client.get("/api/admin/tenancy/evidence", headers=admin).get_json()
        self.assertTrue(ev["all_checks_ok"])
        self.assertIn("not cryptographic tenant isolation", ev["caveats"][0])
        ready = self.client.get("/api/admin/readiness", headers=admin).get_json()
        self.assertTrue(ready["tenancy"]["all_checks_ok"])
        self.assertEqual(ready["evidence_summary"], {"evidenced": 1, "not_yet_evidenced": 5})

    def test_service_identity_and_idp_group_site_scoping(self):
        admin = self._auth(self._login("admin"))
        svc = self.client.post(
            "/api/admin/identity/service-identities", headers=admin,
            json={
                "name": "sg-sweep-runner", "scopes": ["agents:run"], "ttl_minutes": 30,
                "site_codes": ["SITE-CN"],
            },
        )
        self.assertEqual(svc.status_code, 201, svc.get_data(as_text=True))
        self.assertEqual(svc.get_json()["site_codes"], ["SITE-CN"])
        svc_auth = {"Authorization": f"Bearer {svc.get_json()['token']}"}
        self.assertEqual(self.client.post("/api/agents/sweep", headers=svc_auth).status_code, 200)
        self.assertEqual(self.client.get("/api/patients/CHN02", headers=svc_auth).status_code, 401)
        bad_site = self.client.post(
            "/api/agents/sweep", headers=self._auth(svc.get_json()["token"], "SITE-SG")
        )
        self.assertEqual(bad_site.status_code, 403)
        self.assertEqual(bad_site.get_json()["error"], "site_forbidden")

        idp = self.client.post(
            "/api/admin/identity/provision", headers=admin,
            json={
                "external_id": "idp-site-user-1", "username": "idp.sg",
                "display_name": "Idp SG User", "groups": ["khai-clinicians", "sg-site"],
            },
        )
        self.assertIn(idp.status_code, (200, 201), idp.get_data(as_text=True))
        self.assertEqual(idp.get_json()["site_codes"], ["SITE-SG"])


class AssuranceAndHumanFactorsTests(unittest.TestCase):
    """G-19 control-to-evidence map and N-06 k-anonymised human-factors telemetry."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "assurance.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str = "admin") -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_control_evidence_map_is_rbac_protected_honest_and_secret_free(self):
        self.assertEqual(self.client.get("/api/admin/control-evidence-map").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        self.assertEqual(self.client.get("/api/admin/control-evidence-map", headers=clin).status_code, 403)
        admin = self._auth(self._login("admin"))
        res = self.client.get("/api/admin/control-evidence-map", headers=admin)
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        data = res.get_json()
        self.assertEqual(data["control_count"], len(data["controls"]))
        self.assertGreaterEqual(data["control_count"], 15)
        by_id = {c["id"]: c for c in data["controls"]}
        self.assertEqual(by_id["C-02"]["status"], "implemented_in_app")
        self.assertEqual(by_id["C-12"]["status"], "not_yet_evidenced")
        self.assertEqual(by_id["C-13"]["status"], "not_yet_evidenced")
        self.assertEqual(by_id["C-14"]["status"], "not_yet_evidenced")
        self.assertEqual(by_id["C-10"]["related_evidence_gap"]["status"], "evidenced")
        self.assertEqual(by_id["C-09"]["related_evidence_gap"]["status"], "not_yet_evidenced")
        self.assertIn("not independent assurance", data["notice"].lower())
        self.assertTrue(all(c.get("limitations") and c.get("evidence") for c in data["controls"]))
        body = json.dumps(data)
        self.assertNotIn("JWT_SECRET", body)
        self.assertNotIn("test-webhook-secret", body)
        ready = self.client.get("/api/admin/readiness", headers=admin).get_json()
        self.assertEqual(ready["control_evidence_map"]["control_count"], data["control_count"])

    def test_human_factors_telemetry_suppresses_small_cells_and_never_leaks_phi(self):
        self.assertEqual(self.client.get("/api/governance/human-factors").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        admin = self._auth(self._login("admin"))
        self.assertEqual(self.client.post("/api/agents/sweep", headers=admin).status_code, 200)
        pending = [
            p["proposal_uid"]
            for p in self.client.get("/api/dashboard", headers=admin).get_json()["proposals"]
            if p["decision"] == "pending"
        ]
        self.assertGreaterEqual(len(pending), 2)
        first = self.client.post(
            f"/api/proposals/{pending[0]}/decision", headers=clin,
            json={"decision": "accepted", "rationale": "Bedside review agrees with suggestion."},
        )
        self.assertEqual(first.status_code, 200, first.get_data(as_text=True))
        second = self.client.post(
            f"/api/proposals/{pending[1]}/decision", headers=clin,
            json={"decision": "rejected", "rationale": "Repeat readings normal after review."},
        )
        self.assertEqual(second.status_code, 200, second.get_data(as_text=True))

        small = self.client.get("/api/governance/human-factors", headers=clin)
        self.assertEqual(small.status_code, 200, small.get_data(as_text=True))
        s = small.get_json()
        self.assertTrue(s["phi_free"])
        self.assertEqual(s["decisions_total"], 2)
        self.assertEqual(s["acceptance_without_edit"], 1)
        self.assertEqual(s["override_count"], 1)
        self.assertIsNone(s["override_rate_pct"])  # cell < k=5 suppressed
        self.assertEqual(s["override_distribution_by_role"], {})
        self.assertGreaterEqual(s["suppressed_role_cells"], 1)
        self.assertEqual(s["individual_clinician_rows"], 0)
        self.assertFalse(s["used_for_performance_ranking"])
        raw = json.dumps(s)
        for token in ("SGP01", "CHN02", "dr.chen", "Bedside review", "Repeat readings"):
            self.assertNotIn(token, raw)

        # Add 6 more synthetic decisions to cross the k>=5 reporting threshold.
        conn = connect(self.db_path)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        for idx in range(6):
            uid = f"PROP-HF-{idx:02d}"
            created = (now - timedelta(minutes=30 + idx)).isoformat().replace("+00:00", "Z")
            decided = (now - timedelta(minutes=10 + idx)).isoformat().replace("+00:00", "Z")
            decision = "accepted" if idx < 4 else "edited"
            conn.execute(
                """INSERT INTO agent_proposals
                   (proposal_uid, code, agent_name, rule_version, category, priority, title,
                    rationale, evidence_json, confidence_note, decision, decided_by, decided_at, created_at)
                   VALUES (?, 'SGP01', 'hf-test-agent', 'v1', 'early_warning', 'high', 'Synthetic',
                           'Synthetic rationale', '[]', 'test', ?, ?, ?, ?)""",
                (uid, decision, f"individual-reviewer-{idx}", decided, created),
            )
            append_audit(
                conn, actor=f"individual-reviewer-{idx}", role="clinician",
                action=f"proposal_{decision}", resource_type="agent_proposal",
                resource_id=uid, region_code="SG", detail={"synthetic": True},
            )
        conn.commit()
        conn.close()

        full = self.client.get("/api/governance/human-factors", headers=admin).get_json()
        self.assertEqual(full["decisions_total"], 8)
        self.assertEqual(full["acceptance_without_edit"], 5)
        self.assertEqual(full["override_count"], 3)
        self.assertEqual(full["override_rate_pct"], 37.5)
        self.assertEqual(full["acceptance_without_edit_pct"], 62.5)
        self.assertEqual(full["override_distribution_by_role"], {"clinician": 8})
        self.assertIsNotNone(full["median_time_to_decision_minutes"])
        raw = json.dumps(full)
        for token in ("SGP01", "individual-reviewer-0", "dr.chen", "admin"):
            self.assertNotIn(token, raw)
        ready_gov = self.client.get("/api/admin/readiness", headers=admin).get_json()["clinical_governance"]
        self.assertEqual(ready_gov["human_factors"]["decisions_total"], 8)

    def test_g05_conflict_context_links_disclosures_and_engagements_to_decisions(self):
        from khai_hospital.security import verify_audit_chain
        from khai_hospital.stakeholder_hub import create_disclosure, create_engagement

        conn = connect(self.db_path)
        create_disclosure(
            conn, username="dr.chen", role="clinician", company_name="MedTech Demo Ltd",
            relationship_type="advisory", amount_range="under_5000_usd",
        )
        create_engagement(
            conn, company_name="MedTech Demo Ltd", clinician_username="dr.chen",
            requested_by="admin", purpose="education_session", subject="Device workflow briefing",
        )
        conn.close()

        admin = self._auth(self._login("admin"))
        clin = self._auth(self._login("dr.chen"))
        self.assertEqual(self.client.post("/api/agents/sweep", headers=admin).status_code, 200)
        pending = [
            p["proposal_uid"]
            for p in self.client.get("/api/dashboard", headers=admin).get_json()["proposals"]
            if p["decision"] == "pending"
        ]
        self.assertTrue(pending)
        uid = pending[0]
        res = self.client.post(
            f"/api/proposals/{uid}/decision", headers=clin,
            json={"decision": "accepted", "rationale": "Bedside review confirms suggestion."},
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        ctx = res.get_json()["review"]["conflict_context"]
        self.assertEqual(ctx["reviewer"], "dr.chen")
        self.assertEqual(ctx["disclosure_count"], 1)
        self.assertEqual(ctx["engagement_count"], 1)
        self.assertTrue(ctx["conflict_review_required"])
        self.assertIn("No automated recusal", ctx["notice"])
        self.assertEqual(ctx["active_disclosures"][0]["relationship_type"], "advisory")
        self.assertEqual(ctx["linked_engagements"][0]["purpose"], "education_session")

        conn = connect(self.db_path)
        chain = verify_audit_chain(conn)
        conn.close()
        self.assertEqual(chain["valid"], True)

        self.assertEqual(self.client.get(f"/api/governance/decision-conflicts/{uid}").status_code, 401)
        self.assertEqual(self.client.get(f"/api/governance/decision-conflicts/{uid}", headers=clin).status_code, 403)
        agenda = self.client.get(f"/api/governance/decision-conflicts/{uid}", headers=admin)
        self.assertEqual(agenda.status_code, 200, agenda.get_data(as_text=True))
        payload = agenda.get_json()
        self.assertEqual(payload["proposal_uid"], uid)
        self.assertEqual(payload["decision"], "accepted")
        self.assertEqual(payload["conflict_context"]["disclosure_count"], 1)
        body = json.dumps(payload)
        for forbidden in ("SGP01", "Bedside review confirms", "device_sync_token"):
            self.assertNotIn(forbidden, body)
        self.assertEqual(self.client.get("/api/governance/decision-conflicts/PROP-MISSING", headers=admin).status_code, 404)

    def test_poc_harness_is_pre_registered_phi_free_and_passing(self):
        from tools.poc_harness import PRE_REGISTERED_CASES, run_poc_harness

        report = run_poc_harness()
        self.assertEqual(report["status"], "pass", json.dumps(report))
        self.assertEqual(report["passed"], len(PRE_REGISTERED_CASES))
        self.assertEqual(report["failed"], 0)
        self.assertTrue(report["phi_free"])
        self.assertIn("Not a hospital POC", report["disclaimer"])
        self.assertEqual([c["id"] for c in report["cases"]], [c["id"] for c in PRE_REGISTERED_CASES])
        raw = json.dumps(report)
        for forbidden in ("SGP01", "CHN02", "JWT_SECRET", "246810"):
            self.assertNotIn(forbidden, raw)

    def test_g12_pilot_baseline_endline_snapshots_and_comparator_are_phi_free(self):
        self.assertEqual(self.client.get("/api/pilot/snapshots").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        admin = self._auth(self._login("admin"))
        self.assertEqual(self.client.get("/api/pilot/snapshots", headers=clin).status_code, 403)
        self.assertEqual(
            self.client.post("/api/pilot/snapshots", headers=admin, json={"label": "", "phase": "baseline"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post("/api/pilot/snapshots", headers=admin, json={"label": "x", "phase": "bogus"}).status_code,
            400,
        )

        base = self.client.post(
            "/api/pilot/snapshots",
            headers=admin,
            json={"label": "Week 1 baseline", "phase": "baseline", "note": "Pre-pilot"},
        )
        self.assertEqual(base.status_code, 201, base.get_data(as_text=True))
        b = base.get_json()["snapshot"]
        self.assertEqual(len(b["kpi_digest"]), 64)
        self.assertEqual(b["scope"], "appliance_wide")

        self.assertEqual(self.client.post("/api/agents/sweep", headers=admin).status_code, 200)
        end = self.client.post(
            "/api/pilot/snapshots", headers=admin, json={"label": "Week 4 endline", "phase": "endline"}
        )
        self.assertEqual(end.status_code, 201)
        e = end.get_json()["snapshot"]

        listed = self.client.get("/api/pilot/snapshots?phase=endline", headers=admin).get_json()["snapshots"]
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["snapshot_uid"], e["snapshot_uid"])
        self.assertEqual(
            self.client.get(f"/api/pilot/snapshots/{b['snapshot_uid']}", headers=admin).get_json()["kpi_digest"],
            b["kpi_digest"],
        )
        self.assertEqual(self.client.get("/api/pilot/snapshots/PSNAP-MISSING", headers=admin).status_code, 404)

        cmp_res = self.client.get(
            f"/api/pilot/snapshot-compare?baseline={b['snapshot_uid']}&endline={e['snapshot_uid']}",
            headers=admin,
        )
        self.assertEqual(cmp_res.status_code, 200, cmp_res.get_data(as_text=True))
        cmp_body = cmp_res.get_json()
        self.assertTrue(cmp_body["phi_free"])
        self.assertIn("Not a controlled study", cmp_body["notice"])
        for key, delta in cmp_body["deltas"].items():
            self.assertEqual(delta["delta"], round(float(delta["endline"]) - float(delta["baseline"]), 2))
        self.assertEqual(self.client.get("/api/pilot/snapshot-compare", headers=admin).status_code, 400)
        self.assertEqual(
            self.client.get("/api/pilot/snapshot-compare?baseline=PSNAP-MISSING&endline=" + e["snapshot_uid"], headers=admin).status_code,
            404,
        )

        csv_res = self.client.get(
            f"/api/pilot/baseline-endline.csv?baseline={b['snapshot_uid']}&endline={e['snapshot_uid']}",
            headers=admin,
        )
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("comparison_notice", csv_res.get_data(as_text=True))
        raw = json.dumps(cmp_body) + csv_res.get_data(as_text=True)
        for forbidden in ("SGP01", "CHN02", "dr.chen", "Pre-pilot"):
            self.assertNotIn(forbidden, raw)

        conn = connect(self.db_path)
        chain = verify_audit_chain(conn)
        conn.close()
        self.assertTrue(chain["valid"])

    def test_fhir_capability_statement_and_synthetic_conformance_fixtures_are_honest(self):
        from tools.validate_conformance_fixtures import run_fixture_validation

        res = self.client.get("/fhir/metadata")
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        cap = res.get_json()
        self.assertEqual(cap["resourceType"], "CapabilityStatement")
        self.assertEqual(cap["status"], "draft")
        self.assertTrue(cap["experimental"])
        self.assertEqual(cap["fhirVersion"], "4.0.1")
        self.assertIn("not certified", cap["title"])
        self.assertIn("not US Core STU 6.1", cap["implementation"]["description"])
        self.assertNotIn({"code": "search-type"}, cap["rest"][0]["resource"][0].get("interaction", []))

        report = run_fixture_validation()
        self.assertEqual(report["status"], "pass", json.dumps(report))
        self.assertEqual(report["passed"], 4)
        self.assertTrue(report["phi_free"])
        self.assertIn("Not US Core STU 6.1", report["notice"])
        raw = json.dumps(report)
        for forbidden in ("SYNTH-SG-001", "SYNTH-HL7-0001", "SYNTHETIC^PATIENT"):
            self.assertNotIn(forbidden, raw)


class ContinuityModeTests(unittest.TestCase):
    """N-08: operator-declared outage pause, PHI-free paper markers and human reconciliation."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "continuity.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str = "admin") -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_outage_pauses_writes_and_reconnect_requires_human_reconciliation(self):
        self.assertEqual(self.client.get("/api/continuity/status").status_code, 401)
        admin = self._auth(self._login("admin"))
        clin = self._auth(self._login("dr.chen"))
        coord = self._auth(self._login("coord.lin"))

        status = self.client.get("/api/continuity/status", headers=admin).get_json()
        self.assertFalse(status["outage_active"])
        self.assertEqual(status["clinical_actions_during_outage"], 0)

        self.assertEqual(
            self.client.post("/api/continuity/outage", headers=clin, json={"reason": "EMR link down"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/api/continuity/outage", headers=admin, json={"reason": "short"}).status_code,
            400,
        )
        declared = self.client.post(
            "/api/continuity/outage",
            headers=admin,
            json={"reason": "Gateway link to EMR down", "site_code": "SITE-SG-01"},
        )
        self.assertEqual(declared.status_code, 201, declared.get_data(as_text=True))
        outage_uid = declared.get_json()["outage"]["outage_uid"]
        self.assertTrue(outage_uid.startswith("OUT-"))
        self.assertEqual(
            self.client.post("/api/continuity/outage", headers=admin, json={"reason": "Another outage"}).status_code,
            409,
        )

        active = self.client.get("/api/continuity/status", headers=clin).get_json()
        self.assertTrue(active["outage_active"])
        self.assertEqual(active["outage"]["outage_uid"], outage_uid)
        self.assertEqual(active["clinical_actions_during_outage"], 0)

        # All mutating clinical endpoints are paused; reads and continuity bookkeeping work.
        blocked = self.client.post("/api/agents/sweep", headers=admin)
        self.assertEqual(blocked.status_code, 503, blocked.get_data(as_text=True))
        self.assertEqual(blocked.get_json()["error"], "continuity_outage_active")
        self.assertEqual(blocked.get_json()["clinical_actions"], 0)
        self.assertEqual(
            self.client.post("/api/pilot/snapshots", headers=admin, json={"label": "Blocked", "phase": "checkpoint"}).status_code,
            503,
        )
        self.assertEqual(self.client.get("/api/pilot/snapshots", headers=admin).status_code, 200)

        # Paper-fallback marker validation: RBAC, category, count and PHI guard.
        pharm = self._auth(self._login("pharm.tan"))
        self.assertEqual(
            self.client.post("/api/continuity/markers", headers=pharm, json={"outage_uid": outage_uid, "category": "paper_vitals_charting"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/api/continuity/markers", headers=clin, json={"outage_uid": outage_uid, "category": "bogus"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post("/api/continuity/markers", headers=clin, json={"outage_uid": outage_uid, "category": "paper_vitals_charting", "count": 0}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/continuity/markers",
                headers=clin,
                json={"outage_uid": outage_uid, "category": "paper_vitals_charting", "note": "Patient SGP01 seen"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/continuity/markers",
                headers=clin,
                json={"outage_uid": outage_uid, "category": "paper_vitals_charting", "note": "Ref 24681012"},
            ).status_code,
            400,
        )

        marker = self.client.post(
            "/api/continuity/markers",
            headers=clin,
            json={
                "outage_uid": outage_uid,
                "category": "paper_medication_administration",
                "count": 3,
                "note": "Ward round charted on paper",
            },
        )
        self.assertEqual(marker.status_code, 201, marker.get_data(as_text=True))
        marker_uid = marker.get_json()["marker"]["marker_uid"]
        self.assertEqual(marker.get_json()["marker"]["site_code"], "SITE-SG-01")
        self.assertEqual(marker.get_json()["marker"]["clinical_actions"], 0)

        second = self.client.post(
            "/api/continuity/markers",
            headers=coord,
            json={"outage_uid": outage_uid, "category": "paper_appointment_request", "count": 1},
        )
        self.assertEqual(second.status_code, 201)
        second_uid = second.get_json()["marker"]["marker_uid"]

        # Resolve is refused until every marker has an explicit human decision.
        self.assertEqual(
            self.client.post("/api/continuity/outage/" + outage_uid + "/resolve", headers=admin, json={"resolution_note": "Link restored"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f"/api/continuity/markers/{marker_uid}/reconcile",
                headers=coord,
                json={"outage_uid": outage_uid, "decision": "reconciled_human_review", "note": "ok"},
            ).status_code,
            400,
        )
        rec = self.client.post(
            f"/api/continuity/markers/{marker_uid}/reconcile",
            headers=coord,
            json={
                "outage_uid": outage_uid,
                "decision": "reconciled_human_review",
                "note": "Three paper doses checked against chart by nurse",
            },
        )
        self.assertEqual(rec.status_code, 200, rec.get_data(as_text=True))
        self.assertEqual(rec.get_json()["reconciliation"]["clinical_actions"], 0)
        self.assertEqual(
            self.client.post(
                f"/api/continuity/markers/{marker_uid}/reconcile",
                headers=coord,
                json={"outage_uid": outage_uid, "decision": "discarded_by_human", "note": "Duplicate entry removed"},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f"/api/continuity/markers/{second_uid}/reconcile",
                headers=admin,
                json={"outage_uid": outage_uid, "decision": "discarded_by_human", "note": "Duplicate paper request"},
            ).status_code,
            200,
        )

        report = self.client.get(f"/api/continuity/reconciliation/{outage_uid}", headers=coord).get_json()
        self.assertTrue(report["phi_free"])
        self.assertEqual(report["marker_counts"]["pending"], 0)
        self.assertEqual(report["marker_counts"]["reconciled_human_review"], 1)
        self.assertEqual(report["marker_counts"]["discarded_by_human"], 1)
        self.assertEqual(report["clinical_actions_auto_replayed"], 0)
        raw_report = json.dumps(report)
        self.assertNotIn("Ward round charted on paper", raw_report)
        self.assertNotIn("SGP01", raw_report)
        self.assertEqual(self.client.get("/api/continuity/reconciliation/OUT-MISSING", headers=coord).status_code, 404)
        self.assertEqual(self.client.get("/api/continuity/reconciliation/" + outage_uid, headers=clin).status_code, 403)

        resolved = self.client.post(
            "/api/continuity/outage/" + outage_uid + "/resolve",
            headers=admin,
            json={"resolution_note": "Gateway link restored and checked"},
        )
        self.assertEqual(resolved.status_code, 200, resolved.get_data(as_text=True))
        self.assertEqual(resolved.get_json()["outage"]["status"], "resolved")
        self.assertFalse(self.client.get("/api/continuity/status", headers=admin).get_json()["outage_active"])
        self.assertEqual(self.client.post("/api/agents/sweep", headers=admin).status_code, 200)

        # Readiness truth is unchanged: continuity bookkeeping is not HA/DR evidence.
        readiness = self.client.get("/api/admin/readiness", headers=admin).get_json()
        gaps = {g["id"]: g for g in readiness["evidence_gaps"]}
        self.assertEqual(gaps["ha_dr"]["status"], "not_yet_evidenced")

        conn = connect(self.db_path)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

    def test_shadow_mode_takes_precedence_over_continuity_writes(self):
        admin = self._auth(self._login("admin"))
        declared = self.client.post(
            "/api/continuity/outage", headers=admin, json={"reason": "Gateway link to EMR down"}
        )
        self.assertEqual(declared.status_code, 201)

        shadow_app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "SHADOW_MODE": True,
        })
        s_client = shadow_app.test_client()
        token = s_client.post("/api/auth/login", json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD}).get_json()["token"]
        s_headers = {"Authorization": f"Bearer {token}"}
        self.assertEqual(s_client.get("/api/continuity/status", headers=s_headers).status_code, 200)
        blocked = s_client.post(
            "/api/continuity/markers",
            headers=s_headers,
            json={"outage_uid": declared.get_json()["outage"]["outage_uid"], "category": "paper_vitals_charting"},
        )
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.get_json()["error"], "shadow_mode_read_only")


class LegacyEmrBackfillTests(unittest.TestCase):
    """G-09: versioned, PHI-header-rejecting, idempotent legacy-EMR backfill."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "legacy.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
        })
        self.client = self.app.test_client()
        self._conns = []

    def tearDown(self):
        for conn in self._conns:
            conn.close()
        self.tmpdir.cleanup()

    def _open_conn(self):
        conn = connect(self.db_path)
        self._conns.append(conn)
        return conn

    def _login(self, username: str = "admin") -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _write_csv(self, name: str, content: str) -> str:
        path = os.path.join(self.tmpdir.name, name)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
        return path

    def _counts(self):
        conn = connect(self.db_path)
        try:
            return {
                "patients": conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0],
                "observations": conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0],
                "ews": conn.execute("SELECT COUNT(*) FROM ews_assessments").fetchone()[0],
                "proposals": conn.execute("SELECT COUNT(*) FROM agent_proposals").fetchone()[0],
                "tasks": conn.execute("SELECT COUNT(*) FROM review_tasks").fetchone()[0],
                "batches": conn.execute("SELECT COUNT(*) FROM legacy_import_batches").fetchone()[0],
            }
        finally:
            conn.close()

    def test_mapping_preview_phi_header_rejection_and_idempotent_backfill(self):
        from khai_hospital.legacy_import import LegacyImportError, import_legacy_csv, preview_mapping

        preview = preview_mapping("legacy-emr-v1")
        self.assertEqual(preview["mapping_version"], "legacy-emr-v1")
        self.assertIn("participant_code", preview["required_columns"])
        self.assertIn("name", preview["forbidden_header_tokens"])
        with self.assertRaises(LegacyImportError) as ctx:
            preview_mapping("unknown-profile")
        self.assertEqual(ctx.exception.code, "unknown_mapping_version")

        conn = self._open_conn()
        before = self._counts()
        phi_csv = self._write_csv(
            "phi.csv",
            "participant_code,patient_name,observed_at,loinc_code,value_num,unit\n"
            "LGX01,Real Patient,2026-01-01,8480-6,120,mm[Hg]\n",
        )
        with self.assertRaises(LegacyImportError) as ctx:
            import_legacy_csv(conn, file_path=phi_csv, mapping_version="legacy-emr-v1")
        self.assertEqual(ctx.exception.code, "phi_columns_not_allowed")

        missing_csv = self._write_csv(
            "missing.csv",
            "participant_code,observed_at,loinc_code,value_num\n"
            "LGX01,2026-01-01,8480-6,120\n",
        )
        with self.assertRaises(LegacyImportError) as ctx:
            import_legacy_csv(conn, file_path=missing_csv, mapping_version="legacy-emr-v1")
        self.assertEqual(ctx.exception.code, "missing_required_columns")

        good_csv = self._write_csv(
            "good.csv",
            "participant_code,observed_at,loinc_code,value_num,unit,age_band,sex,ward_or_clinic,region_code\n"
            "LGX01,2026-01-01,8480-6,120,mm[Hg],50_59,female,Legacy Ward,SG\n"
            "LGX01,2026-01-02,8867-4,76,/min,50_59,female,Legacy Ward,SG\n"
            "SGP01,2026-01-03,8480-6,128,mm[Hg],60_69,male,Legacy Ward,SG\n",
        )
        dry = import_legacy_csv(conn, file_path=good_csv, mapping_version="legacy-emr-v1", source_label="HIS_EXPORT")
        self.assertEqual(dry["phase"], "dry_run")
        self.assertEqual(dry["would_insert_patients"], 1)
        self.assertEqual(dry["would_insert_observations"], 3)
        self.assertEqual(dry["clinical_actions"], 0)
        self.assertTrue(dry["phi_free"])
        self.assertTrue(dry["execute_required"])
        self.assertNotIn("LGX01", json.dumps(dry))
        self.assertEqual(self._counts(), before)

        applied = import_legacy_csv(
            conn,
            file_path=good_csv,
            mapping_version="legacy-emr-v1",
            source_label="HIS_EXPORT",
            operator="ops.alice",
            execute=True,
        )
        self.assertEqual(applied["phase"], "applied")
        self.assertEqual(applied["inserted_patients"], 1)
        self.assertEqual(applied["inserted_observations"], 3)
        self.assertEqual(applied["clinical_actions"], 0)
        self.assertTrue(applied["phi_free"])
        self.assertNotIn("LGX01", json.dumps(applied))
        after = self._counts()
        self.assertEqual(after["patients"], before["patients"] + 1)
        self.assertEqual(after["observations"], before["observations"] + 3)
        self.assertEqual(after["ews"], before["ews"])
        self.assertEqual(after["proposals"], before["proposals"])
        self.assertEqual(after["tasks"], before["tasks"])
        self.assertEqual(after["batches"], before["batches"] + 1)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

        # Re-running the same file is idempotent: zero new rows, all observations skipped.
        conn2 = self._open_conn()
        repeat = import_legacy_csv(
            conn2, file_path=good_csv, mapping_version="legacy-emr-v1", operator="ops.alice", execute=True
        )
        self.assertEqual(repeat["inserted_patients"], 0)
        self.assertEqual(repeat["inserted_observations"], 0)
        self.assertEqual(repeat["skipped"], 3)
        expected_after_repeat = dict(after, batches=after["batches"] + 1)
        self.assertEqual(self._counts(), expected_after_repeat)

        # Validation errors are reported in dry-run and block --execute entirely.
        bad_csv = self._write_csv(
            "bad.csv",
            "participant_code,observed_at,loinc_code,value_num,unit\n"
            "LGX02,2026-01-01,8480-6,120,mm[Hg]\n"
            "LGX03,not-a-date,8480-6,120,mm[Hg]\n",
        )
        conn3 = self._open_conn()
        bad_dry = import_legacy_csv(conn3, file_path=bad_csv, mapping_version="legacy-emr-v1")
        self.assertEqual(bad_dry["error_count"], 1)
        self.assertEqual(bad_dry["error_codes"], ["invalid_observed_at"])
        with self.assertRaises(LegacyImportError) as ctx:
            import_legacy_csv(conn3, file_path=bad_csv, mapping_version="legacy-emr-v1", execute=True)
        self.assertEqual(ctx.exception.code, "validation_errors")
        self.assertEqual(self._counts(), expected_after_repeat)

        # Outage and shadow mode guards refuse execute.
        from khai_hospital.continuity import declare_outage

        declare_outage(conn3, reason="Gateway link to EMR down", declared_by="admin")
        with self.assertRaises(LegacyImportError) as ctx:
            import_legacy_csv(conn3, file_path=good_csv, mapping_version="legacy-emr-v1", execute=True)
        self.assertEqual(ctx.exception.code, "continuity_outage_active")
        with self.assertRaises(LegacyImportError) as ctx:
            import_legacy_csv(
                conn3, file_path=good_csv, mapping_version="legacy-emr-v1", execute=True, shadow_mode=True
            )
        self.assertEqual(ctx.exception.code, "shadow_mode_read_only")
        conn3.close()

    def test_admin_legacy_endpoints_are_rbac_protected_and_phi_free(self):
        self.assertEqual(self.client.get("/api/admin/legacy-import/batches").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        self.assertEqual(self.client.get("/api/admin/legacy-import/mapping", headers=clin).status_code, 403)
        admin = self._auth(self._login("admin"))
        mapping = self.client.get("/api/admin/legacy-import/mapping", headers=admin)
        self.assertEqual(mapping.status_code, 200)
        self.assertEqual(mapping.get_json()["mapping_version"], "legacy-emr-v1")
        batches = self.client.get("/api/admin/legacy-import/batches", headers=admin)
        self.assertEqual(batches.status_code, 200)
        self.assertEqual(batches.get_json()["batches"], [])


class FinanceAndBoardDashboardTests(unittest.TestCase):
    """G-13: transparent PHI-free TCO/ROI scenarios and aggregate board dashboard."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "finance.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str = "admin") -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_tco_model_is_assumption_driven_phi_free_and_auditable(self):
        self.assertEqual(self.client.get("/api/admin/finance/assumptions").status_code, 401)
        admin = self._auth(self._login("admin"))
        clin = self._auth(self._login("dr.chen"))
        for path in (
            "/api/admin/finance/assumptions",
            "/api/admin/finance/tco-scenarios",
            "/api/admin/finance/tco-scenarios.csv",
            "/api/admin/board/dashboard",
        ):
            self.assertEqual(self.client.get(path, headers=clin).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/finance/tco-preview", headers=clin, json={}).status_code, 403)

        catalog = self.client.get("/api/admin/finance/assumptions", headers=admin).get_json()
        self.assertEqual(catalog["model_version"], "tco-model-v1")
        self.assertGreaterEqual(len(catalog["assumptions"]), 12)
        self.assertTrue(catalog["phi_free"])
        self.assertEqual(catalog["scenario_multipliers_on_savings"]["conservative"], 0.5)

        self.assertEqual(self.client.post("/api/admin/finance/tco-preview", headers=admin, json={"assumptions": {"bogus": 1}}).status_code, 400)
        self.assertEqual(self.client.post("/api/admin/finance/tco-preview", headers=admin, json={"assumptions": {"beds": 999999}}).status_code, 400)
        self.assertEqual(self.client.post("/api/admin/finance/tco-preview", headers=admin, json={"assumptions": {"plan_code": "NOPE"}}).status_code, 400)

        preview = self.client.post(
            "/api/admin/finance/tco-preview",
            headers=admin,
            json={"assumptions": {"affected_staff_fte": 20, "horizon_years": 3, "annual_licence_usd": 60000, "annual_support_usd": 12000, "one_time_implementation_usd": 30000}},
        )
        self.assertEqual(preview.status_code, 200, preview.get_data(as_text=True))
        body = preview.get_json()
        self.assertTrue(body["phi_free"])
        self.assertIn("operator-entered", body["disclaimer"])
        sc = body["scenarios"]
        self.assertEqual(sc["conservative"]["total_discounted_cost_usd"], sc["base"]["total_discounted_cost_usd"])
        self.assertEqual(sc["base"]["total_discounted_cost_usd"], sc["optimistic"]["total_discounted_cost_usd"])
        self.assertLessEqual(sc["conservative"]["total_discounted_benefit_usd"], sc["base"]["total_discounted_benefit_usd"])
        self.assertLessEqual(sc["base"]["total_discounted_benefit_usd"], sc["optimistic"]["total_discounted_benefit_usd"])
        self.assertEqual(len(sc["base"]["yearly"]), 3)
        self.assertEqual(sc["base"]["yearly"][0]["assumed_cost_usd"], 102000)
        self.assertEqual(sc["base"]["yearly"][1]["assumed_cost_usd"], 72000)

        self.assertEqual(
            self.client.post("/api/admin/finance/tco-scenarios", headers=admin, json={"label": "x"}).status_code,
            400,
        )
        saved = self.client.post(
            "/api/admin/finance/tco-scenarios",
            headers=admin,
            json={"label": "Board FY27 planning case", "assumptions": {"beds": 300, "horizon_years": 3}},
        )
        self.assertEqual(saved.status_code, 201, saved.get_data(as_text=True))
        scenario_uid = saved.get_json()["scenario"]["scenario_uid"]
        self.assertTrue(scenario_uid.startswith("TCO-"))

        listed = self.client.get("/api/admin/finance/tco-scenarios", headers=admin)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.get_json()["scenarios"]), 1)
        got = self.client.get(f"/api/admin/finance/tco-scenarios/{scenario_uid}", headers=admin)
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.get_json()["label"], "Board FY27 planning case")
        self.assertEqual(self.client.get("/api/admin/finance/tco-scenarios/TCO-MISSING", headers=admin).status_code, 404)
        csv_res = self.client.get("/api/admin/finance/tco-scenarios.csv", headers=admin)
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("disclaimer", csv_res.get_data(as_text=True))
        raw = json.dumps(listed.get_json()) + csv_res.get_data(as_text=True)
        for forbidden in ("SGP01", "CHN02", "aarav@example.com", "Avery Admin"):
            self.assertNotIn(forbidden, raw)

        conn = connect(self.db_path)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

    def test_board_dashboard_is_aggregate_phi_free_and_keeps_gaps_honest(self):
        admin = self._auth(self._login("admin"))
        res = self.client.get("/api/admin/board/dashboard", headers=admin)
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        data = res.get_json()
        self.assertTrue(data["phi_free"])
        self.assertIn("Not a clinical validation", data["notice"])
        self.assertEqual(data["financial_model"]["saved_scenario_count"], 0)
        self.assertIsNone(data["financial_model"]["latest_scenario"])
        self.assertIn("weekly_record_completeness_pct", data["operational_pilot_kpis"]["kpis"])
        self.assertIn("clinical_actions_auto_replayed", data["operational_posture"])
        self.assertEqual(data["commercial"]["pipeline_by_status"], {})
        self.assertEqual(data["commercial"]["institutional_crm"]["accounts_total"], 0)
        self.assertEqual(data["commercial"]["institutional_crm"]["programmes_total"], 0)
        gaps = {g["id"]: g["status"] for g in data["readiness"]["evidence_gaps"]}
        for gap_id in ("sso_scim", "ha_dr", "third_party_assurance", "terminology_conformance"):
            self.assertEqual(gaps[gap_id], "not_yet_evidenced", gap_id)
        raw = json.dumps(data)
        for forbidden in ("SGP01", "CHN02", "aarav@example.com", "Avery Admin", "avery@e2e-hospital.example"):
            self.assertNotIn(forbidden, raw)

        saved = self.client.post(
            "/api/admin/finance/tco-scenarios",
            headers=admin,
            json={"label": "FY27 base case", "assumptions": {"horizon_years": 3}},
        )
        self.assertEqual(saved.status_code, 201)
        refreshed = self.client.get("/api/admin/board/dashboard", headers=admin).get_json()
        self.assertEqual(refreshed["financial_model"]["saved_scenario_count"], 1)
        self.assertEqual(
            refreshed["financial_model"]["latest_scenario"]["scenario_uid"],
            saved.get_json()["scenario"]["scenario_uid"],
        )
        self.assertNotIn("SGP01", json.dumps(refreshed))


class InstitutionalCrmTests(unittest.TestCase):
    """G-22: business-contact-only institutional hierarchy, programmes and stages."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "crm.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str = "admin") -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_rbac_hierarchy_programmes_lead_link_and_phi_free_exports(self):
        self.assertEqual(self.client.get("/api/admin/crm/hierarchy").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        for path in ("/api/admin/crm/catalog", "/api/admin/crm/accounts", "/api/admin/crm/hierarchy", "/api/admin/crm/accounts.csv"):
            self.assertEqual(self.client.get(path, headers=clin).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/crm/accounts", headers=clin, json={}).status_code, 403)

        admin = self._auth(self._login("admin"))
        catalog = self.client.get("/api/admin/crm/catalog", headers=admin)
        self.assertEqual(catalog.status_code, 200)
        self.assertIn("ministry", catalog.get_json()["account_types"])
        self.assertIn("pilot_governance", catalog.get_json()["programme_stages"])
        self.assertTrue(catalog.get_json()["phi_free"])

        self.assertEqual(
            self.client.post("/api/admin/crm/accounts", headers=admin, json={"name": "X", "account_type": "ministry"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post("/api/admin/crm/accounts", headers=admin, json={"name": "Test Ministry", "account_type": "unknown"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/admin/crm/accounts",
                headers=admin,
                json={"name": "Test Ministry", "account_type": "ministry", "notes": "Request from SGP01"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/admin/crm/accounts",
                headers=admin,
                json={"name": "Test Ministry", "account_type": "ministry", "notes": "Ref 12345678"},
            ).status_code,
            400,
        )

        m = self.client.post(
            "/api/admin/crm/accounts",
            headers=admin,
            json={"name": "National Health Ministry", "account_type": "ministry", "country_code": "SG", "owner_team": "APAC"},
        )
        self.assertEqual(m.status_code, 201, m.get_data(as_text=True))
        ministry_uid = m.get_json()["account"]["account_uid"]
        self.assertTrue(ministry_uid.startswith("ACCT-"))

        g = self.client.post(
            "/api/admin/crm/accounts",
            headers=admin,
            json={"name": "Public Hospitals Group", "account_type": "hospital_group", "parent_uid": ministry_uid, "country_code": "SG"},
        )
        self.assertEqual(g.status_code, 201, g.get_data(as_text=True))
        group_uid = g.get_json()["account"]["account_uid"]

        h = self.client.post(
            "/api/admin/crm/accounts",
            headers=admin,
            json={"name": "Central General Hospital", "account_type": "hospital", "parent_uid": group_uid, "country_code": "SG"},
        )
        self.assertEqual(h.status_code, 201, h.get_data(as_text=True))
        hospital_uid = h.get_json()["account"]["account_uid"]

        # Cycle and self-parent checks.
        self.assertEqual(
            self.client.patch(f"/api/admin/crm/accounts/{ministry_uid}", headers=admin, json={"parent_uid": hospital_uid}).status_code,
            400,
        )
        self.assertEqual(
            self.client.patch(f"/api/admin/crm/accounts/{ministry_uid}", headers=admin, json={"parent_uid": ministry_uid}).status_code,
            400,
        )
        self.assertEqual(
            self.client.patch(f"/api/admin/crm/accounts/{ministry_uid}", headers=admin, json={"owner_team": "APAC-Lead"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(f"/api/admin/crm/accounts/{hospital_uid}", headers=admin).get_json()["parent_uid"],
            group_uid,
        )

        p = self.client.post(
            "/api/admin/crm/programmes",
            headers=admin,
            json={"account_uid": hospital_uid, "name": "Chronic Care Shadow Diagnostic", "stage": "discovery", "owner": "solutions"},
        )
        self.assertEqual(p.status_code, 201, p.get_data(as_text=True))
        prog_uid = p.get_json()["programme"]["programme_uid"]
        self.assertEqual(
            self.client.post(
                "/api/admin/crm/programmes",
                headers=admin,
                json={"account_uid": hospital_uid, "name": "Bad Stage", "stage": "auto_contracted"},
            ).status_code,
            400,
        )
        stage_res = self.client.patch(
            f"/api/admin/crm/programmes/{prog_uid}/stage",
            headers=admin,
            json={"stage": "shadow_diagnostic", "note": "Named owner signed scope"},
        )
        self.assertEqual(stage_res.status_code, 200, stage_res.get_data(as_text=True))
        self.assertEqual(stage_res.get_json()["programme"]["from_stage"], "discovery")
        self.assertEqual(stage_res.get_json()["programme"]["stage"], "shadow_diagnostic")
        self.assertEqual(len(self.client.get("/api/admin/crm/programmes", headers=admin).get_json()["programmes"]), 1)

        lead_res = self.client.post(
            "/api/sales/demo-request",
            json={
                "organization": "Central General Hospital",
                "contact_name": "Ms. Procurement Lead",
                "contact_email": "procurement.lead@example.org",
                "country": "SG",
            },
        )
        self.assertEqual(lead_res.status_code, 201, lead_res.get_data(as_text=True))
        lead_uid = lead_res.get_json()["lead"]["lead_uid"]
        link = self.client.post(
            f"/api/admin/crm/accounts/{hospital_uid}/links", headers=admin, json={"lead_uid": lead_uid}
        )
        self.assertEqual(link.status_code, 200, link.get_data(as_text=True))
        self.assertTrue(link.get_json()["link"]["linked"])
        # Idempotent re-link.
        self.assertFalse(
            self.client.post(
                f"/api/admin/crm/accounts/{hospital_uid}/links", headers=admin, json={"lead_uid": lead_uid}
            ).get_json()["link"]["linked"]
        )
        self.assertEqual(
            self.client.post(
                f"/api/admin/crm/accounts/{hospital_uid}/links", headers=admin, json={"lead_uid": "LEAD-MISSING"}
            ).status_code,
            404,
        )

        hierarchy = self.client.get("/api/admin/crm/hierarchy", headers=admin)
        self.assertEqual(hierarchy.status_code, 200)
        data = hierarchy.get_json()
        self.assertEqual(data["accounts_total"], 3)
        self.assertEqual(data["programmes_total"], 1)
        self.assertEqual(data["linked_leads_total"], 1)
        self.assertEqual(data["programmes_by_stage"], {"shadow_diagnostic": 1})
        self.assertEqual(data["tree"][0]["name"], "National Health Ministry")
        self.assertEqual(data["tree"][0]["children"][0]["children"][0]["account_uid"], hospital_uid)
        csv_res = self.client.get("/api/admin/crm/accounts.csv", headers=admin)
        self.assertEqual(csv_res.status_code, 200)
        raw = json.dumps(data) + csv_res.get_data(as_text=True) + json.dumps(
            self.client.get("/api/admin/crm/accounts", headers=admin).get_json()
        )
        for forbidden in ("SGP01", "CHN02", "procurement.lead@example.org", "Ms. Procurement Lead"):
            self.assertNotIn(forbidden, raw)
        self.assertIn("phi_free", csv_res.get_data(as_text=True))

        conn = connect(self.db_path)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()


class OnboardingAndTrainingTests(unittest.TestCase):
    """G-14/G-23: manual onboarding sign-off, air-gap manifest and competency records."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "onboarding.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str = "admin") -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_onboarding_checklist_confirmations_are_manual_and_do_not_promote_gaps(self):
        from khai_hospital.onboarding import build_installer_manifest, verify_installer_bundle

        self.assertEqual(self.client.get("/api/admin/onboarding/checklist").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        self.assertEqual(self.client.get("/api/admin/onboarding/checklist", headers=clin).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/installer/manifest", headers=clin).status_code, 403)
        admin = self._auth(self._login("admin"))

        initial = self.client.get("/api/admin/onboarding/checklist", headers=admin)
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.get_json()["total_steps"], 8)
        self.assertEqual(initial.get_json()["confirmed_count"], 0)
        self.assertFalse(initial.get_json()["complete"])
        self.assertIn("no buyer-readiness evidence gap is promoted", initial.get_json()["notice"].lower())

        readiness_before = self.client.get("/api/admin/readiness", headers=admin).get_json()
        self.assertEqual(self.client.post(
            "/api/admin/onboarding/steps/unknown_step/confirm", headers=admin, json={"evidence_ref": "DOC-1"}
        ).status_code, 404)
        self.assertEqual(self.client.post(
            "/api/admin/onboarding/steps/site_owner_named/confirm", headers=admin, json={"evidence_ref": "SGP01"}
        ).status_code, 400)
        self.assertEqual(self.client.post(
            "/api/admin/onboarding/steps/site_owner_named/confirm", headers=admin, json={"evidence_ref": ""}
        ).status_code, 400)

        confirmed = self.client.post(
            "/api/admin/onboarding/steps/backup_restore_drill/confirm",
            headers=admin,
            json={"evidence_ref": "DRILL-REPORT-001", "note": "Operator drill reviewed"},
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.get_data(as_text=True))
        self.assertFalse(confirmed.get_json()["step"]["already_confirmed"])
        repeat = self.client.post(
            "/api/admin/onboarding/steps/backup_restore_drill/confirm",
            headers=admin,
            json={"evidence_ref": "DRILL-REPORT-001"},
        )
        self.assertTrue(repeat.get_json()["step"]["already_confirmed"])

        after = self.client.get("/api/admin/onboarding/checklist", headers=admin).get_json()
        self.assertEqual(after["confirmed_count"], 1)
        summary = self.client.get("/api/admin/onboarding/summary", headers=admin).get_json()
        self.assertEqual(summary["checklist_confirmed"], 1)
        self.assertEqual(summary["checklist_total"], 8)

        readiness_after = self.client.get("/api/admin/readiness", headers=admin).get_json()
        self.assertEqual(readiness_before["evidence_summary"], readiness_after["evidence_summary"])
        self.assertEqual(
            {g["id"]: g["status"] for g in readiness_after["evidence_gaps"]},
            {g["id"]: g["status"] for g in readiness_before["evidence_gaps"]},
        )
        self.assertNotIn("SGP01", json.dumps(after))

        # Air-gap manifest over the real in-repo bundle: PHI-free, verifiable, no secrets.
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        manifest = build_installer_manifest(root)
        self.assertEqual(manifest["kind"], "khai_airgap_manifest_v1")
        self.assertGreater(manifest["file_count"], 30)
        self.assertEqual(len(manifest["schema_versions"]), 23)
        self.assertIn("khai_hospital/app.py", {f["path"] for f in manifest["files"]})
        self.assertEqual(manifest["external_browser_fetches"], 0)
        self.assertIn("placeholders only", manifest["config_template"])
        self.assertTrue(manifest["phi_free"])
        self.assertEqual(verify_installer_bundle(root, manifest)["ok"], True)

        # A tampered copy fails verification.
        import shutil

        copy_root = Path(self.tmpdir.name) / "bundle"
        shutil.copytree(root / "khai_hospital", copy_root / "khai_hospital", ignore=shutil.ignore_patterns("__pycache__"))
        for rel in ("run.py", "wsgi.py", "requirements.txt", ".env.example"):
            shutil.copy2(root / rel, copy_root / rel)
        (copy_root / "khai_hospital" / "onboarding.py").write_text(
            (copy_root / "khai_hospital" / "onboarding.py").read_text(encoding="utf-8") + "\n# tampered\n",
            encoding="utf-8",
        )
        result = verify_installer_bundle(copy_root, manifest)
        self.assertFalse(result["ok"])
        self.assertIn("khai_hospital/onboarding.py", result["sha256_mismatches"])

        conn = connect(self.db_path)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()
        self.assertEqual(self.client.get("/api/admin/installer/manifest", headers=admin).status_code, 200)

    def test_role_curricula_competency_assessments_records_and_refreshers(self):
        self.assertEqual(self.client.get("/api/training/curriculum").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        own = self.client.get("/api/training/curriculum", headers=clin)
        self.assertEqual(own.status_code, 200)
        cur = own.get_json()
        self.assertEqual(cur["role"], "clinician")
        self.assertEqual(cur["passing_score_pct"], 80.0)
        self.assertEqual(len(cur["questions"]), 3)
        for q in cur["questions"]:
            self.assertNotIn("correct", q)
            self.assertNotIn("rationale", q)

        admin = self._auth(self._login("admin"))
        self.assertEqual(self.client.get("/api/admin/training/curricula", headers=clin).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/training/assessments", headers=clin, json={}).status_code, 403)
        catalog = self.client.get("/api/admin/training/curricula", headers=admin).get_json()
        self.assertEqual({c["role"] for c in catalog["curricula"]}, {
            "admin", "clinician", "pharmacist", "coordinator", "radiologist_mdt"
        })

        # Wrong answers -> not competent; role mismatch and identifier in evidence_ref rejected.
        bad = self.client.post(
            "/api/admin/training/assessments",
            headers=admin,
            json={"username": "dr.chen", "role": "clinician", "answers": {"C1": 0, "C2": 0, "C3": 0}, "evidence_ref": "SIGNIN-SHEET-1"},
        )
        self.assertEqual(bad.status_code, 201, bad.get_data(as_text=True))
        self.assertAlmostEqual(bad.get_json()["record"]["score_pct"], 33.3)
        self.assertFalse(bad.get_json()["record"]["competent"])
        self.assertEqual(
            self.client.post(
                "/api/admin/training/assessments",
                headers=admin,
                json={"username": "dr.chen", "role": "admin", "answers": {}, "evidence_ref": "SIGNIN-1"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/admin/training/assessments",
                headers=admin,
                json={"username": "dr.chen", "role": "clinician", "answers": {}, "evidence_ref": "SGP01"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/admin/training/assessments",
                headers=admin,
                json={"username": "nobody", "role": "clinician", "answers": {}, "evidence_ref": "SIGNIN-1"},
            ).status_code,
            404,
        )

        # Correct answers -> internal certificate record + refresher tracking.
        good = self.client.post(
            "/api/admin/training/assessments",
            headers=admin,
            json={"username": "dr.chen", "role": "clinician", "answers": {"C1": 1, "C2": 2, "C3": 0}, "evidence_ref": "SIGNIN-SHEET-2"},
        )
        self.assertEqual(good.status_code, 201, good.get_data(as_text=True))
        rec = good.get_json()["record"]
        self.assertEqual(rec["score_pct"], 100.0)
        self.assertTrue(rec["competent"])
        self.assertTrue(rec["certificate_uid"].startswith("CRT-"))
        self.assertTrue(rec["refresher_due_at"] > rec["assessed_at"])
        self.assertIn("Not a clinical licence", rec["notice"])

        got = self.client.get(f"/api/admin/training/records/{rec['record_uid']}", headers=admin)
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.get_json()["certificate_uid"], rec["certificate_uid"])
        self.assertEqual(self.client.get("/api/admin/training/records/TRN-MISSING", headers=admin).status_code, 404)
        listed = self.client.get("/api/admin/training/records?username=dr.chen", headers=admin).get_json()
        self.assertEqual(len(listed["records"]), 2)
        csv_res = self.client.get("/api/admin/training/records.csv", headers=admin)
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("Not a clinical licence", csv_res.get_data(as_text=True))
        refreshers = self.client.get("/api/admin/training/refreshers", headers=admin).get_json()
        self.assertEqual(refreshers["tracked_staff"], 1)
        self.assertEqual(refreshers["overdue_count"], 0)
        self.assertEqual(refreshers["items"][0]["username"], "dr.chen")

        board = self.client.get("/api/admin/board/dashboard", headers=admin).get_json()
        self.assertEqual(board["operational_posture"]["onboarding_and_training"]["training_records_total"], 2)
        self.assertEqual(board["operational_posture"]["onboarding_and_training"]["competent_staff"], 1)
        self.assertEqual(
            {g["id"]: g["status"] for g in board["readiness"]["evidence_gaps"]}["sso_scim"],
            "not_yet_evidenced",
        )
        raw = json.dumps(listed) + csv_res.get_data(as_text=True) + json.dumps(refreshers)
        for forbidden in ("SGP01", "CHN02", "Dr. A. Chen"):
            self.assertNotIn(forbidden, raw)

        conn = connect(self.db_path)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()


class ProcurementAndJurisdictionTests(unittest.TestCase):
    """G-21/G-26: honest tender matrix and draft CN/SG/AU jurisdiction packs."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "procurement.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str = "admin") -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_rfp_evidence_matrix_reflects_live_gaps_and_is_phi_free(self):
        from khai_hospital.procurement import procurement_matrix_csv

        for path in ("/api/admin/procurement/matrix", "/api/admin/procurement/matrix.csv"):
            self.assertEqual(self.client.get(path).status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        self.assertEqual(self.client.get("/api/admin/procurement/matrix", headers=clin).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/procurement/matrix.csv", headers=clin).status_code, 403)
        admin = self._auth(self._login("admin"))

        readiness_before = self.client.get("/api/admin/readiness", headers=admin).get_json()
        res = self.client.get("/api/admin/procurement/matrix", headers=admin)
        self.assertEqual(res.status_code, 200)
        matrix = res.get_json()
        self.assertEqual(matrix["matrix_version"], "rfp-matrix-v1")
        self.assertTrue(matrix["phi_free"])
        self.assertIn("Not a completed tender submission", matrix["notice"])
        self.assertEqual(len(matrix["rows"]), 13)
        self.assertEqual(matrix["authoritative_readiness"]["evidence_summary"], readiness_before["evidence_summary"])
        self.assertEqual(
            {g["id"]: g["status"] for g in matrix["authoritative_readiness"]["evidence_gaps"]},
            {g["id"]: g["status"] for g in readiness_before["evidence_gaps"]},
        )
        by_id = {r["id"]: r for r in matrix["rows"]}
        for rid in ("RFI-06", "RFI-07", "RFI-09", "RFI-10"):
            self.assertEqual(by_id[rid]["status"], "external_not_yet_evidenced", rid)
            self.assertEqual(by_id[rid]["live_evidence"]["gap_status"], "not_yet_evidenced", rid)
        self.assertEqual(by_id["RFI-11"]["status"], "partial_documented_not_certified")
        self.assertEqual(by_id["RFI-08"]["live_evidence"]["gap_id"], "site_tenancy")
        self.assertIn("not cryptographic tenant isolation", by_id["RFI-08"]["claim_limit"])
        for r in matrix["rows"]:
            self.assertTrue(r["claim_limit"].strip())
            self.assertTrue(r["honest_buyer_answer"].strip())
            self.assertTrue(r["inspectable_sources"])

        csv_res = self.client.get("/api/admin/procurement/matrix.csv", headers=admin)
        self.assertEqual(csv_res.status_code, 200)
        self.assertEqual(csv_res.mimetype, "text/csv")
        text = csv_res.get_data(as_text=True)
        self.assertEqual(text, procurement_matrix_csv(matrix))
        self.assertIn("external_not_yet_evidenced", text)
        self.assertIn("Not a completed tender submission", text)
        for forbidden in ("SGP01", "CHN02", "Dr. A. Chen", "password_hash"):
            self.assertNotIn(forbidden, text + json.dumps(matrix))

        readiness_after = self.client.get("/api/admin/readiness", headers=admin).get_json()
        self.assertEqual(readiness_before["evidence_summary"], readiness_after["evidence_summary"])
        conn = connect(self.db_path)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

    def test_jurisdiction_packs_are_draft_non_legal_mapping_and_do_not_promote_gaps(self):
        from khai_hospital.jurisdictions import jurisdiction_pack_csv

        self.assertEqual(self.client.get("/api/admin/procurement/jurisdictions").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        self.assertEqual(self.client.get("/api/admin/procurement/jurisdictions", headers=clin).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/procurement/jurisdictions/CN", headers=clin).status_code, 403)
        admin = self._auth(self._login("admin"))

        listing = self.client.get("/api/admin/procurement/jurisdictions", headers=admin)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual([r["region_code"] for r in listing.get_json()["regions"]], ["CN", "SG", "AU"])
        self.assertEqual(self.client.get("/api/admin/procurement/jurisdictions/US", headers=admin).status_code, 404)
        self.assertEqual(self.client.get("/api/admin/procurement/jurisdictions/US/csv", headers=admin).status_code, 404)

        readiness_before = self.client.get("/api/admin/readiness", headers=admin).get_json()
        all_text = json.dumps(listing.get_json())
        for code in ("CN", "SG", "AU"):
            res = self.client.get(f"/api/admin/procurement/jurisdictions/{code}", headers=admin)
            self.assertEqual(res.status_code, 200, code)
            pack = res.get_json()
            self.assertEqual(pack["region_code"], code)
            self.assertEqual(pack["conformance_status"], "unassessed_draft_mapping")
            self.assertFalse(pack["independent_legal_review"])
            self.assertTrue(pack["phi_free"])
            self.assertIn("NOT legal advice", pack["notice"])
            self.assertGreaterEqual(len(pack["frameworks"]), 3)
            self.assertGreaterEqual(len(pack["topics"]), 4)
            self.assertTrue(pack["external_requirements"])
            self.assertEqual(
                {g["id"]: g["status"] for g in pack["readiness_context"]["evidence_gaps"]},
                {g["id"]: g["status"] for g in readiness_before["evidence_gaps"]},
            )
            for topic in pack["topics"]:
                self.assertIn("claim_limit", topic)
                self.assertIn("inspectable_sources", topic)
                self.assertTrue(topic["claim_limit"].strip())
            csv_res = self.client.get(f"/api/admin/procurement/jurisdictions/{code}/csv", headers=admin)
            self.assertEqual(csv_res.status_code, 200)
            text = csv_res.get_data(as_text=True)
            self.assertEqual(text, jurisdiction_pack_csv(pack))
            self.assertIn("unassessed_draft_mapping", text)
            all_text += text + json.dumps(pack)

        cn = self.client.get("/api/admin/procurement/jurisdictions/CN", headers=admin).get_json()
        self.assertTrue(any("PIPL" in f["name"] for f in cn["frameworks"]))
        sg = self.client.get("/api/admin/procurement/jurisdictions/SG", headers=admin).get_json()
        self.assertTrue(any("New Zealand" in c and "not a Singapore statute" in c for c in sg["local_caveats"]))
        au = self.client.get("/api/admin/procurement/jurisdictions/AU", headers=admin).get_json()
        self.assertTrue(any("Not My Health Record connected" in t["claim_limit"] for t in au["topics"]))
        for forbidden in ("SGP01", "CHN02", "Dr. A. Chen", "Aadhaar"):
            self.assertNotIn(forbidden, all_text)

        readiness_after = self.client.get("/api/admin/readiness", headers=admin).get_json()
        self.assertEqual(readiness_before["evidence_summary"], readiness_after["evidence_summary"])
        conn = connect(self.db_path)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

    def test_fingerprints_data_driven_status_and_counsel_review_record(self):
        from khai_hospital.fingerprints import build_fingerprint

        admin = self._auth(self._login("admin"))
        clin = self._auth(self._login("dr.chen"))

        self.assertEqual(self.client.get("/api/admin/procurement/counsel-review").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/procurement/counsel-review", headers=clin).status_code, 403)
        self.assertEqual(
            self.client.post("/api/admin/procurement/counsel-review", headers=clin, json={}).status_code, 403
        )
        summary = self.client.get("/api/admin/procurement/counsel-review", headers=admin).get_json()
        self.assertEqual(summary["reviewed_scopes"], 0)
        self.assertEqual(summary["total_scopes"], 4)
        self.assertTrue(summary["phi_free"])

        matrix = self.client.get("/api/admin/procurement/matrix", headers=admin).get_json()
        fp = matrix["fingerprint"]
        self.assertEqual(len(fp["build_sha256"]), 64)
        self.assertEqual(len(fp["config_sha256"]), 64)
        self.assertEqual(fp["schema_applied_count"], 23)
        self.assertGreater(fp["source_file_count"], 45)
        self.assertTrue(fp["phi_free"])
        self.assertIn("Not a signed release attestation", fp["note"])
        self.assertEqual(build_fingerprint(self.app.config)["build_sha256"], fp["build_sha256"])
        changed_cfg = dict(self.app.config, ENV="staging")
        self.assertNotEqual(build_fingerprint(changed_cfg)["config_sha256"], fp["config_sha256"])
        self.assertFalse(matrix["independent_legal_review"])
        self.assertEqual(matrix["counsel_review"]["status"], "not_reviewed")

        rfi11 = next(r for r in matrix["rows"] if r["id"] == "RFI-11")
        self.assertEqual(rfi11["status"], "partial_documented_not_certified")
        self.assertEqual(rfi11["live_evidence"]["gap_id"], "accessibility_conformance")
        self.assertEqual(rfi11["live_evidence"]["gap_status"], "not_yet_evidenced")

        bad = self.client.post("/api/admin/procurement/counsel-review", headers=admin, json={
            "scope": "rfp-matrix-v1", "status": "reviewed_no_changes",
            "reviewer_name": "External Counsel", "reviewer_role": "Legal Counsel",
        })
        self.assertEqual(bad.status_code, 403)  # missing attestation
        bad_scope = self.client.post("/api/admin/procurement/counsel-review", headers=admin, json={
            "scope": "unknown-scope", "status": "not_reviewed",
        })
        self.assertEqual(bad_scope.status_code, 400)

        reviewed = self.client.post("/api/admin/procurement/counsel-review", headers=admin, json={
            "scope": "jurisdiction-pack-v1:SG", "status": "reviewed_with_changes",
            "reviewer_name": "External Counsel Name", "reviewer_role": "DPO",
            "organization": "Buyer Legal", "scope_notes": "Requires executed DPA",
            "attestation": True,
        })
        self.assertEqual(reviewed.status_code, 201, reviewed.get_data(as_text=True))
        self.assertTrue(reviewed.get_json()["independent_legal_review"])
        sg = self.client.get("/api/admin/procurement/jurisdictions/SG", headers=admin).get_json()
        self.assertTrue(sg["independent_legal_review"])
        self.assertEqual(sg["counsel_review"]["status"], "reviewed_with_changes")
        self.assertEqual(sg["counsel_review"]["reviewer_role"], "DPO")
        self.assertEqual(sg["conformance_status"], "unassessed_draft_mapping")
        self.assertEqual(len(sg["fingerprint"]["build_sha256"]), 64)
        self.assertFalse(
            self.client.get("/api/admin/procurement/jurisdictions/CN", headers=admin)
            .get_json()["independent_legal_review"]
        )
        self.assertFalse(
            self.client.get("/api/admin/procurement/matrix", headers=admin)
            .get_json()["independent_legal_review"]
        )
        csv_text = self.client.get("/api/admin/procurement/jurisdictions/SG/csv", headers=admin).get_data(as_text=True)
        self.assertIn(fp["build_sha256"], csv_text)
        self.assertIn("reviewed_with_changes", csv_text)
        self.assertNotIn("External Counsel Name", csv_text)
        conn = connect(self.db_path)
        audit_json = " ".join(r["detail_json"] for r in conn.execute("SELECT detail_json FROM audit_log").fetchall())
        self.assertNotIn("External Counsel Name", audit_json)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

    def test_cli_exports_procurement_and_jurisdiction_packs(self):
        import subprocess
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        env = dict(os.environ)
        env["KHAI_DATA_DIR"] = self.tmpdir.name
        env["KHAI_DB_PATH"] = self.db_path
        env["KHAI_ENV"] = "development"
        for cmd in (
            [sys.executable, "-m", "khai_hospital.cli", "rfp-matrix", "--format", "csv"],
            [sys.executable, "-m", "khai_hospital.cli", "jurisdiction-pack", "--region", "SG", "--format", "csv"],
            [sys.executable, "-m", "khai_hospital.cli", "jurisdiction-pack", "--region", "ALL"],
        ):
            proc = subprocess.run(cmd, cwd=str(root), env=env, capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("SGP01", proc.stdout)
            self.assertIn("NOT legal advice" if "jurisdiction" in cmd[3] else "Not a completed tender submission", proc.stdout)
        bad = subprocess.run(
            [sys.executable, "-m", "khai_hospital.cli", "jurisdiction-pack", "--region", "XX"],
            cwd=str(root), env=env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad.returncode, 1)


class PrescriptionTranscriptionTests(unittest.TestCase):
    """G-29: manual transcription workspace — no OCR, no interpretation, no orders."""

    PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "prescription.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
            "PRESCRIPTION_MAX_IMAGE_BYTES": 100 * 1024,
        })
        self.client = self.app.test_client()
        self.conn = None

    def tearDown(self):
        if self.conn is not None:
            self.conn.close()
        self.tmpdir.cleanup()

    def _db(self):
        if self.conn is None:
            self.conn = connect(self.db_path)
        return self.conn

    def _login(self, username: str = "admin") -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _intake(self, headers, *, code: str = "SGP01", filename: str = "rx.png",
                data: bytes = PNG, mime: str = "image/png", ack: str = "true"):
        import io
        form = {"code": code}
        if ack is not None:
            form["authorisation_ack"] = ack
        form["image"] = (io.BytesIO(data), filename, mime)
        return self.client.post(
            "/api/prescription-review/intake",
            headers=headers,
            data=form,
        )

    def test_intake_validation_rbac_local_storage_and_phi_free_audit(self):
        self.assertEqual(self.client.get("/api/admin/prescription-review/summary").status_code, 401)
        self.assertEqual(self.client.post("/api/prescription-review/intake").status_code, 401)
        clin = self._auth(self._login("dr.chen"))
        pharm = self._auth(self._login("pharm.tan"))
        coord = self._auth(self._login("coord.lin"))
        rad = self._auth(self._login("rad.kumar"))
        admin = self._auth(self._login("admin"))
        self.assertEqual(self.client.get("/api/admin/prescription-review/summary", headers=clin).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/prescription-review/summary", headers=pharm).status_code, 403)
        self.assertEqual(self._intake(rad).status_code, 403)

        conn = self._db()
        orders_before = conn.execute("SELECT COUNT(*) AS n FROM med_orders").fetchone()["n"]

        self.assertEqual(self._intake(coord, ack=None).status_code, 403)
        self.assertEqual(self._intake(coord, data=b"not-an-image").status_code, 400)
        self.assertEqual(self._intake(coord, filename="rx.jpg", mime="image/jpeg").status_code, 400)
        self.assertEqual(self._intake(coord, data=self.PNG + b"\x00" * (110 * 1024)).status_code, 413)
        self.assertEqual(self._intake(coord, code="NO-SUCH-PATIENT").status_code, 404)

        created = self._intake(coord, filename="SGP01_handwritten.png")
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        rec = created.get_json()
        self.assertEqual(rec["status"], "intake_pending_transcription")
        self.assertEqual(rec["image_sha256"], hashlib.sha256(self.PNG).hexdigest())
        self.assertFalse(rec["ocr_enabled"])
        self.assertFalse(rec["interpretation_enabled"])
        self.assertFalse(rec["order_created"])
        self.assertIn("does NOT perform OCR", rec["disclaimer"])
        self.assertEqual(self.client.get(f"/api/prescription-review/records/{rec['record_uid']}", headers=pharm).status_code, 200)
        self.assertEqual(self.client.get("/api/prescription-review/records?code=SGP01", headers=clin).get_json()["records"][0]["record_uid"], rec["record_uid"])
        self.assertEqual(self.client.get("/api/prescription-review/records", headers=clin).status_code, 400)

        img = self.client.get(f"/api/prescription-review/records/{rec['record_uid']}/image", headers=pharm)
        self.assertEqual(img.status_code, 200)
        self.assertEqual(img.data, self.PNG)
        self.assertEqual(img.mimetype, "image/png")
        self.assertEqual(img.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(self.client.get(f"/api/prescription-review/records/{rec['record_uid']}/image", headers=coord).status_code, 403)

        # Path traversal guard on stored image_path.
        conn.execute(
            "UPDATE prescription_review_records SET image_path = ? WHERE record_uid = ?",
            ("../../etc/passwd", rec["record_uid"]),
        )
        conn.commit()
        self.assertEqual(self.client.get(f"/api/prescription-review/records/{rec['record_uid']}/image", headers=pharm).status_code, 404)
        conn.execute(
            "UPDATE prescription_review_records SET image_path = ? WHERE record_uid = ?",
            ("SGP01/" + rec["record_uid"] + ".png", rec["record_uid"]),
        )
        conn.commit()

        orders_after = conn.execute("SELECT COUNT(*) AS n FROM med_orders").fetchone()["n"]
        self.assertEqual(orders_before, orders_after)
        audit_details = " ".join(
            r["detail_json"] for r in conn.execute(
                "SELECT detail_json FROM audit_log WHERE action LIKE 'prescription_%'"
            ).fetchall()
        )
        for forbidden in ("SGP01", "SGP01_handwritten.png", "Amoxicillin"):
            self.assertNotIn(forbidden, audit_details)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        self.assertEqual(self.client.get("/api/admin/prescription-review/summary", headers=admin).get_json()["total"], 1)

    def test_manual_transcription_independent_verification_and_illegible_escalation(self):
        conn = self._db()
        orders_before = conn.execute("SELECT COUNT(*) AS n FROM med_orders").fetchone()["n"]
        dispenses_before = conn.execute("SELECT COUNT(*) AS n FROM med_dispenses").fetchone()["n"]
        clin = self._auth(self._login("dr.chen"))
        pharm = self._auth(self._login("pharm.tan"))
        coord = self._auth(self._login("coord.lin"))
        admin = self._auth(self._login("admin"))

        self.assertEqual(
            self.client.post("/api/prescription-review/records/PRX-MISSING/transcribe", headers=clin, json={}).status_code,
            404,
        )

        # Legible flow: manual transcription + independent verification.
        uid = self._intake(coord).get_json()["record_uid"]
        self.assertEqual(
            self.client.post(f"/api/prescription-review/records/{uid}/transcribe", headers=coord, json={"legibility": "legible"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/prescription-review/records/{uid}/transcribe", headers=clin,
                json={"legibility": "legible", "transcription": {"medication_name": "Amoxicillin"}},
            ).status_code,
            400,
        )
        transcribed = self.client.post(
            f"/api/prescription-review/records/{uid}/transcribe",
            headers=clin,
            json={"legibility": "legible", "transcription": {
                "medication_name": "Amoxicillin", "dose": "500 mg", "frequency": "TDS",
                "prescriber_name": "Dr. A. Chen",
            }},
        )
        self.assertEqual(transcribed.status_code, 200, transcribed.get_data(as_text=True))
        self.assertEqual(transcribed.get_json()["status"], "pending_independent_verification")
        self.assertEqual(transcribed.get_json()["transcribed_by"], "dr.chen")
        self.assertFalse(transcribed.get_json()["order_created"])
        self.assertEqual(
            self.client.post(f"/api/prescription-review/records/{uid}/transcribe", headers=clin, json={"legibility": "legible"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f"/api/prescription-review/records/{uid}/verify", headers=clin,
                json={"decision": "confirmed", "attestation": True},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                f"/api/prescription-review/records/{uid}/verify", headers=pharm,
                json={"decision": "confirmed"},
            ).status_code,
            403,
        )
        verified = self.client.post(
            f"/api/prescription-review/records/{uid}/verify",
            headers=pharm,
            json={"decision": "confirmed", "attestation": True, "note": "Checked line-by-line"},
        )
        self.assertEqual(verified.status_code, 200, verified.get_data(as_text=True))
        self.assertEqual(verified.get_json()["status"], "verified_manual_transcription")
        self.assertEqual(verified.get_json()["verified_by"], "pharm.tan")
        self.assertTrue(verified.get_json()["attestation"])
        self.assertFalse(verified.get_json()["order_created"])

        # Illegible: no transcription fields, escalation only, no verification.
        illegible_uid = self._intake(coord).get_json()["record_uid"]
        self.assertEqual(
            self.client.post(
                f"/api/prescription-review/records/{illegible_uid}/transcribe", headers=clin,
                json={"legibility": "illegible", "transcription": {"medication_name": "Guessed"}},
            ).status_code,
            400,
        )
        esc = self.client.post(
            f"/api/prescription-review/records/{illegible_uid}/transcribe",
            headers=clin, json={"legibility": "illegible", "uncertainty_note": "Prescriber to be contacted"},
        )
        self.assertEqual(esc.status_code, 200)
        self.assertEqual(esc.get_json()["status"], "escalated_illegible")
        self.assertEqual(esc.get_json()["transcription"], {})
        self.assertEqual(
            self.client.post(
                f"/api/prescription-review/records/{illegible_uid}/verify", headers=pharm,
                json={"decision": "confirmed", "attestation": True},
            ).status_code,
            409,
        )

        # Partially legible: uncertainty note + corrected verification or rejection.
        partial_uid = self._intake(coord).get_json()["record_uid"]
        self.assertEqual(
            self.client.post(
                f"/api/prescription-review/records/{partial_uid}/transcribe", headers=clin,
                json={"legibility": "partially_legible", "transcription": {
                    "medication_name": "Metformin", "dose": "500 mg", "frequency": "BD",
                    "prescriber_name": "Dr. A. Chen",
                }},
            ).status_code,
            400,
        )
        p = self.client.post(
            f"/api/prescription-review/records/{partial_uid}/transcribe",
            headers=clin,
            json={"legibility": "partially_legible", "uncertainty_note": "Dose digit unclear", "transcription": {
                "medication_name": "Metformin", "dose": "500 mg", "frequency": "BD",
                "prescriber_name": "Dr. A. Chen",
            }},
        )
        self.assertEqual(p.status_code, 200)
        corrected = self.client.post(
            f"/api/prescription-review/records/{partial_uid}/verify",
            headers=pharm,
            json={"decision": "corrected", "attestation": True, "corrections": {"dose": "850 mg"}},
        )
        self.assertEqual(corrected.status_code, 200, corrected.get_data(as_text=True))
        self.assertEqual(corrected.get_json()["transcription"]["dose"], "850 mg")
        self.assertEqual(corrected.get_json()["status"], "verified_manual_transcription")

        summary = self.client.get("/api/admin/prescription-review/summary", headers=admin).get_json()
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["status_counts"]["verified_manual_transcription"], 2)
        self.assertEqual(summary["status_counts"]["escalated_illegible"], 1)
        self.assertFalse(summary["ocr_enabled"])
        self.assertFalse(summary["interpretation_enabled"])
        self.assertFalse(summary["order_creation_enabled"])
        self.assertTrue(summary["phi_free"])
        raw = json.dumps(summary)
        for forbidden in ("SGP01", "Amoxicillin", "Metformin", "Dr. A. Chen"):
            self.assertNotIn(forbidden, raw)

        self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM med_orders").fetchone()["n"], orders_before)
        self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM med_dispenses").fetchone()["n"], dispenses_before)
        self.assertTrue(verify_audit_chain(conn)["valid"])

    def test_shadow_mode_and_outage_block_prescription_writes(self):
        import io

        clin = self._auth(self._login("dr.chen"))
        admin = self._auth(self._login("admin"))
        shadow_db = os.path.join(self.tmpdir.name, "khai_shadow.db")
        shadow_app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "SHADOW_DB_PATH": shadow_db,
            "SHADOW_MODE": True,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
        })
        shadow_client = shadow_app.test_client()
        shadow_login = shadow_client.post("/api/auth/login", json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(shadow_login.status_code, 200)
        shadow_admin = {"Authorization": f"Bearer {shadow_login.get_json()['token']}"}
        blocked = shadow_client.post(
            "/api/prescription-review/intake",
            headers=shadow_admin,
            data={
                "code": "SGP01", "authorisation_ack": "true",
                "image": (io.BytesIO(self.PNG), "rx.png", "image/png"),
            },
        )
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.get_json()["error"], "shadow_mode_read_only")
        self.assertEqual(
            shadow_client.post(
                "/api/prescription-review/records/PRX-1/transcribe", headers=shadow_admin,
                json={"legibility": "legible"},
            ).status_code,
            403,
        )

        # Operator-declared outage pauses all prescription writes with 503.
        declared = self.client.post(
            "/api/continuity/outage", headers=admin,
            json={"reason": "Local scanner unavailable", "site_code": "SITE-SG-01"},
        )
        self.assertEqual(declared.status_code, 201, declared.get_data(as_text=True))
        outage_blocked = self._intake(clin)
        self.assertEqual(outage_blocked.status_code, 503)
        self.assertEqual(outage_blocked.get_json()["error"], "continuity_outage_active")
        self.assertTrue(verify_audit_chain(self._db())["valid"])


class SchemaMigrationAndScaleTests(unittest.TestCase):
    def test_versioned_schema_migrations_and_i18n_safety_boundary(self):
        from khai_hospital.db import MIGRATIONS, get_schema_status
        from khai_hospital.i18n import get_i18n_bundle

        with tempfile.TemporaryDirectory() as tmp:
            dbp = os.path.join(tmp, "mig.db")
            conn = connect(dbp)
            init_db(conn)
            status1 = get_schema_status(conn)
            init_db(conn)  # idempotent second pass
            status2 = get_schema_status(conn)
            conn.close()

        self.assertEqual(status1["applied_count"], len(MIGRATIONS))
        self.assertEqual(status1["pending_versions"], [])
        self.assertEqual(status2["applied_count"], len(MIGRATIONS))
        self.assertEqual(status2["current_version"], MIGRATIONS[-1][0])

        bundles = get_i18n_bundle()
        self.assertTrue(bundles["en"]["clinical_safety_reviewed"])
        self.assertFalse(bundles["zh-CN"]["clinical_safety_reviewed"])
        self.assertFalse(bundles["hi"]["clinical_safety_reviewed"])

    def test_scale_concurrency_and_dr_benchmark_smoke(self):
        from tools.benchmark_scale_dr import run_scale_dr_benchmark

        report = run_scale_dr_benchmark(patients=120, concurrency=4, requests_per_worker=4)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["total_requests"], 16)
        self.assertEqual(report["failures"], [])
        self.assertEqual(report["drill"]["integrity_check"], "ok")
        self.assertTrue(report["drill"]["audit_chain_valid"])
        self.assertEqual(report["ha_dr_status"], "evidenced")

    def test_portal_topup_b2b_quote_pdf_and_live_payment_adapters(self):
        from unittest.mock import patch
        from khai_hospital import create_app
        from khai_hospital.billing import create_consumer_checkout

        # 1. Public demo request automatically generates localized B2B quote + proposal PDF
        tmp = tempfile.TemporaryDirectory()
        try:
            app = create_app(
                {
                    "DATA_DIR": tmp.name,
                    "DB_PATH": os.path.join(tmp.name, "monetize.db"),
                    "DATA_KEY": Fernet.generate_key().decode("ascii"),
                    "JWT_SECRET": "monetize-jwt-secret-32-bytes-minimum",
                    "DEFAULT_REGION": "SG",
                    "SEED_DEMO": True,
                }
            )
            client = app.test_client()
            admin_tok = client.post(
                "/api/auth/login",
                json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD},
            ).get_json()["token"]
            admin_hdr = {"Authorization": f"Bearer {admin_tok}"}

            r_lead = client.post(
                "/api/sales/demo-request",
                json={
                    "organization": "Metro Cardiac Center",
                    "contact_name": "Dr. Rao",
                    "contact_email": "rao@metrocardiac.example",
                    "country": "IN",
                    "bed_count": 240,
                    "current_system": "HL7 v2 + Legacy HIS",
                    "interests": ["hl7_fhir_integration", "closed_loop_meds"],
                },
            )
            self.assertEqual(r_lead.status_code, 201, r_lead.get_data(as_text=True))
            lead = r_lead.get_json()["lead"]
            quote = lead["recommended_quote"]
            self.assertEqual(quote["currency"], "INR")
            self.assertEqual(quote["recommended_plan_code"], "HOSPITAL_ENTERPRISE")
            self.assertTrue(any(a["code"] == "HL7_PACS_ONBOARDING" for a in quote["one_time_addons"]))

            r_pdf = client.get(f"/api/sales/leads/{lead['lead_uid']}/proposal.pdf", headers=admin_hdr)
            self.assertEqual(r_pdf.status_code, 200)
            self.assertEqual(r_pdf.mimetype, "application/pdf")
            self.assertTrue(r_pdf.data.startswith(b"%PDF"))

            # 2. Portal login + self-serve credit top-up adds 3 credits directly to existing patient
            r_plog = client.post(
                "/api/portal/login",
                json={"access_code": "khai-portal-demo-SGP01-2026", "pin": "246810"},
            )
            pt_hdr = {"Authorization": f"Bearer {r_plog.get_json()['token']}"}
            before = client.get("/api/portal/credits", headers=pt_hdr).get_json()["teleconsult_credits"]
            r_top = client.post("/api/portal/topup", headers=pt_hdr, json={"kind": "credits_3"})
            self.assertEqual(r_top.status_code, 201, r_top.get_data(as_text=True))
            ord_uid = r_top.get_json()["order"]["order_uid"]
            self.assertEqual(r_top.get_json()["order"]["participant_code"], "SGP01")
            r_set = client.post(f"/api/portal/topup/{ord_uid}/confirm-sandbox", headers=pt_hdr, json={})
            self.assertEqual(r_set.status_code, 200)
            self.assertEqual(r_set.get_json()["teleconsult_credits"], before + 3)

            # 3. Gateway adapters route Stripe subscription, PayNow SG, and Razorpay UPI cleanly
            captured_calls = []

            class _FakeResp:
                def __init__(self, body: dict):
                    self._raw = json.dumps(body).encode("utf-8")

                def read(self):
                    return self._raw

                def __enter__(self):
                    return self

                def __exit__(self, *_a):
                    return False

            def _fake_urlopen(req, timeout=15):
                captured_calls.append((req.full_url, req.data.decode("utf-8")))
                if "razorpay.com" in req.full_url:
                    return _FakeResp({"id": "order_rzp_123", "short_url": "https://rzp.io/i/mock"})
                return _FakeResp({"id": "cs_live_123", "url": "https://checkout.stripe.com/pay/mock"})

            conn = connect(os.path.join(tmp.name, "monetize.db"))
            live_cfg = {
                **app.config,
                "PUBLIC_BASE_URL": "https://khai.example",
                "STRIPE_SECRET_KEY": "sk_test_mock_key",
                "RAZORPAY_KEY_ID": "rzp_test_id",
                "RAZORPAY_KEY_SECRET": "rzp_test_sec",
            }
            with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                s_order = create_consumer_checkout(
                    conn, live_cfg, "Asha", "asha@example.com", "CONSUMER_CARE_PRO", "monthly", "SG", "stripe_card", True
                )
                p_order = create_consumer_checkout(
                    conn, live_cfg, "Wei", "wei@example.com", "CONSUMER_CARE_PRO", "monthly", "SG", "paynow_sg", True, addons=["CARE_PACK_3_VISITS"]
                )
                r_order = create_consumer_checkout(
                    conn, live_cfg, "Dev", "dev@example.com", "CONSUMER_CARE_PRO", "monthly", "IN", "razorpay_upi", True
                )
            conn.close()

            self.assertEqual(s_order["provider_mode"], "stripe_live")
            self.assertIn("mode=subscription", captured_calls[0][1])
            self.assertEqual(p_order["provider_mode"], "stripe_live")
            self.assertIn("paynow", captured_calls[1][1])
            self.assertEqual(r_order["provider_mode"], "razorpay_live")
            self.assertEqual(r_order["provider_session_id"], "order_rzp_123")
        finally:
            tmp.cleanup()


class AccessibilityAttributionIncentiveBenchmarkTests(unittest.TestCase):
    """N-03/G-24/G-25/N-07: draft ACR worksheet, attribution, incentive approvals, PHI-free benchmarking."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "gov.db")
        self.app = create_app({
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": self.db_path,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
            "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
            "DEFAULT_REGION": "SG",
            "SEED_DEMO": True,
        })
        self.client = self.app.test_client()

    def tearDown(self):
        try:
            self.tmpdir.cleanup()
        except PermissionError:
            pass

    def _login(self, username: str) -> str:
        res = self.client.post("/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    def _auth(self, token: str):
        return {"Authorization": f"Bearer {token}"}

    def test_acr_draft_is_honest_and_phi_free(self):
        admin = self._auth(self._login("admin"))
        clin = self._auth(self._login("dr.chen"))
        self.assertEqual(self.client.get("/api/admin/accessibility/acr-draft").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/accessibility/acr-draft", headers=clin).status_code, 403)
        res = self.client.get("/api/admin/accessibility/acr-draft", headers=admin)
        self.assertEqual(res.status_code, 200)
        draft = res.get_json()
        self.assertEqual(draft["conformance_status"], "draft_not_conformance")
        self.assertFalse(draft["independent_assessment"])
        self.assertFalse(draft["assistive_technology_user_testing"])
        self.assertEqual(draft["readiness_gap"]["status"], "not_yet_evidenced")
        self.assertTrue(draft["phi_free"])
        self.assertIn("NOT a completed ACR/VPAT", draft["notice"])
        ratings = {c["rating"] for c in draft["criteria"]}
        self.assertIn("Not Evaluated", ratings)
        self.assertIn("Partially Supports", ratings)
        csv_res = self.client.get("/api/admin/accessibility/acr-draft.csv", headers=admin)
        self.assertEqual(csv_res.status_code, 200)
        body = csv_res.get_data(as_text=True)
        self.assertIn("draft_not_conformance", body)
        self.assertNotIn("Amoxicillin", body)
        # Function-level export smoke (same logic as CLI command)
        from khai_hospital.accessibility import build_acr_draft
        conn = connect(self.db_path)
        cfg2 = dict(self.app.config)
        cfg2.setdefault("SHADOW_DB_PATH", "")
        exported = build_acr_draft(conn, cfg2)
        conn.close()
        self.assertEqual(exported["conformance_status"], "draft_not_conformance")
        self.assertFalse(exported["independent_assessment"])

    def test_attribution_is_named_attested_and_has_no_payment_entitlement(self):
        admin = self._auth(self._login("admin"))
        payload = {
            "asset_type": "clinical_rule",
            "asset_id": "rule_hypoglycemia_v1",
            "contributor_name": "Dr. A. Chen",
            "contributor_role": "Clinician",
            "contribution_kind": "authored",
            "statement": "Authored threshold review text",
            "attestation": True,
        }
        res = self.client.post("/api/admin/governance/attributions", headers=admin, json=payload)
        self.assertEqual(res.status_code, 201, res.get_data(as_text=True))
        row = res.get_json()
        self.assertTrue(row["attestation"])
        self.assertIn("Not an IP ownership determination", row["notice"])
        missing = self.client.post("/api/admin/governance/attributions", headers=admin, json={**payload, "attestation": False})
        self.assertEqual(missing.status_code, 403)
        listing = self.client.get("/api/admin/governance/attributions?asset_type=clinical_rule", headers=admin).get_json()
        self.assertEqual(len(listing), 1)
        summary = self.client.get("/api/admin/governance/attributions/summary", headers=admin).get_json()
        self.assertFalse(summary["reward_entitlement"])
        conn = connect(self.db_path)
        audit_json = " ".join(r["detail_json"] for r in conn.execute("SELECT detail_json FROM audit_log WHERE action='contribution_attribution_recorded'").fetchall())
        self.assertNotIn("Dr. A. Chen", audit_json)
        self.assertIn('"reward_entitlement":false', audit_json.lower().replace(' ', ''))
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

    def test_incentive_workflow_requires_segregated_human_approval_and_no_payment_execution(self):
        admin = self._auth(self._login("admin"))
        coord = self._auth(self._login("coord.lin"))
        # find an existing point event from seeded/demo or create one by creating a program/event directly
        conn = connect(self.db_path)
        prog = conn.execute("SELECT program_id FROM incentive_programs LIMIT 1").fetchone()
        if not prog:
            prog_id = "prog_" + uuid.uuid4().hex[:8]
            conn.execute(
                """INSERT INTO incentive_programs (program_id, name, stakeholder_kind, metric, reward_description, active, created_at, created_by)
                   VALUES (?, 'Training recognition', 'nurse', 'training_completed', 'Certificate', 1, ?, 'admin')""",
                (prog_id, now_iso()),
            )
            prog = {"program_id": prog_id}
        event_id = "evt_" + uuid.uuid4().hex[:12]
        conn.execute(
            """INSERT INTO incentive_events (event_id, program_id, username, stakeholder_kind, metric, points, note, evidence_ref, created_at, created_by)
               VALUES (?, ?, 'nurse.lin', 'nurse', 'training_completed', 10, '', '', ?, 'admin')""",
            (event_id, prog["program_id"], now_iso()),
        )
        conn.commit()
        conn.close()

        created = self.client.post("/api/admin/governance/incentives/requests", headers=coord, json={"event_id": event_id})
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        req = created.get_json()
        self.assertEqual(req["status"], "pending_clinical_governance_review")
        self.assertFalse(req["payment_execution"])

        # coordinator cannot review (admin-only)
        bad_reviewer = self.client.post(f"/api/admin/governance/incentives/requests/{req['request_uid']}/review", headers=coord, json={
            "decision": "approved_for_disbursement", "note": "ok", "coi_attestation": True,
        })
        self.assertEqual(bad_reviewer.status_code, 403)

        # admin as different actor can review, but we need requester!=reviewer; request was made by coordinator.siti, admin is fine
        reviewed = self.client.post(f"/api/admin/governance/incentives/requests/{req['request_uid']}/review", headers=admin, json={
            "decision": "approved_for_disbursement",
            "note": "Governance reviewed; no prescribing-linked incentive.",
            "coi_attestation": True,
        })
        self.assertEqual(reviewed.status_code, 200, reviewed.get_data(as_text=True))
        self.assertEqual(reviewed.get_json()["status"], "approved_for_disbursement")

        # approver cannot disburse (segregation)
        bad_disburse = self.client.post(f"/api/admin/governance/incentives/requests/{req['request_uid']}/disbursement", headers=admin, json={
            "disbursement_reference": "HR-PAY-001", "attestation": True,
        })
        self.assertEqual(bad_disburse.status_code, 409)

        # create a second admin to satisfy segregation (approver cannot disburse)
        conn = connect(self.db_path)
        conn.execute(
            """INSERT INTO users (username, display_name, role, department, password_hash, active, created_at)
               VALUES ('admin2', 'Admin Two', 'admin', 'IT', ?, 1, ?)""",
            (hash_password(DEFAULT_STAFF_PASSWORD), now_iso()),
        )
        conn.commit(); conn.close()
        admin2 = self._auth(self._login("admin2"))
        disb = self.client.post(f"/api/admin/governance/incentives/requests/{req['request_uid']}/disbursement", headers=admin2, json={
            "disbursement_reference": "HR-PAY-001", "attestation": True,
        })
        self.assertEqual(disb.status_code, 200, disb.get_data(as_text=True))
        body = disb.get_json()
        self.assertEqual(body["status"], "disbursed")
        self.assertFalse(body["payment_execution"])
        self.assertEqual(body["disbursement_reference"], "HR-PAY-001")

        summary = self.client.get("/api/admin/governance/incentives/summary", headers=admin).get_json()
        self.assertFalse(summary["payment_execution"])
        self.assertIn("per_prescription", summary["prohibited_metrics"])

    def test_federated_benchmark_is_local_only_phi_free_and_k_suppressed(self):
        admin = self._auth(self._login("admin"))
        # prepare a local submission (aggregates only)
        prep = self.client.post("/api/admin/benchmark/submissions", headers=admin, json={
            "site_code": "SITE-SG", "period": "2026-Q4", "k_threshold": 5,
        })
        self.assertEqual(prep.status_code, 201, prep.get_data(as_text=True))
        sub = prep.get_json()
        self.assertTrue(sub["phi_free"])
        self.assertTrue(sub["no_patient_level_data"])
        self.assertNotIn("patient_rows", json.dumps(sub).lower())
        # metrics may be suppressed (null) when below k; that is expected.
        self.assertIn("patient_count", sub["metrics"])

        listed = self.client.get("/api/admin/benchmark/submissions?period=2026-Q4", headers=admin).get_json()
        self.assertGreaterEqual(len(listed), 1)

        # combine refuses <2 sites
        bad = self.client.post("/api/admin/benchmark/combine", headers=admin, json={"submissions": [sub]})
        self.assertEqual(bad.status_code, 400)
        # combine two distinct sites with aggregate-only metrics
        other = {"site_code": "SITE-AU", "metrics": {"patient_count": 10, "active_med_order_count": 10, "pending_proposal_count": 10, "resolved_task_count": 10, "dispense_count": 10, "audit_entry_count": 10, "paper_marker_count": 10}}
        ok = self.client.post("/api/admin/benchmark/combine", headers=admin, json={"submissions": [sub, other], "k_threshold": 5})
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        combined = ok.get_json()
        self.assertFalse(combined["centralised_phi"])
        self.assertFalse(combined["network_transfer"])
        self.assertEqual(combined["site_count"], 2)
        self.assertTrue(combined["phi_free"])

        # refuses forbidden/patient-level-looking payload
        poisoned = {"site_code": "SITE-CN", "metrics": {"patient_count": 5, "active_med_order_count": 5, "pending_proposal_count": 5, "resolved_task_count": 5, "dispense_count": 5, "audit_entry_count": 5, "paper_marker_count": 5, "patient_name": "SGP01"}}
        rej = self.client.post("/api/admin/benchmark/combine", headers=admin, json={"submissions": [sub, poisoned], "k_threshold": 5})
        self.assertEqual(rej.status_code, 400)

        summary = self.client.get("/api/admin/benchmark/summary", headers=admin).get_json()
        self.assertFalse(summary["network_transfer"])
        self.assertTrue(summary["phi_free"])


class GuardAndEvidenceSourceCoverageTests(unittest.TestCase):
    """Regression coverage for every registered mutating route and every cited evidence source."""

    MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
    CLINICAL_TABLES = (
        "patients", "med_orders", "med_dispenses", "agent_proposals",
        "review_tasks", "hl7_inbox", "prescription_review_records", "audit_log",
    )

    @staticmethod
    def _placeholder_path(rule: str) -> str:
        return re.sub(
            r"<(?:[^:>]+:)?[^>]+>",
            lambda m: "1" if m.group(0).startswith("<int:") else "T1",
            rule,
        )

    @staticmethod
    def _mutating_rules(app):
        return sorted(
            (
                (str(r.rule), sorted(set(r.methods) & GuardAndEvidenceSourceCoverageTests.MUTATING))
                for r in app.url_map.iter_rules()
                if set(r.methods) & GuardAndEvidenceSourceCoverageTests.MUTATING
            ),
            key=lambda item: item[0],
        )

    def test_every_mutating_route_is_blocked_in_shadow_mode(self):
        from khai_hospital.shadow import SHADOW_ALLOWED_POST_PATHS, SHADOW_ALLOWED_PREFIXES

        with tempfile.TemporaryDirectory() as tmp:
            app = create_app({
                "DATA_DIR": tmp,
                "DB_PATH": os.path.join(tmp, "guard.db"),
                "SHADOW_DB_PATH": os.path.join(tmp, "guard_shadow.db"),
                "SHADOW_MODE": True,
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
            })
            client = app.test_client()
            login = client.post("/api/auth/login", json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD})
            self.assertEqual(login.status_code, 200, login.get_data(as_text=True))
            headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
            conn = connect(os.path.join(tmp, "guard.db"))
            before = {t: conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]
                      for t in self.CLINICAL_TABLES}
            conn.close()

            rules = self._mutating_rules(app)
            self.assertGreater(len(rules), 100)
            allowed = []
            blocked = 0
            for rule, methods in rules:
                is_allowed = rule in SHADOW_ALLOWED_POST_PATHS or rule.startswith(SHADOW_ALLOWED_PREFIXES)
                if is_allowed:
                    allowed.append(rule)
                    continue
                for method in methods:
                    res = client.open(self._placeholder_path(rule), method=method, headers=headers, json={})
                    self.assertEqual(res.status_code, 403, f"{method} {rule} -> {res.status_code}: {res.get_data(as_text=True)}")
                    body = res.get_json()
                    self.assertEqual(body.get("error"), "shadow_mode_read_only", f"{method} {rule}")
                    self.assertEqual(body.get("clinical_actions"), 0)
                    blocked += 1

            # Allowlist stays tightly bounded to login and the isolated shadow queue.
            self.assertEqual(set(allowed), {
                "/api/auth/login",
                "/api/shadow/sweep",
                "/api/shadow/proposals/<proposal_uid>/review",
            })
            self.assertGreater(blocked, 100)
            conn = connect(os.path.join(tmp, "guard.db"))
            after = {t: conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]
                     for t in self.CLINICAL_TABLES}
            self.assertEqual(before, after)
            self.assertTrue(verify_audit_chain(conn)["valid"])
            conn.close()

    def test_every_mutating_route_is_blocked_during_continuity_outage(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "outage.db")
            app = create_app({
                "DATA_DIR": tmp,
                "DB_PATH": db_path,
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
            })
            client = app.test_client()
            login = client.post("/api/auth/login", json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD})
            self.assertEqual(login.status_code, 200)
            headers = {"Authorization": f"Bearer {login.get_json()['token']}"}
            declared = client.post(
                "/api/continuity/outage", headers=headers,
                json={"reason": "Guard coverage check", "site_code": "SITE-SG-01"},
            )
            self.assertEqual(declared.status_code, 201, declared.get_data(as_text=True))

            conn = connect(db_path)
            before = {t: conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]
                      for t in self.CLINICAL_TABLES}
            conn.close()

            rules = self._mutating_rules(app)
            allowed, blocked = [], 0
            for rule, methods in rules:
                if rule == "/api/auth/login" or rule.startswith("/api/continuity/"):
                    allowed.append(rule)
                    continue
                for method in methods:
                    res = client.open(self._placeholder_path(rule), method=method, headers=headers, json={})
                    self.assertEqual(res.status_code, 503, f"{method} {rule} -> {res.status_code}: {res.get_data(as_text=True)}")
                    body = res.get_json()
                    self.assertEqual(body.get("error"), "continuity_outage_active", f"{method} {rule}")
                    self.assertEqual(body.get("clinical_actions"), 0)
                    blocked += 1

            self.assertTrue(all(r == "/api/auth/login" or r.startswith("/api/continuity/") for r in allowed))
            self.assertGreater(blocked, 100)
            conn = connect(db_path)
            after = {t: conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]
                     for t in self.CLINICAL_TABLES}
            self.assertEqual(before, after)
            self.assertTrue(verify_audit_chain(conn)["valid"])
            conn.close()
            resolve = client.post(
                f"/api/continuity/outage/{declared.get_json()['outage']['outage_uid']}/resolve",
                headers=headers, json={"resolution_note": "Guard coverage check complete"},
            )
            self.assertEqual(resolve.status_code, 200, resolve.get_data(as_text=True))

    def test_all_g21_g26_inspectable_sources_resolve_and_validator_fails_closed(self):
        from khai_hospital.accessibility import DRAFT_CRITERIA
        from khai_hospital.evidence_sources import EXTRA_SURFACES, validate_all_sources, validate_sources

        with tempfile.TemporaryDirectory() as tmp:
            app = create_app({
                "DATA_DIR": tmp,
                "DB_PATH": os.path.join(tmp, "sources.db"),
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
                "SEED_DEMO": True,
            })
            result = validate_all_sources(app=app)
            self.assertEqual(result["unresolved"], [], f"Unresolved sources: {result['unresolved']}")
            self.assertGreaterEqual(result["checked"], 44)
            self.assertEqual(result["g21_rows"], 13)
            self.assertEqual(result["g26_topics"], 12)
            self.assertEqual(result["n03_criteria"], 13)
            self.assertEqual(result["n03_criteria"], len(DRAFT_CRITERIA))
            self.assertEqual(result["extra_surfaces"], len(EXTRA_SURFACES))
            self.assertGreaterEqual(result["extra_surfaces"], 48)
            self.assertGreater(result["cli_command_count"], 20)
            self.assertTrue(result["phi_free"])
            self.assertTrue(result["kinds"].get("flask_route", 0) > 0)
            self.assertTrue(result["kinds"].get("file", 0) > 0)
            self.assertTrue(result["kinds"].get("cli_command", 0) > 0)
            self.assertNotIn("SGP01", json.dumps(result, ensure_ascii=False))

            # Every N-03 criterion cites non-empty, individually resolving inspectable sources.
            for crit in DRAFT_CRITERIA:
                self.assertTrue(crit.get("inspectable_sources"), f"{crit.get('criterion_id')} has no sources")
                sub = validate_sources(crit["inspectable_sources"], app=app)
                self.assertEqual(sub["unresolved"], [], f"{crit.get('criterion_id')}: {sub['unresolved']}")

            # Every EXTRA_SURFACES entry resolves individually, and every Flask entry is an exact rule string.
            exact_rules = {str(r.rule) for r in app.url_map.iter_rules()}
            for surface in EXTRA_SURFACES:
                sub = validate_sources([surface], app=app)
                self.assertEqual(sub["unresolved"], [], f"Extra surface did not resolve: {surface}")
                self.assertEqual(sub["checked"], 1)
                if surface.startswith("/"):
                    self.assertIn(surface, exact_rules, f"Not an exact Flask rule: {surface}")

            # Sub-action routes for G-25 and committee G-05/decision export are present in EXTRA_SURFACES.
            self.assertIn("/api/admin/governance/incentives/requests/<request_uid>/review", EXTRA_SURFACES)
            self.assertIn("/api/admin/governance/incentives/requests/<request_uid>/disbursement", EXTRA_SURFACES)
            self.assertIn("/api/governance/committee/agenda-items/<agenda_item_uid>/coi-links", EXTRA_SURFACES)
            self.assertIn("/api/governance/committee/decisions/<decision_uid>/independent-review", EXTRA_SURFACES)
            self.assertIn("python -m khai_hospital.cli committee-evidence", EXTRA_SURFACES)
            self.assertIn("docs/GOVERNANCE_COMMITTEE_MVP.md", EXTRA_SURFACES)

            negative = validate_sources(
                [
                    "docs/NOT_A_REAL_SOURCE.md",
                    "GET /api/does-not-exist",
                    "python -m khai_hospital.cli no-such-command",
                    "",
                    "/api/admin/governance/incentives/requests/<request_uid>/not-a-real-action",
                    "/api/admin/benchmark/not-a-real-subaction",
                    "/api/governance/committee/agenda-items/<agenda_item_uid>/execute-clinical-action",
                    "/api/governance/intended-use/revisions/delete-all",
                    "python -m khai_hospital.cli acr-draft|no-such-command",
                    "docs/GOVERNANCE_COMMITTEE_MVP_DOES_NOT_EXIST.md",
                ],
                app=app,
            )
            self.assertEqual(len(negative["unresolved"]), 10)
            self.assertEqual(negative["phi_free"], True)


class GovernanceCommitteeTests(unittest.TestCase):
    """G-01/G-02/G-03/G-05 human governance committee MVP (non-clinical records only)."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "committee.db")
        self.app = create_app(
            {
                "DATA_DIR": self.tmpdir.name,
                "DB_PATH": self.db_path,
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
                "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
            }
        )
        self.client = self.app.test_client()
        self._insert_user("indep.rao", "clinician", "Member Rao")
        self._insert_user("indep.mgr", "coordinator", "Member Manager")
        self.h = {
            name: self._auth(self._login(name))
            for name in ("admin", "coord.lin", "dr.chen", "pharm.tan", "rad.kumar", "indep.rao", "indep.mgr")
        }

    def tearDown(self):
        import gc
        gc.collect()
        self.tmpdir.cleanup()

    def _login(self, username: str) -> str:
        res = self.client.post(
            "/api/auth/login",
            json={"username": username, "password": DEFAULT_STAFF_PASSWORD},
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    def _auth(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _insert_user(self, username: str, role: str, display_name: str) -> None:
        conn = connect(self.db_path)
        conn.execute(
            """INSERT INTO users (username, display_name, role, department, password_hash, active, created_at, token_version)
               VALUES (?, ?, ?, 'Clinical Governance', ?, 1, ?, 1)""",
            (username, display_name, role, hash_password(DEFAULT_STAFF_PASSWORD), now_iso()),
        )
        conn.commit()
        conn.close()

    def _insert_disclosure(self, disclosure_id: str, username: str, relationship_type: str = "speaker_fee") -> None:
        conn = connect(self.db_path)
        conn.execute(
            """INSERT INTO conflict_disclosures
               (disclosure_id, username, role, company_name, relationship_type, description, amount_range, status, disclosed_at, expires_at, created_at)
               VALUES (?, ?, 'clinician', 'VendorCo', ?, 'Test COI disclosure', '100-500', 'active', ?, '', ?)""",
            (disclosure_id, username, relationship_type, now_iso(), now_iso()),
        )
        conn.commit()
        conn.close()

    def _insert_engagement(self, engagement_id: str, clinician_username: str) -> None:
        conn = connect(self.db_path)
        conn.execute(
            """INSERT INTO mr_engagements
               (engagement_id, mr_profile_id, company_name, clinician_username, requested_by, purpose, subject, details,
                status, scheduled_at, outcome_notes, created_at, updated_at)
               VALUES (?, 'mrp-test', 'VendorCo', ?, 'mr_user', 'education', 'General drug briefing', '',
                       'completed', ?, '', ?, ?)""",
            (engagement_id, clinician_username, now_iso(), now_iso(), now_iso()),
        )
        conn.commit()
        conn.close()

    def _insert_proposal(self, proposal_uid: str, code: str = "SGP01") -> None:
        conn = connect(self.db_path)
        conn.execute(
            """INSERT INTO agent_proposals
               (proposal_uid, code, agent_name, rule_version, category, priority, title, rationale, evidence_json,
                confidence_note, requires_human_signoff, decision, decision_note, created_at,
                review_rationale, review_basis, reviewer_name, reviewer_qualification, override_reason)
               VALUES (?, ?, 'test_agent', '1.0', 'medication', 'high', 'Synthetic test proposal',
                       'Synthetic agent rationale', ?, 'Test confidence note only', 1, 'pending', '', ?,
                       '', '', '', '', '')""",
            (proposal_uid, code, json.dumps({"patient_code": code, "drug": "Amoxicillin", "note": "synthetic"}), now_iso()),
        )
        conn.commit()
        conn.close()

    def _create_committee(self, quorum: int = 3) -> str:
        r = self.client.post(
            "/api/governance/committee",
            headers=self.h["coord.lin"],
            json={"name": "Clinical AI Governance Committee", "purpose": "Human oversight of decision-support boundaries"},
        )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        cuid = r.get_json()["committee_uid"]
        ch = self.client.post(
            f"/api/governance/committees/{cuid}/charters",
            headers=self.h["coord.lin"],
            json={
                "charter_text": "Charter requiring structured human deliberation, independent review and recorded viewpoints before any governance conclusion.",
                "quorum_members": quorum,
                "independent_member_required": True,
            },
        )
        self.assertEqual(ch.status_code, 201, ch.get_data(as_text=True))
        ch_uid = ch.get_json()["charter_uid"]
        rat = self.client.post(
            f"/api/governance/committee/charters/{ch_uid}/ratify",
            headers=self.h["admin"],
            json={"attestation": True, "ratification_basis": "Hospital board resolution GOV-2026-01"},
        )
        self.assertEqual(rat.status_code, 200, rat.get_data(as_text=True))
        return cuid

    def _appoint(self, cuid: str, username: str, member_role: str = "member", *, independent: bool = False, by: str = "admin"):
        payload = {
            "username": username,
            "member_role": member_role,
            "qualification": "MBBS, clinical governance training",
            "attestation": True,
        }
        if independent:
            payload["is_independent"] = True
            payload["independence_attestation"] = True
        r = self.client.post(f"/api/governance/committees/{cuid}/members", headers=self.h[by], json=payload)
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        return r.get_json()

    def _open_meeting_with_item(self, cuid: str, **item_extra) -> tuple[str, str]:
        m = self.client.post(
            f"/api/governance/committees/{cuid}/meetings",
            headers=self.h["coord.lin"],
            json={"title": "Monthly governance review"},
        )
        self.assertEqual(m.status_code, 201, m.get_data(as_text=True))
        muid = m.get_json()["meeting_uid"]
        o = self.client.post(f"/api/governance/committee/meetings/{muid}/open", headers=self.h["coord.lin"], json={})
        self.assertEqual(o.status_code, 200, o.get_data(as_text=True))
        body = {"title": "Review intended-use and oversight boundaries", "meeting_uid": muid}
        body.update(item_extra)
        a = self.client.post(
            f"/api/governance/committees/{cuid}/agenda-items", headers=self.h["coord.lin"], json=body
        )
        self.assertEqual(a.status_code, 201, a.get_data(as_text=True))
        return muid, a.get_json()["agenda_item_uid"]

    def _position(self, auid: str, who: str, position: str = "support", statement: str = "Reviewed evidence and scope limits.") -> dict:
        r = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/positions",
            headers=self.h[who],
            json={"position": position, "statement": statement},
        )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        return r.get_json()

    def _decide(self, auid: str, decision: str = "approved", who: str = "coord.lin", **extra):
        payload = {
            "decision": decision,
            "rationale": "Committee reviewed intended-use boundaries and preserved human sign-off.",
            "basis": "Charter v1 and oversight audit evidence",
            "views_summary": "Members reviewed scope, oversight and dissent.",
            "coi_review_confirmed": True,
            "coi_review_note": "All linked COI records resolved by named humans before vote.",
            "views_heard_confirmed": True,
            "attestation": True,
        }
        payload.update(extra)
        return self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/decisions", headers=self.h[who], json=payload
        )

    def _constituted_open(self, quorum: int = 3) -> tuple[str, str, str]:
        cuid = self._create_committee(quorum=quorum)
        self._appoint(cuid, "coord.lin", "chair", by="admin")
        self._appoint(cuid, "dr.chen", "member", by="admin")
        self._appoint(cuid, "pharm.tan", "member", by="admin")
        self._appoint(cuid, "indep.rao", "independent_reviewer", independent=True, by="admin")
        muid, auid = self._open_meeting_with_item(cuid)
        return cuid, muid, auid

    def test_default_state_unauthenticated_and_honest_not_constituted(self):
        self.assertEqual(self.client.get("/api/governance/committee/summary").status_code, 401)
        self.assertEqual(self.client.get("/api/governance/committee").status_code, 401)
        self.assertEqual(self.client.post("/api/governance/committee", json={"name": "x"}).status_code, 401)
        self.assertEqual(self.client.get("/api/governance/intended-use/revisions").status_code, 401)
        self.assertEqual(
            self.client.get("/api/governance/committee/decisions/nonexistent/evidence").status_code, 401
        )

        s = self.client.get("/api/governance/committee/summary", headers=self.h["dr.chen"])
        self.assertEqual(s.status_code, 200, s.get_data(as_text=True))
        data = s.get_json()
        self.assertEqual(data["constitution_status"], "not_constituted")
        self.assertEqual(data["committees"], 0)
        self.assertEqual(data["ratified_charters"], 0)
        self.assertEqual(data["active_members"], 0)
        self.assertEqual(data["decisions_total"], 0)
        self.assertFalse(data["local_committee_workflow_present"])
        self.assertFalse(data["hospital_constituted_committee_verified"])
        self.assertFalse(data["independent_committee_accreditation"])
        self.assertFalse(data["regulatory_clearance"])
        self.assertEqual(data["clinical_actions_executed"], 0)
        self.assertTrue(data["phi_free"])

        rev = self.client.get("/api/governance/intended-use/revisions", headers=self.h["dr.chen"]).get_json()
        self.assertEqual(rev["revisions"], [])
        self.assertEqual(rev["local_ratified_count"], 0)
        self.assertTrue(rev["base_status_unchanged"])
        self.assertFalse(rev["regulatory_clearance"])
        self.assertEqual(rev["base_register"]["status"], "draft_for_clinical_governance_review")
        self.assertTrue(all(f["origin"] == "static_baseline_draft" for f in rev["effective_local_view"]))

        base = self.client.get("/api/governance/intended-use", headers=self.h["dr.chen"]).get_json()
        self.assertEqual(base["version"], rev["base_register"]["version"])
        self.assertEqual(base["status"], "draft_for_clinical_governance_review")

    def test_rbac_charter_attestation_no_self_appointment_and_membership_end(self):
        for who in ("dr.chen", "pharm.tan", "rad.kumar"):
            r = self.client.post(
                "/api/governance/committee", headers=self.h[who], json={"name": "X", "purpose": "Y"}
            )
            self.assertEqual(r.status_code, 403)

        c = self.client.post(
            "/api/governance/committee", headers=self.h["coord.lin"], json={"name": "Gov C", "purpose": "Oversight"}
        )
        self.assertEqual(c.status_code, 201, c.get_data(as_text=True))
        cuid = c.get_json()["committee_uid"]

        ch = self.client.post(
            f"/api/governance/committees/{cuid}/charters",
            headers=self.h["coord.lin"],
            json={"charter_text": "Charter text long enough to be valid for committee review.", "quorum_members": 3},
        )
        self.assertEqual(ch.status_code, 201)
        ch_uid = ch.get_json()["charter_uid"]
        self.assertEqual(ch.get_json()["status"], "draft")

        rat_url = f"/api/governance/committee/charters/{ch_uid}/ratify"
        self.assertEqual(
            self.client.post(rat_url, headers=self.h["coord.lin"], json={"attestation": True, "ratification_basis": "x"}).status_code,
            403,
        )
        no_att = self.client.post(rat_url, headers=self.h["admin"], json={"ratification_basis": "Board ref 1"})
        self.assertEqual(no_att.status_code, 403)
        self.assertEqual(no_att.get_json()["error"], "attestation_required")
        no_basis = self.client.post(rat_url, headers=self.h["admin"], json={"attestation": True})
        self.assertEqual(no_basis.status_code, 400)
        ok = self.client.post(rat_url, headers=self.h["admin"], json={"attestation": True, "ratification_basis": "Board ref 1"})
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        self.assertEqual(ok.get_json()["status"], "ratified")
        again = self.client.post(rat_url, headers=self.h["admin"], json={"attestation": True, "ratification_basis": "Again"})
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.get_json()["error"], "charter_not_draft")

        ch2 = self.client.post(
            f"/api/governance/committees/{cuid}/charters",
            headers=self.h["coord.lin"],
            json={"charter_text": "Second version of charter text with revised quorum.", "quorum_members": 4},
        ).get_json()
        self.assertEqual(ch2["version"], 2)
        detail_mid = self.client.get(f"/api/governance/committees/{cuid}", headers=self.h["coord.lin"]).get_json()
        statuses = {c["version"]: c["status"] for c in detail_mid["charters"]}
        self.assertEqual(statuses[1], "ratified")
        self.assertEqual(statuses[2], "draft")
        self.client.post(
            f"/api/governance/committee/charters/{ch2['charter_uid']}/ratify",
            headers=self.h["admin"],
            json={"attestation": True, "ratification_basis": "Board ref 2"},
        )
        detail_after = self.client.get(f"/api/governance/committees/{cuid}", headers=self.h["coord.lin"]).get_json()
        statuses_after = {c["version"]: c["status"] for c in detail_after["charters"]}
        self.assertEqual(statuses_after, {1: "superseded", 2: "ratified"})

        self_app = self.client.post(
            f"/api/governance/committees/{cuid}/members",
            headers=self.h["admin"],
            json={"username": "admin", "member_role": "chair", "qualification": "MD", "attestation": True},
        )
        self.assertEqual(self_app.status_code, 403)
        self.assertEqual(self_app.get_json()["error"], "self_appointment_not_allowed")
        self_app2 = self.client.post(
            f"/api/governance/committees/{cuid}/members",
            headers=self.h["coord.lin"],
            json={"username": "coord.lin", "member_role": "chair", "qualification": "MHA", "attestation": True},
        )
        self.assertEqual(self_app2.status_code, 403)

        self.assertEqual(
            self.client.post(
                f"/api/governance/committees/{cuid}/members",
                headers=self.h["dr.chen"],
                json={"username": "pharm.tan", "qualification": "BPharm", "attestation": True},
            ).status_code,
            403,
        )

        ind_missing = self.client.post(
            f"/api/governance/committees/{cuid}/members",
            headers=self.h["admin"],
            json={"username": "indep.rao", "qualification": "MBBS", "is_independent": True, "attestation": True},
        )
        self.assertEqual(ind_missing.status_code, 403)
        self.assertEqual(ind_missing.get_json()["error"], "attestation_required")
        no_att_m = self.client.post(
            f"/api/governance/committees/{cuid}/members",
            headers=self.h["admin"],
            json={"username": "indep.rao", "qualification": "MBBS"},
        )
        self.assertEqual(no_att_m.status_code, 403)
        unknown = self.client.post(
            f"/api/governance/committees/{cuid}/members",
            headers=self.h["admin"],
            json={"username": "no.such.user", "qualification": "MBBS", "attestation": True},
        )
        self.assertEqual(unknown.status_code, 400)
        phi_qual = self.client.post(
            f"/api/governance/committees/{cuid}/members",
            headers=self.h["admin"],
            json={"username": "indep.rao", "qualification": "MBBS SGP01", "attestation": True},
        )
        self.assertEqual(phi_qual.status_code, 400)
        self.assertEqual(phi_qual.get_json()["error"], "phi_not_allowed")

        m1 = self._appoint(cuid, "indep.rao", "independent_reviewer", independent=True, by="admin")
        dup = self.client.post(
            f"/api/governance/committees/{cuid}/members",
            headers=self.h["admin"],
            json={"username": "indep.rao", "qualification": "MBBS", "attestation": True},
        )
        self.assertEqual(dup.status_code, 409)

        _, auid = self._open_meeting_with_item(cuid)
        self.assertEqual(
            self.client.post(
                f"/api/governance/committee/members/{m1['member_uid']}/end",
                headers=self.h["admin"],
                json={"attestation": True},
            ).status_code,
            400,
        )
        ended = self.client.post(
            f"/api/governance/committee/members/{m1['member_uid']}/end",
            headers=self.h["admin"],
            json={"attestation": True, "reason": "Term ended by board resolution"},
        )
        self.assertEqual(ended.status_code, 200)
        self.assertEqual(ended.get_json()["status"], "ended")
        vote = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/positions",
            headers=self.h["indep.rao"],
            json={"position": "support", "statement": "Should be refused."},
        )
        self.assertEqual(vote.status_code, 403)
        self.assertEqual(vote.get_json()["error"], "not_committee_member")

    def test_minutes_immutability_and_agenda_link_validation(self):
        cuid = self._create_committee()
        m = self.client.post(
            f"/api/governance/committees/{cuid}/meetings", headers=self.h["coord.lin"], json={"title": "M1"}
        ).get_json()
        muid = m["meeting_uid"]
        early = self.client.post(
            f"/api/governance/committee/meetings/{muid}/minutes",
            headers=self.h["coord.lin"],
            json={"minutes_text": "Draft minutes"},
        )
        self.assertEqual(early.status_code, 409)
        self.assertEqual(early.get_json()["error"], "meeting_not_started")
        self.client.post(f"/api/governance/committee/meetings/{muid}/open", headers=self.h["coord.lin"], json={})
        draft = self.client.post(
            f"/api/governance/committee/meetings/{muid}/minutes",
            headers=self.h["coord.lin"],
            json={"minutes_text": "Members A and B discussed; dissent noted from C."},
        )
        self.assertEqual(draft.get_json()["minutes_status"], "draft")
        no_att = self.client.post(
            f"/api/governance/committee/meetings/{muid}/minutes",
            headers=self.h["coord.lin"],
            json={"minutes_text": "Members A and B discussed.", "approve": True},
        )
        self.assertEqual(no_att.status_code, 403)
        app = self.client.post(
            f"/api/governance/committee/meetings/{muid}/minutes",
            headers=self.h["coord.lin"],
            json={"minutes_text": "Approved minutes recording all viewpoints.", "approve": True, "attestation": True},
        )
        self.assertEqual(app.get_json()["minutes_status"], "approved")
        edit = self.client.post(
            f"/api/governance/committee/meetings/{muid}/minutes",
            headers=self.h["coord.lin"],
            json={"minutes_text": "Trying to overwrite history.", "approve": True, "attestation": True},
        )
        self.assertEqual(edit.status_code, 409)
        self.assertEqual(edit.get_json()["error"], "minutes_already_approved")

        self.client.post(
            f"/api/governance/committee/meetings/{muid}/close",
            headers=self.h["coord.lin"],
            json={"attestation": True},
        )
        closed_add = self.client.post(
            f"/api/governance/committees/{cuid}/agenda-items",
            headers=self.h["coord.lin"],
            json={"title": "Late item", "meeting_uid": muid},
        )
        self.assertEqual(closed_add.status_code, 409)
        self.assertEqual(closed_add.get_json()["error"], "meeting_closed")

        m2 = self.client.post(
            f"/api/governance/committees/{cuid}/meetings", headers=self.h["coord.lin"], json={"title": "M2"}
        ).get_json()
        self.client.post(f"/api/governance/committee/meetings/{m2['meeting_uid']}/open", headers=self.h["coord.lin"], json={})
        self.assertEqual(
            self.client.post(
                f"/api/governance/committees/{cuid}/agenda-items",
                headers=self.h["coord.lin"],
                json={"title": "X", "meeting_uid": m2["meeting_uid"], "proposal_uid": "prop-does-not-exist"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                f"/api/governance/committees/{cuid}/agenda-items",
                headers=self.h["coord.lin"],
                json={"title": "X", "meeting_uid": m2["meeting_uid"], "intended_use_revision_uid": "iur-does-not-exist"},
            ).status_code,
            404,
        )
        phi_sum = self.client.post(
            f"/api/governance/committees/{cuid}/agenda-items",
            headers=self.h["coord.lin"],
            json={"title": "Clean title", "summary": "References AUS03", "meeting_uid": m2["meeting_uid"]},
        )
        self.assertEqual(phi_sum.status_code, 400)
        self.assertEqual(phi_sum.get_json()["error"], "phi_not_allowed")

        other_c = self.client.post(
            "/api/governance/committee", headers=self.h["coord.lin"], json={"name": "Other C", "purpose": "Other"}
        ).get_json()["committee_uid"]
        cross = self.client.post(
            f"/api/governance/committees/{other_c}/agenda-items",
            headers=self.h["coord.lin"],
            json={"title": "Cross", "meeting_uid": m2["meeting_uid"]},
        )
        self.assertEqual(cross.status_code, 400)
        self.assertEqual(cross.get_json()["error"], "meeting_committee_mismatch")

    def test_decision_quorum_chair_independent_and_dissent_rules(self):
        cuid = self.client.post(
            "/api/governance/committee", headers=self.h["coord.lin"], json={"name": "C", "purpose": "P"}
        ).get_json()["committee_uid"]
        ch_uid = self.client.post(
            f"/api/governance/committees/{cuid}/charters",
            headers=self.h["coord.lin"],
            json={"charter_text": "Charter text for governance deliberation and review.", "quorum_members": 4, "independent_member_required": True},
        ).get_json()["charter_uid"]
        self._appoint(cuid, "coord.lin", "chair")
        self._appoint(cuid, "dr.chen", "member")
        self._appoint(cuid, "pharm.tan", "member")
        self._appoint(cuid, "admin", "member", by="coord.lin")
        self._appoint(cuid, "indep.rao", "independent_reviewer", independent=True)
        muid, auid = self._open_meeting_with_item(cuid)

        early_dec = self._decide(auid)
        self.assertEqual(early_dec.status_code, 409)
        self.assertEqual(early_dec.get_json()["error"], "charter_not_ratified")

        self.client.post(
            f"/api/governance/committee/charters/{ch_uid}/ratify",
            headers=self.h["admin"],
            json={"attestation": True, "ratification_basis": "Board ratification"},
        )

        self.assertEqual(self._decide(auid, who="dr.chen").status_code, 403)
        admin_not_chair = self._decide(auid, who="admin")
        self.assertEqual(admin_not_chair.status_code, 403)
        self.assertEqual(admin_not_chair.get_json()["error"], "chair_role_required")

        proxy = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/positions",
            headers=self.h["dr.chen"],
            json={"username": "pharm.tan", "position": "support", "statement": "Proxy"},
        )
        self.assertEqual(proxy.status_code, 400)
        self.assertEqual(proxy.get_json()["error"], "cannot_record_for_another_member")
        non_member = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/positions",
            headers=self.h["rad.kumar"],
            json={"position": "support", "statement": "Not a member"},
        )
        self.assertEqual(non_member.status_code, 403)
        self.assertEqual(non_member.get_json()["error"], "not_committee_member")

        self._position(auid, "coord.lin", "support")
        self._position(auid, "dr.chen", "support")
        self._position(auid, "admin", "support")
        q_short = self._decide(auid)
        self.assertEqual(q_short.status_code, 409)
        self.assertEqual(q_short.get_json()["error"], "quorum_not_met")

        self._position(auid, "indep.rao", "right_to_refuse", "I refuse to endorse this scope without local safety data.")
        no_minority = self._decide(auid, minority_views="")
        self.assertEqual(no_minority.status_code, 400)
        self.assertEqual(no_minority.get_json()["error"], "dissent_summary_required")

        no_views_ack = self._decide(auid, views_heard_confirmed=False, minority_views="Refusal recorded from independent member")
        self.assertEqual(no_views_ack.status_code, 403)
        self.assertEqual(no_views_ack.get_json()["error"], "attestation_required")
        no_coi_ack = self._decide(auid, coi_review_confirmed=False, minority_views="Refusal recorded from independent member")
        self.assertEqual(no_coi_ack.status_code, 403)
        self.assertEqual(no_coi_ack.get_json()["error"], "attestation_required")

        phi_rat = self._decide(auid, rationale="Decision citing IND04 directly", minority_views="Refusal noted")
        self.assertEqual(phi_rat.status_code, 400)
        self.assertEqual(phi_rat.get_json()["error"], "phi_not_allowed")

        self.client.post(f"/api/governance/committee/meetings/{muid}/close", headers=self.h["coord.lin"], json={"attestation": True})
        closed_dec = self._decide(auid, minority_views="Refusal recorded from independent member")
        self.assertEqual(closed_dec.status_code, 409)
        self.assertEqual(closed_dec.get_json()["error"], "meeting_not_open")
        self.client.post(f"/api/governance/committee/meetings/{muid}/open", headers=self.h["coord.lin"], json={})

        ok = self._decide(
            auid, decision="deferred", rationale="Deferred pending local safety data requested by independent member.",
            minority_views="indep.rao exercised right-to-refuse until local safety data is tabled.",
        )
        self.assertEqual(ok.status_code, 201, ok.get_data(as_text=True))
        d = ok.get_json()
        self.assertEqual(d["decision"], "deferred")
        self.assertEqual(d["right_to_refuse_count"], 1)
        self.assertEqual(d["support_count"], 3)
        self.assertEqual(d["quorum_present"], 4)
        self.assertFalse(d["clinical_action_executed"])
        self.assertIn("never", d["notice"].lower())

        dup_dec = self._decide(auid, minority_views="x")
        self.assertEqual(dup_dec.status_code, 409)
        self.assertEqual(dup_dec.get_json()["error"], "decision_already_recorded")
        late_pos = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/positions",
            headers=self.h["dr.chen"],
            json={"position": "support", "statement": "Late vote"},
        )
        self.assertEqual(late_pos.status_code, 409)
        self.assertEqual(late_pos.get_json()["error"], "item_already_decided")

    def test_independent_member_presence_requirement(self):
        cuid = self._create_committee(quorum=2)
        self._appoint(cuid, "coord.lin", "chair")
        self._appoint(cuid, "dr.chen", "member")
        self._appoint(cuid, "indep.rao", "independent_reviewer", independent=True)
        _, auid = self._open_meeting_with_item(cuid)
        self._position(auid, "coord.lin", "support")
        self._position(auid, "dr.chen", "support")
        r = self._decide(auid)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"], "independent_member_absent")

    def test_coi_links_recusal_gates_and_reviewer_conflict_summary(self):
        cuid, muid, auid = self._constituted_open(quorum=3)
        self._insert_disclosure("cd-chen-1", "dr.chen", "speaker_fee")
        self._insert_disclosure("cd-tan-1", "pharm.tan", "advisory")
        self._insert_engagement("eng-chen-1", "dr.chen")

        nm = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/coi-links",
            headers=self.h["coord.lin"],
            json={"subject_username": "rad.kumar", "link_kind": "disclosure", "disclosure_id": "cd-chen-1", "attestation": True},
        )
        self.assertEqual(nm.status_code, 400)
        self.assertEqual(nm.get_json()["error"], "not_committee_member")

        mm = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/coi-links",
            headers=self.h["coord.lin"],
            json={"subject_username": "dr.chen", "link_kind": "disclosure", "disclosure_id": "cd-tan-1", "attestation": True},
        )
        self.assertEqual(mm.status_code, 400)
        self.assertEqual(mm.get_json()["error"], "disclosure_subject_mismatch")

        l1 = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/coi-links",
            headers=self.h["coord.lin"],
            json={"subject_username": "dr.chen", "link_kind": "disclosure", "disclosure_id": "cd-chen-1", "attestation": True, "rationale": "Check speaker fee relevance"},
        )
        self.assertEqual(l1.status_code, 201, l1.get_data(as_text=True))
        l1_uid = l1.get_json()["link_uid"]
        self.assertEqual(l1.get_json()["recusal_status"], "under_review")

        other_rec = self.client.post(
            f"/api/governance/committee/coi-links/{l1_uid}/recusal",
            headers=self.h["pharm.tan"],
            json={"recusal_status": "recused", "rationale": "Proxy recusal", "attestation": True},
        )
        self.assertEqual(other_rec.status_code, 403)

        self.assertEqual(
            self.client.post(
                f"/api/governance/committee/coi-links/{l1_uid}/recusal",
                headers=self.h["dr.chen"],
                json={"recusal_status": "recused", "rationale": "Conflict"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/governance/committee/coi-links/{l1_uid}/recusal",
                headers=self.h["dr.chen"],
                json={"recusal_status": "maybe", "rationale": "Conflict", "attestation": True},
            ).status_code,
            400,
        )

        l2 = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/coi-links",
            headers=self.h["coord.lin"],
            json={"subject_username": "pharm.tan", "link_kind": "engagement", "engagement_id": "eng-chen-1", "attestation": True},
        )
        self.assertEqual(l2.status_code, 400)
        self.assertEqual(l2.get_json()["error"], "engagement_subject_mismatch")
        l2 = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/coi-links",
            headers=self.h["coord.lin"],
            json={"subject_username": "dr.chen", "link_kind": "engagement", "engagement_id": "eng-chen-1", "attestation": True},
        )
        self.assertEqual(l2.status_code, 201)

        self.client.post(
            f"/api/governance/committee/coi-links/{l1_uid}/recusal",
            headers=self.h["dr.chen"],
            json={"recusal_status": "recused", "rationale": "Recusing myself from speaker-fee item discussion.", "attestation": True},
        )

        rec_vote = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/positions",
            headers=self.h["dr.chen"],
            json={"position": "support", "statement": "Trying to vote while recused"},
        )
        self.assertEqual(rec_vote.status_code, 403)
        self.assertEqual(rec_vote.get_json()["error"], "member_recused")

        self._position(auid, "coord.lin", "support")
        self._position(auid, "pharm.tan", "support")
        self._position(auid, "indep.rao", "support")

        blocked = self._decide(auid)
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.get_json()["error"], "unresolved_coi_review")

        l2_uid = l2.get_json()["link_uid"]
        res2 = self.client.post(
            f"/api/governance/committee/coi-links/{l2_uid}/recusal",
            headers=self.h["admin"],
            json={"recusal_status": "no_recusal_required", "rationale": "Reviewed generic engagement; l1 recusal already covers dr.chen.", "attestation": True},
        )
        self.assertEqual(res2.status_code, 200)

        self.assertEqual(
            self.client.get(f"/api/governance/committee/agenda-items/{auid}/conflicts", headers=self.h["dr.chen"]).status_code,
            403,
        )
        conf = self.client.get(f"/api/governance/committee/agenda-items/{auid}/conflicts", headers=self.h["admin"])
        self.assertEqual(conf.status_code, 200)
        conf_body = conf.get_json()
        self.assertTrue(conf_body["phi_free"])
        self.assertGreaterEqual(conf_body["recused_member_count"], 1)
        self.assertIn("disclosure_count", conf_body["member_conflict_summaries"][0])
        self.assertNotIn("General drug briefing", json.dumps(conf_body))

        ok = self._decide(auid, decision="approved")
        self.assertEqual(ok.status_code, 201, ok.get_data(as_text=True))
        self.assertEqual(ok.get_json()["quorum_present"], 3)

        # Recused independent member (pharm.tan is not independent, indep.rao not recused; verify recused independent blocked via indep check on member_recused path):
        rev_non_ind = self.client.post(
            f"/api/governance/committee/decisions/{ok.get_json()['decision_uid']}/independent-review",
            headers=self.h["dr.chen"],
            json={"review_outcome": "concurs", "cited_basis": "x", "review_rationale": "x", "attestation": True},
        )
        self.assertEqual(rev_non_ind.status_code, 403)
        self.assertEqual(rev_non_ind.get_json()["error"], "not_independent_reviewer")

    def test_independent_review_segregation_override_rationale_and_evidence_export(self):
        cuid, muid, auid = self._constituted_open(quorum=3)
        for who in ("coord.lin", "dr.chen", "indep.rao"):
            self._position(auid, who, "support")
        dec = self._decide(auid)
        self.assertEqual(dec.status_code, 201, dec.get_data(as_text=True))
        duid = dec.get_json()["decision_uid"]
        rev_url = f"/api/governance/committee/decisions/{duid}/independent-review"

        spoof = self.client.post(
            rev_url, headers=self.h["indep.rao"],
            json={"reviewer_username": "pharm.tan", "review_outcome": "concurs", "cited_basis": "Charter", "review_rationale": "OK", "attestation": True},
        )
        self.assertEqual(spoof.status_code, 400)
        self.assertEqual(spoof.get_json()["error"], "reviewer_spoofing")

        non_ind = self.client.post(
            rev_url, headers=self.h["dr.chen"],
            json={"review_outcome": "concurs", "cited_basis": "Charter", "review_rationale": "OK", "attestation": True},
        )
        self.assertEqual(non_ind.status_code, 403)
        self.assertEqual(non_ind.get_json()["error"], "not_independent_reviewer")

        no_override = self.client.post(
            rev_url, headers=self.h["indep.rao"],
            json={"review_outcome": "non_concurrence_override", "cited_basis": "Charter", "review_rationale": "Non-concurrence", "attestation": True},
        )
        self.assertEqual(no_override.status_code, 400)
        self.assertEqual(no_override.get_json()["error"], "override_rationale_required")

        self._insert_disclosure("cd-rao-1", "indep.rao", "advisory")
        l_rao = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/coi-links",
            headers=self.h["coord.lin"],
            json={"subject_username": "indep.rao", "link_kind": "disclosure", "disclosure_id": "cd-rao-1", "attestation": True},
        )
        self.assertEqual(l_rao.status_code, 201)
        coi_block = self.client.post(
            rev_url, headers=self.h["indep.rao"],
            json={"review_outcome": "concurs", "cited_basis": "Charter", "review_rationale": "OK", "attestation": True},
        )
        self.assertEqual(coi_block.status_code, 409)
        self.assertEqual(coi_block.get_json()["error"], "reviewer_coi_under_review")
        self.client.post(
            f"/api/governance/committee/coi-links/{l_rao.get_json()['link_uid']}/recusal",
            headers=self.h["indep.rao"],
            json={"recusal_status": "no_recusal_required", "rationale": "Reviewed disclosure scope; unrelated to agenda topic.", "attestation": True},
        )

        ok = self.client.post(
            rev_url, headers=self.h["indep.rao"],
            json={
                "review_outcome": "non_concurrence_override",
                "reviewer_qualification": "Clinical governance fellow, MBBS",
                "cited_basis": "Local oversight SOP v3 and charter section 4",
                "review_rationale": "Committee rationale did not adequately weigh minority refusal.",
                "override_rationale": "Non-concurrence recorded: require supplementary local safety review before scope expansion.",
                "attestation": True,
            },
        )
        self.assertEqual(ok.status_code, 201, ok.get_data(as_text=True))
        self.assertEqual(ok.get_json()["reviewer_username"], "indep.rao")
        self.assertEqual(ok.get_json()["reviewer_account_role"], "clinician")
        self.assertEqual(ok.get_json()["member_role"], "independent_reviewer")

        ev = self.client.get(f"/api/governance/committee/decisions/{duid}/evidence", headers=self.h["dr.chen"])
        self.assertEqual(ev.status_code, 200)
        evb = ev.get_json()
        self.assertTrue(evb["independent_review"])
        self.assertTrue(evb["independent_review_recorded"])
        self.assertTrue(evb["phi_free"])
        self.assertFalse(evb["clinical_action_executed"])
        self.assertEqual(evb["independent_reviews"][0]["review_outcome"], "non_concurrence_override")
        self.assertIn("non-concurrence", evb["independent_reviews"][0]["override_rationale"].lower())
        self.assertEqual(
            evb["independent_reviews"][0]["conflict_context_summary"]["reviewer_recusal_status"],
            "no_recusal_required",
        )
        self.assertIsInstance(evb["independent_reviews"][0]["reviewer_conflict_review_required"], bool)
        self.assertEqual(evb["independent_reviews"][0]["conflict_context_summary"]["disclosure_count"], 1)
        # Free-text company_name / subject is not in the PHI-free summary
        self.assertNotIn("VendorCo", json.dumps(evb["independent_reviews"][0]["conflict_context_summary"]))

        csv_res = self.client.get(f"/api/governance/committee/decisions/{duid}/evidence.csv", headers=self.h["dr.chen"])
        self.assertEqual(csv_res.status_code, 200)
        csv_text = csv_res.get_data(as_text=True)
        self.assertNotIn("\r\n", csv_text)
        self.assertIn("independent_review", csv_text.splitlines()[0])
        self.assertIn("non_concurrence_override", csv_text)
        self.assertIn("reviewer_account_role", csv_text.splitlines()[0])

        # Author of intended-use revision cannot independently review a decision linked to it.
        iu = self.client.post(
            "/api/governance/intended-use/revisions",
            headers=self.h["indep.mgr"],
            json={
                "function_id": "medication_safety_loop",
                "name": "Medication safety loop draft revision",
                "intended_use": "Support pharmacist and clinician review of medication safety drafts only.",
                "not_intended_for": "Autonomous prescribing or dispensing.",
                "human_oversight": "Named pharmacist and clinician review and sign-off required.",
            },
        )
        self.assertEqual(iu.status_code, 201, iu.get_data(as_text=True))
        self._appoint(cuid, "indep.mgr", "independent_reviewer", independent=True, by="admin")
        _, auid2 = self._open_meeting_with_item(cuid, intended_use_revision_uid=iu.get_json()["revision_uid"])
        for who in ("coord.lin", "dr.chen", "pharm.tan", "indep.rao"):
            self._position(auid2, who, "support")
        dec2_not_chair = self._decide(auid2, who="indep.mgr")
        self.assertEqual(dec2_not_chair.status_code, 403)
        self.assertEqual(dec2_not_chair.get_json()["error"], "chair_role_required")
        dec2 = self._decide(auid2, who="coord.lin")
        self.assertEqual(dec2.status_code, 201, dec2.get_data(as_text=True))

        ev2_before = self.client.get(f"/api/governance/committee/decisions/{dec2.get_json()['decision_uid']}/evidence", headers=self.h["admin"]).get_json()
        self.assertFalse(ev2_before["independent_review"])
        self.assertFalse(ev2_before["independent_review_recorded"])

        author_review = self.client.post(
            f"/api/governance/committee/decisions/{dec2.get_json()['decision_uid']}/independent-review",
            headers=self.h["indep.mgr"],
            json={"review_outcome": "concurs", "cited_basis": "Charter", "review_rationale": "Self-authored IU review attempt", "attestation": True},
        )
        self.assertEqual(author_review.status_code, 403)
        self.assertEqual(author_review.get_json()["error"], "reviewer_not_independent")

        # Linked proposal decider exclusion: proposal decided_by = indep.rao on a new linked proposal item.
        self._insert_proposal("prop-ind-test-1", "CHN02")
        conn = connect(self.db_path)
        conn.execute("UPDATE agent_proposals SET decided_by = 'indep.rao' WHERE proposal_uid = 'prop-ind-test-1'")
        conn.commit()
        conn.close()
        _, auid3 = self._open_meeting_with_item(cuid, proposal_uid="prop-ind-test-1")
        for who in ("coord.lin", "dr.chen", "pharm.tan", "indep.rao"):
            self._position(auid3, who, "support")
        dec3 = self._decide(auid3, who="coord.lin")
        self.assertEqual(dec3.status_code, 201, dec3.get_data(as_text=True))
        pdec_rev = self.client.post(
            f"/api/governance/committee/decisions/{dec3.get_json()['decision_uid']}/independent-review",
            headers=self.h["indep.rao"],
            json={"review_outcome": "concurs", "cited_basis": "Charter", "review_rationale": "Already decided linked proposal", "attestation": True},
        )
        self.assertEqual(pdec_rev.status_code, 403)
        self.assertEqual(pdec_rev.get_json()["error"], "reviewer_not_independent")

        # Recused independent reviewer cannot record independent review.
        self._insert_disclosure("cd-rao-2", "indep.rao", "speaker_fee")
        # Use a fresh agenda item so recusal link on it marks indep.rao recused
        _, auid4 = self._open_meeting_with_item(cuid)
        l_rec = self.client.post(
            f"/api/governance/committee/agenda-items/{auid4}/coi-links",
            headers=self.h["coord.lin"],
            json={"subject_username": "indep.rao", "link_kind": "disclosure", "disclosure_id": "cd-rao-2", "attestation": True},
        ).get_json()
        self.client.post(
            f"/api/governance/committee/coi-links/{l_rec['link_uid']}/recusal",
            headers=self.h["indep.rao"],
            json={"recusal_status": "recused", "rationale": "Recused from reviewing this item.", "attestation": True},
        )
        # Record decision via other members (quorum=3 needs 3 non-recused voters: coord.lin, dr.chen, pharm.tan)
        for who in ("coord.lin", "dr.chen", "pharm.tan"):
            self._position(auid4, who, "support")
        # Independent member recused -> if charter requires independent member, quorum present excludes recused independent member
        d4_resp = self._decide(auid4, who="coord.lin")
        self.assertEqual(d4_resp.status_code, 409)
        self.assertEqual(d4_resp.get_json()["error"], "independent_member_absent")

    def test_reconsideration_preserves_history_and_blocks_self_review(self):
        cuid, muid, auid = self._constituted_open(quorum=3)
        for who in ("coord.lin", "dr.chen", "indep.rao"):
            self._position(auid, who, "support")
        first = self._decide(auid, rationale="Original rationale retained immutably.")
        self.assertEqual(first.status_code, 201, first.get_data(as_text=True))
        d1 = first.get_json()["decision_uid"]
        self.assertEqual(first.get_json()["support_count"], 3)

        req_url = f"/api/governance/committee/decisions/{d1}/reconsideration-requests"
        self.assertEqual(
            self.client.post(req_url, headers=self.h["dr.chen"], json={"reason": "New data", "new_evidence_basis": "Audit"}).status_code,
            403,
        )
        # Requested by coord.lin (a coordinator) so self-review reaches the self-review gate (not just route RBAC).
        rr = self.client.post(
            req_url, headers=self.h["coord.lin"],
            json={"reason": "New local audit evidence indicates higher override rate.", "new_evidence_basis": "Oversight export batch 2", "attestation": True},
        )
        self.assertEqual(rr.status_code, 201, rr.get_data(as_text=True))
        ruid = rr.get_json()["request_uid"]
        self.assertEqual(rr.get_json()["status"], "pending")

        self_rev = self.client.post(
            f"/api/governance/committee/reconsideration-requests/{ruid}/review",
            headers=self.h["coord.lin"],
            json={"review_decision": "accepted_for_reconsideration", "review_rationale": "Self review", "attestation": True},
        )
        self.assertEqual(self_rev.status_code, 403)
        self.assertEqual(self_rev.get_json()["error"], "self_review_not_allowed")

        self.assertEqual(
            self.client.post(
                req_url, headers=self.h["pharm.tan"],
                json={"reason": "Duplicate", "new_evidence_basis": "Same", "attestation": True},
            ).status_code,
            409,
        )

        acc = self.client.post(
            f"/api/governance/committee/reconsideration-requests/{ruid}/review",
            headers=self.h["admin"],
            json={"review_decision": "accepted_for_reconsideration", "review_rationale": "New evidence merits reconsideration.", "attestation": True},
        )
        self.assertEqual(acc.status_code, 200, acc.get_data(as_text=True))

        self._position(auid, "coord.lin", "support", "Maintains support with revised conditions.")
        self._position(auid, "dr.chen", "oppose", "Revised: new override data requires deferral.")

        no_recon_of = self._decide(auid)
        self.assertEqual(no_recon_of.status_code, 409)
        self.assertEqual(no_recon_of.get_json()["error"], "decision_already_recorded")

        second = self._decide(
            auid, decision="deferred", reconsideration_of=d1,
            rationale="Reconsidered and deferred pending override review.",
            minority_views="dr.chen opposed based on new override data.",
        )
        self.assertEqual(second.status_code, 201, second.get_data(as_text=True))
        d2 = second.get_json()["decision_uid"]
        self.assertNotEqual(d1, d2)
        self.assertEqual(second.get_json()["reconsideration_of"], d1)
        self.assertEqual(second.get_json()["superseded_by"], "")

        detail = self.client.get(f"/api/governance/committee/agenda-items/{auid}", headers=self.h["admin"]).get_json()
        decisions = {x["decision_uid"]: x for x in detail["decisions"]}
        self.assertEqual(len(decisions), 2)
        self.assertEqual(decisions[d1]["decision"], "approved")
        self.assertEqual(decisions[d1]["rationale"], "Original rationale retained immutably.")
        self.assertEqual(decisions[d1]["support_count"], 3)
        self.assertEqual(decisions[d1]["superseded_by"], d2)
        self.assertEqual(decisions[d2]["support_count"], 2)
        self.assertEqual(decisions[d2]["oppose_count"], 1)
        self.assertEqual(decisions[d2]["superseded_by"], "")
        self.assertEqual(decisions[d2]["decision"], "deferred")

        ev_old = self.client.get(f"/api/governance/committee/decisions/{d1}/evidence", headers=self.h["admin"]).get_json()
        self.assertEqual(ev_old["decision"]["superseded_by"], d2)
        self.assertEqual(ev_old["reconsideration_requests"][0]["status"], "consumed")
        self.assertEqual(ev_old["reconsideration_requests"][0]["consumed_by_decision_uid"], d2)

        third = self._decide(auid, reconsideration_of=d2, minority_views="x")
        self.assertEqual(third.status_code, 409)
        self.assertEqual(third.get_json()["error"], "reconsideration_not_accepted")

    def test_reconsideration_declined_path(self):
        cuid, muid, auid = self._constituted_open(quorum=3)
        for who in ("coord.lin", "dr.chen", "indep.rao"):
            self._position(auid, who, "support")
        d = self._decide(auid)
        self.assertEqual(d.status_code, 201)
        duid = d.get_json()["decision_uid"]
        rr = self.client.post(
            f"/api/governance/committee/decisions/{duid}/reconsideration-requests",
            headers=self.h["pharm.tan"],
            json={"reason": "Request review", "new_evidence_basis": "Claimed new basis", "attestation": True},
        ).get_json()
        self.assertEqual(
            self.client.post(
                f"/api/governance/committee/reconsideration-requests/{rr['request_uid']}/review",
                headers=self.h["indep.mgr"],
                json={"review_decision": "declined", "review_rationale": "Basis insufficient", "attestation": True},
            ).status_code,
            200,
        )
        still_blocked = self._decide(auid, reconsideration_of=duid)
        self.assertEqual(still_blocked.status_code, 409)
        self.assertEqual(still_blocked.get_json()["error"], "reconsideration_not_accepted")

    def test_intended_use_revision_ratification_lifecycle(self):
        from khai_hospital.intended_use import INTENDED_USE_VERSION, get_intended_use_register

        base_before = self.client.get("/api/governance/intended-use", headers=self.h["dr.chen"]).get_json()
        self.assertEqual(base_before, get_intended_use_register())

        bad_fn = self.client.post(
            "/api/governance/intended-use/revisions", headers=self.h["coord.lin"],
            json={"function_id": "Bad Function!", "name": "X", "intended_use": "Y", "not_intended_for": "Z", "human_oversight": "H"},
        )
        self.assertEqual(bad_fn.status_code, 400)
        missing = self.client.post(
            "/api/governance/intended-use/revisions", headers=self.h["coord.lin"],
            json={"function_id": "medication_safety_loop", "name": "X"},
        )
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(
            self.client.post(
                "/api/governance/intended-use/revisions", headers=self.h["dr.chen"],
                json={"function_id": "medication_safety_loop", "name": "X", "intended_use": "Y", "not_intended_for": "Z", "human_oversight": "H"},
            ).status_code,
            403,
        )

        cuid = self._create_committee(quorum=3)
        self._appoint(cuid, "coord.lin", "chair")
        self._appoint(cuid, "dr.chen", "member")
        self._appoint(cuid, "indep.rao", "independent_reviewer", independent=True)
        muid = self.client.post(
            f"/api/governance/committees/{cuid}/meetings", headers=self.h["coord.lin"], json={"title": "IU meeting"}
        ).get_json()["meeting_uid"]
        self.client.post(f"/api/governance/committee/meetings/{muid}/open", headers=self.h["coord.lin"], json={})

        def make_rev(label: str):
            r = self.client.post(
                "/api/governance/intended-use/revisions",
                headers=self.h["coord.lin"],
                json={
                    "function_id": "medication_safety_loop",
                    "version_label": label,
                    "name": "Medication safety loop (local draft)",
                    "intended_use": "Surface medication safety drafts to a named pharmacist and clinician for review only.",
                    "not_intended_for": "Autonomous prescribing, dispensing, diagnosis or booking.",
                    "human_oversight": "Named pharmacist and clinician review and explicit sign-off; audit log review.",
                },
            )
            self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
            self.assertEqual(r.get_json()["status"], "draft")
            self.assertEqual(r.get_json()["supersedes_version"], INTENDED_USE_VERSION)
            return r.get_json()["revision_uid"]

        def vote_item(title: str, rev_uid: str, decision_kind: str) -> dict:
            a = self.client.post(
                f"/api/governance/committees/{cuid}/agenda-items",
                headers=self.h["coord.lin"],
                json={"title": title, "intended_use_revision_uid": rev_uid, "meeting_uid": muid},
            )
            self.assertEqual(a.status_code, 201, a.get_data(as_text=True))
            auid = a.get_json()["agenda_item_uid"]
            self.assertEqual(a.get_json()["topic_kind"], "intended_use")
            for who in ("coord.lin", "dr.chen", "indep.rao"):
                self._position(auid, who, "support" if decision_kind == "approved" else "oppose", f"Vote on {title}")
            kw = {} if decision_kind == "approved" else {"minority_views": "Majority rejected revision text."}
            d = self._decide(auid, decision=decision_kind, **kw)
            self.assertEqual(d.status_code, 201, d.get_data(as_text=True))
            return d.get_json()

        rev_rej = make_rev("2026-12-29.local.reject1")
        vote_item("Reject first IU draft", rev_rej, "rejected")
        rev1_row = self.client.get("/api/governance/intended-use/revisions", headers=self.h["admin"]).get_json()
        row_rej = next(x for x in rev1_row["revisions"] if x["revision_uid"] == rev_rej)
        self.assertEqual(row_rej["status"], "rejected")
        self.assertEqual(rev1_row["local_ratified_count"], 0)

        rev_ok = make_rev("2026-12-29.local.ratified1")
        d_ok = vote_item("Approve second IU draft", rev_ok, "approved")
        view = self.client.get("/api/governance/intended-use/revisions", headers=self.h["dr.chen"]).get_json()
        self.assertEqual(view["local_ratified_count"], 1)
        self.assertTrue(view["base_status_unchanged"])
        row_ok = next(x for x in view["revisions"] if x["revision_uid"] == rev_ok)
        self.assertEqual(row_ok["status"], "ratified")
        self.assertEqual(row_ok["ratified_decision_uid"], d_ok["decision_uid"])
        self.assertEqual(row_ok["ratified_by"], "coord.lin")
        self.assertTrue(row_ok["ratified_at"])
        self.assertTrue(row_ok["attestation"])
        eff = next(x for x in view["effective_local_view"] if x["function_id"] == "medication_safety_loop")
        self.assertEqual(eff["origin"], "local_committee_ratified_revision")
        self.assertEqual(eff["version_label"], "2026-12-29.local.ratified1")
        for other in view["effective_local_view"]:
            if other["function_id"] != "medication_safety_loop":
                self.assertEqual(other["origin"], "static_baseline_draft")

        m2 = self.client.post(
            f"/api/governance/committees/{cuid}/meetings", headers=self.h["coord.lin"], json={"title": "IU meeting 2"}
        ).get_json()["meeting_uid"]
        self.client.post(f"/api/governance/committee/meetings/{m2}/open", headers=self.h["coord.lin"], json={})
        again = self.client.post(
            f"/api/governance/committees/{cuid}/agenda-items",
            headers=self.h["coord.lin"],
            json={"title": "Re-add ratified", "intended_use_revision_uid": rev_ok, "meeting_uid": m2},
        )
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.get_json()["error"], "iu_revision_not_draft")

        # A new ratified revision supersedes the previous ratified revision for the same function.
        rev_v2 = make_rev("2026-12-29.local.ratified2")
        vote_item("Approve third IU draft", rev_v2, "approved")
        view2 = self.client.get("/api/governance/intended-use/revisions", headers=self.h["admin"]).get_json()
        r_old = next(x for x in view2["revisions"] if x["revision_uid"] == rev_ok)
        r_new = next(x for x in view2["revisions"] if x["revision_uid"] == rev_v2)
        self.assertEqual(r_old["status"], "superseded")
        self.assertEqual(r_new["status"], "ratified")
        self.assertEqual(view2["local_ratified_count"], 1)

        base_after = self.client.get("/api/governance/intended-use", headers=self.h["dr.chen"]).get_json()
        self.assertEqual(base_after, base_before)
        self.assertIn("not fda clearance", r_new["notice"].lower())

    def test_phi_guard_no_patient_phi_in_exports_and_audit_and_no_clinical_mutation(self):
        cuid, muid, auid = self._constituted_open(quorum=3)
        base_conn = connect(self.db_path)
        med_orders_before = base_conn.execute("SELECT COUNT(*) FROM med_orders WHERE code = 'SGP01'").fetchone()[0]
        base_conn.close()
        self._insert_proposal("prop-phi-committee-1", "SGP01")

        phi_title = self.client.post(
            f"/api/governance/committees/{cuid}/agenda-items",
            headers=self.h["coord.lin"],
            json={"title": "Review SGP01 medication plan", "meeting_uid": muid},
        )
        self.assertEqual(phi_title.status_code, 400)
        self.assertEqual(phi_title.get_json()["error"], "phi_not_allowed")
        for code in ("CHN02", "AUS03", "IND04", "SGP01"):
            r = self.client.post(
                f"/api/governance/committee/agenda-items/{auid}/positions",
                headers=self.h["dr.chen"],
                json={"position": "support", "statement": f"Position referencing {code}"},
            )
            self.assertEqual(r.status_code, 400, code)
            self.assertEqual(r.get_json()["error"], "phi_not_allowed")

        _, auid_phi = self._open_meeting_with_item(
            cuid,
            title="Governance review of proposal process",
            proposal_uid="prop-phi-committee-1",
            summary="Process review only; no patient data.",
            patient_code="SGP01",
            patient_id="SGP01",
            mrn="SGP01",
        )
        marker = "UniqueRationaleMarkerText789"
        for who in ("coord.lin", "dr.chen", "pharm.tan"):
            self._position(auid_phi, who, "support")
        self._position(auid_phi, "indep.rao", "oppose", "Independent member records dissent on governance scope.")
        dec = self._decide(
            auid_phi, decision="amendment_requested", rationale=f"{marker} governance wording amendment only.",
            minority_views="indep.rao dissent on governance scope recorded.",
            extra_patient_code="SGP01",
        )
        self.assertEqual(dec.status_code, 201, dec.get_data(as_text=True))
        duid = dec.get_json()["decision_uid"]
        self.assertEqual(dec.get_json()["oppose_count"], 1)
        self.assertFalse(dec.get_json()["clinical_action_executed"])

        rev = self.client.post(
            f"/api/governance/committee/decisions/{duid}/independent-review",
            headers=self.h["indep.rao"],
            json={
                "review_outcome": "concurs_with_conditions",
                "reviewer_qualification": "Clinical governance fellow",
                "cited_basis": "Charter v1 section 2",
                "review_rationale": "Concur with governance wording amendment condition.",
                "override_rationale": "Condition: amend governance template wording before next review.",
                "attestation": True,
            },
        )
        self.assertEqual(rev.status_code, 201, rev.get_data(as_text=True))

        # Linked agent_proposals row untouched (decision still pending, no clinical action).
        conn = connect(self.db_path)
        try:
            prop = conn.execute(
                "SELECT decision, code FROM agent_proposals WHERE proposal_uid = 'prop-phi-committee-1'"
            ).fetchone()
            med_orders_after = conn.execute("SELECT COUNT(*) FROM med_orders WHERE code = 'SGP01'").fetchone()[0]
            audit_rows = [
                dict(r) for r in conn.execute(
                    "SELECT action, detail_json FROM audit_log WHERE action LIKE 'governance_%'"
                ).fetchall()
            ]
            chain_valid = verify_audit_chain(conn)["valid"]
        finally:
            conn.close()
        self.assertEqual(prop["decision"], "pending")
        self.assertEqual(prop["code"], "SGP01")
        # No new prescriptions/med orders created for the linked patient by committee actions
        self.assertEqual(med_orders_after, med_orders_before)

        ev_json = self.client.get(f"/api/governance/committee/decisions/{duid}/evidence", headers=self.h["admin"])
        self.assertEqual(ev_json.status_code, 200)
        ev_txt = ev_json.get_data(as_text=True)
        ev = json.loads(ev_txt)
        self.assertTrue(ev["independent_review"])
        self.assertEqual(ev["decision"]["rationale"], f"{marker} governance wording amendment only.")
        self.assertEqual(len(ev["dissent_and_refusal_positions"]), 1)
        self.assertIn("dissent on governance scope", ev["dissent_and_refusal_positions"][0]["statement"])
        for forbidden in ("SGP01", "CHN02", "AUS03", "IND04", "Amoxicillin", "Metformin", "Dr. A. Chen"):
            self.assertNotIn(forbidden, ev_txt, f"{forbidden} leaked into decision evidence JSON")

        bulk_json = self.client.get("/api/governance/committee/evidence-export", headers=self.h["dr.chen"])
        self.assertEqual(bulk_json.status_code, 200)
        self.assertEqual(bulk_json.get_json()["count"], 1)
        bulk_csv = self.client.get("/api/governance/committee/evidence-export.csv", headers=self.h["dr.chen"])
        self.assertEqual(bulk_csv.status_code, 200)
        self.assertNotIn("\r\n", bulk_csv.get_data(as_text=True))
        for forbidden in ("SGP01", "CHN02", "AUS03", "IND04", "Amoxicillin", "Metformin", "Dr. A. Chen"):
            self.assertNotIn(forbidden, bulk_csv.get_data(as_text=True))

        self.assertGreater(len(audit_rows), 10)
        for row in audit_rows:
            self.assertNotIn("SGP01", row["detail_json"], row["action"])
            self.assertNotIn("CHN02", row["detail_json"], row["action"])
            self.assertNotIn("Dr. A. Chen", row["detail_json"], row["action"])
            self.assertNotIn(marker, row["detail_json"], row["action"])
            self.assertNotIn("indep.rao", row["detail_json"], row["action"])
        self.assertTrue(chain_valid)

    def test_radiologist_mdt_member_can_vote_and_staff_read_routes(self):
        cuid = self._create_committee(quorum=3)
        self._appoint(cuid, "coord.lin", "chair")
        self._appoint(cuid, "rad.kumar", "member")  # role radiologist_mdt
        self._appoint(cuid, "indep.rao", "independent_reviewer", independent=True)
        muid, auid = self._open_meeting_with_item(cuid)

        r = self.client.post(
            f"/api/governance/committee/agenda-items/{auid}/positions",
            headers=self.h["rad.kumar"],
            json={"position": "support", "statement": "Radiology review supports oversight boundary."},
        )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        self._position(auid, "coord.lin", "support")
        self._position(auid, "indep.rao", "support")
        d = self._decide(auid)
        self.assertEqual(d.status_code, 201, d.get_data(as_text=True))
        duid = d.get_json()["decision_uid"]

        for path in (
            "/api/governance/committee",
            f"/api/governance/committees/{cuid}",
            "/api/governance/committee/summary",
            f"/api/governance/committee/agenda-items/{auid}",
            f"/api/governance/committee/decisions/{duid}/evidence",
            "/api/governance/intended-use/revisions",
        ):
            res = self.client.get(path, headers=self.h["rad.kumar"])
            self.assertEqual(res.status_code, 200, f"{path}: {res.get_data(as_text=True)}")
            self.assertTrue(res.get_json()["phi_free"])

        self.assertEqual(
            self.client.post(f"/api/governance/committee/meetings/{muid}/close", headers=self.h["dr.chen"], json={"attestation": True}).status_code,
            403,
        )

    def test_committee_evidence_cli_json_and_csv_phi_free_and_lf(self):
        from khai_hospital import cli

        self._insert_proposal("prop-cli-1", "IND04")
        cuid = self._create_committee(quorum=3)
        self._appoint(cuid, "coord.lin", "chair")
        self._appoint(cuid, "dr.chen", "member")
        self._appoint(cuid, "indep.rao", "independent_reviewer", independent=True)
        _, auid = self._open_meeting_with_item(cuid, proposal_uid="prop-cli-1")
        for who in ("coord.lin", "dr.chen", "indep.rao"):
            self._position(auid, who, "support")
        d = self._decide(auid)
        self.assertEqual(d.status_code, 201, d.get_data(as_text=True))

        # Also verify default unconstituted export via a second empty database path
        out_json = os.path.join(self.tmpdir.name, "committee-cli.json")
        out_csv = os.path.join(self.tmpdir.name, "committee-cli.csv")
        env = {
            "KHAI_DB_PATH": self.db_path,
            "KHAI_DATA_DIR": self.tmpdir.name,
            "KHAI_DATA_KEY": Fernet.generate_key().decode("ascii"),
            "KHAI_ENV": "development",
        }
        with patch.dict(os.environ, env, clear=False):
            with patch("sys.argv", ["prog", "committee-evidence", "--format", "json", "--output", out_json]):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(), 0)
            with patch("sys.argv", ["prog", "committee-evidence", "--format", "csv", "--output", out_csv]):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(), 0)

        jtxt = Path(out_json).read_text(encoding="utf-8")
        ctxt = Path(out_csv).read_text(encoding="utf-8")
        j = json.loads(jtxt)
        self.assertTrue(j["summary"]["phi_free"])
        self.assertEqual(j["summary"]["clinical_actions_executed"], 0)
        self.assertFalse(j["summary"]["hospital_constituted_committee_verified"])
        self.assertFalse(j["summary"]["regulatory_clearance"])
        self.assertEqual(j["evidence"]["count"], 1)
        self.assertNotIn("\r\n", ctxt)
        for forbidden in ("SGP01", "CHN02", "AUS01", "IND04", "IND01", "Amoxicillin", "Metformin", "Dr. A. Chen"):
            self.assertNotIn(forbidden, jtxt)
            self.assertNotIn(forbidden, ctxt)
        self.assertIn("prop-cli-1", jtxt)




class PaymentGatewayIntegrationTests(unittest.TestCase):
    """Native Stripe/Razorpay webhook verification, event normalization, and read-only reconciliation."""

    STRIPE_WEBHOOK_SECRET = "whsec_test_stripe_signing_secret_32b"
    RAZORPAY_WEBHOOK_SECRET = "rzp_test_webhook_signing_secret_32b"

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "payments.db")
        self.app = create_app(
            {
                "DATA_DIR": self.tmpdir.name,
                "DB_PATH": self.db_path,
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "test-jwt-secret-for-unit-tests-only-32bytes",
                "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
                "STRIPE_WEBHOOK_SECRET": self.STRIPE_WEBHOOK_SECRET,
                "RAZORPAY_WEBHOOK_SECRET": self.RAZORPAY_WEBHOOK_SECRET,
                "STRIPE_SECRET_KEY": "sk_test_mock_key",
                "RAZORPAY_KEY_ID": "rzp_test_id",
                "RAZORPAY_KEY_SECRET": "rzp_test_secret",
                "PUBLIC_BASE_URL": "https://khai.example",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
            }
        )
        self.client = self.app.test_client()
        self.admin_headers = {"Authorization": f"Bearer {self._login('admin')}"}

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str) -> str:
        res = self.client.post(
            "/api/auth/login", json={"username": username, "password": DEFAULT_STAFF_PASSWORD}
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return res.get_json()["token"]

    @staticmethod
    def _stripe_sig(body: bytes, secret: str, ts: int | None = None) -> str:
        import hmac
        import time

        stamp = int(time.time()) if ts is None else ts
        digest = hmac.new(secret.encode("utf-8"), f"{stamp}.".encode("utf-8") + body, hashlib.sha256).hexdigest()
        return f"t={stamp},v1={digest}"

    @staticmethod
    def _razorpay_sig(body: bytes, secret: str) -> str:
        import hmac

        return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()

    @staticmethod
    def _fake_urlopen_factory(calls: list, responses: dict[str, dict]):
        class _FakeResp:
            def __init__(self, body: dict):
                self._raw = json.dumps(body).encode("utf-8")

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

        def _fake_urlopen(req, timeout=15):
            calls.append(req)
            for fragment, body in responses.items():
                if fragment in req.full_url:
                    return _FakeResp(body)
            raise AssertionError(f"Unexpected outbound URL: {req.full_url}")

        return _fake_urlopen

    def _create_live_order(self, *, region: str = "SG", payment_method: str = "stripe_card"):
        calls: list = []
        responses = (
            {"api.stripe.com/v1/checkout/sessions": {"id": "cs_test_live_1", "url": "https://checkout.stripe.com/pay/mock"}}
            if payment_method.startswith("stripe") or payment_method in ("paynow_sg", "alipay_wechat")
            else {"api.razorpay.com/v1/payment_links": {"id": "plink_test_1", "short_url": "https://rzp.io/i/mock"}}
        )
        with patch("urllib.request.urlopen", side_effect=self._fake_urlopen_factory(calls, responses)):
            res = self.client.post(
                "/api/store/checkout",
                json={
                    "buyer_name": "Asha Rao",
                    "buyer_email": "asha@example.com",
                    "plan_code": "CONSUMER_CARE_PRO",
                    "billing_cycle": "monthly",
                    "region_code": region,
                    "payment_method": payment_method,
                    "accepted_terms": True,
                },
            )
        self.assertEqual(res.status_code, 201, res.get_data(as_text=True))
        return res.get_json()["order"], calls

    def test_signature_verification_rejects_invalid_stale_and_conflicting_headers(self):
        from khai_hospital.billing import verify_razorpay_signature, verify_stripe_signature

        body = b'{"event_id":"evt_sig_1","invoice_uid":"INV-1"}'
        self.assertEqual(
            verify_stripe_signature(body, self._stripe_sig(body, self.STRIPE_WEBHOOK_SECRET, ts=1000), self.STRIPE_WEBHOOK_SECRET, now_ts=1000),
            True,
        )
        self.assertEqual(
            verify_stripe_signature(body, self._stripe_sig(body, self.STRIPE_WEBHOOK_SECRET, ts=1000), self.STRIPE_WEBHOOK_SECRET, now_ts=1000 + 301),
            False,
        )
        self.assertEqual(verify_stripe_signature(body, self._stripe_sig(body, "wrong-secret"), self.STRIPE_WEBHOOK_SECRET), False)
        self.assertEqual(verify_razorpay_signature(body, self._razorpay_sig(body, self.RAZORPAY_WEBHOOK_SECRET), self.RAZORPAY_WEBHOOK_SECRET), True)
        self.assertEqual(verify_razorpay_signature(body, "deadbeef", self.RAZORPAY_WEBHOOK_SECRET), False)

        bad = self.client.post(
            "/api/billing/webhooks/payment",
            data=body,
            headers={"Content-Type": "application/json", "Stripe-Signature": self._stripe_sig(body, "wrong")},
        )
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(bad.get_json()["error"], "invalid_signature")

        mixed = self.client.post(
            "/api/billing/webhooks/payment",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": self._stripe_sig(body, self.STRIPE_WEBHOOK_SECRET),
                "X-Khai-Signature": sign_webhook_payload(body, "test-webhook-secret-32-bytes"),
            },
        )
        self.assertEqual(mixed.status_code, 401)
        self.assertEqual(mixed.get_json()["message"], "conflicting_webhook_signatures")

    def test_stripe_native_webhook_settles_and_idempotently_deduplicates(self):
        from khai_hospital.billing import verify_stripe_signature

        order, calls = self._create_live_order(payment_method="stripe_card")
        self.assertEqual(order["provider_mode"], "stripe_live")
        self.assertEqual(order["provider_session_id"], "cs_test_live_1")
        idem = {k.lower(): v for k, v in calls[0].headers.items()}.get("idempotency-key")
        self.assertEqual(idem, f"khai-invoice-{order['invoice_uid']}")

        stripe_event = {
            "id": "evt_stripe_paid_1",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_live_1",
                    "amount_total": int(round(order["total_amount"] * 100)),
                    "currency": order["currency"].lower(),
                    "metadata": {"invoice_uid": order["invoice_uid"], "order_uid": order["order_uid"]},
                }
            },
        }
        body = json.dumps(stripe_event).encode("utf-8")
        headers = {"Content-Type": "application/json", "Stripe-Signature": self._stripe_sig(body, self.STRIPE_WEBHOOK_SECRET)}

        bad = self.client.post("/api/billing/webhooks/payment", data=body, headers={**headers, "Stripe-Signature": self._stripe_sig(body, "wrong")})
        self.assertEqual(bad.status_code, 401)
        conn = connect(self.db_path)
        self.assertEqual(conn.execute("SELECT status FROM invoices WHERE invoice_uid = ?", (order["invoice_uid"],)).fetchone()["status"], "pending_checkout")
        conn.close()

        ok = self.client.post("/api/billing/webhooks/payment", data=body, headers=headers)
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        self.assertEqual(ok.get_json()["provider"], "stripe")
        self.assertEqual(ok.get_json()["status"], "paid")

        replay = self.client.post("/api/billing/webhooks/payment", data=body, headers=headers)
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.get_json()["idempotent_replay"])

        conn = connect(self.db_path)
        self.assertEqual(conn.execute("SELECT status FROM invoices WHERE invoice_uid = ?", (order["invoice_uid"],)).fetchone()["status"], "paid")
        self.assertEqual(conn.execute("SELECT status FROM consumer_orders WHERE order_uid = ?", (order["order_uid"],)).fetchone()["status"], "active")
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()
        self.assertTrue(verify_stripe_signature(body, headers["Stripe-Signature"], self.STRIPE_WEBHOOK_SECRET))

    def test_razorpay_native_webhook_settles_and_informational_event_does_not(self):
        order, calls = self._create_live_order(region="IN", payment_method="razorpay_upi")
        self.assertEqual(order["provider_mode"], "razorpay_live")

        paid = {
            "event": "payment_link.paid",
            "payload": {
                "payment_link": {
                    "entity": {
                        "id": "plink_test_1",
                        "amount": int(round(order["total_amount"] * 100)),
                        "currency": "INR",
                        "notes": {"invoice_uid": order["invoice_uid"], "order_uid": order["order_uid"]},
                    }
                }
            },
        }
        body = json.dumps(paid).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-Razorpay-Signature": self._razorpay_sig(body, self.RAZORPAY_WEBHOOK_SECRET),
            "X-Razorpay-Event-Id": "rzp_evt_paid_1",
        }
        ok = self.client.post("/api/billing/webhooks/payment", data=body, headers=headers)
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        self.assertEqual(ok.get_json()["provider"], "razorpay")
        self.assertEqual(ok.get_json()["status"], "paid")

        failed_order, _ = self._create_live_order(region="IN", payment_method="razorpay_upi")
        failed = {
            "event": "payment.failed",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_fail_1",
                        "amount": int(round(failed_order["total_amount"] * 100)),
                        "currency": "INR",
                        "notes": {"invoice_uid": failed_order["invoice_uid"], "order_uid": failed_order["order_uid"]},
                    }
                }
            },
        }
        fbody = json.dumps(failed).encode("utf-8")
        fheaders = {"Content-Type": "application/json", "X-Razorpay-Signature": self._razorpay_sig(fbody, self.RAZORPAY_WEBHOOK_SECRET)}
        rec = self.client.post("/api/billing/webhooks/payment", data=fbody, headers=fheaders)
        self.assertEqual(rec.status_code, 200, rec.get_data(as_text=True))
        self.assertEqual(rec.get_json()["status"], "recorded")
        conn = connect(self.db_path)
        self.assertEqual(
            conn.execute("SELECT status FROM invoices WHERE invoice_uid = ?", (failed_order["invoice_uid"],)).fetchone()["status"],
            "pending_checkout",
        )
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

    def test_webhook_rejects_amount_currency_and_provider_mismatches(self):
        order, _ = self._create_live_order(payment_method="stripe_card")
        base = {
            "id": "evt_stripe_bad_amount",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_live_1",
                    "amount_total": 100,
                    "currency": order["currency"].lower(),
                    "metadata": {"invoice_uid": order["invoice_uid"]},
                }
            },
        }
        body = json.dumps(base).encode("utf-8")
        r = self.client.post(
            "/api/billing/webhooks/payment",
            data=body,
            headers={"Content-Type": "application/json", "Stripe-Signature": self._stripe_sig(body, self.STRIPE_WEBHOOK_SECRET)},
        )
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["message"], "webhook_amount_mismatch")

        wrong_provider = {
            "event": "payment_link.paid",
            "payload": {
                "payment_link": {
                    "entity": {
                        "id": "plink_mismatch",
                        "amount": int(round(order["total_amount"] * 100)),
                        "currency": order["currency"],
                        "notes": {"invoice_uid": order["invoice_uid"]},
                    }
                }
            },
        }
        pbody = json.dumps(wrong_provider).encode("utf-8")
        r2 = self.client.post(
            "/api/billing/webhooks/payment",
            data=pbody,
            headers={"Content-Type": "application/json", "X-Razorpay-Signature": self._razorpay_sig(pbody, self.RAZORPAY_WEBHOOK_SECRET)},
        )
        self.assertEqual(r2.status_code, 400)
        self.assertEqual(r2.get_json()["message"], "webhook_provider_mismatch")

        conn = connect(self.db_path)
        self.assertEqual(conn.execute("SELECT status FROM invoices WHERE invoice_uid = ?", (order["invoice_uid"],)).fetchone()["status"], "pending_checkout")
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

        # A validly signed event must also match the stored order and checkout session.
        swapped = {
            "id": "evt_stripe_swapped_session",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_other_session",
                    "amount_total": int(round(order["total_amount"] * 100)),
                    "currency": order["currency"].lower(),
                    "metadata": {"invoice_uid": order["invoice_uid"], "order_uid": order["order_uid"]},
                }
            },
        }
        sbody = json.dumps(swapped).encode("utf-8")
        r3 = self.client.post(
            "/api/billing/webhooks/payment",
            data=sbody,
            headers={"Content-Type": "application/json", "Stripe-Signature": self._stripe_sig(sbody, self.STRIPE_WEBHOOK_SECRET)},
        )
        self.assertEqual(r3.status_code, 400)
        self.assertEqual(r3.get_json()["message"], "webhook_session_mismatch")

        wrong_order = json.dumps(
            {
                "id": "evt_stripe_swapped_order",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_test_live_1",
                        "amount_total": int(round(order["total_amount"] * 100)),
                        "currency": order["currency"].lower(),
                        "metadata": {"invoice_uid": order["invoice_uid"], "order_uid": "ORD-OTHER"},
                    }
                },
            }
        ).encode("utf-8")
        r4 = self.client.post(
            "/api/billing/webhooks/payment",
            data=wrong_order,
            headers={"Content-Type": "application/json", "Stripe-Signature": self._stripe_sig(wrong_order, self.STRIPE_WEBHOOK_SECRET)},
        )
        self.assertEqual(r4.status_code, 400)
        self.assertEqual(r4.get_json()["message"], "webhook_order_mismatch")

    def test_admin_gateway_reconciliation_is_read_only_and_rbac_gated(self):
        sandbox_order, _ = self._create_live_order(payment_method="stripe_card")
        # Sandbox/no-key fallback path: force provider_mode to sandbox in DB.
        conn = connect(self.db_path)
        conn.execute("UPDATE consumer_orders SET provider_mode = 'sandbox' WHERE order_uid = ?", (sandbox_order["order_uid"],))
        conn.commit()
        conn.close()
        sb = self.client.get(f"/api/admin/billing/reconcile/{sandbox_order['order_uid']}", headers=self.admin_headers)
        self.assertEqual(sb.status_code, 200)
        self.assertFalse(sb.get_json()["remote_checked"])
        self.assertEqual(sb.get_json()["remote_status"], "local_only")
        self.assertTrue(sb.get_json()["settlement_requires_signed_webhook"])

        live_order, _ = self._create_live_order(payment_method="stripe_card")
        calls: list = []
        responses = {
            "api.stripe.com/v1/checkout/sessions/cs_test_live_1": {
                "id": "cs_test_live_1",
                "payment_status": "paid",
                "status": "complete",
                "amount_total": int(round(live_order["total_amount"] * 100)),
                "currency": live_order["currency"].lower(),
            }
        }
        with patch("urllib.request.urlopen", side_effect=self._fake_urlopen_factory(calls, responses)):
            rec = self.client.get(f"/api/admin/billing/reconcile/{live_order['order_uid']}", headers=self.admin_headers)
        self.assertEqual(rec.status_code, 200, rec.get_data(as_text=True))
        body = rec.get_json()
        self.assertTrue(body["remote_checked"])
        self.assertEqual(body["remote_status"], "paid")
        self.assertTrue(body["matches_invoice"])
        self.assertEqual(calls[0].get_method(), "GET")
        conn = connect(self.db_path)
        self.assertEqual(conn.execute("SELECT status FROM invoices WHERE invoice_uid = ?", (live_order["invoice_uid"],)).fetchone()["status"], "pending_checkout")
        conn.close()

        unauth = self.client.get(f"/api/admin/billing/reconcile/{live_order['order_uid']}")
        self.assertIn(unauth.status_code, (401, 403))
        clin = self.client.get(
            f"/api/admin/billing/reconcile/{live_order['order_uid']}",
            headers={"Authorization": f"Bearer {self._login('dr.chen')}"},
        )
        self.assertEqual(clin.status_code, 403)

    def test_production_config_requires_dedicated_provider_webhook_secrets(self):
        base = {
            "ENV": "production",
            "DATA_DIR": self.tmpdir.name,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "production-test-jwt-secret-at-least-32-bytes",
            "PAYMENT_WEBHOOK_SECRET": "production-webhook-secret-at-least-32-bytes",
        }
        with self.assertRaises(RuntimeError):
            load_config({**base, "STRIPE_SECRET_KEY": "sk_live_mock"})
        ok = load_config({**base, "STRIPE_SECRET_KEY": "sk_live_mock", "STRIPE_WEBHOOK_SECRET": "whsec_live_mock_secret"})
        self.assertEqual(ok["STRIPE_WEBHOOK_SECRET"], "whsec_live_mock_secret")
        with self.assertRaises(RuntimeError):
            load_config({**base, "RAZORPAY_KEY_ID": "rzp_live_id", "RAZORPAY_KEY_SECRET": "rzp_live_secret"})
        ok_r = load_config(
            {
                **base,
                "RAZORPAY_KEY_ID": "rzp_live_id",
                "RAZORPAY_KEY_SECRET": "rzp_live_secret",
                "RAZORPAY_WEBHOOK_SECRET": "rzp_live_webhook_secret",
            }
        )
        self.assertEqual(ok_r["RAZORPAY_WEBHOOK_SECRET"], "rzp_live_webhook_secret")


class SecurityHardeningTests(unittest.TestCase):
    """In-product security hardening: password storage, JWT binding, throttling, audit triggers."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "security.db")
        self.jwt_secret = "test-jwt-secret-for-unit-tests-only-32bytes"
        self.app = create_app(
            {
                "DATA_DIR": self.tmpdir.name,
                "DB_PATH": self.db_path,
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": self.jwt_secret,
                "PAYMENT_WEBHOOK_SECRET": "test-webhook-secret-32-bytes",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login(self, username: str, password: str = DEFAULT_STAFF_PASSWORD, remote_addr: str = "127.0.0.1"):
        return self.client.post(
            "/api/auth/login",
            json={"username": username, "password": password},
            environ_base={"REMOTE_ADDR": remote_addr},
        )

    def test_scrypt_hashing_legacy_upgrade_and_constant_work(self):
        from khai_hospital.security import hash_password, needs_password_rehash, verify_password

        stored = hash_password("correct horse battery staple")
        self.assertTrue(stored.startswith("scrypt$16384$8$1$"))
        self.assertTrue(verify_password("correct horse battery staple", stored))
        self.assertFalse(verify_password("wrong password", stored))
        self.assertFalse(needs_password_rehash(stored))
        # Unknown / malformed / IdP-managed hashes take the constant-work path.
        self.assertFalse(verify_password("anything", ""))
        self.assertFalse(verify_password("anything", "idp_managed_no_local_password"))
        # Oversized credentials are rejected rather than silently truncated or allowed
        # to consume unbounded hashing work.
        long_pw = "A" * 4096
        with self.assertRaises(ValueError):
            hash_password(long_pw)
        self.assertFalse(verify_password(long_pw, stored))

        # A legacy PBKDF2 hash verifies and is transparently upgraded on login.
        salt = os.urandom(16)
        legacy_dk = hashlib.pbkdf2_hmac("sha256", b"legacy-passphrase-123", salt, 200_000).hex()
        legacy_hash = f"pbkdf2_sha256$200000${salt.hex()}${legacy_dk}"
        conn = connect(self.db_path)
        conn.execute("UPDATE users SET password_hash = ? WHERE username = 'admin'", (legacy_hash,))
        conn.commit()
        conn.close()
        self.assertTrue(needs_password_rehash(legacy_hash))
        r = self._login("admin", "legacy-passphrase-123")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        conn = connect(self.db_path)
        new_hash = conn.execute("SELECT password_hash FROM users WHERE username = 'admin'").fetchone()[0]
        conn.close()
        self.assertTrue(new_hash.startswith("scrypt$"))
        self.assertTrue(verify_password("legacy-passphrase-123", new_hash))

    def test_staff_jwt_binding_rejects_portal_and_forged_tokens(self):
        import jwt as pyjwt

        from khai_hospital.patient_portal import issue_session
        from khai_hospital.security import (
            JWT_AUDIENCE,
            JWT_ISSUER,
            STAFF_TOKEN_SCOPE,
            decode_jwt,
            issue_jwt,
        )

        staff = self._login("admin").get_json()["token"]
        self.assertEqual(decode_jwt(staff, self.jwt_secret)["scope"], STAFF_TOKEN_SCOPE)
        self.assertEqual(self.client.get("/api/dashboard", headers={"Authorization": f"Bearer {staff}"}).status_code, 200)

        portal = issue_session("SGP01", "tok_demo", self.jwt_secret)
        self.assertIsNone(decode_jwt(portal, self.jwt_secret))
        self.assertEqual(self.client.get("/api/dashboard", headers={"Authorization": f"Bearer {portal}"}).status_code, 401)

        base = decode_jwt(staff, self.jwt_secret)
        for field, bad_value in (
            ("iss", "wrong-issuer"),
            ("aud", "wrong-audience"),
            ("scope", "patient_portal"),
        ):
            forged = dict(base)
            forged[field] = bad_value
            token = pyjwt.encode(forged, self.jwt_secret, algorithm="HS256")
            self.assertIsNone(decode_jwt(token, self.jwt_secret), field)
            self.assertEqual(self.client.get("/api/dashboard", headers={"Authorization": f"Bearer {token}"}).status_code, 401)
        no_tv = {k: v for k, v in base.items() if k != "tv"}
        token = pyjwt.encode(no_tv, self.jwt_secret, algorithm="HS256")
        self.assertIsNone(decode_jwt(token, self.jwt_secret))
        # Valid claims are explicitly bound to this installation.
        self.assertEqual(JWT_ISSUER, "khai-hospital-os")
        self.assertEqual(JWT_AUDIENCE, "khai-hospital-os-staff")

    def test_failed_login_audit_and_per_account_throttle_across_ips(self):
        statuses = [
            self._login("ghost.user", "wrong-password-123", f"10.19.0.{i}").status_code
            for i in range(1, 12)
        ]
        self.assertEqual(statuses[:10], [401] * 10)
        self.assertEqual(statuses[10], 429)
        conn = connect(self.db_path)
        failures = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_log WHERE action = 'staff_login_failed' AND actor = 'unknown'"
        ).fetchone()["c"]
        conn.close()
        self.assertEqual(failures, 10)
        conn.close()
        conn = connect(self.db_path)
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

    def test_password_rotation_revokes_other_sessions(self):
        old_token = self._login("admin").get_json()["token"]
        headers = {"Authorization": f"Bearer {old_token}"}
        r = self.client.post(
            "/api/auth/change-password",
            headers=headers,
            json={"current_password": DEFAULT_STAFF_PASSWORD, "new_password": "rotated-strong-passphrase-2026"},
        )
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        body = r.get_json()
        self.assertTrue(body["ok"] and body["other_sessions_revoked"])
        new_token = body["token"]
        old_check = self.client.get("/api/admin/readiness", headers=headers)
        self.assertEqual(old_check.status_code, 401)
        self.assertEqual(old_check.get_json()["error"], "session_revoked")
        self.assertEqual(
            self.client.get("/api/admin/readiness", headers={"Authorization": f"Bearer {new_token}"}).status_code,
            200,
        )
        self.assertEqual(self._login("admin", DEFAULT_STAFF_PASSWORD, "10.19.1.5").status_code, 401)
        self.assertEqual(self._login("admin", "rotated-strong-passphrase-2026", "10.19.1.6").status_code, 200)
        conn = connect(self.db_path)
        self.assertGreaterEqual(
            conn.execute("SELECT COUNT(*) AS c FROM audit_log WHERE action = 'password_rotated'").fetchone()["c"], 1
        )
        self.assertTrue(verify_audit_chain(conn)["valid"])
        conn.close()

    def test_shadow_audit_triggers_enforce_append_only(self):
        from khai_hospital.shadow import append_shadow_audit, connect_shadow_db, verify_shadow_audit_chain

        shadow_path = os.path.join(self.tmpdir.name, "shadow.db")
        sconn = connect_shadow_db(shadow_path)
        append_shadow_audit(
            sconn, actor="reviewer", role="admin", action="shadow_proposal_review",
            resource_type="proposal", resource_id="p1",
        )
        sconn.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            sconn.execute("UPDATE shadow_audit SET action = 'tampered' WHERE id = 1")
        with self.assertRaises(sqlite3.IntegrityError):
            sconn.execute("DELETE FROM shadow_audit WHERE id = 1")
        self.assertTrue(verify_shadow_audit_chain(sconn)["valid"])
        sconn.close()

    def test_production_refuses_demo_seed_and_extra_security_headers(self):
        base = {
            "ENV": "production",
            "DATA_DIR": self.tmpdir.name,
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "production-test-jwt-secret-at-least-32-bytes",
            "PAYMENT_WEBHOOK_SECRET": "production-webhook-secret-at-least-32-bytes",
        }
        with self.assertRaises(RuntimeError):
            load_config({**base, "SEED_DEMO": True})
        # Override must be honored (not ignored in favor of env/default).
        self.assertFalse(load_config({**base, "SEED_DEMO": False})["SEED_DEMO"])
        self.assertFalse(load_config(base)["SEED_DEMO"])
        for path in ("/", "/api/meta", "/portal"):
            resp = self.client.get(path)
            resp.get_data()
            resp.close()  # release file-backed responses
            self.assertEqual(resp.headers.get("X-DNS-Prefetch-Control"), "off")
            self.assertEqual(resp.headers.get("Origin-Agent-Cluster"), "?1")
            self.assertIn("style-src 'self'", resp.headers.get("Content-Security-Policy", ""))
            if path in ("/api/meta", "/portal"):
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store")

    def test_production_metrics_gate_and_non_loopback_demo_meta_suppression(self):
        base = {
            "ENV": "production",
            "HOST": "0.0.0.0",
            "DATA_DIR": self.tmpdir.name,
            "DB_PATH": os.path.join(self.tmpdir.name, "prod-gate.db"),
            "DATA_KEY": Fernet.generate_key().decode("ascii"),
            "JWT_SECRET": "production-test-jwt-secret-at-least-32-bytes",
            "PAYMENT_WEBHOOK_SECRET": "production-webhook-secret-at-least-32-bytes",
            "SEED_DEMO": False,
            "METRICS_ACCESS_TOKEN": "prometheus-scraper-token-at-least-32-bytes",
        }
        prod = create_app(base)
        pc = prod.test_client()
        self.assertEqual(pc.get("/healthz").get_json(), {"status": "ok"})
        self.assertEqual(pc.get("/metrics").status_code, 404)
        self.assertEqual(
            pc.get("/metrics", headers={"Authorization": "Bearer wrong-token"}).status_code, 404
        )
        self.assertEqual(
            pc.get("/metrics", headers={"Authorization": "Bearer prometheus-scraper-token-at-least-32-bytes"}).status_code,
            200,
        )
        self.assertIsNone(pc.get("/api/portal/meta").get_json()["demo"])

        # Even if a demo token exists in DB, a non-loopback host never advertises credentials.
        from khai_hospital.patient_portal import DEMO_PORTAL_CODE, DEMO_PORTAL_PIN
        from khai_hospital.security import sha256_hex

        conn = sqlite3.connect(base["DB_PATH"])
        conn.execute(
            """INSERT INTO patient_portal_tokens
               (token_uid, code, token_digest, pin_hash, label, status, expires_at, created_by, created_at)
               VALUES ('PPT-DEMO-SGP01', 'SGP01', ?, ?, 'Demo patient portal', 'active', '2099-01-01T00:00:00+00:00', 'system_seed', ?)""",
            (sha256_hex(DEMO_PORTAL_CODE), hash_password(DEMO_PORTAL_PIN), now_iso()),
        )
        conn.commit()
        conn.close()
        self.assertIsNone(pc.get("/api/portal/meta").get_json()["demo"])
        # Explicit scraper IP allowlist is an alternative to the bearer token.
        ip_app = create_app({**base, "DB_PATH": os.path.join(self.tmpdir.name, "prod-ip.db"), "METRICS_ACCESS_TOKEN": "", "METRICS_ALLOWED_IPS": ["127.0.0.1"]})
        self.assertEqual(ip_app.test_client().get("/metrics").status_code, 200)
        self.assertEqual(create_app({**base, "DB_PATH": os.path.join(self.tmpdir.name, "prod-closed.db"), "METRICS_ACCESS_TOKEN": "", "METRICS_ALLOWED_IPS": []}).test_client().get("/metrics").status_code, 404)

    def test_admin_user_rotation_revokes_existing_sessions(self):
        old = self._login("admin").get_json()["token"]
        admin = {"Authorization": f"Bearer {old}"}
        r = self.client.post(
            "/api/admin/users",
            headers=admin,
            json={
                "username": "admin",
                "display_name": "System Admin",
                "role": "admin",
                "department": "Digital Health IT",
                "password": "rotated-by-admin-2026-strong",
            },
        )
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        body = r.get_json()
        self.assertTrue(body.get("token"))  # self-rotation returns a fresh bound token
        # Old token is revoked by token_version bump.
        old_check = self.client.get("/api/admin/readiness", headers=admin)
        self.assertEqual(old_check.status_code, 401)
        self.assertEqual(old_check.get_json()["error"], "session_revoked")
        # Fresh returned token works.
        self.assertEqual(self.client.get("/api/admin/readiness", headers={"Authorization": f"Bearer {body['token']}"}).status_code, 200)
        # New password works.
        self.assertEqual(self._login("admin", "rotated-by-admin-2026-strong").status_code, 200)
        self.assertEqual(self._login("admin", DEFAULT_STAFF_PASSWORD).status_code, 401)

    def test_error_handling_and_hardened_response_headers(self):
        # Unexpected exceptions never leak tracebacks or internal messages.
        @self.app.get("/api/_security_test_boom")
        def _boom():
            raise RuntimeError("internal-secret-do-not-leak")

        r = self.client.get("/readyz")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json(), {"ready": True})
        self.assertEqual(r.headers.get("Cache-Control"), "no-store")
        self.assertEqual(r.headers.get("X-Robots-Tag"), "noindex, nofollow")
        self.assertEqual(self.client.get("/healthz").headers.get("Cache-Control"), "no-store")
        self.assertEqual(self.client.get("/metrics").headers.get("Cache-Control"), "no-store")

        app_cfg = self.app.config.copy()
        app_cfg["TESTING"] = False
        app_cfg["PROPAGATE_EXCEPTIONS"] = False
        original = self.app.config.copy()
        try:
            self.app.config.update(app_cfg)
            err = self.client.get("/api/_security_test_boom")
            self.assertEqual(err.status_code, 500)
            self.assertEqual(err.get_json(), {"error": "internal_error", "message": "An internal error occurred."})
            self.assertNotIn("internal-secret-do-not-leak", err.get_data(as_text=True))
        finally:
            self.app.config.clear()
            self.app.config.update(original)
        self.assertEqual(self.app.config["SECRET_KEY"], self.jwt_secret)
        self.assertTrue(self.app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertTrue(self.app.config["SESSION_COOKIE_SECURE"] is False)

    def test_go_live_status_cli_is_phi_free_and_honest(self):
        import argparse
        from khai_hospital.cli import cmd_go_live_status

        out = Path(self.tmpdir.name) / "go-live.json"
        old = {k: os.environ.get(k) for k in ("KHAI_DATA_DIR", "KHAI_DB_PATH", "KHAI_DATA_KEY", "KHAI_JWT_SECRET", "KHAI_PAYMENT_WEBHOOK_SECRET", "KHAI_SEED_DEMO", "KHAI_DEFAULT_REGION")}
        try:
            os.environ["KHAI_DATA_DIR"] = self.tmpdir.name
            os.environ["KHAI_DB_PATH"] = self.db_path
            os.environ["KHAI_DATA_KEY"] = Fernet.generate_key().decode("ascii")
            os.environ["KHAI_JWT_SECRET"] = self.jwt_secret
            os.environ["KHAI_PAYMENT_WEBHOOK_SECRET"] = "test-webhook-secret-32-bytes"
            os.environ["KHAI_SEED_DEMO"] = "1"
            os.environ["KHAI_DEFAULT_REGION"] = "SG"
            rc = cmd_go_live_status(argparse.Namespace(output=str(out)))
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(rc, 2)  # default/dev config is not go-live ready
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(payload["kind"], "khai_go_live_status_v1")
        self.assertTrue(payload["phi_free"])
        self.assertIn("failed_checks", payload["readiness"])
        self.assertIn("dr_drill", payload)
        self.assertIn("security_txt", payload)
        self.assertIn("webhooks", payload)
        text = out.read_text(encoding="utf-8")
        for forbidden in ("SGP01", "CHN01", "AUS01", "IND01", "Amoxicillin", "Metformin"):
            self.assertNotIn(forbidden, text)

    def test_stripe_signature_rejects_malformed_headers(self):
        from khai_hospital.billing import verify_stripe_signature

        body = b'{"id":"evt_1"}'
        secret = "whsec_test_stripe_signing_secret_32b"
        ts = 1_700_000_000
        sig = hmac.new(secret.encode("utf-8"), f"{ts}.".encode("utf-8") + body, hashlib.sha256).hexdigest()
        header = f"t={ts},v1={sig}"
        self.assertTrue(verify_stripe_signature(body, header, secret, now_ts=ts))
        self.assertTrue(verify_stripe_signature(body, f"t={ts},v1=bad,v1={sig}", secret, now_ts=ts))
        self.assertFalse(verify_stripe_signature(body, f"t={ts},t={ts + 1},v1={sig}", secret, now_ts=ts))
        self.assertFalse(verify_stripe_signature(body, "t=" + ts.__str__() + ",v1=" + ",".join(["bad"] * 17), secret, now_ts=ts))
        self.assertFalse(verify_stripe_signature(body, header + ",x=" + "A" * 2048, secret, now_ts=ts))


if __name__ == "__main__":
    unittest.main()


