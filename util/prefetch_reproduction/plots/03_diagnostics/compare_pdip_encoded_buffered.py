#!/usr/bin/env python3
"""Compare accepted encoded and raw buffered runs sharing the same baseline."""
import argparse
import csv
import json
import math
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    sys.path.insert(0, str(root / "code"))
    from run_pdip_buffered_return_matrix import setup, verify
    from analyze_pdip_buffered_return_matrix import PDIP, objects
    setup(root)
    manifest = verify(root)
    issue_all = json.loads((root / "provenance.json").read_text()).get("candidate_issue_all", False)
    old = Path(manifest["reused_baseline"]["root"])
    for source in (root, old):
        validation = json.loads((source / "analysis/validation.json").read_text())
        if not validation["passed"] or validation["completed"] != 22:
            raise ValueError("both source matrices must have passed all 22 observations")
    def rows(source):
        return list(csv.DictReader((source / "analysis/per-point.csv").open()))
    before = {r["workload"]: r for r in rows(old)}
    paired = []
    for current in rows(root):
        previous = before[current["workload"]]
        if (current["simpoint"] != previous["simpoint"] or
                current["pdip_ipc"] != previous["pdip_ipc"]):
            raise ValueError("baseline or selected point mismatch")
        relative = Path("formal") / current["workload"] / "pdip-buffered" / f"simpoint-{current['simpoint']}"
        configs = [{x["path"]: x for x in objects(json.loads((source / relative / "config.json").read_text()))}[PDIP]
                   for source in (old, root)]
        differences = {k for k in configs[0] if configs[0][k] != configs[1][k]}
        expected_differences = {"source_relative_target_encoding", "virtual_targets"}
        if issue_all:
            expected_differences.add("target_encoding_issue_all")
        if differences != expected_differences:
            raise ValueError(f"unexpected configured PDIP differences: {differences}")
        paired.append(dict(workload=current["workload"], simpoint=current["simpoint"],
            pdip_ipc=float(current["pdip_ipc"]), raw_buffered_ipc=float(previous["buffered_ipc"]),
            encoded_buffered_ipc=float(current["buffered_ipc"]),
            raw_buffered_vs_base_pct=float(previous["ipc_change_pct"]),
            encoded_buffered_vs_base_pct=float(current["ipc_change_pct"]),
            encoded_vs_raw_buffered_pct=100 * (float(current["buffered_ipc"]) / float(previous["buffered_ipc"]) - 1)))
    if len(paired) != 11:
        raise ValueError("expected all eleven points")
    out = root / "analysis"
    with (out / "encoding-comparison.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(paired[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(paired)
    ratio = math.exp(sum(math.log(p["encoded_buffered_ipc"] / p["raw_buffered_ipc"]) for p in paired) / 11)
    (out / "encoding-comparison-validation.json").write_text(json.dumps(dict(
        passed=True, points=11, reference_root=str(old), same_reused_baseline_ipc=True,
        binary_runtime_inputs="verified by frozen baseline reuse manifest",
        configured_pdip_differences=["source_relative_target_encoding false->true", "virtual_targets true->false"] +
            (["target_encoding_issue_all false->true"] if issue_all else []),
        encoded_vs_raw_geomean_pct=100 * (ratio - 1),
        limitation="one run per selected point; not a significance test"), indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    names = [p["workload"].replace("benchbase-", "").replace(".no_security_features", "") for p in paired] + ["GeoMean"]
    changes = [p["encoded_vs_raw_buffered_pct"] for p in paired] + [100 * (ratio - 1)]
    fig, ax = plt.subplots(figsize=(11, 4.5))
    bars = ax.bar(range(12), changes, color=["#328661" if x >= 0 else "#bf6555" for x in changes])
    ax.bar_label(bars, fmt="%.2f", padding=2, fontsize=8)
    ax.axhline(0, color="black", linewidth=.7)
    ax.set_xticks(range(12), names, rotation=45, ha="right", fontsize=8)
    ax.set_ylabel("IPC change encoded / raw buffered (%)")
    ax.set_title("Add source-relative target encoding to buffered + Return | 11 fixed points | 1M + 10M")
    ax.margins(y=.25)
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / f"encoding-comparison.{suffix}", dpi=180)
    plt.close(fig)
    print(f"11/11 matched points: encoded/raw buffered IPC GeoMean change {100 * (ratio - 1):+.6f}%")


if __name__ == "__main__":
    main()
