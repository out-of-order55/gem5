#!/usr/bin/env python3
"""Compare verified FEC window coverage with the demand-request population."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from analyze_fec_coarse_cause import fraction, geomean, write_csv
from analyze_fec_control_line_window import GROUPS, NS
from finalize_fec_control_line_window import audit


def summarize(root):
    breakdown, _ = audit(root)
    metadata = json.loads((root / "fec-control-line-metadata.json").read_text())
    output = []
    ratios = ("window_stall_cycle_share", "window_event_share", "window_request_share",
              "window_line_visit_share", "window_miss_rate", "outside_miss_rate",
              "stall_share_over_request_share")
    for arm in metadata["arms"]:
        for n in NS:
            per_workload = []
            for workload in (*metadata["workloads"], "Aggregate"):
                selected = [r for r in breakdown if
                            (r["arm"], r["workload"], int(r["n"])) == (arm, workload, n)]
                window = [r for r in selected if r["group"] in GROUPS[:3]]
                outside = next(r for r in selected if r["group"] == "outside_windows")
                row = dict(arm=arm, workload=workload, n=n)
                for metric in ("stall_cycles", "fec_events", "requests", "visits", "misses"):
                    row[f"total_{metric}"] = sum(int(r[metric]) for r in selected)
                    row[f"window_{metric}"] = sum(int(r[metric]) for r in window)
                    row[f"outside_{metric}"] = int(outside[metric])
                row.update(
                    window_stall_cycle_share=fraction(row["window_stall_cycles"], row["total_stall_cycles"]),
                    window_event_share=fraction(row["window_fec_events"], row["total_fec_events"]),
                    window_request_share=fraction(row["window_requests"], row["total_requests"]),
                    window_line_visit_share=fraction(row["window_visits"], row["total_visits"]),
                    window_miss_rate=fraction(row["window_misses"], row["window_requests"]),
                    outside_miss_rate=fraction(row["outside_misses"], row["outside_requests"]))
                row["stall_share_over_request_share"] = fraction(
                    row["window_stall_cycle_share"], row["window_request_share"])
                output.append(row)
                if workload != "Aggregate":
                    per_workload.append(row)
            output.append(dict(arm=arm, workload="GeoMean", n=n,
                **{metric: geomean([r[metric] for r in per_workload]) for metric in ratios}))
    return output, metadata["workloads"], metadata["arms"]


def plot(out, rows, workloads, arms, n):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.ticker import PercentFormatter

    names = [*workloads, "Aggregate", "GeoMean"]
    labels = [w.removeprefix("benchbase-").split(".")[0] for w in names]
    fig, axes = plt.subplots(2, 1, figsize=(15, 8), constrained_layout=True)
    indexed = {(r["arm"], r["workload"], r["n"]): r for r in rows}
    for ax, arm in zip(axes, arms):
        x = np.arange(len(names))
        for offset, field, label, color in (
            (-.2, "window_stall_cycle_share", "Share of all FEC stall cycles", "#4477AA"),
            (.2, "window_request_share", "Share of correct-path L1-I demand requests", "#EEAA33")):
            ax.bar(x + offset, [indexed[arm, w, n][field] for w in names],
                   width=.4, label=label, color=color)
        ax.set_title(f"{arm}: target first {n} dynamic cache-line segments")
        ax.set_xticks(x, labels, rotation=25, ha="right")
        ax.set_ylim(0, 1.03)
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.set_ylabel("Window share")
        ax.grid(axis="y", alpha=.2)
    axes[0].legend(loc="lower right", fontsize=9)
    fig.supxlabel("Aggregate: ratio of summed counts. GeoMean: independent per-workload ratios.")
    for ext in ("png", "pdf"):
        fig.savefig(out / f"fec-control-line-window-population-n{n}.{ext}", dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--n", type=int, choices=NS, default=8)
    args = parser.parse_args()
    state = json.loads((args.root / "run-status.json").read_text())
    if state["status"] != "complete" or state.get("final_record_status") != "verified":
        parser.error("the complete matched experiment must pass all gates first")
    output = args.out or args.root
    output.mkdir(parents=True, exist_ok=True)
    rows, workloads, arms = summarize(args.root)
    write_csv(output / "fec-control-line-window-population.csv", rows)
    plot(output, rows, workloads, arms, args.n)
    for row in rows:
        if row["workload"] == "Aggregate" and row["n"] == args.n:
            print(f"{row['arm']}: stall share={row['window_stall_cycle_share']:.6%}; "
                  f"request share={row['window_request_share']:.6%}; "
                  f"share ratio={row['stall_share_over_request_share']:.6f}")
    print(f"Saved population comparison to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
