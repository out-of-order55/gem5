#!/usr/bin/env python3
"""Run and validate matched 10M Twitter SimPoint PDIP smoke arms."""

from __future__ import annotations

import csv
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import signal
import sys


ROOT = Path("/data1/GB/gem5")
EXPERIMENT = Path(__file__).resolve().parent
RUNTIME = EXPERIMENT / "runtime-snapshot/util/prefetch_reproduction"
BINARY = EXPERIMENT / "binary/gem5.fast"
CONFIG = EXPERIMENT / "runtime-snapshot/gem5-configs/svr-simpoint-run-x86.py"
ARMS = ("pdip", "pdip-buffered")
WORKLOAD = "benchbase-twitter"
SID = 3


def options(arm: str) -> tuple[str, ...]:
    base = (
        "--disable-ptw-cache", "--l2-tlb-entries", "1536", "--l2-tlb-latency", "8",
        "--pdip-training-probability", "25", "--pdip-key-mode", "unified-trigger",
        "--pdip-virtual-targets", "--no-pdip-target-encoding-usefulness-feedback",
        "--pdip-include-returns",
    )
    if arm == "pdip":
        return base + ("--pdip-event-trigger-training",)
    if arm == "pdip-buffered":
        return base + (
            "--pdip-buffered-trigger-training", "--pdip-buffered-trigger-entries", "6",
            "--pdip-buffered-trigger-queue-margin", "10",
        )
    raise ValueError(arm)


def read_stats(path: Path) -> list[dict[str, float]]:
    blocks: list[dict[str, float]] = []
    current: dict[str, float] | None = None
    for line in path.read_text(errors="replace").splitlines():
        if "Begin Simulation Statistics" in line:
            current = {}
        elif "End Simulation Statistics" in line:
            if current is not None:
                blocks.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    return blocks


def check_run(common, out: Path, arm: str, checkpoint: Path, simpoints: Path) -> dict[str, object]:
    common._run_paper_job(
        out, WORKLOAD, arm, checkpoint, simpoints, 512, 8, 8192, "lru", False,
        600, False, "simpoint", 10_000_000, 10_000_000, 100_000_000, SID,
        pdip_options=options(arm),
    )
    run = out / WORKLOAD / arm / f"simpoint-{SID}"
    required = ("config.json", "stats.txt", "gem5.log", "command.json", "exit-status.json")
    if any(not (run / name).is_file() or not (run / name).stat().st_size for name in required):
        raise ValueError(f"missing smoke artifact in {run}")
    log = (run / "gem5.log").read_text(errors="replace")
    if log.count("end of short instruction test") != 1:
        raise ValueError(f"completion marker mismatch in {run}")
    status = json.loads((run / "exit-status.json").read_text())
    if status.get("exit_code") != 0 or not status.get("complete") or status.get("timed_out") or status.get("cancelled"):
        raise ValueError(f"failed smoke status in {run}: {status}")
    argv = json.loads((run / "command.json").read_text())
    expected = list(options(arm))
    for flag in expected:
        if flag not in argv:
            raise ValueError(f"{run}: missing {flag}")
    if "--pdip" not in argv or "--test-insts" not in argv or int(argv[argv.index("--test-insts") + 1]) != 10_000_000:
        raise ValueError(f"{run}: wrong PDIP/test instruction argv")
    blocks = read_stats(run / "stats.txt")
    if len(blocks) != 1:
        raise ValueError(f"{run}: expected one stats block, got {len(blocks)}")
    block = blocks[-1]
    core = "board.processor.cores1.core."
    pdip = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
    v2 = pdip + "prefetchMetricsV2."
    def value(name: str) -> int:
        key = v2 + name
        if key not in block:
            raise ValueError(f"{run}: missing {key}")
        return int(block[key])
    def raw(name: str) -> int:
        key = pdip + name
        if key not in block:
            raise ValueError(f"{run}: missing {key}")
        return int(block[key])
    accepted = value("accepted")
    refills = raw("pdipAcceptedRefills")
    inflight = raw("pdipOutstandingInflight")
    translations = value("translationStarted")
    if accepted <= 0 or translations <= 0:
        raise ValueError(f"{run}: PDIP path was not exercised")
    if accepted != refills + inflight:
        raise ValueError(f"{run}: accepted/refill/inflight closure failed")
    return {
        "arm": arm,
        "workload": WORKLOAD,
        "simpoint": SID,
        "instructions": int(block[core + "commitStats0.numInsts"]),
        "cycles": int(block[core + "numCycles"]),
        "ipc": float(block[core + "commitStats0.numInsts"]) / float(block[core + "numCycles"]),
        "accepted": accepted,
        "acceptedRefills": refills,
        "outstandingInflight": inflight,
        "translationStarted": translations,
        "queueIssued": raw("pdipQueueIssued"),
        "timelyUseful": value("timelyUseful"),
        "lateUseful": value("lateUseful"),
        "bufferedTriggerSelected": raw("bufferedTriggerSelected"),
    }


def main() -> int:
    os.environ.update(PDIP_REPO_ROOT=str(ROOT), PDIP_GEM5_BIN=str(BINARY), PDIP_GEM5_CONFIG=str(CONFIG))
    sys.path.insert(0, str(RUNTIME))
    import common
    original_config_flags = common.config_flags
    common.config_flags = lambda config: ("--pdip",) if config in ARMS else original_config_flags(config)
    points = [(WORKLOAD, SID)]
    checkpoint, simpoints = common.prepare_paper_inputs(EXPERIMENT / "input-links", [WORKLOAD], "simpoint")
    out = EXPERIMENT / "smoke"
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    rows: list[dict[str, object]] = []
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(check_run, common, out, arm, checkpoint, simpoints) for arm in ARMS]
        for future in as_completed(futures):
            rows.append(future.result())
    rows.sort(key=lambda row: str(row["arm"]))
    analysis = EXPERIMENT / "analysis"
    analysis.mkdir(parents=True, exist_ok=True)
    with (analysis / "per-arm.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    by_arm = {str(row["arm"]): row for row in rows}
    (analysis / "summary.json").write_text(json.dumps({
        "ready": True,
        "arms": rows,
        "accepted_ratio_buffered_over_pdip": by_arm["pdip-buffered"]["accepted"] / by_arm["pdip"]["accepted"],
        "queue_issued_ratio_buffered_over_pdip": by_arm["pdip-buffered"]["queueIssued"] / by_arm["pdip"]["queueIssued"],
    }, indent=2) + "\n")
    print(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
