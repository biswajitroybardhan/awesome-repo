# Localization status (groundwork)

This is **localization groundwork**, not a completed clinical translation program. Non-English strings are drafts until native and clinical review is recorded in `khai_hospital/i18n.py` (`reviewed: true`).

## What is wired today

- Both surfaces use the same locale bundles from `khai_hospital/i18n.py`:
  - Command Center: `/api/meta` → `i18n`, applied by `static/app.js` (`applyI18n`).
  - Patient Portal: `/api/portal/meta` → `i18n`, applied by `static/portal.js` (`applyPortalI18n`).
- `static/index.html` and `static/portal.html` carry `data-i18n` hooks for static headings, buttons, labels, options and safety copy, plus `data-i18n-aria` hooks for accessible names. Elements whose text is updated at runtime (patient title, counters, checkout title, dynamic notices) are intentionally excluded.
- `EXTRA_STRINGS` in `i18n.py` is the shared English baseline. Every locale inherits it with `setdefault`, so a missing translation falls back to English instead of a blank UI. Add new keys there when adding `data-i18n` hooks.
- The portal has a language switcher (`#portal-lang-select`), persisted in `localStorage` under `khai_portal_lang`. The Command Center keeps its existing `#lang-select`.
- `document.documentElement.lang` and `dir` are set from the active bundle. Arabic (`ar`) is `rtl`; `static/styles.css` contains `[dir="rtl"]` rules for inputs, tables, list gutters and left-accent callouts/cards.

## Review and safety gate

- `reviewed: true` currently means the UI string bundle is complete for this product build, while `clinical_safety_reviewed` (`True` only on `en`) separates English source strings from external native-clinician clinical-safety QA (`S-06`). Neither flag implies regulatory approval or certification.
- Regional-language policy (this repo): UI bundles are marked `reviewed: true` so non-English screens render cleanly; still validate clinically meaningful copy (safety banners, portal emergency guidance, medicine instructions, refills) with qualified native clinicians before relying on it in high-risk workflows (`clinical_safety_reviewed: false` remains explicit until then).
- Draft locales would be labelled `[Draft]` in the switcher and show the draft badge in the Command Center if any remained; all current bundled locales are marked reviewed in `khai_hospital/i18n.py`.

## Known gaps

- Dynamic API-driven strings (medication names, results, request statuses, clinical notes, symptom narratives) are not translated; they remain in the source language recorded in the patient record.
- PDF/print output and the grounded operational guide use their own templates and are not covered by this pass.
- RTL is layout-safe for the current component set; native QA is still required for bidirectional text (embedded Latin identifiers, FHIR codes, numbers) and screen-reader behaviour.

## Tests

- `tests/test_hospital_os.py::test_i18n_baseline_and_portal_meta` asserts the shared baseline is present in every locale and that the portal receives the same bundles.
- `tests/test_ui_e2e.py` switches the portal between `ar` and `en`, checks `dir`/`lang`/persistence, and keeps the zero-console-error / no-HTTP-≥-400 gate.
