#!/usr/bin/env python3
"""Analyze core-1 L2 demand misses with an exact metadata reservation control."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ARMS = ("reserve-off", "reserve-40kib")
STAT_PATHS = {
    "inst_misses": "board.cache_hierarchy.l2caches1.demandMisses::processor.cores1.core.inst",
    "data_misses": "board.cache_hierarchy.l2caches1.demandMisses::processor.cores1.core.data",
    "reserved_bytes": "board.cache_hierarchy.l2caches1.pdipMetadata.reservedBytes",
    "metadata_reads": "board.cache_hierarchy.l2caches1.pdipMetadata.reads",
    "metadata_writes": "board.cache_hierarchy.l2caches1.pdipMetadata.writes",
    "accepted": "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.prefetchMetricsV2.accepted",
}


def parse_last_stats(path):
    text = path.read_text(errors="replace")
    blocks = re.split(r"^-{5,} Begin Simulation Statistics -{5,}\s*$",
                      text, flags=re.MULTILINE)
    if len(blocks) < 2:
        raise ValueError(f"no statistics block in {path}")
    block = blocks[-1]
    if not re.search(r"^-{5,} End Simulation Statistics\s+-{5,}\s*$",
                     block, re.MULTILINE):
        raise ValueError(f"incomplete final statistics block in {path}")
    values = {}
    for name in STAT_PATHS.values():
        match = re.search(r"^" + re.escape(name) + r"\s+([-+0-9.eE]+)",
                          block, re.MULTILINE)
        if not match:
            raise ValueError(f"missing {name} in final stats block of {path}")
        values[name] = float(match.group(1))
    return {key: values[name] for key, name in STAT_PATHS.items()}


def percent_delta(base, treatment):
    if base == 0:
        return ""
    return 100.0 * (treatment - base) / base


def find_config_object(value, path):
    if isinstance(value, dict):
        if value.get("path") == path:
            return value
        for child in value.values():
            found = find_config_object(child, path)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = find_config_object(child, path)
            if found is not None:
                return found
    return None


def validate_config(path, arm):
    config = json.loads(path.read_text())
    pdip = find_config_object(
        config,
        "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1",
    )
    l2 = find_config_object(config, "board.cache_hierarchy.l2caches1")
    if pdip is None or l2 is None:
        raise ValueError(f"missing core-1 PDIP or L2 config in {path}")
    expected = {
        "monitor_only": True,
        "source_virtualization": arm == "reserve-40kib",
        "virtual_targets": False,
        "source_relative_target_encoding": True,
        "pdip_key_mode": "unified-trigger",
        "event_trigger_training": True,
        "buffered_trigger_training": False,
        "target_encoding_usefulness_feedback": False,
        "target_encoding_payload_bits": 60,
        "target_encoding_confidence_bits": 2,
        "local_entries": 512,
        "local_assoc": 8,
        "backing_size": 40960,
    }
    for key, value in expected.items():
        if pdip.get(key) != value:
            raise ValueError(
                f"{arm}: config {key}={pdip.get(key)!r}, expected {value!r}"
            )
    geometry = {
        "size": l2.get("size"),
        "assoc": l2.get("assoc"),
        "block_size": l2.get("tags", {}).get("block_size"),
    }
    if geometry != {"size": 1048576, "assoc": 16, "block_size": 64}:
        raise ValueError(f"{arm}: unexpected L2 geometry {geometry}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    audit = acceptance_audit(root, manifest)
    records = {}
    for run in manifest["runs"]:
        output = Path(run["run_output"])
        log = output / "gem5.log"
        stats = output / "stats.txt"
        exit_path = output / "exit.json"
        config = output / "config.json"
        if not log.is_file():
            raise ValueError(f"incomplete run: {output}")
        log_text = log.read_text(errors="replace")
        if log_text.count("end of SimPoint interval") != 1:
            raise ValueError(f"completion marker is missing or duplicated: {output}")
        if not exit_path.is_file():
            raise ValueError(f"missing exit record: {output}")
        exit_record = json.loads(exit_path.read_text())
        if exit_record.get("exit_code") != 0 or not exit_record.get("complete") or exit_record.get("timed_out"):
            raise ValueError(f"run did not pass exit gate: {output}")
        if not stats.is_file() or not stats.stat().st_size or not config.is_file():
            raise ValueError(f"missing stats: {output}")
        validate_config(config, run["arm"])
        records[(run["workload"], str(run["sid"]), run["arm"])] = parse_last_stats(stats)

    rows = []
    totals = {arm: {"inst_misses": 0.0, "data_misses": 0.0} for arm in ARMS}
    for point in manifest["workloads"]:
        workload, sid = point["workload"], str(point["sid"])
        off = records[(workload, sid, ARMS[0])]
        on = records[(workload, sid, ARMS[1])]
        for arm, values, expected in (
            (ARMS[0], off, 0), (ARMS[1], on, 40960)
        ):
            if values["reserved_bytes"] != expected:
                raise ValueError(f"{workload}/{sid}/{arm}: reservedBytes mismatch")
            if values["metadata_reads"] or values["metadata_writes"]:
                raise ValueError(f"{workload}/{sid}/{arm}: metadata traffic in monitor-only arm")
            if values["accepted"]:
                raise ValueError(f"{workload}/{sid}/{arm}: PDIP issued requests in monitor-only arm")
            totals[arm]["inst_misses"] += values["inst_misses"]
            totals[arm]["data_misses"] += values["data_misses"]
        rows.append({
            "workload": workload,
            "sid": sid,
            "l2_inst_misses_off": int(off["inst_misses"]),
            "l2_inst_misses_reserved": int(on["inst_misses"]),
            "l2_inst_misses_delta": int(on["inst_misses"] - off["inst_misses"]),
            "l2_inst_misses_change_pct": percent_delta(off["inst_misses"], on["inst_misses"]),
            "l2_data_misses_off": int(off["data_misses"]),
            "l2_data_misses_reserved": int(on["data_misses"]),
            "l2_data_misses_delta": int(on["data_misses"] - off["data_misses"]),
            "l2_data_misses_change_pct": percent_delta(off["data_misses"], on["data_misses"]),
            "reserved_bytes_off": int(off["reserved_bytes"]),
            "reserved_bytes_on": int(on["reserved_bytes"]),
            "metadata_reads_off": int(off["metadata_reads"]),
            "metadata_reads_on": int(on["metadata_reads"]),
            "metadata_writes_off": int(off["metadata_writes"]),
            "metadata_writes_on": int(on["metadata_writes"]),
            "pdip_accepted_off": int(off["accepted"]),
            "pdip_accepted_on": int(on["accepted"]),
        })

    total_row = {"workload": "SUM", "sid": ""}
    for metric in ("inst_misses", "data_misses"):
        base = totals[ARMS[0]][metric]
        treatment = totals[ARMS[1]][metric]
        prefix = "l2_" + metric
        total_row[prefix + "_off"] = int(base)
        total_row[prefix + "_reserved"] = int(treatment)
        total_row[prefix + "_delta"] = int(treatment - base)
        total_row[prefix + "_change_pct"] = percent_delta(base, treatment)
    rows.append(total_row)

    analysis = root / "analysis"
    analysis.mkdir(parents=True, exist_ok=True)
    csv_path = analysis / "l2-capacity.csv"
    columns = list(rows[0])
    with csv_path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)

    names = [row["workload"] for row in rows[:-1]]
    positions = np.arange(len(names))
    width = 0.38
    figure, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    for axis, metric, label in (
        (axes[0], "inst_misses", "Core 1 instruction demand misses"),
        (axes[1], "data_misses", "Core 1 data demand misses"),
    ):
        axis.bar(positions - width / 2,
                 [row[f"l2_{metric}_off"] for row in rows[:-1]],
                 width, label="No reservation", color="#3478a8")
        axis.bar(positions + width / 2,
                 [row[f"l2_{metric}_reserved"] for row in rows[:-1]],
                 width, label="40 KiB reserved", color="#d17a38")
        axis.set_ylabel("Misses")
        axis.set_title(label)
        axis.grid(axis="y", alpha=0.25)
        axis.legend(frameon=False)
    axes[-1].set_xticks(positions, names, rotation=35, ha="right")
    figure.tight_layout()
    figure.savefig(analysis / "l2-capacity.png", dpi=160)
    figure.savefig(analysis / "l2-capacity.pdf")
    plt.close(figure)

    validation = {
        "passed": True,
        "completed": len(manifest["runs"]),
        "total": 2 * len(manifest["workloads"]),
        "reservation_bytes": {"reserve-off": 0, "reserve-40kib": 40960},
        "metadata_reads_and_writes": 0,
        "pdip_accepted": 0,
        "acceptance_audit": audit,
        "sums": totals,
        "interpretation_limit": "This isolates reservation capacity under monitor-only PDIP; it does not measure virtual lookup latency or explain the entire full-virtualization result.",
    }
    (analysis / "validation.json").write_text(
        json.dumps(validation, indent=2) + "\n"
    )
    print(json.dumps(validation, indent=2))


def acceptance_audit(root, manifest):
    """Verify frozen inputs, paired configurations, ROI and live processes."""
    def digest(path):
        with path.open("rb") as stream:
            h = hashlib.sha256()
            for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    readiness = json.loads((root / "validation/launch-readiness.json").read_text())
    binary_sha = digest(root / "binary/gem5.fast")
    if binary_sha != readiness["binary_sha256"]:
        raise ValueError("Frozen binary hash mismatch")
    hashes = json.loads((root / "validation/input-sha256.json").read_text())
    changed = [p for p, h in hashes.items()
               if p != "EXPERIMENT.md" and digest(root / p) != h]
    if changed:
        raise ValueError(f"Frozen input changed: {changed}")
    external = json.loads((root / "validation/external-inputs.json").read_text())
    for entry in external:
        st = Path(entry["path"]).stat()
        identity = [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]
        if identity != entry["identity"]:
            raise ValueError(f"External input identity changed: {entry['path']}")

    configs = {}
    roi = []
    for run in manifest["runs"]:
        output = Path(run["run_output"])
        configs[(run["workload"], run["arm"])] = json.loads(
            (output / "config.json").read_text())
        block = (output / "stats.txt").read_text().split(
            "---------- Begin Simulation Statistics ----------")[-1]
        stats = {line.split()[0]: line.split()[1] for line in block.splitlines()
                 if len(line.split()) > 1 and not line.lstrip().startswith("#")}
        pf = "board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1"
        if float(stats[pf + ".trainingEvents"]) != 0:
            raise ValueError("Monitor trained")
        inst = int(stats["board.processor.cores1.core.commitStats0.numInsts"])
        if not 10000000 <= inst <= 10000007:
            raise ValueError(f"Unexpected ROI instruction count: {inst}")
        roi.append(dict(workload=run["workload"], arm=run["arm"],
                        committed_instructions=inst, training_events=0))

    def differences(a, b, prefix=""):
        if isinstance(a, dict) and isinstance(b, dict):
            return [item for k in a.keys() | b.keys()
                    for item in differences(a.get(k), b.get(k), prefix + "." + k)]
        if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            return [item for i, (x, y) in enumerate(zip(a, b))
                    for item in differences(x, y, prefix + f"[{i}]")]
        return [] if a == b else [dict(field=prefix, off=a, reserved=b)]

    paired = []
    for point in manifest["workloads"]:
        a = configs[(point["workload"], ARMS[0])]
        b = configs[(point["workload"], ARMS[1])]
        cpu_diffs = differences(a["board"]["processor"], b["board"]["processor"])
        for diff in cpu_diffs:
            if not re.fullmatch(r"\.cores\[\d+\]\.core\.interrupts\[0\]\.(pio|int_responder)\.peer",
                                diff["field"]):
                raise ValueError(f"Unexpected CPU difference: {diff}")
        for core in range(3):
            pf = f"board.cache_hierarchy.l1icaches{core}.prefetcher.prefetchers1"
            pdiff = differences(find_config_object(a, pf), find_config_object(b, pf))
            if pdiff != [dict(field=".source_virtualization", off=False, reserved=True)]:
                raise ValueError(f"Unexpected PDIP differences: {pdiff}")
            for path in [f"board.cache_hierarchy.l2caches{core}",
                         f"board.cache_hierarchy.l1icaches{core}.prefetcher.prefetchers0"]:
                if find_config_object(a, path) != find_config_object(b, path):
                    raise ValueError(f"Unexpected L2/FDIP configuration difference: {path}")
        paired.append(dict(workload=point["workload"],
                           cpu_port_number_differences=cpu_diffs,
                           pdip_only_source_virtualization_differs=True,
                           l2_and_fdip_configs_identical=True))

    residual = []
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            argv = [s.decode(errors="replace") for s in path.read_bytes().split(b"\0") if s]
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        if argv and str(root) in " ".join(argv) and (
                Path(argv[0]).name.startswith("gem5.") or
                any(Path(s).name == "run_pdip_capacity_matrix.py" for s in argv[1:])):
            residual.append(dict(pid=int(path.parent.name), argv=argv))
    if residual:
        raise ValueError(f"Residual experiment processes: {residual}")
    return dict(binary_sha256=binary_sha, frozen_inputs_match=True,
                experiment_document_excluded_from_hash_check="Mutable completion record",
                external_input_identities_match=True,
                external_content_hash_limit="External disk/checkpoint contents not rehashed",
                roi=roi, paired_configs=paired, residual_processes=residual)


if __name__ == "__main__":
    main()
