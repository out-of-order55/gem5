#!/usr/bin/env python3
"""Plot BTB configuration speedups normalized to the PDIP baseline.

Each workload contributes equally.  SimPoint weights are intentionally not
used: the selected quick-point IPC is computed directly from committed
instructions and core cycles, then ratios to the PDIP result are averaged
with an ordinary geometric mean across workloads.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common import (PAPER_LABELS, WORKLOADS, geomean, measurement,
                    paper_workload_order)


ROOT = Path(__file__).resolve().parents[4]
RESULT_ROOT = ROOT / "results/prefetch_reproduction/04_btb_fec_btb"

CONFIGS = {
    "PDIP": ("primary-btb-8192-quick", "pdip"),
    "Primary-BTB (8704)": ("primary-btb-8704-quick", "pdip"),
    "Primary-BTB (16384)": ("primary-btb-16384-quick", "pdip"),
    "Victim-BTB (512)":
        ("primary-btb-8192-victim-btb-512-quick", "pdip"),
    "FEC-BTB (512, all-direct)":
        ("fec-btb-counter-stats-quick", "pdip-fec-btb"),
}

COLORS = ("#4c78a8", "#f58518", "#54a24b", "#e45756", "#b279a2")

CSV_PREFIX = {
    "PDIP": "pdip",
    "Primary-BTB (8704)": "primary_btb_8704",
    "Primary-BTB (16384)": "primary_btb_16384",
    "Victim-BTB (512)": "victim_btb_512",
    "FEC-BTB (512, all-direct)": "fec_btb_512_all_direct",
}


def ipc(result_root: Path, workload: str, config_dir: str) -> float | None:
    run_root = result_root / workload / config_dir
    paths = sorted(run_root.glob("simpoint-*/stats.txt"))
    completed: list[Path] = []
    for path in paths:
        log = path.parent / "gem5.log"
        text = path.read_text(errors="replace")
        log_text = log.read_text(errors="replace") if log.is_file() else ""
        if text.strip() and "end of SimPoint interval" in log_text:
            completed.append(path)
    if len(completed) != 1:
        return None
    stats = measurement(completed[0].parent)
    if stats is None:
        return None
    # The server workload runs on the measurement core (core1).  Other cores
    # continue service/client activity, so suffix-wide aggregation would mix
    # their instructions and cycles into the measured IPC.
    prefix = "board.processor.cores1.core."
    insts = stats.get(prefix + "thread_0.numInsts", 0.0)
    cycles = stats.get(prefix + "numCycles", 0.0)
    return insts / cycles if insts > 0 and cycles > 0 else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=RESULT_ROOT / "btb-configs-geomean")
    args = parser.parse_args()

    roots = {name: RESULT_ROOT / root for name, (root, _) in CONFIGS.items()}
    configs = {name: config for name, (_, config) in CONFIGS.items()}
    available = []
    for workload in paper_workload_order(WORKLOADS):
        values = {
            name: ipc(roots[name], workload, configs[name])
            for name in CONFIGS
        }
        if all(value is not None for value in values.values()):
            available.append((workload, values))

    if not available:
        raise SystemExit("no common completed workload found")

    baseline = "PDIP"
    rows: list[dict[str, object]] = []
    for workload, values in available:
        base = float(values[baseline])
        row: dict[str, object] = {
            "workload": workload,
            "label": PAPER_LABELS.get(workload, workload),
        }
        for name in CONFIGS:
            prefix = CSV_PREFIX[name]
            row[f"{prefix}_ipc"] = float(values[name])
            row[f"{prefix}_speedup"] = float(values[name]) / base
        rows.append(row)

    geo: dict[str, object] = {"workload": "geomean", "label": "geomean"}
    for name in CONFIGS:
        prefix = CSV_PREFIX[name]
        geo[f"{prefix}_ipc"] = ""
        geo[f"{prefix}_speedup"] = geomean(
            float(row[f"{prefix}_speedup"]) for row in rows)
    rows.append(geo)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    csv_path = args.out.with_suffix(".csv")
    with csv_path.open("w", newline="") as stream:
        fields = list(rows[0])
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    import matplotlib.pyplot as plt
    from common import paper_rc
    paper_rc()
    labels = [str(row["label"]) for row in rows]
    x = list(range(len(labels)))
    width = 0.19
    fig, ax = plt.subplots(figsize=(7.6, 3.0))
    for index, (name, color) in enumerate(zip(CONFIGS, COLORS)):
        values = [float(row[f"{CSV_PREFIX[name]}_speedup"]) for row in rows]
        offsets = [point + (index - (len(CONFIGS) - 1) / 2) * width
                   for point in x]
        ax.bar(offsets, values, width=width, label=name, color=color,
               edgecolor="white", linewidth=0.25)
        ax.axhline(values[-1], color=color, linewidth=0.55, alpha=0.45)
        ax.text(x[-1] + (index - (len(CONFIGS) - 1) / 2) * width,
                values[-1] + 0.012,
                f"{values[-1]:.3f}x", ha="center", va="bottom", fontsize=7)
    ax.axhline(1.0, color="black", linewidth=0.65)
    ax.set_xticks(x, labels, rotation=55, ha="right")
    ax.set_ylabel("Speedup over PDIP")
    ax.set_ylim(bottom=0)
    ax.grid(axis="y", color="#dddddd", linewidth=0.45)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, ncol=2, loc="upper left")
    ax.set_title("BTB configuration comparison (unweighted workload geomean)")
    fig.tight_layout()
    fig.savefig(args.out.with_suffix(".png"), dpi=220)
    fig.savefig(args.out.with_suffix(".pdf"))
    plt.close(fig)

    print(f"workloads={len(available)}")
    for name in CONFIGS:
        print(f"{name}: {geo[f'{CSV_PREFIX[name]}_speedup']:.6f}x")
    print(f"wrote {csv_path}, {args.out.with_suffix('.png')}, "
          f"{args.out.with_suffix('.pdf')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
