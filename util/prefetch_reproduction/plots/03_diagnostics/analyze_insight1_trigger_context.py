#!/usr/bin/env python3
"""Replay trigger-key ablations using passive PDIP SQLite traces.

The replay is deliberately causal: keys contain only fields captured at FTQ
insertion.  ``target_pc`` is the held-out label and is never used to form a
key.  Each workload is split by event time (70% train, 30% test).  The
production variants are T0/T0C/T1a/T1b/T1/T2/T3; K0/K1/K2 remain aliases for
the earlier report format.
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
import math
from pathlib import Path
import sqlite3

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


DEFAULT_WORKLOADS = (
    "verilator", "kafka.final", "benchbase-tpcc2.no_security_features",
    "tomcat.dacapo-new", "benchbase-ycsb", "benchbase-twitter",
    "benchbase-voter", "benchbase-smallbank", "benchbase-tatp",
    "benchbase-sibench", "benchbase-noop",
)
KEYS = ("T0", "T0C", "T1a", "T1b", "T1", "T2", "T3")
KEY_FIELDS = {
    "T0": ("trigger_addr",),
    "T0C": ("trigger_addr", "cause"),
    "T1a": ("trigger_addr", "cfi_type"),
    "T1b": ("trigger_addr", "predicted_successor"),
    "T1": ("trigger_addr", "cfi_type", "predicted_successor"),
    "T2": ("trigger_addr", "cfi_type", "predicted_successor",
           "previous_cfi1"),
    # Keep history finite and reusable across time.  The full rolling path
    # hash is recorded for inspection but is intentionally not a production
    # replay key because held-out events would rarely match training keys.
    "T3": ("trigger_addr", "cfi_type", "predicted_successor",
           "previous_cfi1", "previous_cfi2"),
}
KEY_FIELDS.update({
    "K0": KEY_FIELDS["T0"],
    "K1": KEY_FIELDS["T1"],
    "K2": KEY_FIELDS["T3"],
})

PLOT_COLORS = (
    "#4c78a8", "#f58518", "#54a24b", "#e45756", "#72b7b2",
    "#b279a2", "#ff9da6",
)

REPLAY_FIELDS = (
    "workload", "simpoint", "event_id", "epoch", "tick",
    "physical_line", "trigger_addr", "valid_trigger", "target_pc",
    "cause", "stall_cycles", "ftq_insert_tick", "miss_tick",
    "refill_tick", "cfi_type", "predicted_successor", "previous_cfi1",
    "previous_cfi2", "key_level", "split", "key_available",
    "key_signature", "predicted_target", "second_target", "target_entropy",
    "prediction_available", "top1_correct", "top2_correct", "wrong_target",
    "no_prediction", "timing_available", "lead_ticks", "service_ticks",
    "timely_top1", "timely_top2",
)


def as_int(value: object, default: int = -1) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def key_value(event: dict[str, object], field: str) -> object:
    if field == "cause":
        value = event.get(field)
        return str(value) if value not in (None, "") else "unknown"
    return as_int(event.get(field))


def key_for(event: dict[str, object], level: str) -> tuple[object, ...] | None:
    if as_int(event.get("valid_trigger"), 0) == 0:
        return None
    values = tuple(key_value(event, field) for field in KEY_FIELDS[level])
    if not isinstance(values[0], int) or values[0] < 0:
        return None
    return values


def entropy(counter: Counter[int]) -> float:
    total = sum(counter.values())
    if not total:
        return 0.0
    return -sum((count / total) * math.log2(count / total)
                for count in counter.values() if count)


def conditional_entropy(pairs: list[tuple[str, int]]) -> float:
    """Return empirical H(target | key) for a set of held-out pairs."""
    grouped: dict[str, Counter[int]] = defaultdict(Counter)
    for key, target in pairs:
        if target >= 0:
            grouped[key][target] += 1
    total = sum(sum(counter.values()) for counter in grouped.values())
    if not total:
        return 0.0
    return sum(sum(counter.values()) / total * entropy(counter)
               for counter in grouped.values())


def read_passive_events(root: Path,
                        workloads: set[str]) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for db in sorted(root.glob("*/pdip-monitor/simpoint-*/pdip-debug.sqlite.core1")):
        workload = db.parents[2].name
        if workload not in workloads:
            continue
        try:
            with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
                columns = {row[1] for row in conn.execute(
                    "PRAGMA table_info(passive_fec_events)")}
                required = {
                    "epoch", "tick", "physical_line", "trigger_addr",
                    "target_pc", "valid_trigger", "cause",
                    "stall_cycles", "ftq_insert_tick", "miss_tick",
                    "refill_tick", "cfi_type", "predicted_successor",
                    "previous_cfi1", "previous_cfi2", "path_hash",
                }
                if not required <= columns:
                    continue
                rows = conn.execute(
                    "SELECT id,epoch,tick,physical_line,trigger_addr,target_pc,"
                    "valid_trigger,cause,"
                    "stall_cycles,ftq_insert_tick,miss_tick,refill_tick,"
                    "cfi_type,predicted_successor,previous_cfi1,previous_cfi2,"
                    "path_hash FROM passive_fec_events ORDER BY id"
                ).fetchall()
        except sqlite3.Error:
            continue
        for row in rows:
            (event_id, epoch, tick, physical_line, trigger, target,
             valid_trigger, cause, stall,
             insert_tick, miss_tick, refill_tick, cfi_type, successor,
             previous_cfi1, previous_cfi2, path_hash) = row
            events.append({
                "workload": workload,
                "simpoint": db.parent.name,
                "event_id": as_int(event_id),
                "epoch": as_int(epoch),
                "tick": as_int(tick),
                "physical_line": as_int(physical_line),
                "trigger_addr": as_int(trigger),
                "valid_trigger": as_int(valid_trigger, 0),
                "target_pc": as_int(target),
                "cause": str(cause),
                "stall_cycles": max(0, as_int(stall, 0)),
                "ftq_insert_tick": as_int(insert_tick),
                "miss_tick": as_int(miss_tick),
                "refill_tick": as_int(refill_tick),
                "cfi_type": as_int(cfi_type, 0),
                "predicted_successor": as_int(successor),
                "previous_cfi1": as_int(previous_cfi1),
                "previous_cfi2": as_int(previous_cfi2),
                "path_hash": as_int(path_hash, 0),
            })
    return events


def _model(events: list[dict[str, object]], level: str,
           split: int) -> tuple[dict[tuple[object, ...], Counter[int]],
                                 dict[tuple[object, ...], float]]:
    model: dict[tuple[object, ...], Counter[int]] = defaultdict(Counter)
    for event in events[:split]:
        key = key_for(event, level)
        target = as_int(event.get("target_pc"))
        if key is not None and target >= 0:
            model[key][target] += 1
    entropies = {key: entropy(counts) for key, counts in model.items()}
    return model, entropies


def replay(events: list[dict[str, object]], level: str) -> list[dict[str, object]]:
    events = sorted(events, key=lambda e: (as_int(e["tick"]),
                                            as_int(e["event_id"])))
    split = max(1, min(len(events), math.floor(len(events) * 0.70)))
    model, entropies = _model(events, level, split)
    output: list[dict[str, object]] = []
    for index, event in enumerate(events):
        key = key_for(event, level)
        counter = model.get(key, Counter()) if index >= split else Counter()
        ranked = counter.most_common(2)
        predicted = ranked[0][0] if ranked else -1
        second = ranked[1][0] if len(ranked) > 1 else -1
        target = as_int(event["target_pc"])
        timing = (as_int(event["ftq_insert_tick"]) >= 0 and
                  as_int(event["miss_tick"]) >= as_int(event["ftq_insert_tick"]) and
                  as_int(event["refill_tick"]) >= as_int(event["miss_tick"]))
        lead = (as_int(event["miss_tick"]) -
                as_int(event["ftq_insert_tick"])) if timing else -1
        service = (as_int(event["refill_tick"]) -
                   as_int(event["miss_tick"])) if timing else -1
        output.append({
            **event,
            "key_level": level,
            "split": "train" if index < split else "test",
            "key_available": int(key is not None),
            "key_signature": repr(key) if key is not None else "<none>",
            "predicted_target": predicted,
            "second_target": second,
            "target_entropy": entropies.get(key, 0.0) if key else 0.0,
            "prediction_available": int(bool(ranked)),
            "top1_correct": int(predicted >= 0 and predicted == target),
            "top2_correct": int(target in {predicted, second}),
            "wrong_target": int(bool(ranked) and target not in {predicted, second}),
            "no_prediction": int(not ranked),
            "timing_available": int(timing),
            "lead_ticks": lead,
            "service_ticks": service,
            "timely_top1": int(timing and predicted == target and lead >= service),
            "timely_top2": int(timing and target in {predicted, second}
                                and lead >= service),
        })
    return output


def ratio(numerator: int | float, denominator: int | float) -> float:
    return float(numerator) / float(denominator) if denominator else 0.0


def summarize(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for row in rows:
        if row["split"] == "test":
            grouped[(str(row["workload"]), str(row["key_level"]))].append(row)
    result: list[dict[str, object]] = []
    for (workload, level), items in sorted(grouped.items()):
        predicted = sum(int(row["prediction_available"]) for row in items)
        timing = sum(int(row["timing_available"]) for row in items)
        stall = sum(int(row["stall_cycles"]) for row in items)
        top1 = sum(int(row["top1_correct"]) for row in items)
        top2 = sum(int(row["top2_correct"]) for row in items)
        timely_top1 = sum(int(row["timely_top1"]) for row in items)
        timely_top2 = sum(int(row["timely_top2"]) for row in items)
        timely_stall_top1 = sum(int(row["stall_cycles"])
                                for row in items if row["timely_top1"])
        timely_stall_top2 = sum(int(row["stall_cycles"])
                                for row in items if row["timely_top2"])
        test_entropy = conditional_entropy(
            [(str(row["key_signature"]), as_int(row["target_pc"]))
             for row in items])
        predicted_entropy = conditional_entropy(
            [(str(row["key_signature"]), as_int(row["target_pc"]))
             for row in items if row["prediction_available"]])
        result.append({
            "workload": workload, "key_level": level,
            "train_events": sum(1 for row in rows
                                 if row["workload"] == workload and
                                 row["key_level"] == level and
                                 row["split"] == "train"),
            "test_events": len(items),
            "predicted_events": predicted,
            "prediction_coverage": ratio(predicted, len(items)),
            "top1_accuracy": ratio(top1, predicted),
            "top2_accuracy": ratio(top2, predicted),
            "top1_all_events": ratio(top1, len(items)),
            "top2_all_events": ratio(top2, len(items)),
            "entropy_mean": ratio(sum(float(row["target_entropy"]) for row in items),
                                   len(items)),
            "heldout_target_entropy": test_entropy,
            "heldout_target_entropy_predicted": predicted_entropy,
            "wrong_target": sum(int(row["wrong_target"]) for row in items),
            "no_prediction": sum(int(row["no_prediction"]) for row in items),
            "timing_events": timing,
            "timely_top1": timely_top1,
            "timely_top2": timely_top2,
            "timely_top1_all_events": ratio(timely_top1, len(items)),
            "timely_top2_all_events": ratio(timely_top2, len(items)),
            "timely_top1_rate": ratio(timely_top1, predicted),
            "timely_top2_rate": ratio(timely_top2, predicted),
            "timely_top1_given_timing": ratio(timely_top1, timing),
            "timely_top2_given_timing": ratio(timely_top2, timing),
            "stall_cycles": stall,
            "stall_weighted_timely_top1": ratio(timely_stall_top1, stall),
            "stall_weighted_timely_top2": ratio(timely_stall_top2, stall),
            "lead_ticks_mean": ratio(sum(max(0, int(row["lead_ticks"]))
                                           for row in items), timing),
            "lead_ticks_p50": percentile([int(row["lead_ticks"]) for row in items
                                           if int(row["lead_ticks"]) >= 0], 50),
            "lead_ticks_p90": percentile([int(row["lead_ticks"]) for row in items
                                           if int(row["lead_ticks"]) >= 0], 90),
        })
    return result


def summarize_by_cause(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """Produce the same held-out metrics after stratifying by trigger cause."""
    causes = sorted({str(row["cause"]) for row in rows
                     if row["split"] == "test"})
    output: list[dict[str, object]] = []
    for cause in causes:
        subset = [row for row in rows if str(row["cause"]) == cause]
        for summary in summarize(subset):
            summary["cause"] = cause
            output.append(summary)
    return output


def information_summary(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """Report held-out conditional entropy reductions for nested keys."""
    by_workload: dict[str, dict[str, list[dict[str, object]]]] = defaultdict(
        lambda: defaultdict(list))
    for row in rows:
        if row["split"] == "test":
            by_workload[str(row["workload"])][str(row["key_level"])].append(row)

    parents = {"T0C": "T0", "T1a": "T0", "T1b": "T0", "T1": "T0",
               "T2": "T1", "T3": "T2"}
    output: list[dict[str, object]] = []
    for workload, variants in sorted(by_workload.items()):
        entropy_by_variant: dict[str, float] = {}
        events_by_variant: dict[str, int] = {}
        for variant in KEYS:
            items = variants.get(variant, [])
            entropy_by_variant[variant] = conditional_entropy(
                [(str(row["key_signature"]), as_int(row["target_pc"]))
                 for row in items])
            events_by_variant[variant] = len(items)
        for variant in KEYS:
            parent = parents.get(variant, "")
            row = {
                "workload": workload,
                "key_level": variant,
                "test_events": events_by_variant[variant],
                "heldout_target_entropy": entropy_by_variant[variant],
                "delta_entropy_vs_t0": entropy_by_variant["T0"] -
                entropy_by_variant[variant],
                "parent_key": parent,
                "delta_entropy_vs_parent": (entropy_by_variant[parent] -
                                              entropy_by_variant[variant]
                                              if parent else 0.0),
            }
            output.append(row)
    return output


def information_summary_from_entropy(
        entropy_by_workload: dict[str, dict[str, float]],
        test_events_by_workload: dict[str, int]) -> list[dict[str, object]]:
    """Build the information table after streaming each replay chunk."""
    parents = {"T0C": "T0", "T1a": "T0", "T1b": "T0", "T1": "T0",
               "T2": "T1", "T3": "T2"}
    output: list[dict[str, object]] = []
    for workload in sorted(entropy_by_workload):
        entropy_by_variant = entropy_by_workload[workload]
        for variant in KEYS:
            parent = parents.get(variant, "")
            output.append({
                "workload": workload,
                "key_level": variant,
                "test_events": test_events_by_workload[workload],
                "heldout_target_entropy": entropy_by_variant[variant],
                "delta_entropy_vs_t0": entropy_by_variant["T0"] -
                entropy_by_variant[variant],
                "parent_key": parent,
                "delta_entropy_vs_parent": (entropy_by_variant[parent] -
                                              entropy_by_variant[variant]
                                              if parent else 0.0),
            })
    return output


def percentile(values: list[int], p: int) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    index = min(len(values) - 1, math.ceil((p / 100) * len(values)) - 1)
    return float(values[index])


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("\n", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=tuple(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _plot_metric(path: Path, summary: list[dict[str, object]], field: str,
                 ylabel: str, title: str) -> None:
    workloads = sorted({str(row["workload"]) for row in summary})
    fig, ax = plt.subplots(figsize=(max(10, len(workloads) * 0.9), 5.2))
    positions = list(range(len(workloads)))
    width = 0.8 / len(KEYS)
    for index, level in enumerate(KEYS):
        values = []
        for workload in workloads:
            matches = [row for row in summary if row["workload"] == workload
                       and row["key_level"] == level]
            values.append(float(matches[0][field]) if matches else 0.0)
        offset = (index - (len(KEYS) - 1) / 2) * width
        bars = ax.bar([position + offset for position in positions], values,
                      width=width, label=level, color=PLOT_COLORS[index])
        ax.bar_label(bars, padding=2, fontsize=7,
                     labels=[f"{value:.1%}" for value in values])
    ax.set_xticks(positions, workloads, rotation=35, ha="right")
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.set_ylim(0, 1.08)
    ax.legend(frameon=False)
    ax.grid(axis="y", alpha=0.25)
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def _plot_lead(path: Path, rows: list[dict[str, object]]) -> None:
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    for level, color in zip(KEYS, PLOT_COLORS):
        values = sorted(int(row["lead_ticks"]) for row in rows
                        if row["split"] == "test" and row["key_level"] == level
                        and int(row["lead_ticks"]) >= 0)
        if not values:
            continue
        ys = [(index + 1) / len(values) for index in range(len(values))]
        ax.step(values, ys, where="post", label=level, color=color)
    ax.set_xlabel("Lead time (ticks)")
    ax.set_ylabel("CDF")
    ax.set_ylim(0, 1)
    ax.set_title("Held-out trigger-context lead-time CDF")
    ax.grid(alpha=0.25)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def _plot_lead_csv(path: Path, replay_path: Path) -> None:
    values = {level: [] for level in KEYS}
    with replay_path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("split") == "test":
                lead = int(row.get("lead_ticks", -1))
                if lead >= 0 and row.get("key_level") in values:
                    values[row["key_level"]].append(lead)
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    for level, color in zip(KEYS, PLOT_COLORS):
        data = sorted(values[level])
        if not data:
            continue
        ys = [(index + 1) / len(data) for index in range(len(data))]
        ax.step(data, ys, where="post", label=level, color=color)
    ax.set_xlabel("Lead time (ticks)")
    ax.set_ylabel("CDF")
    ax.set_ylim(0, 1)
    ax.set_title("Held-out trigger-context lead-time CDF")
    ax.grid(alpha=0.25)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def classify(events: list[dict[str, object]]) -> list[dict[str, object]]:
    relation_frequency: Counter[tuple[str, int, int]] = Counter()
    relation_targets: dict[tuple[str, int, int], set[int]] = defaultdict(set)
    relation_contexts: dict[tuple[str, int, int], set[tuple[object, ...]]] = defaultdict(set)
    for event in events:
        trigger = as_int(event["trigger_addr"])
        target = as_int(event["physical_line"])
        if as_int(event.get("valid_trigger"), 0) and trigger >= 0 and target >= 0:
            relation = (str(event["workload"]), trigger, target)
            relation_frequency[relation] += 1
            relation_targets[relation].add(as_int(event["target_pc"]))
            context = key_for(event, "T1")
            if context is not None:
                relation_contexts[relation].add(context)
    target_frequency: Counter[tuple[str, int]] = Counter()
    trigger_targets: dict[tuple[str, int], set[int]] = defaultdict(set)
    target_triggers: Counter[tuple[str, int]] = Counter()
    for (workload, trigger, target), count in relation_frequency.items():
        target_frequency[(workload, target)] += count
        trigger_targets[(workload, trigger)].add(target)
        target_triggers[(workload, target)] += 1
    rows: list[dict[str, object]] = []
    for (workload, trigger, target), count in sorted(relation_frequency.items()):
        relation_count = count
        target_line_frequency = target_frequency[(workload, target)]
        if relation_count > 16 or target_line_frequency < 17:
            continue
        trigger_targets_count = len(trigger_targets[(workload, trigger)])
        target_trigger_count = target_triggers[(workload, target)]
        targets = relation_targets[(workload, trigger, target)]
        context_keys = relation_contexts[(workload, trigger, target)]
        context_alias = len(targets) > 1 and len(context_keys) > 1
        if context_alias:
            category = "trigger_context_alias"
        elif target_trigger_count > 1 and relation_count <= 16:
            # Multiple triggers sharing a physical line establishes fan-in,
            # but cannot establish that each path is a legal CFG predecessor.
            category = "structural_fan_in_only"
        else:
            category = "structural_fan_in_only"
        rows.append({
            "workload": workload, "trigger_addr": hex(trigger),
            "target_physical_line": hex(max(target, 0)),
            "relation_frequency": relation_count,
            "target_line_frequency": target_line_frequency,
            "trigger_target_count": trigger_targets_count,
            "target_trigger_count": target_trigger_count,
            "context_key_count": len(context_keys),
            "category": category,
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True,
                        help="B1/P-FREQ-TRIGGER root containing passive runs")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workload", action="append")
    args = parser.parse_args()
    workloads = set(args.workload or DEFAULT_WORKLOADS)
    args.out.mkdir(parents=True, exist_ok=True)
    events = read_passive_events(args.root, workloads)
    if not events:
        raise SystemExit("no passive events with K0/K1/K2 fields found")
    replay_path = args.out / "trigger-key-ablation-replay.csv"
    summary_path = args.out / "trigger-key-ablation-summary.csv"
    cause_summary_path = args.out / "trigger-key-ablation-by-cause.csv"
    information_path = args.out / "trigger-key-ablation-information.csv"
    summaries: list[dict[str, object]] = []
    cause_summaries: list[dict[str, object]] = []
    entropy_by_workload: dict[str, dict[str, float]] = defaultdict(dict)
    test_events_by_workload: dict[str, int] = {}
    replay_row_count = 0
    with replay_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=REPLAY_FIELDS,
                                extrasaction="ignore")
        writer.writeheader()
        for workload in sorted(workloads):
            workload_events = [event for event in events
                               if event["workload"] == workload]
            for level in KEYS:
                chunk = replay(workload_events, level)
                summaries.extend(summarize(chunk))
                cause_summaries.extend(summarize_by_cause(chunk))
                test_rows = [row for row in chunk if row["split"] == "test"]
                entropy_by_workload[workload][level] = conditional_entropy(
                    [(str(row["key_signature"]), as_int(row["target_pc"]))
                     for row in test_rows])
                test_events_by_workload[workload] = len(test_rows)
                for row in chunk:
                    writer.writerow({field: row.get(field, "")
                                     for field in REPLAY_FIELDS})
                replay_row_count += len(chunk)
    write_csv(summary_path, summaries)
    write_csv(cause_summary_path, cause_summaries)
    write_csv(information_path, information_summary_from_entropy(
        entropy_by_workload, test_events_by_workload))
    write_csv(args.out / "trigger-aggregation-classification.csv",
              classify(events))
    _plot_metric(args.out / "trigger-key-ablation-accuracy", summaries,
                 "top1_accuracy", "Held-out Top-1 accuracy",
                 "Trigger-key ablation held-out conditional accuracy")
    _plot_metric(args.out / "trigger-key-ablation-coverage", summaries,
                 "prediction_coverage", "Prediction coverage",
                 "Trigger-key ablation prediction coverage")
    _plot_metric(args.out / "trigger-key-ablation-all-event", summaries,
                 "top1_all_events", "All-event Top-1",
                 "Trigger-key ablation all-event Top-1")
    _plot_metric(args.out / "trigger-key-ablation-timely", summaries,
                 "timely_top1_all_events", "Timely Top-1 (all events)",
                 "Trigger-key ablation timely Top-1")
    _plot_lead_csv(args.out / "trigger-key-ablation-lead-time", replay_path)
    print(f"events={len(events)} replay_rows={replay_row_count} summaries={len(summaries)}")
    print(f"wrote {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
