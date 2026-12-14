# Khai Tracker API (scaffold)

FastAPI scaffold for the Khai Tracker umbrella monorepo. It exposes a health
check and an in-memory records stub so the server layout, tests and CI can be
wired before real persistence and auth land.

> Scaffold only. Do not put real patient data here until auth, audit logging,
> encryption at rest and a database-backed store are implemented.

## Layout

- `app/main.py` – FastAPI app factory and route registration.
- `app/config.py` – environment settings (`KHAI_TRACKER_*`).
- `app/routes/` – HTTP routes.
- `app/models/` – Pydantic request/response schemas.
- `app/services/` – business logic (empty placeholder).
- `app/db/` – persistence layer (empty placeholder).
- `tests/` – pytest tests.

## Local run

```powershell
cd services/server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000/docs> for the generated API docs.

## Tests

```powershell
python -m pytest
```

## Docker

```powershell
docker build -t khai-tracker-server .
docker run --rm -p 8000:8000 khai-tracker-server
```
