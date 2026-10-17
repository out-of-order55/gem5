#!/usr/bin/env python3
"""Compare completed FDIP/PDIP references with the three 10M+100M feature arms."""
import argparse
import csv
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ARMS = ("FDIP", "PDIP", "PDIP+BUF", "PDIP+ENCODE", "PDIP+BUF+ENCODE")
CORE = "board.processor.cores1.core"
PF = "board.cache_hierarchy.l1icaches1.prefetcher"


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def accepted(root, feature):
    v = json.loads((root / "analysis/validation.json").read_text())
    assert v["passed" if feature else "ready"] and v["completed"] == 33
    s = json.loads((root / "formal/run-status.json").read_text())
    assert s["state"] == "complete" and s["exit_code"] == 0
    assert s["progress"]["complete"] == 33 and s["progress"]["failed"] == 0
    assert sha(root / "binary/gem5.fast") == v["binary_sha256"]
    for name, digest in v["evidence_sha256" if feature else "raw_artifacts"].items():
        assert sha(root / name) == digest, name
    return v["binary_sha256"]


def stats(path):
    blocks, current = [], None
    for line in path.read_text().splitlines():
        if "Begin Simulation Statistics" in line:
            current = {}
        elif "End Simulation Statistics" in line:
            assert current is not None
            blocks.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) > 1:
                current[fields[0]] = fields[1]
    assert len(blocks) == 2
    assert 10_000_000 <= int(blocks[0][CORE + ".commitStats0.numInsts"]) < 10_000_100
    return blocks[-1]


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline-root", type=Path, required=True)
    p.add_argument("--pdip-csv", type=Path, required=True)
    p.add_argument("--feature-root", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    hashes = {"baseline": accepted(a.baseline_root, False), "features": accepted(a.feature_root, True)}
    scope = list(csv.DictReader(a.pdip_csv.open()))
    assert len(scope) == 11 and len({(x["workload"], x["sid"]) for x in scope}) == 11
    baseline = list(csv.DictReader((a.baseline_root / "analysis/per-workload.csv").open()))
    features = list(csv.DictReader((a.feature_root / "analysis/per-arm.csv").open()))
    rows, wide, inputs = [], [], {}
    for point in scope:
        w, sid = point["workload"], point["sid"]
        group = {}
        for arm, source_arm, feature in zip(ARMS, ("fdip", "pdip", "buf", "encode", "buf-encode"), (False, False, True, True, True)):
            source = features if feature else baseline
            matches = [x for x in source if x["workload"] == w and x["simpoint" if feature else "sid"] == sid and x["arm"] == source_arm]
            assert len(matches) == 1
            root = a.feature_root if feature else a.baseline_root
            run = root / ("formal" if feature else "formal/results") / w / source_arm / ("simpoint-" + sid)
            log = (run / "gem5.log").read_text()
            assert log.count("end of SimPoint interval") == log.count("end of warmup, starting to simulate SimPoint") == 1
            argv = json.loads((run / "command.json").read_text())
            keys = ("--kernel", "--disk", "--checkpoint-dir", "--simpoint-dir", "--warmup-insts", "--measurement-insts")
            inp = {k: argv[argv.index(k) + 1] for k in keys}
            assert inp["--warmup-insts"] == "10000000" and inp["--measurement-insts"] == "100000000"
            if w in inputs:
                assert inp == inputs[w], (w, arm)
            inputs[w] = inp
            s = stats(run / "stats.txt")
            inst, cycles = (int(s[CORE + k]) for k in (".commitStats0.numInsts", ".numCycles"))
            assert 100_000_000 <= inst < 100_000_100 and cycles > 0
            ipc = inst / cycles
            assert math.isclose(ipc, float(matches[0]["ipc"]), rel_tol=1e-14)
            if arm == "PDIP":
                assert ipc == float(point["ipc"])
            row = dict(workload=w, sid=sid, arm=arm, instructions=inst, cycles=cycles, ipc=ipc)
            for metric in ("accepted", "timelyUseful", "lateUseful", "timelyEpisodes", "demandEpisodes"):
                row["combined_" + metric] = int(s[PF + ".prefetchMetricsV2." + metric])
            row["combined_accuracy_pct"] = 100 * (row["combined_timelyUseful"] + row["combined_lateUseful"]) / row["combined_accepted"]
            row["combined_timely_coverage_pct"] = 100 * row["combined_timelyEpisodes"] / row["combined_demandEpisodes"]
            group[arm] = row
        for row in group.values():
            row["speedup_vs_fdip"] = row["ipc"] / group["FDIP"]["ipc"]
            row["speedup_vs_pdip"] = row["ipc"] / group["PDIP"]["ipc"]
            rows.append(row)
        wide.append(dict(workload=w, sid=sid, **{arm: group[arm]["ipc"] for arm in ARMS}))
    # Exclude all processes belonging to either completed experiment.
    residual = []
    for proc in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            cmd = proc.read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except (OSError, ProcessLookupError):
            continue
        if "gem5.fast" in cmd or "run_experiment.py run" in cmd or "run_repeat_trigger_matrix.py run" in cmd:
            if any(str(root.resolve()) in cmd for root in (a.baseline_root, a.feature_root)):
                residual.append(str(proc))
    assert not residual, residual
    a.out.mkdir(parents=True, exist_ok=True)
    write_csv(a.out / "per-workload.csv", rows)
    write_csv(a.out / "ipc.csv", wide)
    normalized = []
    for point in scope:
        group = {r["arm"]: r for r in rows if r["workload"] == point["workload"]}
        normalized.append(dict(workload=point["workload"], **{arm: 100 * (group[arm]["speedup_vs_fdip"] - 1) for arm in ARMS}))
    summary = []
    for arm in ARMS:
        group = [r for r in rows if r["arm"] == arm]
        summary.append(dict(arm=arm, **{key: 100 * (math.exp(sum(math.log(r[key]) for r in group) / 11) - 1) for key in ("speedup_vs_fdip", "speedup_vs_pdip")}))
    normalized.append(dict(workload="GeoMean", **{r["arm"]: r["speedup_vs_fdip"] for r in summary}))
    write_csv(a.out / "speedup-vs-fdip-pct.csv", normalized)
    write_csv(a.out / "summary.csv", summary)
    fig, ax = plt.subplots(figsize=(16, 5.5), layout="constrained")
    x = np.arange(12)
    for i, arm in enumerate(ARMS[1:]):
        ax.bar(x + (i - 1.5) * .19, [r[arm] for r in normalized], width=.19, label=arm)
    ax.axhline(0, color="black", linewidth=.7)
    labels = [r["workload"].removeprefix("benchbase-").replace(".no_security_features", "").replace(".dacapo-new", "").replace(".final", "") for r in normalized]
    ax.set_xticks(x, labels, rotation=25, ha="right")
    ax.set_ylabel("IPC change vs FDIP (%)")
    ax.set_title("10M warmup + 100M ROI; cross-version descriptive comparison")
    ax.legend(ncols=4)
    ax.grid(axis="y", alpha=.2)
    for ext in ("png", "pdf"):
        fig.savefig(a.out / ("comparison." + ext), dpi=170)
    plt.close(fig)
    report = ["| workload | " + " | ".join(ARMS) + " |", "|---|" + "---:|" * 5]
    report += ["| " + r["workload"] + " | " + " | ".join(f"{r[k]:.6f}" for k in ARMS) + " |" for r in wide]
    report += ["", "IPC change vs FDIP (%):", "", "| workload | " + " | ".join(ARMS) + " |", "|---|" + "---:|" * 5]
    report += ["| " + r["workload"] + " | " + " | ".join(f"{r[k]:+.3f}" for k in ARMS) + " |" for r in normalized]
    (a.out / "tables.md").write_text("\n".join(report) + "\n")
    validation = dict(passed=True, compared=55, checked_at=datetime.now(timezone.utc).isoformat(), binary_sha256=hashes,
        pdip_csv_sha256=sha(a.pdip_csv), residual_processes=residual, inputs=inputs,
        source_roots=[str(a.baseline_root.resolve()), str(a.feature_root.resolve())],
        limits="Different binaries and Return/repeat-filter policies; input paths match, not a new input-content freeze; one SimPoint per workload, unweighted geometric mean of IPC ratios.")
    (a.out / "validation.json").write_text(json.dumps(validation, indent=2) + "\n")
    print("\n".join(report))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
