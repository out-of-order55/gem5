#!/usr/bin/env python3
"""Record available raw evidence without accepting an incomplete PDIP pair."""

import argparse
import csv
import json
from pathlib import Path
import sys

from analyze_pdip_buffered_trigger_formal import CORE, PDIP, stats_blocks
from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS, sha256_file
from validate_prefetch_metrics_v2 import validate, read_counts, check_counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    provenance = json.loads((root / "provenance.json").read_text())
    for relative, expected in provenance["frozen_sha256"].items():
        if sha256_file(root / relative) != expected:
            raise ValueError("frozen artifact changed: " + relative)
    for record in provenance["external_inputs"]:
        s = Path(record["path"]).stat()
        if [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns] != record["identity"]:
            raise ValueError("external input changed: " + record["path"])
    points = list(csv.DictReader((root / "inputs/quick-points.csv").open()))
    rows, errors, evidence = [], [], {}
    for point in points:
        w, sid = point["workload"], int(point["sid"])
        for arm in ("t0", "buffer-on"):
            run = root / arm / "formal" / w / "pdip" / f"simpoint-{sid}"
            if not (run / "gem5.log").exists():
                continue
            try:
                _, checks = validate(run, "formal")
                config = json.loads((run / "config.json").read_text())
                children = config["board"]["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
                p = children[1]
                if ([c["type"] for c in children] != ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"]
                        or p["pdip_key_mode"] != BASELINE_KEY
                        or any(p[k] != v for k, v in BASELINE_PARAMS.items())
                        or p["buffered_trigger_training"] != (arm == "buffer-on")):
                    raise ValueError("wrong PDIP arm configuration")
                blocks = stats_blocks(run / "stats.txt")
                if len(blocks) != 2:
                    raise ValueError("expected warmup and final statistics blocks")
                for block, limit in zip(blocks, (10000000, 100000000)):
                    if not limit <= block[CORE + "thread_0.numInsts"] <= limit + 12:
                        raise ValueError("wrong instruction interval")
                final = blocks[-1]
                counts = read_counts(final, PDIP[:-1])
                _, ratios = check_counts(counts, final, PDIP[:-1])
                rows.append({"workload": w, "sid": sid, "arm": arm,
                             "accuracy_pct": ratios["accuracy"] * 100,
                             "timely_rate_pct": ratios["timelyRate"] * 100,
                             "ipc": final[CORE + "commitStats0.numInsts"] / final[CORE + "numCycles"],
                             **{k: counts[k] for k in ("accepted", "timelyUseful", "lateUseful", "unused", "pending")},
                             "accepted_refills": int(final[PDIP + "pdipAcceptedRefills"]),
                             "legacy_fill_events": int(final[PDIP + "pdipPrefetchFills"]),
                             "warmup_end_inflight": int(blocks[0][PDIP + "pdipOutstandingInflight"])})
                evidence[str(run.relative_to(root))] = checks
            except (OSError, ValueError, KeyError) as error:
                errors.append({"run": str(run), "error": str(error)})
    statuses = {arm: json.loads((root / arm / "run-status.json").read_text())
                if (root / arm / "run-status.json").exists() else None
                for arm in ("t0", "buffer-on")}
    record = {"raw_runs_validated": len(rows), "expected_pair_runs": 2 * len(points),
              "comparison_available": False, "pair_accepted": False,
              "errors": errors, "wrapper_states": {a: s.get("state") if s else None for a, s in statuses.items()},
              "metric_definitions": {"accuracy": "(timelyUseful+lateUseful)/accepted",
                                     "timelyRate": "timelyUseful/(timelyUseful+lateUseful)",
                                     "ipc": "core1 committed instructions / cycles"},
              "limits": "Raw per-workload evidence only. No pair difference, pooled metric or GeoMean. Legacy fill events include carry-in; accepted_refills is the measured accepted cohort.",
              "checks": evidence}
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "readiness.json").write_text(json.dumps(record, indent=2) + "\n")
    if rows:
        with (args.out / "available-per-workload.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    figure, axes = plt.subplots(figsize=(14, 5))
    positions = list(range(len(points)))
    for arm, offset in (("t0", -0.2), ("buffer-on", 0.2)):
        available = {r["workload"] for r in rows if r["arm"] == arm}
        axes.bar([p + offset for p in positions], [int(p["workload"] in available) for p in points],
                 width=0.4, label=arm)
    axes.set_xticks(positions)
    axes.set_xticklabels([p["workload"].replace("benchbase-", "") for p in points], rotation=55, ha="right")
    axes.set_yticks([0, 1])
    axes.set_ylabel("Validated raw run present")
    axes.set_title("Available raw evidence; paired performance comparison unavailable")
    axes.legend()
    figure.tight_layout()
    for extension in ("png", "pdf"):
        figure.savefig(args.out / ("completion-status." + extension))
    print(json.dumps({k: v for k, v in record.items() if k != "checks"}, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
