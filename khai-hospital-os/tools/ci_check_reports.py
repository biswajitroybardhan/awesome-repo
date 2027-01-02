"""Verify CI-generated reports are well-formed, passing and PHI-free.

Usage: python tools/ci_check_reports.py <report-directory>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

FORBIDDEN = ("SGP01", "CHN01", "AUS01", "IND01", "Amoxicillin", "Metformin", "Dr. A. Chen")


def _load(directory: Path, name: str) -> dict:
    return json.loads((directory / name).read_text(encoding="utf-8"))


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python tools/ci_check_reports.py <report-directory>", file=sys.stderr)
        return 2
    d = Path(sys.argv[1])
    errors: list[str] = []

    def check(cond: bool, msg: str) -> None:
        if not cond:
            errors.append(msg)

    poc = _load(d, "poc-report.json")
    check(poc.get("status") == "pass" and poc.get("failed") == 0, "POC harness did not pass")
    check(poc.get("phi_free") is True, "POC report not marked PHI-free")

    conf = _load(d, "conformance-report.json")
    check(conf.get("status") == "pass" and conf.get("failed") == 0, "Conformance fixtures did not pass")
    check(conf.get("phi_free") is True, "Conformance report not marked PHI-free")

    manifest = _load(d, "manifest.json")
    check(manifest.get("file_count", 0) > 50, "Air-gap manifest file count too low")
    check(len(manifest.get("schema_versions", [])) >= 20, "Air-gap manifest missing versioned migrations")
    check(manifest.get("phi_free") is True or manifest.get("external_browser_fetches") == 0,
          "Air-gap manifest not PHI-free / self-only")

    matrix = _load(d, "rfp-matrix.json")
    check(matrix.get("matrix_version") == "rfp-matrix-v1", "Unexpected RFP matrix version")
    check(matrix.get("phi_free") is True and len(matrix.get("rows", [])) == 13, "RFP matrix incomplete")
    check(all(r.get("live_evidence", {}).get("schema_applied_count", 0) >= 20 for r in matrix["rows"]),
          "RFP matrix missing live schema fingerprint")

    jur = _load(d, "jurisdictions-all.json")
    check(jur.get("pack_version") == "jurisdiction-pack-v1", "Unexpected jurisdiction pack version")
    check({r["region_code"] for r in jur.get("regions", [])} == {"CN", "SG", "AU"}, "Jurisdiction regions incomplete")
    check(jur.get("phi_free") is True, "Jurisdiction pack not marked PHI-free")

    ev = _load(d, "evidence-sources.json")
    check(ev.get("unresolved") == [], f"Unresolved evidence sources: {ev.get('unresolved')}")
    check(ev.get("checked", 0) >= 44 and ev.get("phi_free") is True, "Evidence-source report incomplete")
    check(ev.get("n03_criteria") == 13, "Evidence-source report must check all 13 N-03 ACR draft criteria")
    check(ev.get("extra_surfaces", 0) >= 48, "Evidence-source report must check G-24/G-25/N-07 and committee surfaces")

    for name in ("poc-report.json", "conformance-report.json", "manifest.json", "rfp-matrix.json",
                 "rfp-matrix.csv", "jurisdictions-all.json", "jurisdictions-sg.csv", "evidence-sources.json",
                 "acr-draft.json", "counsel-review-summary.json", "committee-evidence.json", "committee-evidence.csv",
                 "go-live-status.json"):
        text = (d / name).read_text(encoding="utf-8")
        for forbidden in FORBIDDEN:
            check(forbidden not in text, f"Potential PHI '{forbidden}' in {name}")
        if name.endswith(".csv"):
            check("\r\n" not in text, f"CRLF line endings in {name}")

    acr = _load(d, "acr-draft.json")
    check(acr.get("conformance_status") == "draft_not_conformance", "ACR draft must not claim conformance")
    check(acr.get("independent_assessment") is False and acr.get("assistive_technology_user_testing") is False, "ACR draft must remain unassessed")
    check(acr.get("readiness_gap", {}).get("status") == "not_yet_evidenced", "ACR draft must keep accessibility gap not_yet_evidenced")

    counsel = _load(d, "counsel-review-summary.json")
    check(counsel.get("reviewed_scopes") == 0, "Default counsel-review state must be not reviewed")

    committee = _load(d, "committee-evidence.json")
    csum = committee.get("summary", {})
    check(csum.get("phi_free") is True and committee.get("evidence", {}).get("phi_free") is True,
          "Committee evidence report not marked PHI-free")

    golive = _load(d, "go-live-status.json")
    check(golive.get("kind") == "khai_go_live_status_v1", "Unexpected go-live status kind")
    check(golive.get("phi_free") is True, "Go-live status not marked PHI-free")
    check(isinstance(golive.get("readiness", {}).get("score", {}).get("total"), int), "Go-live readiness score missing")
    check("dr_drill" in golive and "webhooks" in golive and "security_txt" in golive, "Go-live status incomplete")
    check(csum.get("constitution_status") == "not_constituted" and csum.get("committees") == 0,
          "Default committee state must be not_constituted (no seeded committees)")
    check(csum.get("hospital_constituted_committee_verified") is False
          and csum.get("independent_committee_accreditation") is False
          and csum.get("regulatory_clearance") is False
          and csum.get("clinical_actions_executed") == 0,
          "Committee summary must never claim hospital constitution, accreditation, clearance or clinical execution")

    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "checked_reports": 13, "phi_free": True}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
