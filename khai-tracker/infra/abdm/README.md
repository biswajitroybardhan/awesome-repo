# ABDM integration (scaffold)

This folder holds ABDM (Ayushman Bharat Digital Mission) configuration
templates for Khai Tracker.

- `sandbox-config.example.json` — sandbox settings template.
- `sandbox-config.json` / `production-config.json` — local, git-ignored copies
  with real credentials.

## Status

No ABDM client is implemented in this scaffold yet. Nightly sandbox checks run
`scripts/abdm_sandbox_test.py`, which currently prints a stub message and makes
no network calls.

## Before going live

- Confirm current ABDM program status and onboarding requirements with the
  official source; do not claim certification or government endorsement.
- Keep client secrets server-side; never ship them in the Android app.
- Require patient consent and human review for any clinical workflow.
- Log access and exchange events for audit.
