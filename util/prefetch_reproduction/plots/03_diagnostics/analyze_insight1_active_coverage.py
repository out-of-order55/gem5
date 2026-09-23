#!/usr/bin/env python3
"""Summarize active PDIP sampling and training coverage for Insight 1."""

from __future__ import annotations

import argparse
import csv
import sqlite3
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

BUCKETS = ("1", "2", "3", "4", "5-8", "9-16", "17+")


def bucket(n: int) -> str:
    return str(n) if n <= 4 else "5-8" if n <= 8 else "9-16" if n <= 16 else "17+"


def write(path: Path, rows: list[dict[str, object]]) -> None:
    fields = tuple(rows[0]) if rows else ("workload",)
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, fieldnames=fields)
        out.writeheader()
        out.writerows(rows)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    out = args.out or args.root / "analysis"
    out.mkdir(parents=True, exist_ok=True)
    events: list[dict[str, object]] = []
    for db in sorted(args.root.glob("*/pdip/simpoint-*/pdip-debug.sqlite.core1")):
        workload, simpoint = db.parents[2].name, db.parent.name
        try:
            with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
                columns = {r[1] for r in conn.execute("PRAGMA table_info(passive_fec_events)")}
                required = {"training_eligible", "sampled", "trained"}
                if not required <= columns:
                    continue
                rows = conn.execute(
                    "SELECT epoch,tick,physical_line,trigger_addr,target_pc,cause,"
                    "stall_cycles,training_eligible,sampled,trained FROM passive_fec_events "
                    "ORDER BY id").fetchall()
        except sqlite3.Error:
            continue
        for row in rows:
            events.append(dict(zip(
                ("workload", "simpoint", "epoch", "tick", "physical_line",
                 "trigger_addr", "target_pc", "cause", "stall_cycles",
                 "training_eligible", "sampled", "trained"),
                (workload, simpoint, *row))))
    if not events:
        raise SystemExit(f"no active coverage events found below {args.root}")
    write(out / "active-fec-events.csv", events)
    by_line: dict[tuple[str, str, int], list[dict[str, object]]] = defaultdict(list)
    for e in events:
        by_line[(str(e["workload"]), str(e["simpoint"]), int(e["physical_line"]))].append(e)
    line_rows = []
    for (workload, simpoint, line), items in by_line.items():
        line_rows.append({
            "workload": workload, "simpoint": simpoint, "physical_line": hex(line),
            "frequency": len(items), "frequency_bucket": bucket(len(items)),
            "stall_cycles": sum(int(e["stall_cycles"]) for e in items),
            "eligible_events": sum(int(e["training_eligible"]) for e in items),
            "sampled_events": sum(int(e["sampled"]) for e in items),
            "trained_events": sum(int(e["trained"]) for e in items),
        })
    write(out / "active-fec-line-coverage.csv", line_rows)
    total_stall = sum(int(e["stall_cycles"]) for e in events)
    summary = []
    for b in BUCKETS:
        lines = [r for r in line_rows if r["frequency_bucket"] == b]
        summary.append({
            "frequency_bucket": b, "unique_lines": len(lines),
            "events": sum(int(r["frequency"]) for r in lines),
            "stall_cycles": sum(int(r["stall_cycles"]) for r in lines),
            "stall_fraction": sum(int(r["stall_cycles"]) for r in lines) / max(1, total_stall),
            "eligible_events": sum(int(r["eligible_events"]) for r in lines),
            "sampled_events": sum(int(r["sampled_events"]) for r in lines),
            "trained_events": sum(int(r["trained_events"]) for r in lines),
        })
    write(out / "active-frequency-coverage-summary.csv", summary)
    fig, axis = plt.subplots(figsize=(9, 4.8))
    x = list(range(len(BUCKETS)))
    width = 0.19
    for offset, field, label, color in (
            (-1.5, "stall_cycles", "Observed FEC stall", "#4c78a8"),
            (-0.5, "eligible_stall_cycles", "Training-eligible stall", "#f58518"),
            (0.5, "sampled_stall_cycles", "Sampled stall", "#54a24b"),
            (1.5, "trained_stall_cycles", "Trained stall", "#e45756")):
        # Recompute gated stall totals from event-level data for this bucket.
        values = []
        for b in BUCKETS:
            selected_lines = { (str(r["workload"]), str(r["simpoint"]),
                                int(str(r["physical_line"]), 16))
                               for r in line_rows if r["frequency_bucket"] == b }
            values.append(sum(int(e["stall_cycles"]) for e in events
                              if (str(e["workload"]), str(e["simpoint"]),
                                  int(e["physical_line"])) in selected_lines
                              and (field == "stall_cycles" or
                                   int(e[{"eligible_stall_cycles": "training_eligible",
                                          "sampled_stall_cycles": "sampled",
                                          "trained_stall_cycles": "trained"}[field]]))))
        axis.bar([i + offset * width for i in x], values, width=width,
                 label=label, color=color)
    axis.set_xticks(x, BUCKETS)
    axis.set_xlabel("FEC-line frequency")
    axis.set_ylabel("Decode stall cycles")
    axis.set_title("Active PDIP 25% training coverage by FEC-line frequency")
    axis.legend(frameon=False, ncol=2)
    axis.grid(axis="y", alpha=0.25)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "figure5-active-training-coverage.png", dpi=200)
    fig.savefig(out / "figure5-active-training-coverage.pdf")
    plt.close(fig)
    print(f"events={len(events)} lines={len(line_rows)} total_stall={total_stall}")
    print(f"wrote {out / 'active-frequency-coverage-summary.csv'}")
    print(f"wrote {out / 'figure5-active-training-coverage.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
