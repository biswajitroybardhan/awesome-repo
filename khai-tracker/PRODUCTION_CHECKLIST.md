# KHAI Tracker — Production checklist (owner-operated)

> **No automated publish is performed by this repo tooling.** An owner/operator must own accounts, signing keys, domains/DNS, TLS, hosting, store listings, legal policies, and compliance decisions. Do **not** commit real secrets, keystores, or signing credentials to git. This document is an operational starter checklist.

## Repo layout (reference)
- `services/server` — tracker API/server (Python; verify framework/entrypoint in repo, e.g. FastAPI/ASGI as implemented).
- `dashboard` — web dashboard (Node/Vite/React-style stack as implemented).
- `android` — Android app (Gradle).
- `infra/`, `packages/`, `scripts/` — supporting assets. Paths above are relative to `khai-tracker/`.

## Verified state (baseline from prior local verification — re-verify before every release)
Use as a handoff summary; **always** re-run on the exact commit/tag you ship:

- **`services/server`**: `pytest` **3 passed** (repeated in prior checks). Treat as minimum smoke for server tests at that time; add/maintain tests as features grow.
- **`dashboard`**: `npm ci && npm run build` succeeded in prior checks (static build output produced).
- **Android (`android/`)**: `assembleDebug` succeeded in prior checks producing an APK (~**9.4 MB**, **18 AARs**) after namespace fixes and pinning **Android build-tools 35.0.0** with local SDK/JDK/Gradle tooling. This was a **debug** build context in that verification — **not** a Play Store release artifact by itself.

**Record for each release:** Git commit SHA, date, who built, server test result, dashboard build result, Android artifact type (debug/release/AAB) and version codes.

## Environments (recommended)
- **Local dev:** developer machines, fake/test data, separate API URLs.
- **Staging:** production-like HTTPS, staging DB, staging API keys, test accounts; used for QA and store pre-launch checks where applicable.
- **Production:** locked secrets, monitored, backed up. Never share production credentials with local dev by default.

## Re-verify commands (run before release)
From repo root `khai-tracker/` (adjust for your shell: `cmd`/PowerShell on Windows, `bash` elsewhere).

### Server (`services/server`)
1. `cd services/server`
2. Create/activate a virtual environment (example):  
   - Windows: `python -m venv .venv` then `.venv\Scripts\activate`  
   - POSIX: `python -m venv .venv` then `source .venv/bin/activate`
3. Install dependencies per project files (e.g. `pip install -r requirements.txt` or as documented). Pin behavior via lock files if present.
4. Run tests: `pytest` (or the documented test command). All tests must pass.  
5. Optional sanity: start the server locally with production-like env vars and hit health/info endpoints if available.

**Environment variables (define explicitly for your deployment):** document every required var in your runbook/deployment repo. Common categories (verify in code): database URL/path, `JWT_SECRET`/session secret, API bind host/port, `CORS_ALLOWED_ORIGINS`, public base URL, any third-party API keys, logging level. Use a secret manager in production; never commit `.env` with real secrets.

### Dashboard (`dashboard`)
1. `cd dashboard`
2. `npm ci` (clean install from lockfile)
3. `npm run build` (verify output directory, commonly `dist/`)
4. Preview locally if desired: `npm run preview` (or documented command) against staging API.
5. Confirm no secrets are baked into the bundle (search build output for accidental keys if you have strict requirements).

**Config:** set API base URL via build-time env (e.g. `VITE_*` variables) or runtime config as designed. Ensure production builds point to production HTTPS API only.

### Android (`android`)
1. `cd android`
2. Install/configure Android SDK, Platform Tools, and the **exact build-tools version** the project expects (prior notes: **35.0.0**). Set `ANDROID_SDK_ROOT` / `ANDROID_HOME` consistently. Use a matching JDK version per `gradle`/AGP requirements.
3. Debug sanity (optional but recommended before release work):  
   - Windows: `gradlew.bat assembleDebug`  
   - POSIX: `./gradlew assembleDebug`
4. **Release** builds: owner-operated only (see below). Do not publish debug-signed APKs to stores.
5. Clean builds for release candidates when troubleshooting: `gradlew.bat clean` then release task (document in your internal notes).

## Android — release signing & distribution (owner must do)
### Keystore & secrets
- Generate a **release keystore** offline on a trusted machine; use strong passwords and a descriptive alias.
- **Back up** the keystore and passwords in at least two secure locations (e.g. password manager + encrypted offline vault). **Loss is often irreversible** for Play Store update paths.
- **Never** commit keystore files (`.jks`/`.keystore`), passwords, or alias names to git. Add patterns to `.gitignore` if missing.
- Limit access to signing material (least privilege). Rotate only with a documented migration plan (Play App Signing can help if enrolled).

### Versioning
- Increment `versionCode` for **every** release uploaded to Play (monotonically increasing).  
- Set meaningful `versionName` (e.g. `1.2.0`) aligned with your release notes.
- Track a changelog mapping versionCode → changes and → git tag.

### Signing configuration
- Prefer supplying signing config via **environment variables** or a **gitignored** local file read by Gradle (and injected in CI via secret variables). Do not hardcode passwords in `build.gradle*` committed to the repo.
- Typical release outputs:
  - **Android App Bundle (AAB):** preferred for Google Play (`bundleRelease` / `bundle<Variant>Release` depending on setup).
  - **Release APK:** for controlled distribution channels only (`assembleRelease`) after proper signing.

### Build, verify, harden
- Run a **clean** release build on a known-good machine/CI image.
- Verify signing: `apksigner verify --print-certs app-release.apk` (or inspect AAB tooling output) and confirm expected certificate SHA-256.
- Test the **release** artifact (not debug): install on physical devices/emulators covering min/target SDKs you support. Validate network calls to production/staging APIs, permissions prompts, deep links, background behavior.
- **R8/ProGuard/obfuscation:** if enabled, keep rules updated; test crash reporting (if any) with mapping files stored securely for symbolication.
- **Permissions & data safety:** audit manifest permissions; ensure Play Data Safety answers match actual collection (analytics, crash reports, location, trackers if any).

### Distribution paths
- **Google Play (recommended):**
  1. Create/configure the app in Google Play Console (or use existing). Complete **store listing**, **content rating**, **Data Safety**, **target audience**, **privacy policy URL**, and any required declarations.
  2. Upload AAB to **Internal testing** first; add testers, validate install/update flows and server connectivity.
  3. Promote through **Closed/Open testing** as needed, then **Production** with staged rollout (e.g. 5% → 20% → 50% → 100%) while monitoring crashes/ANRs.
  4. Respond to policy warnings promptly; keep signing key strategy consistent (Play App Signing recommended).
- **Direct APK download (sideload):**
  - Host only on **HTTPS** under your control. Publish **SHA-256 checksums** and release notes. State minimum Android version and known issues.
  - Users may need to allow installs from unknown sources depending on device/Android version—document clearly. This channel does **not** replace Play review and increases support/security burden. Consider limiting to trusted B2B distribution.
- **Do not** distribute modified/re-signed builds outside your controlled process.

### Play Store operational notes
- Plan for **target API level** updates when Google requires them (calendar reminders).
- Keep a reproducible build process (document JDK/Gradle/AGP/SDK versions).
- For each release, archive: AAB/APK, mapping files (if any), build logs, and the Git tag/commit SHA.

## Server (`services/server`) — production hosting (owner must do)
- **Secrets & config:** inject via environment or secret manager (DB credentials, signing secrets, API keys). No defaults that are insecure in prod. Separate secrets per environment.
- **Database:** use a persistent, backed-up database (managed service or self-hosted with volumes). Enable automated backups and test restores. Use migrations carefully with rollback notes.
- **Runtime:** run under a production ASGI/WSGI server as appropriate (e.g. Uvicorn/Gunicorn workers for ASGI apps) behind a supervisor (systemd, Windows Service, containers) with automatic restart.
- **Networking:** bind to localhost/private network behind **Nginx/Caddy/IIS/reverse proxy** with **TLS (HTTPS)**. Redirect HTTP→HTTPS. Set timeouts and max body sizes appropriately.
- **CORS:** set `CORS_ALLOWED_ORIGINS` to exact dashboard/app origins (no wildcard `*` with credentials in production unless you fully understand implications).
- **AuthN/AuthZ:** enforce token/session validation as implemented; rotate signing secrets on compromise.
- **Observability:** structured logs, health/readiness endpoints if available, metrics (optional Prometheus), uptime alerts. Never log secrets or excessive PII.
- **Scaling:** if multiple instances, ensure shared session/state requirements are met (stateless preferred). Verify file uploads/temp storage strategy.
- **Deploy:** deploy from a tagged commit; run `pytest` before deploy; use rolling or blue/green if downtime is sensitive.

## Dashboard (`dashboard`) — production hosting (owner must do)
- **Build:** `npm ci && npm run build` in CI or on a build host; deploy immutable build artifacts (`dist/` or framework output).
- **Hosting:** static hosting, CDN, or reverse proxy serving static files. Enable compression (gzip/Brotli) and long cache TTLs for hashed assets; short/no cache for `index.html` as appropriate.
- **API URL:** production build must point to production API over HTTPS. Avoid leaking staging URLs.
- **Security headers:** configure at proxy/CDN (CSP, `X-Content-Type-Options`, `Referrer-Policy`, frame-ancestors) consistent with the app. Test login and API calls after header changes.
- **SPA routing:** if single-page app, configure fallback to `index.html` for client routes.

## Security & privacy reminders
- **Least privilege:** separate credentials for CI, deploy, and runtime.
- **Dependency hygiene:** run `npm audit` / Dependabot/Snyk reviews periodically; update Python deps with care and test.
- **Data:** classify data handled (location, identifiers, health-adjacent if any). Publish and honor a Privacy Policy; implement retention/deletion practices you promise.
- **Incident response:** document how to rotate all secrets, revoke API keys, and take services offline if needed.
- **Mobile-specific:** secure local storage, certificate pinning only if you operate the full chain and can rotate—otherwise prefer standard TLS + monitoring.

## Go-live smoke checklist (minimum)
- [ ] Server: health endpoint OK over HTTPS; auth/login flow works; CORS allows only intended origins.
- [ ] Dashboard: loads over HTTPS, correct API base, no console errors on critical paths.
- [ ] Android (release/AAB tested): install succeeds, login/connects to production API, completes one end-to-end critical journey (sync/create/update as applicable), handles offline/poor network gracefully if designed.
- [ ] Backups: server DB backup completed and one restore verified recently.
- [ ] Monitoring: alerts configured for downtime and elevated 5xx/error rates.
- [ ] Legal: Privacy Policy and Terms accessible in-app/store listing as required.

## Out of scope for this repository
- App store accounts, identity verification, signing key escrow services you choose, domain purchase, DNS, TLS certificates, cloud/VPS provisioning, and legal policy drafting are **owner responsibilities**. Docker/Kubernetes manifests are not assumed here unless present in `infra/`—adapt this checklist to your actual deployment.