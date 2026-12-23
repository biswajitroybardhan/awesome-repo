"""Comprehensive API, security, interoperability, and workflow tests for KHAI Hospital OS."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import argparse
import hashlib
import io
from contextlib import redirect_stdout
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet

from khai_hospital import abdm, create_app
from khai_hospital.billing import sign_webhook_payload
from khai_hospital.cli import cmd_restore_db
from khai_hospital.config import load_config
from khai_hospital.db import connect, init_db
from khai_hospital.i18n import EXTRA_STRINGS
from khai_hospital.i18n_native_extra import NATIVE_EXTRA
from khai_hospital.seed import DEFAULT_STAFF_PASSWORD, DEMO_SYNC_TOKEN
from khai_hospital.security import append_audit, verify_audit_chain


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
        self.assertEqual(r1.get_json()["active_region"], "SG")

        r2 = self.client.get("/api/meta")
        self.assertEqual(r2.status_code, 200)
        meta = r2.get_json()
        codes = {r["code"] for r in meta["regions"]}
        self.assertEqual(codes, {"CN", "SG", "AU", "IN", "EU", "US"})
        self.assertIn("zh-CN", meta["i18n"])
        self.assertIn("ar", meta["i18n"])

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

        # Tampering detection check
        conn = connect(self.db_path)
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
            {"sso_scim", "site_tenancy", "third_party_assurance", "ha_dr", "terminology_conformance"},
        )
        self.assertTrue(all(g["status"] == "not_yet_evidenced" for g in ready["evidence_gaps"]))
        self.assertEqual(ready["evidence_summary"], {"evidenced": 0, "not_yet_evidenced": 5})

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

        r_conf = self.client.post(f"/api/store/checkout/{ord_data['order_uid']}/confirm-sandbox", json={})
        self.assertEqual(r_conf.status_code, 200)
        act_ord = r_conf.get_json()["order"]
        self.assertEqual(act_ord["status"], "active")
        self.assertTrue(act_ord["license_key"].startswith("KHAI-"))

        r_pdf = self.client.get(f"/api/store/orders/{ord_data['order_uid']}/receipt.pdf")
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
        r_conf = self.client.post(f"/api/store/checkout/{ord_uid}/confirm-sandbox", json={})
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


if __name__ == "__main__":
    unittest.main()


