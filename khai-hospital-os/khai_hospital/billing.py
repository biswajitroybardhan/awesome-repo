"""B2B hospital licensing plans, regional pricing, entitlements, and invoice ledger.

Ethical monetization model: revenue is generated strictly from B2B hospital/clinic
subscriptions, legacy integration engineering, and enterprise support SLAs — never
from selling patient health records or displaying advertising.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import uuid
from typing import Any

from .db import now_iso
from .security import append_audit

CURRENCY_BY_REGION: dict[str, dict[str, Any]] = {
    "US": {"code": "USD", "symbol": "$", "rate": 1.0},
    "SG": {"code": "SGD", "symbol": "S$", "rate": 1.34},
    "AU": {"code": "AUD", "symbol": "A$", "rate": 1.52},
    "CN": {"code": "CNY", "symbol": "¥", "rate": 7.20},
    "IN": {"code": "INR", "symbol": "₹", "rate": 84.0},
    "EU": {"code": "EUR", "symbol": "€", "rate": 0.93},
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
            "fhir_everything": True,
            "closed_loop_meds": False,
            "hl7_bridge": False,
            "mdt_orchestrator": False,
            "internet_hospital": False,
            "prometheus_metrics": False,
        },
        "highlights": [
            "Up to 250 active patients & 3 staff seats",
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
            "fhir_everything": True,
            "closed_loop_meds": True,
            "hl7_bridge": True,
            "mdt_orchestrator": False,
            "internet_hospital": True,
            "prometheus_metrics": False,
        },
        "highlights": [
            "Up to 2,500 active patients & 25 staff seats",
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
            "fhir_everything": True,
            "closed_loop_meds": True,
            "hl7_bridge": True,
            "mdt_orchestrator": True,
            "internet_hospital": True,
            "prometheus_metrics": True,
        },
        "highlights": [
            "Up to 25,000 active patients & 500 staff seats",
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
            "fhir_everything": True,
            "closed_loop_meds": True,
            "hl7_bridge": True,
            "mdt_orchestrator": True,
            "internet_hospital": True,
            "prometheus_metrics": True,
        },
        "highlights": [
            "Unlimited-scale cluster federation & sovereign VPC / on-prem",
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


def convert_price(usd_amount: float, region_code: str, annual: bool = False) -> dict[str, Any]:
    cur = CURRENCY_BY_REGION.get((region_code or "US").upper(), CURRENCY_BY_REGION["US"])
    base = usd_amount * (0.85 if annual else 1.0)
    converted = round(base * cur["rate"])
    return {
        "currency": cur["code"],
        "symbol": cur["symbol"],
        "monthly_equivalent": converted,
        "annual_total": converted * 12 if annual else converted * 12,
        "formatted": f"{cur['symbol']}{converted:,}/mo" if usd_amount > 0 else f"{cur['symbol']}0/mo",
    }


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


def process_payment_webhook(
    conn: sqlite3.Connection,
    raw_body: bytes,
    signature: str,
    webhook_secret: str,
) -> dict[str, Any]:
    """Verify HMAC signature, deduplicate event_id, settle invoice, and activate subscription."""
    if not verify_webhook_signature(raw_body, signature, webhook_secret):
        raise PermissionError("Invalid webhook signature")

    payload = json.loads(raw_body.decode("utf-8"))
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

    ts = now_iso()
    conn.execute(
        """INSERT INTO payment_events (event_id, provider, invoice_uid, status, amount, currency, received_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (event_id, provider, invoice_uid, event_type, inv["amount"], inv["currency"], ts),
    )

    if event_type in ("payment.succeeded", "invoice.paid"):
        conn.execute("UPDATE invoices SET status = 'paid', paid_at = ? WHERE invoice_uid = ?", (ts, invoice_uid))
        conn.execute("UPDATE subscriptions SET status = 'active_paid', updated_at = ? WHERE sub_uid = ?", (ts, inv["sub_uid"]))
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
    return {"ok": True, "idempotent_replay": False, "event_id": event_id, "invoice_uid": invoice_uid, "status": "paid"}
