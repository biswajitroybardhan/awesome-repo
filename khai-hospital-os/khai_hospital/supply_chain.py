"""Supply-chain evidence helpers (SBOM / vulnerability disclosure support).

The SBOM emitted here is a *runtime dependency inventory* derived from
requirements.txt and the installed package metadata available in the current
environment. It is intentionally dependency-light (no new third-party package)
and suitable for CRA/NIS2 procurement evidence as a baseline artefact.

It does NOT include OS packages or container base-image layers. For container
deployments, generate an image SBOM separately (e.g. Syft/Trivy) and attach it
to the same release record.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from importlib import metadata as importlib_metadata


_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9_.\-]*)")


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _normalize_name(name: str) -> str:
    return re.sub(r"[\s\-_.]+", "-", name).lower().strip("-").strip()

def _python_version() -> str:
    return ".".join(str(x) for x in sys.version_info[:3])



def parse_requirements(path: Path) -> list[dict[str, str]]:
    """Parse a minimal requirements.txt (name + specifier/comment)."""
    reqs: list[dict[str, str]] = []
    if not path.exists():
        return reqs
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        # strip inline comment
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = _NAME_RE.match(line)
        if not m:
            continue
        name = m.group(1)
        spec = line[len(name) :].strip()
        reqs.append({"name": name, "specifier": spec})
    return reqs


def _installed_version(name: str) -> str:
    try:
        return importlib_metadata.version(name)
    except Exception:
        # Try normalised name variants.
        try:
            return importlib_metadata.version(_normalize_name(name))
        except Exception:
            return ""


def _purl(name: str, version: str) -> str:
    norm = _normalize_name(name)
    if version:
        return f"pkg:pypi/{norm}@{version}"
    return f"pkg:pypi/{norm}"


def _license_for(name: str) -> str:
    try:
        meta = importlib_metadata.metadata(name)
    except Exception:
        return ""
    # Prefer License-Expression (PEP 639) then License, then classifiers.
    lic = (meta.get("License-Expression") or "").strip()
    if not lic:
        lic = (meta.get("License") or "").strip()
        if lic.lower() in {"", "unknown"}:
            lic = ""
    if not lic:
        classifiers = [c for c in (meta.get_all("Classifier") or []) if c.startswith("License ::")]
        if classifiers:
            lic = classifiers[-1].split("::")[-1].strip()
    return lic


def build_sbom(
    *,
    requirements_path: Path,
    app_name: str,
    app_version: str,
    notes: str = "",
) -> dict[str, Any]:
    """Build a CycloneDX 1.5 JSON SBOM for declared Python runtime deps."""
    reqs = parse_requirements(requirements_path)
    components: list[dict[str, Any]] = []
    unknown_versions = 0
    for req in reqs:
        name = req["name"]
        version = _installed_version(name)
        if not version:
            unknown_versions += 1
        component: dict[str, Any] = {
            "type": "library",
            "name": _normalize_name(name),
            "version": version or "UNKNOWN",
            "purl": _purl(name, version),
            "bom-ref": _purl(name, version),
            "properties": [
                {"name": "khai:declared_specifier", "value": req.get("specifier", "")},
                {"name": "khai:declared_name", "value": name},
            ],
        }
        if not version:
            component["properties"].append(
                {"name": "khai:version_note", "value": "not installed in the generation environment; declared specifier only"}
            )
        lic = _license_for(name)
        if lic:
            component["licenses"] = [{"license": {"name": lic}}]
        components.append(component)

    requirements_found = requirements_path.exists()
    incomplete = (not requirements_found) or len(components) == 0 or unknown_versions > 0
    bom: dict[str, Any] = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": _now_iso(),
            "component": {
                "type": "application",
                "name": _normalize_name(app_name),
                "version": app_version,
                "bom-ref": f"pkg:generic/{_normalize_name(app_name)}@{app_version}",
            },
            "tools": {
                "components": [
                    {
                        "type": "application",
                        "name": "khai-hospital-os-sbom-generator",
                        "version": app_version,
                        "description": "Built-in dependency inventory generator (no third-party SBOM tool required).",
                    }
                ]
            },
            "properties": [
                {"name": "khai:sbom_scope", "value": "python-runtime-dependencies"},
                {"name": "khai:requirements_file", "value": str(requirements_path.name)},
                {"name": "khai:requirements_found", "value": "true" if requirements_found else "false"},
                {"name": "khai:components_declared", "value": str(len(components))},
                {"name": "khai:components_unknown_version", "value": str(unknown_versions)},
                {"name": "khai:sbom_incomplete", "value": "true" if incomplete else "false"},
                {"name": "khai:python_version", "value": _python_version()},
            ],
        },
        "components": components,
    }
    if notes:
        bom["metadata"]["properties"].append({"name": "khai:notes", "value": notes})
    return bom


def sbom_to_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, sort_keys=False) + "\n"
