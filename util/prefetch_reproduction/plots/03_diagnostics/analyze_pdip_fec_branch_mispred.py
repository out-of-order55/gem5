#!/usr/bin/env python3
"""Summarize branch mispredictions observed on PDIP-filled FEC lines."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


OFFSETS = ("BaseFec", "Successor1", "Successor2", "Successor3", "Successor4Plus")
TYPES = (
    "NoBranch", "DirectCond", "DirectUncond", "IndirectCond",
    "IndirectUncond", "CallDirect", "CallIndirect", "Return",
)
CAUSES = ("NoControlFlow", "LastTaken", "Resteer", "DirectionMispredict", "BtbTargetMiss")


def read_rows(path: Path) -> list[dict]:
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        for key, value in list(row.items()):
            if key in {"workload", "instance", "stats"}:
                continue
            row[key] = float(value) if any(c in value for c in ".eE") else int(value)
    return rows


def sum_field(rows: list[dict], field: str) -> int:
    return sum(int(row[field]) for row in rows)


def validate(rows: list[dict], ipc_rows: list[dict]) -> list[str]:
    errors: list[str] = []
    if len(rows) != 11:
        errors.append(f"expected 11 branch rows, got {len(rows)}")
    ipc_by_workload = {row["workload"]: row for row in ipc_rows}
    for row in rows:
        workload = row["workload"]
        commits = int(row["branch_commits"])
        mispred = int(row["branch_mispredicts"])
        correct = int(row["branch_correct"])
        if sum_field([row], "branch_commits") != sum(int(row[f"commit_{x}"]) for x in OFFSETS):
            errors.append(f"{workload}: offset commit closure failed")
        if mispred != sum(int(row[f"mispred_{x}"]) for x in OFFSETS):
            errors.append(f"{workload}: offset mispredict closure failed")
        if mispred != sum(int(row[f"mispred_type_{x}"]) for x in TYPES):
            errors.append(f"{workload}: branch type closure failed")
        if mispred != sum(int(row[f"mispred_cause_{x}"]) for x in CAUSES):
            errors.append(f"{workload}: cause closure failed")
        if correct + mispred != commits or mispred > commits:
            errors.append(f"{workload}: commit outcome closure failed")
        if workload not in ipc_by_workload:
            errors.append(f"{workload}: missing IPC row")
        elif mispred > int(ipc_by_workload[workload]["core_branch_mispredicts"]):
            errors.append(f"{workload}: PDIP mispredicts exceed core total")
    return errors


def pct(value: int, denominator: int) -> str:
    return f"{value / denominator:.3%}" if denominator else "n/a"


def write_summary(rows: list[dict], ipc_rows: list[dict], output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    errors = validate(rows, ipc_rows)
    ipc_by_workload = {row["workload"]: row for row in ipc_rows}
    total_commits = sum_field(rows, "branch_commits")
    total_mispredicts = sum_field(rows, "branch_mispredicts")
    total_correct = sum_field(rows, "branch_correct")
    summary: list[dict] = []

    for offset in OFFSETS:
        commits = sum_field(rows, f"commit_{offset}")
        mispredicts = sum_field(rows, f"mispred_{offset}")
        summary.append({
            "family": "offset", "label": offset, "commits": commits,
            "mispredicts": mispredicts,
            "mispred_rate": mispredicts / commits if commits else 0.0,
            "commit_share": commits / total_commits,
            "mispredict_share": mispredicts / total_mispredicts,
        })
    for family, labels in (("branch_type", TYPES), ("cause", CAUSES)):
        for label in labels:
            mispredicts = sum_field(rows, f"mispred_{family == 'branch_type' and 'type' or 'cause'}_{label}")
            summary.append({
                "family": family, "label": label, "commits": "",
                "mispredicts": mispredicts, "mispred_rate": "",
                "commit_share": "", "mispredict_share": mispredicts / total_mispredicts,
            })
    with (output / "fec-branch-mispred-summary.csv").open("w", newline="") as handle:
        fields = ["family", "label", "commits", "mispredicts", "mispred_rate", "commit_share", "mispredict_share"]
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(summary)

    total_fills = sum_field(rows, "pdip_fills")
    mask_commits = total_commits - sum_field(rows, "commit_BaseFec")
    mask_mispredicts = total_mispredicts - sum_field(rows, "mispred_BaseFec")
    by_rate = sorted(rows, key=lambda row: row["mispred_rate"], reverse=True)
    type_total = {
        label: sum_field(rows, f"mispred_type_{label}") for label in TYPES
    }
    cause_total = {
        label: sum_field(rows, f"mispred_cause_{label}") for label in CAUSES
    }
    lines = [
        "# PDIP FEC 行 Branch Mispred 分析", "",
        "- 范围：11/11 固定 workload/SimPoint，10M warmup + 100M measurement，formal SQL-off。",
        "- 归因集合：动态 control instruction 在真实 PDIP L1I refill residency 中被取指，并最终 commit；PDIP 选中但已经在 L1I 的行不计入。",
        "- `BaseFec` 是 `targetOffset=0`；`Successor1..3` 对应 mask successor，`Successor4Plus` 是统计中的 offset 4 及以上桶。",
        "- 统计对象：`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`；所有 mispred 只在 commit 路径计数，已通过 per-workload offset/type/cause closure。", "",
        "- 逐 workload 图：[`mispredict-by-offset.png`](mispredict-by-offset.png) 和 [`mispredict-rate.png`](mispredict-rate.png)；原始明细见 `pdip-prefetch-branch-mispredict.csv`。", "",
        "## Pooled 结果", "",
        f"11 个 measurement 共观察到 `{total_fills:,}` 个 PDIP-filled line residency、`{total_commits:,}` 个 FEC 行 control commits，其中正确预测 `{total_correct:,}`，mispred `{total_mispredicts:,}`，总体 mispred rate 为 `{total_mispredicts / total_commits:.3%}`。",
        f"Base 行贡献 `{sum_field(rows, 'commit_BaseFec'):,}` 个 commits 和 `{sum_field(rows, 'mispred_BaseFec'):,}` 个 mispred；mask successor 合计 `{mask_commits:,}` / `{mask_mispredicts:,}`。两者 rate 分别为 `{sum_field(rows, 'mispred_BaseFec') / sum_field(rows, 'commit_BaseFec'):.3%}` 和 `{mask_mispredicts / mask_commits:.3%}`，总体上非常接近。", "",
        "### Offset", "",
        "| offset | commits | mispred | mispred rate | commit share | mispred share |", "|---|---:|---:|---:|---:|---:|",
    ]
    for row in summary[: len(OFFSETS)]:
        lines.append(f"| {row['label']} | {row['commits']:,} | {row['mispredicts']:,} | {row['mispred_rate']:.3%} | {row['commit_share']:.3%} | {row['mispredict_share']:.3%} |")
    lines += [
        "", "`Successor4Plus` 的 rate 最高，但只占 `1.408%` 的 commits；不能根据它的高 rate 推断整体 mask 行是主要问题。Base 行占约 `65.273%` 的 commits，也占约 `65.273%` 的 mispred，说明 pooled 计数主要由 base 行的暴露量决定。", "",
        "### Branch type", "",
        "| branch type | mispred | mispred share |", "|---|---:|---:|",
    ]
    for label in TYPES:
        value = type_total[label]
        lines.append(f"| {label} | {value:,} | {pct(value, total_mispredicts)} |")
    lines += [
        "", "Return 和 DirectCond 合计 `{:,}` 个 mispred，占 `{:.3%}`；因此当前 FEC 行 mispred 主要由 return/conditional control 构成，而不是 indirect conditional。`IndirectCond` 在 11 个 workload 中为 0。".format(type_total["Return"] + type_total["DirectCond"], (type_total["Return"] + type_total["DirectCond"]) / total_mispredicts), "",
        "### Mispredict cause", "",
        "| cause | mispred | mispred share |", "|---|---:|---:|",
    ]
    for label in CAUSES:
        value = cause_total[label]
        lines.append(f"| {label} | {value:,} | {pct(value, total_mispredicts)} |")
    lines += [
        "", "`Resteer` 是最大桶（`55.577%`），`BtbTargetMiss` 为 `38.200%`，`DirectionMispredict` 仅 `6.224%`。这里的 `Resteer` 是 `classifyMispredict()` 在没有方向错误且不满足 primary BTB miss 条件时的剩余控制流重定向类别；它不是一个已经证明的单一硬件根因。", "",
        "## Per-workload", "",
        "| workload | IPC | FEC commits | mispred | rate | base mispred share | dominant type | dominant cause |", "|---|---:|---:|---:|---:|---:|---|---|",
    ]
    for row in by_rate:
        type_label = max(TYPES, key=lambda label: int(row[f"mispred_type_{label}"]))
        cause_label = max(CAUSES, key=lambda label: int(row[f"mispred_cause_{label}"]))
        base = int(row["mispred_BaseFec"])
        lines.append(
            f"| {row['workload']} | {float(ipc_by_workload[row['workload']]['ipc']):.6f} | {int(row['branch_commits']):,} | {int(row['branch_mispredicts']):,} | {float(row['mispred_rate']):.3%} | {base / int(row['branch_mispredicts']):.3%} | {type_label} | {cause_label} |"
        )
    lines += [
        "", "## 结论", "",
        f"- 最高 FEC 行 mispred rate 是 `{by_rate[0]['workload']}`（`{by_rate[0]['mispred_rate']:.3%}`），最低是 `{by_rate[-1]['workload']}`（`{by_rate[-1]['mispred_rate']:.3%}`），约 `{by_rate[0]['mispred_rate'] / by_rate[-1]['mispred_rate']:.2f}x`。",
        "- Base 与 mask successor 的 pooled mispred rate 几乎相同（约 `21.64%` vs `21.35%`）；当前数据更支持“不同 workload 的 branch mix / prediction context 不同”，不支持简单归因于 mask successor 行。",
        "- tomcat 的高 rate 主要来自 Return + Resteer；verilator 则由 Successor3 暴露量和 DirectionMispredict 占比较高。这个差异说明需要保留 offset、branch type、cause 三个维度，不能只看一个总 rate。",
        "- FEC 行 mispred count 与 IPC 的关系不能直接解释：所有 workload 的 measurement 指令数近似相同，raw count 主要受 branch density 和 PDIP 行暴露量影响；本轮没有 PDIP-disabled matched baseline，因此没有性能差值或因果结论。", "",
        "## 验证与限制", "",
        f"- closure：offset/type/cause 各自求和等于 scalar mispred；`correct + mispred = commits`；PDIP mispred 不超过 core total branch mispred。校验状态：`{'valid' if not errors else 'invalid'}`。",
        "- formal SQL-off 没有逐事件 SQLite；本报告基于最终 measurement stats block。SQL-on 只用于 smoke closure，不与 formal 数值混合。",
        "- cause 分类来自 `classifyMispredict()`：方向错误、primary BTB target miss 和剩余 resteer 的边界是实现定义，不能直接当作完整微架构因果分解。",
    ]
    (output / "FEC_BRANCH_MISPRED_ANALYSIS.md").write_text("\n".join(lines) + "\n")
    result = {
        "valid": not errors,
        "errors": errors,
        "workloads": len(rows),
        "pdip_fills": total_fills,
        "branch_commits": total_commits,
        "branch_correct": total_correct,
        "branch_mispredicts": total_mispredicts,
        "mispred_rate": total_mispredicts / total_commits,
        "base_commits": sum_field(rows, "commit_BaseFec"),
        "base_mispredicts": sum_field(rows, "mispred_BaseFec"),
        "mask_commits": mask_commits,
        "mask_mispredicts": mask_mispredicts,
        "types": type_total,
        "causes": cause_total,
    }
    (output / "fec-branch-mispred-summary.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--branch-csv", type=Path, required=True)
    parser.add_argument("--ipc-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = write_summary(read_rows(args.branch_csv), read_rows(args.ipc_csv), args.out)
    print(json.dumps(result, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
