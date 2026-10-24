#!/usr/bin/env python3
"""Run a frozen matched PDIP matrix with explicitly requested concurrency."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def identity(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    if not 1 <= args.jobs <= manifest["authorized_jobs"]:
        parser.error("jobs exceeds explicitly authorized concurrency")
    ready = json.loads((root / "validation/launch-readiness.json").read_text())
    if not ready["ready"]:
        raise ValueError("preflight not ready")
    if digest(root / "binary/gem5.fast") != ready["binary_sha256"]:
        raise ValueError("binary hash changed")
    for relative, expected in json.loads((root / "validation/input-sha256.json").read_text()).items():
        if digest(root / relative) != expected:
            raise ValueError("frozen input changed: " + relative)
    for entry in json.loads((root / "validation/external-inputs.json").read_text()):
        if identity(Path(entry["path"])) != entry["identity"]:
            raise ValueError("external input changed: " + entry["path"])
    tasks = manifest["runs"]
    arms = manifest.get("arms", ["pdip", "virtual-pdip"])
    if not arms or len(arms) != len(set(arms)):
        raise ValueError("expected distinct, nonempty experiment arms")
    expected_keys = {(entry["workload"], str(entry["sid"]), arm)
                     for entry in manifest["workloads"] for arm in arms}
    actual_keys = {(entry["workload"], str(entry["sid"]), entry["arm"]) for entry in tasks}
    expected_runs = len(expected_keys)
    if (len(tasks) != expected_runs or actual_keys != expected_keys or
            len({entry["run_output"] for entry in tasks}) != expected_runs):
        raise ValueError("run scope differs from declared workload/SID/arm cross product")
    if any(Path(entry["run_output"]).exists() for entry in tasks):
        raise ValueError("refusing to overwrite existing output")
    if args.dry_run:
        print(json.dumps(dict(passed=True, runs=len(tasks), jobs=args.jobs,
                              commands=[entry["command"] for entry in tasks]), indent=2))
        return

    def run(entry):
        out = Path(entry["run_output"])
        out.mkdir(parents=True, exist_ok=False)
        (out / "command.json").write_text(json.dumps(entry["command"], indent=2) + "\n")
        started = time.time()
        timed_out = False
        with (out / "gem5.log").open("w") as log:
            process = subprocess.Popen(entry["command"], cwd=ready["repo"],
                                       env={**os.environ, "M5_PATH": ready["repo"]},
                                       stdout=log, stderr=subprocess.STDOUT)
            (out / "process.json").write_text(json.dumps(dict(pid=process.pid, process_group=os.getpgid(process.pid))) + "\n")
            try:
                process.wait(timeout=manifest["timeout"])
            except subprocess.TimeoutExpired:
                timed_out = True
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        stats = out / "stats.txt"
        complete = (process.returncode == 0 and not timed_out and
                    "end of SimPoint interval" in (out / "gem5.log").read_text() and
                    stats.is_file() and stats.stat().st_size > 0)
        record = dict(workload=entry["workload"], arm=entry["arm"],
                      exit_code=process.returncode, timed_out=timed_out,
                      complete=complete, wall_seconds=time.time() - started)
        (out / "exit.json").write_text(json.dumps(record, indent=2) + "\n")
        print(json.dumps(record), flush=True)
        return complete

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(run, tasks))
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
