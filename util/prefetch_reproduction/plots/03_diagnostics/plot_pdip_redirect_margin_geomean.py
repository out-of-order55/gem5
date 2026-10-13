#!/usr/bin/env python3
"""Plot all matched historical IPC measurements and their equal-weight GeoMean."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def geomean(values):
    require(values and all(math.isfinite(v) and v > 0 for v in values),
            "GeoMean requires finite positive values")
    return math.exp(math.fsum(math.log(v) for v in values) / len(values))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a new output directory")
    source = args.analysis.resolve()
    validation = json.loads((source / "validation.json").read_text())
    require(validation["valid_historical_comparison"] and validation["matched_workloads"] == 11
            and not validation["same_binary"], "expected accepted 11-workload historical comparison")
    # Recheck the accepted raw measurements without modifying them or launching gem5.
    checked = {}
    for name, expected in validation["raw_sha256"].items():
        if Path(name).name in ("stats.txt", "config.json", "gem5.log"):
            require(digest(Path(name)) == expected, "changed accepted measurement: " + name)
            checked[name] = expected
    require(len(checked) == 66, "expected 22 runs x stats/config/log")
    with (source / "per-workload.csv").open(newline="") as handle:
        samples = list(csv.DictReader(handle))
    require(len(samples) == len({r["workload"] for r in samples}) == 11,
            "expected 11 distinct workloads")
    rows = []
    for sample in samples:
        ipc = {arm: int(sample[arm + "_instructions"]) / int(sample[arm + "_cycles"])
               for arm in ("baseline", "buf")}
        for arm in ipc:
            require(math.isclose(ipc[arm], float(sample[arm + "_ipc"]), abs_tol=1e-12),
                    "IPC differs from instruction/cycle counts")
        ratio = ipc["buf"] / ipc["baseline"]
        change = 100 * (ratio - 1)
        require(math.isclose(change, float(sample["historical_ipc_change_pct"]), abs_tol=1e-12),
                "historical IPC difference mismatch")
        rows.append({"workload": sample["workload"], "label": sample["label"], "sid": sample["sid"],
                     "baseline_ipc": ipc["baseline"], "buf_ipc": ipc["buf"],
                     "historical_ipc_ratio": ratio, "historical_ipc_change_pct": change})
    geo = {"workload": "GeoMean", "label": "GeoMean", "sid": "",
           "baseline_ipc": geomean([r["baseline_ipc"] for r in rows]),
           "buf_ipc": geomean([r["buf_ipc"] for r in rows]),
           "historical_ipc_ratio": geomean([r["historical_ipc_ratio"] for r in rows])}
    geo["historical_ipc_change_pct"] = 100 * (geo["historical_ipc_ratio"] - 1)
    require(math.isclose(geo["buf_ipc"] / geo["baseline_ipc"], geo["historical_ipc_ratio"],
                         rel_tol=1e-12), "GeoMean ratio identity failed")
    rows.append(geo)
    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    require(font_path.is_file(), "Chinese font missing")
    font_manager.fontManager.addfont(str(font_path))
    plt.rcParams.update({"font.family": font_manager.FontProperties(fname=str(font_path)).get_name(),
                         "axes.unicode_minus": False, "font.size": 11, "pdf.fonttype": 42})
    x, width = list(range(len(rows))), 0.36
    fig, axes = plt.subplots(2, 1, figsize=(16, 9.8))
    for arm, offset, color, label in (("baseline", -width / 2, "#77879c", "Baseline：FDIP+PDIP T0"),
                                      ("buf", width / 2, "#218b83", "Buf trigger +10 cycles")):
        bars = axes[0].bar([p + offset for p in x], [r[arm + "_ipc"] for r in rows],
                           width=width, color=color, label=label, zorder=3)
        axes[0].bar_label(bars, fmt="%.4f", padding=4, fontsize=9)
    axes[0].set_ylim(0, 1.08 * max(r[arm + "_ipc"] for r in rows for arm in ("baseline", "buf")))
    axes[0].set_ylabel("IPC")
    axes[0].set_title("原始 IPC 与各组 IPC 的 GeoMean", loc="left", fontsize=12)
    axes[0].legend(loc="upper right", frameon=False, ncol=2)
    changes = [r["historical_ipc_change_pct"] for r in rows]
    colors = ["#218b83" if v >= 0 else "#c95e57" for v in changes]
    axes[1].bar(x, changes, width=0.60, color=colors, zorder=3)
    for p, value in zip(x, changes):
        axes[1].annotate(f"{value:+.3f}%", (p, value), xytext=(0, 5 if value >= 0 else -5),
                         textcoords="offset points", ha="center", va="bottom" if value >= 0 else "top",
                         fontsize=11, fontweight="bold" if p == 11 else "normal")
    axes[1].axhline(0, color="#596573", linewidth=1)
    axes[1].set_ylim(min(changes) - 1.0, max(changes) + 1.0)
    axes[1].set_ylabel("IPC 相对变化 (%)")
    axes[1].set_title("(IPC_buf / IPC_baseline − 1) × 100%；GeoMean 从 11 个 IPC 比值计算", loc="left", fontsize=12)
    for axis in axes:
        axis.set_xticks(x, [r["label"] for r in rows], rotation=22, ha="right")
        axis.axvspan(10.5, 11.5, color="#eaf0f7", zorder=0)
        axis.axvline(10.5, color="#9da9b8", linestyle="--", linewidth=0.8)
        axis.set_xlim(-0.6, 11.6)
        axis.grid(axis="y", alpha=0.20, zorder=0)
        axis.spines[["top", "right"]].set_visible(False)
    fig.suptitle("Buf trigger +10 cycles 与 PDIP baseline：完整 IPC / GeoMean 对照", fontsize=20, y=0.98)
    fig.text(0.5, 0.94, "11 个固定 SimPoint · core1 · 10M warmup / 100M measurement · 不同 binary 的历史比较",
             ha="center", color="#596573", fontsize=12)
    fig.text(0.5, 0.035,
             f"等权 GeoMean = {geo['historical_ipc_ratio']:.6f}×，变化 {geo['historical_ipc_change_pct']:+.3f}%"
             "；无全 workload / SimPoint 权重，不表示受控因果收益。",
             ha="center", color="#596573", fontsize=11)
    fig.subplots_adjust(left=0.075, right=0.985, top=0.89, bottom=0.12, hspace=0.38)
    args.out.mkdir(parents=True)
    with (args.out / "ipc-geomean.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for extension in ("png", "pdf"):
        fig.savefig(args.out / ("ipc-geomean." + extension), dpi=200, facecolor="white")
    plt.close(fig)
    provenance = {"created_at": datetime.now(timezone.utc).isoformat(), "source_analysis": str(source),
                  "source_csv_sha256": digest(source / "per-workload.csv"),
                  "source_validation_sha256": digest(source / "validation.json"),
                  "script_sha256": digest(Path(__file__)), "accepted_raw_files_rechecked": len(checked),
                  "workload_count": 11, "output_rows": 12, "geomean": geo,
                  "formula": "exp(sum(log(IPC_buf/IPC_baseline))/11); change_pct=(GeoMean-1)*100",
                  "same_binary": False, "weighting": "equal weight per selected workload/SimPoint",
                  "limits": "User-requested historical mathematical summary; not controlled causal speedup or reusable baseline."}
    (args.out / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    print(json.dumps(geo, indent=2))


if __name__ == "__main__":
    main()
