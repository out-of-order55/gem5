#!/usr/bin/env python3
"""Generate or run a matched E2DV-PDIP S/W configuration matrix."""

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]
CONFIG = ROOT / "gem5-configs/svr-simpoint-run-x86.py"
sys.path.insert(0, str(ROOT / "util/prefetch_reproduction"))
from common import PAPER_TO_GEM5


def backing_bytes(sets, ways, shared_tail=False):
    full, tail = divmod(ways, 6)
    lines = (sets * full + (sets * tail + 5) // 6 if shared_tail else
             sets * ((ways + 5) // 6))
    return lines * 64


def set_option(argv, flag, value):
    if flag in argv:
        argv[argv.index(flag) + 1] = str(value)
    else:
        argv.extend((flag, str(value)))


def load_hbe_references(paths):
    """Later manifests replace earlier workload inputs (e.g. corrected disks)."""
    references = {}
    for path in paths:
        for row in json.loads(path.read_text()):
            if row.get("arm") != "hbe":
                continue
            argv = row["command"]
            required = ("--pdip", "--pdip-source-virtualization",
                        "--pdip-shared-base-target-encoding",
                        "--pdip-buffered-trigger-training", "--disable-ptw-cache")
            if not all(flag in argv for flag in required):
                raise ValueError(f"not a PTW-off buffered HBE reference: {path}")
            if ("--pdip-e2dv" in argv or "--pdip-event-trigger-training" in argv or
                    "--ptw-cache-size" in argv):
                raise ValueError(f"incompatible HBE reference: {path}")
            references[row["workload"]] = row
    if not references:
        raise ValueError("no HBE arm found in reference manifests")
    return references


def reference_command(task, binary, run, warmup, measurement, reference):
    argv = list(reference["command"])
    if (task["workload"] != reference["workload"] or
            str(task["sid"]) != str(reference["sid"])):
        raise ValueError("HBE reference workload/SimPoint mismatch")
    argv[:3] = [str(binary), f"--outdir={run}", str(CONFIG)]
    set_option(argv, "--warmup-insts", warmup)
    set_option(argv, "--measurement-insts", measurement)
    return argv


def command(task, binary, output, sets, ways, warmup, measurement,
            shared_tail=False, reference=None, mapping="stride"):
    run = output / f"S{sets}W{ways}" / task["workload"] / f"simpoint-{task['sid']}"
    if reference is not None:
        argv = reference_command(task, binary, run, warmup, measurement, reference)
        argv.extend(("--pdip-e2dv", "--pdip-e2dv-sets", str(sets),
                     "--pdip-e2dv-ways", str(ways)))
        set_option(argv, "--pdip-backing-size",
                   f"{backing_bytes(sets, ways, shared_tail)}B")
        if shared_tail:
            argv.append("--pdip-e2dv-shared-tail")
        if mapping != "stride":
            argv.extend(("--pdip-e2dv-mapping", mapping))
        return run, argv
    workload = PAPER_TO_GEM5.get(task["workload"], task["workload"])
    argv = [
        str(binary), f"--outdir={run}", str(CONFIG),
        "--mode", "eval", "--workload", workload,
        "--sid", str(task["sid"]), "--kernel", task["kernel"],
        "--disk", task["disk"], "--checkpoint-dir", task["checkpoint_dir"],
        "--simpoint-dir", task["simpoint_dir"],
        "--pdip", "--pdip-source-virtualization",
        "--pdip-source-relative-target-encoding",
        "--pdip-shared-base-target-encoding", "--pdip-e2dv",
        "--pdip-e2dv-sets", str(sets), "--pdip-e2dv-ways", str(ways),
        "--pdip-backing-size", f"{backing_bytes(sets, ways, shared_tail)}B",
        "--pdip-mmio-base", "0x100000000000",
        "--pdip-table-sets", "512", "--pdip-table-assoc", "8",
        "--pdip-local-entries", "512", "--pdip-local-assoc", "8",
        "--pdip-backing-assoc", "16", "--btb-entries", "8192",
        "--l2-rp", "lru", "--disable-ptw-cache",
        "--warmup-insts", str(warmup),
        "--measurement-insts", str(measurement),
    ]
    if shared_tail:
        argv.append("--pdip-e2dv-shared-tail")
    if mapping != "stride":
        argv.extend(("--pdip-e2dv-mapping", mapping))
    return run, argv


def run_one(item, timeout):
    run, argv = item
    run.mkdir(parents=True, exist_ok=False)
    log = (run / "gem5.log").open("w")
    try:
        proc = subprocess.run(argv, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                              timeout=timeout)
        log.flush()
        complete = (proc.returncode == 0 and
                    "end of SimPoint interval" in (run / "gem5.log").read_text())
        status = {"returncode": proc.returncode, "complete": complete,
                  "argv": argv}
    except subprocess.TimeoutExpired:
        status = {"returncode": None, "complete": False, "timeout": True,
                  "argv": argv}
    finally:
        log.close()
    (run / "exit-status.json").write_text(json.dumps(status, indent=2) + "\n")
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--tasks-json", type=Path,
                        help="JSON list with workload, sid, kernel, disk, checkpoint_dir, simpoint_dir")
    inputs.add_argument("--hbe-reference-commands", type=Path, nargs="+",
                        help="HBE commands.json manifests; inherit all non-E2DV options. "
                             "Later manifests override earlier workload inputs")
    parser.add_argument("--include-hbe-baseline", action="store_true",
                        help="Rerun each inherited HBE reference with the same binary")
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sets", type=int, nargs="+", default=[64, 128, 256, 512, 1024])
    parser.add_argument("--ways", type=int, nargs="+", default=[6, 12, 18, 24])
    parser.add_argument("--pdip-e2dv-shared-tail", action="store_true",
                        help="Pack incomplete Super-Lines across logical sets")
    parser.add_argument("--pdip-e2dv-mapping", choices=("stride", "bit-reverse"),
                        default="stride")
    parser.add_argument("--warmup-insts", type=int, default=10_000_000)
    parser.add_argument("--measurement-insts", type=int, default=100_000_000)
    parser.add_argument("--timeout", type=int, default=12_000)
    parser.add_argument("--jobs", type=int, default=16)
    parser.add_argument("--action", choices=("dry-run", "run"), default="dry-run")
    args = parser.parse_args()

    if args.out.exists():
        parser.error(f"refusing to reuse output directory: {args.out}")
    if not args.binary.is_file():
        parser.error(f"binary does not exist: {args.binary}")
    if args.include_hbe_baseline and not args.hbe_reference_commands:
        parser.error("--include-hbe-baseline requires --hbe-reference-commands")
    if args.jobs < 1 or args.timeout < 1:
        parser.error("jobs and timeout must be positive")
    if any(s < 1 or s & (s - 1) for s in args.sets):
        parser.error("all S values must be positive powers of two")
    if any(w < 1 or w > 24 for w in args.ways):
        parser.error("all W values must be in 1..24")
    references = {}
    try:
        if args.hbe_reference_commands:
            references = load_hbe_references(args.hbe_reference_commands)
            tasks = [{"workload": name, "sid": row["sid"]}
                     for name, row in references.items()]
        else:
            tasks = json.loads(args.tasks_json.read_text())
            required = {"workload", "sid", "kernel", "disk", "checkpoint_dir", "simpoint_dir"}
            if not tasks or any(not required <= set(task) for task in tasks):
                parser.error(f"each task must contain {sorted(required)}")
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))

    output = args.out.resolve()
    jobs = []
    for sets in args.sets:
        for ways in args.ways:
            for task in tasks:
                jobs.append(command(task, args.binary.resolve(), output, sets, ways,
                                    args.warmup_insts, args.measurement_insts,
                                    args.pdip_e2dv_shared_tail,
                                    references.get(task["workload"]),
                                    args.pdip_e2dv_mapping))
    if args.include_hbe_baseline:
        for task in tasks:
            run = output / "HBE40K" / task["workload"] / f"simpoint-{task['sid']}"
            jobs.append((run, reference_command(
                task, args.binary.resolve(), run, args.warmup_insts,
                args.measurement_insts, references[task["workload"]])))
    output.mkdir(parents=True)
    (output / "commands.json").write_text(json.dumps(
        [{"run": str(run), "argv": argv} for run, argv in jobs], indent=2) + "\n")
    (output / "matrix.json").write_text(json.dumps({
        "created_at": datetime.now().astimezone().isoformat(),
        "sets": args.sets, "ways": args.ways, "tasks": len(tasks),
        "shared_tail": args.pdip_e2dv_shared_tail,
        "mapping": args.pdip_e2dv_mapping,
        "hbe_reference_commands": [str(p.resolve()) for p in args.hbe_reference_commands or []],
        "include_hbe_baseline": args.include_hbe_baseline,
        "warmup_insts": args.warmup_insts,
        "measurement_insts": args.measurement_insts,
        "timeout": args.timeout, "jobs": args.jobs,
    }, indent=2) + "\n")
    print(json.dumps({"output": str(output), "runs": len(jobs),
                      "action": args.action}, indent=2))
    if args.action == "dry-run":
        return

    failures = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(run_one, item, args.timeout) for item in jobs]
        for future in as_completed(futures):
            failures += not future.result()["complete"]
    if failures:
        raise SystemExit(f"{failures} E2DV runs failed")


if __name__ == "__main__":
    main()
