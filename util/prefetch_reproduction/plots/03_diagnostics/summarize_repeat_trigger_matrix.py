#!/usr/bin/env python3
"""Summarize a fully accepted repeat-trigger matrix from its per-arm CSV."""
import argparse
import csv
import json
import math
from pathlib import Path


ARMS = ("buf", "encode", "buf-encode")


def summarize(root):
    out = root / "analysis"
    validation = json.loads((out / "validation.json").read_text())
    assert validation["passed"] and validation["completed"] == validation["expected"] == 33
    rows = list(csv.DictReader((out / "per-arm.csv").open()))
    assert len(rows) == 33
    names = list(dict.fromkeys(r["workload"] for r in rows))
    assert len(names) == 11
    groups = {w: {r["arm"]: r for r in rows if r["workload"] == w} for w in names}
    assert all(set(g) == set(ARMS) for g in groups.values())

    pooled = {}
    for arm in ARMS:
        data = [g[arm] for g in groups.values()]
        sums = {k: sum(int(r[k]) for r in data) for k in data[0]
                if k not in ("workload", "simpoint", "arm", "ipc") and not k.endswith("_pct")}
        pooled[arm] = dict(
            sums=sums,
            pdip_pooled_accuracy_pct=100 * (sums["pdip_timelyUseful"] + sums["pdip_lateUseful"]) / sums["pdip_accepted"],
            combined_pooled_timely_coverage_pct=100 * sums["combined_timelyEpisodes"] / sums["combined_demandEpisodes"],
            **{o + "_suppression_pct": 100 * sums[o + "_repeatTriggerSuppressed"] / sums[o + "_repeatTriggerChecks"]
               for o in ("pdip", "fdip")})
        geo = 100 * (math.exp(sum(math.log(float(g[arm]["ipc"]) / float(g["buf"]["ipc"]))
                                 for g in groups.values()) / 11) - 1)
        assert math.isclose(geo, validation["ipc_geomean_vs_current_buf_pct"][arm], abs_tol=1e-10)
    (out / "pooled.json").write_text(json.dumps(pooled, indent=2) + "\n")

    lines = ["| Workload/SP | buf IPC | encode IPC变化 | buf+encode IPC变化 | PDIP准确率 buf/encode/组合 % | 共同及时覆盖 buf/encode/组合 % |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    filter_lines = ["| Workload/SP | PDIP过滤率 buf/encode/组合 % | FDIP过滤率 buf/encode/组合 % |",
                    "| --- | ---: | ---: |"]
    for w, group in groups.items():
        label = w.removeprefix("benchbase-").removesuffix(".no_security_features") + "/" + group["buf"]["simpoint"]
        base = float(group["buf"]["ipc"])
        changes = [100 * (float(group[a]["ipc"]) / base - 1) for a in ARMS[1:]]
        metrics = [" / ".join(f'{float(group[a][k]):.3f}' for a in ARMS)
                   for k in ("pdip_accuracy_pct", "combined_coverage_pct")]
        lines.append(f"| {label} | {base:.6f} | {changes[0]:+.3f}% | {changes[1]:+.3f}% | {metrics[0]} | {metrics[1]} |")
        rates = [" / ".join(f'{100 * int(group[a][o + "_repeatTriggerSuppressed"]) / int(group[a][o + "_repeatTriggerChecks"]):.3f}'
                            for a in ARMS) for o in ("pdip", "fdip")]
        filter_lines.append(f"| {label} | {rates[0]} | {rates[1]} |")
    geo = validation["ipc_geomean_vs_current_buf_pct"]
    lines.append(f'| GeoMean（仅IPC比值） | 1.000000x参照 | {geo["encode"]:+.6f}% | {geo["buf-encode"]:+.6f}% | — | — |')
    rates = [" / ".join(f'{pooled[a][o + "_suppression_pct"]:.3f}' for a in ARMS) for o in ("pdip", "fdip")]
    filter_lines.append(f"| 原始计数求和后的过滤率 | {rates[0]} | {rates[1]} |")
    (out / "tables.md").write_text("\n".join(lines) + "\n\n" + "\n".join(filter_lines) + "\n")
    print(json.dumps({a: {k: v for k, v in p.items() if k != "sums"} for a, p in pooled.items()}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    summarize(parser.parse_args().root.resolve())
