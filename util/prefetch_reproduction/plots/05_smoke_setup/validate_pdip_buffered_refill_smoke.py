#!/usr/bin/env python3
"""Check the bounded buffered-trigger smoke; no performance comparison."""
import argparse
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "03_diagnostics"))
from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS
from analyze_pdip_buffered_trigger_formal import BUFFER_FIELDS, objects, stats_blocks

PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1"


def check_run(root, arm, enabled):
    run = root / arm / "compression/pdip/simpoint-0"
    log = (run / "gem5.log").read_text()
    if log.count("end of short instruction test") != 1 or any(
            token in log for token in ("fatal:", "panic:", "Traceback")):
        raise ValueError(f"{arm}: completion/error marker check failed")
    status = json.loads((run / "exit-status.json").read_text())
    if (status["exit_code"] != 0 or not status["complete"] or
            status["timed_out"] or status["cancelled"]):
        raise ValueError(f"{arm}: process exit check failed")
    config = json.loads((run / "config.json").read_text())
    pdips = [obj for obj in objects(config) if obj.get("path") == PDIP]
    if len(pdips) != 1 or pdips[0].get("type") != "PriorityDirectedPrefetcher":
        raise ValueError(f"{arm}: wrong measurement PDIP object")
    expected = {**BASELINE_PARAMS, "pdip_key_mode": BASELINE_KEY,
                "buffered_trigger_training": enabled, "buffered_trigger_entries": 6,
                "target_dictionary": False}
    if any(pdips[0].get(key) != value for key, value in expected.items()):
        raise ValueError(f"{arm}: unexpected PDIP config")
    cache = config["board"]["cache_hierarchy"]["l1icaches"][1]
    core = config["board"]["processor"]["cores"][1]["core"]
    children = cache["prefetcher"]["prefetchers"]
    if ([obj["type"] for obj in children] !=
            ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"] or
            any(obj["cpu"] != core["path"] for obj in children)):
        raise ValueError(f"{arm}: wrong topology/CPU")
    predictor = core["branchPred"]
    if (predictor["btb"]["numEntries"] != 8192 or
            predictor["btb"]["victimBtb"] is not None or any(
                predictor.get(key) for key in
                ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim"))):
        raise ValueError(f"{arm}: unexpected BTB/oracle config")
    blocks = stats_blocks(run / "stats.txt")
    if len(blocks) != 1:
        raise ValueError(f"{arm}: short test should have one stats block")
    values = blocks[-1]
    row = {"workload": "compression", "arm": arm}
    for field in BUFFER_FIELDS:
        value = values[PDIP + "." + field]
        if value < 0 or not value.is_integer():
            raise ValueError(f"{arm}: invalid counter {field}")
        row[field] = int(value)
    hist_prefix = PDIP + ".bufferedTriggerLeadCycles::"
    bins = {int(key[len(hist_prefix):]): int(value)
            for key, value in values.items()
            if key.startswith(hist_prefix) and key[len(hist_prefix):].isdecimal()}
    selected = row["bufferedTriggerSelected"]
    if (selected != row["bufferedTriggerTimelySelected"] + row["bufferedTriggerFallback"] or
            selected != row["bufferedTriggerLeadCycles::samples"] or
            selected != sum(bins.values())):
        raise ValueError(f"{arm}: selection/histogram closure failed")
    for idle in (0, 2):
        prefix = f"board.cache_hierarchy.l1icaches{idle}.prefetcher.prefetchers1."
        if any(values[prefix + field] != 0 for field in BUFFER_FIELDS):
            raise ValueError(f"{arm}: buffered counter charged to inactive CPU")
    if enabled:
        if not (row["bufferedTriggerObserved"] > 0 and selected > 0 and
                row["bufferedTriggerTimelySelected"] > 0):
            raise ValueError("enabled smoke did not exercise selection")
        row["timely_lead_below_40"] = sum(v for lead, v in bins.items() if lead < 40) if row["bufferedTriggerFallback"] == 0 else None
    elif any(row[field] != 0 for field in BUFFER_FIELDS):
        raise ValueError("disabled smoke emitted nonzero buffered counters")
    else:
        row["timely_lead_below_40"] = 0
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = [check_run(args.root, "buffer-on", True),
            check_run(args.root, "buffer-off", False)]
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "per-workload.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    result = {"valid": True, "completed_runs": 2, "expected_runs": 2,
              "instance": PDIP, "stats_block": "only/final short-test block",
              "rows": rows, "performance_claim": None,
              "limits": "Fallback and per-event timing boundaries are covered by C++ unit tests. Smoke checks integration and counter closure."}
    (args.out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axis = plt.subplots(figsize=(6, 4))
    axis.bar([row["arm"] for row in rows], [row["bufferedTriggerSelected"] for row in rows])
    axis.set_ylabel("Buffered trigger selections (count)")
    axis.set_title("compression: 10K instruction smoke")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / f"selection-smoke.{suffix}")
    plt.close(fig)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
