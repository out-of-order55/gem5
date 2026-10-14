#!/usr/bin/env python3
"""Report user-requested historical IPC ratios from a complete accepted snapshot.

Different binaries remain historical observations, not a reusable controlled
baseline. No simulation is launched and no baseline registry is modified.
"""

import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path

from snapshot_pdip_buf_va_walk import (
    CPU, PDIP, owned_processes, require, sha256_file, stats_blocks, write_csv,
)


def metrics(run):
    config = json.loads((run / "config.json").read_text())
    require(config["board"]["processor"]["cores"][1]["core"]["path"] + "." == CPU,
            "wrong measurement core")
    require(config["board"]["cache_hierarchy"]["l1icaches"][1]
            ["prefetcher"]["prefetchers"][1]["path"] + "." == PDIP,
            "wrong PDIP instance")
    blocks = stats_blocks(run / "stats.txt")
    require(len(blocks) == 2, "expected warmup and measurement stats")
    stats = blocks[-1]
    fields = {"instructions": CPU + "commitStats0.numInsts", "cycles": CPU + "numCycles"}
    fields.update({"pdip_" + name: PDIP + "prefetchMetricsV2." + name
                   for name in ("accepted", "timelyUseful", "lateUseful", "unknown", "pending")})
    require(all(math.isfinite(stats[k]) and stats[k] >= 0 and stats[k].is_integer()
                for k in fields.values()), "invalid raw counter")
    result = {name: int(stats[key]) for name, key in fields.items()}
    require(result["cycles"] > 0 and result["pdip_accepted"] > 0, "empty ROI")
    useful = result["pdip_timelyUseful"] + result["pdip_lateUseful"]
    require(0 < useful + result["pdip_unknown"] + result["pdip_pending"]
            <= result["pdip_accepted"], "invalid usefulness counts")
    result.update(ipc=result["instructions"] / result["cycles"],
                  accuracy_pct=100 * useful / result["pdip_accepted"],
                  timely_rate_pct=100 * result["pdip_timelyUseful"] / useful)
    return result


def plot(out, rows, summary):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 10, "axes.spines.top": False,
                         "axes.spines.right": False})
    fig, axes = plt.subplots(3, 1, figsize=(13, 10.5), layout="constrained")
    x = list(range(len(rows) + 1))
    labels = [r["label"] for r in rows]
    ratios = [r["ipc_speedup"] for r in rows] + [summary["ipc_speedup_geomean"]]
    bars = axes[0].bar(x, ratios, color=["#b94747" if v < 1 else "#268477"
                                       for v in ratios[:-1]] + ["#34557b"], width=0.65)
    axes[0].axhline(1, color="#555555", linewidth=1, linestyle="--")
    axes[0].set_ylim(0.9, 1.19)
    axes[0].set_ylabel("IPC current / historical T0")
    axes[0].set_title("IPC speedup vs historical T0 (different binaries)")
    axes[0].set_xticks(x, labels + ["GeoMean"])
    axes[0].bar_label(bars, labels=[f"{v:.4f}x" for v in ratios], padding=3, fontsize=9)
    for ax, field, title in ((axes[1], "accuracy_pct", "PDIP accuracy: useful / accepted"),
                             (axes[2], "timely_rate_pct", "PDIP timeliness: timely / useful")):
        for arm, offset, color, name in (("baseline", -0.2, "#75869c", "Historical PDIP T0"),
                                        ("current", 0.2, "#268477", "Buf + VA + 32KiB MMUCache")):
            ys = [r[arm + "_" + field] for r in rows] + [summary[arm + "_pooled_" + field]]
            ax.bar([i + offset for i in x], ys, width=0.38, color=color, label=name)
        ax.set_ylim(0, 105)
        ax.set_title(title)
        ax.set_ylabel("Percent")
        ax.set_xticks(x, labels + ["Pooled"])
        ax.legend(loc="lower left", fontsize=9)
    for ax in axes:
        ax.tick_params(axis="x", rotation=25)
        ax.set_axisbelow(True)
        ax.grid(axis="y", alpha=0.2)
    fig.suptitle("11/11 accepted workloads: historical observation only\n"
                 "One selected SimPoint per workload; 10M warmup + 100M measurement; "
                 "Pooled rates use summed request counts", fontsize=13)
    for suffix in ("png", "pdf"):
        fig.savefig(out / ("comparison." + suffix), dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    require(not args.out.exists(), "use a new analysis ID/output directory")
    snapshot = args.snapshot.resolve()
    accepted = json.loads((snapshot / "validation.json").read_text())
    require(accepted["status_observed"] == "complete" and
            accepted["validated_current_runs"] == accepted["expected_current_runs"] == 11 and
            accepted["baseline_V2_IPC_counts_identical_to_registered"] == 11 and
            accepted["matching_input_fingerprints"] == 70 and
            not accepted["owned_processes_at_end"], "incomplete or unaccepted snapshot")
    root = Path(accepted["root"])
    require(not owned_processes(root), "owned runner or gem5 process remains")
    status = json.loads((root / "formal/run-status.json").read_text())
    require(status["state"] == "complete" and status["progress"]["complete"] == 11 and
            status["exit_code"] == 0, "wrapper no longer accepted")
    for path, expected in accepted["raw_sha256"].items():
        require(sha256_file(Path(path)) == expected, "changed accepted evidence: " + path)
    for name, expected in accepted["output_sha256"].items():
        require(sha256_file(snapshot / name) == expected, "changed snapshot output: " + name)
    selected = list(csv.DictReader((snapshot / "per-workload.csv").open()))
    require(len(selected) == 11 and len({r["workload"] for r in selected}) == 11 and
            all(r["state"] == "validated" for r in selected), "wrong workload scope")
    rows = []
    for source in selected:
        row = {k: source[k] for k in ("workload", "label", "sid")}
        suffix = "/" + source["workload"] + "/pdip/simpoint-" + source["sid"] + "/stats.txt"
        old, = [Path(p).parent for p in accepted["raw_sha256"]
                if "/t0/formal/" in p and p.endswith(suffix)]
        current = root / "formal/results" / source["workload"] / "pdip" / ("simpoint-" + source["sid"])
        for arm, run in (("baseline", old), ("current", current)):
            for key, value in metrics(run).items():
                require(math.isclose(float(source[arm + "_" + key]), value,
                                     rel_tol=1e-12, abs_tol=1e-10), "snapshot/ROI mismatch")
                row[arm + "_" + key] = value
        row["ipc_speedup"] = row["current_ipc"] / row["baseline_ipc"]
        row["ipc_change_pct"] = 100 * (row["ipc_speedup"] - 1)
        rows.append(row)
    summary = {"ipc_speedup_geomean": math.exp(sum(math.log(r["ipc_speedup"])
                                                  for r in rows) / len(rows))}
    for arm in ("baseline", "current"):
        for name in ("accepted", "timelyUseful", "lateUseful", "unknown", "pending"):
            summary[arm + "_pdip_" + name] = sum(r[arm + "_pdip_" + name] for r in rows)
        useful = summary[arm + "_pdip_timelyUseful"] + summary[arm + "_pdip_lateUseful"]
        summary[arm + "_pooled_accuracy_pct"] = 100 * useful / summary[arm + "_pdip_accepted"]
        summary[arm + "_pooled_timely_rate_pct"] = 100 * summary[arm + "_pdip_timelyUseful"] / useful
    args.out.mkdir(parents=True)
    write_csv(args.out / "per-workload.csv", rows)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    plot(args.out, rows, summary)
    validation = {"analysis_id": args.out.name, "created_at": datetime.now(timezone.utc).isoformat(),
                  "accepted": True, "workloads": len(rows), "historical_observation_only": True,
                  "same_binary": accepted["same_binary"], "binary_sha256": accepted["binary_sha256"],
                  "snapshot": str(snapshot), "snapshot_validation_sha256": sha256_file(snapshot / "validation.json"),
                  "script_sha256": sha256_file(Path(__file__)), "owned_processes": owned_processes(root),
                  "limits": ["Different binaries; not controlled normalization or isolated causality.",
                             "Equal-weight IPC ratio GeoMean over 11 selected SimPoints.",
                             "Accuracy/timeliness pooled by accepted/useful request counts.",
                             "Unknown and pending outcomes remain explicit; accuracy denominator includes all accepted requests.",
                             "No reusable baseline registry update; no new simulation."],
                  "output_sha256": {p.name: sha256_file(p) for p in args.out.iterdir() if p.is_file()}}
    require(not validation["owned_processes"], "owned process appeared during reporting")
    (args.out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
