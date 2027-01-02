# Production Deployment & External Sign-Off Checklist

> **Scope note:** "Automated Here" in section A means *operator-run CLI commands provided by this repo* — not automated cloud provisioning or publishing. No deployment is performed by this repository without an owner. The authoritative operational runbook (secrets, TLS, monitoring, backups, go-live smoke test) is the root [`PRODUCTION_CHECKLIST.md`](../PRODUCTION_CHECKLIST.md); use these two documents together.

## A. Server & Container Deployment (Operator-Run CLI)

1. Generate strong secrets and configure `.env`:
   ```powershell
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
   Set `KHAI_ENV=production`, `KHAI_SEED_DEMO=0`, `KHAI_DATA_KEY`, `KHAI_JWT_SECRET` (>= 32 bytes), and `KHAI_PAYMENT_WEBHOOK_SECRET` (>= 32 bytes). `KHAI_ENV=production` fails closed if `KHAI_SEED_DEMO=1` is set or secrets are missing/weak, so demo credentials cannot be seeded live.
   To clear the automated `go-live-status` checks in the real environment, also set (vault-managed, never in git):
   ```dotenv
   KHAI_PUBLIC_BASE_URL=https://<your-public-host>
   KHAI_SECURITY_CONTACT=mailto:security@<your-domain>
   KHAI_ENABLE_HSTS=1
   KHAI_HSTS_REQUIRE_HTTPS_ASSUMED=1
   KHAI_CORS_ALLOWED_ORIGINS=https://<your-public-host>
   KHAI_RATE_LIMIT_STORAGE_URI=redis://<shared-redis-host>:6379/0
   KHAI_METRICS_ACCESS_TOKEN=<32+-byte-scraper-token>
   KHAI_DR_RPO_MINUTES=60
   KHAI_DR_RTO_MINUTES=30
   KHAI_DR_DRILL_REPORT_PATH=/secure/path/dr_drill_report.json
   # Only if ABDM is enabled in production:
   KHAI_ABDM_ENABLED=1
   KHAI_ABDM_CALLBACK_TOKEN=<vault-secret>
   # Only if using live gateway checkout:
   STRIPE_SECRET_KEY=...
   STRIPE_WEBHOOK_SECRET=...
   RAZORPAY_KEY_ID=...
   RAZORPAY_KEY_SECRET=...
   RAZORPAY_WEBHOOK_SECRET=...
   ```
2. Provision the initial production administrator:
   ```powershell
   python -m khai_hospital.cli create-admin --username hosp.admin --password "<12+ char strong password>"
   ```
3. Run via Docker (`Dockerfile` uses non-root user + `waitress-serve` + `/readyz` healthcheck) behind `deploy/nginx-tls.conf.example` with HTTPS/TLS 1.2+. The app sets security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `X-DNS-Prefetch-Control`, `Origin-Agent-Cluster`, strict CSP); configure **HSTS** and TLS at the reverse proxy/load balancer (not set by the app). See [`SECURITY_HARDENING.md`](SECURITY_HARDENING.md) for the in-product control baseline and operator checklist (scrypt hashing, scope-bound staff JWTs, login/account throttling, append-only audit triggers, shared rate-limit store, per-order capability tokens, and production `/metrics` gating via `KHAI_METRICS_ACCESS_TOKEN` or `KHAI_METRICS_ALLOWED_IPS`).
4. Schedule daily WAL-safe encrypted database snapshots:
   ```powershell
   python -m khai_hospital.cli backup-db --output /backups/khai-$(date +%F).db
   ```
5. Connect Mirth Connect / Rhapsody to `POST /api/hl7/ingest` (accepts raw MLLP + UTF-8/GB18030 and returns standard HL7 `ACK`) and Orthanc/PACS to `POST /api/dicomweb/studies`.
6. Point Stripe webhooks (`Stripe-Signature`, `STRIPE_WEBHOOK_SECRET`) and Razorpay webhooks (`X-Razorpay-Signature`, `RAZORPAY_WEBHOOK_SECRET`) to `POST /api/billing/webhooks/payment`; generic relays may use `X-Khai-Signature` (HMAC-SHA256 with `KHAI_PAYMENT_WEBHOOK_SECRET`). See `docs/PAYMENT_GATEWAY_INTEGRATIONS.md`.

## Go-live bundle (operator, PHI-free)
- Run `python -m khai_hospital.cli go-live-status --output go-live-status.json` and review failed checks / control gaps (no PHI, no secrets).
- Run `python -m khai_hospital.cli backup-db --output <secure-backup>` then `python -m khai_hospital.cli drill-restore --source <secure-backup> --target <isolated-restore-db> --report dr_drill_report.json`.
- Run `python -m khai_hospital.cli dr-readiness --report dr_drill_report.json` and confirm the report is stored as staged drill evidence only (not HA/failover/independent assurance).
- Confirm signed Stripe/Razorpay webhooks and live charge/refund/bank-settlement reconciliation; keep admin reconcile read-only.

## B. External Real-World Actions Required From Your Team / Partners

These cannot be automated in source code and must be completed before onboarding real patients:
- **Live Hosting, Domain & Monitored Mailboxes:** Provision VPS/cloud VPC in the customer's legal jurisdiction, configure DNS + TLS certs, and monitor `privacy@` / `security@`.
- **Payment Merchant Accounts:** Configure real Stripe / Razorpay / PayNow merchant keys and bank settlement accounts.
- **Third-Party Penetration Test & Signed DPIA:** Execute an independent security audit and sign the DPIA per hospital deployment.
- **Coordinated vulnerability disclosure / CRA readiness:** set a monitored `KHAI_SECURITY_CONTACT` (and `KHAI_PUBLIC_BASE_URL` so `/.well-known/security.txt` Canonical/Policy are explicit), keep a CRA Article 14 runbook (24h early warning, 72h notification, final report per AEV/severe-incident case) and incident record (`docs/CRA_ARTICLE_14_INCIDENT_RECORD_TEMPLATE.md`), and generate a per-release SBOM (`python -m khai_hospital.cli sbom --output ...`) with SHA-256 recorded in the release record. See `docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md` (baseline only; no CRA/NIS2 conformity claim).
- **Native-Speaker Clinical Translation QA:** Have native-speaking clinicians verify consent and medical strings for all draft locales (`zh-SG`, `ms`, `ta`, `ar`, `fr`, `de`, `ja`, `ko`, `id`, and Android draft locales).
- **Physical Android Device & Play Store Release:** Run hardware QA, sign `khai-tracker-android` with a production upload key, and submit Google Play Health App + Data Safety declarations.
- **Regulatory Assessment & Signed Pilot Contract:** Confirm local SaMD status (NMPA / HSA / TGA / CDSCO / EU MDR / FDA) and execute the MSA/DPA with your first pilot clinic.
