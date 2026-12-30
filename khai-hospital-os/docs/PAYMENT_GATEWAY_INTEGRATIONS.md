# Payment Gateway Integrations (Backend API Only)

**Status:** backend integration implemented with mocked network tests; **no live merchant keys, gateway registrations, or bank settlement in this repository.** This is a non-clinical billing/order API surface — no AI lookalike portal, no browser-side payment SDK, no external browser fetches, and no clinical action is triggered by payment events.

## Scope and boundaries

| Provider | Checkout creation | Native webhook verification | Reconciliation (read-only) |
| --- | --- | --- | --- |
| **Stripe** (`stripe_card`, `paynow_sg`, `alipay_wechat`) | `POST https://api.stripe.com/v1/checkout/sessions` with `Idempotency-Key: khai-invoice-<invoice_uid>` | `Stripe-Signature` (`t=<unix>,v1=<hmac>`), HMAC-SHA256 over `t + "." + raw_body`, 300 s replay tolerance | `GET https://api.stripe.com/v1/checkout/sessions/<session_id>` |
| **Razorpay** (`razorpay_upi`) | `POST https://api.razorpay.com/v1/payment_links` with unique `reference_id = invoice_uid` | `X-Razorpay-Signature`, HMAC-SHA256 over `raw_body`; dedupe via `X-Razorpay-Event-Id` or raw-body digest | `GET https://api.razorpay.com/v1/payment_links/<session_id>` |
| **Generic signed relay / sandbox** | No live gateway call without merchant keys | `X-Khai-Signature` (HMAC-SHA256 with `KHAI_PAYMENT_WEBHOOK_SECRET`) | Local status only (`remote_status: local_only`) |

- Without live merchant keys, `provider_mode` remains `sandbox`; checkout settles only through a verified `POST /api/billing/webhooks/payment` or the explicit `POST /api/store/checkout/<order_uid>/confirm-sandbox` operator action. An unsigned browser callback never activates a licence or issues teleconsult credits.
- **Fail closed:** mixed/conflicting signature headers are rejected (`401 conflicting_webhook_signatures`); provider-native signatures are verified only with their own dedicated secrets (`STRIPE_WEBHOOK_SECRET`, `RAZORPAY_WEBHOOK_SECRET`) with **no fallback** to `KHAI_PAYMENT_WEBHOOK_SECRET`. In `KHAI_ENV=production`, enabling a gateway requires its full key set including the provider webhook secret.
- **Integrity checks before settlement:** webhook `event_id` dedupe via `payment_events`; provider event expected to match the invoice `currency` and `amount` (tolerance 0.01 major units); native provider events must match the order's `provider_mode`; signed events carrying `order_uid` or a checkout-session/link ID must match the stored order. Mismatches return HTTP 400 with no invoice/order mutation.
- **Event mapping:** Stripe `checkout.session.completed` / `checkout.session.async_payment_succeeded` / `invoice.paid` / `invoice.payment_succeeded` and Razorpay `payment_link.paid` / `payment.captured` / `order.paid` / `subscription.charged` → `payment.succeeded`. `customer.subscription.deleted` → cancellation. `checkout.session.expired`, `payment.failed`, `payment.refunded` → recorded as informational (`status: recorded`) without settling, cancelling, or provisioning.
- **PHI-free by construction:** outbound gateway payloads carry only buyer contact email (synthetic `@portal.khai.local` for in-portal top-ups), order/invoice IDs, plan/amount/currency; webhook audit records store IDs, enums, and amounts only. No patient codes, diagnoses, medications, or clinical notes are sent to payment providers.
- **Read-only reconciliation:** `GET /api/admin/billing/reconcile/<order_uid>` (`admin` RBAC only) compares remote provider status/amount/currency with local invoice state and returns `settlement_requires_signed_webhook: true`. It performs a `GET` only and never settles an invoice; gateway transport failures return `502 gateway_unreachable`.

## Configuration

See `.env.example`:

- `KHAI_PAYMENT_WEBHOOK_SECRET` — required in production (>=32 bytes), used for generic KHAI-signed relays and sandbox confirmation.
- `STRIPE_SECRET_KEY` + `STRIPE_WEBHOOK_SECRET` — both required together in production when Stripe is enabled.
- `RAZORPAY_KEY_ID` + `RAZORPAY_KEY_SECRET` + `RAZORPAY_WEBHOOK_SECRET` — all required together in production when Razorpay is enabled.
- `KHAI_PUBLIC_BASE_URL` — HTTPS origin used in Stripe `success_url`/`cancel_url` and Razorpay `callback_url`.

Point the provider's webhook endpoint to `POST /api/billing/webhooks/payment` (or a human-operated relay that re-signs with `X-Khai-Signature`). Global guard precedence still applies: `SHADOW_MODE=1` → `403 shadow_mode_read_only`, active continuity outage → `503 continuity_outage_active`, unresolved paper markers → `409 pending_reconciliation`.

## Claim limits / external blockers

This repository evidences **software integration controls only**. It does **not** evidence live merchant accounts, real bank settlement, provider dashboard configuration, successful live end-to-end charge/refund tests, PCI DSS scope assessment, or gateway certification. Those remain operator/external owner tasks in [`docs/EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md`](EXTERNAL_ASSURANCE_AND_PILOT_HANDOFF.md) (row 2). Tests use mocked HTTP responses and locally computed signatures; no real network call or live payment is made.
