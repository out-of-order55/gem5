#!/usr/bin/env python3
"""Compare accepted Kafka T0, old buf and redirect/margin buf raw evidence."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

from compare_pdip_redirect_margin_ipc import CORE, measurement, require, stats_blocks
from plot_pdip_redirect_margin_geomean import digest

PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
FDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers0."
MULTI = "board.cache_hierarchy.l1icaches1.prefetcher."
CORE_STATS = {
    "instructions": "commitStats0.numInsts", "cycles": "numCycles",
    "user_instructions": "commitStats0.numUserInsts", "uops": "commitStats0.numOps",
    "loads": "commitStats0.numLoadInsts", "stores": "commitStats0.numStoreInsts",
    "function_calls": "commitStats0.functionCalls",
    "returns": "branchPred.committed_0::Return",
    "return_mispredictions": "branchPred.mispredicted_0::Return",
    "branch_mispredictions": "branchPred.mispredicted_0::total",
    "conditional_branches": "branchPred.committed_0::DirectCond",
    "conditional_mispredictions": "branchPred.mispredicted_0::DirectCond",
    "squashed_instructions": "commit.commitSquashedInsts",
    "fetched_instructions": "fetchStats0.numInsts",
    "serialize_stall_cycles": "rename.status::SerializeStall",
    "icache_stall_cycles": "fetchStats0.icacheStallCycles",
    "fetch_squashing_cycles": "fetch.status::squashing",
}
PDIP_STATS = ("ftqInsertions tableLookups trainingEvents fecDecodeStallCycles "
              "bufferedTriggerObserved bufferedRedirectSeen bufferedRedirectIgnored "
              "bufferedRedirectRejected bufferedRedirectDuplicate bufferedTriggerLookups "
              "bufferedTriggerNoSourceLookups bufferedTriggerNoSourceTraining "
              "bufferedTriggerSelected bufferedTriggerTimelySelected bufferedTriggerFallback "
              "bufferedTriggerNoEligibleHistory").split()
V2_STATS = ("accepted timelyUseful lateUseful unused otherClosed unknown pending "
            "carryInTimely timelyEpisodes demandEpisodes demandMissEpisodes "
            "pfqDequeued pfqWaitTicks fillSamples acceptToFillTicks").split()
CACHE_STATS = ("demandAccesses::total demandMisses::total demandMissLatency::total "
               "demandMshrMisses::total demandMshrMissLatency::total").split()


def read_json(path):
    return json.loads(path.read_text())


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-root", type=Path, required=True)
    parser.add_argument("--old-analysis", type=Path, required=True)
    parser.add_argument("--new-root", type=Path, required=True)
    parser.add_argument("--new-analysis", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "use a new analysis directory")
    roots = {"old": args.old_root.resolve(), "new": args.new_root.resolve()}
    analyses = {"old": args.old_analysis.resolve(), "new": args.new_analysis.resolve()}
    accepted, hashes = {}, {}

    def fingerprint(path, expected=None):
        value = digest(path)
        require(expected is None or value == expected, "changed accepted evidence: " + str(path))
        hashes[str(path)] = value
        return value

    for version, total in (("old", 22), ("new", 11)):
        accepted[version] = read_json(analyses[version] / "validation.json")
        v = accepted[version]
        require(v["valid"] and v["completed_runs"] == v["expected_runs"] == total,
                "requires complete accepted measurements")
        fingerprint(analyses[version] / "validation.json")
        fingerprint(roots[version] / "provenance.json")
        fingerprint(roots[version] / "binary/gem5.fast", v["binary_sha256"])
    inputs = [read_json(roots[v] / "provenance.json")["external_inputs"] for v in ("old", "new")]
    require(len(inputs[0]) == len(inputs[1]) == 70 and
            Counter(r["sha256"] for r in inputs[0]) == Counter(r["sha256"] for r in inputs[1]),
            "external input fingerprints differ")
    validator_relative = "runtime/util/prefetch_reproduction/plots/05_smoke_setup/validate_prefetch_metrics_v2.py"
    require(fingerprint(roots["old"] / validator_relative) ==
            fingerprint(roots["new"] / validator_relative), "V2 definitions differ")
    sys.path[:0] = [str((roots["new"] / validator_relative).parent), str(roots["new"] / "runner")]
    from validate_prefetch_metrics_v2 import validate

    rows, raw, checks, readfiles = [], [], {}, []
    for arm, version, directory in (("t0", "old", "t0"), ("old_buf", "old", "buffer-on"),
                                    ("new_buf", "new", "buffer-on")):
        run = roots[version] / directory / "formal/kafka.final/pdip/simpoint-2"
        for relative, expected in accepted[version]["input_hashes"].items():
            if Path(relative).parent == run.relative_to(roots[version]):
                fingerprint(roots[version] / relative, expected)
        _, evidence = validate(run, "formal")
        checks[arm] = evidence
        config = read_json(run / "config.json")["board"]
        core = config["processor"]["cores"][1]["core"]
        pdip = config["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"][1]
        require(core["path"] == CORE[:-1] and core["clk_domain"] == "board.clk_domain",
                "wrong core or clock domain")
        pred = core["branchPred"]
        require(pred["btb"]["numEntries"] == 8192 and pred["btb"]["victimBtb"] is None and
                not any(pred.get(k) for k in ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim")),
                "wrong BTB configuration")
        require(pdip["ignore_returns"] and pdip["buffered_trigger_training"] == (arm != "t0") and
                pdip["buffered_trigger_entries"] == 6, "wrong buffered-trigger configuration")
        if arm != "old_buf":
            measurement(run, arm == "new_buf")
        command = read_json(run / "command.json")
        for flag, value in (("--workload", "dacapo-kafka"), ("--sid", "2"),
                            ("--warmup-insts", "10000000"), ("--measurement-insts", "100000000")):
            require(command[command.index(flag) + 1] == value, "wrong workload/ROI")
        # Resolve the archived readfile by basename; config retains its original launch path.
        readfile = run / Path(config["readfile"]).name
        readfiles.append(fingerprint(readfile))
        stats = stats_blocks(run / "stats.txt")[-1]
        period = config["clk_domain"]["clock"][0]
        row = {"workload": "kafka.final", "sid": 2, "arm": arm,
               "binary_sha256": accepted[version]["binary_sha256"], "ticks_per_cycle": period}

        def take(label, key):
            value = stats[key]
            require(math.isfinite(value) and value >= 0 and value.is_integer(), "invalid raw count: " + key)
            row[label] = int(value)
            raw.append({"workload": "kafka.final", "sid": 2, "arm": arm,
                        "stats_block": 2, "stat": key, "value": int(value)})

        for label, field in CORE_STATS.items():
            take(label, CORE + field)
        for field in PDIP_STATS:
            # Redirect admission and no-source counters were introduced in the new version.
            if PDIP + field in stats:
                take(field, PDIP + field)
            else:
                require(arm != "new_buf", "missing new buf counter")
                row[field] = ""
        for label, prefix in (("pdip", PDIP), ("fdip", FDIP), ("multi", MULTI)):
            for field in V2_STATS:
                take(label + "_" + field, prefix + "prefetchMetricsV2." + field)
            useful = row[label + "_timelyUseful"] + row[label + "_lateUseful"]
            row[label + "_accuracy_pct"] = 100 * useful / row[label + "_accepted"]
            row[label + "_timely_rate_pct"] = 100 * row[label + "_timelyUseful"] / useful
            row[label + "_timely_coverage_pct"] = 100 * row[label + "_timelyEpisodes"] / row[label + "_demandEpisodes"]
            row[label + "_mean_pq_cycles"] = row[label + "_pfqWaitTicks"] / row[label + "_pfqDequeued"] / period
            row[label + "_mean_fill_cycles"] = row[label + "_acceptToFillTicks"] / row[label + "_fillSamples"] / period
        for label, cache in (("l1i", "l1icaches1"), ("l1d", "l1dcaches1")):
            for field in CACHE_STATS:
                take(label + "_" + field.split("::")[0], "board.cache_hierarchy." + cache + "." + field)
            row[label + "_miss_rate_pct"] = 100 * row[label + "_demandMisses"] / row[label + "_demandAccesses"]
            row[label + "_mean_miss_cycles"] = row[label + "_demandMissLatency"] / row[label + "_demandMisses"] / period
            row[label + "_mean_mshr_miss_cycles"] = row[label + "_demandMshrMissLatency"] / row[label + "_demandMshrMisses"] / period
        row["nonuser_instructions"] = row["instructions"] - row["user_instructions"]
        row["user_instruction_pct"] = 100 * row["user_instructions"] / row["instructions"]
        row["return_error_pct"] = 100 * row["return_mispredictions"] / row["returns"]
        row["other_branch_mispredictions"] = row["branch_mispredictions"] - row["return_mispredictions"]
        row["ipc"] = row["instructions"] / row["cycles"]
        require(row["instructions"] == 100000000 and math.isclose(row["ipc"], stats[CORE + "ipc"], abs_tol=1e-6),
                "wrong measured instructions/IPC")
        rows.append(row)
    require(len(set(readfiles)) == 1, "different guest workload scripts")
    t0, old, new = rows
    comparison = []
    for key in t0:
        if key not in ("sid", "ticks_per_cycle") and all(isinstance(r[key], (int, float)) for r in rows):
            comparison.append({"metric": key, "t0": t0[key], "old_buf": old[key], "new_buf": new[key],
                               "new_minus_t0": new[key] - t0[key],
                               "new_vs_t0_pct": 100 * (new[key] / t0[key] - 1) if t0[key] else "",
                               "new_minus_old": new[key] - old[key]})
    fingerprint(Path(__file__).resolve())
    summary = {"valid": True, "generated_at": datetime.now(timezone.utc).isoformat(),
               "measurement": "kafka.final / SimPoint 2; core1; final second stats block; 10M warmup / 100M measurement",
               "complete_input_experiments": {"old": "22/22", "new": "11/11"},
               "diagnosed_runs": 3, "same_binary_t0_old_buf": t0["binary_sha256"] == old["binary_sha256"],
               "same_binary_t0_new_buf": t0["binary_sha256"] == new["binary_sha256"],
               "external_fingerprints_match": 70, "guest_readfile_sha256": readfiles[0],
               "raw_sha256": hashes, "v2_checks": checks,
               "new_vs_t0_ipc_pct": 100 * (new["ipc"] / t0["ipc"] - 1),
               "old_vs_t0_ipc_pct": 100 * (old["ipc"] / t0["ipc"] - 1),
               "new_vs_old_ipc_pct": 100 * (new["ipc"] / old["ipc"] - 1),
               "new_vs_t0_extra_cycles": new["cycles"] - t0["cycles"],
               "new_vs_old_extra_cycles": new["cycles"] - old["cycles"],
               "formulas": {"accuracy_pct": "100*(timelyUseful+lateUseful)/accepted",
                            "timely_rate_pct": "100*timelyUseful/(timelyUseful+lateUseful)",
                            "timely_coverage_pct": "100*timelyEpisodes/demandEpisodes; includes carry-in",
                            "mean_pq_cycles": "pfqWaitTicks/pfqDequeued/core clock period; dequeued cohort",
                            "mean_fill_cycles": "acceptToFillTicks/fillSamples/core clock period"},
               "limits": ["Historical new-buf comparison across different binaries, without independent +10 ablation.",
                          "100M full-system macro instructions do not freeze Kafka user work or the dynamic instruction mix.",
                          "Stall counters overlap; their differences cannot be added to partition extra CPU cycles.",
                          "No event-level evidence isolates scheduler, GC, RAS damage, cache pollution or individual blocking prefetches.",
                          "Only Kafka is diagnosed; all-workload performance and GeoMean figures remain in the accepted comparison.",
                          "External input hashes compared from accepted provenance; large external inputs not reread."]}
    args.out.mkdir(parents=True)
    write_csv(args.out / "kafka-metrics.csv", rows)
    write_csv(args.out / "kafka-comparison.csv", comparison)
    write_csv(args.out / "selected-raw-stats.csv", raw)
    (args.out / "validation.json").write_text(json.dumps(summary, indent=2) + "\n")
    plot(args.out, rows)
    print(json.dumps({k: summary[k] for k in ("valid", "diagnosed_runs", "new_vs_t0_ipc_pct",
                                             "old_vs_t0_ipc_pct", "new_vs_old_ipc_pct",
                                             "new_vs_t0_extra_cycles", "new_vs_old_extra_cycles")}, indent=2))


def plot(out, rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    font = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    font_manager.fontManager.addfont(str(font))
    plt.rcParams.update({"font.family": font_manager.FontProperties(fname=str(font)).get_name(),
                         "axes.unicode_minus": False, "font.size": 11, "pdf.fonttype": 42})
    labels, x = ["T0 baseline", "上一版 buf", "新 buf +10"], list(range(3))
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 9))
    ax = axes[0, 0]
    bars = ax.bar(x, [r["ipc"] for r in rows], color=["#77879c", "#c9954a", "#218b83"], width=.6)
    for i, bar in enumerate(bars):
        r = rows[i]
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height()+.009,
                f'{r["ipc"]:.6f}\n{100*(r["ipc"]/rows[0]["ipc"]-1):+.3f}%', ha="center", fontsize=11)
    ax.set_ylim(0, .88)
    ax.set_ylabel("IPC")
    ax.set_title("4.22% 降幅在上一版 buf 已存在")
    panels = ((axes[0, 1], (("user_instructions", "用户态", "#77879c"),
                             ("nonuser_instructions", "非用户态", "#c9954a")), 1e6, "提交指令 (M)", "固定 100M 指令，执行构成不同"),
              (axes[1, 0], (("return_mispredictions", "Return 错误", "#c95e57"),
                             ("other_branch_mispredictions", "其他分支错误", "#77879c")), 1e6, "提交分支错误 (M)", "新增分支错误主要来自 Return"),
              (axes[1, 1], (("pdip_timelyUseful", "及时有用", "#218b83"),
                             ("pdip_lateUseful", "迟到有用", "#c9954a"),
                             ("pdip_unused", "未使用", "#b9c2ce"),
                             ("pdip_pending", "待关闭", "#c95e57")), 1e3, "PDIP accepted 请求 (K)", "新 buf 质量提高，有用请求量减少"))
    for axis, fields, scale, ylabel, title in panels:
        bottom = [0., 0., 0.]
        for field, label, color in fields:
            values = [r[field]/scale for r in rows]
            axis.bar(x, values, bottom=bottom, color=color, width=.6, label=label)
            if field in ("user_instructions", "nonuser_instructions"):
                for i, value in enumerate(values):
                    axis.text(i, bottom[i]+value/2, f"{value:.3f}", ha="center", va="center", color="white")
            bottom = [a+b for a, b in zip(bottom, values)]
        if fields[0][0] != "user_instructions":
            for i, value in enumerate(bottom):
                axis.text(i, value+max(bottom)*.025, f"{value:.3f}", ha="center")
        axis.set_ylim(0, max(bottom)*1.28)
        axis.set_ylabel(ylabel)
        axis.set_title(title)
        axis.legend(loc="upper center", bbox_to_anchor=(.5, 1.01), ncol=2, frameon=False, fontsize=9)
    for axis in axes.flat:
        axis.set_xticks(x, labels)
        axis.grid(axis="y", alpha=.2)
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)
    fig.suptitle("Kafka：IPC 下降的原始统计证据", fontsize=20, y=.985)
    fig.text(.5, .937, "SimPoint 2 · core1 · 10M warmup / 100M measurement · 新/旧 buf 使用不同 binary", ha="center", color="#596573")
    fig.text(.5, .03, "统计展示相关变化，不能独立分摊新增周期；非用户态不等于已确定的调度或 GC。\n"
             "新 buf 比上一版少 3,315 cycles；PDIP 请求变少不能单独解释旧版已有的降幅。", ha="center", fontsize=10, color="#596573")
    fig.subplots_adjust(left=.085, right=.985, top=.865, bottom=.11, hspace=.38, wspace=.3)
    for extension in ("png", "pdf"):
        fig.savefig(out / ("kafka-diagnosis." + extension), dpi=180, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
