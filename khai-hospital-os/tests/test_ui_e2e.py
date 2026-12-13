"""Headless Playwright browser E2E test against a live KHAI Hospital OS instance."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest

from cryptography.fernet import Fernet
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from khai_hospital import create_app


class HospitalUIE2ETest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.app = create_app(
            {
                "DATA_DIR": cls.tmpdir.name,
                "DB_PATH": os.path.join(cls.tmpdir.name, "e2e.db"),
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "e2e-jwt-secret-32-bytes-minimum-key",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
            }
        )
        cls.server = make_server("127.0.0.1", 0, cls.app, threaded=True)
        cls.port = cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.3)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.tmpdir.cleanup()

    def test_full_ui_workflows_zero_console_errors(self):
        errors = []
        failed_requests = []

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True)
            except Exception:
                browser = p.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)
            page.on("response", lambda res: failed_requests.append(f"{res.status} {res.url}") if res.status >= 400 else None)

            page.goto(f"http://127.0.0.1:{self.port}/", wait_until="networkidle")

            # 0. Public Consumer Storefront Purchase Flow (no login required)
            page.wait_for_selector("#store-plans-grid .plan-card")
            self.assertEqual(page.locator("#store-plans-grid .plan-card").count(), 3)
            page.select_option("#store-region-select", "IN")
            page.wait_for_function("() => document.getElementById('store-plans-grid').textContent.includes('₹499')")
            page.locator("#store-plans-grid .plan-card button", has_text="Buy Personal Care Plus").click()
            page.wait_for_selector("#store-checkout-box:not(.hidden)")
            page.fill("#co-name", "Aarav Sharma")
            page.fill("#co-email", "aarav@example.com")
            page.check("#co-terms")
            page.click("#btn-submit-checkout")
            page.wait_for_selector("#btn-confirm-sandbox")
            page.click("#btn-confirm-sandbox")
            page.wait_for_function("() => document.getElementById('store-order-result').textContent.includes('Order Activated')")
            self.assertIn("License Key:", page.inner_text("#store-order-result"))

            # Sign in as Admin for hospital command center checks
            page.click("button[data-user='admin']")
            page.get_by_role("button", name="Sign In to Command Center").click()
            page.wait_for_selector("#app-shell:not(.hidden)")

            # 1. Command center KPIs and Sweep
            page.wait_for_selector("#kpi-grid .kpi-card")
            self.assertGreaterEqual(page.locator("#kpi-grid .kpi-card").count(), 6)
            page.click("#btn-run-sweep")
            page.wait_for_function("() => document.getElementById('toast').textContent.includes('Sweep complete')")

            # 2. Switch Region to CN and Language to zh-CN
            page.select_option("#region-select", "CN")
            page.wait_for_function("() => document.getElementById('region-summary-line').textContent.includes('China')")
            page.select_option("#lang-select", "zh-CN")
            self.assertIn("KHAI 智慧医院", page.inner_text("#ui-brand"))
            page.select_option("#lang-select", "en")

            # 3. Patients & One-Pager
            page.click("#nav-patients")
            page.wait_for_selector("#patient-list .item-box")
            page.fill("#np-code", "AU09")
            page.click("#new-patient-form button[type='submit']")
            page.wait_for_function("() => document.getElementById('patient-list').textContent.includes('AU09')")

            # 4. Bed Board & Patient Flow
            page.click("#nav-flow")
            page.wait_for_selector("#flow-board .bed-card")
            self.assertGreaterEqual(page.locator("#flow-board .bed-card").count(), 10)
            self.assertIn("Occupancy", page.inner_text("#flow-summary-line"))
            page.click("#btn-flow-escalate")
            page.wait_for_function("() => document.getElementById('toast').textContent.includes('Capacity sweep')")

            # NEWS2 early-warning panel in the patient record
            page.click("#nav-patients")
            page.wait_for_selector("#btn-assess-ews")
            page.click("#btn-assess-ews")
            page.wait_for_function("() => document.getElementById('toast').textContent.includes('NEWS2')")

            # 5. Closed-Loop Meds & Right-Dose / Right-Timing Adherence
            page.click("#nav-meds")
            page.wait_for_selector("#discrepancies-list")
            page.wait_for_selector("#adherence-kpi-grid .kpi-card")
            page.wait_for_selector("#dose-list .item-box")
            page.click("#btn-adherence-sweep")
            page.wait_for_function("() => document.getElementById('toast').textContent.includes('Schedule sweep')")
            page.click("#btn-plan-card")
            page.wait_for_selector("#instruction-card:not(.hidden)")
            self.assertIn("Next doses", page.inner_text("#instruction-card"))
            taken = page.locator("#dose-list .item-box button", has_text="Taken")
            if taken.count():
                taken.first.click()
                page.wait_for_function("() => document.getElementById('toast').textContent.includes('Dose recorded')")

            # 5. Imaging & MDT
            page.click("#nav-mdt")
            page.wait_for_selector("#studies-list .item-box")

            # 6. HL7 v2 / FHIR R4 / DICOMweb Workbench
            page.click("#nav-interop")
            page.click("#btn-ingest-hl7")
            page.wait_for_selector("#hl7-result:not(.hidden)")
            self.assertIn("MRN9001", page.inner_text("#hl7-result"))
            page.click("#btn-validate-rail")
            page.wait_for_function("() => document.getElementById('fhir-result').textContent.includes('fhir_profile')")
            page.click("#btn-ingest-dicomweb")
            page.wait_for_selector("#dicomweb-result:not(.hidden)")
            self.assertIn("study_uid", page.inner_text("#dicomweb-result"))

            # 7. Governance, Grounded Guide & Hash-Chain Audit
            page.click("#nav-gov")
            page.fill("#guide-q", "how does closed-loop medication work?")
            page.click("#btn-ask-guide")
            page.wait_for_selector("#guide-answer:not(.hidden)")
            self.assertIn("5 checkpoints", page.inner_text("#guide-answer"))

            page.click("#btn-verify-audit")
            page.wait_for_selector("#audit-verify-result:not(.hidden)")
            self.assertIn("VERIFIED:", page.inner_text("#audit-verify-result"))

            page.wait_for_function("() => document.getElementById('sustainability-box').textContent.includes('Database')")
            page.click("#btn-retention-preview")
            page.wait_for_function("() => document.getElementById('toast').textContent.includes('Retention dry-run')")

            # 8. Monetisation Plans & Licensing tab
            page.click("#nav-billing")
            page.wait_for_selector("#billing-plans-grid .plan-card")
            self.assertEqual(page.locator("#billing-plans-grid .plan-card").count(), 4)
            page.select_option("#billing-region-select", "AU")
            page.wait_for_function("() => document.getElementById('billing-plans-grid').textContent.includes('A$')")
            page.select_option("#billing-cycle-select", "annual")
            page.wait_for_timeout(200)
            page.locator("#billing-plans-grid .plan-card button", has_text="Switch to Outpatient & Polyclinic Loop").click()
            page.wait_for_function("() => document.getElementById('billing-invoices-list').textContent.includes('INV-')")
            page.locator("#billing-invoices-list button", has_text="Mark PO Paid").first.click()
            page.wait_for_function("() => document.getElementById('billing-invoices-list').textContent.includes('paid')")

            browser.close()

        self.assertEqual(errors, [], f"Console/page errors detected: {errors}")
        self.assertEqual(failed_requests, [], f"HTTP >=400 responses detected: {failed_requests}")


if __name__ == "__main__":
    unittest.main()
