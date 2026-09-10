#!/usr/bin/env python3
"""Run the Primary-BTB capacity quick-point comparison.

The SimpleBTB is 8-way and supports arbitrary set counts.  This experiment
compares the 8192-entry baseline, an exact 8704-entry (1088-set) Primary BTB,
the next 16384-entry Primary BTB, and the existing victim/FEC alternatives.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "util/prefetch_reproduction/run_prefetchers.py"
QUICK_POINTS = ROOT / (
    "results/prefetch_reproduction/fec-btb-demand-touch-quick/quick-points.csv"
)
RESULT_ROOT = ROOT / "results/prefetch_reproduction"


def run(args: list[str]) -> None:
    command = [sys.executable, str(RUNNER), *args]
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--timeout", type=int, default=12000)
    parser.add_argument("--quick-points", type=Path, default=QUICK_POINTS)
    parser.add_argument(
        "--policy", choices=("all-direct", "direct-uncond-call", "optimized"),
        default="direct-uncond-call",
    )
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()

    common = [
        "--config", "pdip",
        "--quick-points", str(args.quick_points),
        "--jobs", str(args.jobs),
        "--timeout", str(args.timeout),
    ]
    experiments = [
        ("primary-btb-8192-quick", ["--btb-entries", "8192"]),
        ("primary-btb-8704-quick", ["--btb-entries", "8704"]),
        ("primary-btb-16384-quick", ["--btb-entries", "16384"]),
        ("primary-btb-8192-victim-btb-512-quick",
         ["--btb-entries", "8192", "--victim-btb-entries", "512"]),
        (
            "primary-btb-8192-fec-btb-512-quick",
            [
                "--btb-entries", "8192",
                "--fec-btb",
                "--fec-btb-entries", "512",
                "--fec-btb-branch-policy", args.policy,
            ],
        ),
    ]
    for name, extra in experiments:
        output = RESULT_ROOT / name
        if args.skip_existing and (output / "quick-points.csv").is_file():
            print(f"skip existing {output}")
            continue
        run([*common, *extra, "--out", str(output)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
