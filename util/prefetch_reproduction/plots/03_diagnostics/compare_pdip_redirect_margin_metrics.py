#!/usr/bin/env python3
"""Compare V2 accuracy, timely rate and IPC against an accepted historical T0."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

from compare_pdip_redirect_margin_ipc import measurement, require
from plot_pdip_redirect_margin_geomean import digest, geomean

PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1"
FIELDS = ("accepted", "timelyUseful", "lateUseful", "unused", "otherClosed", "unknown", "pending")


def read_json(path):
    return json.loads(path.read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--t0-root", type=Path, required=True)
    parser.add_argument("--t0-analysis", type=Path, required=True)
    parser.add_argument("--buf-root", type=Path, required=True)
    parser.add_argument("--buf-analysis", type=Path, required=True)
    parser.add_argument("--ipc-comparison", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a new analysis directory")
    manifests, validations = {}, {}
    roots = {"baseline": args.t0_root.resolve(), "buf": args.buf_root.resolve()}
    analyses = {"baseline": args.t0_analysis.resolve(), "buf": args.buf_analysis.resolve()}
    hashes, checks = {}, {}

    def fingerprint(path, expected=None):
        value = digest(path)
        require(expected is None or value == expected, "changed accepted file: " + str(path))
        hashes[str(path)] = value
        return value

    for arm in roots:
        manifests[arm] = read_json(roots[arm] / "provenance.json")
        validations[arm] = read_json(analyses[arm] / "validation.json")
        require(validations[arm]["valid"] and validations[arm]["completed_runs"] ==
                (22 if arm == "baseline" else 11), "incomplete accepted measurement")
        for path in (roots[arm] / "provenance.json", analyses[arm] / "validation.json"):
            fingerprint(path)
        fingerprint(roots[arm] / "binary/gem5.fast", validations[arm]["binary_sha256"])
    require(Counter(r["sha256"] for r in manifests["baseline"]["external_inputs"]) ==
            Counter(r["sha256"] for r in manifests["buf"]["external_inputs"]) and
            len(manifests["buf"]["external_inputs"]) == 70, "external input fingerprints differ")
    require(validations["baseline"]["binary_sha256"] != validations["buf"]["binary_sha256"],
            "this is a historical comparison across binaries")
    validator_relative = "runtime/util/prefetch_reproduction/plots/05_smoke_setup/validate_prefetch_metrics_v2.py"
    require(fingerprint(roots["baseline"] / validator_relative) ==
            fingerprint(roots["buf"] / validator_relative), "V2 validator definitions differ")
    # Both accepted experiments froze this identical validator. Avoid dirty worktree imports.
    sys.path[:0] = [str(roots["buf"] / "runtime/util/prefetch_reproduction/plots/05_smoke_setup"),
                    str(roots["buf"] / "runner")]
    from validate_prefetch_metrics_v2 import validate
    fingerprint(Path(__file__))
    ipc_validation = read_json(args.ipc_comparison / "validation.json")
    require(ipc_validation["valid_historical_comparison"] and ipc_validation["matched_workloads"] == 11,
            "invalid registered-baseline IPC comparison")
    fingerprint(args.ipc_comparison / "validation.json")
    fingerprint(args.ipc_comparison / "per-workload.csv")
    with (args.ipc_comparison / "per-workload.csv").open(newline="") as handle:
        ipc_reference = {r["workload"]: r for r in csv.DictReader(handle)}
    tables = {}
    for arm, filename in (("baseline", "raw-counts.csv"), ("buf", "per-workload.csv")):
        path = analyses[arm] / filename
        fingerprint(path)
        with path.open(newline="") as handle:
            samples = [r for r in csv.DictReader(handle) if arm == "buf" or r["arm"] == "t0"]
        tables[arm] = {r["workload"]: r for r in samples}
        require(len(tables[arm]) == len(samples) == 11, "wrong workload scope")
    require(set(tables["baseline"]) == set(tables["buf"]) == set(ipc_reference), "workload scopes differ")
    rows, raw_rows = [], []
    for workload, sample in tables["buf"].items():
        sid = int(sample["sid"])
        require(int(tables["baseline"][workload]["sid"]) == sid, "SimPoint differs")
        row = {"workload": workload, "label": sample["label"], "sid": sid}
        for arm in roots:
            relative = Path("t0" if arm == "baseline" else "buffer-on") / "formal" / workload / "pdip" / ("simpoint-" + str(sid))
            run = roots[arm] / relative
            for name in ("stats.txt", "config.json", "gem5.log", "command.json", "exit-status.json"):
                key = str(relative / name)
                fingerprint(run / name, validations[arm]["input_hashes"][key])
            m, evidence = validate(run, "formal")
            checks[arm + "/" + workload] = evidence
            metric = next(m for m in m if m["instance"] == PDIP)
            instructions, cycles, ipc = measurement(run, arm == "buf")
            csv_sample = tables[arm][workload]
            require(instructions == int(csv_sample["instructions"]) and cycles == int(csv_sample["cycles"]),
                    "CSV instruction/cycle counts differ")
            require(math.isclose(ipc, float(ipc_reference[workload][arm + "_ipc"]), abs_tol=1e-12),
                    "T0/buf IPC differs from registered-baseline comparison")
            for field in FIELDS:
                require(metric[field] == int(csv_sample[field]), "CSV V2 count differs: " + field)
            require(math.isclose(metric["accuracy"], float(csv_sample["accuracy"]), abs_tol=1e-12)
                    and math.isclose(metric["timelyRate"], float(csv_sample["timelyRate"]), abs_tol=1e-12),
                    "CSV accuracy/timely rate differs from raw counts")
            row[arm + "_accuracy_pct"] = 100 * metric["accuracy"]
            row[arm + "_timely_rate_pct"] = 100 * metric["timelyRate"]
            row[arm + "_ipc"] = ipc
            raw_rows.append({"workload": workload, "sid": sid, "arm": arm,
                             "instructions": instructions, "cycles": cycles, **{k: metric[k] for k in FIELDS}})
        for metric in ("accuracy_pct", "timely_rate_pct", "ipc"):
            ratio = row["buf_" + metric] / row["baseline_" + metric]
            row[metric + "_ratio"] = ratio
            row[metric + "_relative_change_pct"] = 100 * (ratio - 1)
        row["accuracy_change_pp"] = row["buf_accuracy_pct"] - row["baseline_accuracy_pct"]
        row["timely_rate_change_pp"] = row["buf_timely_rate_pct"] - row["baseline_timely_rate_pct"]
        rows.append(row)
    geo = {"workload": "GeoMean", "label": "GeoMean", "sid": ""}
    for metric in ("accuracy_pct", "timely_rate_pct", "ipc"):
        for arm in roots:
            geo[arm + "_" + metric] = geomean([r[arm + "_" + metric] for r in rows])
        ratio = geomean([r[metric + "_ratio"] for r in rows])
        require(math.isclose(ratio, geo["buf_" + metric] / geo["baseline_" + metric], rel_tol=1e-12),
                "GeoMean ratio identity failed")
        geo[metric + "_ratio"] = ratio
        geo[metric + "_relative_change_pct"] = 100 * (ratio - 1)
    geo["accuracy_change_pp"] = geo["buf_accuracy_pct"] - geo["baseline_accuracy_pct"]
    geo["timely_rate_change_pp"] = geo["buf_timely_rate_pct"] - geo["baseline_timely_rate_pct"]
    rows.append(geo)
    args.out.mkdir(parents=True)
    for name, data in (("per-workload.csv", rows), ("raw-counts.csv", raw_rows)):
        with (args.out / name).open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(data[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(data)
    summary = {"valid_historical_comparison": True, "generated_at": datetime.now(timezone.utc).isoformat(),
               "matched_workloads": 11, "plot_rows": 12, "raw_rows": 22, "same_binary": False,
               "baseline_source": str(roots["baseline"]), "baseline_definition": "FDIP+PDIP unified-trigger T0",
               "baseline_ipc_matches_registered_version_all_workloads": True,
               "baseline_binary_sha256": validations["baseline"]["binary_sha256"],
               "buf_binary_sha256": validations["buf"]["binary_sha256"], "external_inputs_match": 70,
               "formulas": {"accuracy": "(timelyUseful+lateUseful)/accepted; pending remains in denominator",
                            "timely_rate": "timelyUseful/(timelyUseful+lateUseful)",
                            "ipc": "committed instructions/numCycles; core1 final complete stats block",
                            "relative_change_pct": "(buf/base-1)*100", "change_pp": "100*(buf_rate-base_rate)",
                            "geomean": "equal-weight geometric mean across 11 selected workloads; never GeoMean of changes"},
               "geomean": geo, "raw_sha256": hashes, "v2_checks": checks,
               "limits": ["Historical comparison across binaries, not controlled causal effects or reusable baseline.",
                          "Registered old baseline has no V2 timely counter; use accepted T0 with identical IPC.",
                          "One selected SimPoint per workload; GeoMean gives each workload equal weight.",
                          "Accuracy/timely-rate GeoMean is a workload summary, not pooled request ratios."]}
    (args.out / "validation.json").write_text(json.dumps(summary, indent=2) + "\n")

    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    font_manager.fontManager.addfont(str(font_path))
    plt.rcParams.update({"font.family": font_manager.FontProperties(fname=str(font_path)).get_name(),
                         "axes.unicode_minus": False, "font.size": 11, "pdf.fonttype": 42})
    x = list(range(len(rows)))
    panels = (("accuracy_pct", "准确率 (%)"), ("timely_rate_pct", "及时率 (%)"), ("ipc", "IPC 相对变化 (%)"))
    for normalized, filename in ((False, "metrics-comparison"), (True, "relative-changes")):
        fig, axes = plt.subplots(3, 1, figsize=(17, 12.5))
        for axis, (metric, ylabel) in zip(axes, panels):
            if normalized or metric == "ipc":
                values = [r[metric + "_relative_change_pct"] for r in rows]
                axis.bar(x, values, width=0.6, color=["#218b83" if v >= 0 else "#c95e57" for v in values], zorder=3)
                for p, value in zip(x, values):
                    axis.annotate(f"{value:+.3f}%", (p, value), xytext=(0, 5 if value >= 0 else -5),
                                  textcoords="offset points", ha="center", va="bottom" if value >= 0 else "top",
                                  fontsize=10, fontweight="bold" if p == 11 else "normal")
                span = max(max(values) - min(values), 1)
                axis.set_ylim(min(min(values), 0) - span * .18, max(max(values), 0) + span * .28)
                axis.axhline(0, color="#596573", linewidth=.8)
                axis.set_ylabel(ylabel if metric == "ipc" else ylabel.replace(" (%)", "相对变化 (%)"))
            else:
                for arm, offset, color, label in (("baseline", -.18, "#77879c", "Baseline：PDIP T0"),
                                                  ("buf", .18, "#218b83", "Buf trigger +10 cycles")):
                    bars = axis.bar([p + offset for p in x], [r[arm + "_" + metric] for r in rows],
                                    width=.36, color=color, label=label, zorder=3)
                    axis.bar_label(bars, fmt="%.2f", padding=3, fontsize=9)
                axis.set_ylim(0, 108)
                axis.set_ylabel(ylabel)
            axis.set_xticks(x, [r["label"] for r in rows], rotation=20, ha="right")
            axis.axvspan(10.5, 11.5, color="#eaf0f7", zorder=0)
            axis.axvline(10.5, color="#9da9b8", linestyle="--", linewidth=.8)
            axis.set_xlim(-.6, 11.6)
            axis.grid(axis="y", alpha=.2, zorder=0)
            axis.spines[["top", "right"]].set_visible(False)
        fig.suptitle("Buf trigger +10 cycles 相对 PDIP baseline：准确率、及时率与 IPC", fontsize=20, y=.985)
        fig.text(.5, .95, "11 个固定 SimPoint + GeoMean · core1 · 10M warmup / 100M measurement · 不同 binary 的历史比较",
                 ha="center", color="#596573", fontsize=12)
        if not normalized:
            handles, labels = axes[0].get_legend_handles_labels()
            fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(.5, .936),
                       ncol=2, frameon=False, fontsize=11)
        fig.text(.5, .028,
                 "准确率 = (及时有用 + 迟到有用) / accepted；及时率 = 及时有用 / 全部有用。\n"
                 "相对变化 = (buf / base − 1) × 100%；GeoMean 按 workload 等权，不代表受控因果收益。",
                 ha="center", color="#596573", fontsize=10.5)
        fig.subplots_adjust(left=.075, right=.985, top=.905, bottom=.11, hspace=.39)
        for extension in ("png", "pdf"):
            fig.savefig(args.out / (filename + "." + extension), dpi=200, facecolor="white")
        plt.close(fig)
    print(json.dumps(geo, indent=2))


if __name__ == "__main__":
    main()
