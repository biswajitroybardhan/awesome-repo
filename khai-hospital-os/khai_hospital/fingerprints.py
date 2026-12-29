"""PHI-free build and configuration fingerprints for procurement evidence exports.

A fingerprint lets a buyer correlate a generated RFP matrix / jurisdiction pack
with the exact local build and non-secret configuration that produced it. It is
a deterministic content digest, **not** a signed release attestation, code
signing, independent assurance, or a clinical/regulatory certification.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .db import get_schema_status, now_iso

BUILD_GLOBS = (
    "khai_hospital/*.py",
    "static/**/*",
    "deploy/**/*",
    "requirements.txt",
    "Dockerfile",
    "docker-compose.yml",
    "wsgi.py",
    "run.py",
)
IGNORED_PARTS = frozenset({"__pycache__", ".venv", "data", ".git", "node_modules"})

# Explicitly non-secret configuration keys only. Never hash credentials, keys,
# tokens, paths containing site identifiers, or any clinical/patient data.
CONFIG_KEYS = (
    "APP_NAME",
    "VERSION",
    "ENV",
    "DEFAULT_REGION",
    "SHADOW_MODE",
    "COEP_ENABLED",
    "HSTS_ENABLED",
    "CORS_ALLOWED_ORIGINS",
    "RATE_LIMIT_DEFAULT",
    "NUTRITION_ENABLED",
    "PRESCRIPTION_REVIEW_ENABLED",
    "ABDM_ENABLED",
    "DR_RPO_MINUTES",
    "DR_RTO_MINUTES",
    "SECURITY_CONTACT_PRESENT",
    "PUBLIC_BASE_URL_PRESENT",
)

NOTE = (
    "Deterministic PHI-free build/config/schema digest for evidence correlation. "
    "Not a signed release attestation, code signing, independent assurance, "
    "regulatory approval, or clinical validation."
)


def _iter_build_files(root: Path):
    seen: set[Path] = set()
    for pattern in BUILD_GLOBS:
        for path in sorted(root.glob(pattern)):
            resolved = path.resolve()
            if not path.is_file() or resolved in seen:
                continue
            if IGNORED_PARTS.intersection(path.relative_to(root).parts):
                continue
            seen.add(resolved)
            yield path


def build_source_digest(root: Path | str | None = None) -> dict[str, Any]:
    root = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    count = 0
    for path in _iter_build_files(root):
        rel = path.relative_to(root).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(hashlib.sha256(path.read_bytes()).hexdigest().encode("ascii"))
        h.update(b"\n")
        count += 1
    return {"build_sha256": h.hexdigest(), "file_count": count}


def config_digest(cfg: dict[str, Any]) -> str:
    safe: dict[str, Any] = {}
    for key in CONFIG_KEYS:
        val = cfg.get(key)
        if key in ("SECURITY_CONTACT_PRESENT", "PUBLIC_BASE_URL_PRESENT"):
            continue
        if key == "CORS_ALLOWED_ORIGINS":
            safe[key] = len(val or [])
        elif key in ("DR_RPO_MINUTES", "DR_RTO_MINUTES", "RATE_LIMIT_DEFAULT"):
            safe[key] = bool(val)
        else:
            safe[key] = bool(val) if isinstance(val, bool) else (str(val).strip() if val is not None else "")
    safe["SECURITY_CONTACT_PRESENT"] = bool(str(cfg.get("SECURITY_CONTACT") or "").strip())
    safe["PUBLIC_BASE_URL_PRESENT"] = bool(str(cfg.get("PUBLIC_BASE_URL") or "").strip())
    canonical = json.dumps(safe, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_fingerprint(
    cfg: dict[str, Any], conn=None, *, root: Path | str | None = None
) -> dict[str, Any]:
    """Combine source digest, non-secret config digest and schema state."""
    src = build_source_digest(root)
    schema = get_schema_status(conn) if conn is not None else None
    return {
        "build_sha256": src["build_sha256"],
        "source_file_count": src["file_count"],
        "config_sha256": config_digest(cfg),
        "schema_current_version": schema["current_version"] if schema else None,
        "schema_applied_count": schema["applied_count"] if schema else None,
        "generated_at": now_iso(),
        "phi_free": True,
        "note": NOTE,
    }
