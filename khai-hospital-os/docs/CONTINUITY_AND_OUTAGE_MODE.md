# N-08 — Operator-declared outage / continuity mode

**Owner:** Biswajit Roy Bardhan / KHAI
**Status:** in-product degraded-operations bookkeeping control. **Not** high availability, failover, offline EMR replication, DR restore evidence, or clinical validation. It does **not** promote `ha_dr` in `/api/admin/readiness`.

## 1. What the mode does

When the site's network, upstream HIS/EMR link, or appliance is degraded, an **admin** explicitly declares an outage. While that outage is active:

- A before-request guard pauses **all mutating clinical endpoints** (`POST/PUT/PATCH/DELETE` on `/api/*` and `/fhir/*`), returning `503 continuity_outage_active` with `clinical_actions: 0`.
- Read-only endpoints continue to work for situational awareness.
- `/api/auth/login` and `/api/continuity/*` remain writable so staff can authenticate, record **PHI-free paper-fallback markers**, and perform human reconciliation.
- Every outage declaration, marker, reconciliation decision and resolution is appended to the SHA-256 hash-chained `audit_log`.

**No clinical action is auto-replayed on reconnect.** Markers are bookkeeping evidence that paper work occurred, not orders, administrations, bookings, or decisions inside KHAI.

## 2. Operator procedure

1. **Declare:** `POST /api/continuity/outage` (admin) with a non-PHI `reason` and optional `site_code`. Only one active outage is allowed at a time.
2. **Paper fallback:** follow the hospital's approved paper procedure. Optionally record non-PHI markers via `POST /api/continuity/markers` (admin/coordinator/clinician):
   - `category` from `paper_medication_administration`, `paper_clinical_order`, `paper_lab_or_radiology_request`, `paper_consent_capture`, `paper_appointment_request`, `paper_vitals_charting`, `paper_other_non_clinical`
   - `count` (1–500), optional `site_code`, optional short operational `note`
   - Notes containing known participant codes, code-like tokens (`SGP01`), or long digit runs are rejected. Do not put PHI in notes.
3. **Check status:** `GET /api/continuity/status` (any authenticated staff) shows the active outage and pending marker count.
4. **Reconcile after reconnect:** `POST /api/continuity/markers/<marker_uid>/reconcile` (admin/coordinator) with an explicit `decision` (`reconciled_human_review` or `discarded_by_human`) and a non-empty reviewer note. `GET /api/continuity/reconciliation/<outage_uid>` produces a PHI-free committee checklist (free-text notes excluded).
5. **Resolve:** `POST /api/continuity/outage/<outage_uid>/resolve` (admin) is refused (`409 pending_reconciliation`) while any marker remains pending. Once resolved, normal API behaviour resumes.

## 3. Boundaries and remaining gaps

- This is **single-appliance bookkeeping**: KHAI still has no HA/failover, replication, point-in-time recovery, or offline EMR sync. `ha_dr` remains `not_yet_evidenced` until a real operator restore drill report exists (`G-20`, `tools/benchmark_scale_dr.py`).
- Paper markers do not reconcile clinical data automatically; a named human owner must review chart parity under local clinical governance.
- Interaction with `N-05` shadow mode: when `SHADOW_MODE=1`, the stricter observe-only guard takes precedence and all `/api/continuity/*` writes are refused (403), while `GET /api/continuity/status` remains read-only.
- Stationary/power continuity (UPS, solar, edge hardware BOM) and site-specific downtime SOPs remain external deployment responsibilities.
