#!/usr/bin/env python3
"""Supervise the single ideal arm and publish results only after 11/11 gates."""
from __future__ import annotations
import argparse
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(os.environ.get("IDEAL_FEC_BTB_ROOT", Path(__file__).resolve().parents[4]))


def entry(experiment, text):
    """Update only this experiment's marked block in the shared ledger."""
    ledger = ROOT / "results/prefetch_reproduction/EXPERIMENT_RESULTS.md"
    begin = "<!-- ideal-fec-btb:" + experiment + ":begin -->"
    end = "<!-- ideal-fec-btb:" + experiment + ":end -->"
    original = ledger.read_text()
    block = begin + "\n" + text + "\n" + end
    if begin in original:
        start = original.index(begin); finish = original.index(end, start) + len(end)
        updated = original[:start] + block + original[finish:]
    else:
        updated = original + "\n" + block + "\n"
    ledger.write_text(updated)


def rebase_manifest(path, old):
    file = path / "manifest.json"
    data = json.loads(file.read_text())
    data["original_launch_output"] = str(old)
    for task in data["tasks"]:
        task["out"] = str(path / Path(task["out"]).relative_to(old))
    file.write_text(json.dumps(data, indent=2) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--runner", required=True, type=Path)
    args = ap.parse_args()
    out = args.out.resolve(); runner = args.runner.resolve()
    env = dict(os.environ, IDEAL_FEC_BTB_ROOT=str(ROOT))
    try:
        with (out / "runner.log").open("wb") as log:
            subprocess.run([sys.executable, str(runner), "run", "--out", str(out)],
                           cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        with (out / "analysis.log").open("wb") as log:
            subprocess.run([sys.executable, str(runner), "analyze", "--out", str(out)],
                           cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    except subprocess.CalledProcessError as e:
        (out / "pipeline-failure.json").write_text(json.dumps({"time": datetime.now().astimezone().isoformat(),
            "exit": e.returncode, "command": e.cmd}, indent=2) + "\n")
        entry(out.name, f"## 未完成：{out.name}\n\n- 运行或验收失败；保留在 `06_running/{out.name}`。见 runner.log、failure.json、analysis.log。未发布性能聚合；修复后须新实验 ID，重新 smoke 和正式矩阵。")
        return 1
    # Both gem5 runner and analysis process have exited. Moving their output
    # is now safe; original argv remains as launch provenance.
    final = ROOT / "results/prefetch_reproduction/04_btb_fec_btb" / out.name
    if final.exists(): raise FileExistsError(final)
    shutil.move(str(out), str(final)); rebase_manifest(final, out)
    rows = list(csv.DictReader((final / "analysis/per-workload.csv").open()))
    agg = json.loads((final / "analysis/aggregate.json").read_text())
    total = agg["raw_sums"]
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    with (final / "EXPERIMENT.md").open("a") as f:
        f.write(f"\n## Final archive\n\n- Status: complete; archived {timestamp}.\n- Completed/total: 11/11; marker/config/stats/SQLite/closure/residual gates passed.\n- Final output: {final}\n- Speedup GeoMean: {agg['speedup_geomean']:.9f}\n- Source script for repeat validation/analysis: {runner}\n")
        f.write(f"\n```bash\nIDEAL_FEC_BTB_ROOT={ROOT} python3 {runner} validate --out {final}\nIDEAL_FEC_BTB_ROOT={ROOT} python3 {runner} analyze --out {final}\n```\n")
    relative = "04_btb_fec_btb/" + final.name
    text = f"## 已完成：{final.name}\n\n- 状态：11/11；{timestamp}；全部日志含 `end of SimPoint interval`，最后 ROI stats、生成配置、SQLite integrity/行数闭合均通过；runner/gem5 无残留。\n"
    text += f"- 复用指定 11 个 baseline，不重跑、不读 baseline 动态方向。在线 unlimited/zero-latency direct metadata 后使用原方向预测器，方向历史只提交更新。参数和命令见 [EXPERIMENT.md]({relative}/EXPERIMENT.md)。\n"
    text += f"- 全指标逐 workload 表：[CSV]({relative}/analysis/per-workload.csv)；[speedup PNG]({relative}/analysis/performance.png)、[PDF]({relative}/analysis/performance.pdf)；[IPC/FEC/I-cache 原始值]({relative}/analysis/raw-metrics.png)；[metadata/cold/source 分类]({relative}/analysis/metadata-coverage.png)。\n\n"
    columns = ["workload", "baseline_cycles", "ideal_cycles", "speedup", "cycle_reduction", "baseline_ipc", "ideal_ipc", "baseline_fec_stall", "ideal_fec_stall", "baseline_icache_miss", "ideal_icache_miss", "metadataHits", "takenRecovered", "cold_cond_ratio"]
    text += "| " + " | ".join(columns) + " |\n| " + " | ".join(["---"] * len(columns)) + " |\n"
    for row in rows:
        values = [row[k] if k == "workload" else (f"{float(row[k]):.6g}" if row[k] else "undefined") for k in columns]
        text += "| " + " | ".join(values) + " |\n"
    text += "| GeoMean | - | - | " + f"{agg['speedup_geomean']:.6f}" + " | " + " | ".join(["-"] * (len(columns) - 4)) + " |\n"
    visits = total["fecVisits"]; miss = total["btbMissVisits"]
    text += f"\n- BTB 信息缺失：{miss:.0f}/{visits:.0f} 个 speculative FEC source-line visit；这是访问关联，不能当作 FEC stall 根因比例。\n"
    text += f"- 可恢复范围：direct metadata hit {total['metadataHits']:.0f}，实际 taken target recovered {total['takenRecovered']:.0f}；cold conditional miss visits {total['coldCond']:.0f}/{total['conditionalMissVisits']:.0f}。间接、return、unknown 分别 {total['uncoveredIndirect']:.0f}/{total['uncoveredReturn']:.0f}/{total['uncoveredUnknown']:.0f}；无可信指令边界的选择 {total['boundaryUnknown']:.0f}，所以结果上界只覆盖可识别 metadata。\n"
    text += f"- 真实性能：actual ideal cycles 相对已有 baseline 的 speedup GeoMean 为 {agg['speedup_geomean']:.6f}；raw cycles/FEC/cache/event 只求和，见 aggregate.json。cycle_reduction 和 cold_cond_ratio 为 fraction。metadata hit 多寡不直接证明关键路径，counterfactualMetadataTaken={total['counterfactualMetadataTaken']:.0f} 只描述本次执行方向剩余空间，不改变正式路径，也不作为 speedup。\n"
    text += f"\n```bash\nIDEAL_FEC_BTB_ROOT={ROOT} python3 {runner} validate --out {final}\nIDEAL_FEC_BTB_ROOT={ROOT} python3 {runner} analyze --out {final}\n```\n"
    entry(final.name, text)
    manifest = json.loads((final / "manifest.json").read_text())
    implementation = Path(manifest["binary"]).parent.parent
    busy = False
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit(): continue
        try:
            argv = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
            if Path(argv[0]).name.startswith("gem5.") and manifest["binary"] in argv:
                busy = True
        except OSError: pass
    if (not busy and implementation.parent.name == "06_running" and
            implementation.name.startswith("ideal-fec-btb-implementation-v1-")):
        archive = ROOT / "results/prefetch_reproduction/04_btb_fec_btb" / implementation.name
        if archive.exists(): raise FileExistsError(archive)
        with (implementation / "EXPERIMENT.md").open("a") as f:
            f.write(f"\n- Final status: complete; formal 11/11 passed at {timestamp}; artifacts archived with the formal arm. Original source/binary/script paths retained as a compatibility symlink for copyable launch evidence.\n")
        shutil.move(str(implementation), str(archive))
        implementation.symlink_to(archive, target_is_directory=True)
    (ROOT / ".ideal-fec-btb-formal-current").write_text(str(final) + "\n")
    print(f"complete: {final}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
