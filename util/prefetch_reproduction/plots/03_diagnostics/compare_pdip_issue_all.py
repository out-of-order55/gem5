#!/usr/bin/env python3
"""Compare confidence-ungated encoding with gated encoding, raw buffered and base."""
import argparse
import csv
import json
import math
from pathlib import Path
import sys


def csv_rows(path):
    with path.open() as handle:
        return list(csv.DictReader(handle))


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    sys.path.insert(0, str(root / "code"))
    from run_pdip_buffered_return_matrix import setup, verify, sha256
    from analyze_pdip_buffered_return_matrix import PDIP, objects
    setup(root)
    manifest = verify(root)
    pro = json.loads((root / "provenance.json").read_text())
    if not pro.get("candidate_issue_all") or not pro.get("candidate_encoding"):
        raise ValueError("requires issue-all encoded candidate")
    gated = Path(pro["gated_encoding_root"])
    raw = Path(pro["raw_buffered_root"])
    sources = dict(raw=raw, gated=gated, issueall=root)
    metrics = {}
    for name, source in sources.items():
        verify(source)
        gate = json.loads((source / "analysis/validation.json").read_text())
        if not gate["passed"] or gate["completed"] != 22:
            raise ValueError(f"all 22 paired observations must pass: {source}")
        if sha256(source / "binary/gem5.fast") != sha256(root / "binary/gem5.fast"):
            raise ValueError("binary mismatch")
        metrics[name] = {(r["workload"], r["arm"]): r for r in
                         csv_rows(source / "analysis/diagnostic-per-arm.csv")}
        if len(metrics[name]) != 22 or {arm for _, arm in metrics[name]} != {"pdip", "pdip-buffered"}:
            raise ValueError("diagnostic table must contain all 22 accepted observations")
    gated_jobs = {(j["workload"], j["sid"]): j for j in json.loads((gated / "manifest.json").read_text())["jobs"]}
    rows, arms = [], []
    fields = ("instructions", "cycles", "ipc", "accepted", "timelyUseful", "lateUseful", "unused",
              "trainingEvents", "criticalBlocks", "targetTranslationRequests", "combined_timelyEpisodes",
              "combined_demandEpisodes", "combined_demandMissEpisodes", "fetchIcacheWaitCycles",
              "fetchItlbWaitCycles", "decodeIdleCycles", "l1iDemandMisses", "itlbWalks",
              "pdipAccuracyPct", "combined_timelyCoveragePct")
    for job in manifest["jobs"]:
        workload, sid = job["workload"], job["sid"]
        oldjob = gated_jobs[(workload, sid)]
        if job["command"].count("--pdip-target-encoding-issue-all") != 1:
            raise ValueError("issue-all must occur exactly once")
        if [x for x in job["command"][3:] if x != "--pdip-target-encoding-issue-all"] != oldjob["command"][3:]:
            raise ValueError("other simulator arguments differ")
        relative = Path("formal") / workload / "pdip-buffered" / f"simpoint-{sid}"
        configs = [{o["path"]: o for o in objects(json.loads((s / relative / "config.json").read_text()))}[PDIP]
                   for s in (gated, root)]
        differences = {k for k in configs[0] if configs[0][k] != configs[1][k]}
        if differences != {"target_encoding_issue_all"} or not configs[1]["target_encoding_issue_all"]:
            raise ValueError(f"unexpected actual PDIP config difference: {differences}")
        row = dict(workload=workload, simpoint=sid)
        for label in ("base", "raw", "gated", "issueall"):
            m = metrics["raw"][(workload, "pdip")] if label == "base" else metrics[label][(workload, "pdip-buffered")]
            if label == "base":
                for family in metrics.values():
                    if family[(workload, "pdip")]["cycles"] != m["cycles"]:
                        raise ValueError("baseline not identical")
            parsed = {field: float(m[field]) if field.endswith(("Pct", "ipc")) else int(m[field]) for field in fields}
            row.update({label + "_" + field: value for field, value in parsed.items()})
            arms.append(dict(workload=workload, simpoint=sid, arm=label,
                             source_root=str(raw if label == "base" else sources[label]), **parsed))
        for candidate in ("raw", "gated", "issueall"):
            row[candidate + "_vs_base_ipc_pct"] = 100 * (row[candidate + "_ipc"] / row["base_ipc"] - 1)
        for reference in ("raw", "gated"):
            row["issueall_vs_" + reference + "_ipc_pct"] = 100 * (row["issueall_ipc"] / row[reference + "_ipc"] - 1)
        for field in ("accepted", "timelyUseful", "lateUseful", "unused", "l1iDemandMisses", "fetchIcacheWaitCycles"):
            row["issueall_vs_gated_" + field + "_pct"] = 100 * (row["issueall_" + field] / row["gated_" + field] - 1)
        rows.append(row)
    if len(rows) != 11:
        raise ValueError("eleven points required")
    out = root / "analysis"
    write_csv(out / "issueall-comparison.csv", rows)
    write_csv(out / "issueall-four-arm.csv", arms)
    geo = {field: 100 * (math.exp(sum(math.log(1 + r[field] / 100) for r in rows) / 11) - 1)
           for field in rows[0] if field.endswith("ipc_pct")}
    sums = {label: {field: sum(a[field] for a in arms if a["arm"] == label)
                    for field in fields if field not in ("ipc", "pdipAccuracyPct", "combined_timelyCoveragePct")}
            for label in ("base", "raw", "gated", "issueall")}
    for label, s in sums.items():
        s["pdipAccuracyPct"] = 100 * (s["timelyUseful"] + s["lateUseful"]) / s["accepted"]
        s["combined_timelyCoveragePct"] = 100 * s["combined_timelyEpisodes"] / s["combined_demandEpisodes"]
    summary = dict(passed=True, points=11, actual_pdip_config_difference=["target_encoding_issue_all false->true"],
                   argv_difference="only --pdip-target-encoding-issue-all after frozen artifact paths",
                   geomean_changes_pct=geo, counter_sums=sums,
                   limitation="one run per fixed point; no significance test; capacity, confidence replacement, range rejects and training probabilities remain")
    (out / "issueall-comparison-validation.json").write_text(json.dumps(summary, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    names = [r["workload"].replace("benchbase-", "").replace(".no_security_features", "") for r in rows] + ["GeoMean"]
    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    for i, (label, color) in enumerate((("raw", "#5f91a6"), ("gated", "#c2865a"), ("issueall", "#448467"))):
        field = label + "_vs_base_ipc_pct"
        axes[0].bar([x + (i - 1) * .25 for x in range(12)], [r[field] for r in rows] + [geo[field]],
                    width=.25, label=label, color=color)
    axes[0].set_ylabel("IPC vs PDIP base (%)")
    for i, (ref, color) in enumerate((("gated", "#448467"), ("raw", "#5f91a6"))):
        field = "issueall_vs_" + ref + "_ipc_pct"
        bars = axes[1].bar([x + (i - .5) * .36 for x in range(12)], [r[field] for r in rows] + [geo[field]],
                          width=.36, label="issue-all / " + ref, color=color)
        axes[1].bar_label(bars, fmt="%.2f", fontsize=7, padding=2)
    axes[1].set_ylabel("IPC change (%)")
    for ax in axes:
        ax.axhline(0, linewidth=.7, color="black")
        ax.legend(fontsize=8)
        ax.margins(y=.25)
    axes[1].set_xticks(range(12), names, rotation=40, ha="right", fontsize=8)
    fig.suptitle("Disable confidence issue gating | 11 fixed points | 1M warmup + 10M ROI")
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(out / f"issueall-comparison.{ext}", dpi=180)
    plt.close(fig)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
