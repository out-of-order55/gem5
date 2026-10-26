#!/usr/bin/env python3
"""Plot five completed configurations using the archived default FDIP/PDIP pair."""
import argparse
import csv
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

from compare_pdip_five_arms import ARMS, CORE, PF, accepted, sha

PLOTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLOTS / "01_baseline"))
sys.path.insert(0, str(PLOTS / "05_smoke_setup"))
from archive_fdip_pdip_reference import verify as verify_archive
from validate_prefetch_metrics_v2 import COUNTERS, SHARED, check_counts, read_counts
from common import stats_blocks
import matplotlib.pyplot as plt
import numpy as np

COLORS = ("#7c8795", "#3077b6", "#ed9a28", "#38945c", "#cc4c55")
METRICS = (
    ("ipc_speedup_vs_fdip", "IPC speedup vs FDIP", "Speedup (x)", "ipc-speedup", "GeoMean"),
    ("accuracy_pct", "Prefetch accuracy", "Accuracy (%)", "accuracy", "Pooled"),
    ("timely_rate_pct", "Prefetch timeliness", "Timely useful / all useful (%)", "timeliness", "Pooled"),
)
COVERAGE = ("coverage_pct", "Timely demand-episode coverage", "Timely episodes / demand episodes (%)", "coverage", "Pooled")


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def label(workload):
    return workload.removeprefix("benchbase-").replace(".no_security_features", "").replace(".dacapo-new", "").replace(".final", "")


def panel(ax, metric, rows, summary, workloads):
    key, title, ylabel, _, aggregate = metric
    x, width = np.arange(len(workloads) + 1), .16
    for i, arm in enumerate(ARMS):
        values = [next(r[key] for r in rows if r["workload"] == w and r["arm"] == arm) for w in workloads]
        values.append(next(r[key] for r in summary if r["arm"] == arm))
        bars = ax.bar(x + (i - 2) * width, values, width, color=COLORS[i], label=arm, zorder=3)
        ax.bar_label(bars, labels=[f"{v:.3f}" if key.startswith("ipc") else f"{v:.1f}" for v in values],
                     padding=3, fontsize=7, rotation=90)
    ax.axvspan(10.5, 11.5, color="#eef1f5", zorder=0)
    ax.set_xticks(x, [label(w) for w in workloads] + [aggregate], rotation=25, ha="right")
    ax.set_xlim(-.6, len(workloads) + .6)
    ax.set_title(title, loc="left", fontweight="bold", pad=13)
    ax.set_ylabel(ylabel)
    if key.startswith("ipc"):
        ax.set_ylim(.90, 1.43)
        ax.axhline(1, color="#444444", linewidth=.8, zorder=2)
    else:
        ax.set_ylim(0, 110)
        ax.set_yticks(np.arange(0, 101, 20))
    ax.grid(axis="y", alpha=.2, zorder=0)
    ax.spines[["top", "right"]].set_visible(False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--feature-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rate-aggregate", choices=("pooled", "geomean"), default="pooled")
    parser.add_argument("--coverage-only", action="store_true")
    a = parser.parse_args()
    selected_metrics = (COVERAGE,) if a.coverage_only else METRICS
    metrics = tuple(m[:4] + ("GeoMean",) for m in selected_metrics) if a.rate_aggregate == "geomean" else selected_metrics
    baseline, feature = a.baseline_root.resolve(), a.feature_root.resolve()
    verify_archive(baseline)
    feature_hash = accepted(feature, True)
    archive = json.loads((baseline / "archive-validation.json").read_text())
    points = list(csv.DictReader((baseline / "baseline-pdip.csv").open()))
    assert len(points) == 11
    fdip_csv = {(r["workload"], r["sid"]): float(r["ipc"]) for r in csv.DictReader((baseline / "baseline-fdip.csv").open())}
    workloads = [p["workload"] for p in points]
    rows, evidence, inputs = [], {}, {}
    for p in points:
        w, sid = p["workload"], p["sid"]
        for arm, source_arm in zip(ARMS, ("fdip", "pdip", "buf", "encode", "buf-encode")):
            root = baseline if source_arm in ("fdip", "pdip") else feature
            run = root / "formal" / w / source_arm / ("simpoint-" + sid)
            for name in ("config.json", "stats.txt", "gem5.log", "command.json", "exit-status.json"):
                evidence[str((run / name).resolve())] = sha(run / name)
            log = (run / "gem5.log").read_text()
            assert log.count("end of SimPoint interval") == log.count("end of warmup, starting to simulate SimPoint") == 1
            status = json.loads((run / "exit-status.json").read_text())
            assert status["complete"] and status["exit_code"] == 0 and not status["timed_out"] and not status["cancelled"]
            argv = json.loads((run / "command.json").read_text())
            keys = ("--kernel", "--disk", "--checkpoint-dir", "--simpoint-dir", "--warmup-insts", "--measurement-insts")
            selected_inputs = {k: argv[argv.index(k) + 1] for k in keys}
            if w in inputs:
                assert inputs[w] == selected_inputs
            inputs[w] = selected_inputs
            cfg = json.loads((run / "config.json").read_text())
            wrapper = cfg["board"]["cache_hierarchy"]["l1icaches"][1]["prefetcher"]
            assert wrapper["path"] == PF
            children = wrapper["prefetchers"]
            assert all(c["cpu"] == CORE for c in children)
            blocks = stats_blocks(run / "stats.txt")
            assert len(blocks) == 2
            assert 10_000_000 <= blocks[0][CORE + ".commitStats0.numInsts"] < 10_000_100
            for block in blocks:
                total = read_counts(block, PF)
                check_counts(total, block, PF)
                child_counts = [read_counts(block, c["path"]) for c in children]
                for c, counts in zip(children, child_counts):
                    check_counts(counts, block, c["path"])
                assert all(total[k] == sum(c[k] for c in child_counts) for k in COUNTERS if k not in SHARED)
                assert all(c[k] == total[k] for c in child_counts for k in SHARED)
                assert total["demandEpisodes"] == total["timelyEpisodes"] + total["demandMissEpisodes"] + total["demandUnknownEpisodes"]
            s = blocks[-1]
            counts = read_counts(s, PF)
            inst, cycles = (int(s[CORE + k]) for k in (".commitStats0.numInsts", ".numCycles"))
            assert 100_000_000 <= inst < 100_000_100 and cycles > 0
            ipc = inst / cycles
            if arm == "FDIP":
                assert ipc == fdip_csv[(w, sid)]
            if arm == "PDIP":
                assert ipc == float(p["ipc"])
            t, late, accepted_count = (counts[k] for k in ("timelyUseful", "lateUseful", "accepted"))
            assert accepted_count > 0 and t + late > 0
            rows.append(dict(workload=w, sid=sid, arm=arm, ipc=ipc, instructions=inst, cycles=cycles,
                ipc_speedup_vs_fdip=ipc / fdip_csv[(w, sid)], ipc_speedup_vs_pdip=ipc / float(p["ipc"]),
                accepted=accepted_count, timelyUseful=t, lateUseful=late,
                unused=counts["unused"], otherClosed=counts["otherClosed"], unknown=counts["unknown"], pending=counts["pending"],
                accuracy_pct=100 * (t + late) / accepted_count, timely_rate_pct=100 * t / (t + late)))
            row = rows[-1]
            for k in ("timelyEpisodes", "demandEpisodes", "demandMissEpisodes", "demandUnknownEpisodes"):
                row[k] = counts[k]
            for owner in ("fdip", "pdip"):
                matching = [c for c in children if (c["type"] == "FetchDirectedPrefetcher") == (owner == "fdip")]
                assert len(matching) <= 1
                row[owner + "_timelyEpisodes"] = read_counts(s, matching[0]["path"])["timelyEpisodes"] if matching else 0
                row[owner + "_coverage_pct"] = 100 * row[owner + "_timelyEpisodes"] / counts["demandEpisodes"]
            row["coverage_pct"] = 100 * counts["timelyEpisodes"] / counts["demandEpisodes"]
    assert len(rows) == 55
    # The completed sources must have no simulator or runner processes left.
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            cmd = path.read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if any(str(r) in cmd for r in (baseline, feature)) and any(t in cmd for t in ("gem5.fast", "run_experiment.py run", "run_repeat_trigger_matrix.py run")):
            raise RuntimeError("Residual source process: " + str(path))
    summary = []
    for arm in ARMS:
        group = [r for r in rows if r["arm"] == arm]
        sums = {k: sum(r[k] for r in group) for k in ("accepted", "timelyUseful", "lateUseful", "timelyEpisodes", "demandEpisodes", "demandMissEpisodes", "demandUnknownEpisodes", "fdip_timelyEpisodes", "pdip_timelyEpisodes")}
        summary.append(dict(arm=arm,
            ipc_speedup_vs_fdip=math.exp(sum(math.log(r["ipc_speedup_vs_fdip"]) for r in group) / 11),
            ipc_speedup_vs_pdip=math.exp(sum(math.log(r["ipc_speedup_vs_pdip"]) for r in group) / 11),
            accuracy_pct=100 * (sums["timelyUseful"] + sums["lateUseful"]) / sums["accepted"],
            timely_rate_pct=100 * sums["timelyUseful"] / (sums["timelyUseful"] + sums["lateUseful"]), **sums))
        for key in ("coverage_pct", "fdip_coverage_pct", "pdip_coverage_pct"):
            numerator = "timelyEpisodes" if key == "coverage_pct" else key.split("_")[0] + "_timelyEpisodes"
            summary[-1][key if key == "coverage_pct" else "pooled_" + key] = 100 * sums[numerator] / sums["demandEpisodes"]
        if a.rate_aggregate == "geomean":
            for key in ("accuracy_pct", "timely_rate_pct", "coverage_pct"):
                summary[-1]["pooled_" + key] = summary[-1][key]
                values = [r[key] for r in group]
                assert all(v > 0 for v in values), "Geometric mean requires positive rates"
                summary[-1][key] = math.exp(sum(math.log(v) for v in values) / len(values))
    a.out.mkdir(parents=True, exist_ok=True)
    write_csv(a.out / "per-workload.csv", rows)
    write_csv(a.out / "summary.csv", summary)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "pdf.fonttype": 42})
    note = "10M warmup + 100M ROI | accuracy/timeliness: all FDIP + PDIP prefetches | cross-version comparison"
    if a.coverage_only:
        note = "10M warmup + 100M ROI | timely coverage: FDIP + PDIP / shared demand episodes | cross-version comparison"
    if a.rate_aggregate == "geomean":
        note += " | GeoMean: equal weight across 11 workload ratios"
    for metric in metrics:
        wide = [dict(workload=w, **{arm: next(r[metric[0]] for r in rows if r["workload"] == w and r["arm"] == arm) for arm in ARMS}) for w in workloads]
        wide.append(dict(workload=metric[4], **{r["arm"]: r[metric[0]] for r in summary}))
        write_csv(a.out / (metric[3] + ".csv"), wide)
        fig, ax = plt.subplots(figsize=(19, 5.8))
        panel(ax, metric, rows, summary, workloads)
        handles, labels = ax.get_legend_handles_labels()
        fig.legend(handles, labels, loc="upper center", ncol=5, frameon=False, bbox_to_anchor=(.5, .995))
        fig.text(.5, .015, note, ha="center", fontsize=9, color="#555555")
        fig.subplots_adjust(top=.83, bottom=.19, left=.055, right=.99)
        for ext in ("png", "pdf"):
            fig.savefig(a.out / (metric[3] + "." + ext), dpi=180)
        plt.close(fig)
    fig, axes = plt.subplots(len(metrics), 1, figsize=(19, 5 * len(metrics)))
    axes = np.atleast_1d(axes)
    for ax, metric in zip(axes, metrics):
        panel(ax, metric, rows, summary, workloads)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=5, frameon=False, bbox_to_anchor=(.5, .995))
    fig.text(.5, .01, note, ha="center", fontsize=10, color="#555555")
    fig.subplots_adjust(top=.945, bottom=.065, left=.055, right=.99, hspace=.48)
    for ext in ("png", "pdf"):
        fig.savefig(a.out / ("overview." + ext), dpi=180)
    plt.close(fig)
    validation = dict(passed=True, completed=55, expected=55, checked_at=datetime.now(timezone.utc).isoformat(),
        baseline_root=str(baseline), feature_root=str(feature), residual_processes=0,
        binary_sha256={"baseline": archive["binary_sha256"], "features": feature_hash},
        statistics_object=PF + ".prefetchMetricsV2", selected_block="last complete block, after warmup reset",
        definitions={"accuracy": "(timelyUseful+lateUseful)/accepted", "timelyRate": "timelyUseful/(timelyUseful+lateUseful)",
            "timelyCoverage": "timelyEpisodes/demandEpisodes; includes timely carry-in episodes, excludes ordinary repeat hits; owner coverage uses shared denominator",
            "ipc_speedup": "core1 committed instructions / cycles, normalized to archived FDIP",
            "aggregate": "Equal-weight geometric mean of 11 workload ratios for all panels" if a.rate_aggregate == "geomean" else "IPC ratio geometric mean; accuracy/timeliness pooled raw counts"},
        checks="archive and source hashes; 55 unique completions; 10M+100M; actual core1 owners; V2 lifecycle/formula and child-sum closures in both stats blocks; baseline CSV IPC equality",
        limits="Base and feature binaries differ; feature arms include Return and both repeat filters. Single point per workload; external inputs paths matched but not rehashed.",
        evidence_sha256=evidence,
        outputs_sha256={p.name: sha(p) for p in a.out.iterdir() if p.is_file() and p.name != "validation.json"})
    (a.out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    print("PASS: 55/55; selected metric figures and CSVs generated")


if __name__ == "__main__":
    main()
