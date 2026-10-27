#!/usr/bin/env python3
"""Analyze address-level HBE payload overflow and source lifecycle evidence."""

import argparse
import csv
import sqlite3
from collections import defaultdict
from pathlib import Path


MASK64 = (1 << 64) - 1


def u64(value):
    return int(value) & MASK64


def s64(value):
    value = u64(value)
    return value - (1 << 64) if value >= (1 << 63) else value


def signed_width(value):
    value = s64(value)
    return ((~value).bit_length() + 1) if value < 0 else value.bit_length() + 1


def fmt(value):
    return f"0x{u64(value):016x}"


def stats_block(path):
    blocks = path.read_text(errors="replace").split(
        "---------- Begin Simulation Statistics ----------"
    )
    if len(blocks) < 2:
        raise ValueError(f"no stats block: {path}")
    values = {}
    for line in blocks[-1].splitlines():
        fields = line.split()
        if len(fields) >= 2:
            try:
                values[fields[0]] = float(fields[1])
            except ValueError:
                pass
    return values


def write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run = args.run_dir.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    db = run / "pdip.sqlite.core1"
    stats_path = run / "stats.txt"
    if not db.is_file() or not stats_path.is_file():
        raise SystemExit(f"missing completed run files: {db} / {stats_path}")
    stats = stats_block(stats_path)
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise SystemExit(f"SQLite integrity failed: {integrity}")

    overflow = []
    source_ids = set()
    query = """SELECT id,tick,source,target,target_physical_line,delta_lines,
        delta_width,required_bits,available_bits,mask_bits,confidence_bits,
        selected,reason,target_domain FROM pdip_target_overflow_events ORDER BY id"""
    for row in conn.execute(query):
        (event_id, tick, source, target, physical, delta, width, required,
         available, mask, confidence, selected, reason, domain) = row
        source_u, target_u = u64(source), u64(target)
        delta_s = s64(delta)
        expected_delta = s64((target_u >> 6) - (source_u >> 6))
        expected_width = signed_width(expected_delta)
        if delta_s != expected_delta or int(width) != expected_width:
            raise SystemExit(
                f"invalid DB arithmetic at event {event_id}: "
                f"stored ({delta},{width}) expected ({expected_delta},{expected_width})"
            )
        source_ids.add(source_u)
        direction = ("high_to_low" if (source_u >> 63) and not (target_u >> 63)
                     else "low_to_high" if not (source_u >> 63) and (target_u >> 63)
                     else "same_va_half")
        overflow.append({
            "id": event_id, "tick": tick, "source": fmt(source_u),
            "target": fmt(target_u), "target_physical_line": fmt(physical),
            "delta_lines": delta_s, "delta_bytes": delta_s * 64,
            "delta_width": width, "required_bits": required,
            "available_bits": available, "mask_bits": mask,
            "confidence_bits": confidence, "selected": selected,
            "direction": direction, "reason": reason, "target_domain": domain,
        })

    lifecycle = defaultdict(list)
    lifecycle_query = """SELECT id,epoch,tick,action,trigger_addr,target_addr,
        sampled,trained,row_allocated,target_inserted,target_updated,
        live_target_count,row_occupancy FROM active_lifecycle_events
        ORDER BY id"""
    for row in conn.execute(lifecycle_query):
        (event_id, epoch, tick, action, source, target, sampled, trained,
         allocated, inserted, updated, live_count, occupancy) = row
        source_u, target_u = u64(source), u64(target)
        if source_u in source_ids:
            lifecycle[source_u].append({
                "id": event_id, "epoch": epoch, "tick": tick,
                "action": action, "source": fmt(source_u),
                "target": fmt(target_u), "sampled": sampled,
                "trained": trained, "row_allocated": allocated,
                "target_inserted": inserted, "target_updated": updated,
                "live_target_count": live_count, "row_occupancy": occupancy,
            })
    conn.close()

    overflow_fields = list(overflow[0]) if overflow else [
        "id", "tick", "source", "target", "target_physical_line",
        "delta_lines", "delta_bytes", "delta_width", "required_bits",
        "available_bits", "mask_bits", "confidence_bits", "selected",
        "direction", "reason", "target_domain"
    ]
    write_csv(out / "overflow-events.csv", overflow, overflow_fields)

    grouped = defaultdict(list)
    for event in overflow:
        grouped[event["source"]].append(event)
    source_rows = []
    lifecycle_rows = []
    for source, events in grouped.items():
        source_u = int(source, 16)
        related = lifecycle[source_u]
        all_targets = sorted({event["target"] for event in events})
        other_targets = sorted({row["target"] for row in related
                                if row["action"] in ("train_candidate", "train_accept",
                                                       "target_insert", "target_update")})
        source_rows.append({
            "source": source, "overflow_events": len(events),
            "distinct_overflow_targets": len(all_targets),
            "selected_overflows": sum(int(e["selected"]) for e in events),
            "widths": ";".join(sorted({str(e["delta_width"]) for e in events})),
            "directions": ";".join(sorted({e["direction"] for e in events})),
            "matched_lifecycle_events": len(related),
            "distinct_lifecycle_targets": len(other_targets),
            "lifecycle_targets": ";".join(other_targets),
        })
        lifecycle_rows.extend(related)
    source_fields = list(source_rows[0]) if source_rows else [
        "source", "overflow_events", "distinct_overflow_targets", "selected_overflows",
        "widths", "directions", "matched_lifecycle_events", "distinct_lifecycle_targets",
        "lifecycle_targets"
    ]
    write_csv(out / "source-summary.csv", sorted(source_rows, key=lambda x: (-int(x["overflow_events"]), x["source"])), source_fields)
    lifecycle_fields = list(lifecycle_rows[0]) if lifecycle_rows else [
        "id", "epoch", "tick", "action", "source", "target", "sampled", "trained",
        "row_allocated", "target_inserted", "target_updated", "live_target_count", "row_occupancy"
    ]
    write_csv(out / "source-lifecycle.csv", lifecycle_rows, lifecycle_fields)

    prefix = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1."
    payload_stat = int(stats.get(prefix + "targetAddressOverflowsVaPayload", -1))
    width_total = int(stats.get(prefix + "targetAddressOverflowVaWidths::total", -1))
    direction_total = int(stats.get(prefix + "targetAddressOverflowVaDirections::total", -1))
    selected_stat = int(stats.get(prefix + "targetAddressOverflowsVaSelected", -1))
    lines = [
        "# HBE overflow DB analysis",
        "",
        f"- DB: `{db}`",
        f"- SQLite integrity: `{integrity}`",
        f"- Overflow DB rows: **{len(overflow)}**",
        f"- ROI payload overflow counter: **{payload_stat}**",
        f"- Width histogram total: **{width_total}**",
        f"- Direction histogram total: **{direction_total}**",
        f"- Selected overflow counter: **{selected_stat}**",
        "",
        "The script checked every row with `delta_lines = signed((target >> 6) - (source >> 6))` and the signed two's-complement width. `required_bits` must equal `delta_width + mask_bits + confidence_bits`; HBE payload availability is 60 bits.",
        "",
        "## Direction and Width",
        "",
        "| direction | width | events | selected |",
        "|---|---:|---:|---:|",
    ]
    counts = defaultdict(lambda: [0, 0])
    for event in overflow:
        key = (event["direction"], event["delta_width"])
        counts[key][0] += 1
        counts[key][1] += int(event["selected"])
    for (direction, width), (count, selected) in sorted(counts.items()):
        lines.append(f"| {direction} | {width} | {count} | {selected} |")
    lines += ["", "## Source Correlation", "",
              "`source-summary.csv` reports whether an overflow source also appears as a trigger in `active_lifecycle_events`. An unmatched source means this DB has no lifecycle row with that exact trigger address; it is not interpreted as proof that no other target exists.", ""]
    for row in sorted(source_rows, key=lambda x: (-int(x["overflow_events"]), x["source"]))[:20]:
        lines.append(
            f"- `{row['source']}`: {row['overflow_events']} overflow events, "
            f"{row['distinct_overflow_targets']} distinct overflow targets, "
            f"selected={row['selected_overflows']}, "
            f"lifecycle_matches={row['matched_lifecycle_events']}, "
            f"lifecycle_targets={row['lifecycle_targets'] or 'none'}"
        )
    lines += ["", "## Real Examples", ""]
    for event in overflow[:10]:
        lines.append(
            f"- `{event['source']}` -> `{event['target']}`; "
            f"delta={event['delta_lines']} lines ({event['delta_bytes']} bytes), "
            f"width={event['delta_width']}, required={event['required_bits']}, "
            f"available={event['available_bits']}, selected={event['selected']}, "
            f"direction={event['direction']}"
        )
    (out / "analysis.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {len(overflow)} overflow rows and {len(source_rows)} source summaries to {out}")


if __name__ == "__main__":
    main()
