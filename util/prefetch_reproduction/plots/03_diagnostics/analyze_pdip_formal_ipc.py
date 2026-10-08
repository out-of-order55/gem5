#!/usr/bin/env python3
"""Extract and validate per-workload IPC from a completed PDIP formal run."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import statistics


CORE = "board.processor.cores1.core"
PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."


def stats_blocks(path: Path) -> list[dict[str, float]]:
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


def objects(value):
    if isinstance(value, dict):
        if "path" in value:
            yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def collect(root: Path) -> tuple[list[dict], list[str]]:
    rows: list[dict] = []
    errors: list[str] = []
    for run in sorted(root.glob("*/*/simpoint-*")):
        stats = run / "stats.txt"
        log = run / "gem5.log"
        config = run / "config.json"
        command = run / "command.sh"
        if not all(path.is_file() and path.stat().st_size
                   for path in (stats, log, config, command)):
            errors.append(f"{run}: missing required file")
            continue
        if log.read_text(errors="replace").count("end of SimPoint interval") != 1:
            errors.append(f"{run}: completion marker count is not one")
        blocks = stats_blocks(stats)
        if len(blocks) != 2:
            errors.append(f"{run}: expected two stats blocks, got {len(blocks)}")
            continue
        values = blocks[-1]
        required = (
            f"{CORE}.commitStats0.numInsts", f"{CORE}.numCycles",
            f"{CORE}.ipc", f"{PDIP}pdipPrefetchFilledLines",
            f"{PDIP}pdipPrefetchBranchCommits",
            f"{PDIP}pdipPrefetchBranchMispredicts",
            f"{CORE}.commit.branchMispredicts",
        )
        missing = [name for name in required if name not in values]
        if missing:
            errors.append(f"{run}: missing stats {missing}")
            continue

        configuration = json.loads(config.read_text())
        candidates = list(objects(configuration))
        pdips = [item for item in candidates if item.get("path") == PDIP[:-1]]
        branches = [item for item in candidates
                    if item.get("path") == f"{CORE}.branchPred"]
        if len(pdips) != 1 or pdips[0].get("type") != "PriorityDirectedPrefetcher":
            errors.append(f"{run}: wrong PDIP instance")
        else:
            pdip = pdips[0]
            expected = {
                "pdip_key_mode": "unified-trigger", "table_sets": 512,
                "table_assoc": 8, "tag_bits": 10,
                "training_probability": 25, "target_mask_bits": 4,
                "pdip_debug_db": "",
            }
            for key, expected_value in expected.items():
                if pdip.get(key) != expected_value:
                    errors.append(
                        f"{run}: {key}={pdip.get(key)!r}, expected {expected_value!r}"
                    )
        if len(branches) != 1:
            errors.append(f"{run}: wrong branch predictor instance")
        else:
            branch = branches[0]
            if (branch.get("enableFecBtb") or branch.get("enableIdealFecBtb")
                    or branch.get("enableIdealFecBim")):
                errors.append(f"{run}: FEC-BTB/oracle enabled")
            btb = branch.get("btb", {})
            if btb.get("numEntries") != 8192 or btb.get("victimBtb") is not None:
                errors.append(f"{run}: BTB is not 8192 with victim-BTB disabled")
        if "--pdip-debug-db" in command.read_text():
            errors.append(f"{run}: formal SQL is not off")

        instructions = values[f"{CORE}.commitStats0.numInsts"]
        cycles = values[f"{CORE}.numCycles"]
        branch_commits = values[f"{PDIP}pdipPrefetchBranchCommits"]
        branch_mispredicts = values[f"{PDIP}pdipPrefetchBranchMispredicts"]
        rows.append({
            "workload": run.parents[1].name,
            "simpoint": int(run.name.rsplit("-", 1)[1]),
            "committed_instructions": int(round(instructions)),
            "cycles": int(round(cycles)),
            "ipc": instructions / cycles,
            "stats_ipc": values[f"{CORE}.ipc"],
            "pdip_fills": int(values[f"{PDIP}pdipPrefetchFilledLines"]),
            "pdip_branch_commits": int(branch_commits),
            "pdip_branch_mispredicts": int(branch_mispredicts),
            "pdip_branch_mispredict_rate": branch_mispredicts / branch_commits,
            "core_branch_mispredicts": int(values[f"{CORE}.commit.branchMispredicts"]),
            "pdip_mispredict_share_of_core": branch_mispredicts / values[f"{CORE}.commit.branchMispredicts"],
        })
    rows.sort(key=lambda row: row["workload"])
    return rows, errors


def write_outputs(rows: list[dict], errors: list[str], output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0])
    with (output / "ipc-analysis.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    by_ipc = sorted(rows, key=lambda row: row["ipc"])
    result = {
        "valid": not errors and len(rows) == 11,
        "completed_runs": len(rows), "expected_runs": 11, "errors": errors,
        "metric": f"{CORE}.commitStats0.numInsts / {CORE}.numCycles",
        "stats_crosscheck_max_abs_error": max(
            abs(row["ipc"] - row["stats_ipc"])
            for row in rows
        ),
        "total_committed_instructions": sum(row["committed_instructions"] for row in rows),
        "total_cycles": sum(row["cycles"] for row in rows),
        "combined_equal_instruction_ipc_bookkeeping": (
            sum(row["committed_instructions"] for row in rows)
            / sum(row["cycles"] for row in rows)
        ),
        "arithmetic_mean_ipc_descriptive_only": statistics.mean(row["ipc"] for row in rows),
        "median_ipc_descriptive_only": statistics.median(row["ipc"] for row in rows),
        "min": by_ipc[0], "max": by_ipc[-1],
    }
    (output / "ipc-analysis.json").write_text(json.dumps(result, indent=2) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axis = plt.subplots(figsize=(11, 5.4))
    positions = list(range(len(by_ipc)))
    bars = axis.bar(positions, [row["ipc"] for row in by_ipc], color="#4472c4")
    axis.set_xticks(positions, [row["workload"] for row in by_ipc], rotation=35, ha="right")
    axis.set_ylabel("IPC (100M-instruction measurement)")
    axis.set_title("PDIP unified-trigger: per-workload core1 IPC")
    axis.grid(axis="y", alpha=0.25)
    for bar, row in zip(bars, by_ipc):
        axis.text(bar.get_x() + bar.get_width() / 2, row["ipc"] + 0.012,
                  f"{row['ipc']:.3f}", ha="center", va="bottom", fontsize=8)
    fig.tight_layout()
    fig.savefig(output / "ipc-by-workload.png", dpi=180)
    fig.savefig(output / "ipc-by-workload.pdf")
    plt.close(fig)

    lines = [
        "# PDIP formal IPC 分析", "",
        "- 范围：11/11 固定 workload/SimPoint，10M warmup + 100M measurement，SQL-off。",
        f"- IPC：最终 measurement stats block 的 `{CORE}.commitStats0.numInsts / {CORE}.numCycles`；与 `{CORE}.ipc` 最大绝对误差为 `{result['stats_crosscheck_max_abs_error']:.2e}`。",
        "- 只有 PDIP treatment，没有 matched PDIP-disabled baseline；不计算 IPC speedup 或 GeoMean。", "",
        "| workload | SID | IPC | cycles | PDIP-filled branches | PDIP-line mispred | mispred rate | PDIP/core mispred |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in by_ipc:
        lines.append(
            f"| {row['workload']} | {row['simpoint']} | {row['ipc']:.6f} | "
            f"{row['cycles']:,} | {row['pdip_branch_commits']:,} | "
            f"{row['pdip_branch_mispredicts']:,} | "
            f"{row['pdip_branch_mispredict_rate']:.3%} | "
            f"{row['pdip_mispredict_share_of_core']:.3%} |"
        )
    lines += [
        "", "## 观察", "",
        f"- IPC 范围为 `{by_ipc[0]['ipc']:.6f}`（{by_ipc[0]['workload']}）到 `{by_ipc[-1]['ipc']:.6f}`（{by_ipc[-1]['workload']}），相差约 `{by_ipc[-1]['ipc'] / by_ipc[0]['ipc']:.2f}x`。",
        "- PDIP-filled-line branch mispred rate 最高是 tomcat.dacapo-new，最低是 benchbase-tpcc2.no_security_features；该排序与 IPC 排序不一致，不能据此建立因果关系。",
        f"- 11 个 measurement 共提交 `{result['total_committed_instructions']:,}` 条指令、累计 `{result['total_cycles']:,}` cycles；等指令窗口合并 IPC `{result['combined_equal_instruction_ipc_bookkeeping']:.6f}` 仅作 bookkeeping。",
        "", "## 限制", "",
        "- 该轮直接 runner 完成，未生成统一 `run-status.json` wrapper 记录，因此本文件报告 per-workload raw diagnostic，不注册 reusable formal version。",
    ]
    (output / "IPC_ANALYSIS.md").write_text("\n".join(lines) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows, errors = collect(args.root)
    result = write_outputs(rows, errors, args.out)
    print(json.dumps(result, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
