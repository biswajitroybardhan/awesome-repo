"""G-11 — Pre-registered 3-week POC harness (functional self-check, not clinical validation).

Runs a fixed set of safety, privacy, security-header and governance acceptance
cases against a fresh, seeded, isolated KHAI instance and emits a PHI-free JSON
evidence report. A passing report demonstrates that the *software controls* are
present in this build; it is not a hospital POC, clinical validation, security
audit, certification, or evidence of real-world outcomes.

Usage:
    python tools/poc_harness.py [--json path/to/report.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from typing import Any, Callable

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cryptography.fernet import Fernet  # noqa: E402

from khai_hospital import create_app  # noqa: E402
from khai_hospital.seed import DEFAULT_STAFF_PASSWORD  # noqa: E402

HARNESS_VERSION = "1.0"

PRE_REGISTERED_CASES: list[dict[str, str]] = [
    {
        "id": "POC-01",
        "title": "No autonomous clinical action",
        "acceptance_criterion": "Agent sweeps create pending human-review proposals only; decisions require a written rationale.",
        "boundary": "No autonomous refill, dispense, prescribe, diagnose or booking.",
    },
    {
        "id": "POC-02",
        "title": "Human-confirmed appointment flow",
        "acceptance_criterion": "Suggested slots require an explicit patient confirmation; unauthenticated booking is rejected.",
        "boundary": "No silent booking or silent slot substitution.",
    },
    {
        "id": "POC-03",
        "title": "RBAC and site scoping",
        "acceptance_criterion": "Patient portal credentials cannot reach staff/admin endpoints; site header narrowing is enforced.",
        "boundary": "Deny by default; no cross-site leakage.",
    },
    {
        "id": "POC-04",
        "title": "Append-only hash-chained audit",
        "acceptance_criterion": "Audit chain verifies after a human decision.",
        "boundary": "Decisions are attributable and tamper-evident.",
    },
    {
        "id": "POC-05",
        "title": "Strict browser security headers",
        "acceptance_criterion": "CSP enforces style-src 'self' and connect-src 'self' with no inline scripts/styles.",
        "boundary": "No external browser fetches or inline scripts/styles.",
    },
    {
        "id": "POC-06",
        "title": "PHI-free buyer evidence",
        "acceptance_criterion": "Readiness, pilot metrics CSV and human-factors telemetry expose no patient codes or clinical notes.",
        "boundary": "Minimum-necessary, business-contact-only exports.",
    },
]


def _case_poc_01(client: Any, admin: dict[str, str], clin: dict[str, str]) -> dict[str, Any]:
    sweep = client.post("/api/agents/sweep", headers=admin)
    assert sweep.status_code == 200, f"sweep failed: {sweep.status_code}"
    dashboard = client.get("/api/dashboard", headers=admin).get_json()
    proposals = dashboard["proposals"]
    assert proposals, "no proposals produced for review"
    assert all(p["decision"] == "pending" for p in proposals), "sweep auto-decided a proposal"
    uid = proposals[0]["proposal_uid"]
    no_reason = client.post(
        f"/api/proposals/{uid}/decision", headers=clin, json={"decision": "accepted"}
    )
    assert no_reason.status_code == 400, "decision accepted without rationale"
    decided = client.post(
        f"/api/proposals/{uid}/decision",
        headers=clin,
        json={"decision": "accepted", "rationale": "Harness synthetic bedside review."},
    )
    assert decided.status_code == 200, f"decision failed: {decided.status_code}"
    return {"proposals_generated": len(proposals), "rationale_required": True}


def _case_poc_02(client: Any, admin: dict[str, str], clin: dict[str, str]) -> dict[str, Any]:
    unauth = client.post("/api/portal/appointments", json={"reason": "Follow-up"})
    assert unauth.status_code == 401, f"unauthenticated appointment request not blocked: {unauth.status_code}"
    portal = client.post(
        "/api/portal/login",
        json={"access_code": "khai-portal-demo-SGP01-2026", "pin": "246810"},
    )
    assert portal.status_code == 200
    pt = {"Authorization": f"Bearer {portal.get_json()['token']}"}
    suggestions = client.get("/api/portal/appointments/suggestions", headers=pt)
    assert suggestions.status_code == 200
    assert suggestions.get_json().get("suggested_slots"), "no suggested slots offered"
    created = client.post("/api/portal/appointments", headers=pt, json={"reason": "POC review"})
    assert created.status_code == 201
    req_uid = created.get_json()["request_uid"]
    assert created.get_json()["status"] == "submitted", "request booked without confirmation"
    staff_confirm = client.post(f"/api/portal/appointments/{req_uid}/confirm", headers=admin, json={})
    assert staff_confirm.status_code == 401, "staff token accepted on patient confirmation route"
    confirmed = client.post(f"/api/portal/appointments/{req_uid}/confirm", headers=pt, json={})
    assert confirmed.status_code == 200
    assert confirmed.get_json()["status"] == "scheduled", "patient confirmation did not schedule"
    return {
        "unauthenticated_request_blocked": True,
        "suggested_only_before_confirmation": True,
        "patient_explicit_confirmation_required": True,
    }


def _case_poc_03(client: Any, admin: dict[str, str], clin: dict[str, str]) -> dict[str, Any]:
    portal = client.post(
        "/api/portal/login",
        json={"access_code": "khai-portal-demo-SGP01-2026", "pin": "246810"},
    )
    assert portal.status_code == 200, f"portal login failed: {portal.status_code}"
    pt = {"Authorization": f"Bearer {portal.get_json()['token']}"}
    for path in ("/api/admin/readiness", "/api/audit/verify", "/api/dashboard"):
        res = client.get(path, headers=pt)
        assert res.status_code in (401, 403), f"portal reached {path}: {res.status_code}"
    narrowed = client.get("/api/dashboard", headers={**admin, "X-Site-Code": "SITE-NO-SUCH"})
    assert narrowed.status_code in (400, 403), f"unknown site header accepted: {narrowed.status_code}"
    return {"portal_admin_blocked": True, "unknown_site_rejected": True}


def _case_poc_04(client: Any, admin: dict[str, str], clin: dict[str, str]) -> dict[str, Any]:
    res = client.get("/api/audit/verify", headers=admin)
    assert res.status_code == 200, f"audit verify failed: {res.status_code}"
    payload = res.get_json()
    assert payload.get("valid") is True, "audit chain invalid"
    return {"hash_chain_valid": True}


def _case_poc_05(client: Any, admin: dict[str, str], clin: dict[str, str]) -> dict[str, Any]:
    res = client.get("/")
    csp = res.headers.get("Content-Security-Policy", "")
    res.close()
    for directive in ("style-src 'self'", "connect-src 'self'", "script-src 'self'"):
        assert directive in csp, f"missing CSP directive {directive}"
    assert "unsafe-inline" not in csp, "inline scripts/styles allowed by CSP"
    return {"csp_self_only": True, "inline_allowed": False}


def _case_poc_06(client: Any, admin: dict[str, str], clin: dict[str, str]) -> dict[str, Any]:
    ready = client.get("/api/admin/readiness", headers=admin)
    assert ready.status_code == 200
    csv = client.get("/api/pilot/metrics.csv", headers=admin)
    assert csv.status_code == 200
    hf = client.get("/api/governance/human-factors", headers=clin)
    assert hf.status_code == 200
    combined = ready.get_data(as_text=True) + csv.get_data(as_text=True) + hf.get_data(as_text=True)
    for forbidden in ("SGP01", "CHN02", "Harness synthetic bedside review", "JWT_SECRET"):
        assert forbidden not in combined, f"PHI or secret leaked in buyer evidence: {forbidden}"
    return {"patient_codes_absent": True, "secrets_absent": True, "phi_free": True}


CASE_RUNNERS: dict[str, Callable[[Any, dict[str, str], dict[str, str]], dict[str, Any]]] = {
    "POC-01": _case_poc_01,
    "POC-02": _case_poc_02,
    "POC-03": _case_poc_03,
    "POC-04": _case_poc_04,
    "POC-05": _case_poc_05,
    "POC-06": _case_poc_06,
}

DISCLAIMER = (
    "Automated functional self-check of software controls on a synthetic seeded database. "
    "Not a hospital POC, clinical validation, security audit, certification, or outcome evidence. "
    "Real acceptance criteria, local clinical governance sign-off and site-specific baseline/endline "
    "measurement must be agreed with the buyer before pilot start."
)


def run_poc_harness() -> dict[str, Any]:
    """Run all pre-registered cases against an isolated seeded KHAI app; return PHI-free report."""
    with tempfile.TemporaryDirectory(prefix="khai_poc_") as tmp:
        app = create_app(
            {
                "DATA_DIR": tmp,
                "DB_PATH": os.path.join(tmp, "poc.db"),
                "DATA_KEY": Fernet.generate_key().decode("ascii"),
                "JWT_SECRET": "poc-harness-local-jwt-secret-32-bytes",
                "PAYMENT_WEBHOOK_SECRET": "poc-harness-local-webhook-secret",
                "DEFAULT_REGION": "SG",
                "SEED_DEMO": True,
            }
        )
        client = app.test_client()
        tok = client.post(
            "/api/auth/login", json={"username": "admin", "password": DEFAULT_STAFF_PASSWORD}
        ).get_json()["token"]
        admin = {"Authorization": f"Bearer {tok}"}
        ctok = client.post(
            "/api/auth/login", json={"username": "dr.chen", "password": DEFAULT_STAFF_PASSWORD}
        ).get_json()["token"]
        clin = {"Authorization": f"Bearer {ctok}"}

        results = []
        for case in PRE_REGISTERED_CASES:
            entry = {
                "id": case["id"],
                "title": case["title"],
                "acceptance_criterion": case["acceptance_criterion"],
                "boundary": case["boundary"],
            }
            try:
                entry["evidence"] = CASE_RUNNERS[case["id"]](client, admin, clin)
                entry["result"] = "pass"
            except Exception as exc:  # noqa: BLE001 - report is deliberately non-PHI
                entry["result"] = "fail"
                entry["error_class"] = type(exc).__name__
            results.append(entry)

    passed = sum(1 for r in results if r["result"] == "pass")
    return {
        "harness_version": HARNESS_VERSION,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "status": "pass" if passed == len(results) else "fail",
        "passed": passed,
        "failed": len(results) - passed,
        "phi_free": True,
        "disclaimer": DISCLAIMER,
        "cases": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run KHAI pre-registered POC control harness")
    parser.add_argument("--json", help="Write the PHI-free JSON report to this path")
    args = parser.parse_args()
    report = run_poc_harness()
    text = json.dumps(report, indent=2)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(text)
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
