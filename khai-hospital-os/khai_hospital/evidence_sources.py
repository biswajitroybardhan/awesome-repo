"""Evidence-source validation for G-21/G-26 procurement and jurisdiction packs.

Every ``inspectable_sources`` entry in the frozen matrices must resolve to a real
in-repo file/directory, a registered Flask route, or a real CLI subcommand. This
prevents stale or invented evidence references from reaching buyer drafts.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from .jurisdictions import JURISDICTION_PACKS
from .procurement import REQUIREMENT_MATRIX

_CLI_CMD_RE = re.compile(r'add_parser\(\s*["\']([A-Za-z0-9_-]+)["\']')
_CLI_PREFIX = "python -m khai_hospital.cli "


def cli_commands(root: Path) -> set[str]:
    """Derive available CLI subcommands directly from cli.py (no hardcoded list)."""
    source = (root / "khai_hospital" / "cli.py").read_text(encoding="utf-8")
    return set(_CLI_CMD_RE.findall(source))


def _route_paths(app) -> list[str]:
    return [str(r.rule) for r in app.url_map.iter_rules()]


def _resolve_one(source: str, *, app, root: Path, commands: set[str], routes: list[str]) -> str | None:
    """Return a kind label when the source resolves, otherwise ``None``."""
    raw = str(source or "").strip()
    if not raw:
        return "empty"

    if raw.startswith(_CLI_PREFIX):
        tokens = [t.strip() for t in raw[len(_CLI_PREFIX):].split("|") if t.strip()]
        if tokens and all(t in commands for t in tokens):
            return "cli_command"
        return None

    path = raw[4:].strip() if raw.startswith("GET ") else raw
    if path.startswith("/"):
        if path == "/.well-known/security.txt" and (root / ".well-known" / "security.txt").is_file():
            return "file"
        base = path[:-2] if path.endswith("/*") else path.rstrip("/")
        if any(r == path or r.rstrip("/") == base or r.startswith(base.rstrip("/") + "/") for r in routes):
            return "flask_route"
        return None

    candidates = [
        root / path,
        root / "khai_hospital" / path,
    ]
    # A bare "security.py" refers to khai_hospital/security.py.
    if "/" not in path and path.endswith(".py"):
        candidates.append(root / "khai_hospital" / path)
    if any(c.exists() for c in candidates):
        return "file"
    return None


def validate_sources(
    sources: Iterable[str], *, app, root: Path | str | None = None
) -> dict[str, Any]:
    root = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    commands = cli_commands(root)
    routes = _route_paths(app)
    checked = 0
    kinds: dict[str, int] = {}
    unresolved: list[str] = []
    for src in dict.fromkeys(sources):
        checked += 1
        kind = _resolve_one(src, app=app, root=root, commands=commands, routes=routes)
        if kind is None or kind == "empty":
            unresolved.append(str(src))
        else:
            kinds[kind] = kinds.get(kind, 0) + 1
    return {
        "checked": checked,
        "kinds": kinds,
        "unresolved": sorted(unresolved),
        "cli_command_count": len(commands),
        "route_count": len(routes),
        "phi_free": True,
    }


def validate_all_sources(*, app, root: Path | str | None = None) -> dict[str, Any]:
    """Validate every source cited by G-21 and G-26 frozen content."""
    sources: list[str] = []
    for row in REQUIREMENT_MATRIX:
        sources.extend(row["sources"])
    for pack in JURISDICTION_PACKS.values():
        for topic in pack["topics"]:
            sources.extend(topic["inspectable_sources"])
    result = validate_sources(sources, app=app, root=root)
    result["g21_rows"] = len(REQUIREMENT_MATRIX)
    result["g26_topics"] = sum(len(p["topics"]) for p in JURISDICTION_PACKS.values())
    return result
