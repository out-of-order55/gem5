#!/usr/bin/env python3
"""Frozen 11-point PDIP (ignore Return) versus buffered (include Return) runner."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import signal
import sys

ARMS = ("pdip", "pdip-buffered")
WARMUP = 1_000_000
MEASUREMENT = 10_000_000


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(path):
    path = path.resolve(strict=True)
    stat = path.stat()
    result = dict(path=str(path), size=stat.st_size, mtime_ns=stat.st_mtime_ns)
    # Large shared checkpoint/disk images are pinned by path/size/mtime;
    # small metadata and all executable/runtime files are content hashed.
    if stat.st_size <= 4 * 1024 * 1024:
        result["sha256"] = sha256(path)
    return result


def options(arm):
    from pdip_baseline import EVENT_TRIGGER_BASELINE_PROFILE
    baseline = list(EVENT_TRIGGER_BASELINE_PROFILE[2])
    index = baseline.index("--ptw-cache-size")
    del baseline[index:index + 2]
    diagnostic = ("--disable-ptw-cache", "--l2-tlb-entries", "1536",
                  "--l2-tlb-latency", "8", "--pdip-key-mode", "unified-trigger")
    if arm == "pdip":
        return (*baseline, *diagnostic)
    if arm != "pdip-buffered":
        raise ValueError(arm)
    baseline.remove("--pdip-event-trigger-training")
    return (*baseline, *diagnostic, "--pdip-include-returns",
            "--pdip-buffered-trigger-training", "--pdip-buffered-trigger-entries", "6",
            "--pdip-buffered-trigger-queue-margin", "10")


def setup(root):
    provenance = json.loads((root / "provenance.json").read_text())
    runtime = root / "runtime-snapshot"
    os.environ.update(PDIP_REPO_ROOT=provenance["repository"],
                      PDIP_GEM5_BIN=str(root / "binary/gem5.fast"),
                      PDIP_GEM5_CONFIG=str(runtime / "gem5-configs/svr-simpoint-run-x86.py"),
                      PDIP_CKPT_ROOT=provenance["checkpoint_root"])
    sys.path.insert(0, str(runtime / "util/prefetch_reproduction"))
    import common
    original = common.config_flags
    common.config_flags = lambda arm: ("--pdip",) if arm in ARMS else original(arm)
    return common


def planned_jobs(root, common):
    import csv
    points = list(csv.DictReader((root / "quick-points.csv").open()))
    if len(points) != 11 or len({p["workload"] for p in points}) != 11:
        raise ValueError("expected exactly eleven distinct fixed workload/SimPoints")
    jobs, inputs = [], {}
    for point in points:
        workload, sid = point["workload"], int(point["sid"])
        source = common._checkpoint_source(workload).parent / f"cpt.SimPoint{sid}"
        if not (source / "m5.cpt").is_file():
            raise ValueError(f"missing selected checkpoint: {source}")
        files = list(source.rglob("*"))
        cluster = common.simpoint_directory(workload)
        files += [cluster / "results.simpts", cluster / "results.weights",
                  common._workload_input(workload, "vmlinux-final"),
                  common._workload_input(workload, "ubuntu-image-new_x86_octane.img")]
        for path in files:
            if path.is_file():
                fp = fingerprint(path)
                inputs[fp["path"]] = fp
        for arm in ARMS:
            command = common.command_for_paper(
                root / "formal", workload, arm, root / "unused-checkpoint-root",
                root / "unused-simpoint-root", 512, 8, 8192, "lru", False,
                "simpoint", 0, WARMUP, MEASUREMENT, sid, pdip_options=options(arm))
            jobs.append(dict(workload=workload, sid=sid, arm=arm,
                             weight=float(point["weight"]), command=command))
    return jobs, sorted(inputs.values(), key=lambda x: x["path"])


def verify(root):
    manifest = json.loads((root / "manifest.json").read_text())
    for relative, expected in manifest["frozen_sha256"].items():
        if sha256(root / relative) != expected:
            raise ValueError(f"frozen artifact modified: {relative}")
    for expected in manifest["inputs"]:
        if fingerprint(Path(expected["path"])) != expected:
            raise ValueError(f"shared input changed: {expected['path']}")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--prepare-only", action="store_true",
                        help="write frozen argv/input manifest; never start a simulator")
    args = parser.parse_args()
    if not 1 <= args.jobs <= 16 or args.timeout <= 0:
        parser.error("jobs must be 1..16 and timeout positive")
    root = args.root.resolve()
    common = setup(root)
    jobs, inputs = planned_jobs(root, common)
    if args.prepare_only:
        if (root / "manifest.json").exists():
            raise ValueError("refusing to replace an existing frozen manifest")
        artifacts = [root / "binary/gem5.fast", root / "quick-points.csv",
                     root / "provenance.json"]
        for directory in ("runtime-snapshot", "code"):
            artifacts += [p for p in (root / directory).rglob("*")
                          if p.is_file() and "__pycache__" not in p.parts]
        manifest = dict(prepared_at=datetime.now().astimezone().isoformat(),
                        warmup=WARMUP, measurement=MEASUREMENT, jobs=jobs, inputs=inputs,
                        frozen_sha256={str(p.relative_to(root)): sha256(p) for p in artifacts})
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        verify(root)
        print(f"Preflight only: {len(jobs)} jobs, {len(inputs)} shared input files verified; no gem5 launched")
        return 0
    manifest = verify(root)
    if jobs != manifest["jobs"] or inputs != manifest["inputs"]:
        raise ValueError("generated scope/argv differs from frozen manifest")
    # Require the user-started outer wrapper; subprocess sessions are managed
    # by common._run_paper_job and its SIGINT/SIGTERM cleanup handlers.
    status = json.loads((root / "run-status.json").read_text())
    if status.get("state") not in ("starting", "running") or status.get("expected_runs") != 22:
        raise ValueError("run through run_experiment.sh with --expected-runs 22")
    if list((root / "formal").glob("*/**/gem5.log")):
        raise ValueError("refusing to overwrite/reuse an existing measurement; create a new experiment")
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    results = []

    def run(job):
        ok = common._run_paper_job(
            root / "formal", job["workload"], job["arm"], root / "unused-checkpoint-root",
            root / "unused-simpoint-root", 512, 8, 8192, "lru", False, args.timeout,
            False, "simpoint", 0, WARMUP, MEASUREMENT, job["sid"],
            pdip_options=options(job["arm"]))
        return {k: job[k] for k in ("workload", "sid", "arm")} | {"complete": bool(ok)}

    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        for future in as_completed([executor.submit(run, job) for job in jobs]):
            results.append(future.result())
    (root / "runner-results.json").write_text(json.dumps(results, indent=2) + "\n")
    return 0 if len(results) == 22 and all(r["complete"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
