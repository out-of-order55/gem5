#!/usr/bin/env python3
"""Plot explicit setup acceptance stages; this is not a performance plot."""
import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def plot(summary, csv_path, figure):
    rows = json.loads(Path(summary).read_text())["stages"]
    if not rows or any(row["status"] not in ("passed", "failed") for row in rows):
        raise ValueError("Missing or invalid validation stages")
    with Path(csv_path).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("stage", "workload", "status", "evidence"),
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.barh([row["stage"] for row in rows],
            [1 if row["status"] == "passed" else 0 for row in rows],
            color=["#287d58" if row["status"] == "passed" else "#b13e3e" for row in rows])
    ax.invert_yaxis()
    ax.set_xlim(0, 1.15)
    ax.set_xticks([0, 1], ["Failed", "Passed"])
    ax.set_title("FEC BTB + BIM setup validation")
    ax.spines[["top", "right"]].set_visible(False)
    for i, row in enumerate(rows):
        ax.text(1.02, i, row["status"], va="center", fontsize=9)
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(Path(figure).with_suffix("." + suffix), dpi=170)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--figure", type=Path, required=True)
    args = parser.parse_args()
    plot(args.summary, args.csv, args.figure)
