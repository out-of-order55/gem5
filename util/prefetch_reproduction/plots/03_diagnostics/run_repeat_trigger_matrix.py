#!/usr/bin/env python3
"""Frozen 11-point buf, issue-all encode and buf+encode repeat-line study."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import sys

ARMS = ("buf", "encode", "buf-encode")
SMOKE_ARMS = ("buf-off", "buf", "encode", "buf-encode")
WARMUP, MEASURE = 1_000_000, 10_000_000
CORE = "board.processor.cores1.core"
WRAPPER = "board.cache_hierarchy.l1icaches1.prefetcher"
FDIP, PDIP = WRAPPER + ".prefetchers0", WRAPPER + ".prefetchers1"
FILTER_STATS = ("repeatTriggerChecks", "repeatTriggerSuppressed",
                "repeatTriggerPassed", "repeatTriggerUpdates",
                "repeatTriggerStaleIssues", "repeatTriggerFlushes")


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(path):
    path = path.resolve(strict=True)
    st = path.stat()
    out = dict(path=str(path), size=st.st_size, mtime_ns=st.st_mtime_ns)
    if st.st_size <= 4 * 1024 * 1024:
        out["sha256"] = sha(path)
    return out


def options(arm):
    enabled = arm != "buf-off"
    buffered = arm in ("buf-off", "buf", "buf-encode")
    encoded = arm in ("encode", "buf-encode")
    out = ["--disable-ptw-cache", "--l2-tlb-entries", "1536",
           "--l2-tlb-latency", "8", "--pdip-training-probability", "25",
           "--pdip-key-mode", "unified-trigger", "--pdip-include-returns",
           "--no-pdip-target-encoding-usefulness-feedback"]
    if buffered:
        out += ["--pdip-buffered-trigger-training", "--pdip-buffered-trigger-entries", "6",
                "--pdip-buffered-trigger-queue-margin", "10"]
    else:
        out += ["--pdip-event-trigger-training"]
    if encoded:
        out += ["--pdip-source-relative-target-encoding",
                "--pdip-target-encoding-payload-bits", "60",
                "--pdip-target-encoding-confidence-bits", "2",
                "--pdip-target-encoding-issue-all"]
    else:
        out += ["--pdip-virtual-targets"]
    if enabled:
        out += ["--pdip-repeat-trigger-filter", "--fdip-repeat-trigger-filter"]
    return tuple(out)


def setup(root):
    os.environ.update(PDIP_REPO_ROOT=str(Path.cwd()),
                      PDIP_GEM5_BIN=str(root / "binary/gem5.fast"),
                      PDIP_GEM5_CONFIG=str(root / "runtime-snapshot/gem5-configs/svr-simpoint-run-x86.py"),
                      PDIP_CKPT_ROOT="/data2/cpu_workload/gem5/server_workload")
    runtime = root / "runtime-snapshot/util/prefetch_reproduction"
    sys.path[:0] = [str(runtime), str(runtime / "plots/05_smoke_setup")]
    import common
    common.config_flags = lambda arm: ("--pdip",) if arm in SMOKE_ARMS else ()
    return common


def planned(root, common, smoke=False):
    points = list(csv.DictReader((root / "quick-points.csv").open()))
    require(len(points) == 11 and len({p["workload"] for p in points}) == 11, "eleven fixed points required")
    if smoke:
        points = [p for p in points if p["workload"] == "benchbase-twitter"]
    jobs, inputs = [], {}
    for p in points:
        w, sid = p["workload"], int(p["sid"])
        cp = common._checkpoint_source(w).parent / f"cpt.SimPoint{sid}"
        require((cp / "m5.cpt").is_file(), f"missing checkpoint: {cp}")
        files = list(cp.rglob("*")) + [common.simpoint_directory(w) / n for n in
                ("results.simpts", "results.weights")]
        files += [common._workload_input(w, n) for n in ("vmlinux-final", "ubuntu-image-new_x86_octane.img")]
        for file in files:
            if file.is_file():
                fp = fingerprint(file)
                inputs[fp["path"]] = fp
        for arm in SMOKE_ARMS if smoke else ARMS:
            command = common.command_for_paper(root / ("smoke" if smoke else "formal"),
                w, arm, root / "unused-checkpoints", root / "unused-simpoints", 512, 8, 8192,
                "lru", False, "simpoint", 1_000_000 if smoke else 0, WARMUP, MEASURE,
                sid, pdip_options=options(arm))
            jobs.append(dict(workload=w, sid=sid, arm=arm, command=command))
    return jobs, sorted(inputs.values(), key=lambda x: x["path"])


def verify(root):
    manifest = json.loads((root / "manifest.json").read_text())
    for name, expected in manifest["frozen_sha256"].items():
        require(sha(root / name) == expected, f"frozen file changed: {name}")
    for expected in manifest["inputs"]:
        require(fingerprint(Path(expected["path"])) == expected, f"shared input changed: {expected['path']}")
    return manifest


def prepare(root, common):
    require(not (root / "manifest.json").exists(), "manifest already exists")
    jobs, inputs = planned(root, common)
    smoke, _ = planned(root, common, True)
    files = [root / "binary/gem5.fast", root / "quick-points.csv", root / "provenance.json"]
    for directory in ("code", "runtime-snapshot", "source"):
        files += [p for p in (root / directory).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    manifest = dict(prepared_at=datetime.now().astimezone().isoformat(), warmup=WARMUP,
                    measurement=MEASURE, jobs=jobs, smoke_jobs=smoke, inputs=inputs,
                    frozen_sha256={str(p.relative_to(root)): sha(p) for p in files})
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    verify(root)
    print(f"Prepared {len(jobs)} formal + {len(smoke)} smoke commands; no simulator launched")


def execute(root, common, smoke, concurrency, timeout):
    manifest = verify(root)
    jobs, inputs = planned(root, common, smoke)
    require(jobs == manifest["smoke_jobs" if smoke else "jobs"], "scope/argv drift")
    if not smoke:
        require(inputs == manifest["inputs"], "input drift")
        ready = json.loads((root / "smoke-validation.json").read_text())
        require(ready["passed"] and ready["binary_sha256"] == sha(root / "binary/gem5.fast"), "fresh accepted smoke required")
        for name, expected in ready["evidence_sha256"].items():
            require(sha(root / name) == expected, f"smoke changed: {name}")
        status = json.loads((root / "formal/run-status.json").read_text())
        require(status["state"] in ("starting", "running") and status["expected_runs"] == 33
                and status["jobs"] == concurrency, "matching outer wrapper required")
    out = root / ("smoke" if smoke else "formal")
    require(not list(out.rglob("gem5.log")), "refusing to replace simulation outputs")
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)

    def run(job):
        ok = common._run_paper_job(out, job["workload"], job["arm"],
            root / "unused-checkpoints", root / "unused-simpoints", 512, 8, 8192, "lru",
            False, timeout, False, "simpoint", 1_000_000 if smoke else 0,
            WARMUP, MEASURE, job["sid"], pdip_options=options(job["arm"]))
        return dict(workload=job["workload"], sid=job["sid"], arm=job["arm"], complete=bool(ok))

    results = []
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for future in as_completed([pool.submit(run, job) for job in jobs]):
            results.append(future.result())
    (root / ("smoke-results.json" if smoke else "runner-results.json")).write_text(json.dumps(results, indent=2) + "\n")
    require(len(results) == len(jobs) and all(r["complete"] for r in results), "simulation failures")


def objects(value):
    if isinstance(value, dict):
        if "type" in value and "path" in value:
            yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def read_run(root, common, job, smoke, hashes):
    from pdip_baseline import EVENT_TRIGGER_BASELINE_PARAMS
    from validate_prefetch_metrics_v2 import COUNTERS, SHARED, check_counts, read_counts
    run = root / ("smoke" if smoke else "formal") / job["workload"] / job["arm"] / f"simpoint-{job['sid']}"
    for name in ("stats.txt", "config.json", "command.json", "gem5.log", "exit-status.json", "process.json", "time.txt"):
        p = run / name
        require(p.is_file() and p.stat().st_size, f"missing/empty: {p}")
        hashes[str(p.relative_to(root))] = sha(p)
    status = json.loads((run / "exit-status.json").read_text())
    require(status["complete"] and status["exit_code"] == 0 and not status["timed_out"]
            and not status["cancelled"], f"failed status: {run}")
    log = (run / "gem5.log").read_text(errors="replace")
    marker = "end of short instruction test" if smoke else "end of SimPoint interval"
    require(log.count(marker) == 1 and not re.search(r"fatal:|panic:|Traceback|Assertion .*failed", log), f"bad completion: {run}")
    require(not any(p.suffix in (".db", ".sqlite", ".sqlite3") for p in run.rglob("*")), "unexpected SQL")
    require(json.loads((run / "command.json").read_text()) == job["command"], f"argv drift: {run}")
    cfg = {o["path"]: o for o in objects(json.loads((run / "config.json").read_text()))}
    arm = job["arm"]
    enabled, buffered, encoded = arm != "buf-off", arm != "encode", arm in ("encode", "buf-encode")
    expected = dict(EVENT_TRIGGER_BASELINE_PARAMS, event_trigger_training=not buffered,
        buffered_trigger_training=buffered, ignore_returns=False, repeat_trigger_filter=enabled,
        virtual_targets=not encoded, source_relative_target_encoding=encoded,
        target_encoding_issue_all=encoded, target_encoding_payload_bits=60,
        target_encoding_confidence_bits=2, buffered_trigger_entries=6, buffered_trigger_queue_margin=10)
    for key, val in expected.items():
        require(cfg[PDIP][key] == val, f"PDIP config {key}: {cfg[PDIP][key]} != {val} in {run}")
    require(cfg[PDIP]["cpu"] == CORE and cfg[FDIP]["cpu"] == CORE, "wrong configured CPU")
    require(cfg[FDIP]["repeat_trigger_filter"] == enabled, "FDIP knob mismatch")
    require([x["path"] for x in cfg[WRAPPER]["prefetchers"]] == [FDIP, PDIP], "wrong prefetcher topology")
    require(cfg[CORE + ".branchPred.btb"]["numEntries"] == 8192, "BTB mismatch")
    for key in ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim", "enableVictimBtb"):
        require(not cfg[CORE + ".branchPred"].get(key, False), "unexpected BTB feature")
    for obj in cfg.values():
        require(obj["type"] != "MMUCache", "PTW cache must remain disabled")
        if obj["type"] == "X86TLB":
            require(obj["size"] == (1536 if obj["path"].endswith(".l2") else 64), "TLB size mismatch")
            if obj["path"].endswith(".l2"):
                require(obj["lookup_latency"] == 8, "TLB latency mismatch")
    blocks = common.stats_blocks(run / "stats.txt")
    require(len(blocks) == (1 if smoke else 2), "incorrect complete stats block count")
    if not smoke:
        require(log.count("end of warmup, starting to simulate SimPoint") == 1, "warmup marker missing")
        require(WARMUP <= blocks[0][CORE + ".commitStats0.numInsts"] < WARMUP + 100, "warmup interval mismatch")
    for s in blocks:
        children = [read_counts(s, p) for p in (FDIP, PDIP)]
        total = read_counts(s, WRAPPER)
        for prefix, counts in zip((FDIP, PDIP, WRAPPER), children + [total]):
            check_counts(counts, s, prefix)
        require(all(total[k] == sum(c[k] for c in children) for k in COUNTERS if k not in SHARED), "owner sum closure")
        require(all(c[k] == total[k] for c in children for k in SHARED), "shared demand denominator")
        require(total["demandEpisodes"] == sum(c["timelyEpisodes"] for c in children) + total["demandMissEpisodes"]
                + total["demandUnknownEpisodes"], "episode closure")
        for prefix in (FDIP, PDIP):
            f = {k: int(s[prefix + "." + k]) for k in FILTER_STATS}
            require(f["repeatTriggerChecks"] == f["repeatTriggerPassed"] + f["repeatTriggerSuppressed"], "filter check closure")
            issued = int(s[prefix + ".pfIssued"])
            if enabled:
                require(f["repeatTriggerUpdates"] + f["repeatTriggerStaleIssues"] == issued, "emission epoch closure")
                require(f["repeatTriggerChecks"] > 0 and f["repeatTriggerUpdates"] > 0
                        and f["repeatTriggerFlushes"] > 0, "enabled filter did not execute")
            else:
                require(not any(f.values()), "disabled filter changed state or counted events")
        suppressed = int(s[PDIP + ".repeatTriggerSuppressed"])
        require(s[PDIP + ".tableLookups"] == s[PDIP + ".predictorHits"] + s[PDIP + ".predictorMisses"], "lookup hit/miss closure")
        require(s[PDIP + ".tableLookups"] + suppressed == s[PDIP + ".ftqInsertions"], "FTQ/filter closure")
        require(s[PDIP + ".repeatTriggerPassed"] == s[PDIP + ".tableLookups"] if enabled else True, "passed/lookup closure")
        require(s[PDIP + ".retiredMisses"] == s[PDIP + ".finalizedFECs"] + s[PDIP + ".filteredNoDecodeStall"], "FEC closure")
        require(s[PDIP + ".bufferedTriggerSelected"] == s[PDIP + ".bufferedTriggerTimelySelected"]
                + s[PDIP + ".bufferedTriggerFallback"], "buffer closure")
        require(s[PDIP + ".bufferedRedirectIgnored"] == 0, "Return was ignored")
        pdip_counts = children[1]
        require(pdip_counts["accepted"] == s[PDIP + ".pdipAcceptedRefills"] + s[PDIP + ".pdipOutstandingInflight"], "PDIP accepted closure")
    s = blocks[-1]
    row = dict(workload=job["workload"], simpoint=job["sid"], arm=arm)
    row["instructions"], row["cycles"] = int(s[CORE + ".commitStats0.numInsts"]), int(s[CORE + ".numCycles"])
    expected_insts = 1_000_000 if smoke else MEASURE
    require(expected_insts <= row["instructions"] < expected_insts + 100 and row["cycles"] > 0, "ROI interval mismatch")
    row["ipc"] = row["instructions"] / row["cycles"]
    for owner, prefix in (("fdip", FDIP), ("pdip", PDIP), ("combined", WRAPPER)):
        counts = read_counts(s, prefix)
        for k in ("accepted", "timelyUseful", "lateUseful", "unused", "pending", "unknown",
                  "timelyEpisodes", "demandEpisodes", "demandMissEpisodes", "demandUnknownEpisodes"):
            row[owner + "_" + k] = counts[k]
        row[owner + "_accuracy_pct"] = 100 * (counts["timelyUseful"] + counts["lateUseful"]) / counts["accepted"] if counts["accepted"] else 0
        row[owner + "_coverage_pct"] = 100 * counts["timelyEpisodes"] / counts["demandEpisodes"] if counts["demandEpisodes"] else 0
        if owner != "combined":
            for k in FILTER_STATS:
                row[owner + "_" + k] = int(s[prefix + "." + k])
    for name in ("targetTranslationRequests", "trainingEvents", "criticalBlocks", "ftqInsertions", "tableLookups",
                 "targetAddressOverflows", "targetEncodingVictimEvictions"):
        row[name] = int(s[PDIP + "." + name])
    for name, stat in (("icache_wait", CORE + ".fetchStats0.icacheStallCycles"),
                       ("itlb_wait", CORE + ".fetch.status::itlbWait"),
                       ("l1i_misses", "board.cache_hierarchy.l1icaches1.demandMisses::total")):
        row[name] = int(s[stat])
    if smoke and enabled:
        require(all(row[o + "_repeatTriggerSuppressed"] > 0 for o in ("fdip", "pdip")), "smoke must exercise suppression in both owners")
    return row


def analyze(root, common, smoke):
    manifest = verify(root)
    jobs = manifest["smoke_jobs" if smoke else "jobs"]
    rows, hashes = [], {}
    for job in jobs:
        rows.append(read_run(root, common, job, smoke, hashes))
    expected = 4 if smoke else 33
    require(len(rows) == expected, "incomplete requested scope")
    result = dict(passed=True, completed=len(rows), expected=expected,
        binary_sha256=sha(root / "binary/gem5.fast"), evidence_sha256=hashes,
        scope="fresh 1M short smoke" if smoke else "11 fixed points x 3 arms; 1M warmup + 10M ROI",
        limits=["No old binary baseline reused; three fresh arms all enable both filters and include Return.",
                "No full 11-point filter-off control, so no isolated filter speedup claim.",
                "getPacket is emission, not a guarantee of cache acceptance or useful demand coverage.",
                "One run per point; no statistical significance or full SimPoint weighted claim."])
    out = root / ("smoke-analysis" if smoke else "analysis")
    out.mkdir(exist_ok=True)
    with (out / "per-arm.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    if smoke:
        (root / "smoke-validation.json").write_text(json.dumps(result, indent=2) + "\n")
    else:
        paired = []
        for w in dict.fromkeys(r["workload"] for r in rows):
            group = {r["arm"]: r for r in rows if r["workload"] == w}
            require(set(group) == set(ARMS), "missing comparison arm")
            r = dict(workload=w, simpoint=group["buf"]["simpoint"])
            for arm, data in group.items():
                r[arm + "_ipc"] = data["ipc"]
                r[arm + "_ipc_vs_buf_pct"] = 100 * (data["ipc"] / group["buf"]["ipc"] - 1)
                for metric in ("pdip_accuracy_pct", "combined_coverage_pct", "targetTranslationRequests",
                               "pdip_repeatTriggerSuppressed", "fdip_repeatTriggerSuppressed"):
                    r[arm + "_" + metric] = data[metric]
            paired.append(r)
        geo = {a: 100 * (math.exp(sum(math.log(r[a + "_ipc"] / r["buf_ipc"]) for r in paired) / 11) - 1) for a in ARMS}
        result["ipc_geomean_vs_current_buf_pct"] = geo
        with (out / "per-point.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(paired[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(paired)
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axes = plt.subplots(3, 1, figsize=(12, 10))
        names = [r["workload"].replace("benchbase-", "").replace(".no_security_features", "") for r in paired]
        for i, (arm, color) in enumerate(zip(ARMS, ("#547a9c", "#bc8853", "#4b8b72"))):
            axes[0].bar([x + (i - 1) * .25 for x in range(12)],
                [r[arm + "_ipc_vs_buf_pct"] for r in paired] + [geo[arm]], .25, label=arm, color=color)
            axes[1].bar([x + (i - 1) * .25 for x in range(11)],
                [r[arm + "_pdip_accuracy_pct"] for r in paired], .25, label=arm, color=color)
            axes[2].bar([x + (i - 1) * .25 for x in range(11)],
                [r[arm + "_combined_coverage_pct"] for r in paired], .25, label=arm, color=color)
        axes[0].set_xticks(range(12), names + ["GeoMean"], rotation=35, ha="right", fontsize=7)
        for ax in axes[1:]:
            ax.set_xticks(range(11), names, rotation=35, ha="right", fontsize=7)
        for ax, label in zip(axes, ("IPC vs current filtered buf (%)", "PDIP accuracy (%)", "Combined timely coverage (%)")):
            ax.set_ylabel(label)
            ax.legend(fontsize=8)
        fig.suptitle("Last-issued line filter | all arms include Return | 1M + 10M")
        fig.tight_layout()
        for ext in ("png", "pdf"):
            fig.savefig(out / f"comparison.{ext}", dpi=180)
        plt.close(fig)
        (out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "evidence_sha256"}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "smoke", "run", "validate-smoke", "analyze"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=33)
    parser.add_argument("--timeout", type=int, default=3600)
    args = parser.parse_args()
    require(1 <= args.jobs <= 33 and args.timeout > 0, "jobs must be 1..33 (explicit user scope), timeout positive")
    root = args.root.resolve()
    common = setup(root)
    if args.action == "prepare":
        prepare(root, common)
    elif args.action in ("smoke", "run"):
        execute(root, common, args.action == "smoke", args.jobs, args.timeout)
    else:
        analyze(root, common, args.action == "validate-smoke")


if __name__ == "__main__":
    main()
