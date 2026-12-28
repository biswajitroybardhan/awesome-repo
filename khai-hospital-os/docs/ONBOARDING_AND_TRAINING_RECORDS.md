# G-14 / G-23 — Onboarding checklist, air-gap bundle manifest & training records

**Owner:** Biswajit Roy Bardhan / KHAI
**Status:** in-product operator tools (`khai_hospital/onboarding.py`, migration `0015_onboarding_training`). **Not** a guided browser installer wizard, signed ISO/VM appliance, clinical competency certification, or regulatory accreditation.

## 1. Safety and honesty boundaries

- Onboarding confirmations are **manual human sign-off records** with an operator ID, evidence reference, and audit-chain entry. They never execute clinical actions or promote any `not_yet_evidenced` buyer-readiness gap (`sso_scim`, `third_party_assurance`, `ha_dr`, `terminology_conformance`). `/api/admin/readiness` remains authoritative.
- The air-gapped installer manifest is a PHI-free SHA-256 inventory of local runtime files plus placeholder `.env.example`; it contains no secrets, performs no external fetches, and is **not** a signed ISO/VM image or certified hardened appliance. Real air-gapped deployment remains an operator-run process.
- Role-based curricula grade **safety and governance boundaries** (no autonomous clinical actions, patient-explicit booking, consent scopes, PHI-free exports, honest readiness) against a frozen server-side question bank; answers are never sent to the client.
- Assessments require explicit human attestation (`recorded_by` admin) and a non-PHI `evidence_ref`; a passing score is ≥80%. Certificates are **internal training records only**, not clinical licences or professional/accreditation certificates.
- Free-text references/notes containing participant-code-like tokens, 6+ digit runs, or any `patients.code` substring are rejected. All reports are PHI-free.

## 2. G-14 manual onboarding checklist (8 steps)

`site_owner_named`, `deployment_boundary`, `rbac_site_scoping`, `shadow_acceptance_window`, `backup_restore_drill`, `role_curricula_completed`, `consent_privacy_review`, `readiness_gaps_acknowledged`.

```bash
python -m khai_hospital.cli onboarding-checklist
python -m khai_hospital.cli installer-manifest --output airgap-manifest.json
# transfer bundle + manifest offline; on the target host:
python -m khai_hospital.cli installer-verify --manifest airgap-manifest.json --root /opt/khai-hospital-os
```

Admin endpoints: `GET /api/admin/onboarding/checklist`, `POST /api/admin/onboarding/steps/<step_id>/confirm`, `GET /api/admin/onboarding/summary`, `GET /api/admin/installer/manifest`.

## 3. G-23 curricula, assessments and refreshers

Frozen curricula for `admin`, `clinician`, `pharmacist`, `coordinator`, `radiologist_mdt` (3 safety questions and 3 modules each; refresher intervals 180–365 days).

| Method & path | Purpose |
|---|---|
| `GET /api/training/curriculum` | Signed-in staff member's own curriculum (no answer keys) |
| `GET /api/admin/training/curricula` | Curriculum catalogue with refresher intervals |
| `POST /api/admin/training/assessments` | Server-grade answers + human attestation; creates internal certificate record |
| `GET /api/admin/training/records` | Training records (optionally `?username=`) |
| `GET /api/admin/training/records/<uid>` | Internal certificate payload with explicit disclaimer |
| `GET /api/admin/training/records.csv` | Minimum-necessary PHI-free CSV |
| `GET /api/admin/training/refreshers` | Latest competent record per staff with due/overdue status |

Aggregate onboarding/training counts are surfaced in `GET /api/admin/board/dashboard` under `operational_posture.onboarding_and_training` without promoting any readiness gap.

## 4. Still external

- A real guided UI setup wizard, signed offline installer/VM image, and operator air-gap deployment test on target infrastructure.
- Site-specific clinical competency validation, named clinical governance sign-off on curricula, refresher enforcement workflow, LMS/HRIS integration, and any professional or regulatory accreditation.
