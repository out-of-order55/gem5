#!/usr/bin/env python3
"""Analyze a completed PDIP buffered-trigger formal run."""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "05_smoke_setup"))
from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS
from validate_prefetch_metrics_v2 import COUNTERS, SHARED, read_counts, check_counts


CORE = "board.processor.cores1.core."
PDIP = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."

BUFFER_FIELDS = (
    "bufferedTriggerObserved",
    "bufferedTriggerSelected",
    "bufferedTriggerTimelySelected",
    "bufferedTriggerFallback",
    "bufferedTriggerNoEligibleHistory",
    "bufferedTriggerSquashed",
    "bufferedTriggerLeadCycles::samples",
)


def stats_blocks(path: Path) -> list[dict[str, float]]:
    blocks: list[dict[str, float]] = []
    current: dict[str, float] | None = None
    for line in path.read_text(errors="replace").splitlines():
        if "Begin Simulation Statistics" in line:
            current = {}
        elif "End Simulation Statistics" in line:
            if current is not None:
                blocks.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    return blocks


def objects(value: object):
    if isinstance(value, dict):
        if "path" in value:
            yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def require(values: dict[str, float], key: str, run: Path) -> float:
    if key not in values:
        raise ValueError(f"{run}: missing statistic {key}")
    return values[key]


def check_config(run: Path, latency_mode: str) -> None:
    config = json.loads((run / "config.json").read_text())
    pdips = [obj for obj in objects(config) if obj.get("path") == PDIP[:-1]]
    if len(pdips) != 1 or pdips[0].get("type") != "PriorityDirectedPrefetcher":
        raise ValueError(f"{run}: expected one measurement-core PDIP instance")
    pdip = pdips[0]
    expected = {
        **BASELINE_PARAMS,
        "pdip_key_mode": BASELINE_KEY,
        "buffered_trigger_training": True,
        "buffered_trigger_entries": 6,
        "source_relative_target_encoding": False,
        "target_dictionary": False,
    }
    if latency_mode == "historical-fixed-40":
        expected["buffered_trigger_service_latency"] = 40
    for key, expected_value in expected.items():
        if pdip.get(key) != expected_value:
            raise ValueError(
                f"{run}: {key}={pdip.get(key)!r}, expected {expected_value!r}"
            )
    commands = (run / "command.sh").read_text(errors="replace")
    if "--pdip-debug-db" in commands:
        raise ValueError(f"{run}: SQL debug flag found in formal command")
    core = config["board"]["processor"]["cores"][1]["core"]
    cache = config["board"]["cache_hierarchy"]["l1icaches"][1]
    children = cache["prefetcher"]["prefetchers"]
    if [c["type"] for c in children] != [
        "FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"
    ] or any(c["cpu"] != core["path"] for c in children):
        raise ValueError(f"{run}: wrong FDIP/PDIP topology or CPU")
    pred = core["branchPred"]
    if (pred["btb"]["numEntries"] != 8192 or pred["btb"]["victimBtb"] is not None
            or any(pred.get(k) for k in
                   ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim"))):
        raise ValueError(f"{run}: wrong BTB or enabled oracle")
    argv = json.loads((run / "command.json").read_text())
    for flag, expected_value in (("--warmup-insts", 10000000),
                                 ("--measurement-insts", 100000000)):
        if flag not in argv or int(argv[argv.index(flag) + 1]) != expected_value:
            raise ValueError(f"{run}: wrong {flag}")
    if "--test-insts" in argv or list(run.glob("*.sqlite*")):
        raise ValueError(f"{run}: test or SQL artifact in formal run")
    status = json.loads((run / "exit-status.json").read_text())
    if (status["exit_code"] != 0 or not status["complete"]
            or status["timed_out"] or status["cancelled"]):
        raise ValueError(f"{run}: incomplete or failed process")


def collect(root: Path, latency_mode: str = "measured-refill"
            ) -> tuple[list[dict[str, object]], list[str]]:
    rows: list[dict[str, object]] = []
    errors: list[str] = []
    with (root / "quick-points.csv").open(newline="") as handle:
        points = list(csv.DictReader(handle))
    expected_scope = {(p["workload"], int(p["sid"])) for p in points}
    actual_scope = {(r.parents[1].name, int(r.name.rsplit("-", 1)[1]))
                    for r in root.glob("*/pdip/simpoint-*")}
    if len(expected_scope) != 11 or expected_scope != actual_scope:
        errors.append("workload/SimPoint scope differs from the 11 selected rows")
    status = json.loads((root.parent / "run-status.json").read_text())
    if (status["state"] != "complete" or status["exit_code"] != 0
            or status["expected_runs"] != 11 or status["progress"]["complete"] != 11
            or status["progress"]["failed"] != 0):
        errors.append("wrapper acceptance failed")
    for run in sorted(root.glob("*/pdip/simpoint-*")):
        try:
            required = ("gem5.log", "stats.txt", "config.json", "config.ini", "command.sh",
                        "command.json", "exit-status.json")
            if any(not (run / name).is_file() or not (run / name).stat().st_size
                       for name in required):
                raise ValueError("missing or empty required file")
            log = (run / "gem5.log").read_text(errors="replace")
            if log.count("end of SimPoint interval") != 1:
                raise ValueError("completion marker count is not one")
            if any(token in log for token in ("fatal:", "panic:", "Traceback")):
                raise ValueError("simulator error marker found")
            check_config(run, latency_mode)
            blocks = stats_blocks(run / "stats.txt")
            if len(blocks) != 2:
                raise ValueError(f"expected two statistics blocks, got {len(blocks)}")
            values = blocks[-1]
            for block, limit in ((blocks[0], 10000000), (values, 100000000)):
                insts = require(block, CORE + "thread_0.numInsts", run)
                if not limit <= insts <= limit + 12:
                    raise ValueError("wrong warmup or measurement instruction count")
                children = [read_counts(block, PDIP[:-2] + str(i)) for i in range(2)]
                # Both children share one Multi wrapper and demand denominators.
                wrapper = "board.cache_hierarchy.l1icaches1.prefetcher"
                total_counts = read_counts(block, wrapper)
                check_counts(total_counts, block, wrapper)
                for i, counts in enumerate(children):
                    path = PDIP[:-2] + str(i)
                    check_counts(counts, block, path)
                    key = "board.cache_hierarchy.l1icaches1.HardPFReq.mshrMisses::" + path.split(".", 1)[1]
                    if block.get(key, 0) != counts["accepted"]:
                        raise ValueError("cache requestor accepted count mismatch")
                if any(total_counts[k] != sum(c[k] for c in children)
                       for k in COUNTERS if k not in SHARED):
                    raise ValueError("Multi/child metrics V2 sum mismatch")
                if any(c[k] != total_counts[k] for c in children for k in SHARED):
                    raise ValueError("Multi/child shared denominator mismatch")
                if total_counts["demandEpisodes"] != (
                    sum(c["timelyEpisodes"] for c in children)
                    + total_counts["demandMissEpisodes"] + total_counts["demandUnknownEpisodes"]
                ):
                    raise ValueError("Multi demand episode closure failed")
            names = {
                "instructions": CORE + "commitStats0.numInsts",
                "cycles": CORE + "numCycles",
                "ipc": CORE + "ipc",
                "pdip_issued": PDIP + "pfIssued",
                "pdip_useful": PDIP + "pfUseful",
                "pdip_unused": PDIP + "pfUnused",
                "pdip_accuracy": PDIP + "accuracy",
                "pdip_coverage": PDIP + "coverage",
                "demand_misses": PDIP + "demandMshrMisses",
                "table_lookups": PDIP + "tableLookups",
                "predictor_hits": PDIP + "predictorHits",
                "predictor_misses": PDIP + "predictorMisses",
                "queue_issued": PDIP + "pdipQueueIssued",
                "accepted": PDIP + "pdipAccepted",
                "dropped": PDIP + "pdipDropped",
                "accepted_refills": PDIP + "pdipAcceptedRefills",
                "outstanding_inflight": PDIP + "pdipOutstandingInflight",
                "prefetch_fills": PDIP + "pdipPrefetchFills",
                "critical_blocks": PDIP + "criticalBlocks",
                "training_events": PDIP + "trainingEvents",
            }
            row: dict[str, object] = {
                "workload": run.parents[1].name,
                "simpoint": int(run.name.rsplit("-", 1)[1]),
            }
            for output_name, stat_name in names.items():
                row[output_name] = require(values, stat_name, run)
            for name in BUFFER_FIELDS:
                row[name] = require(values, PDIP + name, run)
            if not math.isclose(float(row["ipc"]), float(row["instructions"]) /
                                float(row["cycles"]), abs_tol=1e-6):
                raise ValueError("IPC disagrees with committed instructions/cycles")
            row["stats_ipc"] = row["ipc"]
            row["ipc"] = float(row["instructions"]) / float(row["cycles"])
            hist_prefix = PDIP + "bufferedTriggerLeadCycles::"
            hist = {int(k[len(hist_prefix):]): v for k, v in values.items()
                    if k.startswith(hist_prefix) and k[len(hist_prefix):].isdecimal()}
            if sum(hist.values()) != row["bufferedTriggerSelected"]:
                raise ValueError("lead histogram does not close selected")
            if (latency_mode == "historical-fixed-40" and
                    sum(v for lead, v in hist.items() if lead >= 40) !=
                    row["bufferedTriggerTimelySelected"]):
                raise ValueError("historical fixed-40 histogram does not close timely")
            row["buffer_timely_fraction"] = (float(row["bufferedTriggerTimelySelected"]) /
                                               float(row["bufferedTriggerSelected"])) if row["bufferedTriggerSelected"] else 0.0
            counts = read_counts(values, PDIP[:-1])
            _, ratios = check_counts(counts, values, PDIP[:-1])
            row.update({"v2_" + k: v for k, v in {**counts, **ratios}.items()})
            if (row["bufferedTriggerTimelySelected"] + row["bufferedTriggerFallback"]
                    != row["bufferedTriggerSelected"]):
                raise ValueError("timely plus fallback does not close selected")
            if row["bufferedTriggerLeadCycles::samples"] != row["bufferedTriggerSelected"]:
                raise ValueError("lead histogram samples do not close selected")
            if row["queue_issued"] != row["accepted"] + row["dropped"]:
                raise ValueError("PDIP queue closure failed")
            if row["accepted"] != row["accepted_refills"] + row["outstanding_inflight"]:
                raise ValueError("PDIP accepted/refill/inflight closure failed")
            if row["accepted_refills"] != row["prefetch_fills"]:
                raise ValueError("PDIP refill/fill closure failed")
            if row["predictor_hits"] + row["predictor_misses"] != row["table_lookups"]:
                raise ValueError("PDIP lookup closure failed")
            rows.append(row)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            errors.append(f"{run}: {error}")
    rows.sort(key=lambda row: str(row["workload"]))
    return rows, errors


def write_outputs(rows: list[dict[str, object]], errors: list[str], out: Path,
                  root: Path, latency_mode: str = "measured-refill") -> dict:
    out.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0])
    with (out / "per-workload.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    def total(name: str) -> int:
        return sum(int(row[name]) for row in rows)

    selected = total("bufferedTriggerSelected")
    timely = total("bufferedTriggerTimelySelected")
    observed = total("bufferedTriggerObserved")
    issued = total("pdip_issued")
    useful = total("pdip_useful")
    result = {
        "valid": not errors and len(rows) == 11,
        "completed_runs": len(rows),
        "expected_runs": 11,
        "errors": errors,
        "source": {
            "binary_sha256_recorded_in_preflight": re.search(
                r"Binary SHA256: `([0-9a-f]{64})`",
                (root.parent / "EXPERIMENT.md").read_text()).group(1),
            "warmup_insts": 10000000,
            "measurement_insts": 100000000,
            "pdip_key_mode": "unified-trigger",
            "buffered_trigger_entries": 6,
            "buffered_trigger_selection_deadline": latency_mode,
        },
        "buffer_totals": {
            "observed": observed,
            "selected": selected,
            "timely_selected": timely,
            "fallback_selected": total("bufferedTriggerFallback"),
            "no_eligible_history": total("bufferedTriggerNoEligibleHistory"),
            "squashed": total("bufferedTriggerSquashed"),
            "lead_histogram_samples": total("bufferedTriggerLeadCycles::samples"),
            "selection_rate_pct": 100.0 * selected / observed if observed else math.nan,
            "timely_rate_of_selected_pct": 100.0 * timely / selected if selected else math.nan,
            "fallback_rate_of_selected_pct": 100.0 * total("bufferedTriggerFallback") / selected if selected else math.nan,
        },
        "pdip_totals": {
            "queue_issued": total("queue_issued"),
            "accepted": total("accepted"),
            "dropped": total("dropped"),
            "outstanding_inflight": total("outstanding_inflight"),
            "prefetch_fills": total("prefetch_fills"),
            "pf_issued": issued,
            "pf_useful": useful,
            "legacy_pf_unused_shared_do_not_attribute": total("pdip_unused"),
            "legacy_useful_per_issued_pct": 100.0 * useful / issued if issued else math.nan,
            "demand_misses": total("demand_misses"),
            "critical_blocks": total("critical_blocks"),
            "training_events": total("training_events"),
        },
        "performance_raw": {
            "total_committed_instructions": total("instructions"),
            "total_cycles": total("cycles"),
            "instruction_weighted_ipc": total("instructions") / total("cycles"),
            "arithmetic_mean_ipc": sum(float(row["ipc"]) for row in rows) / len(rows),
        },
    }
    v2_counts = {name: total("v2_" + name) for name in COUNTERS}
    useful_v2 = v2_counts["timelyUseful"] + v2_counts["lateUseful"]
    result["metrics_v2_pdip"] = {
        **v2_counts,
        "accuracy": useful_v2 / v2_counts["accepted"],
        "timelyRate": v2_counts["timelyUseful"] / useful_v2,
        "timelyCoverage": v2_counts["timelyEpisodes"] / v2_counts["demandEpisodes"],
    }
    (out / "aggregate.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [str(row["workload"]) for row in rows]
    x = list(range(len(rows)))
    width = 0.38
    timely_rates = [100.0 * float(row["bufferedTriggerTimelySelected"]) / float(row["bufferedTriggerSelected"])
                    if row["bufferedTriggerSelected"] else 0.0 for row in rows]
    fallback_rates = [100.0 * float(row["bufferedTriggerFallback"]) / float(row["bufferedTriggerSelected"])
                      if row["bufferedTriggerSelected"] else 0.0 for row in rows]
    fig, axis = plt.subplots(figsize=(12, 5.5))
    timely_label = ("timely (>=40 cycles)" if latency_mode == "historical-fixed-40"
                    else "timely (per-miss refill latency)")
    axis.bar([i - width / 2 for i in x], timely_rates, width,
             label=timely_label, color="#4472c4")
    axis.bar([i + width / 2 for i in x], fallback_rates, width, label="fallback", color="#ed7d31")
    axis.set_xticks(x, labels, rotation=35, ha="right")
    axis.set_ylabel("Selected trigger share (%)")
    axis.set_title("PDIP buffered-trigger selection by workload")
    axis.set_ylim(0, 105)
    axis.grid(axis="y", alpha=0.25)
    axis.legend()
    fig.tight_layout()
    fig.savefig(out / "buffered-trigger-selection.png", dpi=180)
    fig.savefig(out / "buffered-trigger-selection.pdf")
    plt.close(fig)

    ipc = [float(row["ipc"]) for row in rows]
    fig, axis = plt.subplots(figsize=(12, 5.5))
    bars = axis.bar(x, ipc, color="#70ad47")
    axis.set_xticks(x, labels, rotation=35, ha="right")
    axis.set_ylabel("Core1 IPC")
    axis.set_title("PDIP buffered-trigger: raw per-workload IPC")
    axis.grid(axis="y", alpha=0.25)
    for bar, value in zip(bars, ipc):
        axis.text(bar.get_x() + bar.get_width() / 2, value + 0.01, f"{value:.3f}",
                  ha="center", va="bottom", fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "ipc-by-workload.png", dpi=180)
    fig.savefig(out / "ipc-by-workload.pdf")
    plt.close(fig)

    short_labels = [label.replace("benchbase-", "").replace(".no_security_features", "")
                    for label in labels]
    fig, axes = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True)
    for axis, field, title in zip(axes, ("accuracy", "timelyRate"),
                                 ("Useful / accepted (%)", "Timely / useful (%)")):
        heights = [100 * float(row["v2_" + field]) for row in rows]
        bars = axis.bar(x, heights, color="#4472c4")
        for bar, height in zip(bars, heights):
            axis.text(bar.get_x() + bar.get_width() / 2, height + 1,
                      f"{height:.1f}", ha="center", fontsize=8)
        axis.set_ylabel(title)
        axis.set_ylim(0, 105)
        axis.grid(axis="y", alpha=0.2)
    axes[0].set_title("PDIP actual request outcomes (metrics V2)")
    axes[-1].set_xticks(x, short_labels, rotation=35, ha="right")
    fig.tight_layout()
    for suffix in ("png", "pdf"):
        fig.savefig(out / f"pdip-request-outcomes.{suffix}", dpi=180)
    plt.close(fig)

    lines = [
        "# PDIP buffered-trigger formal analysis", "",
        "- 11/11 workloads completed with one `end of SimPoint interval` marker each.",
        "- Measurement core: `board.processor.cores1.core`; PDIP instance: `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`.",
        f"- Buffer selection uses the original `resteer/lastTaken` stream, six entries, and deadline mode `{latency_mode}`. Mode is explicitly selected from the run's source provenance; the legacy config parameter does not identify the algorithm.",
        "- This is a treatment-only run. The historical baseline binary has a different SHA256, so no speedup or GeoMean claim is made.",
        "",
        "| workload | SID | IPC | observed | selected | timely | fallback | no history | critical blocks | training events | legacy PDIP issued | legacy useful | legacy useful/issued |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        accuracy = 100.0 * float(row["pdip_useful"]) / float(row["pdip_issued"]) if row["pdip_issued"] else 0.0
        lines.append(
            f"| {row['workload']} | {row['simpoint']} | {float(row['ipc']):.6f} | "
            f"{int(row['bufferedTriggerObserved']):,} | {int(row['bufferedTriggerSelected']):,} | "
            f"{int(row['bufferedTriggerTimelySelected']):,} | {int(row['bufferedTriggerFallback']):,} | "
            f"{int(row['bufferedTriggerNoEligibleHistory']):,} | {int(row['critical_blocks']):,} | "
            f"{int(row['training_events']):,} | {int(row['pdip_issued']):,} | "
            f"{int(row['pdip_useful']):,} | {accuracy:.3f}% |"
        )
    lines += [
        "", "## Aggregate", "",
        f"- Buffer observed `{observed:,}`, selected `{selected:,}` ({100.0 * selected / observed:.3f}%), timely `{timely:,}` ({100.0 * timely / selected:.3f}% of selected), fallback `{total('bufferedTriggerFallback'):,}` ({100.0 * total('bufferedTriggerFallback') / selected:.3f}%), no eligible history `{total('bufferedTriggerNoEligibleHistory'):,}`.",
        f"- Squashed buffer entries: `{total('bufferedTriggerSquashed'):,}`. Lead histogram samples: `{total('bufferedTriggerLeadCycles::samples'):,}`, equal to selected records.",
        f"- PDIP queue closure: issued `{total('queue_issued'):,}` = accepted `{total('accepted'):,}` + dropped `{total('dropped'):,}`; accepted refills and PDIP fills are both `{total('prefetch_fills'):,}`.",
        f"- Legacy PDIP child: issued `{issued:,}`, useful `{useful:,}`, pooled useful/issued `{100.0 * useful / issued:.3f}%`. Legacy pfUnused is shared and cannot be attributed to PDIP.",
        f"- Raw core1 IPC ranges from `{min(ipc):.6f}` to `{max(ipc):.6f}`; instruction-weighted bookkeeping IPC is `{result['performance_raw']['instruction_weighted_ipc']:.6f}`.",
        "",
        "## Limits",
        "",
        "- Buffer selection counters are recorded before committed high-cost/backend-stall FEC filtering (at refill for measured-refill, at miss attachment for historical-fixed-40); they are not the timely fraction of final training events.",
        "- Observed counts FTQ insertion snapshots, including repeated trigger addresses, rather than distinct branch instances. Six entries are six snapshots.",
        "- Buffer counters do not prove that the selected trigger caused the IPC result.",
        "- A matched same-binary FDIP+PDIP unified-trigger run with buffering disabled is required to measure the buffer's IPC effect; an FDIP-only control answers a different question.",
    ]
    lines += ["", "## PDIP request metrics V2", "",
              "accuracy=(timelyUseful+lateUseful)/accepted; timelyRate=timelyUseful/(timelyUseful+lateUseful).", "",
              "| workload | accepted | timely useful | late useful | unused | pending | accuracy | timelyRate | timelyCoverage |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in rows:
        lines.append(f"| {row['workload']} | {row['v2_accepted']:,} | {row['v2_timelyUseful']:,} | "
                     f"{row['v2_lateUseful']:,} | {row['v2_unused']:,} | {row['v2_pending']:,} | "
                     f"{row['v2_accuracy']:.3%} | {row['v2_timelyRate']:.3%} | {row['v2_timelyCoverage']:.3%} |")
    lines += ["", f"- Pooled V2 accuracy={result['metrics_v2_pdip']['accuracy']:.3%}, "
              f"timelyRate={result['metrics_v2_pdip']['timelyRate']:.3%}; "
              "these measure actual request outcomes and have different denominators from buffer timeliness."]
    (out / "ANALYSIS.md").write_text("\n".join(lines) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trigger-latency-mode",
                        choices=("measured-refill", "historical-fixed-40"),
                        default="measured-refill",
                        help="Choose from the recorded source/binary provenance, not the legacy config parameter.")
    args = parser.parse_args()
    rows, errors = collect(args.root, args.trigger_latency_mode)
    if errors or len(rows) != 11:
        args.out.mkdir(parents=True, exist_ok=True)
        result = {"valid": False, "completed_runs": len(rows), "errors": errors}
        (args.out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
        return 1
    result = write_outputs(rows, errors, args.out, args.root,
                           args.trigger_latency_mode)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
