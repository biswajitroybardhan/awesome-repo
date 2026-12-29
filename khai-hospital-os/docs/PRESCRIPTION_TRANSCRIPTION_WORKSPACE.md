# G-29 — Manual prescription-transcription workspace (NO OCR, NO interpretation)

**Owner:** Clinical Governance Lead + Pharmacist Lead (both still to be named)
**Status:** partial — software workflow shipped; site SOP, clinical validation and named governance sign-off remain external.

> **Hard safety boundary:** KHAI **does not read handwriting, does not run OCR, does not interpret prescription images, and does not create, alter, sign, refill, or dispense any medication order**. This is a local-only *intake + human transcription + independent human verification* workspace. Every record carries `ocr_enabled: false`, `interpretation_enabled: false`, `order_created: false` and the disclaimer below. It is **not** a clinical decision, not a validated digitisation accuracy claim, and not a substitute for the originating prescriber.

## Why this design

`docs/REGULATORY_BOUNDARY_MAPPING.md` and `docs/NEXT_WAVE_OPPORTUNITIES.md` explicitly prohibit autonomous prescription action and image interpretation by KHAI. A misread drug name, strength, decimal point, or frequency in a handwritten prescription is a high-severity medication error. The only safe role for software here is custody of the original image and an auditable, two-person human verification trail — following the existing local-only precedent in `khai_hospital/nutrition_review.py`.

## Workflow (three explicit human steps)

1. **Intake** — `POST /api/prescription-review/intake` (multipart: `code`, `image`, `authorisation_ack=true`, optional `notes`), roles `coordinator`, `clinician`, `pharmacist`, `admin`.
   - MIME sniffing (JPEG/PNG/WebP only; declared type mismatch rejected), size cap (default 10 MB, max 50 MB), non-empty check, SHA-256, exclusive create (`xb`), path-traversal guard on reads.
   - Stored on local disk under `KHAI_PRESCRIPTION_UPLOAD_DIR`; **never sent to third parties**; no external browser fetches (`connect-src 'self'`).
   - Status `intake_pending_transcription`.
2. **Manual transcription** — `POST /api/prescription-review/records/<uid>/transcribe` (JSON), roles `clinician`, `pharmacist`.
   - Human types `medication_name`, `strength`, `dose`, `frequency`, `route`, `duration`, `quantity`, `prescriber_name`, `prescription_date` while looking at the original image served by `GET /api/prescription-review/records/<uid>/image`.
   - `legibility: "legible"` requires the four core fields; `"partially_legible"` additionally requires `uncertainty_note`; `"illegible"` rejects all medication fields and sets `escalated_illegible` instead.
   - Status `pending_independent_verification`. **No `medication_orders` row is touched.**
3. **Independent verification** — `POST /api/prescription-review/records/<uid>/verify` (JSON), roles `clinician`, `pharmacist`.
   - A **different named reviewer** (`verified_by != transcribed_by`) must set `attestation: true` (line-by-line comparison against the original) and `decision`: `confirmed`, `corrected` (with explicit `corrections`), or `rejected` (with reason).
   - `confirmed`/`corrected` → `verified_manual_transcription`; `rejected` → `rejected`. Still **no order created** — a clinician must separately follow the existing medication-order draft/sign-off flow if clinically appropriate.

## Configuration

| Setting | Default | Purpose |
|---|---|---|
| `KHAI_PRESCRIPTION_REVIEW_ENABLED` | `0` in production, `1` in dev | Explicit operator opt-in; 503 when off |
| `KHAI_PRESCRIPTION_UPLOAD_DIR` | `<DATA_DIR>/prescription_uploads` | Local disk storage only |
| `KHAI_PRESCRIPTION_MAX_IMAGE_BYTES` | `10485760` (10 MB; capped at 50 MB) | Upload size cap |

## Safety and privacy properties

- **App-level guards:** under `SHADOW_MODE=1` all POST endpoints return `403 shadow_mode_read_only` (N-05); during an active N-08 outage they return `503 continuity_outage_active`. Login is the only allowed POST in shadow mode.
- **Audit:** every intake, image view, transcription, and verification appends a PHI-free entry to the SHA-256 hash-chained `audit_log` (no patient code, drug name, prescriber, or filename in audit detail; only `record_uid`, `image_sha256`, status/legibility/decision flags).
- **Minimum necessary:** `GET /api/admin/prescription-review/summary` exposes status counts only — no PHI, no medication names, never included in sales/CRM/board/TCO exports.
- **CSP:** unchanged `style-src 'self'`, `connect-src 'self'`, no inline scripts/styles, no external fetches.

## Disclaimer (shown on every record)

> Manual human transcription and independent verification workspace only. KHAI does NOT perform OCR, handwriting recognition, or image interpretation, and does NOT create, alter, sign, refill, or dispense any prescription or medication order. Images stay on local disk and are never sent to third parties. Illegible or uncertain prescriptions must be escalated to the originating prescriber or a named clinician.

## Still external before clinical use

- Named Clinical Governance Lead and Pharmacist Lead to approve a site SOP (who may intake, transcribe, verify, and escalate).
- Site-specific validation of the transcription workflow with real paper prescriptions, including high-alert medication double-check rules and legibility criteria.
- Local legal/privacy review of storing paper-prescription images (consent, retention, access/correction duties) in CN/SG/AU/etc.
- Role-based training records (G-23) covering this workflow and explicit prohibition on entering unverified transcriptions into medication orders.
- No accuracy figure, certification, or clinical-outcome claim is made for this workflow.
