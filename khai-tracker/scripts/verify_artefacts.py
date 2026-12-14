#!/usr/bin/env python3
"""Stub: artefact verification checks."""
from __future__ import annotations

import argparse


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args()
    print("verify_artefacts: stub (no checks run)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
