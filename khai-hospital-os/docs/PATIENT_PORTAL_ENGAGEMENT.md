# Patient Portal & Engagement Layer

The patient portal is a separate, consent-scoped web experience at `/portal`. It lets a
patient see the parts of their own record that are safe to release and send structured
requests back to the care team. It is deliberately narrower than the staff command center.

**Safety position:** the portal is decision support and communication, not a medical
device. It does not diagnose, prescribe, refill, book, or change treatment. Every clinical
request becomes human review work with an owner, priority, and SLA. Emergency symptoms
return an immediate emergency-care instruction and still raise an urgent staff task.

---

## 1. What the patient can see

The portal summary is built from the same SQLite record as the staff app, filtered to one
patient code:

| Section | Source | Release rule |
|---|---|---|
| Patient profile | `patients` | Code, age band, sex, clinic/ward, region, conditions, risk tier. No staff notes. |
| Consent | `consents` | Purpose, consent version, grant date, language. |
| Medicines | `med_orders` + `med_admin_plans` | Active orders with structured dose, route, food relation, times, days supply, high-alert/review flags. |
| Dose schedule | `med_dose_events` | Last 48 hours and next 48 hours, with timing/status and whether the patient may confirm. |
| Released results | `diagnostic_studies` | Only `status = 'signed_off'` with a non-empty clinician report. AI pre-reads and drafts are excluded. |
| Follow-ups | `followups` | Scheduled/completed follow-up records and summaries. |
| Home readings | encrypted `day_records` | Last seven days of BP, pulse, glucose, weight, and patient note. |
| Care reminders | deterministic rules | Missing medication plan, pharmacist review, missed doses, overdue follow-up, refill risk. |
| Requests | `patient_requests` | The patient's own refill and appointment requests and staff resolution notes. |
| Check-ins | `patient_checkins` | The patient's own check-ins and the response they received. |
| Education | condition-linked library | General education only; not personalised prescribing advice. |

It never exposes staff queues, other patients, AI pre-reads, draft reports, audit records,
raw HL7, ABDM outbox contents, or internal task details.

---

## 2. Authentication model

Patient access is intentionally separate from staff authentication.

1. An authorised staff member (`coordinator`, `clinician`, or `admin`) issues an invite with
   `POST /api/patients/<code>/portal-access`.
2. The server returns a one-time-display access code (`khai-pt-…`, 24 random bytes) and a
   4–8 digit PIN. Only the SHA-256 digest of the access code and a PBKDF2 hash of the PIN
   are stored.
3. The patient signs in at `/portal` with the code and PIN. The server issues a short-lived
   HS256 JWT with `scope = patient_portal`, one patient code, and a token UID.
4. Portal APIs require this token. Staff APIs require a staff JWT and reject portal tokens;
   portal APIs reject staff JWTs.
5. Five failed attempts within a rolling 15-minute window block sign-in for that invite until
   the window clears; staff can issue a new code immediately.
6. Revoking consent revokes every active portal invite for the patient. Existing sessions
   fail validation immediately because the token row is no longer active and consent is
   re-checked on every request.

The browser stores the portal JWT in `sessionStorage`, not a cookie, so the portal has no
ambient cookie authority and no CSRF surface. Access codes and PINs should still be handed
over through a verified channel.

### Demo access

When `KHAI_SEED_DEMO=1`, the reference database seeds one demo invite for `SGP01`:

- Access code: `khai-portal-demo-SGP01-2026`
- PIN: `246810`

`/api/portal/meta` exposes these values only while the demo token exists. Production
deployments must run with `KHAI_SEED_DEMO=0`, which seeds nothing.

---

## 3. Patient actions and escalation

All actions are auditable and create staff-owned work.

### Dose self-report

`POST /api/portal/doses/<id>/record` with `action = taken | skipped` and optional notes.

- The patient can only record a dose that belongs to them and whose window has opened.
- A skipped dose requires a reason.
- The record is attributed to `patient:<code>` with method `patient_reported`.
- High-alert skips still raise the existing clinician adherence task.
- The portal never places a dose on hold; that remains a clinician/admin action.

### Symptom check-in

`POST /api/portal/checkins` accepts structured symptoms, severity 1–5, optional temperature,
SpO2, systolic/diastolic BP, and a free-text note.

Deterministic red flags include chest pain, severe breathlessness, fainting, new confusion,
one-sided weakness, severe bleeding, self-harm thoughts, SpO2 < 92, systolic < 90 or ≥ 180,
diastolic ≥ 120, and temperature ≥ 39.0 °C or < 35.0 °C.

- Red flag → immediate emergency instruction, `urgent` priority, 1-hour SLA.
- Severity 4–5 without a red flag → `urgent` priority, 1-hour SLA.
- Severity 3 → `high` priority, 4-hour SLA.
- Otherwise → `medium` priority, 24-hour SLA.

A check-in is not a diagnosis. A clinician closes it with a review note via
`POST /api/patient-portal/checkins/<uid>/review`.

### Refill request

`POST /api/portal/refills` creates a pharmacist-owned review task. Duplicate open requests
for the same order are rejected with `409 duplicate_request`. No dispense, order, or refill
is created automatically.

### Appointment request

`GET /api/portal/appointments/suggestions?requested_for=&window=` returns up to three
conflict-checked weekday hour slots (read-only). Availability is computed conservatively from
local `followups` (`status='scheduled'`) and pending `patient_requests` suggestions, with a
per-hour capacity of 3 and a check against double-booking the same patient. It is **not** a
live hospital EMR calendar; the response states this `availability_basis` explicitly.

`POST /api/portal/appointments` creates a coordinator-owned task with optional preferred
date, window (`any/morning/afternoon/evening`), mode (`in_person/video/phone`), and an
optional `suggested_for` chosen from the currently offered slots. Past dates, arbitrary/forged
slots, and slots at or over capacity are rejected. The request stores a **suggested slot** for
review. No slot is booked automatically.

The patient sees the exact suggested slot in **Your requests** and books it only by pressing
the labelled one-tap **Confirm \<slot\>** button (the button click itself is the explicit
confirmation; there is no second browser dialog). That action calls
`POST /api/portal/appointments/<request_uid>/confirm`, which is entitlement-checked,
consent-scoped, and audited (`patient_appointment_confirmed`); it creates a follow-up and
resolves the linked coordinator task. If the displayed slot went stale or conflicted before
the tap, confirm returns `409 slot_unavailable` with a freshly suggested slot, logs
`patient_appointment_slot_resuggested`, and books **nothing** until the patient explicitly
confirms the new slot. Repeated confirms are idempotent for an already scheduled request.
Staff can independently confirm/schedule the same request through the staff resolve endpoint;
both paths are explicit human actions.

### Staff resolution

`POST /api/patient-portal/requests/<uid>/resolve` accepts `acknowledged`, `scheduled`,
`completed`, or `declined`. Role checks are applied per request type:

- Refill: pharmacist, clinician, admin.
- Appointment: coordinator, clinician, admin.

Completing or declining a request also resolves the linked review task.

---

## 4. API surface

### Patient (portal JWT)

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/portal/meta` | App name, session length, demo access when seeded. |
| `POST` | `/api/portal/login` | Exchange access code + PIN for a portal JWT. |
| `GET` | `/api/portal/summary` | Consent-scoped record summary, including rule-based result explanations. |
| `POST` | `/api/portal/checkins` | Submit a symptom check-in. |
| `POST` | `/api/portal/refills` | Submit a refill request. |
| `GET` | `/api/portal/appointments/suggestions` | Read-only, conflict-aware suggested slots (no booking). |
| `POST` | `/api/portal/appointments` | Submit an appointment request (suggested slot only; optional offered `suggested_for`). |
| `POST` | `/api/portal/appointments/<uid>/confirm` | One-tap explicit confirmation of the displayed slot; books a follow-up or re-suggests on `409 slot_unavailable`. |
| `POST` | `/api/portal/doses/<id>/record` | Record a patient-reported dose. |

### Staff (staff JWT)

| Method | Path | Roles |
|---|---|---|
| `GET` | `/api/patient-portal/overview` | coordinator, clinician, pharmacist, admin |
| `POST` | `/api/patients/<code>/portal-access` | coordinator, clinician, admin |
| `POST` | `/api/patient-portal/tokens/<uid>/revoke` | coordinator, clinician, admin |
| `POST` | `/api/patient-portal/requests/<uid>/resolve` | coordinator, clinician, pharmacist, admin |
| `POST` | `/api/patient-portal/checkins/<uid>/review` | clinician, admin |

Errors use a consistent shape:

```json
{"error": "consent_required", "message": "Patient consent is not active"}
```

Important status codes: `401` invalid session/credentials, `402 entitlement_required`,
`403 consent or role failure`, `404 cross-patient/not found`, `409 duplicate request`,
`429 too many failed sign-ins`.

---

## 5. Data model (additive)

`khai_hospital/db.py` adds four tables without changing existing tables:

- `patient_portal_tokens` — invite identity, token digest, PIN hash, label, status, expiry,
  last use, issuer, revocation time.
- `patient_portal_login_events` — success/failure and a truncated SHA-256 IP hash for
  lockout and investigation.
- `patient_checkins` — symptoms JSON, severity, vitals, urgency, emergency flag, response,
  status, linked task, reviewer.
- `patient_requests` — refill/appointment type, linked order, status, preferred date/window,
  mode, reason, resolution note, linked task, suggested slot, and confirmation actor/time.

All joins are by the patient `code`; there is no cross-patient read path.

`patient_caregivers` stores one row per caregiver profile: name, relationship, token digest,
status, `consent_scopes_json`, and creation/update/revocation timestamps. Each profile is
independently scoped, editable, and revocable.

---

## 5b. Caregiver multi-profile MVP

Household care is rarely one person: a spouse, an adult child, and a paid caregiver may each
play a different role. This MVP supports several caregiver profiles under one patient invite,
with the patient choosing exactly what each profile may see. It is an original, conservative
implementation of that household insight — no third-party branding or content is used.

**Consent scopes (server allowlist):** `adherence`, `urgent_alerts`, `urgent_readings`,
`medication_status`. New invites default to all four for backwards compatibility; the patient
can narrow or widen them later. Unknown or inactive categories are rejected with HTTP 400.
Existing caregiver rows from before the migration get an empty scope set and therefore a
digest with no categories (fail-closed); the patient can grant scopes explicitly via
**Manage consent**.

| Scope | Caregiver digest fields |
|---|---|
| `adherence` | 7-day adherence percentage, high-alert missed doses |
| `urgent_alerts` | Open urgent/high symptom check-ins |
| `urgent_readings` | Latest systolic BP observation |
| `medication_status` | Open medication discrepancy count |

**Consent gates:** a digest requires both an active patient `consents` row and an active
caregiver profile. Revoking patient consent revokes every profile; the patient can also revoke
one profile without affecting the others. Scope changes, invites, and revocations are written
to the hash-chained audit log (`caregiver_invite_issued`, `caregiver_consent_updated`,
`caregiver_access_revoked`) with the patient actor and prior/new scope sets.

**API (patient portal JWT only):**

- `GET /api/portal/caregivers` — profiles with `consent_scopes` and status.
- `POST /api/portal/caregivers` — invite with optional `consent_scopes`; returns one-time access code.
- `POST /api/portal/caregivers/<uid>/scopes` — update one profile's scopes.
- `POST /api/portal/caregivers/<uid>/revoke` — revoke one profile.
- `GET /api/caregiver/summary` — read-only digest with the caregiver's one-time code.

The portal UI provides a consent checkbox set on invite and per-profile **Manage consent** /
**Revoke access** controls. Clinical drafts, AI pre-reads, free-text notes, and the full record
are never included in a caregiver digest.

---

## 5c. Plain-language result explanations

Every clinician-signed report in **Released results** can show an **Explain this result** panel.
It is deterministic and rule-based (`result_explanations.py`, `patient-result-explain-r1`):
static templates are matched by study modality/type and describe the *kind* of test in general
terms. There is no LLM, no generative text, and no interpretation of the patient's own report.

- Only `status = 'signed_off'` reports with a non-empty clinician report are explained.
  Draft reports, AI pre-reads, observations/home readings and raw reference ranges are never
  passed to the explanation helper.
- Each explanation includes a `what_it_checks` line, a general plain-language note, the
  disclaimer "Plain language, not a diagnosis", a rule id/version, and a source object.
- Source links are resolved only from `reference_catalog_items` joined to provenance-tracked
  `reference_catalog_sources`, restricted to patient-information source types and `https://`
  URLs. The browser renders them as `target="_blank" rel="noopener noreferrer"` anchors;
  `connect-src 'self'` means no external fetch occurs.
- Lab-type templates (CBC, BMP, HbA1c, lipid panel) and procedure templates (imaging, biopsy,
  endoscopy, spinal tap) use the existing seeded reference catalog. Unknown studies get a
  generic explanation, never an invented interpretation.
- The panel is delivered inside the existing consent-scoped `/api/portal/summary` response;
  no new patient-facing endpoint is added.

Clinical governance still owns interpretation of any result. Localization of the rule text
follows the same native/clinical review gate as the rest of the i18n baseline; unreviewed
locales inherit the English template.

---

## 6. Commercial packaging

Two entitlement flags drive the patient layer:

- `patient_portal` — sign-in, summary, medicines, released results, follow-ups, education.
- `patient_engagement` — dose self-report, symptom check-ins, refill/appointment requests,
  and care-gap reminders.

Current plan mapping:

| Plan | Portal access | Engagement actions |
|---|---|---|
| `COMMUNITY_OPEN` | Yes | No |
| `CLINIC_PRO` | Yes | No |
| `HOSPITAL_ENTERPRISE` | Yes | Yes |
| `CLUSTER_NATIONAL` | Yes | Yes |

The public/district plan keeps read-only portal access because it improves chronic-care
follow-up and consent transparency. Engagement is the paid upgrade for hospitals that want
structured demand capture and asynchronous review work. There is no advertising, no sale of
patient data, and no patient-data revenue.

---

## 7. UI and CSP

- Page: `khai_hospital/static/portal.html`.
- Client: `khai_hospital/static/portal.js` (no framework, no inline script).
- Styling: portal classes appended to `khai_hospital/static/styles.css` (no inline styles,
  no `element.style.*`).
- The portal reuses the app's strict CSP: `script-src 'self'`, `style-src 'self'`,
  `connect-src 'self'`, `frame-ancestors 'none'`.
- The page includes a print stylesheet so patients can print a medication card.

The portal uses text nodes and DOM creation for all server data. It does not interpolate
untrusted values into HTML.

---

## 8. Verification

```powershell
# Full API/security/workflow suite
python -m unittest discover -s tests -p "test_*.py" -v

# Portal-specific tests
python -m unittest tests.test_hospital_os.HospitalOSTestCase.test_patient_portal_scoping_requests_and_consent_revocation -v
python -m unittest tests.test_hospital_os.HospitalOSTestCase.test_patient_portal_entitlement_gating -v

# Strict-CSP browser E2E (includes portal login, check-in, refill, appointment, sign-out)
python -m unittest tests.test_ui_e2e -v
```

The UI E2E fails on any console error or HTTP status ≥ 400. The portal flow is exercised
with the seeded demo invite before the billing test switches plans.

---

## 9. Deployment checklist

- [ ] `KHAI_SEED_DEMO=0`; confirm `/api/portal/meta` returns no demo block.
- [ ] `KHAI_DATA_KEY`, `KHAI_JWT_SECRET`, and `KHAI_PAYMENT_WEBHOOK_SECRET` set from a secret manager.
- [ ] TLS terminated at the reverse proxy; HSTS enabled there.
- [ ] Local DPIA, clinical safety review, and patient-facing copy reviewed in each language.
- [ ] Staff workflow agreed for portal invites, request SLAs, and check-in escalation.
- [ ] Emergency instructions and local crisis numbers localised before go-live.
- [ ] Retention/archival policy covers portal login events, check-ins, and requests.
- [ ] Monitor `402` entitlement changes and failed portal logins.
- [ ] Do not describe the portal as certified, government-approved, or a medical device.

---

## 10. Known limits

- The portal is web-only; no native mobile app or push notification is included.
- Caregiver profiles are digest-only; there is no caregiver proxy login into the patient
  portal and no bidirectional messaging. Caregivers see only the categories the patient shares.
- Education content is a small reference library, not a validated patient-education
  catalogue. Local clinical governance must approve any expansion.
- The failed-login lockout is per invite, not per IP or per patient, and relies on SQLite.
  A high-traffic deployment should move rate limiting to the edge or a shared store.
- Appointment requests capture preference only; scheduling integration is a separate
  hospital-system concern.
- The portal does not display billing, payments, or insurance information.
