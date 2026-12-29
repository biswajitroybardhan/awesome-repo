# CI and regression gates (software controls only)

Workflow: `.github/workflows/ci.yml` (runs on push/PR to `master`/`main` and manual dispatch).
Dev dependencies: `requirements-dev.txt` (`playwright` + Chromium for the browser E2E test).

## Gates

1. **Bytecode compile:** `python -m compileall -q khai_hospital tests tools`.
2. **Unit + browser E2E:** `python -m unittest discover -s tests -v`.
   - `GuardAndEvidenceSourceCoverageTests.test_every_mutating_route_is_blocked_in_shadow_mode` enumerates `app.url_map.iter_rules()` and sends a request for **every registered non-GET method** under `SHADOW_MODE=1`, asserting `403 shadow_mode_read_only`, `clinical_actions: 0`, unbounded allowlist (`/api/auth/login`, `/api/shadow/*` only), unchanged clinical table counts and a valid hash chain.
   - `GuardAndEvidenceSourceCoverageTests.test_every_mutating_route_is_blocked_during_continuity_outage` does the same during an active N-08 outage, asserting `503 continuity_outage_active`, allowlist limited to login + `/api/continuity/*`, unchanged clinical tables, valid audit chain and successful human reconciliation on resolve.
   - `GuardAndEvidenceSourceCoverageTests.test_all_g21_g26_inspectable_sources_resolve_and_validator_fails_closed` validates **every** `inspectable_sources` entry in `REQUIREMENT_MATRIX` (G-21) and `JURISDICTION_PACKS` (G-26) against real files/directories, Flask routes and CLI subcommands derived from `cli.py`, plus negative cases to prove the validator fails closed.
3. **POC control harness:** `python tools/poc_harness.py --json ...` (6/6 software-control cases; `status: pass`, `phi_free: true`).
4. **Conformance fixtures:** `python tools/validate_conformance_fixtures.py --json ...` (4/4 synthetic structural checks).
5. **CLI/export smoke:** `installer-manifest` + `installer-verify` (air-gap SHA-256 bundle, 20 schema versions), `schema-status`, `rfp-matrix` (JSON + CSV), `jurisdiction-pack` (ALL JSON + SG CSV), `evidence-sources`, `acr-draft` (N-03 draft, not conformance), `counsel-review-summary`.
6. **Report check:** `python tools/ci_check_reports.py <dir>` asserts well-formed passing reports, `phi_free: true`, no synthetic patient codes/drug/prescriber names, LF-only CSV endings and no unresolved evidence sources.

## Claim limits

A green CI run evidences **only** that the in-repo software controls, guard coverage and PHI-free
export paths behave as specified on synthetic data. It is **not** a hospital POC, clinical
validation, penetration test, SOC 2 / ISO 27001 certification, legal/regulatory determination,
WCAG/EN 301 549 conformance, or evidence of real-world outcomes. All external acceptance,
named human owners, site-specific validation and independent assurance remain open items in
`docs/CAPABILITY_GAP_REGISTER.md`.
