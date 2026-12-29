# N-03 — Draft ACR / VPAT worksheet (NOT conformance)

**Owner:** Product / Frontend Lead + named accessibility assessor (external)  
**Status:** partial — internal draft worksheet generated from automated keyboard/DOM checks only.  
**Authoritative readiness gap:** `accessibility_conformance` in `/api/admin/readiness` remains `not_yet_evidenced`.

> **Not an ACR/VPAT, not conformance, not certification.** This draft is based on automated Playwright keyboard/DOM assertions and code inspection only. It is **not** a completed Accessibility Conformance Report (ACR/VPAT), **not** WCAG 2.1 AA / EN 301 549 / NHS DTAC conformance, **not** assistive-technology user testing, and **not** endorsement or legal/regulatory approval. Rows marked `Partially Supports` or `Not Evaluated` must be assessed by a qualified accessibility assessor with assistive-technology users before any buyer submission.

## What is implemented

- `khai_hospital/accessibility.py` — frozen `acr-vpat-draft-v1` worksheet (13 criteria) with honest ratings, inspectable sources, PHI-free build/config/schema fingerprint, and the explicit `draft_not_conformance` status.
- `GET /api/admin/accessibility/acr-draft` and `GET /api/admin/accessibility/acr-draft.csv` (admin-only, PHI-free).
- `python -m khai_hospital.cli acr-draft [--format json|csv] [--output ...]`.
- Existing automated evidence: `tests/test_ui_e2e.py` keyboard-only slot confirmation (`aria-pressed`, `aria-live`, native `<button>`), portal landmark/heading assertions, and 400% zoom / 320px horizontal-overflow checks.

## What this does NOT claim

- No WCAG 2.1 AA / WCAG 2.2 AA / EN 301 549 / Section 508 / NHS DTAC conformance claim.
- No independent accessibility audit or assessor sign-off.
- No screen-reader (NVDA/JAWS/VoiceOver/TalkBack), switch, magnifier, voice-control, or real assistive-technology user testing.
- No color-contrast, target-size, text-spacing, forced-colors, PDF/UA/tagged-PDF, or full error-identification audit.
- No clinician-reviewed localisation accessibility QA (S-06 remains external).

## External steps required before a real ACR/VPAT

1. Qualified accessibility assessor completes a dated WCAG 2.1 AA / EN 301 549 v3.2.1 ACR/VPAT across `/portal` and the staff console (automated + manual keyboard + screen-reader).
2. Assistive-technology users test high-risk flows: slot confirmation, medication review, vitals check-in, document handoff.
3. Audit contrast, target sizes, text spacing, error identification, forced-colors mode, and generated PDFs/tagged documents.
4. Localise aria-label/help text and repeat accessibility QA in clinician-reviewed languages.
5. Publish the signed ACR/VPAT with scope, method, and remediated/unremediated items — without claiming certification or endorsement.
