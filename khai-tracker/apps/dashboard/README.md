# Khai Tracker dashboard (scaffold)

Vite + React + TypeScript scaffold for the clinic dashboard.

> Placeholder UI only. Do not connect real patient data until authentication,
> role-based access and audit logging are implemented on the API.

## Local run

```powershell
cd apps/dashboard
npm ci
Copy-Item .env.example .env
npm run dev
```

Open <http://127.0.0.1:5173>. The dashboard calls `GET /health` on the API and
shows whether it is reachable.

## Build

```powershell
npm run build
```

## Next steps

- Add routing and a real layout.
- Wire the records endpoints behind auth.
- Add tests (Vitest + Testing Library) before growing the UI.
