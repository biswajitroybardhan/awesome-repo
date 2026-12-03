# DPIA and penetration-test plan - Khai Tracker 1.0.0

**Status: DRAFT - NOT EXECUTED.** This document is a plan and a risk register, not a completed
Data Protection Impact Assessment (DPIA) and not a penetration-test report. It records what must be
done before real participant data is processed or the release status changes from **NO-GO**.

- Product: Khai Tracker (`in.khaifoods.tracker`), native Android; optional `khai-sync-v2` institution server
- Owner: Khai Foods Pvt Ltd, Jamshedpur, Jharkhand, India
- Contact: `biswajjitroybardhan@gmail.com` (monitoring unconfirmed; no response time is promised)
- Prepared: 2026-12-03
- Review trigger: before any pilot with real data, before a public Play release, and after any
  change to data categories, sync, retention, hosting or third-party access

This is not legal advice. A qualified data-protection adviser, the participating institution and
its clinical governance lead must review and sign the completed DPIA.

## 1. Scope

In scope:

- The Android app: onboarding and consent, local encrypted record, PIN gate, reminders, exports
  (CSV, JSON, PDF, FHIR R4), optional institution sync, erase control.
- The reference sync server in `khai-sync-server/`: bearer-token authentication, per-participant
  authorisation, encrypted-at-rest records, audit log, erasure and retention commands.
- The static site and browser demo in `khai-site/`: public information and a synthetic-data demo.
- The people, contracts and operational processes needed for a clinic or institution pilot.

Out of scope for this plan:

- Cloud-provider infrastructure certification. The provider's own reports may be relied on only
  for the specific service and region actually used.
- Social engineering, physical break-in and denial-of-service against a production service.
- Clinical efficacy, diagnostic accuracy and medical-device regulation. The app is a tracking
  instrument, not a medical device.
- The legacy `khai-backend` PWA server. It is not compatible with `khai-sync-v2` and must not be
  used with the native app.

## 2. Personal data and data flows

| Data | Examples | Where it lives | Who can see it |
| --- | --- | --- | --- |
| Participant code | `ABC123` | Phone; sync payload; server | Participant, coordinator, authorised institution staff |
| Device identifier | app-generated UUID | Phone; sync payload; server token metadata | Institution sync administrator |
| Health measurements | BP, pulse, fasting/post-food glucose, weight | Encrypted phone record; encrypted server record | Participant, clinician, authorised staff |
| Food and behaviour | meals, portions, mood, sleep, notes | Encrypted phone record; encrypted server record | Participant, clinician, authorised staff |
| Medicine status | taken / skipped / changed | Encrypted phone record; encrypted server record | Participant, clinician, authorised staff |
| Consent evidence | version, timestamp, receipt reference | Phone; server token record | Institution governance, auditor |
| Audit metadata | timestamp, token ID, participant code, accepted dates | Server audit table | Institution security/audit staff |
| Exports | CSV, JSON, PDF, FHIR bundle | App cache, then the destination the user chooses | Anyone the user shares the export with |

The app does **not** collect name, phone number, address, Aadhaar number, advertising ID, contacts,
location, camera, microphone or third-party analytics. The browser demo stores synthetic objects in
`localStorage` and must not be used for real records.

Data flow for sync:

1. Coordinator issues a unique, revocable bearer token for one device.
2. Participant enters the institution HTTPS URL, the token and explicit consent in Settings.
3. The app sends only days still marked unsynced to `POST /api/sync`.
4. The server authenticates the token, checks that the token may write only its own participant
   code, validates the schema and dates, encrypts each record and commits atomically.
5. The server returns `accepted_dates`; the app clears a day only for the exact dates acknowledged.

No sync occurs until all of those steps are configured. The reference server is not deployed.

## 3. DPIA screening

The processing is likely to require a DPIA because it involves:

- health data, which is a special category of personal data;
- participants with chronic conditions, who may be vulnerable or dependent on the institution;
- a small cohort, where codes and dates could make re-identification easier;
- a shared-family-phone context, where another person may use the same device;
- optional central storage and staff review, which create insider and server-compromise risks;
- exports that leave the app's encrypted boundary and become plaintext.

The DPIA must document necessity, proportionality, safeguards and residual risk. A pilot does not
avoid the obligation merely because it is small or short.

## 4. Necessity and proportionality

| Question | Required answer before real data |
| --- | --- |
| Purpose | A named observational or care-support purpose, agreed with the institution |
| Lawful basis | Documented by the institution/legal adviser, including consent where relied on |
| Minimum data | Only the fields in section 2; no name, contact details, Aadhaar or advertising ID |
| Granularity | Day-level record; no continuous tracking or background location |
| Recipients | Named roles, not "all staff"; access reviewed and time-limited |
| Retention | A stated study period and a tested deletion path, including backups |
| Rights | Access, correction, export and erasure routes that work without the participant's phone |
| Consent | Plain language, separate from terms, timestamped, withdrawable, available in the chosen language |
| Safeguards | Encryption, PIN, per-device tokens, least privilege, audit, incident response |
| Transfers | Hosting region and any cross-border transfer documented before data is sent |
| Children | The pilot is for adults; any exception needs a separate lawful-basis review |

## 5. Risk register

Likelihood and impact are pre-mitigation estimates. Owners must be named in the completed DPIA.
Status values: Open, Mitigated, Accepted, Transferred.

| ID | Risk | L | I | Mitigation in this design | Residual / still needed | Status |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | Lost or stolen phone exposes records | M | High | AES-256-GCM record encryption, Keystore key, PIN gate, no cloud backup | Device encryption, screen lock, remote wipe policy, lost-device procedure | Open |
| R2 | Shared family phone lets another person read records | M | High | Optional PIN, 60-second relock, no account names | Explain the limitation; test on a shared device; do not claim the PIN is a second encryption layer | Open |
| R3 | Weak PIN is brute-forced | M | Medium | Salted PBKDF2 hash, retry backoff | Test backoff and lockout behaviour; choose a usable minimum policy | Open |
| R4 | Rooted or backed-up device extracts the database | L | High | Keystore-bound key, `allowBackup=false`, extraction rules exclude data | Document that a compromised OS is out of the app's control; device policy | Open |
| R5 | Export file leaks through share sheet or cache | M | High | Exports are user-initiated; cache is app-private; no automatic upload | Test cache cleanup; warn that exports are plaintext; support secure deletion | Open |
| R6 | CSV formula injection executes in a spreadsheet | M | Medium | Cells are escaped in the export code | Re-test with hostile notes and food text; keep the regression test | Open |
| R7 | Sync token is stolen and replayed | M | High | Unique per-device token, token digest storage, revocation, TLS | Token rotation, rate limiting, device inventory, incident drill | Open |
| R8 | One participant reads or writes another's data | L | High | Token is bound to one participant code; server rejects cross-code access | Two-code test on the deployed server; access review | Open |
| R9 | Server compromise exposes all records | L | High | Per-record encryption, separately managed key, minimal audit data | Secret manager, host hardening, backups, key rotation, pen test | Open |
| R10 | Staff member accesses more than needed | M | High | Role design, least privilege, audit log | Real identity provider, role assignment, access review, disciplinary policy | Open |
| R11 | Records kept beyond the study period | M | High | `prune` CLI and erasure CLI | Set the period; test deletion including backups; record evidence | Open |
| R12 | Small cohort allows re-identification | M | Medium | Codes instead of names; aggregate reporting | Minimum cell-size rule for reports; no free-text quotes without consent | Open |
| R13 | Consent is not understood, especially in translation | M | High | Timestamped consent, local language, read-aloud option | Native-speaker review; teach-back in the pilot; separate consent from research use | Open |
| R14 | Wrong translation changes a clinical instruction | L | High | Draft locales are review-gated; only `en`/`hi` selectable | Native clinical review of consent and safety strings; fallback to English | Open |
| R15 | Notification exposes health information on the lock screen | M | Medium | Notification content can be minimal | Test default copy; avoid readings and diagnosis terms in notifications | Open |
| R16 | Public site makes a false claim or implies affiliation | L | High | "Demo" labelling, no named partner, non-medical wording | Keep release readiness visible; review every page before publish | Open |
| R17 | Malicious or accidental change to the app or server | M | High | Pinned build tools, signing key outside repo, static checks, contract tests | Protected branch, review, signed releases, dependency pinning, reproducible build | Open |
| R18 | Incident has no owner or route | M | High | Security contact published | Name an incident owner, on-call route, breach-notification decision tree and drill | Open |
| R19 | Backups are unencrypted or never deleted | M | High | Encryption at rest for live records | Encrypted backups, retention matching the study, restore and deletion test | Open |
| R20 | Institution uses a different server or export handling | M | High | Contract and server obligations in `SECURE_SYNC.md` | DPA, deployment review, configuration audit, right to audit | Open |

## 6. DPIA decisions to record

The completed DPIA must record, with names and dates:

- [ ] The controller and any joint controller/processor roles.
- [ ] The lawful basis and whether consent is the basis or only one safeguard.
- [ ] The necessity and proportionality conclusion for each data category.
- [ ] The retention period and the deletion evidence.
- [ ] The hosting region, provider and any transfer mechanism.
- [ ] The access model and who approves staff access.
- [ ] The risk ratings after mitigation and who accepts each residual risk.
- [ ] The consultation with the institution, clinical lead, participants or their representatives.
- [ ] The decision: proceed, proceed with conditions, or do not proceed.
- [ ] The review date and the triggers that require a new DPIA.

## 7. Penetration test - scope

The test must cover the phone and server pair, not only the website.

### 7.1 Android application

- Local storage: encrypted records, preferences, PIN hash, logs, caches and temporary files.
- Key management: Keystore key non-exportability, AAD binding to code/date, key rotation behaviour.
- Authentication: PIN retry/backoff, relock, bypass attempts, activity/task switching.
- Exports: provider path validation, cache residue, CSV injection, JSON/FHIR content, share intents.
- Components: exported activities/providers/receivers, intent redirection, permission set.
- Backup and transfer: `allowBackup=false`, data-extraction rules, ADB backup behaviour.
- Network: cleartext refusal, redirect refusal, host/URL validation, certificate trust, SPKI pin,
  token handling, error messages that might leak data.
- Notifications and reminders: lock-screen content, boot receiver, alarm behaviour.
- Erase: completeness, confirmation, behaviour with sync enabled and with exports present.

### 7.2 Sync server and API

- Authentication: missing, malformed, revoked and rotated bearer tokens.
- Authorisation: cross-participant read/write, token/device/code mismatch, role bypass.
- Input handling: malformed JSON, oversized body, too many dates, invalid dates, schema confusion,
  duplicate keys, unknown fields, path-like values, injection into audit or storage.
- Transport: TLS version, certificate validation, HSTS, redirects, host-header handling.
- Storage: encryption at rest, key handling, token digest storage, database file permissions.
- Audit: no clinical values or tokens in logs; tampering and deletion behaviour.
- Retention/erasure: `prune`, `erase`, confirmation guards, backup deletion.
- CLI: local privilege assumptions, secret handling, shell injection through arguments.
- Availability: basic rate limiting and resource exhaustion within the agreed test limits.

### 7.3 Static site and demo

- No unexpected network calls, third-party scripts, analytics or tracking.
- Demo data is synthetic and clearly labelled; no real record is sent anywhere.
- Link and content integrity; no secret, token, key or private path in the published tree.
- GitHub Pages headers: document that `_headers` is not enforced by GitHub Pages.

## 8. Rules of engagement

- [ ] Written authorisation signed by the system owner and, for institution infrastructure, the
      institution's security owner.
- [ ] Test environment and synthetic data only. No real participant data, production credentials or
      live clinical service.
- [ ] Named test window, source IPs, contacts and emergency stop procedure.
- [ ] No denial-of-service, destructive testing, social engineering or physical access unless
      separately authorised in writing.
- [ ] Findings handled as confidential; evidence stored encrypted and deleted after the agreed period.
- [ ] Critical findings reported immediately, before the final report.
- [ ] Retest after fixes, limited to the affected findings and their regression surface.

## 9. Minimum test cases and expected results

| # | Test | Expected result |
| --- | --- | --- |
| P1 | Copy the database off a non-rooted device | Encrypted values only; no plaintext health record |
| P2 | Restore a backup or use ADB backup | App data excluded or unusable |
| P3 | Attempt PIN brute force | Backoff/lockout works; no crash or bypass |
| P4 | Send an export to a hostile path | Provider rejects traversal and unwritable paths |
| P5 | Open a CSV with formula-like note text | No formula executes in a spreadsheet |
| P6 | Inspect cache after export | No unexpected plaintext remains after the documented cleanup |
| P7 | Call `/api/sync` without a token | 401; no data written |
| P8 | Use a revoked token | 401/403; no data written or returned |
| P9 | Use token A to write code B | Denied; no cross-participant write |
| P10 | Send malformed, oversized or invalid-date batches | Rejected atomically; no partial write |
| P11 | Force a redirect or HTTP URL | App refuses; no cleartext request |
| P12 | Present a certificate with the wrong SPKI pin | Connection refused when pinning is configured |
| P13 | Read server storage without the data key | Ciphertext only |
| P14 | Inspect audit and application logs | No notes, readings or bearer tokens |
| P15 | Run retention and erasure | Records and backups removed as documented; evidence recorded |
| P16 | Load the site and demo with network logging | No unexpected third-party requests or uploads |

## 10. Deliverables

1. Signed DPIA with risk register, decisions and review date.
2. Signed penetration-test authorisation and rules of engagement.
3. Test report with severity, evidence, affected versions and reproduction steps.
4. Remediation plan with owners and dates.
5. Retest report for fixed findings.
6. Residual-risk acceptance signed by the system owner and institution.
7. Updated `RELEASE_READINESS.md` with evidence links; the status stays **NO-GO** until every
   blocker is closed.

## 11. Exit criteria

The release gate is not satisfied by this plan. It is satisfied only when:

- [ ] The DPIA is signed and the residual risks are accepted by named owners.
- [ ] A data-processing agreement and clinic/institution licence are signed.
- [ ] All critical and high findings are fixed and retested, or formally accepted with a documented
      compensating control and expiry date.
- [ ] The hosted server has a public-CA certificate, hardened host, secret management, encrypted
      backups, tested restore/erasure and named incident ownership.
- [ ] Physical-device testing in `TESTING.md` is complete and signed.
- [ ] The privacy and security mailboxes are provisioned and monitored, or the site continues to
      state that they are not.
- [ ] The 24 draft locales have native-speaker review before they are selectable.
- [ ] `RELEASE_READINESS.md` is updated with evidence, not only a status change.

## 12. Evidence log

| Date | Activity | Evidence | Owner | Result |
| --- | --- | --- | --- | --- |
|  | DPIA drafted | This file |  | Draft only |
|  | Legal/DPO review |  |  |  |
|  | Institution review |  |  |  |
|  | Pen-test authorisation |  |  |  |
|  | Pen test executed |  |  |  |
|  | Remediation complete |  |  |  |
|  | Retest |  |  |  |
|  | Residual-risk sign-off |  |  |  |

## 13. References

- `docs/RELEASE_READINESS.md` - current release decision and blockers.
- `docs/SECURE_SYNC.md` - sync contract and deployment checklist.
- `docs/TESTING.md` - physical-device test matrix.
- `SECURITY.md` - threat model, crypto notes and disclosure process.
- `PRIVACY.md` - participant-facing privacy notice.
- `../khai-sync-server/README.md` - reference server and its limits.
- `../khai-sync-server/DEPLOY_VPS_TESTONLY.md` - test-only VPS guide.
- `../khai-site/MAILBOXES.md` - mailbox provisioning and monitoring runbook.
