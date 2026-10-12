#!/usr/bin/env python3
"""Validate all frozen PDIP measurements and recover missing supervisor metadata.

Analysis v2 preserves run-status.json, uses per-task evidence for an orphaned
T0, and compares refill counters within the measured accepted cohort. It never
claims an unobserved supervisor exit code or changes the simulator statistics.
"""

import argparse
import copy
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sys


CORE = "board.processor.cores1.core."
PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1"
LABELS = {"kafka.final": "kafka", "tomcat.dacapo-new": "tomcat",
          "benchbase-tpcc2.no_security_features": "tpcc2"}
BUFFER = ("Observed Selected TimelySelected Fallback NoEligibleHistory Squashed").split()
EXTRA = ("pdipQueueIssued pdipAccepted pdipDropped pdipAcceptedRefills "
         "pdipOutstandingInflight pdipPrefetchFills tableLookups predictorHits "
         "predictorMisses criticalBlocks trainingEvents").split()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest() if hasattr(
            hashlib, "file_digest") else _digest_chunks(handle)


def _digest_chunks(handle):
    value = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        value.update(chunk)
    return value.hexdigest()


def owned_processes(root):
    remaining = []
    for directory in Path("/proc").iterdir():
        if not directory.name.isdecimal() or int(directory.name) == os.getpid():
            continue
        try:
            argv = (directory / "cmdline").read_bytes().decode(errors="replace").split("\0")
            if any(str(root) in arg or root.name in Path(arg.split("=", 1)[-1]).parts
                   for arg in argv) and any(
                    Path(arg).name in ("gem5.fast", "run_prefetchers.py",
                                       "run_pdip_buffered_refill_arm.py",
                                       "run_experiment.py", "run_experiment.sh",
                                       "launch-user.sh", "buffer-on-launch-user.sh")
                    for arg in argv):
                remaining.append({"pid": int(directory.name), "argv": argv})
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    return remaining


def normalized_config(config):
    result = copy.deepcopy(config)
    result["board"].pop("readfile")  # Per-run output path; file bytes checked separately.
    for cache in result["board"]["cache_hierarchy"]["l1icaches"]:
        for prefetcher in cache["prefetcher"]["prefetchers"]:
            if prefetcher["type"] == "PriorityDirectedPrefetcher":
                prefetcher.pop("buffered_trigger_training")
    return result


def normalized_command(argv):
    result, index = [], 3
    while index < len(argv):
        if argv[index] == "--pdip-buffered-trigger-training":
            index += 1
        elif argv[index] == "--pdip-buffered-trigger-entries":
            index += 2
        else:
            result.append(argv[index])
            index += 1
    return result


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--analysis-id", required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    require(not args.out.exists(), "use a new analysis output directory")
    provenance = json.loads((root / "provenance.json").read_text())
    for relative, expected in provenance["frozen_sha256"].items():
        require(digest(root / relative) == expected, "changed frozen artifact: " + relative)
    for record in provenance["external_inputs"]:
        s = Path(record["path"]).stat()
        require([s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] ==
                record["identity"], "changed external input: " + record["path"])
    # Use the frozen validator and its frozen common.py, not the dirty worktree.
    sys.path[:0] = [str(root / "runtime/util/prefetch_reproduction/plots/05_smoke_setup"),
                    str(root / "runner")]
    from validate_prefetch_metrics_v2 import validate
    from common import stats_blocks
    from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS

    points = list(csv.DictReader((root / "inputs/quick-points.csv").open()))
    require(len(points) == 11 and len({(p["workload"], p["sid"]) for p in points}) == 11,
            "expected 11 distinct frozen workload/SimPoint selections")
    require(not owned_processes(root), "owned launcher/runner/gem5 process remains")
    require(not list(root.rglob("*.sqlite*")), "unexpected SQL output")
    hashes = {"provenance.json": digest(root / "provenance.json")}
    statuses, reconciliation, checks, raw, rows, buffer_rows = {}, {}, {}, [], [], []
    for arm in ("t0", "buffer-on"):
        status_path = root / arm / "run-status.json"
        status = json.loads(status_path.read_text())
        statuses[arm] = status
        hashes[str(status_path.relative_to(root))] = digest(status_path)
        require(status["expected_runs"] == 11 and
                all(status["progress"][k] == v for k, v in
                    (("complete", 11), ("discovered", 11), ("failed", 0),
                     ("incomplete", 0), ("pending", 0))), "incomplete wrapper scope")
        normal = status["state"] == "complete" and status["exit_code"] == 0
        require(normal or (arm == "t0" and status["state"] == "orphaned" and
                            status["exit_code"] is None), "failed supervisor")
        reconciliation[arm] = {"original_state": status["state"],
                               "observed_supervisor_exit_code": status["exit_code"],
                               "completion_basis": "supervisor" if normal else "all per-task evidence",
                               "supervisor_record_modified": False, "tasks": []}
        expected = {root / arm / "formal" / p["workload"] / "pdip" /
                    ("simpoint-" + p["sid"]) for p in points}
        require({p.parent for p in (root / arm / "formal").rglob("gem5.log")} == expected,
                "workload/SimPoint scope mismatch")
        require(digest(root / arm / "formal/quick-points.csv") ==
                digest(root / "inputs/quick-points.csv"), "selection file differs")

    launch_root = Path(statuses["t0"]["experiment_dir"]).parent
    require(Path(statuses["buffer-on"]["experiment_dir"]).parent == launch_root,
            "arms used different launch roots")

    def local_artifact(path):
        # Raw config/argv retain the historical path after archival.
        return root / Path(path).relative_to(launch_root)

    for point in points:
        workload, sid = point["workload"], int(point["sid"])
        label = LABELS.get(workload, workload.replace("benchbase-", ""))
        collected = {}
        for arm in ("t0", "buffer-on"):
            run = root / arm / "formal" / workload / "pdip" / f"simpoint-{sid}"
            relative = str(run.relative_to(root))
            for name in ("gem5.log", "stats.txt", "config.json", "config.ini",
                         "command.json", "command.sh", "exit-status.json", "time.txt"):
                path = run / name
                require(path.is_file() and path.stat().st_size, "missing evidence: " + str(path))
                hashes[relative + "/" + name] = digest(path)
            status = json.loads((run / "exit-status.json").read_text())
            require(status["complete"] and status["exit_code"] == 0 and
                    not status["timed_out"] and not status["cancelled"], "failed task")
            reconciliation[arm]["tasks"].append({"run": relative, **status})
            log = (run / "gem5.log").read_text()
            require(not any(t in log for t in ("fatal:", "panic:", "Traceback")), "error marker")
            metrics, evidence = validate(run, "formal")
            checks[relative] = evidence
            config = json.loads((run / "config.json").read_text())
            argv = json.loads((run / "command.json").read_text())
            require(Path(argv[0]) == launch_root / "binary/gem5.fast" and
                    Path(argv[2]) == launch_root / "configuration/svr-simpoint-run-x86.py",
                    "wrong binary/config")
            require(argv[1] == "--outdir=" + str(launch_root / relative) and "--test-insts" not in argv and
                    "--pdip-debug-db" not in argv, "wrong output or formal arguments")
            for flag, expected in (("--warmup-insts", 10000000),
                                   ("--measurement-insts", 100000000)):
                require(int(argv[argv.index(flag) + 1]) == expected, "wrong ROI")
            board = config["board"]
            core = board["processor"]["cores"][1]["core"]
            children = board["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
            require([c["type"] for c in children] ==
                    ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"] and
                    all(c["cpu"] == core["path"] for c in children), "wrong target core/topology")
            p = children[1]
            require(p["path"] == PDIP and p["pdip_key_mode"] == BASELINE_KEY and
                    all(p[k] == v for k, v in BASELINE_PARAMS.items()) and
                    p["buffered_trigger_entries"] == 6 and
                    p["buffered_trigger_training"] == (arm == "buffer-on") and
                    not p["source_relative_target_encoding"] and not p["target_dictionary"],
                    "wrong PDIP configuration")
            pred = core["branchPred"]
            require(pred["btb"]["numEntries"] == 8192 and pred["btb"]["victimBtb"] is None
                    and not any(pred[k] for k in ("enableFecBtb", "enableIdealFecBtb",
                                                  "enableIdealFecBim")), "wrong BTB/oracle")
            blocks = stats_blocks(run / "stats.txt")
            require(len(blocks) == 2, "expected exactly warmup and measurement blocks")
            for block, limit in zip(blocks, (10000000, 100000000)):
                require(limit <= block[CORE + "thread_0.numInsts"] <= limit + 12, "wrong interval")
                count = lambda name: block[PDIP + "." + name]
                require(count("pdipQueueIssued") == count("pdipAccepted") + count("pdipDropped"),
                        "queue closure")
                require(count("pdipAccepted") == count("pdipAcceptedRefills") +
                        count("pdipOutstandingInflight"), "accepted/refill/inflight closure")
                require(count("pdipAcceptedRefills") == count("prefetchMetricsV2.fillSamples") and
                        count("pdipAccepted") == count("prefetchMetricsV2.accepted"),
                        "independent measured cohort closure")
                require(count("tableLookups") == count("predictorHits") + count("predictorMisses"),
                        "lookup closure")
                buffer = {n: int(count("bufferedTrigger" + n)) for n in BUFFER}
                histogram = {k: v for k, v in block.items() if
                             k.startswith(PDIP + ".bufferedTriggerLeadCycles::") and
                             k.rsplit("::", 1)[1].isdecimal()}
                require(buffer["Selected"] == buffer["TimelySelected"] + buffer["Fallback"] ==
                        count("bufferedTriggerLeadCycles::samples") == sum(histogram.values()),
                        "buffer selection closure")
                require(buffer["Selected"] > 0 if arm == "buffer-on" else
                        all(v == 0 for v in buffer.values()), "wrong buffer activity")
            final = blocks[-1]
            c = next(m for m in metrics if m["instance"] == PDIP)
            ipc = final[CORE + "commitStats0.numInsts"] / final[CORE + "numCycles"]
            require(math.isclose(ipc, final[CORE + "ipc"], abs_tol=1e-6), "wrong IPC")
            refill_delta = int(final[PDIP + ".pdipPrefetchFills"] -
                               final[PDIP + ".pdipAcceptedRefills"])
            warmup_inflight = int(blocks[0][PDIP + ".pdipOutstandingInflight"])
            # Legacy per-line fill events can include warmup carry-in. Independent
            # request-based fillSamples above is the exact measured-cohort gate.
            require(0 <= refill_delta <= warmup_inflight, "unexplained legacy fill difference")
            checks[relative]["legacy_fill_carry_in"] = {
                "legacy_minus_measured_refills": refill_delta,
                "warmup_end_inflight": warmup_inflight}
            extra = {n: int(final[PDIP + "." + n]) for n in EXTRA}
            raw.append({"workload": workload, "label": label, "sid": sid, "arm": arm,
                        "instructions": int(final[CORE + "commitStats0.numInsts"]),
                        "cycles": int(final[CORE + "numCycles"]), "ipc": ipc,
                        **{k: v for k, v in c.items() if k not in ("test", "prefetcher", "instance")},
                        **extra, **{"bufferedTrigger" + k: v for k, v in buffer.items()},
                        "legacy_fill_carry_in": refill_delta, "warmup_end_inflight": warmup_inflight})
            collected[arm] = (config, argv, c, ipc, buffer, extra)
        old, new = collected["t0"], collected["buffer-on"]
        require(normalized_config(old[0]) == normalized_config(new[0]), "non-buffer configuration differs")
        require(local_artifact(old[0]["board"]["readfile"]).read_bytes() ==
                local_artifact(new[0]["board"]["readfile"]).read_bytes(), "readfile contents differ")
        require(normalized_command(old[1]) == normalized_command(new[1]), "non-buffer arguments differ")
        ratio = new[3] / old[3]
        rows.append({"workload": workload, "label": label, "sid": sid,
                     "t0_accuracy_pct": old[2]["accuracy"] * 100,
                     "buffer_on_accuracy_pct": new[2]["accuracy"] * 100,
                     "accuracy_change_pp": (new[2]["accuracy"] - old[2]["accuracy"]) * 100,
                     "t0_timely_rate_pct": old[2]["timelyRate"] * 100,
                     "buffer_on_timely_rate_pct": new[2]["timelyRate"] * 100,
                     "timely_rate_change_pp": (new[2]["timelyRate"] - old[2]["timelyRate"]) * 100,
                     "t0_ipc": old[3], "buffer_on_ipc": new[3],
                     "ipc_ratio": ratio, "ipc_change_pct": (ratio - 1) * 100})
        b = new[4]
        buffer_rows.append({"workload": workload, "label": label, "sid": sid,
                            **b, "timely_selected_pct": b["TimelySelected"] / b["Selected"] * 100,
                            "no_history_pct": b["NoEligibleHistory"] /
                            (b["Selected"] + b["NoEligibleHistory"]) * 100,
                            "training_events": new[5]["trainingEvents"]})

    require(not owned_processes(root), "owned process appeared during acceptance")
    ratio = math.exp(sum(math.log(r["ipc_ratio"]) for r in rows) / len(rows))
    totals = {}
    for arm in ("t0", "buffer-on"):
        current = [r for r in raw if r["arm"] == arm]
        names = ("accepted", "timelyUseful", "lateUseful", "unused", "otherClosed",
                 "unknown", "pending", "trainingEvents", "pdipQueueIssued", "pdipDropped")
        total = {n: sum(r[n] for r in current) for n in names}
        total["accuracy_pct"] = (total["timelyUseful"] + total["lateUseful"]) / total["accepted"] * 100
        total["timely_rate_pct"] = total["timelyUseful"] / (total["timelyUseful"] + total["lateUseful"]) * 100
        totals[arm] = total
    buffer_totals = {n: sum(r[n] for r in buffer_rows) for n in BUFFER}
    buffer_totals["timely_selected_pct"] = buffer_totals["TimelySelected"] / buffer_totals["Selected"] * 100
    buffer_totals["no_history_pct"] = buffer_totals["NoEligibleHistory"] / (
        buffer_totals["Selected"] + buffer_totals["NoEligibleHistory"]) * 100
    args.out.mkdir(parents=True)
    write_csv(args.out / "per-workload.csv", rows + [{"workload": "GeoMean", "label": "GeoMean",
               "ipc_ratio": ratio, "ipc_change_pct": (ratio - 1) * 100}])
    write_csv(args.out / "raw-counts.csv", raw)
    write_csv(args.out / "buffer-selection.csv", buffer_rows)
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    validation = {"valid": True, "analysis_id": args.analysis_id, "analysis_version": 2,
                  "validated_at": now, "measurement_root": str(root), "completed_runs": 22,
                  "expected_runs": 22, "failures": 0, "owned_processes": [],
                  "binary_sha256": provenance["frozen_sha256"]["binary/gem5.fast"],
                  "ipc_ratio_geomean": ratio, "ipc_change_geomean_pct": (ratio - 1) * 100,
                  "pdip_count_totals": totals, "buffer_selection_totals": buffer_totals,
                  "baseline_registration": False, "original_wrapper_states": {
                      a: s["state"] for a, s in statuses.items()},
                  "completion_policy": "All 22 tasks must pass exit0, unique markers, exact frozen scope, ROI, config and closures. Missing T0 supervisor exit is recovered only from all tasks; original status remains untouched.",
                  "refill_policy": "acceptedRefills=V2.fillSamples; legacy fill minus measured refill bounded by warmup inflight; legacy carry-in is excluded from accuracy and timelyRate.",
                  "metric_definitions": {"accuracy": "(timelyUseful+lateUseful)/accepted",
                                         "timelyRate": "timelyUseful/(timelyUseful+lateUseful)",
                                         "ipc": "core1 committed instructions / cycles"},
                  "input_hashes": hashes, "checks": checks}
    (args.out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    (args.out / "completion-reconciliation.json").write_text(json.dumps(reconciliation, indent=2) + "\n")
    (args.out / Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (args.out / "analysis-sha256.json").write_text(json.dumps({
        "script": Path(__file__).name, "sha256": digest(Path(__file__))}, indent=2) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    positions = list(range(len(rows)))
    names = [r["label"] for r in rows]
    figure, axes = plt.subplots(3, 1, figsize=(13, 10))
    for axis, key, ylabel in ((axes[0], "accuracy", "PDIP accuracy (%)"),
                              (axes[1], "timely_rate", "PDIP timely / useful (%)")):
        axis.bar([i - .2 for i in positions], [r["t0_" + key + "_pct"] for r in rows],
                 width=.4, label="T0 (baseline PDIP)", color="#7c8da5")
        axis.bar([i + .2 for i in positions], [r["buffer_on_" + key + "_pct"] for r in rows],
                 width=.4, label="Buffer on", color="#3385b9")
        axis.set_xticks(positions)
        axis.set_xticklabels(names, rotation=25, ha="right")
        axis.set_ylim(0, 100)
        axis.set_ylabel(ylabel)
        axis.legend(loc="upper left", fontsize=9)
        axis.grid(axis="y", alpha=.18)
        axis.set_axisbelow(True)
    values = [r["ipc_change_pct"] for r in rows] + [(ratio - 1) * 100]
    bars = axes[2].bar(names + ["GeoMean"], values,
                       color=["#c95d5a" if v < 0 else "#328b68" for v in values])
    for bar, value in zip(bars, values):
        axes[2].annotate(f"{value:+.2f}", (bar.get_x() + bar.get_width() / 2, value),
                         ha="center", va="bottom" if value >= 0 else "top", fontsize=9)
    axes[2].axhline(0, color="black", linewidth=.7)
    axes[2].set_ylabel("IPC change over T0 (%)")
    axes[2].tick_params(axis="x", rotation=25)
    axes[2].set_ylim(min(values) - 1, max(values) + 1)
    figure.suptitle("Per-refill buffered trigger vs baseline PDIP: 11 matched SimPoints")
    figure.tight_layout()
    for extension in ("png", "pdf"):
        figure.savefig(args.out / ("pdip-comparison." + extension), dpi=180)
    plt.close(figure)
    print(json.dumps({k: validation[k] for k in ("valid", "completed_runs", "ipc_change_geomean_pct",
                                                "pdip_count_totals", "buffer_selection_totals")}, indent=2))


if __name__ == "__main__":
    main()
