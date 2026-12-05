# Khai Tracker — repo layout

Two clients, one study backend.

- `khai-hospital-os/` — **KHAI Hospital OS** (global smart-hospital automation &
  interoperability middleware): brownfield HL7 v2 (`ADT`/`ORU`/`ORM`) bridge, greenfield
  FHIR R4 (`$everything` + Bundle ingest), `khai-sync-v2` mobile sync compatibility,
  multi-agent clinical triage, 5-checkpoint closed-loop medication reconciliation,
  radiology/pathology & MDT case packs, internet-hospital follow-up, 6 regional compliance
  profiles (`CN`, `SG`, `AU`, `IN`, `EU`, `US`), 12 UI languages, 1-page Clinician Brief
  PDF, RBAC, encryption at rest, and SHA-256 hash-chained audit verification. See
  [`khai-hospital-os/README.md`](khai-hospital-os/README.md) and
  [`GLOBAL_HOSPITAL_AUTOMATION_BLUEPRINT.md`](khai-hospital-os/docs/GLOBAL_HOSPITAL_AUTOMATION_BLUEPRINT.md).
- `khai-tracker-android/` — **native Android app** (Kotlin, no AndroidX or third-party
  libraries). The shipping client: encrypted offline-first record, EN/हिन्दी, CSV / PDF /
  JSON / FHIR R4 export, optional sync, signed APK + AAB. See its
  [`README.md`](khai-tracker-android/README.md) and the
  [digital-transformation blueprint](khai-tracker-android/docs/DIGITAL_TRANSFORMATION.md).
- `khai-app/` — the PWA (offline-first, bilingual EN/हिन्दी). No build step. Kept as the
  zero-install option for desktop and for phones that cannot install the APK.
- `khai-backend/` — Flask + SQLite server: serves the PWA, `/api/sync`,
  `/admin` coordinator board, `/clinician/<code>` review pages, CSV exports,
  `/privacy`.
- `khai-store/` — Google Play / Apple App Store publishing kit for the web client (icons,
  listing copy, privacy policy). Privacy policy is served live at `/<url>/privacy`.

Run/deploy: see `khai-backend/README.md`.
Android build and release: see `khai-tracker-android/README.md` and
`khai-tracker-android/PLAY_STORE.md`.
Store: see `khai-store/README.md`.

> Strategy, applications, incorporation and relocation documents are kept
> outside this public repository by design.
