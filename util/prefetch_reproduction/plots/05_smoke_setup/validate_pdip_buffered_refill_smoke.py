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
from validate_prefetch_metrics_v2 import validate as validate_v2

PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1"
REDIRECT_FIELDS = (
    "bufferedRedirectSeen", "bufferedRedirectIgnored", "bufferedRedirectRejected",
    "bufferedRedirectDuplicate", "bufferedTriggerLookups",
    "bufferedTriggerNoSourceLookups", "bufferedTriggerOriginalRedirect",
    "bufferedTriggerNoSourceTraining",
)
SOURCE_FIELDS = ("bufferedTriggerSourceLookupMissing",
                 "bufferedTriggerSourceLookupMismatch")


def check_run(root, arm, enabled, redirect_mode=False, queue_margin=10,
              ftq_lookup=False, source_lookup=False):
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
    if redirect_mode:
        expected["buffered_trigger_queue_margin"] = queue_margin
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
    if ftq_lookup:
        if pdips[0]["use_trigger_position"]:
            raise ValueError(f"{arm}: FTQ lookup smoke requires block keys")
        for field in ("ftqInsertions", "tableLookups", "branchBlockLookups",
                      "nipLookups", "trainingEvents"):
            row[field] = int(values[PDIP + "." + field])
        if not (row["tableLookups"] == row["ftqInsertions"] > 0 and
                row["tableLookups"] == row["branchBlockLookups"] + row["nipLookups"]):
            raise ValueError(f"{arm}: FTQ queries are still source-gated")
    if redirect_mode:
        argv = json.loads((run / "command.json").read_text())
        row["test_insts"] = int(argv[argv.index("--test-insts") + 1])
    fields = (BUFFER_FIELDS + (REDIRECT_FIELDS if redirect_mode else ()) +
              (SOURCE_FIELDS if source_lookup else ()))
    for field in fields:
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
        # Service CPUs still execute branches. Without the decoupled FTQ they
        # can observe their own redirects, but cannot lookup/select/train.
        observation = {"bufferedTriggerObserved", "bufferedTriggerSquashed",
                       "bufferedRedirectSeen", "bufferedRedirectIgnored",
                       "bufferedRedirectRejected", "bufferedRedirectDuplicate"}
        if source_lookup:
            observation.update(SOURCE_FIELDS)
        zero_fields = tuple(field for field in fields if not (
            redirect_mode and enabled and field in observation))
        if any(values[prefix + field] != 0 for field in zero_fields):
            raise ValueError(f"{arm}: buffered counter charged to inactive CPU")
        if redirect_mode:
            if config["board"]["processor"]["cores"][idle]["core"]["decoupledFrontEnd"]:
                raise ValueError(f"{arm}: unexpected FTQ on service CPU{idle}")
            if values[prefix + "bufferedRedirectSeen"] != sum(values[prefix + field] for field in (
                    "bufferedTriggerObserved", "bufferedRedirectIgnored",
                    "bufferedRedirectRejected", "bufferedRedirectDuplicate")):
                raise ValueError(f"{arm}: CPU{idle} redirect closure failed")
        if source_lookup and values[prefix + "bufferedTriggerObserved"] != sum(
                values[prefix + field] for field in
                ("bufferedTriggerLookups", *SOURCE_FIELDS)):
            raise ValueError(f"{arm}: CPU{idle} source-query closure failed")
    if enabled:
        if not (row["bufferedTriggerObserved"] > 0 and selected > 0 and
                row["bufferedTriggerTimelySelected"] > 0):
            raise ValueError("enabled smoke did not exercise selection")
        row["timely_lead_below_40"] = sum(v for lead, v in bins.items() if lead < 40) if row["bufferedTriggerFallback"] == 0 else None
    elif any(row[field] != 0 for field in fields):
        raise ValueError("disabled smoke emitted nonzero buffered counters")
    else:
        row["timely_lead_below_40"] = 0
    if redirect_mode:
        if source_lookup and row["bufferedTriggerObserved"] != sum(
                row[field] for field in ("bufferedTriggerLookups", *SOURCE_FIELDS)):
            raise ValueError(f"{arm}: source-query closure failed")
        if row["bufferedRedirectSeen"] != sum(row[field] for field in (
                "bufferedTriggerObserved", "bufferedRedirectIgnored",
                "bufferedRedirectRejected", "bufferedRedirectDuplicate")):
            raise ValueError(f"{arm}: redirect admission closure failed")
        if enabled:
            if ftq_lookup and not (row["bufferedTriggerNoSourceLookups"] > 0 and
                                   row["bufferedRedirectIgnored"] > 0):
                raise ValueError(f"{arm}: no-source/ignored-return lookup path not exercised")
            if not (0 < row["bufferedTriggerLookups"] <= row["bufferedTriggerObserved"] <
                    values[PDIP + ".ftqInsertions"]):
                raise ValueError(f"{arm}: events still behave like FTQ snapshots")
            if values[PDIP + ".lastTakenTriggers"] != 0:
                raise ValueError(f"{arm}: last-taken training used in buffered arm")
            if row["bufferedTriggerFallback"] == 0 and any(
                    lead < queue_margin for lead in bins):
                raise ValueError(f"{arm}: timely selection does not cover PQ margin")
        # Includes per-child and Multi closure, cache admission accounting,
        # instruction interval, and the emitted V2 metric formulas.
        validate_v2(run)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--redirect-events", action="store_true",
                        help="Validate applied-redirect semantics and Metrics V2.")
    parser.add_argument("--queue-margin", type=int, default=10)
    parser.add_argument("--ftq-lookup", action="store_true",
                        help="Require every FTQ to query, including no-redirect FTQs.")
    parser.add_argument("--source-lookup", action="store_true",
                        help="Check source-branch query binding and unavailable evidence.")
    args = parser.parse_args()
    if args.ftq_lookup and not args.redirect_events:
        parser.error("--ftq-lookup requires --redirect-events")
    if args.source_lookup and not args.ftq_lookup:
        parser.error("--source-lookup requires --ftq-lookup")
    rows = [check_run(args.root, "buffer-on", True, args.redirect_events, args.queue_margin, args.ftq_lookup, args.source_lookup),
            check_run(args.root, "buffer-off", False, args.redirect_events, args.queue_margin, args.ftq_lookup, args.source_lookup)]
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "per-workload.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    result = {"valid": True, "completed_runs": 2, "expected_runs": 2,
              "instance": PDIP, "stats_block": "only/final short-test block",
              "rows": rows, "performance_claim": None,
              "redirect_events": args.redirect_events,
              "ftq_lookup": args.ftq_lookup,
              "source_lookup": args.source_lookup,
              "no_source_lookup_meaning": ("query performed without redirect; not skipped"
                                            if args.ftq_lookup else "historical skipped queries"),
              "queue_margin_cycles": args.queue_margin if args.redirect_events else None,
              "limits": "Dynamic admission, repeated FTQ binding, capacity, squash, fallback and time boundaries are covered by C++ unit tests. Smoke checks integration and counter closure; no performance claim."}
    (args.out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axis = plt.subplots(figsize=(6, 4))
    axis.bar([row["arm"] for row in rows], [row["bufferedTriggerSelected"] for row in rows])
    axis.set_ylabel("Buffered trigger selections (count)")
    count = rows[0].get("test_insts", 10000)
    axis.set_title(f"compression: {count:,} instruction smoke")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / f"selection-smoke.{suffix}")
    plt.close(fig)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
