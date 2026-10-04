#!/usr/bin/env python3
"""Validate completion, key configuration, and counter closure for key smoke runs."""

from __future__ import annotations

import argparse
from pathlib import Path
import re


MODES = {
    "baseline": "baseline",
    "unified-trigger": "unified-trigger",
    "t0c-context": "t0c-context",
    "t1a-context": "t1a-context",
    "t1b-context": "t1b-context",
    "t1-context": "t1-context",
    "t2-context": "t2-context",
    "t3-context": "t3-context",
}


def stats(path: Path) -> dict[str, float]:
    values = {}
    prefix = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
    for line in path.read_text(errors="replace").splitlines():
        fields = line.split()
        if len(fields) < 2 or not fields[0].startswith(prefix):
            continue
        try:
            values[fields[0][len(prefix):]] = float(fields[1])
        except ValueError:
            continue
    return values


def validate(root: Path, smoke_marker: str) -> list[str]:
    errors = []
    for directory, mode in MODES.items():
        runs = sorted(root.joinpath(directory).glob("*/pdip/simpoint-*/"))
        if not runs:
            errors.append(f"{directory}: no pdip run found")
            continue
        for run in runs:
            log = run / "gem5.log"
            stat = run / "stats.txt"
            config = run / "config.ini"
            if not log.is_file() or smoke_marker not in log.read_text(errors="replace"):
                errors.append(f"{run}: missing {smoke_marker}")
            if not stat.is_file() or not stat.stat().st_size:
                errors.append(f"{run}: missing nonempty stats.txt")
            if not config.is_file() or f"pdip_key_mode={mode}" not in config.read_text(errors="replace"):
                errors.append(f"{run}: missing pdip_key_mode={mode}")
            values = stats(stat) if stat.is_file() else {}
            lookups = values.get("tableLookups", 0.0)
            hits = values.get("predictorHits", 0.0)
            misses = values.get("predictorMisses", 0.0)
            windows = values.get("pdipWindowHits", 0.0)
            closed = values.get("pdipWindowsClosed", 0.0)
            if abs(hits + misses - lookups) > 0.5:
                errors.append(f"{run}: hits+misses != lookups")
            if abs(windows - hits) > 0.5:
                errors.append(f"{run}: pdipWindowHits != predictorHits")
            if closed > windows + 0.5:
                errors.append(f"{run}: pdipWindowsClosed > pdipWindowHits")
            text = log.read_text(errors="replace") if log.is_file() else ""
            if re.search(r"(?:fatal|panic|assert|timeout)", text, re.IGNORECASE):
                errors.append(f"{run}: fatal/panic/assert/timeout text found")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--marker", default="end of short instruction test")
    args = parser.parse_args()
    errors = validate(args.root, args.marker)
    if errors:
        print("\n".join(errors))
        return 1
    print(f"validated {len(MODES)} key modes below {args.root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
