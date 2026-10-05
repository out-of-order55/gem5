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
import signal


def finish_c(args):
    """C-only measured results; incompatible historical baselines stay out."""
    experiment = args.out.resolve(); runner = args.runner.resolve()
    formal = experiment / "formal"
    env = dict(os.environ, IDEAL_FEC_BTB_ROOT=str(ROOT))
    child = None
    def stop(signum, _frame):
        if child is not None and child.poll() is None:
            child.terminate()
            try: child.wait(timeout=60)
            except subprocess.TimeoutExpired: child.kill(); child.wait()
        raise SystemExit(128 + signum)
    signal.signal(signal.SIGTERM, stop); signal.signal(signal.SIGINT, stop)
    try:
        for action, logfile in (("run", "runner.log"), ("raw", "analysis.log")):
            with (experiment / logfile).open("wb") as log:
                child = subprocess.Popen([sys.executable, str(runner), action, "--out", str(formal)],
                                         cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
                code = child.wait()
            if code: raise subprocess.CalledProcessError(code, child.args)
    except subprocess.CalledProcessError as error:
        (experiment / "pipeline-failure.json").write_text(json.dumps({
            "time": datetime.now().astimezone().isoformat(), "command": error.cmd,
            "exit": error.returncode}, indent=2) + "\n")
        entry(experiment.name, f"## 未完成：{experiment.name}\n\n- C-only 运行/验收失败，保留在 `06_running/{experiment.name}`。见 runner.log、formal/failure.json、pipeline-failure.json；未发布任何 speedup/GeoMean。统计修复后须新 ID 和新 smoke。")
        return 1
    cert = json.loads((formal / "validation.json").read_text())
    if cert["completed"] != 11 or cert["residual_processes"]:
        raise ValueError("C matrix has not passed all completion gates")
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    rows = list(csv.DictReader((formal / "analysis/per-workload-raw.csv").open()))
    with (experiment / "EXPERIMENT.md").open("a") as doc:
        doc.write(f"\n## C-only acceptance\n\n- End: {timestamp}; 11/11 marker/config/ROI/SQLite/lifecycle gates passed; failures/retries=0; no own runner/gem5 remains.\n- Final status: complete C-only measurement. Raw tables/plots generated. Historical baseline binary differs; normalized speedup and GeoMean withheld.\n")
    final = ROOT / "results/prefetch_reproduction/04_btb_fec_btb" / experiment.name
    if final.exists(): raise FileExistsError(final)
    shutil.move(str(experiment), str(final))
    # Preserve the original commands as launch evidence, but rebase current
    # manifest paths and docs so post-archive validation remains copyable.
    for name in ("smoke", "formal"):
        manifest = final / name / "manifest.json"
        data = json.loads(manifest.read_text())
        (manifest.parent / "manifest-at-launch.json").write_text(json.dumps(data, indent=2) + "\n")
        def rebase(value):
            if isinstance(value, str): return value.replace(str(experiment), str(final))
            if isinstance(value, list): return [rebase(v) for v in value]
            if isinstance(value, dict): return {rebase(k): rebase(v) for k, v in value.items()}
            return value
        data = rebase(data); data["original_launch_output"] = str(experiment / name)
        manifest.write_text(json.dumps(data, indent=2) + "\n")
    for doc in (final / "EXPERIMENT.md", final / "smoke/EXPERIMENT.md", final / "formal/EXPERIMENT.md"):
        doc.write_text(doc.read_text().replace(str(experiment), str(final)))
    doc = final / "EXPERIMENT.md"
    doc.write_text(doc.read_text().replace("- Status: `running`", "- Status: `complete`"))
    relative = "04_btb_fec_btb/" + final.name
    text = f"## 已完成 C-only：{final.name}\n\n- {timestamp}，11/11，全部完成标记/真实配置/ROI/SQLite/生命周期闭合通过，无本组 runner/gem5 残留。\n- 仅运行 C：ideal not-taken conditional 在一个 FT 中继续扫描，direct metadata 在线获得，原方向预测器决定方向；未重跑 baseline。\n- [实验记录]({relative}/EXPERIMENT.md)、[逐 workload 原始 CSV]({relative}/formal/analysis/per-workload-raw.csv)、[cycles/IPC/FEC stall/I-cache PNG]({relative}/formal/analysis/cycles-fec-stall.png)、[hit lifecycle PNG]({relative}/formal/analysis/hit-lifecycle.png)；相应 PDF 同目录。\n- T0 历史 binary 与 C SHA256 不同，不能归一化；不发布 speedup/GeoMean 或正提升结论。\n\n"
    columns = ("workload", "cycles", "ipc", "fec_stall", "icache_miss", "metadataHits", "takenRecovered", "coldCond", "squashedMetadataHits", "unresolvedMetadataHits")
    text += "| " + " | ".join(columns) + " |\n| " + " | ".join(["---"] * len(columns)) + " |\n"
    for row in rows: text += "| " + " | ".join(row[k] for k in columns) + " |\n"
    final_runner = Path(str(runner).replace(str(experiment), str(final)))
    text += f"\n```bash\nIDEAL_FEC_BTB_ROOT={ROOT} python3 {final_runner} validate --out {final}/formal\nIDEAL_FEC_BTB_ROOT={ROOT} python3 {final_runner} raw --out {final}/formal\n```\n"
    entry(final.name, text)
    for name in (".ideal-fec-btb-formal-current", ".ideal-fec-btb-smoke-current", ".ideal-fec-btb-implementation-current"):
        pointer = ROOT / name
        if pointer.exists() and pointer.read_text().strip().startswith(str(experiment)):
            pointer.write_text(pointer.read_text().replace(str(experiment), str(final)))
    print(f"C-only complete: {final}", flush=True)
    return 0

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
    ap.add_argument("--c-only", action="store_true", help="out is the experiment root; raw C-only report and archive")
    args = ap.parse_args()
    if args.c_only: return finish_c(args)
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
