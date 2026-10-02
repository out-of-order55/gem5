#!/usr/bin/env python3
"""Run matched arms concurrently, enforce completion gates, then analyze/report."""
from __future__ import annotations
import argparse
import csv
import datetime
import fcntl
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
ANALYZER = Path(__file__).with_name("analyze_fec_control_line_window.py")
REPORT = REPO / "results/prefetch_reproduction/EXPERIMENT_RESULTS.md"


def now():
    return datetime.datetime.now().astimezone().isoformat()


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def publish(name, status, details):
    text = REPORT.read_text()
    start, end = f"<!-- {name}:status-start -->", f"<!-- {name}:status-end -->"
    if start not in text or end not in text:
        raise ValueError("experiment report markers are missing")
    REPORT.write_text(text[:text.index(start) + len(start)] +
        f"\n\n状态 `{now()}`：**{status}**。\n\n{details}\n\n" + text[text.index(end):])


def summary(root):
    with (root / "fec-control-line-by-workload.csv").open() as stream:
        rows = [r for r in csv.DictReader(stream) if r["n"] == "8"]
    lines = ["两组各 11/11 workload 完成；全部日志有 `end of SimPoint interval`，"
             "22 个目标 core DB 的 event/cycle 和请求分母闭合，66 个 core DB integrity 均为 ok。",
             "", "以下主表展示 N=8；N=1/2/4/8/16/32 全部保留在 CSV 和图中。N=8 是展示位置，不是因果阈值。",
             "", "| workload | passive FEC stall cycles | passive 窗口覆盖 | active FEC stall cycles | active 窗口覆盖 |",
             "|---|---:|---:|---:|---:|"]
    for name in dict.fromkeys(r["workload"] for r in rows):
        fields = [name]
        for arm in ("passive", "active"):
            selected = [r for r in rows if r["arm"] == arm and r["workload"] == name]
            total = int(selected[0]["total_stall_cycles"])
            union = sum(int(r["stall_cycles"]) for r in selected
                        if r["group"] in ("global_only", "local_only", "global_and_local"))
            fields.extend([f"{total:,}", f"{union / total:.3%}" if total else "undefined"])
        lines.append("| " + " | ".join(fields) + " |")
    with (root / "fec-control-line-geomean.csv").open() as stream:
        geo = {r["arm"]: r for r in csv.DictReader(stream) if r["n"] == "8"}
    fields = ["GeoMean（逐 workload 比例）"]
    for arm in ("passive", "active"):
        value = geo[arm]["control_union_stall_cycle_share"]
        fields.extend(["—", f"{float(value):.3%}" if value else "undefined"])
    lines.append("| " + " | ".join(fields) + " |")
    lines += ["", "Aggregate 按 stall cycles 加总后求比例。GeoMean 独立输出，不堆叠归一化。",
              "全局与局部窗口重叠的周期只计一次；窗口覆盖表示路径关联，不能单独证明控制流造成 stall。",
              "复用距离基于所有实际 L1-I demand 请求，包含投机请求；不将无历史视为严格 cold miss。",
              "active 的预取状态使用 issue/arrival/use/eviction 链核验；passive 不把机会解释为覆盖。"]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--quick-points", type=Path, required=True)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--jobs", type=int, choices=range(1, 17), default=16)
    args = parser.parse_args()
    root, binary, points = args.out.resolve(), args.binary.resolve(), args.quick_points.resolve()
    name = root.name
    root.mkdir(parents=True, exist_ok=True)
    lock = (root / "pipeline.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    manifest_path = root / "run-status.json"
    if manifest_path.exists():
        raise SystemExit("An existing formal manifest is present; inspect it before relaunching.")
    manifest = dict(name=name, status="checking_smoke", pid=os.getpid(), started=now(),
        binary=str(binary), binary_sha256=digest(binary), quick_points=str(points),
        quick_points_sha256=digest(points), jobs_per_arm=args.jobs, execution="parallel",
        warmup_insts=10000000, measurement_insts=100000000,
        btb_entries=8192, timeout_seconds=24000, arms={})
    def save():
        temp = root / "run-status.json.tmp"
        temp.write_text(json.dumps(manifest, indent=2) + "\n")
        temp.replace(root / "run-status.json")
    save()
    controlled = [sys.executable, str(Path(__file__).with_name("validate_fec_control_microbench.py")),
                  "--root", str(root / "microbench")]
    if subprocess.run(controlled, cwd=REPO).returncode:
        manifest.update(status="failed_controlled_trace_gate", finished=now()); save()
        publish(name, "可控小程序门禁失败", "未启动正式实验；检查 microbench verification CSV。")
        return 1
    check = [sys.executable, str(ANALYZER), "--root", str(root / "smoke"), "--smoke", "--check-only"]
    if subprocess.run(check, cwd=REPO).returncode:
        manifest.update(status="failed_smoke_gate", finished=now()); save()
        publish(name, "smoke 门禁失败", "未启动正式实验；检查 smoke verification CSV。")
        return 1
    if digest(binary) != manifest["binary_sha256"]:
        raise ValueError("binary changed after smoke gate")
    env = os.environ.copy()
    env["PDIP_GEM5_BIN"] = str(binary)
    processes = {}
    for arm, config in (("passive", "pdip-monitor"), ("active", "pdip")):
        command = [sys.executable, "util/prefetch_reproduction/run_prefetchers.py",
            "--checkpoint-kind", "simpoint", "--config", config,
            "--pdip-profile", "baseline", "--pdip-debug-db", "--jobs", str(args.jobs),
            "--timeout", "24000", "--btb-entries", "8192",
            "--warmup-insts", "10000000", "--measurement-insts", "100000000",
            "--quick-points", str(points), "--out", str(root / arm)]
        with (root / f"{arm}-runner.log").open("w") as stream:
            process = subprocess.Popen(command, cwd=REPO, env=env,
                stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        processes[arm] = process
        manifest["arms"][arm] = dict(pid=process.pid, command=command, status="running", started=now())
        print(f"{now()} START {arm}: {shlex.join(command)}", flush=True)
    manifest["status"] = "running"; save()
    pending = set(processes)
    while pending:
        details = []
        for arm, process in processes.items():
            logs = list((root / arm).glob("*/*/simpoint-*/gem5.log"))
            texts = [p.read_text(errors="replace") for p in logs]
            complete = sum("end of SimPoint interval" in text for text in texts)
            measurement = sum("end of warmup" in text for text in texts)
            stage = manifest["arms"][arm]
            stage.update(complete=complete, measurement=measurement, started_workloads=len(logs))
            if arm in pending and process.poll() is not None:
                stage.update(status="runner_exited", returncode=process.returncode, finished=now())
                pending.remove(arm)
            details.append(f"{arm}: 完成 {complete}/11，进入 measurement {measurement}/11")
        manifest["last_progress"] = now(); save()
        publish(name, f"两组并行运行，每组 jobs={args.jobs}", "；".join(details) + "。")
        print(f"{now()} PROGRESS " + "; ".join(details), flush=True)
        if pending:
            time.sleep(30)
    manifest["status"] = "validating_and_analyzing"; save()
    if any(p.returncode for p in processes.values()):
        manifest.update(status="failed_runner", finished=now()); save()
        publish(name, "正式 runner 失败", "保留原始日志和部分数据；不生成正式 Aggregate/GeoMean。")
        return 1
    if digest(binary) != manifest["binary_sha256"] or digest(points) != manifest["quick_points_sha256"]:
        raise ValueError("matched experiment inputs changed during execution")
    frozen_analyzer = root / "analysis-scripts" / ANALYZER.name
    analyzer = frozen_analyzer if frozen_analyzer.exists() else ANALYZER
    manifest["analysis_script_sha256"] = digest(analyzer)
    command = [sys.executable, str(analyzer), "--root", str(root), "--quick-points", str(points)]
    with (root / "analysis.log").open("w") as stream:
        rc = subprocess.run(command, cwd=REPO, stdout=stream, stderr=subprocess.STDOUT).returncode
    if rc:
        manifest.update(status="failed_validation_or_analysis", finished=now()); save()
        publish(name, "验收或分析失败", "查看 analysis.log 和 verification CSV；正式汇总结论尚未形成。")
        return rc
    # Runners have exited and their pool workers reaped gem5 children. Check
    # /proc as well before moving the completed artifact directory.
    residual = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid(): continue
        try:
            command_line = proc.joinpath("cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            if str(root) in command_line and ("gem5.fast" in command_line or "run_prefetchers.py" in command_line):
                residual.append(int(proc.name))
        except OSError:
            pass
    if residual:
        manifest.update(status="residual_process_gate_failed", residual_pids=residual); save()
        publish(name, "残留进程门禁失败", f"发现 PID {residual}；保持目录在 06_running。")
        return 1
    details = summary(root)
    destination = REPO / "results/prefetch_reproduction/03_diagnostics" / name
    if destination.exists():
        raise ValueError("completed destination already exists")
    old_relative = str(root.relative_to(REPORT.parent))
    old_absolute = str(root)
    root.rename(destination)
    root = destination
    manifest.update(status="complete", finished=now(), current_output=str(root),
                    current_binary=str(root / binary.relative_to(Path(old_absolute)))
                        if binary.is_relative_to(Path(old_absolute)) else str(binary),
                    residual_pids=[], analysis_command=command)
    for filename in ("fec-control-line-verification.csv", "fec-control-line-metadata.json"):
        path = root / filename
        path.write_text(path.read_text().replace(old_absolute, str(root)))
    save()
    text = REPORT.read_text().replace(old_relative, str(root.relative_to(REPORT.parent)))
    REPORT.write_text(text)
    publish(name, "完成：22/22，已归档 03_diagnostics", details)
    print(f"{now()} COMPLETE {root}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
