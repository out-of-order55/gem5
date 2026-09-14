#!/usr/bin/env python3
"""Summarize aligned PDIP dynamic-FEC table experiments without running gem5."""

from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path

from common import measurement


COUNTERS = (
    "staticFecLines", "dynamicFecLines", "fecToNonFecLines",
    "nonFecToFecLines", "tableInsertions", "tableReplacements",
    "tableLookups", "fecFilterAllocations", "fecFilterConfirmations",
    "fecFilterDrops", "bloomL0Confirmations", "bloomVictimPromotions",
    "bloomVictimConfirmations", "bloomVictimQueries", "expiredTableEntries", "utilityReplacements",
    "decodeStallEvents", "issued", "candidates",
)

# These are intentionally kept separate from COUNTERS: COUNTERS are owned by
# the active PDIP SimObject, while these values describe the selected CPU and
# its L1I cache.
PREFETCH_QUALITY_COUNTERS = (
    "pfUseful", "pfLate", "pfUnused",
)


# Storage estimates describe the logical hardware representation rather than
# the C++ container implementation.  A Bloom-mode L0 record holds the two
# 64-bit addresses that form an FEC correlation; FIFO bookkeeping is omitted.
BASELINE_TABLE_BITS = 512 * 8 * 90
COMPACT_TABLE_BITS = 256 * 4 * 90
BLOOM_BANK_BITS = 3 * 16384 * 2
BLOOM_L0_BITS = 128 * 2 * 64


def storage_bits(profile: str) -> tuple[int, int, int]:
    """Return main-table, confirmation-filter, and total storage bits."""
    # Evaluation labels may carry an ablation suffix (for example
    # ``tiered-bloom-100pct``).  Keep their physical structure tied to the
    # Bloom profile rather than to the arbitrary label used for a result root.
    is_tiered_bloom = profile.startswith("tiered-bloom")
    table_bits = COMPACT_TABLE_BITS if profile.startswith("compact") or is_tiered_bloom else BASELINE_TABLE_BITS
    filter_bits = BLOOM_BANK_BITS + BLOOM_L0_BITS if is_tiered_bloom else 0
    return table_bits, filter_bits, table_bits + filter_bits


def active_pdip_index(config: Path) -> int | None:
    section = None
    candidates: list[tuple[int, bool]] = []
    for line in config.read_text(errors="replace").splitlines():
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1]
            marker = name.rsplit("prefetchers", 1)
            section = int(marker[1]) if len(marker) == 2 and marker[1].isdigit() else None
        elif section is not None and line == "type=PriorityDirectedPrefetcher":
            candidates.append((section, False))
        elif section is not None and line == "monitor_only=true" and candidates:
            index, _ = candidates[-1]
            if index == section:
                candidates[-1] = (index, True)
    return next((index for index, monitor in candidates if not monitor), None)


def monitor_pdip_index(config: Path) -> int | None:
    """Return the monitor-only PDIP instance used with the FDIP baseline."""
    section = None
    candidates: list[tuple[int, bool]] = []
    for line in config.read_text(errors="replace").splitlines():
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1]
            marker = name.rsplit("prefetchers", 1)
            section = int(marker[1]) if len(marker) == 2 and marker[1].isdigit() else None
        elif section is not None and line == "type=PriorityDirectedPrefetcher":
            candidates.append((section, False))
        elif section is not None and line == "monitor_only=true" and candidates:
            index, _ = candidates[-1]
            if index == section:
                candidates[-1] = (index, True)
    return next((index for index, monitor in candidates if monitor), None)


def value(stats: dict[str, float], index: int, name: str) -> float:
    suffix = f"prefetchers{index}.{name}"
    return sum(number for key, number in stats.items() if key.endswith(suffix))


def cpu_value(stats: dict[str, float], suffix: str) -> float:
    return sum(number for key, number in stats.items() if key.endswith(suffix))


def active_cpu_values(stats: dict[str, float]) -> tuple[float, float]:
    """Return instruction/cycle counters for the known program core (core1)."""
    prefix = "board.processor.cores1.core"
    insts = stats.get(prefix + ".thread_0.numInsts")
    cycles = stats.get(prefix + ".numCycles")
    if insts is None or cycles is None:
        return float("nan"), float("nan")
    return insts, cycles


def l1i_demand_misses(stats: dict[str, float]) -> float:
    """Return demand instruction-cache misses, excluding PF-originated ones."""
    return sum(
        number for key, number in stats.items()
        if ".l1icaches" in key
        and ".demandMisses::processor." in key
        and key.endswith(".core.inst")
    )


def ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else float("nan")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick-points", type=Path, required=True)
    parser.add_argument("--profile", action="append", required=True,
                        metavar="NAME=ROOT")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--fec-baseline", type=Path,
        help=("FDIP --fec-monitor result root. When supplied, static/dynamic "
              "workload groups are classified from its monitor-only PDIP."),
    )
    args = parser.parse_args()

    roots: dict[str, Path] = {}
    for item in args.profile:
        name, separator, root = item.partition("=")
        if not separator or not name or not root:
            parser.error("--profile must be NAME=ROOT")
        roots[name] = Path(root)
    if "baseline" not in roots:
        parser.error("a baseline=ROOT profile is required for relative IPC")

    with args.quick_points.open(newline="", encoding="utf-8") as stream:
        points = list(csv.DictReader(stream))
    fec_groups: dict[str, str] = {}
    if args.fec_baseline:
        fec_missing: list[str] = []
        for point in points:
            workload, sid = point["workload"], int(point["sid"])
            run = args.fec_baseline / workload / "fdip" / f"simpoint-{sid}"
            stats_path, log_path, config_path = run / "stats.txt", run / "gem5.log", run / "config.ini"
            if not (stats_path.is_file() and stats_path.stat().st_size and log_path.is_file()
                    and "end of SimPoint interval" in log_path.read_text(errors="replace")
                    and config_path.is_file()):
                fec_missing.append(f"{workload}/simpoint-{sid}")
                continue
            stats = measurement(run)
            index = monitor_pdip_index(config_path)
            if stats is None or index is None:
                fec_missing.append(f"{workload}/simpoint-{sid} (FEC monitor stats)")
                continue
            static, dynamic = value(stats, index, "staticFecLines"), value(stats, index, "dynamicFecLines")
            fec_groups[workload] = (
                "static-fec" if static >= dynamic and static else
                "dynamic-fec" if dynamic else "no-fec-transition"
            )
        if fec_missing:
            raise RuntimeError("incomplete FDIP FEC baseline results:\n" + "\n".join(fec_missing))
    rows: list[dict[str, object]] = []
    missing: list[str] = []
    for point in points:
        workload, sid = point["workload"], int(point["sid"])
        for profile, root in roots.items():
            run = root / workload / "pdip" / f"simpoint-{sid}"
            stats_path, log_path, config_path = run / "stats.txt", run / "gem5.log", run / "config.ini"
            if not (stats_path.is_file() and stats_path.stat().st_size and log_path.is_file()
                    and "end of SimPoint interval" in log_path.read_text(errors="replace")
                    and config_path.is_file()):
                missing.append(f"{profile}:{workload}/simpoint-{sid}")
                continue
            stats = measurement(run)
            index = active_pdip_index(config_path)
            if stats is None or index is None:
                missing.append(f"{profile}:{workload}/simpoint-{sid} (PDIP stats)")
                continue
            row: dict[str, object] = {
                "profile": profile, "workload": workload, "sid": sid,
                "fec_group": fec_groups.get(workload, "ungrouped"),
            }
            for counter in COUNTERS:
                row[counter] = value(stats, index, counter)
            for counter in PREFETCH_QUALITY_COUNTERS:
                row[counter] = value(stats, index, counter)
            insts, cycles = active_cpu_values(stats)
            row.update(simTicks=stats.get("simTicks", float("nan")),
                       insts=insts, cycles=cycles, ipc=ratio(insts, cycles),
                       cpi=ratio(cycles, insts),
                       l1iDemandMisses=l1i_demand_misses(stats),
                       static_pct=ratio(float(row["staticFecLines"]), float(row["staticFecLines"]) + float(row["dynamicFecLines"])),
                       dynamic_pct=ratio(float(row["dynamicFecLines"]), float(row["staticFecLines"]) + float(row["dynamicFecLines"])),
                       confirmation_rate=ratio(float(row["fecFilterConfirmations"]), float(row["fecFilterAllocations"])),
                       filter_drop_rate=ratio(float(row["fecFilterDrops"]), float(row["fecFilterAllocations"])),
                       replacement_rate=ratio(float(row["tableReplacements"]), float(row["tableInsertions"])))
            rows.append(row)
    if missing:
        raise RuntimeError("incomplete evaluation results:\n" + "\n".join(missing))

    baseline_ipc = {str(row["workload"]): float(row["ipc"]) for row in rows if row["profile"] == "baseline"}
    baseline_cycles = {str(row["workload"]): float(row["cycles"]) for row in rows if row["profile"] == "baseline"}
    for row in rows:
        workload = str(row["workload"])
        row["ipc_vs_baseline"] = ratio(float(row["ipc"]), baseline_ipc[workload])
        row["cycles_vs_baseline"] = ratio(float(row["cycles"]), baseline_cycles[workload])
    aggregates: list[dict[str, object]] = []
    for profile in roots:
        selected = [row for row in rows if row["profile"] == profile]
        aggregate: dict[str, object] = {"profile": profile, "workload": "count-weighted"}
        for counter in (COUNTERS + PREFETCH_QUALITY_COUNTERS
                        + ("simTicks", "insts", "cycles", "l1iDemandMisses")):
            aggregate[counter] = sum(float(row[counter]) for row in selected)
        aggregate["ipc"] = ratio(float(aggregate["insts"]), float(aggregate["cycles"]))
        aggregate["cpi"] = ratio(float(aggregate["cycles"]), float(aggregate["insts"]))
        for name, numerator, denominator in (
            ("static_pct", "staticFecLines", "dynamicFecLines"),
            ("dynamic_pct", "dynamicFecLines", "staticFecLines"),
            ("confirmation_rate", "fecFilterConfirmations", "fecFilterAllocations"),
            ("filter_drop_rate", "fecFilterDrops", "fecFilterAllocations"),
            ("replacement_rate", "tableReplacements", "tableInsertions"),
        ):
            aggregate[name] = ratio(float(aggregate[numerator]),
                                    float(aggregate[numerator]) + float(aggregate[denominator])
                                    if name in ("static_pct", "dynamic_pct") else float(aggregate[denominator]))
        ipc_changes = [float(row["ipc_vs_baseline"]) for row in selected]
        cycle_changes = [float(row["cycles_vs_baseline"]) for row in selected]
        aggregate["ipc_geomean_vs_baseline"] = math.exp(sum(math.log(v) for v in ipc_changes) / len(ipc_changes))
        aggregate["cycles_geomean_vs_baseline"] = math.exp(sum(math.log(v) for v in cycle_changes) / len(cycle_changes))
        table_bits, filter_bits, total_bits = storage_bits(profile)
        aggregate["main_table_storage_bits"] = table_bits
        aggregate["confirmation_storage_bits"] = filter_bits
        aggregate["estimated_storage_bits"] = total_bits
        aggregate["storage_reduction_vs_baseline"] = 1 - float(total_bits) / BASELINE_TABLE_BITS
        aggregates.append(aggregate)

    grouped_aggregates: list[dict[str, object]] = []
    for profile in roots:
        for fec_group in sorted({str(row["fec_group"]) for row in rows}):
            selected = [row for row in rows if row["profile"] == profile and row["fec_group"] == fec_group]
            if not selected:
                continue
            aggregate: dict[str, object] = {
                "profile": profile, "fec_group": fec_group,
                "workload": "count-weighted",
            }
            for counter in (COUNTERS + PREFETCH_QUALITY_COUNTERS
                            + ("simTicks", "insts", "cycles", "l1iDemandMisses")):
                aggregate[counter] = sum(float(row[counter]) for row in selected)
            aggregate["ipc"] = ratio(float(aggregate["insts"]), float(aggregate["cycles"]))
            aggregate["cpi"] = ratio(float(aggregate["cycles"]), float(aggregate["insts"]))
            for name, numerator, denominator in (
                ("static_pct", "staticFecLines", "dynamicFecLines"),
                ("dynamic_pct", "dynamicFecLines", "staticFecLines"),
                ("confirmation_rate", "fecFilterConfirmations", "fecFilterAllocations"),
                ("filter_drop_rate", "fecFilterDrops", "fecFilterAllocations"),
                ("replacement_rate", "tableReplacements", "tableInsertions"),
            ):
                aggregate[name] = ratio(float(aggregate[numerator]),
                                        float(aggregate[numerator]) + float(aggregate[denominator])
                                        if name in ("static_pct", "dynamic_pct") else float(aggregate[denominator]))
            ipc_changes = [float(row["ipc_vs_baseline"]) for row in selected]
            cycle_changes = [float(row["cycles_vs_baseline"]) for row in selected]
            aggregate["ipc_geomean_vs_baseline"] = math.exp(sum(math.log(v) for v in ipc_changes) / len(ipc_changes))
            aggregate["cycles_geomean_vs_baseline"] = math.exp(sum(math.log(v) for v in cycle_changes) / len(cycle_changes))
            table_bits, filter_bits, total_bits = storage_bits(profile)
            aggregate["main_table_storage_bits"] = table_bits
            aggregate["confirmation_storage_bits"] = filter_bits
            aggregate["estimated_storage_bits"] = total_bits
            aggregate["storage_reduction_vs_baseline"] = 1 - float(total_bits) / BASELINE_TABLE_BITS
            grouped_aggregates.append(aggregate)

    args.out.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0])
    with (args.out / "per-workload.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with (args.out / "count-weighted.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(aggregates[0]))
        writer.writeheader()
        writer.writerows(aggregates)
    with (args.out / "grouped-count-weighted.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(grouped_aggregates[0]))
        writer.writeheader()
        writer.writerows(grouped_aggregates)
    print(f"wrote {len(rows)} workload rows to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
