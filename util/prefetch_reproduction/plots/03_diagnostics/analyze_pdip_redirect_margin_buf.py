#!/usr/bin/env python3
"""Validate and report 11 frozen buffered-redirect workloads.

Scientific notation in sparse histogram bucket labels is emitted by gem5's
text statistics writer. Count every numeric bucket and enforce exact closure.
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
        elif argv[index] in ("--pdip-buffered-trigger-entries",
                              "--pdip-buffered-trigger-queue-margin"):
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


def sparse_histogram_bins(stats, prefix):
    """Retain emitted labels: large keys are printed with limited precision."""
    bins = {}
    for key, count in stats.items():
        if not key.startswith(prefix):
            continue
        label = key[len(prefix):]
        if label == "samples":
            continue
        try:
            lead = float(label)
        except ValueError as error:
            raise ValueError("invalid histogram bucket: " + key) from error
        require(math.isfinite(lead) and lead >= 0 and lead.is_integer(),
                "invalid histogram lead: " + key)
        require(math.isfinite(count) and count >= 0 and float(count).is_integer(),
                "invalid histogram count: " + key)
        bins[label] = int(count)
    return bins


def check_ftq_lookup(stats, prefix=PDIP + "."):
    count = lambda name: stats[prefix + name]
    require(count("tableLookups") == count("ftqInsertions") ==
            count("branchBlockLookups") + count("nipLookups"),
            "FTQ insertion/query closure")
    require(0 <= count("bufferedTriggerNoSourceLookups") <= count("tableLookups"),
            "no-redirect query count outside total queries")


def check_source_lookup(stats, prefix=PDIP + "."):
    count = lambda name: stats[prefix + name]
    require(count("bufferedTriggerObserved") == sum(count(n) for n in
            ("bufferedTriggerLookups", "bufferedTriggerSourceLookupMissing",
             "bufferedTriggerSourceLookupMismatch")), "source-query binding closure")


def main():
    parser = argparse.ArgumentParser(description="Validate 11 buffer-on workloads; no baseline comparison.")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    require(not args.out.exists(), "use a new analysis output directory")
    manifest = json.loads((root / "provenance.json").read_text())
    for relative, expected in manifest["frozen_sha256"].items():
        require(digest(root / relative) == expected, "changed frozen file: " + relative)
    for record in manifest["external_inputs"]:
        s = Path(record["path"]).stat()
        require([s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] ==
                record["identity"], "changed external input: " + record["path"])
    require(not owned_processes(root), "owned process remains")
    require(not list(root.rglob("*.sqlite*")), "unexpected SQL artifact")
    sys.path[:0] = [str(root / "runtime/util/prefetch_reproduction/plots/05_smoke_setup"),
                    str(root / "runner")]
    from validate_prefetch_metrics_v2 import validate
    from common import stats_blocks
    from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS
    points = list(csv.DictReader((root / "inputs/quick-points.csv").open()))
    require(len(points) == 11 and len({(p["workload"], p["sid"]) for p in points}) == 11,
            "expected 11 frozen workload/SimPoints")
    arm = root / "buffer-on"
    wrapper = json.loads((arm / "run-status.json").read_text())
    require(wrapper["state"] == "complete" and wrapper["exit_code"] == 0 and
            wrapper["expected_runs"] == 11 and all(wrapper["progress"][k] == v for k, v in
            (("complete", 11), ("discovered", 11), ("failed", 0), ("incomplete", 0), ("pending", 0))),
            "buffer-on wrapper incomplete")
    require(not (root / "t0").exists(), "unexpected T0 arm in single-arm plan")
    expected = {arm / "formal" / p["workload"] / "pdip" / ("simpoint-" + p["sid"]) for p in points}
    require({p.parent for p in arm.rglob("gem5.log")} == expected, "scope mismatch")
    # Raw command paths remain at the launch location after later archival.
    launch_root = Path(wrapper["experiment_dir"]).parent
    rows, checks, hashes = [], {}, {}
    redirect_fields = ("bufferedRedirectSeen", "bufferedRedirectIgnored", "bufferedRedirectRejected",
                       "bufferedRedirectDuplicate", "bufferedTriggerLookups", "bufferedTriggerNoSourceLookups",
                       "bufferedTriggerOriginalRedirect", "bufferedTriggerNoSourceTraining")
    for point in points:
        run = arm / "formal" / point["workload"] / "pdip" / ("simpoint-" + point["sid"])
        relative = str(run.relative_to(root))
        for name in ("gem5.log", "stats.txt", "config.json", "config.ini", "command.json",
                     "command.sh", "exit-status.json", "time.txt"):
            path = run / name
            require(path.is_file() and path.stat().st_size, "missing evidence: " + str(path))
            hashes[relative + "/" + name] = digest(path)
        status = json.loads((run / "exit-status.json").read_text())
        require(status["exit_code"] == 0 and status["complete"] and not status["timed_out"] and
                not status["cancelled"], "failed task")
        metrics, evidence = validate(run, "formal")
        checks[relative] = evidence
        config = json.loads((run / "config.json").read_text())
        argv = json.loads((run / "command.json").read_text())
        require(Path(argv[0]) == launch_root / "binary/gem5.fast" and
                Path(argv[2]) == launch_root / "configuration/svr-simpoint-run-x86.py", "wrong binary/config")
        require(argv[1] == "--outdir=" + str(launch_root / relative), "wrong output")
        require("--pdip-buffered-trigger-training" in argv and "--test-insts" not in argv and
                "--pdip-debug-db" not in argv, "wrong formal flags")
        for flag, value in (("--warmup-insts", 10000000), ("--measurement-insts", 100000000),
                            ("--pdip-buffered-trigger-queue-margin", 10)):
            require(int(argv[argv.index(flag) + 1]) == value, "wrong " + flag)
        board = config["board"]
        core = board["processor"]["cores"][1]["core"]
        children = board["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
        require([p["type"] for p in children] == ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"]
                and all(p["cpu"] == core["path"] for p in children), "wrong topology")
        p = children[1]
        require(p["path"] == PDIP and p["pdip_key_mode"] == BASELINE_KEY and
                all(p[k] == v for k, v in BASELINE_PARAMS.items()) and p["buffered_trigger_training"] and
                p["buffered_trigger_entries"] == 6 and p["buffered_trigger_queue_margin"] == 10 and
                not p["target_dictionary"], "wrong buffered configuration")
        pred = core["branchPred"]
        require(pred["btb"]["numEntries"] == 8192 and pred["btb"]["victimBtb"] is None and not any(
                pred.get(k) for k in ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim")), "wrong BTB")
        blocks = stats_blocks(run / "stats.txt")
        require(len(blocks) == 2, "expected warmup and measurement blocks")
        for block, limit in zip(blocks, (10000000, 100000000)):
            require(limit <= block[CORE + "thread_0.numInsts"] <= limit + 12, "wrong ROI")
            c = lambda name: block[PDIP + "." + name]
            require(c("pdipQueueIssued") == c("pdipAccepted") + c("pdipDropped"), "queue closure")
            require(c("pdipAccepted") == c("pdipAcceptedRefills") + c("pdipOutstandingInflight"),
                    "accepted/refill/inflight closure")
            require(c("pdipAcceptedRefills") == c("prefetchMetricsV2.fillSamples") and
                    c("pdipAccepted") == c("prefetchMetricsV2.accepted"), "measured cohort closure")
            require(c("tableLookups") == c("predictorHits") + c("predictorMisses"), "lookup closure")
            if manifest.get("ftq_lookup", False):
                check_ftq_lookup(block)
            if manifest.get("source_lookup", False):
                check_source_lookup(block)
            bins = sparse_histogram_bins(block, PDIP + ".bufferedTriggerLeadCycles::")
            evidence.setdefault("buffer_histograms", []).append({
                "stats_block": len(evidence["buffer_histograms"]),
                "selected": int(c("bufferedTriggerSelected")),
                "samples": int(c("bufferedTriggerLeadCycles::samples")),
                "bin_sum": sum(bins.values()),
                "scientific_notation_bins": {k: v for k, v in bins.items() if "e" in k.lower()},
            })
            require(c("bufferedTriggerSelected") == c("bufferedTriggerTimelySelected") + c("bufferedTriggerFallback")
                    == c("bufferedTriggerLeadCycles::samples") == sum(bins.values()), "selector histogram closure")
            require(c("bufferedRedirectSeen") == c("bufferedTriggerObserved") + sum(c(n) for n in
                    ("bufferedRedirectIgnored", "bufferedRedirectRejected", "bufferedRedirectDuplicate")),
                    "redirect closure")
            require(c("lastTakenTriggers") == 0, "last-taken in buffered training")
            for idle in (0, 2):
                prefix = f"board.cache_hierarchy.l1icaches{idle}.prefetcher.prefetchers1."
                require(not board["processor"]["cores"][idle]["core"]["decoupledFrontEnd"], "service FTQ enabled")
                require(all(block[prefix + n] == 0 for n in ("bufferedTriggerLookups", "bufferedTriggerSelected",
                        "bufferedTriggerTimelySelected", "bufferedTriggerFallback", "bufferedTriggerNoEligibleHistory",
                        "bufferedTriggerNoSourceLookups", "bufferedTriggerOriginalRedirect", "bufferedTriggerNoSourceTraining")),
                        "service CPU lookup/selection/training")
                require(block[prefix + "bufferedRedirectSeen"] == sum(block[prefix + n] for n in
                        ("bufferedTriggerObserved", "bufferedRedirectIgnored", "bufferedRedirectRejected", "bufferedRedirectDuplicate")),
                        "service CPU redirect closure")
                if manifest.get("source_lookup", False):
                    check_source_lookup(block, prefix)
        final = blocks[-1]
        ipc = final[CORE + "commitStats0.numInsts"] / final[CORE + "numCycles"]
        require(math.isclose(ipc, final[CORE + "ipc"], abs_tol=1e-6), "IPC mismatch")
        delta = int(final[PDIP + ".pdipPrefetchFills"] - final[PDIP + ".pdipAcceptedRefills"])
        require(0 <= delta <= blocks[0][PDIP + ".pdipOutstandingInflight"], "legacy fill carry-in mismatch")
        m = next(m for m in metrics if m["instance"] == PDIP)
        buffer = {"bufferedTrigger" + n: int(final[PDIP + ".bufferedTrigger" + n]) for n in BUFFER}
        redirects = {n: int(final[PDIP + "." + n]) for n in redirect_fields}
        rows.append({"workload": point["workload"], "label": LABELS.get(point["workload"],
                     point["workload"].replace("benchbase-", "")), "sid": int(point["sid"]), "ipc": ipc,
                     "instructions": int(final[CORE + "commitStats0.numInsts"]), "cycles": int(final[CORE + "numCycles"]),
                     **{k: v for k, v in m.items() if k not in ("test", "prefetcher", "instance")},
                     **{n: int(final[PDIP + "." + n]) for n in EXTRA}, **buffer, **redirects,
                     **({n: int(final[PDIP + "." + n]) for n in
                          ("ftqInsertions", "branchBlockLookups", "nipLookups")}
                        if manifest.get("ftq_lookup", False) else {}),
                     **({n: int(final[PDIP + "." + n]) for n in
                          ("bufferedTriggerSourceLookupMissing",
                           "bufferedTriggerSourceLookupMismatch")}
                        if manifest.get("source_lookup", False) else {}),
                     "legacy_fill_carry_in": delta})
    require(not owned_processes(root), "owned process appeared during acceptance")
    args.out.mkdir(parents=True)
    write_csv(args.out / "per-workload.csv", rows)
    validation = {"valid": True, "completed_runs": 11, "expected_runs": 11, "arm": "buffer-on",
                  "queue_margin_cycles": 10, "binary_sha256": manifest["frozen_sha256"]["binary/gem5.fast"],
                  "checks": checks, "input_hashes": hashes, "owned_processes": [],
                  "comparison": None, "baseline_registration": False,
                  "analysis_version": "buffer-only-v2-numeric-histogram-labels",
                  "ftq_lookup": manifest.get("ftq_lookup", False),
                  "source_lookup": manifest.get("source_lookup", False),
                  "no_source_lookup_meaning": ("query performed without redirect; not skipped"
                      if manifest.get("ftq_lookup", False) else "legacy implementation"),
                  "analysis_script_sha256": digest(Path(__file__)),
                  "frozen_original_analyzer_sha256": digest(root / "runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py"),
                  "validated_at": datetime.now(timezone.utc).astimezone().isoformat(),
                  "histogram_policy": "All numeric labels, including scientific notation; exact selected=timely+fallback=samples=sum(bins), no tolerance. Lead key precision follows gem5 text output.",
                  "limits": "Single configuration only; raw IPC and outcomes, no speedup/GeoMean or causal comparison."}
    (args.out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(3, 1, figsize=(13, 10))
    names = [r["label"] for r in rows]
    axes[0].bar(names, [r["ipc"] for r in rows])
    axes[0].set_ylabel("IPC (raw)")
    positions = list(range(len(rows)))
    for field, offset, label in (("accuracy", -.2, "PDIP accuracy"), ("timelyRate", .2, "PDIP timely / useful")):
        axes[1].bar([i + offset for i in positions], [(r[field] * 100 if r[field] is not None else float("nan")) for r in rows], width=.4, label=label)
    axes[1].set_xticks(positions, names)
    axes[1].set_ylim(0, 100)
    axes[1].set_ylabel("Rate (%)")
    axes[1].legend()
    axes[2].bar(names, [r["bufferedTriggerTimelySelected"] for r in rows], label="Timely selection")
    axes[2].bar(names, [r["bufferedTriggerFallback"] for r in rows],
                bottom=[r["bufferedTriggerTimelySelected"] for r in rows], label="Fallback")
    axes[2].set_ylabel("Trigger selections")
    axes[2].legend()
    for ax in axes:
        ax.tick_params(axis="x", rotation=25)
    fig.suptitle("Buffered redirect trigger +10 cycles: 11 SimPoints, single configuration")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / ("buffer-on." + suffix), dpi=180)
    plt.close(fig)
    print("Validated 11/11 buffer-on workloads; no baseline comparison.")


if __name__ == "__main__":
    main()
