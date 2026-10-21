#!/usr/bin/env python3
"""Decompose configuration accuracy into owner mix, useful and unused counts."""
import argparse
import csv
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

from compare_pdip_five_arms import CORE, PF, accepted, sha, stats
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "01_baseline"))
from archive_fdip_pdip_reference import verify, write_csv
import matplotlib.pyplot as plt
import numpy as np

COUNTS = ("accepted", "timelyUseful", "lateUseful", "unused", "otherClosed", "unknown", "pending")
ARMS = ("fdip", "pdip", "buf", "encode", "buf-encode")


def derived(r):
    r["useful"] = r["timelyUseful"] + r["lateUseful"]
    r["accuracy_pct"] = 100 * r["useful"] / r["accepted"]
    r["timely_rate_pct"] = 100 * r["timelyUseful"] / r["useful"]
    r["unused_rate_pct"] = 100 * r["unused"] / r["accepted"]
    r["other_unresolved_rate_pct"] = 100 * (r["otherClosed"] + r["unknown"] + r["pending"]) / r["accepted"]
    assert math.isclose(r["accuracy_pct"] + r["unused_rate_pct"] + r["other_unresolved_rate_pct"], 100, abs_tol=1e-10)
    return r


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline-root", type=Path, required=True)
    p.add_argument("--feature-root", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    verify(a.baseline_root)
    accepted(a.feature_root, True)
    points = list(csv.DictReader((a.baseline_root / "baseline-pdip.csv").open()))
    assert len(points) == len({(p["workload"], p["sid"]) for p in points}) == 11
    rows, evidence, contexts = [], {}, []
    for point in points:
        for arm in ARMS:
            root = a.baseline_root if arm in ("fdip", "pdip") else a.feature_root
            run = root / "formal" / point["workload"] / arm / ("simpoint-" + point["sid"])
            s = stats(run / "stats.txt")
            assert 100_000_000 <= int(s[CORE + ".commitStats0.numInsts"]) < 100_000_100
            evidence[str((run / "stats.txt").resolve())] = sha(run / "stats.txt")
            assert (run / "gem5.log").read_text().count("end of SimPoint interval") == 1
            cfg = json.loads((run / "config.json").read_text())
            evidence[str((run / "config.json").resolve())] = sha(run / "config.json")
            children = cfg["board"]["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
            owners = [("all", PF)] + [("fdip" if c["type"] == "FetchDirectedPrefetcher" else "pdip", c["path"]) for c in children]
            group = []
            for owner, prefix in owners:
                r = dict(workload=point["workload"], sid=point["sid"], arm=arm, owner=owner)
                for k in COUNTS:
                    r[k] = int(s[prefix + ".prefetchMetricsV2." + k])
                assert r["accepted"] == sum(r[k] for k in COUNTS[1:])
                group.append(derived(r))
            for k in COUNTS:
                assert group[0][k] == sum(r[k] for r in group[1:])
            rows.extend(group)
            if arm != "fdip":
                ctx = dict(workload=point["workload"], arm=arm)
                for k in ("candidates", "trainingEvents", "predictorHits", "targetEncodingVictimEvictions", "targetAddressOverflows", "targetEncodingConfidenceIncrements", "targetEncodingConfidenceDecrements", "bufferedTriggerSelected", "bufferedTriggerTimelySelected", "bufferedTriggerFallback"):
                    ctx[k] = int(s[PF + ".prefetchers1." + k])
                contexts.append(ctx)
    summary = []
    for arm in ARMS:
        for owner in ("all", "fdip", "pdip"):
            g = [r for r in rows if r["arm"] == arm and r["owner"] == owner]
            if not g:
                continue
            assert len(g) == 11
            summary.append(derived(dict(arm=arm, owner=owner, **{k: sum(r[k] for r in g) for k in COUNTS})))
    comparisons = []
    for point in points:
        w = point["workload"]
        g = {(r["arm"], r["owner"]): r for r in rows if r["workload"] == w}
        for arm in ("buf", "encode", "buf-encode"):
            base, new = g["pdip", "all"], g[arm, "all"]
            d = dict(workload=w, arm=arm, accuracy_delta_pp=new["accuracy_pct"] - base["accuracy_pct"],
                unused_delta_pp=new["unused_rate_pct"] - base["unused_rate_pct"],
                accepted_change_pct=100 * (new["accepted"] / base["accepted"] - 1),
                useful_change_pct=100 * (new["useful"] / base["useful"] - 1))
            for owner in ("fdip", "pdip"):
                x, y = g["pdip", owner], g[arm, owner]
                d[owner + "_unused_delta"] = y["unused"] - x["unused"]
                # Symmetric two-factor identity: delta(sum w*a)=sum(mean(w)*delta(a)+mean(a)*delta(w)).
                wx, wy = x["accepted"] / base["accepted"], y["accepted"] / new["accepted"]
                d[owner + "_accuracy_effect_pp"] = (wx + wy) / 2 * (y["accuracy_pct"] - x["accuracy_pct"])
                d[owner + "_mix_effect_pp"] = (x["accuracy_pct"] + y["accuracy_pct"]) / 2 * (wy - wx)
            assert math.isclose(sum(d[o + s] for o in ("fdip", "pdip") for s in ("_accuracy_effect_pp", "_mix_effect_pp")), d["accuracy_delta_pp"], abs_tol=1e-10)
            comparisons.append(d)
    a.out.mkdir(parents=True, exist_ok=True)
    for name, values in (("per-owner", rows), ("pooled", summary), ("mechanism-counters", contexts), ("comparison-vs-pdip", comparisons)):
        write_csv(a.out / (name + ".csv"), values)
    all_rows = [r for r in rows if r["owner"] == "all"]
    assert len(all_rows) == 55
    write_csv(a.out / "unused-rate.csv", all_rows)
    wide = [dict(workload=p["workload"], **{arm: next(r["unused_rate_pct"] for r in all_rows
        if r["workload"] == p["workload"] and r["arm"] == arm) for arm in ARMS}) for p in points]
    wide.append(dict(workload="Pooled", **{arm: next(r["unused_rate_pct"] for r in summary
        if r["arm"] == arm and r["owner"] == "all") for arm in ARMS}))
    write_csv(a.out / "unused-wide.csv", wide)
    fig, axes = plt.subplots(2, 1, figsize=(16, 9), layout="constrained")
    names = dict(zip(ARMS, ("FDIP", "PDIP", "PDIP+BUF", "PDIP+ENCODE", "PDIP+BUF+ENCODE")))
    colors = dict(zip(ARMS, ("#777777", "#0072B2", "#009E73", "#E69F00", "#CC79A7")))
    labels = [p["workload"].removeprefix("benchbase-").split(".")[0] for p in points] + ["Pooled"]
    x = np.arange(len(labels))
    for ax, owner, arms in ((axes[0], "all", ARMS), (axes[1], "pdip", ARMS[1:])):
        width = .8 / len(arms)
        for i, arm in enumerate(arms):
            values = [next(r["unused_rate_pct"] for r in rows if r["workload"] == p["workload"]
                and r["owner"] == owner and r["arm"] == arm) for p in points]
            values.append(next(r["unused_rate_pct"] for r in summary if r["owner"] == owner and r["arm"] == arm))
            bars = ax.bar(x + (i - (len(arms) - 1) / 2) * width, values, width,
                color=colors[arm], label=names[arm])
            ax.bar_label(bars, labels=[f"{v:.1f}" for v in values], padding=2, fontsize=6.5, rotation=90)
        ax.set_xticks(x, labels, rotation=25, ha="right")
        ax.set_ylim(0, ax.get_ylim()[1] + 8)
        ax.set_ylabel("Unused / accepted (%)")
        ax.set_title("Combined FDIP+PDIP owners" if owner == "all" else "PDIP owner only")
        ax.axvline(10.5, color="black", linewidth=.7, linestyle="--")
        ax.grid(axis="y", alpha=.2)
        ax.set_axisbelow(True)
        ax.legend(ncols=len(arms), fontsize=9)
    fig.suptitle("10M warmup + 100M ROI; Pooled = sum(unused) / sum(accepted)\nCross-version descriptive comparison")
    for ext in ("png", "pdf"):
        fig.savefig(a.out / ("unused-rate." + ext), dpi=170)
    plt.close(fig)
    fig, axes = plt.subplots(2, 1, figsize=(15, 8), layout="constrained")
    x = np.arange(11)
    labels = [p["workload"].removeprefix("benchbase-").split(".")[0] for p in points]
    for i, arm in enumerate(("buf", "encode", "buf-encode")):
        g = [next(r for r in comparisons if r["workload"] == p["workload"] and r["arm"] == arm) for p in points]
        axes[0].bar(x + (i - 1) * .24, [r["accuracy_delta_pp"] for r in g], .24, label=arm)
    g = [next(r for r in comparisons if r["workload"] == p["workload"] and r["arm"] == "buf-encode") for p in points]
    for i, owner in enumerate(("fdip", "pdip")):
        axes[1].bar(x + (i - .5) * .35, [r[owner + "_unused_delta"] / 1e6 for r in g], .35, label=owner.upper())
    for ax in axes:
        ax.set_xticks(x, labels, rotation=25, ha="right")
        ax.axhline(0, color="black", linewidth=.7)
        ax.legend()
        ax.grid(axis="y", alpha=.2)
    axes[0].set_ylabel("Combined accuracy change vs PDIP (pp)")
    axes[1].set_ylabel("BUF+ENCODE unused delta vs PDIP (million)")
    fig.suptitle("10M+100M; owner counts and descriptive cross-version differences")
    for ext in ("png", "pdf"):
        fig.savefig(a.out / ("accuracy-diagnosis." + ext), dpi=160)
    plt.close(fig)
    artifacts = {p.name: sha(p) for p in a.out.iterdir() if p.suffix in (".csv", ".png", ".pdf")}
    (a.out / "validation.json").write_text(json.dumps(dict(passed=True, runs=55, owner_rows=len(rows), combined_rows=len(all_rows),
        checked_at=datetime.now(timezone.utc).isoformat(), evidence_sha256=evidence, output_sha256=artifacts,
        unused_definition="unused / accepted; unused closes an unused accepted line on cache eviction; pooled sums raw counts",
        checks="archived baseline/source acceptance and hashes; final ROI stats; owner lifecycle and sums; accuracy+unused+other/unresolved=100%; exact mix/accuracy decomposition",
        limitations="Different baseline binary/Return/filter settings; no request-by-request counterfactual or unused lead-time trace; marginal net changes are not incremental request accuracy"), indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
