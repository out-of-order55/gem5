#!/usr/bin/env python3
"""Plot PDIP FEC-line and high-cost breakdown from completed runs."""

from __future__ import annotations

import argparse
import csv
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


def monitor_index(config: Path) -> int:
    section: int | None = None
    for line in config.read_text(errors="replace").splitlines():
        match = re.match(
            r"\[board\.cache_hierarchy\.l1icaches1\.prefetcher\.prefetchers(\d+)\]$",
            line,
        )
        if match:
            section = int(match.group(1))
        elif line.startswith("["):
            section = None
        elif section is not None and line.strip() == "monitor_only=true":
            return section
    raise RuntimeError(f"monitor-only PDIP instance not found in {config}")


def value(stats: dict[str, float], index: int, metric: str) -> float:
    suffix = f"l1icaches1.prefetcher.prefetchers{index}.{metric}"
    return sum(v for k, v in stats.items() if k.endswith(suffix))


def read_rows(root: Path) -> list[dict[str, float | str]]:
    rows: list[dict[str, float | str]] = []
    for workload in sorted(root.iterdir()):
        run_root = workload / "pdip"
        if not run_root.is_dir():
            continue
        runs = sorted(run_root.glob("simpoint-*/stats.txt"))
        if not runs:
            continue
        stats_path = runs[0]
        index = monitor_index(stats_path.with_name("config.ini"))
        stats = final_stats(stats_path)
        fec = value(stats, index, "finalizedFECs")
        low = value(stats, index, "filteredLowCost")
        no_backend = value(stats, index, "filteredNoBackendStall")
        high = fec - low
        high_backend = high - no_backend
        rows.append({
            "workload": workload.name.removeprefix("benchbase-"),
            "fec": fec,
            "low_cost": low,
            "high_no_backend": no_backend,
            "high_backend": high_backend,
            "high_cost": high,
            "critical_blocks": high_backend,
            "decode_stall_cycles": value(stats, index, "decodeStallEvents"),
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    out = args.out or args.root / "fec-breakdown"
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = read_rows(args.root)
    if not rows:
        raise SystemExit("no completed PDIP runs found")

    with out.with_suffix(".csv").open("w", newline="", encoding="utf-8") as handle:
        fields = list(rows[0])
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    labels = [str(row["workload"]) for row in rows]
    x = list(range(len(rows)))
    fec = [float(row["fec"]) / 1e6 for row in rows]
    low = [float(row["low_cost"]) / 1e6 for row in rows]
    no_backend = [float(row["high_no_backend"]) / 1e6 for row in rows]
    high_backend = [float(row["high_backend"]) / 1e6 for row in rows]

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(14, 5.2), gridspec_kw={"width_ratios": [1.35, 1]})
    ax0.bar(x, low, label="Low-cost FEC (≤10 cycles)", color="#bdbdbd")
    ax0.bar(x, no_backend, bottom=low, label="High-cost, no IQ-empty", color="#f4a261")
    bottom = [a + b for a, b in zip(low, no_backend)]
    ax0.bar(x, high_backend, bottom=bottom, label="HIGH COST + backend (PDIP critical)", color="#d62728")
    for i, row in enumerate(rows):
        ax0.text(i, float(row["fec"]) / 1e6 + 0.02, f"{int(float(row['fec'])):,}", ha="center", va="bottom", fontsize=7, rotation=90)
    ax0.set_ylabel("FEC lines (million, PDIP monitor)")
    ax0.set_xticks(x, labels, rotation=42, ha="right")
    ax0.set_title("PDIP FEC-line breakdown")
    ax0.grid(axis="y", alpha=0.3)
    ax0.set_axisbelow(True)
    ax0.legend(frameon=False, fontsize=8, loc="upper right")

    denom = [float(row["fec"]) for row in rows]
    low_pct = [100 * float(row["low_cost"]) / d for row, d in zip(rows, denom)]
    no_backend_pct = [100 * float(row["high_no_backend"]) / d for row, d in zip(rows, denom)]
    high_backend_pct = [100 * float(row["high_backend"]) / d for row, d in zip(rows, denom)]
    ax1.bar(x, low_pct, label="Low-cost", color="#bdbdbd")
    ax1.bar(x, no_backend_pct, bottom=low_pct, label="High-cost, no IQ-empty", color="#f4a261")
    bottom_pct = [a + b for a, b in zip(low_pct, no_backend_pct)]
    ax1.bar(x, high_backend_pct, bottom=bottom_pct, label="HIGH COST + backend", color="#d62728")
    ax1.axhline(34.8, color="#d62728", linestyle="--", linewidth=0.9, alpha=0.7)
    ax1.text(len(rows) - 0.1, 35.5, "total high-cost = 34.8%", ha="right", color="#9e1b1b", fontsize=8)
    ax1.set_ylabel("Share of FEC lines (%)")
    ax1.set_xticks(x, labels, rotation=42, ha="right")
    ax1.set_ylim(0, 100)
    ax1.set_title("Fraction entering PDIP training scope")
    ax1.grid(axis="y", alpha=0.3)
    ax1.set_axisbelow(True)

    total_fec = sum(denom)
    total_high = sum(float(row["high_cost"]) for row in rows)
    total_critical = sum(float(row["critical_blocks"]) for row in rows)
    fig.suptitle(
        f"PDIP HIGH COST FEC breakdown: {total_high:,.0f} lines; "
        f"HIGH COST + backend / criticalBlocks: {total_critical:,.0f} lines",
        fontsize=12,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(out.with_suffix(".png"), dpi=220)
    fig.savefig(out.with_suffix(".pdf"))
    plt.close(fig)
    print(f"rows={len(rows)} total_fec={total_fec:.0f} high_cost={total_high:.0f} critical={total_critical:.0f}")
    print(f"wrote {out.with_suffix('.png')}")


if __name__ == "__main__":
    main()
