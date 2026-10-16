#!/usr/bin/env python3
"""Explain a fully accepted PDIP/buffered matrix using ROI counters only."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
import sys


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    # The frozen analyzer validates original argv/config and both stats blocks.
    # Use its original helpers without changing any recorded runtime/manifest.
    sys.path.insert(0, str(root / "code"))
    from run_pdip_buffered_return_matrix import setup, verify
    common = setup(root)
    manifest = verify(root)
    out = root / "analysis"
    validation = json.loads((out / "validation.json").read_text())
    if not validation["passed"] or validation["completed"] != 22:
        raise ValueError("require all 22 runs to pass the frozen analyzer first")
    core = "board.processor.cores1.core."
    cache = "board.cache_hierarchy.l1icaches1."
    wrapper = cache + "prefetcher."
    pdip = wrapper + "prefetchers1."
    original = {(r["workload"], r["arm"]): r for r in
                csv.DictReader((out / "per-arm.csv").open())}
    rows = []
    measurements = [(root, j) for j in manifest["jobs"]]
    if manifest.get("reused_baseline"):
        reused = manifest["reused_baseline"]
        measurements += [(Path(reused["root"]), j) for j in reused["jobs"]]
    for source, job in measurements:
        run = source / "formal" / job["workload"] / job["arm"] / f"simpoint-{job['sid']}"
        s = common.stats_blocks(run / "stats.txt")[-1]
        old = original[(job["workload"], job["arm"])]
        row = dict(workload=job["workload"], simpoint=job["sid"], arm=job["arm"])
        weight = re.search(r"Ran SimPoint \d+ with weight ([0-9.eE+-]+)", (run / "gem5.log").read_text())
        row["actualSimpointWeight"] = float(weight.group(1)) if weight else None
        for field in ("instructions", "cycles", "accepted", "timelyUseful", "lateUseful", "unused",
                      "otherClosed", "unknown", "pending", "carryInTimely", "carryInLate", "carryInClosed",
                      "trainingEvents", "criticalBlocks", "targetTranslationRequests", "bufferedLeadSamples",
                      "bufferedLeadOver1000", "bufferedLeadMedianCycles", "translationPending", "pfqPending"):
            row[field] = int(old[field])
        row["ipc"] = float(old["ipc"])
        row["bufferedLeadMeanCycles"] = float(old["bufferedLeadMeanCycles"])
        for field in ("encodedLiveRows", "targetEncodingVictimEvictions", "targetEncodingConfidenceIncrements",
                      "targetEncodingConfidenceDecrements", "targetEncodingConfidenceInvalidations"):
            row[field] = int(old.get(field, 0))
        row["bufferedLeadOver1000Pct"] = 100 * row["bufferedLeadOver1000"] / row["bufferedLeadSamples"] if row["bufferedLeadSamples"] else 0
        row["pdipAccuracyPct"] = 100 * (row["timelyUseful"] + row["lateUseful"]) / row["accepted"] if row["accepted"] else None
        row["pdipUnusedPct"] = 100 * row["unused"] / row["accepted"] if row["accepted"] else None
        for owner, prefix in (("pdip", pdip), ("fdip", wrapper + "prefetchers0."), ("combined", wrapper)):
            metric = prefix + "prefetchMetricsV2."
            for field in ("accepted", "timelyUseful", "lateUseful", "unused", "timelyEpisodes", "demandEpisodes", "demandMissEpisodes", "demandUnknownEpisodes"):
                row[owner + "_" + field] = int(s[metric + field])
            row[owner + "_timelyCoveragePct"] = (100 * s[metric + "timelyEpisodes"] / s[metric + "demandEpisodes"]
                                                 if s[metric + "demandEpisodes"] else None)
        for field, stat in {
            "fetchIcacheWaitCycles": core + "fetchStats0.icacheStallCycles",
            "fetchItlbWaitCycles": core + "fetch.status::itlbWait",
            "decodeIdleCycles": core + "decode.status::Idle",
            "l1iDemandMisses": cache + "demandMisses::total",
            "l1iDemandAccesses": cache + "demandAccesses::total",
            "itlbWalks": core + "mmu.itb.walks",
            "itlbL1Misses": core + "mmu.itb.exMisses",
        }.items():
            row[field] = int(s[stat])
        if row["fetchIcacheWaitCycles"] != int(s[core + "fetch.status::icacheWaitResponse"]):
            raise ValueError(f"{run}: fetch I-cache wait stat aliases disagree")
        row["l1iDemandMpki"] = row["l1iDemandMisses"] * 1000 / row["instructions"]
        rows.append(row)
    write_csv(out / "diagnostic-per-arm.csv", rows)
    changes = []
    fields = ("accepted", "timelyUseful", "lateUseful", "unused", "trainingEvents", "criticalBlocks",
              "targetTranslationRequests", "fetchIcacheWaitCycles", "fetchItlbWaitCycles", "decodeIdleCycles",
              "l1iDemandMisses", "itlbWalks", "fdip_accepted", "fdip_timelyUseful", "fdip_lateUseful",
              "combined_demandMissEpisodes")
    for workload in dict.fromkeys(r["workload"] for r in rows):
        by_arm = {r["arm"]: r for r in rows if r["workload"] == workload}
        base, buf = by_arm["pdip"], by_arm["pdip-buffered"]
        result = dict(workload=workload, simpoint=base["simpoint"],
                      ipcChangePct=100 * (buf["ipc"] / base["ipc"] - 1))
        for field in fields:
            result[field + "Base"] = base[field]
            result[field + "Buffered"] = buf[field]
            result[field + "ChangePct"] = 100 * (buf[field] / base[field] - 1) if base[field] else None
        for field in ("pdipAccuracyPct", "pdipUnusedPct", "pdip_timelyCoveragePct", "combined_timelyCoveragePct"):
            result[field + "Base"] = base[field]
            result[field + "Buffered"] = buf[field]
            result[field + "ChangePp"] = buf[field] - base[field]
        for field in ("bufferedLeadMedianCycles", "bufferedLeadMeanCycles", "bufferedLeadOver1000Pct"):
            result[field] = buf[field]
        changes.append(result)
    write_csv(out / "diagnostic-per-point.csv", changes)
    totals = {}
    for arm in ("pdip", "pdip-buffered"):
        selected = [r for r in rows if r["arm"] == arm]
        sums = {field: sum(r[field] for r in selected) for field in fields}
        sums.update({field: sum(r[field] for r in selected) for field in
                     ("otherClosed", "unknown", "pending", "carryInTimely", "carryInLate", "carryInClosed",
                      "combined_timelyEpisodes", "combined_demandEpisodes", "bufferedLeadSamples", "bufferedLeadOver1000")})
        sums["pdipAccuracyPct"] = 100 * (sums["timelyUseful"] + sums["lateUseful"]) / sums["accepted"]
        sums["pdipUnusedPct"] = 100 * sums["unused"] / sums["accepted"]
        sums["combinedTimelyCoveragePct"] = 100 * sums["combined_timelyEpisodes"] / sums["combined_demandEpisodes"]
        totals[arm] = sums
    (out / "diagnostic-summary.json").write_text(json.dumps(totals, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [r["workload"].replace("benchbase-", "").replace(".no_security_features", "") for r in changes]
    fig, axes = plt.subplots(2, 2, figsize=(13, 8))
    x = list(range(len(changes)))
    for ax, field, title in (
        (axes[0, 0], "acceptedChangePct", "PDIP accepted requests: change (%)"),
        (axes[0, 1], "lateUsefulChangePct", "PDIP late useful requests: change (%)"),
        (axes[1, 0], "pdipAccuracyPctChangePp", "PDIP useful / accepted: change (pp)"),
        (axes[1, 1], "fetchIcacheWaitCyclesChangePct", "Fetch I-cache wait cycles: change (%)"),
    ):
        values = [r[field] for r in changes]
        bars = ax.bar(x, values, color="#437aa3")
        ax.bar_label(bars, fmt="%.1f", fontsize=7, padding=2)
        ax.axhline(0, color="black", linewidth=.6)
        ax.set_xticks(x, labels, rotation=55, ha="right", fontsize=7)
        ax.set_title(title)
        ax.margins(y=.25)
    encoded = json.loads((root / "provenance.json").read_text()).get("candidate_encoding", False)
    fig.suptitle("Buffered includes Return" + (" + encoded targets" if encoded else "") +
                 " vs PDIP base ignoring Return | 11 fixed points | 1M + 10M")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / f"diagnostics.{suffix}", dpi=180)
    plt.close(fig)
    print(json.dumps(totals, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
