"""N-09 — CI rail validator for synthetic, PHI-free conformance fixtures.

Validates structural handling of published fixtures only. Passing does not
constitute standards conformance certification, terminology-server validation,
or evidence of live interoperability.

Usage:
    python tools/validate_conformance_fixtures.py [--fixtures conformance/fixtures] [--json report.json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from khai_hospital.interoperability import build_hl7_ack, decode_hl7_bytes, validate_fhir_rail  # noqa: E402

DEFAULT_FIXTURES = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "conformance", "fixtures"
)

NOTICE = (
    "Structural validation of synthetic fixtures only; no PHI, no patient-derived payloads. "
    "Not US Core STU 6.1 / SMART / ABDM / DICOMweb conformance certification, not "
    "terminology-server validation, and not evidence of live hospital interoperability."
)


def _check_fhir(path: str, region: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        bundle = json.load(fh)
    rail = validate_fhir_rail(bundle, region)
    rtypes = [((e.get("resource") or {}).get("resourceType")) for e in (bundle.get("entry") or [])]
    checks = {
        "rail_checks": rail["checks"],
        "expected_resources_present": {"Patient", "Consent", "Provenance", "Observation"}.issubset(rtypes),
        "region_code_matches": rail["region_code"] == region,
    }
    return {"valid": bool(rail["valid"] and all(checks.values())), "checks": checks}


def _check_hl7(path: str) -> dict[str, Any]:
    with open(path, "rb") as fh:
        decoded = decode_hl7_bytes(fh.read())
    segments = [s for s in re.split(r"[\r\n]+", decoded) if s]
    msh = segments[0].split("|") if segments else []
    ack = build_hl7_ack(msh[9] if len(msh) > 9 else "SYNTH")
    checks = {
        "starts_with_msh": bool(segments and segments[0].startswith("MSH|")),
        "message_type_oru_r01": bool(segments and "|ORU^R01|" in segments[0]),
        "has_pid": any(s.startswith("PID|") for s in segments),
        "has_obx": any(s.startswith("OBX|") for s in segments),
        "ack_generated": "MSA|AA|" in ack,
    }
    return {"valid": all(checks.values()), "checks": checks}


def _check_dicomweb(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    studies = payload.get("studies") or []
    checks = {
        "has_studies": isinstance(studies, list) and len(studies) > 0,
        "study_uid_tag": all("0020000D" in s for s in studies),
        "modality_tag": all("00080060" in s for s in studies),
        "synthetic_patient_id_only": all(
            "SYNTH-" in str(s.get("00100020", {}).get("Value", [""])[0]) for s in studies
        ),
    }
    return {"valid": all(checks.values()), "checks": checks}


def run_fixture_validation(fixtures_dir: str = DEFAULT_FIXTURES) -> dict[str, Any]:
    plan = [
        ("fhir_r4_bundle_sg.json", "fhir_sg", lambda p: _check_fhir(p, "SG")),
        ("fhir_r4_bundle_in.json", "fhir_in", lambda p: _check_fhir(p, "IN")),
        ("hl7v2_oru_synthetic.hl7", "hl7v2", _check_hl7),
        ("dicomweb_qido_synthetic.json", "dicomweb_qido", _check_dicomweb),
    ]
    results = []
    for filename, surface, runner in plan:
        path = os.path.join(fixtures_dir, filename)
        entry: dict[str, Any] = {"fixture": filename, "surface": surface}
        try:
            entry.update(runner(path))
            entry["result"] = "pass" if entry["valid"] else "fail"
        except Exception as exc:  # noqa: BLE001 - report stays PHI-free
            entry["result"] = "fail"
            entry["valid"] = False
            entry["error_class"] = type(exc).__name__
        results.append(entry)
    passed = sum(1 for r in results if r["result"] == "pass")
    return {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "status": "pass" if passed == len(results) else "fail",
        "passed": passed,
        "failed": len(results) - passed,
        "phi_free": True,
        "notice": NOTICE,
        "fixtures": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate synthetic conformance fixtures")
    parser.add_argument("--fixtures", default=DEFAULT_FIXTURES)
    parser.add_argument("--json", help="Write the PHI-free JSON report to this path")
    args = parser.parse_args()
    report = run_fixture_validation(args.fixtures)
    text = json.dumps(report, indent=2)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(text)
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
