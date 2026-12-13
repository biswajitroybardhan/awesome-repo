"""Comprehensive API, security, interoperability, and workflow tests for KHAI Hospital OS."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest

from cryptography.fernet import Fernet

from khai_hospital import abdm, create_app
from khai_hospital.billing import sign_webhook_payload
from khai_hospital.config import load_config
from khai_hospital.db import connect
from khai_hospital.seed import DEFAULT_STAFF_PASSWORD, DEMO_SYNC_TOKEN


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

        # 1. Clinician prescribes a new order for IND04 -> triggers prescribed_not_dispensed
        r_ord = self.client.post(
            "/api/medications/orders",
            headers=self._auth(clin_tok),
            json={"code": "IND04", "medication_name": "Atorvastatin 20mg", "dose": "20 mg", "frequency": "at bedtime"},
        )
        self.assertEqual(r_ord.status_code, 201)
        order_uid = r_ord.get_json()["order_uid"]

        ws1 = self.client.get("/api/medications/workspace", headers=self._auth(pharm_tok)).get_json()
        self.assertTrue(any(d["order_uid"] == order_uid and d["discrepancy_type"] == "prescribed_not_dispensed" and d["status"] == "open" for d in ws1["discrepancies"]))

        # 2. Pharmacist dispenses with QR token -> prescribed_not_dispensed closes, dispensed_not_handed_over opens
        r_disp = self.client.post(
            "/api/medications/dispense",
            headers=self._auth(pharm_tok),
            json={"order_uid": order_uid, "quantity": "30 tablets"},
        )
        self.assertEqual(r_disp.status_code, 201)
        disp_uid = r_disp.get_json()["dispense_uid"]

        # 3. Handover confirmed -> dispensed_not_handed_over closes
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
            "PID|1||CN888^^^HIS||张^伟||19650101|M\r"
            "OBX|1|NM|8480-6^收缩压||165|mm[Hg]|90-140|H|||F|||202612061150\x1c\r"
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


if __name__ == "__main__":
    unittest.main()
