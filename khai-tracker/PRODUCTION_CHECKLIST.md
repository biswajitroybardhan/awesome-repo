# KHAI Tracker — Production checklist (owner-operated)

> **No automated publish is performed by this repo tooling.** An owner/operator must own accounts, signing keys, domains/DNS, TLS, hosting, store listings, and legal compliance. Do **not** commit real secrets or keystores to git.

## Repo layout (reference)
- `services/server` — tracker API/server (Python/FastAPI-style app per repo files; verify locally).
- `dashboard` — web dashboard (Vite/React per repo files).
- `android` — Android app (Gradle).
- `infra/`, `packages/`, `scripts/` — supporting assets.

## Verified state (from prior local verification — summarize for handoff)
Use this as a baseline; re-verify on your release machine/CI before publishing:

- **`services/server`**: `pytest` **3 passed** (repeated in prior checks).
- **`dashboard`**: `npm ci && npm run build` succeeded in prior checks.
- **Android (`android/`)**: `assembleDebug` succeeded in prior checks producing an APK (~**9.4 MB**, **18 AARs**) after namespace fixes and pinning **Android build-tools 35.0.0** with local SDK/JDK/Gradle tooling. This was a **debug** build context in that verification — **not** a Play Store release artifact by itself.

> Always re-run the commands below on the exact commit/tag you intend to ship.

## Re-verify commands (run before release)
From repo root `khai-tracker/` (adjust paths if your shell differs):

- **Server**
  - `cd services/server`
  - create/select venv, install deps (per project docs/requirements)
  - `pytest` (expect all tests passing)
- **Dashboard**
  - `cd dashboard`
  - `npm ci`
  - `npm run build` (verify `dist/` output)
- **Android**
  - `cd android`
  - ensure Android SDK/NDK/JDK match project needs; set `ANDROID_SDK_ROOT`/`ANDROID_HOME` as appropriate
  - Debug sanity: `./gradlew assembleDebug` (or `gradlew.bat` on Windows)
  - **Release** build is owner-operated (see below): use a **private release keystore**, correct `versionCode`/`versionName`, and signing config not committed publicly.

## Android — release signing & distribution (owner must do)
1. **Keystore (do not lose it)**
   - Generate a release keystore offline/securely; back it up in a secure vault. Loss can prevent app updates on Play.
   - Never commit keystore files, passwords, or key aliases to git.
2. **Versioning**
   - Bump `versionCode` (monotonic integer) and `versionName` for every Play Store release (and track mapping for direct APK distribution).
3. **Signing configuration**
   - Configure Gradle signing via environment variables or a local, gitignored properties file referenced by CI/your machine only.
   - Build a **release** artifact: typically `assembleRelease` and/or an **Android App Bundle** (`bundleRelease`) for Play Console.
4. **Hardening (as applicable)**
   - Review R8/ProGuard rules if enabled; test release build thoroughly (crash-free flows, API base URLs, permissions).
5. **Distribution paths**
   - **Google Play (recommended for most users):** create app in Play Console, complete policy/data safety forms, upload AAB, run internal testing → closed/open testing → production as appropriate. Follow Play policies carefully.
   - **Direct APK download (sideload):** host APK on your controlled HTTPS site; clearly document minimum Android version, checksums (SHA-256), and update process. Users must allow installs from unknown sources depending on device/Android version — set expectations. This is **not** equivalent to Play Store review/distribution.
6. **Pre-release QA**
   - Test on target devices/OS versions: login/sync flows, notifications if any, offline behavior if any, background/location permissions if used (disclose properly).

## Server (`services/server`) — production hosting (owner must do)
- **Environment:** set all required env vars (database URL/path, secrets, JWT/session secrets if any, CORS allowed origins, public base URLs). Use a secret manager; do not put secrets in repo.
- **Database:** use a persistent database (not ephemeral container filesystem unless backed by a volume) with backups and restore drills.
- **Run method:** run behind a process supervisor (systemd, Windows service, or container orchestrator) using a production ASGI/WSGI server as appropriate for the framework.
- **Networking:** bind to localhost/private interface behind a reverse proxy (Nginx/Caddy/IIS) with **HTTPS (TLS)**. Redirect HTTP→HTTPS.
- **CORS:** restrict to your real dashboard/app origins.
- **Observability:** central logs, health checks, uptime monitoring, alerting.
- **Updates:** deploy from a tagged commit; run `pytest` in CI or before deploy.

## Dashboard (`dashboard`) — production hosting (owner must do)
- **Build:** `npm ci && npm run build`; deploy the static output (`dist/` or as configured) to your host (static hosting, CDN, or served by reverse proxy).
- **Config:** set API base URL(s) via build-time env or runtime config as designed by the app; ensure no secrets are embedded in the frontend bundle.
- **HTTPS:** serve only over HTTPS; set secure headers at the proxy if desired (CSP/HSTS) consistent with the app’s needs.
- **Cache:** configure caching for static assets (hashed filenames) appropriately.

## Security & privacy reminders
- Do not log secrets or unnecessary personal data.
- If the app handles health/location/sensitive data, ensure your privacy policy, data retention, and regional laws (e.g. consent, storage location) are addressed by **you** (owner). This checklist does not grant compliance.
- Rotate secrets on compromise; restrict admin access.

## Go-live smoke checklist (minimum)
- Server health endpoint (if present) OK over HTTPS.
- Dashboard loads over HTTPS and can reach server with correct CORS/auth.
- Android release build installs, signs in/connects to production server URL, and completes one critical user journey.
- Backups verified (at least once) for server database.

## Out of scope for this repository
- App store accounts, signing identity custody, domain purchase, DNS, TLS certificates, cloud/VPS provisioning, and legal policy drafting are owner responsibilities.