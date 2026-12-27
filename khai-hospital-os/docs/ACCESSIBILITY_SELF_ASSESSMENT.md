# N-03 — Accessibility conformance self-assessment (partial draft, not an ACR/VPAT)

**Status:** internal partial self-assessment of the patient appointment-confirmation flow. **Not** an ACR/VPAT, not EN 301 549 / WCAG 2.2 conformance, and not assistive-technology user testing. Procurement requests for a recent ACR/VPAT (NHS DTAC, NSW/Queensland, EU EAA) remain **unmet** until a qualified assessor completes one.

**Legal reference note:** EN 301 549 v3.2.1 (WCAG 2.1 AA) remains the cited EU legal reference; v4.1.1 (WCAG 2.2, Sep 2026) is not yet cited in the EU Official Journal.

## 1. What was verified in-repo

Automated Playwright coverage in `tests/test_ui_e2e.py` exercises the suggested-slot → patient-confirmation flow using **keyboard only**:

| Check | Basis | Result |
|---|---|---|
| Slot chips are native `<button type="button">` with `aria-pressed` state toggled on selection | `static/portal.js`, E2E assertion `aria-pressed='true'` | Keyboard-focusable and Enter-activatable |
| Selected-slot announcement uses `aria-live="polite"` hint | `static/portal.js` | Implemented; automated test does not assert screen-reader speech |
| Confirmation button is a native `<button type="button">` with an explicit `aria-label` stating that it books the exact slot immediately | `static/portal.js`, E2E `aria-label` check | Keyboard-focusable and Enter-activatable; no modal trap |
| No inline scripts/styles or external fetches (CSP self-only) | `app.py`, E2E zero console errors | Pass |
| `khai_hospital/static/styles.css` `:focus-visible` rule + `@media (max-width: 420px)` reflow + automated Playwright DOM checks (`<h1>`, `<main>`, button/control accessible names, and `320px` 400%-zoom horizontal overflow `<= 2px` on `/portal` + button labels on `/`) | `static/styles.css`, `tests/test_ui_e2e.py` | Pass |
| Confirmation requires an explicit patient action; no autonomous booking | `patient_portal.py`, E2E confirmation assertions | Pass |

## 2. Known gaps (do not represent as conformant)

- **No ACR/VPAT** against WCAG 2.1 AA / EN 301 549 v3.2.1 or WCAG 2.2 / v4.1.1.
- **No testing with assistive-technology users** (screen readers, switch devices, magnifiers, voice control) and no keyboard-only walkthrough of the full staff Command Center.
- **Color contrast ratios, target sizes across all secondary actions, text spacing overrides, and full error-identification criteria** have not been formally audited across every tab.
- **Emergency Card PDF and portable FHIR exports** have not been checked for tagged-PDF/document accessibility.
- **Localisation** of `aria-label` strings falls back to English for any locale without a matching i18n key; native-language accessibility QA is outstanding (`S-06`).

## 3. Next steps for a genuine ACR
1. Complete a WCAG 2.1 AA / EN 301 549 v3.2.1 audit of `/portal` and the staff console, including automated axe checks plus manual keyboard and screen-reader passes.
2. Recruit assistive-technology users to test the high-risk confirmation flow (booking, refill review, vitals check-in).
3. Assess generated PDFs and print views.
4. Publish the resulting ACR/VPAT with dated scope, method, and remediated/unremediated items — without claiming certification or endorsement.
