# CI and regression gates (software controls only)

Workflow: `.github/workflows/ci.yml` (runs on push/PR to `master`/`main` and manual dispatch).
Dev dependencies: `requirements-dev.txt` (`playwright` + Chromium for the browser E2E test).

## Gates

1. **Bytecode compile:** `python -m compileall -q khai_hospital tests tools`.
2. **Unit + browser E2E:** `python -m unittest discover -s tests -v`.
   - `GuardAndEvidenceSourceCoverageTests.test_every_mutating_route_is_blocked_in_shadow_mode` enumerates `app.url_map.iter_rules()` and sends a request for **every registered non-GET method** under `SHADOW_MODE=1`, asserting `403 shadow_mode_read_only`, `clinical_actions: 0`, unbounded allowlist (`/api/auth/login`, `/api/shadow/*` only), unchanged clinical table counts and a valid hash chain.
   - `GuardAndEvidenceSourceCoverageTests.test_every_mutating_route_is_blocked_during_continuity_outage` does the same during an active N-08 outage, asserting `503 continuity_outage_active`, allowlist limited to login + `/api/continuity/*`, unchanged clinical tables, valid audit chain and successful human reconciliation on resolve.
   - `GuardAndEvidenceSourceCoverageTests.test_all_g21_g26_inspectable_sources_resolve_and_validator_fails_closed` validates **every** `inspectable_sources` entry in `REQUIREMENT_MATRIX` (G-21) and `JURISDICTION_PACKS` (G-26) plus every N-03 `DRAFT_CRITERIA` `inspectable_sources` entry (13 criteria) and `EXTRA_SURFACES` (G-21 counsel review, G-24 attribution, G-25 incentive review/disbursement sub-actions, N-07 benchmark, and G-01/G-02/G-03/G-05 committee routes, CLI commands and docs, plus the external assurance/pilot handoff register) against real files/directories, Flask routes (exact rule match required for `EXTRA_SURFACES` Flask entries) and CLI subcommands derived from `cli.py`, plus negative cases to prove the validator fails closed.
3. **POC control harness:** `python tools/poc_harness.py --json ...` (6/6 software-control cases; `status: pass`, `phi_free: true`).
4. **Conformance fixtures:** `python tools/validate_conformance_fixtures.py --json ...` (4/4 synthetic structural checks).
5. **CLI/export smoke:** `installer-manifest` + `installer-verify` (air-gap SHA-256 bundle, 23 schema versions), `schema-status`, `rfp-matrix` (JSON + CSV), `jurisdiction-pack` (ALL JSON + SG CSV), `evidence-sources`, `acr-draft` (N-03 draft, not conformance), `counsel-review-summary`, `committee-evidence` (JSON + CSV).
6. **Report check:** `python tools/ci_check_reports.py <dir>` asserts well-formed passing reports (`checked_reports: 12`), `phi_free: true`, no synthetic patient codes/drug/prescriber names, LF-only CSV endings, no unresolved evidence sources (including `n03_criteria == 13` and `extra_surfaces >= 48`), ACR draft not conformance, counsel review default `reviewed_scopes == 0`, and committee default `constitution_status == "not_constituted"` with `hospital_constituted_committee_verified`/`regulatory_clearance` false and `clinical_actions_executed == 0`.

## Claim limits

A green CI run evidences **only** that the in-repo software controls, guard coverage and PHI-free
export paths behave as specified on synthetic data. It is **not** a hospital POC, clinical
validation, penetration test, SOC 2 / ISO 27001 certification, legal/regulatory determination,
WCAG/EN 301 549 conformance, or evidence of real-world outcomes. All external acceptance,
named human owners, site-specific validation and independent assurance remain open items in
`docs/CAPABILITY_GAP_REGISTER.md`.
