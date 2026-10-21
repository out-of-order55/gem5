#!/usr/bin/env python3
"""Validate and analyze the four-arm PDIP PHR trigger experiment."""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import sqlite3
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


ARMS = ("base", "djolt", "global-cond", "call-frozen")
KEY_MODES = {
    "base": "unified-trigger",
    "djolt": "phr-djolt",
    "global-cond": "phr-global-cond",
    "call-frozen": "phr-call-frozen",
}
CORE = "board.processor.cores1.core"
PDIP_INSTANCE = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1"
MARKER = "end of SimPoint interval"
WARMUP = 1_000_000
MEASUREMENT = 10_000_000


def stats_blocks(path: Path) -> list[dict[str, float]]:
    blocks: list[dict[str, float]] = []
    current = None
    for line in path.read_text(errors="replace").splitlines():
        if "Begin Simulation Statistics" in line:
            current = {}
        elif "End Simulation Statistics" in line:
            if current is not None:
                blocks.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) > 1:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    return blocks


def walk_objects(value):
    if isinstance(value, dict):
        if "type" in value and "path" in value:
            yield value
        for child in value.values():
            yield from walk_objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_objects(child)


def validate_run(run: dict) -> dict:
    directory = Path(run["directory"])
    exit_info = json.loads((directory / "exit.json").read_text())
    assert exit_info["returncode"] == 0, (directory, exit_info)
    log = (directory / "gem5.log").read_text(errors="replace")
    assert MARKER in log, directory

    config = json.loads((directory / "config.json").read_text())
    pdips = [obj for obj in walk_objects(config)
             if obj.get("type") == "PriorityDirectedPrefetcher"
             and obj.get("path") == PDIP_INSTANCE]
    assert len(pdips) == 1, (directory, [obj.get("path") for obj in pdips])
    pdip = pdips[0]
    assert pdip["pdip_key_mode"] == KEY_MODES[run["arm"]], (directory, pdip)
    assert pdip["event_trigger_training"] == (run["arm"] == "base")
    assert (pdip["table_sets"], pdip["table_assoc"], pdip["tag_bits"]) == (512, 8, 10)

    blocks = stats_blocks(directory / "stats.txt")
    assert len(blocks) == 2, (directory, len(blocks))
    for block, expected in zip(blocks, (WARMUP, MEASUREMENT)):
        actual = block[f"{CORE}.commitStats0.numInsts"]
        assert abs(actual - expected) < 100, (directory, actual, expected)

    roi = blocks[-1]
    prefix = pdip["path"]
    for stat in ("tableLookups", "finalizedFECs", "criticalBlocks", "trainingEvents"):
        assert roi[f"{prefix}.{stat}"] > 0, (directory, stat)
    lookups = int(roi[f"{prefix}.tableLookups"])
    hits = int(roi[f"{prefix}.predictorHits"])
    misses = int(roi[f"{prefix}.predictorMisses"])
    assert hits + misses == lookups, (directory, hits, misses, lookups)

    databases = sorted(directory.glob("phr.core*.sqlite"))
    assert len(databases) == 3, (directory, databases)
    for database in databases:
        with sqlite3.connect(database) as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok", database

    core1_db = directory / "phr.core1.sqlite"
    with sqlite3.connect(core1_db) as db:
        epochs = list(db.execute("SELECT epoch,fecs FROM counters ORDER BY epoch"))
        if len(epochs) == len(blocks) + 1 and epochs[0][1] == 0:
            epochs = epochs[1:]
        assert len(epochs) == len(blocks), (directory, epochs)
        for (epoch, counter_fecs), block in zip(epochs, blocks):
            fecs, cycles = db.execute(
                "SELECT COUNT(*),COALESCE(SUM(stall_cycles),0) FROM fec WHERE epoch=?",
                (epoch,)).fetchone()
            assert fecs == counter_fecs == int(block[f"{prefix}.finalizedFECs"]), (
                directory, epoch, fecs, counter_fecs)
            assert cycles == int(block[f"{prefix}.fecDecodeStallCycles"]), (
                directory, epoch, cycles)

    instructions = int(roi[f"{CORE}.commitStats0.numInsts"])
    cycles = int(roi[f"{CORE}.numCycles"])
    return {
        "arm": run["arm"], "workload": run["workload"], "sid": run["sid"],
        "ipc": instructions / cycles, "instructions": instructions, "cycles": cycles,
        "table_lookups": lookups, "predictor_hits": hits, "predictor_misses": misses,
        "critical_blocks": int(roi[f"{prefix}.criticalBlocks"]),
        "training_events": int(roi[f"{prefix}.trainingEvents"]),
        "finalized_fecs": int(roi[f"{prefix}.finalizedFECs"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    assert len(manifest["runs"]) == 44
    rows = [validate_run(run) for run in manifest["runs"]]
    by_key = {(row["arm"], row["workload"]): row for row in rows}
    for row in rows:
        row["ipc_ratio_vs_base"] = row["ipc"] / by_key[("base", row["workload"])]["ipc"]

    summary = {}
    for arm in ARMS:
        arm_rows = [row for row in rows if row["arm"] == arm]
        ratios = [row["ipc_ratio_vs_base"] for row in arm_rows]
        summary[arm] = {
            "runs": len(arm_rows),
            "ipc_geomean_ratio": math.exp(sum(math.log(x) for x in ratios) / len(ratios)),
            "min_ipc": min(row["ipc"] for row in arm_rows),
            "max_ipc": max(row["ipc"] for row in arm_rows),
        }

    out = root / "analysis"
    out.mkdir(exist_ok=True)
    with (out / "per-workload.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (out / "summary.json").write_text(json.dumps({
        "passed": True, "validated_runs": len(rows), "arms": summary, "rows": rows,
    }, indent=2) + "\n")

    workloads = list(dict.fromkeys(row["workload"] for row in rows))
    labels = [*(name.removeprefix("benchbase-") for name in workloads), "GeoMean"]
    candidates = ARMS[1:]
    x = list(range(len(labels)))
    width = 0.22
    fig, ax = plt.subplots(figsize=(14, 6.5))
    colors = ("#286b8e", "#54a080", "#c17c38")
    for i, (arm, color) in enumerate(zip(candidates, colors)):
        vals = [by_key[(arm, workload)]["ipc_ratio_vs_base"] for workload in workloads]
        vals.append(summary[arm]["ipc_geomean_ratio"])
        positions = [pos + (i - 1) * width for pos in x]
        ax.bar(positions, vals, width, label=arm, color=color)
    ax.axhline(1.0, color="#444444", linewidth=1, linestyle="--")
    ax.set_ylabel("IPC ratio vs matched base")
    ax.set_xticks(x, labels, rotation=30, ha="right")
    ax.set_title("PDIP PHR trigger modes: per-workload IPC ratio", pad=44)
    ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.5, 1.16))
    ax.grid(axis="y", alpha=0.2)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    fig.savefig(out / "ipc-ratio.png", dpi=180)
    fig.savefig(out / "ipc-ratio.pdf")
    plt.close(fig)

    lines = [
        "# PDIP PHR trigger comparison", "",
        "All 44 runs passed marker, exit, selected core1 stats, configuration, instruction-window, and FEC/SQLite closure checks.",
        "IPC uses core1 committed instructions divided by core1 cycles in the ROI stats block.",
        "Each ratio compares an arm with base on the same workload and SimPoint.", "",
        "| Workload | SID | Base IPC | DJOLT IPC | DJOLT/base | Global-cond IPC | Global-cond/base | Call-frozen IPC | Call-frozen/base |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for workload in workloads:
        vals = {arm: by_key[(arm, workload)] for arm in ARMS}
        lines.append(
            f"| {workload} | {vals['base']['sid']} | {vals['base']['ipc']:.6f} | "
            f"{vals['djolt']['ipc']:.6f} | {vals['djolt']['ipc_ratio_vs_base']:.4f} | "
            f"{vals['global-cond']['ipc']:.6f} | {vals['global-cond']['ipc_ratio_vs_base']:.4f} | "
            f"{vals['call-frozen']['ipc']:.6f} | {vals['call-frozen']['ipc_ratio_vs_base']:.4f} |")
    lines.extend(["", "| Arm | IPC ratio GeoMean |", "|---|---:|"])
    for arm in ARMS:
        lines.append(f"| {arm} | {summary[arm]['ipc_geomean_ratio']:.6f} |")
    (out / "IPC_ANALYSIS.md").write_text("\n".join(lines) + "\n")
    (out / "validation.json").write_text(json.dumps({
        "passed": True, "checked_runs": len(rows), "arm_counts": {
            arm: sum(row["arm"] == arm for row in rows) for arm in ARMS
        }, "selected_pdip_instance": PDIP_INSTANCE,
        "checks": ["completion-marker", "exit-code", "config-key-mode",
                   "warmup-roi-instruction-count", "PDIP event counters",
                   "hit-miss lookup closure", "SQLite integrity", "core1 FEC/stall closure"],
    }, indent=2) + "\n")
    print(f"PASS: {len(rows)}/44 validated; outputs: {out}")


if __name__ == "__main__":
    main()
