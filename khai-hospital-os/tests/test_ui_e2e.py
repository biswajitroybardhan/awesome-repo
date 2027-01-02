"""Headless Playwright browser E2E test against a live KHAI Hospital OS instance."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta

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

            # Public B2B demo request: business contact only, no PHI.
            page.fill("#lead-org", "E2E Demo Hospital")
            page.fill("#lead-name", "Avery Admin")
            page.fill("#lead-email", "avery@e2e-hospital.example")
            page.fill("#lead-phone", "+65 5555 0100")
            page.fill("#lead-country", "SG")
            page.fill("#lead-role", "CMIO")
            page.fill("#lead-beds", "350")
            page.fill("#lead-timeline", "Pilot this quarter")
            page.fill("#lead-system", "Epic + HL7v2")
            page.fill("#lead-message", "90-day chronic care pilot (no patient data).")
            page.check("#lead-consent")
            page.click("#btn-submit-demo")
            page.wait_for_function("() => document.getElementById('b2b-demo-result').textContent.includes('Request received')")
            self.assertIn("No PHI", page.inner_text("#b2b-demo-result"))

            # Sign in as Admin for hospital command center checks
            page.click("button[data-user='admin']")
            page.get_by_role("button", name="Sign In to Command Center").click()
            page.wait_for_selector("#app-shell:not(.hidden)")

            # 1. Command center KPIs and Sweep
            page.wait_for_selector("#kpi-grid .kpi-card")
            self.assertGreaterEqual(page.locator("#kpi-grid .kpi-card").count(), 6)
            page.click("#btn-run-sweep")
            page.wait_for_function("() => document.getElementById('toast').textContent.includes('Sweep complete')")
            # Wait for the sweep's cascading refreshAll() calls to settle before editing
            # a proposal, so a late re-render cannot clear the rationale input mid-click.
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1500)
            page.wait_for_load_state("networkidle")

            # 1b. Human-only proposal sign-off requires an auditable rationale.
            prop = page.locator("#proposals-list .item-box").first
            rationale = prop.locator("input[aria-label='Review rationale']")
            rationale.wait_for()
            rationale.fill("Bedside review confirms the prompt; no autonomous action taken.")
            prop.get_by_role("button", name="Accepted").click()
            page.wait_for_function(
                "() => document.getElementById('toast').textContent.includes('Proposal accepted')",
                timeout=60000,
            )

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

            # 5. Imaging & MDT — sign off a report for the portal demo patient.
            page.click("#nav-mdt")
            page.wait_for_selector("#studies-list .item-box")
            page.fill("#st-code", "SGP01")
            page.select_option("#st-mod", "CT")
            page.fill("#st-type", "Chest CT Low-Dose (Lung Nodule Screen)")
            page.click("#new-study-form button[type='submit']")
            page.wait_for_function("() => document.getElementById('studies-list').textContent.includes('SGP01')")
            sgp_study = page.locator("#studies-list .item-box", has_text="SGP01").first
            sgp_study.locator("input[placeholder='Specialist signed report...']").fill("Signed report: reviewed with patient.")
            sgp_study.get_by_role("button", name="Sign Off").click()
            page.wait_for_function("() => document.getElementById('studies-list').textContent.includes('signed_off')")

            # 5b. Bedside Toolkit: calculators, playbooks, ECG lab, references, learning
            page.click("#nav-toolkit")
            page.wait_for_selector("#toolkit-view-calculators:not(.hidden)")
            page.wait_for_selector("#toolkit-form label")
            page.select_option("#toolkit-calculator", "bmi")
            page.fill('[data-toolkit-field="weight_kg"]', "70")
            page.fill('[data-toolkit-field="height_cm"]', "175")
            page.click("#btn-toolkit-calculate")
            page.wait_for_function("() => document.getElementById('toolkit-result').textContent.includes('22.9')")
            self.assertIn("BMI", page.inner_text("#toolkit-result"))
            page.wait_for_function("() => document.getElementById('toolkit-cache-status').textContent.includes('Offline reference copy saved')")

            page.click('#toolkit-subnav [data-toolkit-view="playbooks"]')
            page.wait_for_selector("#toolkit-view-playbooks:not(.hidden)")
            page.wait_for_selector("#toolkit-playbooks .item-box")
            self.assertGreaterEqual(page.locator("#toolkit-playbooks .item-box").count(), 1)
            self.assertIn("Pitfalls", page.inner_text("#toolkit-playbooks"))
            page.click('#toolkit-playbook-categories [data-toolkit-playbook-category="metabolic"]')
            page.wait_for_function("() => document.getElementById('toolkit-playbooks').textContent.includes('Diabetic ketoacidosis')")

            page.click('#toolkit-subnav [data-toolkit-view="ecg"]')
            page.wait_for_selector("#toolkit-view-ecg:not(.hidden)")
            page.wait_for_selector("#toolkit-ecg-drill [data-toolkit-ecg-answer]")
            page.wait_for_selector("#toolkit-ecg-rhythms .item-box")
            self.assertGreaterEqual(page.locator("#toolkit-ecg-rhythms .item-box").count(), 1)
            self.assertIn("Recognition features", page.inner_text("#toolkit-ecg-rhythms"))
            page.locator("#toolkit-ecg-drill [data-toolkit-ecg-answer]").first.click()
            page.wait_for_function("() => document.getElementById('toolkit-ecg-drill').textContent.includes('Start a new drill')")
            self.assertIn("Features", page.inner_text("#toolkit-ecg-drill"))
            page.click("#btn-toolkit-ecg-new")
            page.wait_for_selector("#toolkit-ecg-drill [data-toolkit-ecg-answer]")

            page.click('#toolkit-subnav [data-toolkit-view="references"]')
            page.wait_for_selector("#toolkit-view-references:not(.hidden)")
            page.wait_for_selector("#toolkit-references .item-box")
            self.assertGreaterEqual(page.locator("#toolkit-references .item-box").count(), 1)

            page.click('#toolkit-subnav [data-toolkit-view="learning"]')
            page.wait_for_selector("#toolkit-view-learning:not(.hidden)")
            page.wait_for_selector("#toolkit-case-learning [data-toolkit-answer]")
            page.locator("#toolkit-case-learning [data-toolkit-answer]").first.click()
            page.wait_for_function("() => document.getElementById('toolkit-case-learning').textContent.includes('Takeaway')")
            page.wait_for_selector("#toolkit-leaderboard-learning .item-box")
            page.click('#toolkit-subnav [data-toolkit-view="calculators"]')
            page.wait_for_selector("#toolkit-view-calculators:not(.hidden)")

            # 5c. Stakeholders & MR Hub (compliance-first, no prescribing kickbacks)
            page.click("#nav-stakeholders")
            page.wait_for_selector("#tab-stakeholders:not(.hidden)")
            self.assertIn("No per-prescription", page.inner_text("#stakeholder-compliance-note"))
            page.select_option("#st-kind", "medical_representative")
            page.fill("#st-name", "E2E MR Rep")
            page.fill("#st-org", "E2E Pharma")
            page.click("#stakeholder-profile-form button[type='submit']")
            page.wait_for_function("() => document.getElementById('stakeholder-profiles-list').textContent.includes('E2E MR Rep')")

            page.fill("#mr-company", "E2E Pharma")
            page.select_option("#mr-purpose", "education")
            page.select_option("#mr-profile-id", label="E2E MR Rep (medical_representative)")
            page.fill("#mr-clinician", "dr.chen")
            page.fill("#mr-subject", "E2E formulary education")
            page.fill("#mr-details", "Non-promotional education request")
            page.fill("#mr-schedule", "2026-12-20T09:00")
            page.click("#mr-engagement-form button[type='submit']")
            page.wait_for_function("() => document.getElementById('mr-engagements-list').textContent.includes('E2E formulary education')")
            page.locator("#mr-engagements-list button", has_text="Complete").first.click()
            page.wait_for_function("() => document.getElementById('mr-engagements-list').textContent.toLowerCase().includes('completed')")

            page.fill("#disc-company", "E2E Pharma")
            page.select_option("#disc-type", "speaker_fee")
            page.fill("#disc-desc", "CME disclosure")
            page.fill("#disc-amount", "<1000")
            page.click("#disclosure-form button[type='submit']")
            page.wait_for_function("() => document.getElementById('disclosures-list').textContent.includes('E2E Pharma')")

            page.fill("#incentive-username", "dr.chen")
            page.fill("#incentive-note", "training completed")
            page.fill("#incentive-evidence", "E2E-TRAIN-001")
            page.click("#incentive-event-form button[type='submit']")
            page.wait_for_function("() => document.getElementById('incentive-summary').textContent.includes('dr.chen')")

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

            # Versioned intended-use register and recorded human-review evidence.
            page.wait_for_function("() => document.getElementById('intended-use-box').textContent.includes('Intended-use register')")
            self.assertIn("Not intended:", page.inner_text("#intended-use-box"))
            page.wait_for_function("() => document.getElementById('oversight-evidence-box').textContent.includes('Decisions recorded:')")
            self.assertIn("not an independent clinical governance committee", page.inner_text("#oversight-evidence-box").lower())
            page.click("#btn-gov-refresh")
            page.wait_for_function("() => document.getElementById('toast').textContent.includes('Governance evidence refreshed')")

            # 8. Patient portal: consent-scoped medicines, results and human-reviewed requests
            portal = browser.new_page()
            portal.on("pageerror", lambda err: errors.append(f"portal pageerror: {err}"))
            portal.on("console", lambda msg: errors.append(f"portal console.{msg.type}: {msg.text}") if msg.type == "error" else None)
            portal.on("response", lambda res: failed_requests.append(f"{res.status} {res.url}") if res.status >= 400 else None)
            portal.on("dialog", lambda dialog: dialog.accept())
            portal.goto(f"http://127.0.0.1:{self.port}/portal", wait_until="networkidle")
            portal.wait_for_selector("#portal-demo:not(.hidden)")
            portal.click("#portal-demo-fill")
            portal.click("#portal-login-form button[type='submit']")
            portal.wait_for_selector("#portal-app:not(.hidden)")

            # Locale switch is persisted and flips the document to RTL for ar.
            portal.wait_for_function("() => document.querySelectorAll('#portal-lang-select option').length > 0")
            portal.select_option("#portal-lang-select", "ar")
            self.assertEqual(portal.evaluate("() => document.documentElement.dir"), "rtl")
            self.assertEqual(portal.evaluate("() => document.documentElement.lang"), "ar")
            self.assertEqual(portal.evaluate("() => localStorage.getItem('khai_portal_lang')"), "ar")
            portal.select_option("#portal-lang-select", "en")
            self.assertEqual(portal.evaluate("() => document.documentElement.dir"), "ltr")

            # Released result carries a deterministic plain-language panel and a safe source link.
            portal.wait_for_selector("#portal-results .item-box .portal-explain")
            explain_text = portal.inner_text("#portal-results .portal-explain")
            self.assertIn("Plain-language explanation", explain_text)
            self.assertIn("not a diagnosis", explain_text.lower())
            source_link = portal.locator("#portal-results .portal-explain a").first
            self.assertTrue(source_link.get_attribute("href").startswith("https://"))
            self.assertEqual(source_link.get_attribute("target"), "_blank")
            self.assertIn("noopener", source_link.get_attribute("rel"))

            portal.wait_for_function("() => document.getElementById('portal-code-display').textContent.includes('SGP01')")
            credits_before = int(portal.inner_text("#portal-credits-val").strip() or "0")
            portal.click("#portal-buy-credits")
            portal.wait_for_function(
                f"() => parseInt((document.getElementById('portal-credits-val').textContent || '0').trim(), 10) >= {credits_before + 3}"
            )
            portal.wait_for_selector("#portal-med-list .item-box")
            self.assertGreaterEqual(portal.locator("#portal-med-list .item-box").count(), 1)
            self.assertIn("Consent", portal.inner_text("#portal-consent-line"))

            portal.check("#symptom-fever")
            portal.fill("#portal-checkin-notes", "Fever since this morning, no chest pain.")
            portal.click("#portal-checkin-form button[type='submit']")
            portal.wait_for_selector("#portal-checkin-response:not(.hidden)")
            self.assertIn("sent", portal.inner_text("#portal-checkin-response"))

            portal.select_option("#portal-refill-order", index=0)
            portal.fill("#portal-refill-note", "About one week left.")
            portal.click("#portal-refill-form button[type='submit']")
            portal.wait_for_selector("#portal-refill-result:not(.hidden)")
            self.assertIn("human review", portal.inner_text("#portal-refill-result"))

            portal.fill("#portal-appt-date", (date.today() + timedelta(days=2)).isoformat())
            portal.wait_for_selector("#portal-appt-suggestions .chip")
            chosen_chip = portal.locator("#portal-appt-suggestions .chip").first
            chosen_slot = chosen_chip.get_attribute("data-slot")
            self.assertTrue(chosen_slot)
            # Keyboard-only slot selection (partial N-03 accessibility evidence).
            chosen_chip.focus()
            portal.keyboard.press("Enter")
            self.assertIn("selected", chosen_chip.get_attribute("class"))
            self.assertEqual(chosen_chip.get_attribute("aria-pressed"), "true")
            self.assertEqual(portal.locator("#portal-appt-suggestions .chip[aria-pressed='true']").count(), 1)
            portal.fill("#portal-appt-reason", "Blood pressure review")
            portal.locator("#portal-appointment-form button[type='submit']").focus()
            portal.keyboard.press("Enter")
            portal.wait_for_selector("#portal-appt-result:not(.hidden)")
            self.assertIn("coordinator", portal.inner_text("#portal-appt-result"))
            self.assertIn("No appointment is booked", portal.inner_text("#portal-appt-result"))

            # One-tap patient confirmation books exactly the offered slot (no modal).
            portal.wait_for_selector("#portal-requests button[data-confirm-slot]")
            confirm_btn = portal.locator("#portal-requests button[data-confirm-slot]").first
            self.assertEqual(confirm_btn.get_attribute("data-confirm-slot"), chosen_slot)
            self.assertIn(chosen_slot.split("T")[0], confirm_btn.get_attribute("aria-label"))
            confirm_btn.focus()
            portal.keyboard.press("Enter")
            portal.wait_for_function(
                "() => document.getElementById('portal-requests').textContent.includes('Confirmed by patient from suggested slot.')"
            )
            requests_text = portal.inner_text("#portal-requests")
            self.assertIn("Confirmed by patient from suggested slot.", requests_text)
            self.assertEqual(portal.locator("#portal-requests button[data-confirm-slot]").count(), 0)

            # Automated CSP-safe accessibility & 400%-zoom (320px) reflow checks (N-03).
            portal_a11y = portal.evaluate(
                """() => {
                    const issues = [];
                    if (!document.querySelector('h1')) issues.push('missing_h1');
                    if (!document.querySelector('main')) issues.push('missing_main_landmark');
                    for (const btn of document.querySelectorAll('button')) {
                        const rect = btn.getBoundingClientRect();
                        if (rect.width === 0 || rect.height === 0) continue;
                        const label = (btn.innerText || btn.getAttribute('aria-label') || '').trim();
                        if (!label) issues.push('unlabeled_button:' + (btn.id || btn.className));
                    }
                    for (const ctrl of document.querySelectorAll('input, select, textarea')) {
                        const rect = ctrl.getBoundingClientRect();
                        if (rect.width === 0 || rect.height === 0 || ctrl.type === 'hidden') continue;
                        const hasLabel = Boolean(
                            ctrl.closest('label') ||
                            (ctrl.id && document.querySelector(`label[for="${ctrl.id}"]`)) ||
                            ctrl.getAttribute('aria-label') ||
                            ctrl.getAttribute('aria-labelledby')
                        );
                        if (!hasLabel) issues.push('unlabeled_control:' + (ctrl.id || ctrl.name || ctrl.tagName));
                    }
                    return issues;
                }"""
            )
            self.assertEqual(portal_a11y, [], f"Portal accessibility issues: {portal_a11y}")

            portal.set_viewport_size({"width": 320, "height": 640})
            portal.wait_for_timeout(100)
            overflow = portal.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            self.assertLessEqual(overflow, 2, f"Portal horizontal overflow at 320px reflow width: {overflow}px")
            portal.set_viewport_size({"width": 1280, "height": 800})

            portal.fill("#pv-sys", "134")
            portal.fill("#pv-dia", "84")
            portal.click("#portal-vitals-form button[type='submit']")
            portal.wait_for_selector("#portal-vitals-result:not(.hidden)")
            portal.fill("#pcg-name", "Mei Lin")
            portal.uncheck("#pcg-scope-urgent_readings")
            portal.click("#portal-caregiver-form button[type='submit']")
            portal.wait_for_selector("#portal-cg-invite-result:not(.hidden)")
            self.assertIn("khai-cg-", portal.inner_text("#portal-cg-invite-result"))
            portal.wait_for_function("() => document.querySelectorAll('#portal-caregivers-list .item-box').length >= 1")
            self.assertGreaterEqual(portal.locator("#portal-caregivers-list .item-box").count(), 1)
            self.assertIn("Missed-dose adherence", portal.inner_text("#portal-caregivers-list"))

            # A second profile can be invited with narrower consent.
            portal.fill("#pcg-name", "Arjun Menon")
            portal.uncheck("#pcg-scope-urgent_alerts")
            portal.uncheck("#pcg-scope-urgent_readings")
            portal.uncheck("#pcg-scope-medication_status")
            portal.click("#portal-caregiver-form button[type='submit']")
            portal.wait_for_function("() => document.querySelectorAll('#portal-caregivers-list .item-box').length >= 2")

            # Per-profile consent editing and revocation stay within the patient session.
            details = portal.locator("#portal-caregivers-list details").first
            details.evaluate("(e) => { e.open = true; }")
            details.locator("input[data-cg-edit-scope='medication_status']").uncheck()
            details.locator("button[type='submit']").click()
            portal.wait_for_function("() => document.getElementById('portal-cg-invite-result').textContent.includes('Consent updated')")
            portal.locator("#portal-caregivers-list button[data-cg-revoke]").first.click()
            portal.wait_for_function("() => document.querySelectorAll('#portal-caregivers-list .badge.muted').length >= 1")

            portal.click("#portal-signout")
            portal.wait_for_selector("#portal-login-view:not(.hidden)")
            portal.close()

            # 8b. Staff portal review inbox sees the patient's check-in and requests
            page.click("#nav-portal")
            page.wait_for_selector("#portal-checkins-list .item-box")
            self.assertIn("SGP01", page.inner_text("#portal-checkins-list"))
            page.wait_for_selector("#portal-requests-list .item-box")
            self.assertIn("SGP01", page.inner_text("#portal-requests-list"))

            # 9. Monetisation Plans & Licensing tab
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

            # Buyer readiness evidence + sales pipeline should render without errors.
            page.wait_for_function("() => document.getElementById('readiness-score').textContent.includes('ready')")
            self.assertIn("Security:", page.inner_text("#readiness-box"))
            page.wait_for_function("() => document.getElementById('sales-leads-list').textContent.includes('E2E Demo Hospital')")

            staff_a11y = page.evaluate(
                """() => {
                    const issues = [];
                    if (!document.querySelector('main')) issues.push('missing_main_landmark');
                    for (const btn of document.querySelectorAll('button')) {
                        const rect = btn.getBoundingClientRect();
                        if (rect.width === 0 || rect.height === 0) continue;
                        const label = (btn.innerText || btn.getAttribute('aria-label') || '').trim();
                        if (!label) issues.push('unlabeled_button:' + (btn.id || btn.className));
                    }
                    return issues;
                }"""
            )
            self.assertEqual(staff_a11y, [], f"Staff console accessibility issues: {staff_a11y}")

            browser.close()

        self.assertEqual(errors, [], f"Console/page errors detected: {errors}")
        self.assertEqual(failed_requests, [], f"HTTP >=400 responses detected: {failed_requests}")


if __name__ == "__main__":
    unittest.main()
