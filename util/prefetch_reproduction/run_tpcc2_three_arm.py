#!/usr/bin/env python3
"""Freeze and run TPCC2 SID2 with FDIP, FDIP+PDIP T0 and FDIP+CRFT."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import threading
import time

from pdip_baseline import BASELINE_KEY, BASELINE_PROFILE, sha256_file
from common import GEM5_ROOT, _workload_input, checkpoint_directory, simpoint_directory


REPO = GEM5_ROOT
WORKLOAD = "benchbase-tpcc2.no_security_features"
CONFIG_KEY = "benchbase-tpcc"
SID = 2
ARMS = ("fdip", "pdip", "crft")
STOP = threading.Event()
LOCK = threading.Lock()
ACTIVE: dict[int, subprocess.Popen] = {}


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def prepare(root):
    if root.exists():
        raise ValueError(f"refusing to overwrite existing experiment: {root}")
    root.mkdir(parents=True)
    for directory in ("binary", "runtime", "inputs", "evidence"):
        (root / directory).mkdir()
    shutil.copy2(REPO / "build/X86/gem5.fast", root / "binary/gem5.fast")
    shutil.copytree(REPO / "gem5-configs", root / "configuration",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for source in (Path(__file__), Path(__file__).with_name("pdip_baseline.py"),
                   Path(__file__).with_name("common.py"),
                   REPO / "util/prefetch_reproduction/plots/03_diagnostics/analyze_tpcc2_three_arm.py"):
        shutil.copy2(source, root / "runtime" / source.name)
    inputs = {
        "kernel": _workload_input(WORKLOAD, "vmlinux-final"),
        "disk.img": _workload_input(WORKLOAD, "ubuntu-image-new_x86_octane.img"),
        f"checkpoints/{CONFIG_KEY}/cpt.SimPoint{SID}":
            checkpoint_directory(WORKLOAD) / f"cpt.SimPoint{SID}",
        f"simpoints/{CONFIG_KEY}": simpoint_directory(WORKLOAD),
    }
    for relative, source in inputs.items():
        destination = root / "inputs" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        print(f"freeze {source} -> {destination}", flush=True)
        subprocess.run(["cp", "-a", "--reflink=auto", "--sparse=always",
                        str(source), str(destination)], check=True)
    for label, command in {
        "source-status.txt": ["git", "status", "--short", "--untracked-files=normal",
                              "--", "src", "gem5-configs", "util/prefetch_reproduction"],
        "source-built.patch": ["git", "diff", "HEAD", "--", "src", "gem5-configs"],
    }.items():
        (root / "evidence" / label).write_bytes(subprocess.check_output(command, cwd=REPO))
    untracked = subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard", "src"], cwd=REPO,
        text=True).splitlines()
    for relative in untracked:
        destination = root / "evidence/source-untracked" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / relative, destination)
    checksums = {}
    for directory in ("binary", "configuration", "runtime", "inputs", "evidence"):
        for path in sorted((root / directory).rglob("*")):
            if path.is_file():
                checksums[str(path.relative_to(root))] = sha256_file(path)
    manifest = {
        "schema": 1, "prepared_at": now(), "repo": str(REPO),
        "branch": subprocess.check_output(["git", "branch", "--show-current"],
                                          cwd=REPO, text=True).strip(),
        "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"],
                                                  cwd=REPO, text=True).strip(),
        "source_dirty": True, "binary_sha256": checksums["binary/gem5.fast"],
        "workload": WORKLOAD, "config_key": CONFIG_KEY, "sid": SID,
        "arms": list(ARMS), "warmup_insts": 1000000, "measurement_insts": 1000000,
        "test_insts": 100000, "input_sources": {key: str(value) for key, value in inputs.items()},
        "sha256": checksums,
    }
    write_json(root / "frozen-manifest.json", manifest)
    (root / "binary/SHA256SUMS").write_text(manifest["binary_sha256"] + "  gem5.fast\n")
    print(json.dumps({"root": str(root), "binary_sha256": manifest["binary_sha256"]}))


def verify(root):
    manifest = json.loads((root / "frozen-manifest.json").read_text())
    for relative, checksum in manifest["sha256"].items():
        if sha256_file(root / relative) != checksum:
            raise ValueError(f"frozen file changed: {relative}")
    return manifest


def command(root, out, arm, mode):
    run = out / arm / WORKLOAD / f"simpoint-{SID}"
    sets, assoc, options = BASELINE_PROFILE
    args = [
        str(root / "binary/gem5.fast"), f"--outdir={run}",
        str(root / "configuration/svr-simpoint-run-x86.py"),
        "--workload", CONFIG_KEY, "--sid", str(SID),
        "--kernel", str(root / "inputs/kernel"), "--disk", str(root / "inputs/disk.img"),
        "--checkpoint-dir", str(root / "inputs/checkpoints"),
        "--simpoint-dir", str(root / "inputs/simpoints"),
        "--btb-entries", "8192", "--l2-rp", "lru",
    ]
    if arm == "pdip":
        args += ["--pdip", "--pdip-key-mode", BASELINE_KEY,
                 "--pdip-table-sets", str(sets), "--pdip-table-assoc", str(assoc), *options]
    elif arm == "crft":
        args += ["--fdp", "--crft"]
    else:
        args += ["--fdp"]
    args += (["--test-insts", "100000"] if mode == "smoke" else
             ["--warmup-insts", "1000000", "--measurement-insts", "1000000"])
    return run, args


def terminate(process):
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    except ProcessLookupError:
        pass


def stop(signum, frame):
    STOP.set()
    with LOCK:
        processes = list(ACTIVE.values())
    for process in processes:
        terminate(process)


def run_one(root, out, arm, mode, timeout, repo):
    run, argv = command(root, out, arm, mode)
    run.mkdir(parents=True, exist_ok=False)
    write_json(run / "command.json", argv)
    started = now()
    timer = time.monotonic()
    with (run / "gem5.log").open("w") as log:
        process = subprocess.Popen(["/usr/bin/time", "-v", "-o", str(run / "time.txt"),
                                    *argv], stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True, cwd=repo)
        with LOCK:
            ACTIVE[process.pid] = process
        write_json(run / "process.json", {"pid": process.pid, "started_at": started})
        timed_out = False
        try:
            while process.poll() is None:
                if STOP.is_set() or time.monotonic() - timer >= timeout:
                    timed_out = not STOP.is_set()
                    terminate(process)
                    break
                time.sleep(1)
        finally:
            terminate(process)
            with LOCK:
                ACTIVE.pop(process.pid, None)
    marker = "end of short instruction test" if mode == "smoke" else "end of SimPoint interval"
    complete = process.returncode == 0 and marker in (run / "gem5.log").read_text(errors="replace")
    result = {"arm": arm, "pid": process.pid, "exit_code": process.returncode,
              "timed_out": timed_out, "complete": complete, "started_at": started,
              "ended_at": now(), "wall_seconds": time.monotonic() - timer}
    write_json(run / "exit-status.json", result)
    print(json.dumps(result), flush=True)
    return result


def run(args):
    root, out = args.root.resolve(), args.out.resolve()
    manifest = verify(root)
    for arm in ARMS:
        run_dir, argv = command(root, out, arm, args.mode)
        if run_dir.exists():
            raise ValueError(f"refusing to reuse output: {run_dir}")
        if args.dry_run:
            print(shlex.join(argv))
    if args.dry_run:
        return
    if args.mode == "formal":
        smoke = json.loads((root / "smoke-validation.json").read_text())
        if smoke.get("status") != "passed" or smoke.get("binary_sha256") != manifest["binary_sha256"]:
            raise ValueError("same-binary three-arm smoke validation is required")
    out.mkdir(parents=True, exist_ok=True)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    status = {"mode": args.mode, "started_at": now(), "jobs": args.jobs,
              "timeout": args.timeout, "root": str(root), "arms": list(ARMS)}
    write_json(out / "matrix-status.json", status)
    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        results = list(executor.map(lambda arm: run_one(
            root, out, arm, args.mode, args.timeout, Path(manifest["repo"])), ARMS))
    verify(root)
    status.update(ended_at=now(), completed=sum(row["complete"] for row in results),
                  failed=sum(not row["complete"] for row in results), runs=results,
                  frozen_inputs_rechecked=True)
    write_json(out / "matrix-status.json", status)
    if status["failed"]:
        raise ValueError(f"matrix incomplete: {status['completed']}/3")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--root", type=Path, required=True)
    launch = sub.add_parser("run")
    launch.add_argument("--root", type=Path, required=True)
    launch.add_argument("--out", type=Path, required=True)
    launch.add_argument("--mode", choices=("smoke", "formal"), required=True)
    launch.add_argument("--jobs", type=int, default=3)
    launch.add_argument("--timeout", type=int, default=24000)
    launch.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.root.resolve())
    else:
        if not 1 <= args.jobs <= 3 or args.timeout < 1:
            parser.error("jobs must be 1..3 and timeout must be positive")
        run(args)


if __name__ == "__main__":
    main()
