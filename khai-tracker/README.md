# Khai Tracker (umbrella monorepo)

Single umbrella workspace for the Khai Tracker product family.

```text
khai-tracker/
  apps/
    android/        # multi-module Android app scaffold
    dashboard/      # Vite + React clinic dashboard scaffold
    product-page/   # public product/demo page
  services/
    server/         # FastAPI backend scaffold
  packages/
    fhir-profiles/  # FHIR R4 profiles and examples
    dish-db/        # Indian food database + nutrition classifier
    compliance/     # privacy, regulatory and governance docs
  infra/            # docker compose, ABDM and Jitsi deploy stubs
  scripts/          # SBOM, compliance and sandbox helpers
  .github/          # CI workflows, CODEOWNERS, issue/PR templates
```

> This is a scaffold. Most modules are placeholders and no clinical logic is
> implemented. Do not use with real patient data until auth, audit logging,
> encryption, retention and clinical safety review are in place.

## What works today

- **Server:** FastAPI app with `/health` and an in-memory `/v1/records` stub,
  plus pytest coverage.
- **Dashboard:** Vite/React/TypeScript page that calls the API health endpoint.
- **Android:** Gradle multi-module skeleton with a minimal Compose screen.
- **Tooling:** stub scripts and CI workflows wired to the scaffold.

## Quick start

### Server

```powershell
cd services/server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m pytest
uvicorn app.main:app --reload
```

### Dashboard

```powershell
cd apps/dashboard
npm ci
Copy-Item .env.example .env
npm run dev
```

### Android

Requires JDK 17 and Gradle (a wrapper is not checked in yet):

```powershell
cd apps/android
gradle wrapper --gradle-version 8.11.1
.\gradlew.bat :app:assembleDebug
```

### Local stack

```powershell
cd infra
docker compose up --build
```

## Governance and safety

- SaMD boundary decisions: `packages/compliance/35-feature-governance.md`.
- Intended use: `packages/compliance/34-intended-use-classification.md`.
- Do not claim ABDM certification, government partnership or clinical accuracy
  without documented verification.
- Never commit keystores, ABDM credentials, `.env` files or patient data.

## Parent repository integration

This folder is its own git repository. The umbrella folder above it ignores
`khai-tracker/`, so the two histories stay independent.

To convert it to a git submodule later:

1. Create a remote for this repository and push `main`.
2. Remove the `khai-tracker/` entry from the parent `.gitignore`.
3. From the parent repository:

   ```powershell
   git submodule add <remote-url> khai-tracker
   ```

Until then, commit and push inside `khai-tracker/` separately.
