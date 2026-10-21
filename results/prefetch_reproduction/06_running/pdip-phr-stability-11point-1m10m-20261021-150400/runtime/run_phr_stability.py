#!/usr/bin/env python3
"""Freeze, supervise and analyze the fixed 11-point passive PHR collection.

Only the user may start action=run, through run_experiment.sh run. Preparing
and checking a manifest never starts gem5. Existing outputs are never reused.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import time

from analyze_phr_stability import MODES, stats_blocks, write_csv

PREFIX = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1"
CORE = "board.processor.cores1.core"
MARKER = "end of SimPoint interval"


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save(path, obj):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(obj, indent=2) + "\n")
    temp.replace(path)


def identity(path):
    s = path.stat()
    return dict(device=s.st_dev, inode=s.st_ino, size=s.st_size,
                mtime_ns=s.st_mtime_ns, ctime_ns=s.st_ctime_ns)


def prepare(a):
    root, repo = a.root, a.repo
    root.mkdir(parents=True, exist_ok=False)
    for directory in ("binary", "configuration/util", "runtime", "source-evidence", "formal"):
        (root / directory).mkdir(parents=True, exist_ok=True)
    smoke = a.smoke_root.resolve()
    accepted = json.loads((smoke / "smoke-validation.json").read_text())
    assert accepted["passed"] and accepted["smoke_runs"] == 3
    shutil.copy2(smoke / "binary/gem5.fast", root / "binary/gem5.fast")
    shutil.copy2(smoke / "smoke-validation.json", root / "source-evidence/smoke-validation.json")
    for path in (repo / "gem5-configs").glob("*.py"):
        shutil.copy2(path, root / "configuration" / path.name)
    for path in (repo / "gem5-configs/util").glob("*.py"):
        shutil.copy2(path, root / "configuration/util" / path.name)
    for filename in ("run_phr_stability.py", "analyze_phr_stability.py"):
        shutil.copy2(Path(__file__).with_name(filename), root / "runtime" / filename)
    archive = a.archive.resolve()
    shutil.copy2(archive / "baseline-pdip.csv", root / "source-evidence/baseline-pdip.csv")
    points = list(csv.DictReader((archive / "baseline-pdip.csv").open()))
    assert len(points) == 11 and len({(p["workload"], p["sid"]) for p in points}) == 11
    external, runs = {}, []
    for p in points:
        name, sid = p["workload"], int(p["sid"])
        old = archive / "formal" / name / "pdip" / f"simpoint-{sid}" / "command.json"
        # Some archived command.json files retain paper labels whereas gem5
        # actually received canonical workload names. Its startup log is the
        # authoritative executed argv (e.g. kafka.final -> dacapo-kafka).
        actual_log = old.with_name("gem5.log")
        line = next(v for v in actual_log.read_text().splitlines() if v.startswith("command line: "))
        cmd = shlex.split(line.removeprefix("command line: "))
        actual_workload = cmd[cmd.index("--workload") + 1]
        assert int(cmd[cmd.index("--sid") + 1]) == sid
        run = root / "formal" / name / f"simpoint-{sid}"
        cmd[:3] = [str(root / "binary/gem5.fast"), f"--outdir={run}",
                   str(root / "configuration/svr-simpoint-run-x86.py")]
        cmd[cmd.index("--warmup-insts") + 1] = "1000000"
        cmd[cmd.index("--measurement-insts") + 1] = "10000000"
        cmd += ["--phr-stability-db", str(run / "phr"),
                "--phr-call-history-length", "7", "--phr-cond-history-length", "16"]
        paths = [Path(cmd[cmd.index(flag) + 1]) for flag in ("--kernel", "--disk")]
        cpt = Path(cmd[cmd.index("--checkpoint-dir") + 1]) / actual_workload / f"cpt.SimPoint{sid}"
        paths += list(sorted(cpt.rglob("*")))
        assert (cpt / "m5.cpt").is_file() and len(paths) >= 5
        simpoint = Path(cmd[cmd.index("--simpoint-dir") + 1]) / actual_workload
        paths += [simpoint / "results.simpts", simpoint / "results.weights"]
        for path in paths:
            if path.is_file():
                external[str(path.resolve())] = dict(identity=identity(path),
                    sha256=sha(path) if path.name in ("m5.cpt", "results.simpts", "results.weights", "kernel") else None)
        runs.append(dict(workload=name, actual_workload=actual_workload, sid=sid,
                         directory=str(run), command=cmd,
                         baseline_command_sha256=sha(old), executed_log_sha256=sha(actual_log)))
    evidence = root / "source-evidence"
    (evidence / "dirty-source.patch").write_bytes(subprocess.check_output(
        ["git", "diff", "HEAD", "--", "src", "gem5-configs", "SConstruct", "SConscript"], cwd=repo))
    untracked = subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard", "src", "gem5-configs"], cwd=repo).decode().splitlines()
    for rel in untracked:
        dest = evidence / "untracked" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo / rel, dest)
    manifest = dict(schema=1, created_at=now(), repo=str(repo), smoke_root=str(smoke),
        branch=subprocess.check_output(["git", "branch", "--show-current"], cwd=repo).decode().strip(),
        source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo).decode().strip(),
        binary_sha256=sha(root / "binary/gem5.fast"), jobs=a.jobs,
        timeout_seconds=24000, warmup_insts=1000000, measurement_insts=10000000,
        observer="commit-only histories; snapshots frozen at FTQ insertion", runs=runs,
        external_inputs=external)
    manifest["frozen_files"] = {str(p.relative_to(root)): sha(p) for d in ("binary", "configuration", "runtime", "source-evidence")
                                for p in (root / d).rglob("*") if p.is_file()}
    save(root / "manifest.json", manifest)
    command = ["bash", "util/prefetch_reproduction/run_experiment.sh", "run", "--out", str(root / "formal"),
        "--expected-runs", "11", "--jobs", str(a.jobs), "--wall-timeout", "28800", "--",
        sys.executable, str(root / "runtime/run_phr_stability.py"), "--root", str(root), "--action", "run", "--jobs", str(a.jobs)]
    (root / "launch.sh").write_text("#!/bin/sh\nset -eu\ncd " + shlex.quote(str(repo)) + "\nexec " + shlex.join(command) + "\n")
    os.chmod(root / "launch.sh", 0o755)
    scope = "; ".join(f"{r['workload']}:{r['sid']}" for r in runs)
    smoke_cmd = f"python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_phr_stability_smoke.py --root {smoke}"
    analysis_cmd = f"{sys.executable} {root}/runtime/run_phr_stability.py --root {root} --action analyze"
    document = f"""# Passive PHR trigger stability: fixed 11 points

## Identity and timing

- Experiment ID: {root.name}
- Status: planned; prepared only, no formal process started.
- Purpose: Compare DJOLT global, global+conditional path, and call-frozen full-history signatures on identical correct-path FEC events.
- Hypothesis or question: Does the same FEC physical line recur with an identical usable history signature, already trained before its FTQ query?
- Start time (ISO 8601 with timezone): preparation {manifest['created_at']}; actual launch recorded by formal/run-status.json.
- End time (ISO 8601 with timezone): not started; completion will be recorded by runner.
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: {manifest['branch']}
- Source commit: {manifest['source_commit']} plus dirty-source.patch and source-evidence/untracked; pre-existing dirty changes retained, not a clean-commit build.
- Binary path: {root}/binary/gem5.fast
- Binary SHA256: {manifest['binary_sha256']}
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py and util/*.py; FDIP+PDIP baseline event-trigger/raw-VA, 512x8/tag10, train25%, ignore_returns=true, buffering/encoding/repeat filters off, BTB8192, L2TLB1536/8 cycles, PTW cache off. Observer independently includes committed returns; calls7, cond16, signature23 bits. Full exact argv per point in manifest.json. No functional PHR-trigger prefetching yet.

## Scope and launch

- Workload/SimPoint list: {scope}
- Warmup instructions: 1000000 per point.
- Measurement instructions: 10000000 per point, target core1.
- Per-workload timeout: 24000 seconds; outer wall timeout 28800 seconds.
- Concurrency: {a.jobs} configured, at most 11 active jobs; one simulation records all three candidates.
- Launch command: `{shlex.join(command)}`

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| FEC count/stall | {PREFIX} | final stats finalizedFECs/fecDecodeStallCycles; phr.core1.sqlite fec | Correct-path demand FEC before PDIP training filters | Each epoch COUNT(fec) and SUM(stall_cycles) equal its stats block |
| Histories | same PDIP instance | fec.global_sig/local_sig/call_sig/call_global/call_cond | Simultaneous FTQ-frozen candidate signatures | 23-bit bounds; call projection equality; explicit validity and missing/boundary exclusion |
| Query/training order | same PDIP instance | query_order/train_order and ticks | Query before demand, training after confirmation | Previously trained requires train_order strictly less than query_order, including same tick |
| Monitor counters | same PDIP instance | counters and epochs | Queries/calls/returns/conds/FEC/missing/boundary per reset | FEC/missing/boundary counts close to fec rows; every created core DB integrity_check=ok |
| Scope | {CORE} | commitStats0.numInsts each stats block and config.json | 1M warmup, 10M ROI | Each instruction count within 100 instructions; actual params equal frozen plan |

### Smoke validation

- Smoke command: `{smoke_cmd}`; exact simulation argv in {smoke}/smoke-commands.json.
- Expected completion marker: smoke process exits normally; formal marker is end of SimPoint interval.
- Expected values, bounds, or closure relations: all 3 modes nonzero; DB/stat epoch event+cycle closure; exact off/on functional counters; no residual gem5.
- Smoke result and evidence: PASS 3/3 directed smoke, 2220 exact off/on counters, 2/2 C++ history and 2/2 Python replay tests; {smoke}/smoke-validation.json. Full-system wiring still requires formal per-point validation.

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval, exit code zero, 11/11 accepted; no partial aggregate.
- Required nonempty files: gem5.log, stats.txt, config.json, command.json, exit.json, phr.core1.sqlite.
- Required database integrity checks: every created core DB integrity_check=ok; target core1 epoch counts/stall cycles close to every dumped stats block; final ROI valid samples for all modes.
- Required residual-process check: no runner/gem5 processes using this root at completion; gem5 inherits outer runner process group for timeout/signal cleanup.
- Required completed/total count: 11/11, no implicit retries or output reuse; interruption/failure leaves this experiment incomplete.

## Analysis and outputs

- Completion-check command: `bash util/prefetch_reproduction/run_experiment.sh status --out {root}/formal --follow`; then `{analysis_cmd}` checks gates.
- Analysis/CSV command: `{analysis_cmd}`; runner also runs this after all simulations exit.
- Figure command: same analysis command writes analysis/stability.png and stability.pdf with every workload and all three modes.
- Expected per-workload tables/figures: summary.csv, 33 workload/mode rows; per-point per-line.csv, temporal-reuse.csv, fec.csv, validation.json; validation.json and stability.png/pdf for complete scope.
- Normalization and GeoMean rule: stability event ratios per workload; raw count sums only when appropriate; no IPC normalization, speedup or GeoMean in this observational collection. Historical baseline identifies scope/policy, not a matched performance denominator.
- Known limitations and unknown cases: commit-only DJOLT FIFO_RETCNT folding is exact but update stage and absence of distance queue differ from DJOLT; conditional path is new observer, not TAGE internal folded PHR. Local cond path resets at call/return; call-frozen holds global-after-call plus rolling cond snapshot until next call, no return restore. Missing snapshots, reset-boundary snapshots, invalid startup excluded and reported. Warmup initializes histories after checkpoint. Pair of folded components is not the original full path. Index9/tag10 figures are hypothetical bit projections. Temporal association assumes unlimited storage and all FEC training, not PDIP train25%/finite-capacity hits. FEC-only target concentration is not prefetch accuracy. Only surviving base-policy FECs observed; full-query false positives and actual PHR prefetch performance remain unknown.

## Final result

- Final status: planned, user launch required by AGENTS.md.
- Completed/total: 0/11 formal; smoke accepted independently.
- Failed or retried workloads: none started.
- Evidence links: manifest.json; source-evidence/smoke-validation.json; frozen runtime and configuration.
- Interpretation: instrumentation validated; workload stability not measured yet.
- Causal/performance claims and limits: no performance claim; no formal aggregate before 11/11 acceptance.
"""
    for path in (root / "EXPERIMENT.md", root / "formal/EXPERIMENT.md"):
        path.write_text(document)
    print(shlex.join(command))


def verify(root):
    m = json.loads((root / "manifest.json").read_text())
    for rel, digest in m["frozen_files"].items():
        assert sha(root / rel) == digest, f"Frozen input changed: {rel}"
    for path, record in m["external_inputs"].items():
        p = Path(path)
        assert identity(p) == record["identity"], f"External input changed: {path}"
        if record["sha256"]:
            assert sha(p) == record["sha256"], f"External hash changed: {path}"
    assert len(m["runs"]) == 11
    return m


def residual(root):
    found = []
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = path.read_bytes().split(b"\0")
            pid = int(path.parent.name)
            if pid != os.getpid() and args and args[0].endswith(b"gem5.fast") and any(str(root).encode() in v for v in args):
                found.append(pid)
        except (OSError, ValueError):
            pass
    return found


def objects(value):
    if isinstance(value, dict):
        if "type" in value and "path" in value:
            yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def validate_run(run, warmup=1000000, measurement=10000000):
    directory = Path(run["directory"])
    assert json.loads((directory / "exit.json").read_text())["returncode"] == 0
    log = (directory / "gem5.log").read_text()
    assert MARKER in log and f"warmup={warmup}, measurement={measurement}" in log
    cfg = list(objects(json.loads((directory / "config.json").read_text())))
    pf = next(v for v in cfg if v["path"] == PREFIX)
    expected = dict(type="PriorityDirectedPrefetcher", event_trigger_training=True,
        buffered_trigger_training=False, source_relative_target_encoding=False,
        target_encoding_usefulness_feedback=False, ignore_returns=True, repeat_trigger_filter=False,
        table_sets=512, table_assoc=8, tag_bits=10, training_probability=25,
        virtual_targets=True, pdip_key_mode="unified-trigger", phr_call_history_length=7,
        phr_cond_history_length=16, phr_stability_db=str(directory / "phr.core1.sqlite"))
    for field, value in expected.items():
        assert pf[field] == value, (field, pf.get(field), value)
    tlb = next(v for v in cfg if v["path"] == CORE + ".mmu.l2")
    assert tlb["size"] == 1536 and tlb["lookup_latency"] == 8
    btb = next(v for v in cfg if v["path"] == CORE + ".branchPred.btb")
    assert btb["numEntries"] == 8192
    assert not any("mmucache" in v["path"].lower() or "walker_cache" in v["path"].lower() for v in cfg)
    blocks = stats_blocks(directory / "stats.txt")
    assert len(blocks) == 2, "Expected warmup and ROI stats blocks"
    for block, expected_n in zip(blocks, (warmup, measurement)):
        assert abs(int(block[CORE + ".commitStats0.numInsts"]) - expected_n) < 100
    dbpaths = sorted(directory.glob("phr.core*.sqlite"))
    assert len(dbpaths) == 3, "Expected one observer for each of the 3 configured cores"
    for path in dbpaths:
        # All gem5 processes have exited. Make the DB a standalone artifact.
        with sqlite3.connect(path) as db:
            assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with sqlite3.connect(directory / "phr.core1.sqlite") as db:
        epochs = list(db.execute("SELECT epoch,fecs FROM counters ORDER BY epoch"))
        if len(epochs) == len(blocks) + 1:
            assert epochs[0][1] == 0
            epochs = epochs[1:]
        assert len(epochs) == len(blocks)
        for (epoch, count), block in zip(epochs, blocks):
            n, cycles = db.execute("SELECT COUNT(*),COALESCE(SUM(stall_cycles),0) FROM fec WHERE epoch=?", (epoch,)).fetchone()
            assert n == count == int(block[PREFIX + ".finalizedFECs"])
            assert cycles == int(block[PREFIX + ".fecDecodeStallCycles"])


def publish(root, status, details):
    report = Path(json.loads((root / "manifest.json").read_text())["repo"]) / "results/prefetch_reproduction/EXPERIMENT_RESULTS.md"
    start, end = f"<!-- {root.name}:start -->", f"<!-- {root.name}:end -->"
    text = report.read_text()
    body = f"\n状态 `{now()}`：**{status}**。{details}\n"
    assert start in text and end in text
    report.write_text(text[:text.index(start) + len(start)] + body + text[text.index(end):])


def analyze_all(root, manifest):
    assert not residual(root), "Residual gem5 processes"
    for run in manifest["runs"]:
        validate_run(run)
    rows = []
    for run in manifest["runs"]:
        directory = Path(run["directory"])
        out = directory / "analysis"
        subprocess.run([sys.executable, str(root / "runtime/analyze_phr_stability.py"),
            "--db", str(directory / "phr.core1.sqlite"), "--stats", str(directory / "stats.txt"),
            "--prefix", PREFIX, "--workload", run["workload"], "--out", str(out)],
            check=True, stdout=subprocess.DEVNULL)
        group = list(csv.DictReader((out / "summary.csv").open()))
        assert len(group) == 3 and all(int(r["valid"]) > 0 for r in group)
        rows.extend(group)
    out = root / "analysis"
    out.mkdir(exist_ok=True)
    write_csv(out / "summary.csv", rows)
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(3, 1, figsize=(17, 13), sharex=True, layout="constrained")
    for ax, metric, title in zip(axes,
        ("adjacent_same_pct", "learned_before_query_pct", "fec_target_purity_pct"),
        ("Same physical FEC line: adjacent 23-bit signature repeat", "Target association trained before FTQ query (warm seeded, unlimited storage)",
         "Modal target concentration within FEC observations (not prefetch accuracy)")):
        for i, mode in enumerate(MODES):
            group = [r for r in rows if r["mode"] == mode]
            bars = ax.bar([j + (i - 1) * .25 for j in range(11)],
                          [float(r[metric]) if r[metric] else 0 for r in group], .25, label=mode)
            ax.bar_label(bars, labels=[f"{float(r[metric]):.1f}" if r[metric] else "N/A" for r in group], fontsize=6, rotation=90, padding=2)
        ax.set_ylim(0, 115)
        ax.set_ylabel("Percent (%)")
        ax.set_title(title)
    axes[0].legend(loc="upper center", bbox_to_anchor=(.5, 1.3), ncol=3)
    axes[-1].set_xticks(range(11), [r["workload"] for r in manifest["runs"]], rotation=35, ha="right")
    for ext in ("png", "pdf"):
        fig.savefig(out / ("stability." + ext), dpi=160)
    plt.close(fig)
    save(out / "validation.json", dict(passed=True, accepted=11, total=11, ended_at=now(),
        retries=0, residual_gem5=residual(root), rows=len(rows)))
    table = ["", "| workload | mode | 同行相邻重复率 | 查询前已训练关联率 | FEC目标集中度 |", "|---|---|---:|---:|---:|"]
    for r in rows:
        values = [f"{float(r[k]):.2f}%" if r[k] else "N/A" for k in ("adjacent_same_pct", "learned_before_query_pct", "fec_target_purity_pct")]
        table.append("| " + " | ".join([r["workload"], r["mode"], *values]) + " |")
    rel = root.relative_to(Path(manifest["repo"]) / "results/prefetch_reproduction")
    publish(root, "11/11完成并通过闭合检查", "三种历史为观察量；不代表预取准确率或IPC收益。\n" + "\n".join(table) +
        f"\n\n[原始输出]({rel}/formal/) · [CSV]({rel}/analysis/summary.csv) · [PNG]({rel}/analysis/stability.png)\n")
    for path in (root / "EXPERIMENT.md", root / "formal/EXPERIMENT.md"):
        with path.open("a") as handle:
            handle.write(f"\nAcceptance {now()}: COMPLETE 11/11; exit0 and marker all points; all core DB integrity and core1 epoch FEC/stall closures; residual gem5 none, runner exiting; retries0. Analysis: {out}.\n")
    print("PASS: 11/11 accepted; analysis/summary.csv and stability.png/pdf written", flush=True)


def run_all(a, manifest):
    assert a.jobs == manifest["jobs"], "Frozen concurrency differs"
    # Exclusive creation prevents accidental reruns over valid/incomplete output.
    with (a.root / "formal/started.json").open("x") as handle:
        json.dump(dict(started_at=now(), pid=os.getpid(), pgid=os.getpgrp()), handle)
    interrupted = []
    signal.signal(signal.SIGTERM, lambda n, frame: interrupted.append(n))
    signal.signal(signal.SIGINT, lambda n, frame: interrupted.append(n))
    pending, active, failed, done = list(manifest["runs"]), [], [], 0
    publish(a.root, "运行中", "0/11；完成全部门禁后再发布每个workload结果。")
    try:
        while pending or active:
            if interrupted:
                raise RuntimeError(f"Interrupted by {interrupted}")
            while pending and len(active) < a.jobs:
                run = pending.pop(0)
                directory = Path(run["directory"])
                directory.mkdir(parents=True, exist_ok=False)
                save(directory / "command.json", run["command"])
                handle = (directory / "gem5.log").open("w")
                try:
                    process = subprocess.Popen(run["command"], cwd=manifest["repo"], stdout=handle, stderr=subprocess.STDOUT)
                except BaseException:
                    handle.close()
                    raise
                active.append((process, handle, run, time.monotonic(), now()))
            for entry in list(active):
                process, handle, run, start, timestamp = entry
                timeout = time.monotonic() - start > manifest["timeout_seconds"]
                if timeout and process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                if process.poll() is not None:
                    handle.close()
                    save(Path(run["directory"]) / "exit.json", dict(returncode=process.returncode,
                        timeout=timeout, started_at=timestamp, ended_at=now(), pid=process.pid))
                    if process.returncode or timeout:
                        failed.append(run["workload"])
                    done += 1
                    active.remove(entry)
                    print(f"Exited {done}/11: {run['workload']}, rc={process.returncode}, timeout={timeout}", flush=True)
            time.sleep(.5)
    finally:
        for process, handle, run, _, _ in active:
            process.terminate()
        for process, handle, run, _, _ in active:
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            handle.close()
    assert not failed, f"Failed workloads: {failed}; no aggregate published"
    analyze_all(a.root, manifest)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--action", choices=("prepare", "check", "run", "analyze"), required=True)
    p.add_argument("--jobs", type=int, choices=range(1, 17), default=16)
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--archive", type=Path, default=Path("results/prefetch_reproduction/01_baseline/latest-fdip-pdip"))
    p.add_argument("--smoke-root", type=Path)
    a = p.parse_args()
    a.root, a.repo = a.root.resolve(), a.repo.resolve()
    if a.action == "prepare":
        assert a.smoke_root is not None
        prepare(a)
        return
    manifest = verify(a.root)
    if a.action == "check":
        save(a.root / "preflight-check.json", dict(passed=True, checked_at=now(),
             runs=len(manifest["runs"]), frozen_files=len(manifest["frozen_files"]),
             external_inputs=len(manifest["external_inputs"]), launched=False))
        print("PASS: 11 frozen commands and all input identities; no gem5 launched")
    elif a.action == "run":
        try:
            run_all(a, manifest)
        except BaseException as error:
            publish(a.root, "未完成，禁止聚合", str(error))
            raise
    else:
        analyze_all(a.root, manifest)


if __name__ == "__main__":
    main()
