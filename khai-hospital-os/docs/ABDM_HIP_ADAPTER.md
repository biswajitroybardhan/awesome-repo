# ABDM / ABHA HIP Adapter — Reference Implementation

`khai_hospital/abdm.py` is a **reference, sandbox-oriented** Health Information Provider
(HIP) adapter for India's Ayushman Bharat Digital Mission (ABDM). It implements the shape
of the ABDM Health Data Interchange (HIE-CM) provider flow and aligns exported FHIR R4
bundles with the published NRCeS ABDM profiles.

> **Honesty statement.** This adapter is **not certified**, **not registered** with the
> ABDM sandbox or production gateway, and has **no government partnership or endorsement**.
> The conformance fixtures and CLI validate request/response *shapes*, FHIR bundle
> invariants, and the encryption round-trip. They are not an ABDM conformance certificate.
> Before any real deployment, complete sandbox onboarding, validate the ECDH wire format
> against the current sandbox, replace the shared callback token with real gateway
> JWT/mTLS verification, and complete DPDP Act 2023 and clinical-safety reviews.

---

## 1. Scope

The HIP side is responsible for answering discovery, recording consent, releasing only
what the consent covers, and pushing encrypted health information to the HIU.

```
HIE-CM / HIU                         KHAI HIP adapter
    │  POST /hip/on-discover  ──────────▶ resolve ABHA → patient, derive care contexts
    │  ◀────────────── care contexts
    │  POST /hip/on-init      ──────────▶ persist consent artefact (signed status noted)
    │  ◀────────────── GRANTED/DENIED ack
    │  POST /hip/on-request   ──────────▶ validate consent + range + HI types
    │                                      build consent-scoped FHIR bundle
    │                                      ECDH + HKDF + AES-256-GCM encrypt
    │                                      queue encrypted push in outbox
    │  ──────────────▶ POST dataPushUrl    delivery worker (outside this repo)
    │  POST /hip/on-notify    ──────────▶ revoke/expire consent, unlink contexts
```

The adapter is **transport-agnostic**: it does not call the ABDM gateway directly.
Outbound callbacks and data pushes are written to `abdm_outbox` so an operator or worker
can deliver them with retries, idempotency, and an auditable status trail. This keeps the
request path synchronous and small, and avoids holding a gateway connection open while
building bundles.

The HIU (data-consumer) side is intentionally out of scope for this milestone.

---

## 2. Data model (additive tables)

All tables are additive; existing hospital tables are untouched.

| Table | Purpose |
| --- | --- |
| `abdm_patient_links` | ABHA address/number per patient: SHA-256 lookup hash, Fernet-encrypted value, masked display, optional GH-style number tail, link status, consent reference. |
| `abdm_care_contexts` | Deterministic `CC-…` IDs derived from stable records (patient record, medication orders, diagnostic studies, care plans). Stores display, type, HI types, occurred time, linked flag. |
| `abdm_consents` | Consent artefact snapshot: status, purpose, HI types, date range, expiry, access mode, consent manager, signature presence/status, encrypted raw payload. |
| `abdm_transactions` | Inbound/outbound transaction log keyed on `transactionId`, with encrypted request payload and status. |
| `abdm_data_transfers` | One row per prepared care-context push: checksum, resource count, sender public key, sender nonce, prepared/pushed status. |
| `abdm_outbox` | Queued outbound messages (data pushes, notify calls) with attempts, status, last error, and JSON payload. |

### ABHA privacy posture

An ABHA value is never stored in plaintext or used as a direct lookup key:

1. Normalise the ABHA address/number.
2. Store `sha256(normalised)` for equality lookup.
3. Store the value Fernet-encrypted for authorised display/export.
4. Store a masked display (`ab***@sbx`, `**-****-****-1234`) for UI and audit.
5. Refuse to link an ABHA already linked to another patient record.

Linking requires an **active local consent** row for the patient. Unlinking and
revocation are recorded in the hash-chained audit log.

---

## 3. Care contexts

Care contexts are derived deterministically, so repeated discovery is idempotent:

- `Patient/<code>` → outpatient record / wellness record
- `MedicationRequest/<order_uid>` → prescription
- `DiagnosticReport/<study_uid>` → diagnostic report
- `CarePlan/<proposal_uid>` → care plan

`_care_context_id()` hashes the patient code and stable reference. The newest context per
ID is kept. `sync_care_contexts()` upserts them; `link_care_contexts()` marks them linked
after the ABDM link flow. Revoked or expired consent unlinks the patient's care contexts.

---

## 4. Consent enforcement

Every data request is checked before a bundle is built:

- consent exists and status is `GRANTED`;
- `expiry_at` has not passed;
- requested date range is inside the consent's `dateRange`;
- requested HI types are a subset of the granted HI types;
- consent belongs to the resolved patient.

A revoked/expired consent cannot release data even if a stale care-context link exists.
Consent payloads are encrypted before storage; consent signatures are **recorded as
provided** but are not cryptographically verified. The adapter never signs on behalf of a
consent manager.

---

## 5. FHIR export

`build_abdm_bundle()` starts from the existing `$everything` export and then:

- removes local `Provenance` and local `Consent` resources;
- filters resource types by consent HI types (`HI_TYPE_RESOURCES`);
- filters by the consent date range;
- filters by the requested care contexts (with related observations and
  administrations linked through references);
- adds the ABHA identifier (`https://healthid.ndhm.gov.in`) and participant code;
- overlays NRCeS ABDM profile URLs on the bundle and supported resources;
- adds one synthetic `Encounter` per selected care context when consultation data is
  in scope, so the bundle reconciles to a care context.

Each requested care context is pushed as its own bundle/page. That keeps the data
minimal and ensures every AES-GCM encryption uses a fresh key pair and IV.

---

## 6. Encryption

The push uses the public ABDM/Fidelius guidance:

1. Generate an X25519 key pair and a 32-byte sender nonce.
2. Compute the shared secret with the HIU's X25519 public key.
3. XOR the sender and receiver nonces.
4. Use the **first 20 bytes** as the HKDF-SHA256 salt and derive a 32-byte key.
5. Use the **last 12 bytes** as the AES-256-GCM IV.
6. Send ciphertext, checksum (`sha256:<hex>`), sender public key, sender nonce, and
   key-material metadata.

The wire metadata follows the ABDM data-push shape:

```json
{
  "transactionId": "TX-...",
  "entries": [
    {
      "careContextReference": "CC-...",
      "content": "<base64 ciphertext>",
      "media": "application/fhir+json",
      "checksum": "sha256:<hex>"
    }
  ],
  "keyMaterial": {
    "cryptoAlg": "ECDH",
    "curve": "Curve25519",
    "dhPublicKey": {
      "keyValue": "<DER SPKI base64>",
      "expiry": "2026-12-14T09:03:00Z",
      "parameters": "Curve25519"
    },
    "nonce": "<base64 32-byte nonce>"
  },
  "pageNumber": 1,
  "pageCount": 1
}
```

`encrypt_bundle_for_transfer()` and `decrypt_bundle_from_transfer()` are used for the
round-trip self-test and for HIU-side validation in tests.

> **Compatibility caveat.** Some ABDM/Fidelius libraries use BouncyCastle explicit
> parameters or an uncompressed `0x04 || X` point rather than DER SPKI. The loader accepts
> raw 32-byte keys, DER SPKI, and an uncompressed point prefix, but the exact wire format
> **must be validated against the current ABDM sandbox** before production use. Do not
> assume this implementation is byte-compatible with every gateway.

---

## 7. HTTP API

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| GET | `/api/abdm/status` | any authenticated | Adapter status, environment, capabilities, counts (no secrets). |
| GET | `/api/abdm/conformance` | admin/coordinator/clinician | Run fixture + crypto conformance checks. |
| GET | `/api/abdm/care-contexts/<code>` | any authenticated | Sync and list derived care contexts. |
| POST | `/api/abdm/patients/<code>/link-abha` | coordinator/admin | Link ABHA after local consent. Body: `{"abha":"name@sbx"}`. |
| POST | `/api/abdm/patients/<code>/care-contexts/link` | coordinator/clinician/admin | Mark care contexts linked. |
| POST | `/api/abdm/hip/on-discover` | ABDM callback auth | Serve care-context discovery. |
| POST | `/api/abdm/hip/on-init` | ABDM callback auth | Record consent artefact. |
| POST | `/api/abdm/hip/on-request` | ABDM callback auth | Validate consent, encrypt, queue pushes. |
| POST | `/api/abdm/hip/on-notify` | ABDM callback auth | Consent granted/revoked/expired/denied. |
| GET | `/api/abdm/outbox` | admin/coordinator | Inspect queued/sent/failed messages. |
| POST | `/api/abdm/outbox/<message_id>/mark-sent` | admin/coordinator | Record delivery result. |

### Callback authentication

`require_abdm_callback` is deliberately stricter than staff RBAC:

- If `KHAI_ABDM_CALLBACK_TOKEN` is set, callbacks must present
  `X-ABDM-Callback-Token`; the token is compared in constant time.
- In development, a staff JWT (admin/coordinator/clinician) is accepted so the flow can
  be exercised from tests and the browser.
- In production, the app refuses ABDM callbacks when the token is missing, and
  `config.py` refuses to start with ABDM enabled but no token.

This is **not** real gateway authentication. Production must verify the gateway JWT
(or mTLS client certificate) and replay/idempotency rules. The shared token is a
stop-gap for private pilots, not a substitute for gateway trust.

---

## 8. Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `KHAI_ABDM_ENABLED` | `1` (dev), `0` (prod) | Master switch. |
| `KHAI_ABDM_ENV` | `sandbox` | Label only; no environment-specific behaviour yet. |
| `KHAI_ABDM_HIP_ID` | empty | Displayed as `UNCONFIGURED` until registered. |
| `KHAI_ABDM_CLIENT_ID` / `KHAI_ABDM_CLIENT_SECRET` | empty | Reserved for gateway onboarding; never returned by status. |
| `KHAI_ABDM_CALLBACK_TOKEN` | empty | Required when ABDM is enabled in production. |
| `KHAI_ABDM_GATEWAY_BASE_URL` | `https://sandbox.abdm.gov.in` | Recorded for the delivery worker. |
| `KHAI_ABDM_FHIR_PROFILE_BASE` | NRCeS base | Profile URL base. |

Existing `KHAI_DATA_KEY` still protects consent payloads, transaction payloads, and ABHA
values at rest. Rotate it only with a re-encryption plan.

---

## 9. Conformance fixtures and CLI

Fixtures live in `conformance/abdm/`:

| File | Kind |
| --- | --- |
| `hip_on_discover_request.json` | discovery request |
| `hip_on_discover_response.json` | discovery response |
| `hip_on_init_request.json` | consent request |
| `hip_on_init_response.json` | consent acknowledgement |
| `hip_on_request.json` | data request with HIU key material |
| `hip_data_push.json` | encrypted data push |
| `fhir_abdm_bundle.json` | consent-scoped FHIR bundle |
| `hip_on_notify.json` | consent notification |

Run them with:

```powershell
python -m khai_hospital.cli abdm-conformance
python -m khai_hospital.cli abdm-outbox --status queued
```

The runner checks required fields, kind-specific invariants, NRCeS profile presence,
and an end-to-end ECDH/HKDF/AES-GCM encrypt→decrypt round-trip. It returns a non-zero
exit code on failure so it can gate CI.

The fixtures use synthetic identifiers, placeholder signatures, placeholder ciphertext,
and a **test-only** X25519 public key/nonce. They are not real consent artefacts and
must not be reused in production.

---

## 10. Operational checklist before a pilot

- [ ] Register the facility/HIP on the ABDM sandbox; obtain HIP ID and gateway credentials.
- [ ] Validate the ECDH key encoding and nonce handling against the live sandbox.
- [ ] Replace the shared callback token with gateway JWT/mTLS verification and replay
      protection.
- [ ] Implement and supervise the outbox delivery worker (retry, backoff, dead-letter,
      idempotency by `transactionId` + `careContextReference`).
- [ ] Confirm DPDP Act 2023 lawful basis, notice, consent receipts, retention, and
      erasure handling with counsel.
- [ ] Complete a clinical-safety review of what is exported and what is intentionally not.
- [ ] Run a CERT-In empanelled VAPT and an ISO 27001 gap assessment.
- [ ] Never claim ABDM certification, government partnership, or clinical validation
      before it is actually granted in writing.

---

## 11. Known gaps

- No HIU (data-consumer) flow, no health-record linking UI, no HPR/HFR lookup.
- Consent signature verification is not implemented; signature status is recorded only.
- No gateway client, retry worker, or dead-letter queue; the outbox is a durable queue
  with manual/CLI delivery only.
- SQLite only; multi-facility tenancy and PostgreSQL are future work.
- FHIR profiles are overlaid as metadata; full NRCeS profile validation (terminology,
  cardinality, invariants) is not yet enforced.
- Care contexts are derived from records this repo can export; external facilities'
  contexts are not ingested.
- No production monitoring/alerting for stuck outbox messages yet.
