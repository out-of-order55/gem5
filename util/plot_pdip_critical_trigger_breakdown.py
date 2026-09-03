#!/usr/bin/env python3
"""Plot the trigger breakdown of PDIP critical FECs."""

from __future__ import annotations

import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def final_stats(path: Path) -> dict[str, float]:
    blocks: list[dict[str, float]] = []
    current: dict[str, float] = {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("---------- Begin Simulation Statistics"):
            current = {}
        elif line.startswith("---------- End Simulation Statistics"):
            if current:
                blocks.append(current)
        else:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    return blocks[-1]


def section_indices(config: Path) -> tuple[int, int]:
    """Return (active PDIP, monitor-only PDIP) prefetcher indices."""
    section: int | None = None
    active: list[int] = []
    monitor: list[int] = []
    for line in config.read_text(errors="replace").splitlines():
        match = re.match(
            r"\[board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers(\d+)\]$",
            line,
        )
        if match:
            section = int(match.group(1))
            continue
        if line.startswith("["):
            section = None
            continue
        if section is None:
            continue
        if line.strip() == "type=PriorityDirectedPrefetcher":
            active.append(section)
        elif line.strip() == "monitor_only=true":
            monitor.append(section)
    active = [index for index in active if index not in monitor]
    if len(active) != 1 or len(monitor) != 1:
        raise RuntimeError(f"expected one active and one monitor PDIP in {config}")
    return active[0], monitor[0]


def value(stats: dict[str, float], index: int, metric: str) -> float:
    suffix = f"l1icaches1.prefetcher.prefetchers{index}.{metric}"
    return sum(v for k, v in stats.items() if k.endswith(suffix))


def read_rows(root: Path) -> list[dict[str, float | str]]:
    rows: list[dict[str, float | str]] = []
    for workload in sorted(root.iterdir()):
        run_root = workload / "pdip"
        runs = sorted(run_root.glob("simpoint-*/stats.txt")) if run_root.is_dir() else []
        if not runs:
            continue
        stats_path = runs[0]
        active, monitor = section_indices(stats_path.with_name("config.ini"))
        stats = final_stats(stats_path)
        resteer = value(stats, active, "resteerTriggers")
        last_taken = value(stats, active, "lastTakenTriggers")
        critical = value(stats, monitor, "finalizedFECs")
        # criticalBlocks is the exact denominator for the two trigger counters.
        critical = value(stats, active, "criticalBlocks")
        if critical <= 0 or resteer + last_taken <= 0:
            continue
        rows.append({
            "workload": workload.name.removeprefix("benchbase-"),
            "critical_fecs": critical,
            "resteer_triggers": resteer,
            "last_taken_triggers": last_taken,
            "resteer_pct": 100.0 * resteer / (resteer + last_taken),
            "last_taken_pct": 100.0 * last_taken / (resteer + last_taken),
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    out = args.out or args.root / "pdip-critical-trigger-breakdown"
    rows = read_rows(args.root)
    if not rows:
        raise SystemExit("no completed PDIP critical-FEC runs found")

    # A geometric mean of the per-workload resteer shares is the meaningful
    # geomean for this distribution; last-taken is its complement so bars sum
    # to 100 percent.
    geo_resteer = 100.0 * math.prod(
        float(row["resteer_pct"]) / 100.0 for row in rows
    ) ** (1.0 / len(rows))
    geo_last = 100.0 - geo_resteer
    geo_critical = math.prod(float(row["critical_fecs"]) for row in rows) ** (1.0 / len(rows))
    rows_out = rows + [{
        "workload": "geomean",
        "critical_fecs": geo_critical,
        "resteer_triggers": "",
        "last_taken_triggers": "",
        "resteer_pct": geo_resteer,
        "last_taken_pct": geo_last,
    }]

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.with_suffix(".csv").open("w", newline="", encoding="utf-8") as handle:
        fields = ["workload", "critical_fecs", "resteer_triggers",
                  "last_taken_triggers", "resteer_pct", "last_taken_pct"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows_out)

    labels = [str(row["workload"]) for row in rows_out]
    x = list(range(len(rows_out)))
    resteer = [float(row["resteer_pct"]) for row in rows_out]
    last_taken = [float(row["last_taken_pct"]) for row in rows_out]
    fig, ax = plt.subplots(figsize=(14.5, 6.4))
    ax.bar(x, resteer, label="Resteer / mispredict trigger", color="#4c78a8")
    ax.bar(x, last_taken, bottom=resteer,
           label="Last-taken trigger", color="#f58518")
    for i, row in enumerate(rows_out):
        # Keep the count labels above the bars, away from the title and legend.
        ax.text(i, 102.0, f"{float(row['critical_fecs']):,.0f}",
                ha="center", va="bottom", fontsize=7,
                rotation=90 if row["workload"] != "geomean" else 0,
                clip_on=False)
    ax.set_ylabel("Share of PDIP critical FECs (%)")
    ax.set_ylim(0, 116)
    ax.set_xticks(x, labels, rotation=35, ha="right")
    ax.set_title(
        "PDIP critical FEC trigger breakdown\n"
        "criticalBlocks; geomean of per-workload shares",
        pad=26,
    )
    ax.grid(axis="y", alpha=0.3)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, ncol=2, loc="upper center",
              bbox_to_anchor=(0.5, 1.08), borderaxespad=0.0)
    fig.text(
        0.01, 0.01,
        "Numbers above bars: critical FEC count; geomean count is geometric mean.",
        fontsize=8,
    )
    fig.subplots_adjust(left=0.08, right=0.98, bottom=0.27, top=0.78)
    fig.savefig(out.with_suffix(".png"), dpi=220)
    fig.savefig(out.with_suffix(".pdf"))
    plt.close(fig)
    total_critical = sum(float(row["critical_fecs"]) for row in rows)
    print(
        f"rows={len(rows)} critical_total={total_critical:.0f} "
        f"resteer={sum(float(row['resteer_triggers']) for row in rows):.0f} "
        f"last_taken={sum(float(row['last_taken_triggers']) for row in rows):.0f} "
        f"geomean_resteer_pct={geo_resteer:.4f}"
    )
    print(f"wrote {out.with_suffix('.png')}")


if __name__ == "__main__":
    main()
