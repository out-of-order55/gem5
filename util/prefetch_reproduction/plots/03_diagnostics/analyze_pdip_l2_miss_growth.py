#!/usr/bin/env python3
"""Decompose observed L2 misses in an accepted paired PDIP matrix, without simulation."""

import argparse
import csv
import json
import math
from pathlib import Path

from analyze_pdip_virtual_pair import require, stats_blocks


CPU = "board.processor.cores1.core."
L2 = "board.cache_hierarchy.l2caches1."
OWNERS = {
    "CPU inst": "processor.cores1.core.inst",
    "CPU data": "processor.cores1.core.data",
    "FDIP": "cache_hierarchy.l1icaches1.prefetcher.prefetchers0",
    "PDIP": "cache_hierarchy.l1icaches1.prefetcher.prefetchers1",
    "DTB walker": "processor.cores1.core.mmu.dtb.walker",
    "ITB walker": "processor.cores1.core.mmu.itb.walker",
    "total": "total",
}


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    out = args.out or root / "analysis/l2-miss-growth"
    manifest = json.loads((root / "manifest.json").read_text())
    validation = json.loads((root / "analysis/validation.json").read_text())
    expected = 2 * len(manifest["workloads"])
    require(validation["accepted"] == validation["total"] == expected,
            "complete accepted matrix required")
    rows, caches, pairs = [], [], {}
    for entry in manifest["runs"]:
        run = Path(entry["run_output"])
        record = json.loads((run / "exit.json").read_text())
        require(record["complete"] and record["exit_code"] == 0, "incomplete run")
        require((run / "gem5.log").read_text().count("end of SimPoint interval") == 1,
                "completion marker mismatch")
        s = stats_blocks(run / "stats.txt")[-1]
        board = json.loads((run / "config.json").read_text())["board"]
        clock = board["clk_domain"]["clock"][0]
        l2 = board["cache_hierarchy"]["l2caches"][1]
        require(l2["clk_domain"] == "board.clk_domain", "L2 clock differs")
        require(board["processor"]["cores"][1]["core"]["clk_domain"] ==
                "board.clk_domain", "CPU clock differs")
        insts = s[CPU + "thread_0.numInsts"]
        require(abs(insts - manifest["measurement"]) <= 100, "wrong ROI")
        identity = dict(workload=entry["workload"], sid=entry["sid"], arm=entry["arm"])
        owner_rows = {}
        for metric in ("demandHits", "demandMisses", "demandAccesses",
                       "demandMshrHits", "demandMshrMisses"):
            actual = {k.split("::", 1)[1]: v for k, v in s.items()
                      if k.startswith(L2 + metric + "::") and not k.endswith("::total")}
            require(set(actual) <= set(OWNERS.values()), "unlisted requestor")
            require(sum(actual.values()) == s.get(L2 + metric + "::total", 0),
                    metric + " requestor sum mismatch")
        for owner, requestor in OWNERS.items():
            def stat(metric):
                # gem5 suppresses zero/unobserved vector subnames.
                return s.get(L2 + metric + "::" + requestor, 0)
            hits, misses, accesses = (stat(m) for m in
                                      ("demandHits", "demandMisses", "demandAccesses"))
            require(hits + misses == accesses, "hit/miss/access closure failed")
            require(stat("demandMshrHits") + stat("demandMshrMisses") == misses,
                    "MSHR hit/miss closure failed")
            row = dict(**identity, requestor=owner, instructions=insts,
                       accesses=accesses, hits=hits, misses=misses,
                       miss_rate_percent=100 * misses / accesses if accesses else 0,
                       misses_per_kilo_instruction=1000 * misses / insts,
                       new_mshrs=stat("demandMshrMisses"),
                       mshr_merges=stat("demandMshrHits"),
                       avg_miss_cycles=stat("demandAvgMissLatency") / clock,
                       avg_new_mshr_cycles=stat("demandAvgMshrMissLatency") / clock)
            rows.append(row)
            owner_rows[owner] = row
        pairs.setdefault(entry["workload"], {})[entry["arm"]] = owner_rows
        reserved = s[L2 + "pdipMetadata.reservedBytes"]
        capacity = l2["size"] / 64
        require(reserved % 64 == 0, "unaligned reservation")
        cache = dict(**identity, full_capacity_blocks=capacity,
                     reserved_blocks=reserved / 64,
                     ordinary_capacity_blocks=capacity - reserved / 64,
                     avg_valid_blocks=s[L2 + "tags.tagsInUse"],
                     replacements=s[L2 + "replacements"],
                     writebacks=s[L2 + "writebacks::total"],
                     avg_refs=s[L2 + "tags.avgRefs"])
        for reason in ("no_mshrs", "no_wbuffers", "no_targets"):
            cache["blocked_cycles_" + reason] = s[L2 + "blockedCycles::" + reason]
        for owner in ("CPU inst", "CPU data", "FDIP", "PDIP"):
            cache[owner + "_allocated_avg_blocks"] = s.get(
                L2 + "tags.occupancies::" + OWNERS[owner], 0)
        caches.append(cache)
    require(len(caches) == expected and len(pairs) == expected // 2, "wrong scope")
    changes = []
    for workload, pair in sorted(pairs.items()):
        require(set(pair) == {"pdip", "virtual-pdip"}, "unpaired workload")
        base, virtual = pair["pdip"], pair["virtual-pdip"]
        total_delta = virtual["total"]["misses"] - base["total"]["misses"]
        for owner in OWNERS:
            b, v = base[owner], virtual[owner]
            rb, rv = b["miss_rate_percent"] / 100, v["miss_rate_percent"] / 100
            access_term = (v["accesses"] - b["accesses"]) * rb
            rate_term = v["accesses"] * (rv - rb)
            delta = v["misses"] - b["misses"]
            require(math.isclose(access_term + rate_term, delta, abs_tol=1e-7),
                    "arithmetic decomposition failed")
            changes.append(dict(workload=workload, requestor=owner,
                                base_accesses=b["accesses"], virtual_accesses=v["accesses"],
                                access_change_percent=100 * (v["accesses"] / b["accesses"] - 1) if b["accesses"] else "",
                                base_misses=b["misses"], virtual_misses=v["misses"],
                                miss_delta=delta,
                                miss_change_percent=100 * (v["misses"] / b["misses"] - 1) if b["misses"] else "",
                                base_miss_rate_percent=100 * rb,
                                virtual_miss_rate_percent=100 * rv,
                                miss_rate_delta_pp=100 * (rv - rb),
                                access_term=access_term, rate_term=rate_term,
                                share_of_total_miss_delta_percent=100 * delta / total_delta if total_delta else ""))
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "requestors.csv", rows)
    write_csv(out / "changes.csv", changes)
    write_csv(out / "cache.csv", caches)
    (out / "definitions.json").write_text(json.dumps(dict(
        stats_block="last complete block; target core1; actual instructions and configured clock",
        gates="accepted whole paired matrix; markers; requestor sums; hit/miss/access and MSHR closure; decomposition",
        decomposition="deltaM=(Av-Ab)*rb+Av*(rv-rb); arithmetic identity, not causal attribution",
        limits=["L2 demand vectors include FDIP/PDIP requestors; metadata accesses are separate.",
                "Occupancy attributes block allocation to a requestor, not current use or pollution.",
                "Miss rates use different address/time streams across arms.",
                "No per-set misses, reuse distance, or capacity-only ablation available.",
                "No miss delta is converted to exclusive CPU stall cycles or DRAM transactions."]
    ), indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(len(pairs), 2, figsize=(11, 3.4 * len(pairs)), squeeze=False)
    for (workload, pair), (ax, delta_ax) in zip(sorted(pairs.items()), axes):
        owners = ["CPU inst", "CPU data", "FDIP", "PDIP"]
        for offset, arm, label in ((-0.19, "pdip", "Ordinary PDIP"),
                                   (0.19, "virtual-pdip", "Virtual PDIP")):
            ax.bar([i + offset for i in range(4)],
                   [pair[arm][o]["miss_rate_percent"] for o in owners],
                   width=0.38, label=label)
        ax.set_xticks(range(4), owners)
        ax.set_ylabel("L2 miss rate (%)")
        ax.set_title(workload.replace("benchbase-", ""))
        ax.legend(fontsize=8)
        delta_ax.bar(owners, [pair["virtual-pdip"][o]["misses"] -
                             pair["pdip"][o]["misses"] for o in owners], color="#c76e38")
        delta_ax.set_ylabel("Additional L2 misses (count)")
        delta_ax.set_title("Observed requestor attribution")
    fig.suptitle("Matched 1M + 10M runs: observations, not capacity-only attribution")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / ("l2-miss-growth." + suffix), dpi=160)
    plt.close(fig)
    print(json.dumps(dict(runs=len(caches), gates="passed", output=str(out))))


if __name__ == "__main__":
    main()
