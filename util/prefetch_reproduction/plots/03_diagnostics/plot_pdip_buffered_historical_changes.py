#!/usr/bin/env python3
"""Plot per-workload accuracy, timeliness and IPC changes from accepted CSV."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Patch


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    source = args.analysis.resolve()
    summary = json.loads((source / "summary.json").read_text())
    require(summary["valid_historical_comparison"] and
            not summary["controlled_buffer_comparison"], "not accepted historical data")
    with (source / "per-workload.csv").open(newline="") as handle:
        data = list(csv.DictReader(handle))
    require(len(data) == 11 and len({r["workload"] for r in data}) == 11,
            "expected all 11 distinct workloads")
    rows = []
    for sample in data:
        row = {"workload": sample["workload"], "simpoint": sample["simpoint"]}
        for arm in ("original", "buffered"):
            counts = {k: int(sample[arm + "_v2_" + k]) for k in
                      ("timelyUseful", "lateUseful", "accepted")}
            useful = counts["timelyUseful"] + counts["lateUseful"]
            fractions = {"accuracy": useful / counts["accepted"],
                         "timelyRate": counts["timelyUseful"] / useful}
            for field, value in fractions.items():
                require(math.isclose(value, float(sample[arm + "_v2_" + field]),
                                     abs_tol=1e-12), f"{row['workload']}: wrong {field}")
                row[arm + "_" + field + "_pct"] = 100 * value
            ipc = int(sample[arm + "_instructions"]) / int(sample[arm + "_cycles"])
            require(math.isclose(ipc, float(sample[arm + "_ipc"]), abs_tol=1e-12),
                    f"{row['workload']}: wrong IPC")
            row[arm + "_ipc"] = ipc
        for field in ("accuracy", "timelyRate"):
            delta = row["buffered_" + field + "_pct"] - row["original_" + field + "_pct"]
            require(math.isclose(delta, float(sample[field + "_change_pp"]), abs_tol=1e-12),
                    f"{row['workload']}: wrong {field} difference")
            row[field + "_change_pp"] = delta
        delta = 100 * (row["buffered_ipc"] / row["original_ipc"] - 1)
        require(math.isclose(delta, float(sample["historical_ipc_change_pct"]), abs_tol=1e-12),
                f"{row['workload']}: wrong IPC difference")
        row["ipc_change_pct"] = delta
        rows.append(row)

    names = ("metric-changes.csv", "metric-changes.png", "metric-changes.pdf",
             "metric-changes-provenance.json")
    require(not any((args.out / n).exists() for n in names),
            "output already exists; use a new --out to preserve existing figures")
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / names[0]).open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    require(font_path.is_file(), f"missing Chinese font: {font_path}")
    font_manager.fontManager.addfont(str(font_path))
    font_name = font_manager.FontProperties(fname=str(font_path)).get_name()
    plt.rcParams.update({"font.family": font_name, "axes.unicode_minus": False,
                         "font.size": 11, "pdf.fonttype": 42})
    fig, axes = plt.subplots(1, 3, figsize=(14, 7.5), sharey=True)
    labels = [r["workload"].replace("benchbase-", "")
              .replace(".no_security_features", "") for r in rows]
    positive, negative = "#15877d", "#cb554b"
    for ax, field, title, unit, precision in zip(
        axes, ("accuracy_change_pp", "timelyRate_change_pp", "ipc_change_pct"),
        ("准确率变化", "及时率变化", "IPC 相对变化"), ("百分点（pp）", "百分点（pp）", "%"),
        (2, 2, 3),
    ):
        values = [r[field] for r in rows]
        bound = max(abs(v) for v in values) * 1.35
        ax.barh(range(len(rows)), values, height=0.64,
                color=[positive if v >= 0 else negative for v in values], zorder=3)
        ax.axvline(0, color="#424b55", linewidth=1, zorder=2)
        ax.set_xlim(-bound, bound)
        ax.set_title(title, fontsize=14, pad=14)
        ax.set_xlabel(unit)
        ax.set_yticks(range(len(rows)), labels)
        ax.grid(axis="x", color="#e2e6eb", linewidth=0.8, zorder=0)
        ax.tick_params(axis="y", length=0)
        for y, value in enumerate(values):
            ax.text(value + (bound * 0.035 if value >= 0 else -bound * 0.035), y,
                    f"{value:+.{precision}f}" + ("%" if field == "ipc_change_pct" else ""),
                    ha="left" if value >= 0 else "right", va="center", fontsize=10)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
    axes[0].invert_yaxis()
    fig.suptitle("PDIP 加入 hist buf 后，相对原版 PDIP 的变化", fontsize=19, y=0.965)
    fig.text(0.5, 0.908,
             "11 个固定 SimPoint · 10M warmup / 100M measurement · 两轮 binary 不同，属于历史比较",
             ha="center", fontsize=11, color="#596573")
    fig.legend(handles=[Patch(color=positive, label="数值上升"),
                        Patch(color=negative, label="数值下降")],
               loc="lower center", bbox_to_anchor=(0.5, 0.053), ncol=2, frameon=False)
    fig.text(0.5, 0.028,
             "V2 准确率 = (及时有用 + 迟到有用) / 接收；及时率 = 及时有用 / 全部有用；"
             "IPC 变化 = (新 / 原 − 1) × 100%",
             ha="center", fontsize=9, color="#596573")
    fig.subplots_adjust(left=0.13, right=0.98, top=0.85, bottom=0.16, wspace=0.14)
    for extension in ("png", "pdf"):
        fig.savefig(args.out / ("metric-changes." + extension), dpi=220, facecolor="white")
    plt.close(fig)
    provenance = {"source_csv": str(source / "per-workload.csv"),
                  "source_csv_sha256": sha256(source / "per-workload.csv"),
                  "summary_sha256": sha256(source / "summary.json"),
                  "plot_script_sha256": sha256(Path(__file__)),
                  "workload_count": len(rows), "scope": summary["scope"],
                  "same_binary": False, "aggregation": "per-workload changes only",
                  "formulas_verified_from_raw_counts_and_instructions_cycles": True}
    (args.out / names[3]).write_text(json.dumps(provenance, indent=2) + "\n")
    print(f"Validated and plotted {len(rows)} workloads: {args.out / 'metric-changes.png'}")


if __name__ == "__main__":
    main()
