#!/usr/bin/env python3
"""Analyze passive PDIP FEC events from per-SimPoint SQLite databases."""

from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


CAUSES = ("no_control_flow", "last_taken", "resteer",
          "direction_mispredict", "btb_target_miss")
FREQUENCY_BUCKETS = ("1", "2", "3", "4", "5-8", "9-16", "17+")


def frequency_bucket(count: int) -> str:
    if count <= 4:
        return str(count)
    if count <= 8:
        return "5-8"
    if count <= 16:
        return "9-16"
    return "17+"


def read_events(root: Path) -> tuple[list[dict[str, object]], list[str], set[str]]:
    events: list[dict[str, object]] = []
    missing: list[str] = []
    seen_workloads: set[str] = set()
    for db in sorted(root.glob(
            "*/pdip-monitor/simpoint-*/pdip-debug.sqlite.core1")):
        workload = db.parents[2].name
        simpoint = db.parent.name
        try:
            with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
                columns = {row[1] for row in conn.execute(
                    "PRAGMA table_info(passive_fec_events)")}
                if not columns:
                    missing.append(f"{workload}/{simpoint}: no passive_fec_events")
                    continue
                seen_workloads.add(workload)
                rows = conn.execute(
                    "SELECT epoch,tick,physical_line,trigger_addr,target_pc,cause,"
                    "timely_selected,stall_cycles,backend_stalled,high_cost,valid_trigger "
                    "FROM passive_fec_events ORDER BY id").fetchall()
        except sqlite3.Error as error:
            missing.append(f"{workload}/{simpoint}: {error}")
            continue
        for row in rows:
            (epoch, tick, line, trigger, target_pc, cause, timely, stall,
             backend, high_cost, valid_trigger) = row
            events.append({
                "workload": workload, "simpoint": simpoint,
                "epoch": int(epoch), "tick": int(tick),
                "physical_line": int(line),
                "trigger_addr": int(trigger) if int(valid_trigger) else None,
                "target_pc": int(target_pc), "cause": str(cause),
                "timely_selected": int(timely), "stall_cycles": int(stall),
                "backend_stalled": int(backend),
                "high_cost": int(high_cost), "valid_trigger": int(valid_trigger),
            })
    return events, missing, seen_workloads


def write_csv(path: Path, rows: list[dict[str, object]], fields: tuple[str, ...]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def save_bar_plot(path: Path, title: str, ylabel: str,
                  labels: list[str], values: list[int]) -> None:
    fig, axis = plt.subplots(figsize=(9, 4.8))
    bars = axis.bar(labels, values, color="#4c78a8", width=0.68)
    axis.bar_label(bars, padding=2, fontsize=8)
    axis.set_title(title)
    axis.set_ylabel(ylabel)
    axis.grid(axis="y", alpha=0.25)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path.with_suffix(".png"), dpi=200)
    fig.savefig(path.with_suffix(".pdf"))
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True,
                        help="P-FREQ-TRIGGER result directory")
    parser.add_argument("--out", type=Path,
                        help="Output directory (default: --root/analysis)")
    parser.add_argument("--workload", action="append",
                        help="Expected workload; repeatable for completeness checks")
    args = parser.parse_args()
    out = args.out or args.root / "analysis"
    out.mkdir(parents=True, exist_ok=True)

    events, missing, seen_workloads = read_events(args.root)
    if args.workload:
        missing.extend(f"{workload}: no passive event database"
                       for workload in args.workload
                       if workload not in seen_workloads)
    if not seen_workloads:
        raise SystemExit(f"no passive FEC events found below {args.root}")
    event_fields = tuple(events[0]) if events else (
        "workload", "simpoint", "epoch", "tick", "physical_line",
        "trigger_addr", "target_pc", "cause", "timely_selected",
        "stall_cycles", "backend_stalled", "high_cost", "valid_trigger",
    )
    write_csv(out / "fec-events.csv", events, event_fields)

    line_counts: Counter[tuple[str, str, int]] = Counter()
    relation_counts: Counter[tuple[str, str, int | None, int]] = Counter()
    relation_causes: dict[tuple[str, str, int | None, int], Counter[str]] = defaultdict(Counter)
    for event in events:
        scope = (str(event["workload"]), str(event["simpoint"]))
        line_counts[(*scope, int(event["physical_line"]))] += 1
        if not event["valid_trigger"]:
            continue
        trigger = event["trigger_addr"]
        relation = (*scope, int(trigger) if trigger is not None else None,
                    int(event["physical_line"]))
        relation_counts[relation] += 1
        relation_causes[relation][str(event["cause"])] += 1

    lines_by_scope: dict[tuple[str, str], Counter[int]] = defaultdict(Counter)
    line_triggers: dict[tuple[str, str, int], set[int]] = defaultdict(set)
    trigger_lines: dict[tuple[str, str, int], set[int]] = defaultdict(set)
    for event in events:
        if not event["valid_trigger"] or event["trigger_addr"] is None:
            continue
        scope = (str(event["workload"]), str(event["simpoint"]))
        line = int(event["physical_line"])
        trigger = int(event["trigger_addr"])
        line_triggers[(*scope, line)].add(trigger)
        trigger_lines[(*scope, trigger)].add(line)
    for (workload, simpoint, line), count in line_counts.items():
        lines_by_scope[(workload, simpoint)][line] = count

    line_stalls: Counter[tuple[str, str, int]] = Counter()
    for event in events:
        key = (str(event["workload"]), str(event["simpoint"]),
               int(event["physical_line"]))
        line_stalls[key] += int(event["stall_cycles"])
    frequency_summary = {bucket: {
        "unique_lines": 0, "events": 0, "total_stall_cycles": 0,
        "per_event_stalls": [], "per_line_stalls": [],
        "line_gaps_epochs": [], "line_gaps_ticks": [],
    } for bucket in FREQUENCY_BUCKETS}
    events_by_line: dict[tuple[str, str, int], list[dict[str, object]]] = defaultdict(list)
    for event in events:
        events_by_line[(str(event["workload"]), str(event["simpoint"]),
                        int(event["physical_line"]))].append(event)
    for key, line_events in events_by_line.items():
        bucket = frequency_bucket(len(line_events))
        summary = frequency_summary[bucket]
        stalls = [int(event["stall_cycles"]) for event in line_events]
        summary["unique_lines"] += 1
        summary["events"] += len(line_events)
        summary["total_stall_cycles"] += sum(stalls)
        summary["per_event_stalls"].extend(stalls)
        summary["per_line_stalls"].append(sum(stalls))
        ordered = sorted(line_events, key=lambda event: int(event["tick"]))
        summary["line_gaps_epochs"].extend(
            int(right["epoch"]) - int(left["epoch"])
            for left, right in zip(ordered, ordered[1:]))
        summary["line_gaps_ticks"].extend(
            int(right["tick"]) - int(left["tick"])
            for left, right in zip(ordered, ordered[1:]))

    def percentile(values: list[int], quantile: float) -> float | str:
        if not values:
            return ""
        ordered = sorted(values)
        return float(ordered[min(len(ordered) - 1,
                                 int((len(ordered) - 1) * quantile))])

    frequency_rows = []
    for bucket, summary in frequency_summary.items():
        event_stalls = summary["per_event_stalls"]
        line_stalls_for_bucket = summary["per_line_stalls"]
        frequency_rows.append({
            "frequency_bucket": bucket,
            "unique_lines": summary["unique_lines"],
            "dynamic_events": summary["events"],
            "total_stall_cycles": summary["total_stall_cycles"],
            "stall_fraction": (summary["total_stall_cycles"] /
                               max(1, sum(int(event["stall_cycles"])
                                          for event in events))),
            "mean_stall_per_event": (sum(event_stalls) / len(event_stalls)
                                     if event_stalls else 0),
            "mean_cumulative_stall_per_line": (
                sum(line_stalls_for_bucket) / len(line_stalls_for_bucket)
                if line_stalls_for_bucket else 0),
            "median_gap_epochs": percentile(summary["line_gaps_epochs"], 0.5),
            "p95_gap_epochs": percentile(summary["line_gaps_epochs"], 0.95),
            "median_gap_ticks": percentile(summary["line_gaps_ticks"], 0.5),
            "p95_gap_ticks": percentile(summary["line_gaps_ticks"], 0.95),
        })
    write_csv(out / "fec-frequency-stall-summary.csv", frequency_rows,
              tuple(frequency_rows[0]))
    save_bar_plot(out / "fec-line-frequency-breakdown",
                  "Physical FEC lines by recurrence frequency",
                  "Unique physical lines", list(FREQUENCY_BUCKETS),
                  [int(row["unique_lines"]) for row in frequency_rows])
    save_bar_plot(out / "fec-stall-per-event-by-frequency",
                  "Mean FEC decode stall per event by line frequency",
                  "Mean decode stall cycles per event", list(FREQUENCY_BUCKETS),
                  [int(round(float(row["mean_stall_per_event"])))
                   for row in frequency_rows])

    cause_counts: Counter[str] = Counter()
    for event in events:
        cause_counts[str(event["cause"])] += 1
    cause_rows = [{"cause": cause, "events": cause_counts[cause],
                   "stall_cycles": sum(int(e["stall_cycles"]) for e in events
                                       if e["cause"] == cause)}
                  for cause in CAUSES]
    write_csv(out / "trigger-cause-summary.csv", cause_rows,
              ("cause", "events", "stall_cycles"))
    save_bar_plot(out / "trigger-cause-events",
                  "Passive PDIP FEC events by current trigger cause",
                  "FEC events", [str(row["cause"]) for row in cause_rows],
                  [int(row["events"]) for row in cause_rows])
    save_bar_plot(out / "trigger-cause-stall-cycles",
                  "FEC decode stall by current trigger cause",
                  "Decode stall cycles", [str(row["cause"]) for row in cause_rows],
                  [int(row["stall_cycles"]) for row in cause_rows])

    relation_rows = []
    for relation, count in relation_counts.items():
        workload, simpoint, trigger, target_pc = relation
        line_count = lines_by_scope[(workload, simpoint)]
        same_line_events = [event for event in events
                            if event["workload"] == workload
                            and event["simpoint"] == simpoint
                            and event["trigger_addr"] == trigger
                            and event["physical_line"] == target_pc]
        line_frequency = line_count[int(same_line_events[0]["physical_line"])]
        physical_line = int(same_line_events[0]["physical_line"])
        line_fanin = len(line_triggers[(workload, simpoint, physical_line)])
        trigger_fanout = len(trigger_lines[(workload, simpoint, trigger)]) if trigger is not None else 0
        cause = relation_causes[relation].most_common(1)[0][0]
        relation_rows.append({
            "workload": workload, "simpoint": simpoint,
            "trigger_addr": "" if trigger is None else hex(trigger),
            "target_line": hex(target_pc), "relation_frequency": count,
            "stall_cycles": sum(int(e["stall_cycles"]) for e in same_line_events),
            "physical_line_frequency": line_frequency,
            "line_trigger_fanin": line_fanin,
            "trigger_target_fanout": trigger_fanout,
            "cause": cause,
            "cause_counts": ";".join(
                f"{key}:{value}" for key, value in sorted(relation_causes[relation].items())
            ),
            "low_frequency_class": (
                "no_valid_trigger" if trigger is None else
                "line_one_shot" if line_frequency == 1 else
                "line_recurrent_trigger_split" if count < line_frequency and line_fanin > 1 else
                "target_unstable" if trigger_fanout > 1 else
                "line_recurrent_trigger_split" if count < line_frequency else
                "relation_recurrent"
            ),
            "trigger_misattributed": "not_assessed_by_cause_label",
        })
    relation_rows.sort(key=lambda row: (str(row["workload"]),
                                       int(row["relation_frequency"]),
                                       str(row["trigger_addr"])))
    fields = tuple(relation_rows[0]) if relation_rows else (
        "workload", "simpoint", "trigger_addr", "target_line",
        "relation_frequency", "stall_cycles", "physical_line_frequency",
        "line_trigger_fanin", "trigger_target_fanout", "cause",
        "cause_counts", "low_frequency_class",
        "trigger_misattributed",
    )
    write_csv(out / "trigger-target-relations.csv", relation_rows, fields)
    low = [row for row in relation_rows if int(row["relation_frequency"]) <= 4]
    write_csv(out / "low-frequency-relations.csv", low, fields)
    low_classes: Counter[str] = Counter()
    low_stalls: Counter[str] = Counter()
    for row in low:
        category = str(row["low_frequency_class"])
        low_classes[category] += 1
        low_stalls[category] += int(row["stall_cycles"])
    no_trigger_events = [event for event in events if not event["valid_trigger"]]
    if no_trigger_events:
        low_classes["no_valid_trigger"] += len(no_trigger_events)
        low_stalls["no_valid_trigger"] += sum(
            int(event["stall_cycles"]) for event in no_trigger_events)
    class_labels = sorted(low_classes)
    class_rows = [{"class": label, "relations_or_events": low_classes[label],
                   "stall_cycles": low_stalls[label]} for label in class_labels]
    write_csv(out / "low-frequency-cause-summary.csv", class_rows,
              ("class", "relations_or_events", "stall_cycles"))
    save_bar_plot(out / "low-frequency-relation-counts",
                  "Low-frequency trigger-target relations by observed evidence",
                  "Relations or events", class_labels,
                  [low_classes[label] for label in class_labels])
    save_bar_plot(out / "low-frequency-relation-stall-cycles",
                  "Stall cost of low-frequency relations by observed evidence",
                  "Decode stall cycles", class_labels,
                  [low_stalls[label] for label in class_labels])

    print(f"events={len(events)} lines={len(line_counts)} relations={len(relation_counts)}")
    print(f"wrote {out / 'fec-events.csv'}")
    print(f"wrote {out / 'fec-frequency-stall-summary.csv'}")
    print(f"wrote {out / 'trigger-cause-summary.csv'}")
    print(f"wrote {out / 'trigger-target-relations.csv'}")
    print(f"wrote {out / 'low-frequency-relations.csv'}")
    print(f"wrote plots under {out}")
    if missing:
        print("database issues: " + " | ".join(missing))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
