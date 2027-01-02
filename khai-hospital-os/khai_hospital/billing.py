"""B2B hospital licensing plans, regional pricing, entitlements, and invoice ledger.

Ethical monetization model: revenue is generated strictly from B2B hospital/clinic
subscriptions, legacy integration engineering, and enterprise support SLAs — never
from selling patient health records or displaying advertising.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any, Mapping

from .db import now_iso
from .security import append_audit, sha256_hex

# Native webhook signature tolerance and strict gateway session-id allowlist
# (prevents untrusted order data from becoming an outbound URL path).
STRIPE_SIGNATURE_TOLERANCE_SECONDS = 300
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,128}$")
_STRIPE_SUCCESS_EVENTS = frozenset(
    {"checkout.session.completed", "checkout.session.async_payment_succeeded", "invoice.paid", "invoice.payment_succeeded"}
)
_RAZORPAY_SUCCESS_EVENTS = frozenset(
    {"payment_link.paid", "payment.captured", "order.paid", "subscription.charged"}
)

CURRENCY_BY_REGION: dict[str, dict[str, Any]] = {
    "US": {"code": "USD", "symbol": "$", "rate": 1.0, "tax_name": "Sales Tax (est.)", "tax_rate": 0.0},
    "SG": {"code": "SGD", "symbol": "S$", "rate": 1.34, "tax_name": "GST (9%)", "tax_rate": 0.09},
    "AU": {"code": "AUD", "symbol": "A$", "rate": 1.52, "tax_name": "GST (10%)", "tax_rate": 0.10},
    "CN": {"code": "CNY", "symbol": "¥", "rate": 7.20, "tax_name": "VAT (6%)", "tax_rate": 0.06},
    "IN": {"code": "INR", "symbol": "₹", "rate": 84.0, "tax_name": "GST (18%)", "tax_rate": 0.18},
    "EU": {"code": "EUR", "symbol": "€", "rate": 0.93, "tax_name": "VAT (20%)", "tax_rate": 0.20},
}

CONSUMER_PLANS: dict[str, dict[str, Any]] = {
    "CONSUMER_FREE": {
        "code": "CONSUMER_FREE",
        "audience": "consumer",
        "name": "Personal Health Log",
        "tagline": "Offline-first daily food, medication & vital tracking for individuals",
        "monthly_usd": 0,
        "local_monthly": {"USD": 0, "SGD": 0, "AUD": 0, "CNY": 0, "INR": 0, "EUR": 0},
        "members_limit": 1,
        "patient_limit": 1,
        "seat_limit": 1,
        "features": {
            "mobile_sync_v2": True,
            "clinician_pdf": True,
            "patient_portal": False,
            "patient_engagement": False,
            "caregiver_circle": False,
            "clinical_toolkit": False,
            "fhir_everything": False,
            "closed_loop_meds": False,
            "hl7_bridge": False,
            "mdt_orchestrator": False,
            "internet_hospital": False,
            "prometheus_metrics": False,
        },
        "highlights": [
            "1 personal profile & 1 encrypted Android/web device",
            "Daily food, blood pressure, glucose, weight & medicine log",
            "1-Page Clinician Summary PDF export",
            "Grounded multilingual Guide with read-aloud",
        ],
    },
    "CONSUMER_CARE_PRO": {
        "code": "CONSUMER_CARE_PRO",
        "audience": "consumer",
        "name": "Personal Care Plus",
        "tagline": "Encrypted cloud sync, within-person pattern insights & portable FHIR health record",
        "monthly_usd": 9,
        "local_monthly": {"USD": 9, "SGD": 12, "AUD": 14, "CNY": 65, "INR": 499, "EUR": 8},
        "members_limit": 1,
        "patient_limit": 1,
        "seat_limit": 1,
        "features": {
            "mobile_sync_v2": True,
            "clinician_pdf": True,
            "patient_portal": True,
            "patient_engagement": True,
            "caregiver_circle": False,
            "clinical_toolkit": False,
            "fhir_everything": True,
            "closed_loop_meds": True,
            "hl7_bridge": False,
            "mdt_orchestrator": False,
            "internet_hospital": True,
            "prometheus_metrics": False,
        },
        "included_credits": 1,
        "highlights": [
            "Up to 3 synced devices with encrypted backup (AES/Fernet)",
            "Patient Portal access with vitals logging, trends, QR verify & 1 tele-review credit/mo",
            "Automated nutrition & vital trend prompts for your doctor",
            "Portable FHIR R4 $everything record & Emergency Card PDF",
            "Internet-Hospital virtual follow-up & renewal requests",
        ],
    },
    "FAMILY_CARE_CIRCLE": {
        "code": "FAMILY_CARE_CIRCLE",
        "audience": "consumer",
        "name": "Family & Elderly Care Circle",
        "tagline": "Monitor up to 5 parents/dependents with missed-dose & critical-reading caregiver alerts",
        "monthly_usd": 19,
        "local_monthly": {"USD": 19, "SGD": 25, "AUD": 29, "CNY": 139, "INR": 999, "EUR": 18},
        "members_limit": 5,
        "patient_limit": 5,
        "seat_limit": 5,
        "features": {
            "mobile_sync_v2": True,
            "clinician_pdf": True,
            "patient_portal": True,
            "patient_engagement": True,
            "caregiver_circle": True,
            "clinical_toolkit": False,
            "fhir_everything": True,
            "closed_loop_meds": True,
            "hl7_bridge": False,
            "mdt_orchestrator": False,
            "internet_hospital": True,
            "prometheus_metrics": False,
        },
        "included_credits": 3,
        "highlights": [
            "Covers up to 5 family members / elderly dependents + Caregiver Alert Circle",
            "Caregiver escalation alerts for missed medicines or high BP/sugar",
            "Patient Portal with QR handover verification & 3 tele-review credits/mo",
            "Shared 1-Page Clinician PDF, Emergency Card PDF & FHIR R4 export",
        ],
    },
}

PLANS: dict[str, dict[str, Any]] = {
    "COMMUNITY_OPEN": {
        "code": "COMMUNITY_OPEN",
        "name": "District / Public Pilot",
        "tagline": "Open-core chronic-care capture & 1-page clinician brief for public clinics",
        "monthly_usd": 0,
        "patient_limit": 250,
        "seat_limit": 3,
        "features": {
            "mobile_sync_v2": True,
            "clinician_pdf": True,
            "patient_portal": True,
            "patient_engagement": False,
            "caregiver_circle": False,
            "clinical_toolkit": False,
            "fhir_everything": True,
            "closed_loop_meds": False,
            "hl7_bridge": False,
            "mdt_orchestrator": False,
            "internet_hospital": False,
            "prometheus_metrics": False,
        },
        "highlights": [
            "Up to 250 active patients & 3 staff seats",
            "Secure patient portal for medication cards and signed-off results",
            "Offline-first Android sync (khai-sync-v2)",
            "1-Page Clinician Brief PDF & FHIR R4 $everything export",
            "SHA-256 hash-chained audit trail & consent receipts",
        ],
    },
    "CLINIC_PRO": {
        "code": "CLINIC_PRO",
        "name": "Outpatient & Polyclinic Loop",
        "tagline": "Closed-loop pharmacy medication, telehealth follow-up & legacy HL7 bridge",
        "monthly_usd": 299,
        "patient_limit": 2500,
        "seat_limit": 25,
        "features": {
            "mobile_sync_v2": True,
            "clinician_pdf": True,
            "patient_portal": True,
            "patient_engagement": False,
            "caregiver_circle": False,
            "clinical_toolkit": True,
            "fhir_everything": True,
            "closed_loop_meds": True,
            "hl7_bridge": True,
            "mdt_orchestrator": False,
            "internet_hospital": True,
            "prometheus_metrics": False,
        },
        "highlights": [
            "Up to 2,500 active patients & 25 staff seats",
            "Consent-scoped patient portal with medication cards & released results",
            "Bedside toolkit: 17 validated calculators, reference cards & daily case",
            "5-Checkpoint Closed-Loop Medication & QR Handover",
            "Brownfield HL7 v2 (ADT / ORU / ORM) integration",
            "Internet-Hospital scheduled tele-follow-up & renewals",
        ],
    },
    "HOSPITAL_ENTERPRISE": {
        "code": "HOSPITAL_ENTERPRISE",
        "name": "Smart Hospital & MDT Suite",
        "tagline": "Full 5-agent automation, radiology/pathology MDT packs & multi-country compliance",
        "monthly_usd": 1490,
        "patient_limit": 25000,
        "seat_limit": 500,
        "features": {
            "mobile_sync_v2": True,
            "clinician_pdf": True,
            "patient_portal": True,
            "patient_engagement": True,
            "caregiver_circle": True,
            "clinical_toolkit": True,
            "fhir_everything": True,
            "closed_loop_meds": True,
            "hl7_bridge": True,
            "mdt_orchestrator": True,
            "internet_hospital": True,
            "prometheus_metrics": True,
        },
        "highlights": [
            "Up to 25,000 active patients & 500 staff seats",
            "Patient engagement: symptom check-ins, refill & appointment requests",
            "Bedside clinical toolkit & team learning leaderboard",
            "All 5 Clinical & Ops Agents (Triage, Meds, MDT, Follow-up, QC)",
            "Radiology / Pathology worklist & MDT Case Pack assembly",
            "All 6 country adapters (CN/SG/AU/IN/EU/US) & Prometheus /metrics",
        ],
    },
    "CLUSTER_NATIONAL": {
        "code": "CLUSTER_NATIONAL",
        "name": "Health Cluster / Sovereign Rail",
        "tagline": "Multi-hospital federation, sovereign residency & bespoke national rail connectors",
        "monthly_usd": 6500,
        "patient_limit": 1000000,
        "seat_limit": 10000,
        "features": {
            "mobile_sync_v2": True,
            "clinician_pdf": True,
            "patient_portal": True,
            "patient_engagement": True,
            "caregiver_circle": True,
            "clinical_toolkit": True,
            "fhir_everything": True,
            "closed_loop_meds": True,
            "hl7_bridge": True,
            "mdt_orchestrator": True,
            "internet_hospital": True,
            "prometheus_metrics": True,
        },
        "highlights": [
            "Sovereign VPC / on-prem deployment (single-site today; multi-site federation on roadmap)",
            "Custom adapters: CN Internet-Hospital, SG NEHR, AU My Health Record, IN ABDM",
            "Dedicated HL7/DICOMweb integration engineering & 24/7 SLA",
            "DPIA, cybersecurity pen-test & SaMD dossier support",
        ],
    },
}

ADDONS: list[dict[str, Any]] = [
    {
        "code": "HL7_PACS_ONBOARDING",
        "name": "Brownfield HIS / PACS / LIS Integration Pack",
        "billing": "one-time per hospital",
        "price_usd": 3500,
        "detail": "Mirth/HL7 v2 ORU/ORM/ADT mapping, DICOMweb study hook setup, and validation sign-off.",
    },
    {
        "code": "EXTRA_1000_PATIENTS",
        "name": "Additional 1,000 Active Patients Block",
        "billing": "monthly",
        "price_usd": 95,
        "detail": "Expand active longitudinal cohort capacity beyond base tier limit.",
    },
    {
        "code": "TELE_GATEWAY_BUNDLE",
        "name": "Internet-Hospital SMS / Video / WhatsApp Gateway",
        "billing": "monthly pass-through",
        "price_usd": 190,
        "detail": "10,000 follow-up reminders & encrypted tele-review rooms per month.",
    },
    {
        "code": "COMPLIANCE_LOCALIZATION_PACK",
        "name": "Jurisdiction DPIA, SaMD & Native Clinical Translation QA",
        "billing": "per country launch",
        "price_usd": 4500,
        "detail": "Clinician-reviewed locale certification (e.g. zh-CN, ms, ta, ar) + DPIA evidence pack.",
    },
]

CONSUMER_ADDONS: list[dict[str, Any]] = [
    {
        "code": "CARE_PACK_3_VISITS",
        "name": "3 Tele-Consult & Dietitian Review Credits",
        "billing": "one-time pack",
        "price_usd": 24,
        "local_price": {"USD": 24, "SGD": 32, "AUD": 36, "CNY": 169, "INR": 1499, "EUR": 22},
        "credits": 3,
        "detail": "Pre-paid virtual clinician/dietitian review slots redeemable directly in the Patient Portal.",
    },
    {
        "code": "CAREGIVER_CIRCLE_ADDON",
        "name": "Extra Family Caregiver Circle Access",
        "billing": "monthly add-on",
        "price_usd": 5,
        "local_price": {"USD": 5, "SGD": 7, "AUD": 8, "CNY": 35, "INR": 299, "EUR": 5},
        "credits": 0,
        "detail": "Add real-time missed-medication & urgent vital alerts for a spouse, child, or caregiver.",
    },
]


def convert_price(usd_amount: float, region_code: str, annual: bool = False, local_monthly_map: dict[str, int] | None = None) -> dict[str, Any]:
    cur = CURRENCY_BY_REGION.get((region_code or "US").upper(), CURRENCY_BY_REGION["US"])
    if local_monthly_map and cur["code"] in local_monthly_map:
        raw_mo = local_monthly_map[cur["code"]]
        converted = round(raw_mo * (0.85 if annual else 1.0))
    else:
        base = usd_amount * (0.85 if annual else 1.0)
        converted = round(base * cur["rate"])
    return {
        "currency": cur["code"],
        "symbol": cur["symbol"],
        "tax_name": cur["tax_name"],
        "tax_rate": cur["tax_rate"],
        "monthly_equivalent": converted,
        "annual_total": converted * 12,
        "formatted": f"{cur['symbol']}{converted:,}/mo" if converted > 0 else f"{cur['symbol']}0/mo",
    }


def all_plans_map() -> dict[str, dict[str, Any]]:
    merged = {}
    for k, v in CONSUMER_PLANS.items():
        merged[k] = v
    for k, v in PLANS.items():
        entry = dict(v)
        entry.setdefault("audience", "hospital")
        merged[k] = entry
    return merged


def ensure_default_subscription(conn: sqlite3.Connection, region_code: str = "SG") -> None:
    row = conn.execute("SELECT id FROM subscriptions WHERE active = 1 LIMIT 1").fetchone()
    if row:
        return
    plan = PLANS["HOSPITAL_ENTERPRISE"]
    cur = CURRENCY_BY_REGION.get(region_code, CURRENCY_BY_REGION["SG"])
    ts = now_iso()
    conn.execute(
        """INSERT INTO subscriptions
           (sub_uid, plan_code, billing_cycle, currency, monthly_amount, region_code, status, active, started_at, updated_at)
           VALUES (?, ?, 'monthly', ?, ?, ?, 'active_reference', 1, ?, ?)""",
        (
            f"SUB-{uuid.uuid4().hex[:8].upper()}",
            plan["code"],
            cur["code"],
            round(plan["monthly_usd"] * cur["rate"]),
            region_code,
            ts,
            ts,
        ),
    )


def get_active_subscription(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM subscriptions WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        ensure_default_subscription(conn)
        row = conn.execute("SELECT * FROM subscriptions WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    plan = PLANS.get(row["plan_code"], PLANS["HOSPITAL_ENTERPRISE"])
    patients_used = conn.execute("SELECT COUNT(*) AS c FROM patients").fetchone()["c"]
    seats_used = conn.execute("SELECT COUNT(*) AS c FROM users WHERE active = 1").fetchone()["c"]
    return {
        "subscription": dict(row),
        "plan": plan,
        "usage": {
            "patients_used": patients_used,
            "patient_limit": plan["patient_limit"],
            "seats_used": seats_used,
            "seat_limit": plan["seat_limit"],
        },
    }


def check_entitlement(
    conn: sqlite3.Connection,
    feature: str | None = None,
    check_patient_quota: bool = False,
) -> tuple[bool, str]:
    info = get_active_subscription(conn)
    plan = info["plan"]
    usage = info["usage"]
    if feature and not plan["features"].get(feature, False):
        return (
            False,
            f"Feature '{feature}' requires an upgraded plan (current plan: {plan['name']} [{plan['code']}]).",
        )
    if check_patient_quota and usage["patients_used"] >= usage["patient_limit"]:
        return (
            False,
            f"Active patient limit ({usage['patient_limit']}) reached on {plan['name']}. Upgrade plan or add a patient block.",
        )
    return True, "ok"


def check_patient_feature_entitlement(conn: sqlite3.Connection, code: str, feature: str) -> tuple[bool, str]:
    """Allow feature if enabled on the hospital subscription OR on an active consumer order for this patient."""
    ok, msg = check_entitlement(conn, feature=feature)
    if ok:
        return True, "ok"
    ord_row = conn.execute(
        """SELECT o.plan_code, i.line_items_json
           FROM consumer_orders o
           JOIN invoices i ON i.invoice_uid = o.invoice_uid
           WHERE o.participant_code = ? AND o.status = 'active'
           ORDER BY o.id DESC LIMIT 1""",
        (code.upper(),),
    ).fetchone()
    if ord_row:
        cplan = CONSUMER_PLANS.get(ord_row["plan_code"])
        if cplan and cplan["features"].get(feature, False):
            return True, "ok"
        if feature == "caregiver_circle" and "CAREGIVER_CIRCLE_ADDON" in (ord_row["line_items_json"] or ""):
            return True, "ok"
    return False, msg


def switch_subscription(
    conn: sqlite3.Connection,
    plan_code: str,
    billing_cycle: str,
    region_code: str,
    addons: list[str],
    actor: str,
    role: str,
) -> dict[str, Any]:
    plan_code = (plan_code or "").strip().upper()
    if plan_code not in PLANS:
        raise ValueError(f"Unknown plan_code: {plan_code}")
    cycle = "annual" if (billing_cycle or "").lower() == "annual" else "monthly"
    plan = PLANS[plan_code]
    pricing = convert_price(plan["monthly_usd"], region_code, annual=(cycle == "annual"))

    addon_map = {a["code"]: a for a in ADDONS}
    selected_addons = [addon_map[c] for c in (addons or []) if c in addon_map]
    cur = CURRENCY_BY_REGION.get(region_code.upper(), CURRENCY_BY_REGION["US"])
    addon_total = sum(round(a["price_usd"] * cur["rate"]) for a in selected_addons)

    base_charge = pricing["monthly_equivalent"] * (12 if cycle == "annual" else 1)
    total_due = base_charge + addon_total
    ts = now_iso()

    conn.execute("UPDATE subscriptions SET active = 0, updated_at = ? WHERE active = 1", (ts,))
    sub_uid = f"SUB-{uuid.uuid4().hex[:8].upper()}"
    conn.execute(
        """INSERT INTO subscriptions
           (sub_uid, plan_code, billing_cycle, currency, monthly_amount, addons_json, region_code, status, active, started_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'active', 1, ?, ?)""",
        (
            sub_uid,
            plan_code,
            cycle,
            pricing["currency"],
            pricing["monthly_equivalent"],
            json.dumps([a["code"] for a in selected_addons]),
            region_code.upper(),
            ts,
            ts,
        ),
    )

    inv_uid = f"INV-{uuid.uuid4().hex[:8].upper()}"
    conn.execute(
        """INSERT INTO invoices
           (invoice_uid, sub_uid, plan_code, billing_cycle, currency, amount, status, line_items_json, issued_by, issued_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            inv_uid,
            sub_uid,
            plan_code,
            cycle,
            pricing["currency"],
            total_due,
            "settled" if total_due == 0 else "issued_po",
            json.dumps(
                [{"item": f"{plan['name']} ({cycle})", "amount": base_charge}]
                + [{"item": a["name"], "amount": round(a["price_usd"] * cur["rate"])} for a in selected_addons]
            ),
            actor,
            ts,
        ),
    )

    append_audit(
        conn,
        actor=actor,
        role=role,
        action="subscription_updated",
        resource_type="subscription",
        resource_id=sub_uid,
        region_code=region_code.upper(),
        detail={"plan_code": plan_code, "cycle": cycle, "currency": pricing["currency"], "total_due": total_due, "invoice_uid": inv_uid},
    )
    return {"sub_uid": sub_uid, "invoice_uid": inv_uid, "currency": pricing["currency"], "total_due": total_due}


def get_billing_workspace(conn: sqlite3.Connection, region_code: str, annual: bool = False) -> dict[str, Any]:
    active = get_active_subscription(conn)
    catalog = []
    for p in PLANS.values():
        entry = dict(p)
        entry["pricing"] = convert_price(p["monthly_usd"], region_code, annual=annual)
        catalog.append(entry)

    cur = CURRENCY_BY_REGION.get(region_code.upper(), CURRENCY_BY_REGION["US"])
    addons_localized = []
    for a in ADDONS:
        item = dict(a)
        item["local_amount"] = round(a["price_usd"] * cur["rate"])
        item["currency"] = cur["code"]
        item["symbol"] = cur["symbol"]
        addons_localized.append(item)

    invoices = [dict(r) for r in conn.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 20").fetchall()]
    return {
        "active": active,
        "region_code": region_code.upper(),
        "annual": annual,
        "plans": catalog,
        "addons": addons_localized,
        "invoices": invoices,
        "ethical_policy": "B2B hospital/clinic SaaS licensing & integration SLAs only — zero sale of patient data, zero advertising.",
    }


def sign_webhook_payload(raw_body: bytes, secret: str) -> str:
    """Compute HMAC-SHA256 signature for payment webhook verification."""
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_webhook_signature(raw_body: bytes, header_sig: str, secret: str) -> bool:
    if not header_sig or not secret:
        return False
    expected = sign_webhook_payload(raw_body, secret)
    provided = header_sig.strip()
    if provided.startswith("sha256="):
        provided = provided[7:]
    return hmac.compare_digest(expected, provided)


def verify_stripe_signature(
    raw_body: bytes,
    header_sig: str,
    secret: str,
    *,
    tolerance_seconds: int = STRIPE_SIGNATURE_TOLERANCE_SECONDS,
    now_ts: int | None = None,
) -> bool:
    """Verify Stripe's ``Stripe-Signature: t=<unix>,v1=<hmac>`` header.

    Rejects stale timestamps to limit replay windows; compares every advertised v1
    signature in constant time against HMAC-SHA256(t + "." + raw_body).
    """
    if not header_sig or not secret or len(str(header_sig)) > 2048:
        return False
    ts: int | None = None
    v1_values: list[str] = []
    for part in str(header_sig).split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            if ts is not None:
                return False
            try:
                ts = int(value)
            except ValueError:
                return False
        elif key == "v1":
            v1_values.append(value.strip())
            if len(v1_values) > 16:
                return False
    if ts is None or not v1_values:
        return False
    current = int(time.time()) if now_ts is None else int(now_ts)
    if abs(current - ts) > tolerance_seconds:
        return False
    expected = hmac.new(
        secret.encode("utf-8"), f"{ts}.".encode("utf-8") + raw_body, hashlib.sha256
    ).hexdigest()
    # Compare every advertised v1 value without short-circuiting on first match.
    matched = False
    for candidate in v1_values:
        if hmac.compare_digest(expected, candidate):
            matched = True
    return matched


def verify_razorpay_signature(raw_body: bytes, header_sig: str, secret: str) -> bool:
    """Verify Razorpay's ``X-Razorpay-Signature`` HMAC-SHA256 over the raw request body."""
    if not header_sig or not secret:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header_sig.strip())


def _header(headers: Mapping[str, str] | Any, name: str) -> str:
    """Case-insensitive header lookup for both Flask headers and plain dicts."""
    if headers is None:
        return ""
    getter = getattr(headers, "get", None)
    if callable(getter):
        value = getter(name, "")
        if value:
            return str(value)
    target = name.lower()
    for key, value in (headers.items() if hasattr(headers, "items") else []):
        if str(key).lower() == target:
            return str(value or "")
    return ""


def _provider_amount_currency(obj: dict[str, Any]) -> tuple[float | None, str | None]:
    """Return major-unit amount and currency from a gateway object, when present."""
    raw_amount = None
    for key in ("amount_total", "amount_paid", "amount_subtotal", "amount"):
        if obj.get(key) is not None:
            raw_amount = obj.get(key)
            break
    try:
        amount = round(float(raw_amount) / 100.0, 2) if raw_amount is not None else None
    except (TypeError, ValueError):
        amount = None
    currency = obj.get("currency")
    return amount, (str(currency).upper() if currency else None)


def normalize_provider_webhook(
    raw_body: bytes,
    headers: Mapping[str, str] | Any,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """Verify and normalize a native Stripe/Razorpay or generic KHAI payment webhook.

    Native provider signatures are always verified with their own dedicated secret;
    there is no fallback to the shared KHAI secret, and mixed signature headers are
    rejected so a caller cannot downgrade verification.
    """
    stripe_sig = _header(headers, "Stripe-Signature")
    razorpay_sig = _header(headers, "X-Razorpay-Signature")
    khai_sig = _header(headers, "X-Khai-Signature")
    present = [bool(x) for x in (stripe_sig, razorpay_sig, khai_sig)]
    if sum(present) > 1:
        raise PermissionError("conflicting_webhook_signatures")

    if stripe_sig:
        secret = str(cfg.get("STRIPE_WEBHOOK_SECRET") or "")
        if not secret or not verify_stripe_signature(raw_body, stripe_sig, secret):
            raise PermissionError("Invalid Stripe webhook signature")
        payload = json.loads(raw_body.decode("utf-8"))
        obj = dict((payload.get("data") or {}).get("object") or {})
        metadata = dict(obj.get("metadata") or {})
        if not metadata and isinstance(obj.get("subscription_details"), dict):
            metadata = dict(obj["subscription_details"].get("metadata") or {})
        stripe_event = str(payload.get("type") or "").strip()
        event_type = (
            "payment.succeeded"
            if stripe_event in _STRIPE_SUCCESS_EVENTS
            else "customer.subscription.deleted"
            if stripe_event == "customer.subscription.deleted"
            else "checkout.session.expired"
            if stripe_event == "checkout.session.expired"
            else "payment.refunded"
            if stripe_event == "charge.refunded"
            else stripe_event
        )
        amount, currency = _provider_amount_currency(obj)
        return {
            "verified": True,
            "provider": "stripe",
            "event_id": str(payload.get("id") or "").strip(),
            "event_type": event_type,
            "invoice_uid": str(metadata.get("invoice_uid") or obj.get("invoice") or "").strip(),
            "order_uid": str(metadata.get("order_uid") or "").strip(),
            "provider_session_id": str(obj.get("id") or "").strip(),
            "amount": amount,
            "currency": currency,
        }

    if razorpay_sig:
        secret = str(cfg.get("RAZORPAY_WEBHOOK_SECRET") or "")
        if not secret or not verify_razorpay_signature(raw_body, razorpay_sig, secret):
            raise PermissionError("Invalid Razorpay webhook signature")
        payload = json.loads(raw_body.decode("utf-8"))
        rzp_event = str(payload.get("event") or "").strip()
        event_type = (
            "payment.succeeded"
            if rzp_event in _RAZORPAY_SUCCESS_EVENTS
            else "payment.failed"
            if rzp_event == "payment.failed"
            else "payment.refunded"
            if rzp_event in ("refund.processed", "refund.created")
            else rzp_event
        )
        entities = dict(payload.get("payload") or {})
        obj: dict[str, Any] = {}
        for key in ("payment_link", "payment", "subscription", "order", "refund"):
            if isinstance(entities.get(key), dict):
                candidate = entities[key]
                obj = candidate.get("entity", candidate) if isinstance(candidate.get("entity"), dict) else candidate
                break
        notes = dict(obj.get("notes") or {})
        # Razorpay callbacks do not carry a stable event id in the body; use the
        # provider's event-id header or a deterministic digest of the raw body.
        event_id = _header(headers, "X-Razorpay-Event-Id").strip() or hashlib.sha256(raw_body).hexdigest()[:32]
        amount, currency = _provider_amount_currency(obj)
        return {
            "verified": True,
            "provider": "razorpay",
            "event_id": event_id,
            "event_type": event_type,
            "invoice_uid": str(notes.get("invoice_uid") or obj.get("reference_id") or "").strip(),
            "order_uid": str(notes.get("order_uid") or "").strip(),
            "provider_session_id": str(obj.get("id") or "").strip(),
            "amount": amount,
            "currency": currency,
        }

    # Generic KHAI-signed webhook (used for operator integration relays and
    # explicit sandbox confirmation). Signature is checked in process_payment_webhook.
    payload = json.loads(raw_body.decode("utf-8"))
    return {
        "verified": False,
        "provider": str(payload.get("provider") or "stripe_or_razorpay").strip(),
        "event_id": str(payload.get("event_id") or "").strip(),
        "event_type": str(payload.get("event_type") or "payment.succeeded").strip(),
        "invoice_uid": str(payload.get("invoice_uid") or "").strip(),
        "order_uid": str(payload.get("order_uid") or "").strip(),
        "provider_session_id": "",
        "amount": payload.get("amount"),
        "currency": payload.get("currency"),
    }


def process_payment_webhook(
    conn: sqlite3.Connection,
    raw_body: bytes,
    signature: str,
    webhook_secret: str,
    *,
    normalized: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify signature, deduplicate event_id, settle invoice, and activate subscription."""
    payload = normalized or normalize_provider_webhook(raw_body, {}, {"PAYMENT_WEBHOOK_SECRET": webhook_secret})
    if not payload.get("verified") and not verify_webhook_signature(raw_body, signature, webhook_secret):
        raise PermissionError("Invalid webhook signature")

    event_id = str(payload.get("event_id") or "").strip()
    invoice_uid = str(payload.get("invoice_uid") or "").strip()
    provider = str(payload.get("provider") or "stripe_or_razorpay").strip()
    event_type = str(payload.get("event_type") or "payment.succeeded").strip()
    if not event_id or not invoice_uid:
        raise ValueError("event_id and invoice_uid are required")

    dup = conn.execute("SELECT event_id, status FROM payment_events WHERE event_id = ?", (event_id,)).fetchone()
    if dup:
        return {"ok": True, "idempotent_replay": True, "event_id": event_id, "invoice_uid": invoice_uid}

    inv = conn.execute("SELECT * FROM invoices WHERE invoice_uid = ?", (invoice_uid,)).fetchone()
    if not inv:
        raise KeyError(f"Invoice {invoice_uid} not found")

    if payload.get("currency") and str(payload["currency"]).upper() != str(inv["currency"]).upper():
        raise ValueError("webhook_currency_mismatch")
    if payload.get("amount") is not None:
        try:
            if abs(float(payload["amount"]) - float(inv["amount"])) > 0.01:
                raise ValueError("webhook_amount_mismatch")
        except (TypeError, ValueError) as exc:
            if isinstance(exc, ValueError) and str(exc) == "webhook_amount_mismatch":
                raise
            raise ValueError("webhook_amount_invalid") from exc

    order_row = conn.execute(
        "SELECT order_uid, provider_mode, provider_session_id FROM consumer_orders WHERE invoice_uid = ?",
        (invoice_uid,),
    ).fetchone()
    if provider in ("stripe", "razorpay"):
        if order_row and order_row["provider_mode"] not in ("sandbox", f"{provider}_live"):
            raise ValueError("webhook_provider_mismatch")
    if order_row:
        payload_order_uid = str(payload.get("order_uid") or "").strip()
        if payload_order_uid and payload_order_uid != str(order_row["order_uid"]):
            raise ValueError("webhook_order_mismatch")
        payload_session = str(payload.get("provider_session_id") or "").strip()
        stored_session = str(order_row["provider_session_id"] or "").strip()
        # Only compare when the payload carries the same checkout/link object kind we store.
        # (Stripe invoices/subscriptions and some Razorpay entities use different IDs.)
        comparable_session = payload_session.startswith(("cs_", "plink_"))
        if comparable_session and stored_session and payload_session != stored_session:
            raise ValueError("webhook_session_mismatch")

    ts = now_iso()
    conn.execute(
        """INSERT INTO payment_events (event_id, provider, invoice_uid, status, amount, currency, received_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (event_id, provider, invoice_uid, event_type, inv["amount"], inv["currency"], ts),
    )

    if event_type in ("payment.succeeded", "invoice.paid", "invoice.payment_succeeded"):
        conn.execute("UPDATE invoices SET status = 'paid', paid_at = ? WHERE invoice_uid = ?", (ts, invoice_uid))
        conn.execute("UPDATE subscriptions SET status = 'active_paid', updated_at = ? WHERE sub_uid = ?", (ts, inv["sub_uid"]))
        provision_consumer_order_access(conn, invoice_uid, paid_at=ts)
        append_audit(
            conn,
            actor=f"webhook:{provider}",
            role="billing_gateway",
            action="invoice_settled_webhook",
            resource_type="invoice",
            resource_id=invoice_uid,
            region_code="GLOBAL",
            detail={"event_id": event_id, "amount": inv["amount"], "currency": inv["currency"]},
        )
    elif event_type == "customer.subscription.deleted":
        conn.execute("UPDATE subscriptions SET status = 'cancelled', active = 0, updated_at = ? WHERE sub_uid = ?", (ts, inv["sub_uid"]))
        append_audit(
            conn,
            actor=f"webhook:{provider}",
            role="billing_gateway",
            action="subscription_cancelled_webhook",
            resource_type="subscription",
            resource_id=inv["sub_uid"],
            region_code="GLOBAL",
            detail={"event_id": event_id, "invoice_uid": invoice_uid},
        )
    elif event_type in ("checkout.session.expired", "payment.failed", "payment.refunded"):
        # Informational gateway events are recorded for reconciliation only;
        # they never settle, cancel, or provision an order on their own.
        append_audit(
            conn,
            actor=f"webhook:{provider}",
            role="billing_gateway",
            action="payment_event_recorded",
            resource_type="invoice",
            resource_id=invoice_uid,
            region_code="GLOBAL",
            detail={"event_id": event_id, "event_type": event_type, "provider": provider},
        )
    status = (
        "cancelled"
        if event_type == "customer.subscription.deleted"
        else "paid"
        if event_type in ("payment.succeeded", "invoice.paid", "invoice.payment_succeeded")
        else "recorded"
    )
    return {
        "ok": True,
        "idempotent_replay": False,
        "event_id": event_id,
        "invoice_uid": invoice_uid,
        "provider": provider,
        "event_type": event_type,
        "status": status,
    }


def get_public_store_catalog(region_code: str = "SG", annual: bool = False) -> dict[str, Any]:
    """Return consumer + hospital self-serve plans localized for public storefront checkout."""
    reg = (region_code or "SG").upper()
    if reg not in CURRENCY_BY_REGION:
        reg = "SG"
    consumer_list = []
    for p in CONSUMER_PLANS.values():
        item = dict(p)
        item["pricing"] = convert_price(p["monthly_usd"], reg, annual=annual, local_monthly_map=p.get("local_monthly"))
        consumer_list.append(item)

    hospital_list = []
    for p in PLANS.values():
        item = dict(p)
        item["audience"] = "hospital"
        item["pricing"] = convert_price(p["monthly_usd"], reg, annual=annual)
        hospital_list.append(item)

    consumer_addons = []
    cur = CURRENCY_BY_REGION[reg]
    for a in CONSUMER_ADDONS:
        loc_amt = a["local_price"].get(cur["code"], round(a["price_usd"] * cur["rate"]))
        consumer_addons.append({**a, "currency": cur["code"], "symbol": cur["symbol"], "local_amount": loc_amt})

    return {
        "region_code": reg,
        "currency_info": CURRENCY_BY_REGION[reg],
        "annual": annual,
        "consumer_plans": consumer_list,
        "consumer_addons": consumer_addons,
        "hospital_plans": hospital_list,
        "payment_methods": [
            {"id": "stripe_card", "label": "Credit / Debit Card (Stripe)"},
            {"id": "razorpay_upi", "label": "UPI / Cards / NetBanking (Razorpay)"},
            {"id": "paynow_sg", "label": "PayNow QR (Singapore)"},
            {"id": "alipay_wechat", "label": "Alipay / WeChat Pay (CN/APAC)"},
        ],
        "disclosures": {
            "non_medical_device": "KHAI is a personal health-logging and clinician-review tool, not a standalone medical device and does not diagnose or prescribe.",
            "refund_policy": "14-day full refund on annual consumer & clinic plans; cancel monthly plans anytime before renewal.",
            "privacy_pledge": "Data encrypted at rest; zero sale of health records and zero third-party advertising.",
        },
    }


def _provision_order_tokens(conn: sqlite3.Connection, order_row: sqlite3.Row, ts: str) -> dict[str, str]:
    if order_row["license_key"] and order_row["participant_code"]:
        return {
            "license_key": order_row["license_key"],
            "participant_code": order_row["participant_code"],
            "device_sync_token": order_row["device_sync_token"],
        }

    # An in-portal topup targets an existing patient code; never mint a new
    # participant identity for it.
    pcode = (order_row["participant_code"] or "").strip().upper() or f"KHAI{uuid.uuid4().hex[:6].upper()}"
    lkey = f"KHAI-{uuid.uuid4().hex[:4].upper()}-{uuid.uuid4().hex[:4].upper()}-{uuid.uuid4().hex[:4].upper()}"
    dev_token = f"khai-user-{uuid.uuid4().hex}"
    tok_id = f"DEVTOK-{uuid.uuid4().hex[:8].upper()}"

    from .tenancy import site_for_region

    site_code = site_for_region(conn, order_row["region_code"]) or ""
    conn.execute(
        """INSERT OR IGNORE INTO patients (code, age_band, sex, ward_or_clinic, region_code, site_code, conditions_json, assigned_clinician, risk_tier, created_at, updated_at)
           VALUES (?, '40_49', 'unknown', 'Self-Serve Consumer Care', ?, ?, '[]', 'dr.chen', 'standard', ?, ?)""",
        (pcode, order_row["region_code"], site_code, ts, ts),
    )
    conn.execute(
        """INSERT INTO consents (code, region_code, purpose, consent_version, language, status, granted_at, recorded_by)
           VALUES (?, ?, 'consumer_self_serve_sync', '2.0', 'en', 'active', ?, ?)""",
        (pcode, order_row["region_code"], ts, order_row["buyer_email"]),
    )
    conn.execute(
        """INSERT INTO sync_devices (token_digest, token_id, code, device_id, label, consent_version, consent_at, active, created_at)
           VALUES (?, ?, ?, ?, ?, '2.0', ?, 1, ?)""",
        (sha256_hex(dev_token), tok_id, pcode, f"consumer-{pcode.lower()}", f"{order_row['buyer_name']} Primary Device", ts, ts),
    )
    return {"license_key": lkey, "participant_code": pcode, "device_sync_token": dev_token}


def provision_consumer_order_access(conn: sqlite3.Connection, invoice_uid: str, paid_at: str | None = None) -> dict[str, Any] | None:
    order = conn.execute("SELECT * FROM consumer_orders WHERE invoice_uid = ?", (invoice_uid,)).fetchone()
    if not order:
        return None
    ts = paid_at or now_iso()
    prov = _provision_order_tokens(conn, order, ts)
    conn.execute(
        """UPDATE consumer_orders
           SET status = 'active', paid_at = ?, license_key = ?, participant_code = ?, device_sync_token = ?
           WHERE invoice_uid = ?""",
        (ts, prov["license_key"], prov["participant_code"], prov["device_sync_token"], invoice_uid),
    )

    existing_prov = conn.execute(
        "SELECT portal_access_code, portal_pin, teleconsult_credits FROM consumer_portal_provisions WHERE order_uid = ?",
        (order["order_uid"],),
    ).fetchone()
    if existing_prov:
        prov["portal_access_code"] = existing_prov["portal_access_code"]
        prov["portal_pin"] = existing_prov["portal_pin"]
        prov["teleconsult_credits"] = existing_prov["teleconsult_credits"]
        return prov

    from .patient_portal import issue_access
    from .patient_tools import add_teleconsult_credits, get_teleconsult_credits

    plan = all_plans_map().get(order["plan_code"], {})
    has_existing_portal = bool(
        conn.execute(
            "SELECT 1 FROM patient_portal_tokens WHERE code = ? AND status = 'active' AND revoked_at IS NULL LIMIT 1",
            (prov["participant_code"],),
        ).fetchone()
    )
    portal_inv = None
    if not has_existing_portal and plan.get("features", {}).get("patient_portal", False):
        portal_inv = issue_access(
            conn,
            code=prov["participant_code"],
            label=f"{order['buyer_name']} Consumer Portal",
            ttl_hours=720,
            actor=order["buyer_email"],
            role="consumer_buyer",
            region_code=order["region_code"],
            allow_consumer_entitlement=True,
        )
    credits_granted = int(plan.get("included_credits", 0))
    inv_row = conn.execute("SELECT line_items_json FROM invoices WHERE invoice_uid = ?", (invoice_uid,)).fetchone()
    if inv_row:
        try:
            items = json.loads(inv_row["line_items_json"] or "[]")
            if any(str(it.get("code", "")).startswith("TOPUP_") for it in items):
                credits_granted = 0
            for it in items:
                if "CARE_PACK_3_VISITS" in str(it.get("code", "")) or "3 Tele-Consult" in str(it.get("item", "")):
                    credits_granted += 3
        except Exception:
            pass
    total_credits = (
        add_teleconsult_credits(conn, prov["participant_code"], credits_granted)
        if credits_granted
        else get_teleconsult_credits(conn, prov["participant_code"])
    )
    if portal_inv:
        conn.execute(
            """INSERT INTO consumer_portal_provisions
               (order_uid, code, portal_token_uid, portal_access_code, portal_pin, teleconsult_credits, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                order["order_uid"],
                prov["participant_code"],
                portal_inv["token_uid"],
                portal_inv["access_code"],
                portal_inv["pin"],
                total_credits,
                ts,
            ),
        )
        prov["portal_access_code"] = portal_inv["access_code"]
        prov["portal_pin"] = portal_inv["pin"]
    prov["teleconsult_credits"] = total_credits
    return prov


def attach_portal_provision_details(conn: sqlite3.Connection, order_dict: dict[str, Any]) -> dict[str, Any]:
    """Enrich an order dict with portal credentials & credits when active."""
    prov = conn.execute(
        "SELECT portal_access_code, portal_pin, teleconsult_credits FROM consumer_portal_provisions WHERE order_uid = ?",
        (order_dict.get("order_uid"),),
    ).fetchone()
    if prov:
        order_dict["portal_access_code"] = prov["portal_access_code"]
        order_dict["portal_pin"] = prov["portal_pin"]
        order_dict["teleconsult_credits"] = prov["teleconsult_credits"]
    return order_dict


def _stripe_payment_methods(payment_method: str, currency: str) -> list[str]:
    cur = currency.upper()
    pm = (payment_method or "stripe_card").lower()
    if pm == "paynow_sg" and cur == "SGD":
        return ["paynow"]
    if pm == "alipay_wechat" and cur in ("CNY", "SGD"):
        return ["alipay", "wechat_pay"]
    return ["card"]


def _create_stripe_checkout_session(
    stripe_key: str,
    order_uid: str,
    invoice_uid: str,
    plan_name: str,
    currency: str,
    total_amount: float,
    buyer_email: str,
    public_base_url: str,
    *,
    payment_method: str = "stripe_card",
    billing_cycle: str = "monthly",
    recurring: bool = False,
) -> tuple[str, str]:
    unit_amount = int(round(total_amount * 100))
    fields: dict[str, str] = {
        "mode": "subscription" if recurring else "payment",
        "customer_email": buyer_email,
        "success_url": f"{public_base_url}/?order={order_uid}&status=success",
        "cancel_url": f"{public_base_url}/?order={order_uid}&status=cancelled",
        "line_items[0][price_data][currency]": currency.lower(),
        "line_items[0][price_data][product_data][name]": f"KHAI — {plan_name}",
        "line_items[0][price_data][unit_amount]": str(unit_amount),
        "line_items[0][quantity]": "1",
        "metadata[invoice_uid]": invoice_uid,
        "metadata[order_uid]": order_uid,
    }
    if recurring:
        fields["line_items[0][price_data][recurring][interval]"] = "year" if billing_cycle == "annual" else "month"
    else:
        for idx, method_type in enumerate(_stripe_payment_methods(payment_method, currency)):
            fields[f"payment_method_types[{idx}]"] = method_type
    form = urllib.parse.urlencode(fields).encode("utf-8")
    stripe_url = "https://api.stripe.com/v1/checkout/sessions"
    if urllib.parse.urlparse(stripe_url).scheme != "https":
        raise ValueError("provider_url_must_be_https")
    req = urllib.request.Request(
        stripe_url,
        data=form,
        headers={
            "Authorization": f"Bearer {stripe_key}",
            "Content-Type": "application/x-www-form-urlencoded",
            # Unique per invoice so gateway retries cannot create duplicate sessions.
            "Idempotency-Key": f"khai-invoice-{invoice_uid}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310
        data = json.loads(resp.read().decode("utf-8"))
        return data["id"], data["url"]


def _create_razorpay_payment_link(
    key_id: str,
    key_secret: str,
    *,
    order_uid: str,
    invoice_uid: str,
    currency: str,
    total_amount: float,
    public_base_url: str,
) -> tuple[str, str]:
    """Create a hosted Razorpay Payment Link for UPI / card / NetBanking checkout."""
    auth_token = base64.b64encode(f"{key_id}:{key_secret}".encode("utf-8")).decode("ascii")
    payload = json.dumps(
        {
            "amount": int(round(total_amount * 100)),
            "currency": currency.upper(),
            "description": f"KHAI — {order_uid}",
            "reference_id": invoice_uid,
            "callback_url": f"{public_base_url}/?order={order_uid}&status=success",
            "notes": {"order_uid": order_uid, "invoice_uid": invoice_uid},
        }
    ).encode("utf-8")
    rz_url = "https://api.razorpay.com/v1/payment_links"
    if urllib.parse.urlparse(rz_url).scheme != "https":
        raise ValueError("provider_url_must_be_https")
    req = urllib.request.Request(
        rz_url,
        data=payload,
        headers={"Authorization": f"Basic {auth_token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310
        data = json.loads(resp.read().decode("utf-8"))
        return str(data["id"]), str(data.get("short_url") or "")


def create_consumer_checkout(
    conn: sqlite3.Connection,
    cfg: dict[str, Any],
    buyer_name: str,
    buyer_email: str,
    plan_code: str,
    billing_cycle: str,
    region_code: str,
    payment_method: str,
    accepted_terms: bool,
    addons: list[str] | None = None,
    *,
    target_participant_code: str | None = None,
) -> dict[str, Any]:
    """Create a consumer or self-serve clinic order, invoice, and gateway checkout session."""
    if not accepted_terms:
        raise ValueError("You must accept the Terms, Privacy Policy, and Non-Medical-Device disclosure.")
    buyer_name = (buyer_name or "").strip()
    buyer_email = (buyer_email or "").strip().lower()
    if len(buyer_name) < 2 or "@" not in buyer_email:
        raise ValueError("Valid buyer_name and buyer_email are required.")

    all_plans = all_plans_map()
    plan_code = (plan_code or "").strip().upper()
    if plan_code not in all_plans:
        raise ValueError(f"Unknown plan_code: {plan_code}")
    plan = all_plans[plan_code]
    cycle = "annual" if (billing_cycle or "").lower() == "annual" else "monthly"
    reg = (region_code or "SG").strip().upper()
    if reg not in CURRENCY_BY_REGION:
        reg = "SG"

    is_topup = bool(target_participant_code)
    pricing = convert_price(plan["monthly_usd"], reg, annual=(cycle == "annual"), local_monthly_map=plan.get("local_monthly"))
    base_sub = 0.0 if (is_topup and addons) else float(pricing["monthly_equivalent"] * (12 if cycle == "annual" else 1))

    cur = CURRENCY_BY_REGION[reg]
    c_addon_map = {a["code"]: a for a in CONSUMER_ADDONS}
    line_items: list[dict[str, Any]] = []
    if base_sub > 0 or not addons:
        line_items.append({"item": f"{plan['name']} ({cycle})", "amount": base_sub})
    addon_total = 0.0
    for code in (addons or []):
        a = c_addon_map.get(str(code).strip().upper())
        if a:
            amt = float(a["local_price"].get(cur["code"], round(a["price_usd"] * cur["rate"])))
            addon_total += amt
            code_tag = f"TOPUP_{a['code']}" if is_topup else a["code"]
            line_items.append({"code": code_tag, "item": a["name"], "amount": amt})

    subtotal = round(base_sub + addon_total, 2)
    tax_amount = round(subtotal * pricing["tax_rate"], 2)
    total_amount = round(subtotal + tax_amount, 2)
    line_items.append({"item": pricing["tax_name"], "amount": tax_amount})

    # 128-bit IDs + a 256-bit per-order capability token: public order polling,
    # receipt downloads, and sandbox confirmation cannot be guessed by ID alone.
    order_uid = f"ORD-{uuid.uuid4().hex.upper()}"
    inv_uid = f"INV-{uuid.uuid4().hex.upper()}"
    sub_uid = f"SUB-{uuid.uuid4().hex.upper()}"
    order_access_token = secrets.token_urlsafe(32)
    ts = now_iso()

    conn.execute(
        """INSERT INTO invoices (invoice_uid, sub_uid, plan_code, billing_cycle, currency, amount, status, line_items_json, issued_by, issued_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            inv_uid,
            sub_uid,
            plan_code,
            cycle,
            pricing["currency"],
            total_amount,
            "paid" if total_amount == 0 else "pending_checkout",
            json.dumps(line_items),
            buyer_email,
            ts,
        ),
    )

    provider_mode = "free" if total_amount == 0 else "sandbox"
    provider_session_id = ""
    checkout_url = ""
    pm = (payment_method or "stripe_card").strip().lower()
    if total_amount > 0:
        if pm == "razorpay_upi" and cfg.get("RAZORPAY_KEY_ID") and cfg.get("RAZORPAY_KEY_SECRET"):
            provider_session_id, checkout_url = _create_razorpay_payment_link(
                cfg["RAZORPAY_KEY_ID"],
                cfg["RAZORPAY_KEY_SECRET"],
                order_uid=order_uid,
                invoice_uid=inv_uid,
                currency=pricing["currency"],
                total_amount=total_amount,
                public_base_url=cfg.get("PUBLIC_BASE_URL", "http://127.0.0.1:8080"),
            )
            provider_mode = "razorpay_live"
        elif pm in ("stripe_card", "paynow_sg", "alipay_wechat") and cfg.get("STRIPE_SECRET_KEY"):
            use_sub = pm == "stripe_card" and base_sub > 0 and not addon_total
            provider_session_id, checkout_url = _create_stripe_checkout_session(
                cfg["STRIPE_SECRET_KEY"],
                order_uid,
                inv_uid,
                plan["name"],
                pricing["currency"],
                total_amount,
                buyer_email,
                cfg.get("PUBLIC_BASE_URL", "http://127.0.0.1:8080"),
                payment_method=pm,
                billing_cycle=cycle,
                recurring=use_sub,
            )
            provider_mode = "stripe_live"

    pre_pcode = target_participant_code.upper() if target_participant_code else ""
    conn.execute(
        """INSERT INTO consumer_orders
           (order_uid, invoice_uid, buyer_name, buyer_email, audience, plan_code, billing_cycle, region_code, currency, subtotal, tax_amount, total_amount, payment_method, provider_mode, provider_session_id, checkout_url, status, participant_code, order_access_token, accepted_terms_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            order_uid,
            inv_uid,
            buyer_name,
            buyer_email,
            plan.get("audience", "consumer"),
            plan_code,
            cycle,
            reg,
            pricing["currency"],
            subtotal,
            tax_amount,
            total_amount,
            pm,
            provider_mode,
            provider_session_id,
            checkout_url,
            "active" if total_amount == 0 else "pending_payment",
            pre_pcode,
            order_access_token,
            ts,
            ts,
        ),
    )

    if total_amount == 0:
        provision_consumer_order_access(conn, inv_uid, paid_at=ts)

    append_audit(
        conn,
        actor=buyer_email,
        role="consumer_buyer",
        action="consumer_checkout_created",
        resource_type="consumer_order",
        resource_id=order_uid,
        region_code=reg,
        detail={"plan_code": plan_code, "cycle": cycle, "total": total_amount, "currency": pricing["currency"], "mode": provider_mode},
    )
    row = dict(conn.execute("SELECT * FROM consumer_orders WHERE order_uid = ?", (order_uid,)).fetchone())
    return attach_portal_provision_details(conn, row)


def create_portal_topup_order(
    conn: sqlite3.Connection,
    cfg: dict[str, Any],
    *,
    code: str,
    kind: str,
    region_code: str,
    payment_method: str = "stripe_card",
) -> dict[str, Any]:
    """Create an in-portal add-on topup order linked directly to an existing patient code."""
    pcode = (code or "").strip().upper()
    if not conn.execute("SELECT 1 FROM patients WHERE code = ?", (pcode,)).fetchone():
        raise KeyError("Patient not found")
    norm_kind = (kind or "credits_3").strip().lower()
    if norm_kind == "credits_3":
        addons = ["CARE_PACK_3_VISITS"]
        plan_code = "CONSUMER_CARE_PRO"
    elif norm_kind == "caregiver_circle":
        addons = ["CAREGIVER_CIRCLE_ADDON"]
        plan_code = "FAMILY_CARE_CIRCLE"
    else:
        raise ValueError("kind must be 'credits_3' or 'caregiver_circle'")
    return create_consumer_checkout(
        conn,
        cfg,
        buyer_name=f"Patient {pcode}",
        buyer_email=f"{pcode.lower()}@portal.khai.local",
        plan_code=plan_code,
        billing_cycle="monthly",
        region_code=region_code,
        payment_method=payment_method,
        accepted_terms=True,
        addons=addons,
        target_participant_code=pcode,
    )


def reconcile_gateway_order(cfg: dict[str, Any], order: dict[str, Any]) -> dict[str, Any]:
    """Read-only gateway status check for a live order. Never settles or writes to DB.

    Settlement remains strictly gated on a verified provider/KHAI webhook (or the
    explicit sandbox-confirm path for sandbox orders).
    """
    mode = str(order.get("provider_mode") or "sandbox")
    session_id = str(order.get("provider_session_id") or "")
    result: dict[str, Any] = {
        "order_uid": order.get("order_uid"),
        "invoice_uid": order.get("invoice_uid"),
        "provider_mode": mode,
        "local_order_status": order.get("status"),
        "remote_checked": False,
        "remote_status": "local_only",
        "settlement_requires_signed_webhook": True,
        "phi_free": True,
    }
    if mode not in ("stripe_live", "razorpay_live"):
        return result
    if not _SESSION_ID_RE.match(session_id):
        raise ValueError("invalid_provider_session_id")
    if mode == "stripe_live":
        key = str(cfg.get("STRIPE_SECRET_KEY") or "")
        if not key:
            raise ValueError("stripe_secret_key_not_configured")
        url = f"https://api.stripe.com/v1/checkout/sessions/{session_id}"
        headers = {"Authorization": f"Bearer {key}"}
        status_fields = ("payment_status", "status")
        amount_fields = ("amount_total", "amount_subtotal")
    else:
        key_id = str(cfg.get("RAZORPAY_KEY_ID") or "")
        key_secret = str(cfg.get("RAZORPAY_KEY_SECRET") or "")
        if not (key_id and key_secret):
            raise ValueError("razorpay_keys_not_configured")
        auth_token = base64.b64encode(f"{key_id}:{key_secret}".encode("utf-8")).decode("ascii")
        url = f"https://api.razorpay.com/v1/payment_links/{session_id}"
        headers = {"Authorization": f"Basic {auth_token}"}
        status_fields = ("status",)
        amount_fields = ("amount",)

    if urllib.parse.urlparse(url).scheme != "https":
        raise ValueError("provider_url_must_be_https")
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310
        data = json.loads(resp.read().decode("utf-8"))
    result["remote_checked"] = True
    result["remote_status"] = next((str(data[k]) for k in status_fields if data.get(k)), "unknown")
    amount, currency = _provider_amount_currency(data)
    result["remote_amount"] = amount
    result["remote_currency"] = currency
    expected_amount = order.get("total_amount")
    expected_currency = order.get("currency")
    result["matches_invoice"] = bool(
        amount is not None
        and expected_amount is not None
        and abs(float(amount) - float(expected_amount)) <= 0.01
        and (not currency or not expected_currency or str(currency).upper() == str(expected_currency).upper())
    )
    return result
