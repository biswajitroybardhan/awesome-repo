# Android app (scaffold)

Multi-module Android scaffold for Khai Tracker.

```text
apps/android/
  app/                 # Compose entry point
  core/                # model, network, database, crypto, fhir
  features/            # onboarding, vitals, medicines, food, charts,
                       # lab-import, abdm, wearable, teleconsult,
                       # subscription, export, caregiver, settings
  build-logic/         # Gradle convention plugins (placeholder)
  gradle/              # version catalog
```

## Status

Module build files, manifest and a minimal Compose screen are wired. Feature
modules are empty placeholders. No business logic has been implemented yet.

## Build

Gradle and a JDK 17 toolchain are required. A wrapper is not checked in yet;
generate one from a machine with Gradle installed:

```powershell
cd apps/android
gradle wrapper --gradle-version 8.11.1
.\gradlew.bat :app:assembleDebug
```

## Security notes

- No keystore or signing material is committed (`keystore/` is ignored).
- Do not add API keys or ABDM credentials to the app; keep them server-side.
- Clinical features must go through the governance checklist in
  `packages/compliance/35-feature-governance.md`.
