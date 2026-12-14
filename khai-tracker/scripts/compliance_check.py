#!/usr/bin/env python3
"""Stub: compliance gate (checks required docs exist)."""
from __future__ import annotations

import argparse
from pathlib import Path


REQUIRED = [
    "packages/compliance/34-intended-use-classification.md",
    "packages/compliance/35-feature-governance.md",
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    missing = [p for p in REQUIRED if not (root / p).exists()]
    if missing:
        print("Missing compliance docs:")
        for m in missing:
            print(f"- {m}")
        return 2
    print("compliance_check: required docs present (stub)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
