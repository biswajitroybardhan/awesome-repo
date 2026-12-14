#!/usr/bin/env python3
"""Stub: generate CycloneDX SBOM."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "components": []}, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote stub SBOM: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
