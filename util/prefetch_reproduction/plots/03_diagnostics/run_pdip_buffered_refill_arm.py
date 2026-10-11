#!/usr/bin/env python3
"""Run one frozen PDIP buffered-refill arm under run_experiment.sh."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--arm", choices=("t0", "buffer-on"), required=True)
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--timeout", type=int, default=24000)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.jobs <= 16 or args.timeout <= 0:
        parser.error("jobs must be 1..16 and timeout must be positive")
    root = args.root.resolve()
    manifest = json.loads((root / "provenance.json").read_text())
    for relative, expected in manifest["frozen_sha256"].items():
        if digest(root / relative) != expected:
            raise ValueError("frozen artifact changed: " + relative)
    # Large external disk/checkpoint files are shared by both arms. Their full
    # SHA256 values are recorded at preparation; identity/size/time checks
    # refuse changed inputs at launch without rereading tens of GB per arm.
    for record in manifest["external_inputs"]:
        path = Path(record["path"])
        stat = path.stat()
        identity = [stat.st_dev, stat.st_ino, stat.st_size,
                    stat.st_mtime_ns, stat.st_ctime_ns]
        if identity != record["identity"]:
            raise ValueError("external workload input changed: " + str(path))
    arm_root = root / args.arm
    if not args.dry_run:
        sys.path.insert(0, str(root / "runner"))
        import run_experiment
        run_experiment.require_preflight(arm_root)
        status = json.loads((arm_root / "run-status.json").read_text())
        if status["state"] not in ("starting", "running"):
            raise ValueError("formal execution requires an active outer wrapper")
    env = {**os.environ,
           "PDIP_REPO_ROOT": manifest["repository"],
           "PDIP_GEM5_BIN": str(root / "binary/gem5.fast"),
           "PDIP_GEM5_CONFIG": str(root / "configuration/svr-simpoint-run-x86.py"),
           "PDIP_CKPT_ROOT": manifest["checkpoint_root"],
           "PDIP_BENCH_ROOT": manifest["bench_root"]}
    command = [sys.executable, str(root / "runner/run_prefetchers.py"),
               "--checkpoint-kind", "simpoint", "--config", "pdip",
               "--pdip-profile", "baseline" if args.arm == "t0" else "buffered-trigger",
               "--pdip-key-mode", "unified-trigger",
               "--quick-points", str(root / "inputs/quick-points.csv"),
               "--btb-entries", "8192", "--jobs", str(args.jobs),
               "--timeout", str(args.timeout), "--warmup-insts", "10000000",
               "--measurement-insts", "100000000", "--out", str(arm_root / "formal")]
    if args.dry_run:
        command.append("--dry-run")
    else:
        (arm_root / "runner-command.json").write_text(json.dumps(command, indent=2) + "\n")
    return subprocess.call(command, cwd=manifest["repository"], env=env)


if __name__ == "__main__":
    raise SystemExit(main())
