# Infrastructure (scaffold)

Local and deployment scaffolding for Khai Tracker.

- `docker-compose.yml` — API + PostgreSQL for local development.
- `deploy/jitsi/` — placeholder for the teleconsult video stack.
- `abdm/` — ABDM sandbox/production config **examples** (real configs are
  git-ignored).

## Local stack

```powershell
cd infra
$env:DB_PASSWORD = "change-me-locally"
docker compose up --build
```

The API listens on <http://127.0.0.1:8000>; PostgreSQL is internal to the
compose network.

## Rules

- Never commit real secrets, keystores or ABDM credentials.
- Production TLS terminates at a reverse proxy, not in the API container.
- Run `scripts/compliance_check.py` before tagging a release.
