#!/usr/bin/env python3
"""Archive the user-selected completed FDIP/PDIP pair without changing its source."""
import argparse
import csv
import json
import math
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "03_diagnostics"))
from compare_pdip_five_arms import CORE, accepted, sha, stats
import matplotlib.pyplot as plt


def write_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def verify(out):
    record = json.loads((out / "archive-validation.json").read_text())
    for name, digest in record["sha256"].items():
        assert sha(out / name) == digest, name
    assert record["completed"] == record["expected"] == 22
    for arm in ("fdip", "pdip"):
        rows = list(csv.DictReader((out / ("baseline-" + arm + ".csv")).open()))
        assert len(rows) == 11
        for row in rows:
            run = out / "formal" / row["workload"] / arm / ("simpoint-" + row["sid"])
            s = stats(run / "stats.txt")
            ipc = int(s[CORE + ".commitStats0.numInsts"]) / int(s[CORE + ".numCycles"])
            assert ipc == float(row["ipc"])
    print("PASS: 22/22 archived runs, all artifact hashes, final IPCs and baseline CSVs")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path)
    p.add_argument("--pdip-csv", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--verify-only", action="store_true")
    a = p.parse_args()
    if a.verify_only:
        verify(a.out)
        return
    assert a.source and a.pdip_csv and not a.out.exists(), "Require a fresh archive directory"
    binary_hash = accepted(a.source, False)
    # Completed archives must have no runner or simulator still using the source.
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            cmd = path.read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if str(a.source.resolve()) in cmd and any(t in cmd for t in ("gem5.fast", "run_experiment.py run", "--action formal")):
            raise RuntimeError("Source still in use: " + str(path))
    reference = list(csv.DictReader(a.pdip_csv.open()))
    source_rows = list(csv.DictReader((a.source / "analysis/per-workload.csv").open()))
    scope = {(r["workload"], r["sid"]) for r in reference}
    assert len(scope) == 11
    rows = [r for r in source_rows if r["arm"] in ("fdip", "pdip")]
    assert len(rows) == 22 and {(r["workload"], r["sid"]) for r in rows} == scope
    for row in rows:
        run = a.source / "formal/results" / row["workload"] / row["arm"] / ("simpoint-" + row["sid"])
        log = (run / "gem5.log").read_text()
        assert log.count("end of SimPoint interval") == 1
        cfg = json.loads((run / "config.json").read_text())
        children = cfg["board"]["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"]
        assert children[0]["type"] == "FetchDirectedPrefetcher"
        if row["arm"] == "fdip":
            assert len(children) == 1
        else:
            assert len(children) == 2
            pdip = children[1]
            for key, value in dict(table_sets=512, table_assoc=8, tag_bits=10, training_probability=25,
                    event_trigger_training=True, ignore_returns=True, virtual_targets=True,
                    buffered_trigger_training=False, source_relative_target_encoding=False,
                    target_encoding_usefulness_feedback=False, pdip_key_mode="unified-trigger").items():
                assert pdip[key] == value, key
        assert all(not x.get("repeat_trigger_filter", False) for x in children)
    a.out.mkdir(parents=True)
    for row in rows:
        rel = Path(row["workload"]) / row["arm"] / ("simpoint-" + row["sid"])
        shutil.copytree(a.source / "formal/results" / rel, a.out / "formal" / rel)
    for name in ("binary", "configuration", "runtime"):
        shutil.copytree(a.source / name, a.out / name)
    evidence = a.out / "source-evidence"
    evidence.mkdir()
    for name in ("EXPERIMENT.md", "provenance.json", "source.patch", "binary.sha256", "launch.sh"):
        shutil.copy2(a.source / name, evidence / name)
    for name in ("run-status.json", "launch-command.sh"):
        shutil.copy2(a.source / "formal" / name, evidence / name)
    shutil.copy2(a.source / "analysis/validation.json", evidence / "validation.json")
    (a.out / "analysis").mkdir()
    write_csv(a.out / "analysis/per-workload.csv", rows)
    for arm in ("fdip", "pdip"):
        values = []
        for r in reference:
            matches = [x for x in rows if x["workload"] == r["workload"] and x["sid"] == r["sid"] and x["arm"] == arm]
            assert len(matches) == 1
            values.append({k: matches[0][k] for k in ("workload", "sid", "ipc")})
        write_csv(a.out / ("baseline-" + arm + ".csv"), values)
    # Preserve the exact user-selected CSV bytes, including float spelling and line endings.
    shutil.copy2(a.pdip_csv, a.out / "baseline-pdip.csv")
    write_csv(a.out / "quick-points.csv", [{k: r[k] for k in ("workload", "sid")} for r in reference])
    ratios = []
    for r in reference:
        group = {x["arm"]: float(x["ipc"]) for x in rows if x["workload"] == r["workload"]}
        ratios.append(dict(workload=r["workload"], pdip_over_fdip=group["pdip"] / group["fdip"]))
    ratios.append(dict(workload="GeoMean", pdip_over_fdip=math.exp(sum(math.log(x["pdip_over_fdip"]) for x in ratios) / 11)))
    write_csv(a.out / "analysis/ipc-ratios.csv", ratios)
    fig, ax = plt.subplots(figsize=(12, 4.5), layout="constrained")
    labels = [r["workload"].removeprefix("benchbase-").replace(".no_security_features", "").replace(".dacapo-new", "").replace(".final", "") for r in ratios]
    ax.bar(labels, [100 * (r["pdip_over_fdip"] - 1) for r in ratios])
    ax.axhline(0, color="black", linewidth=.7)
    ax.tick_params(axis="x", rotation=35)
    ax.set_ylabel("PDIP IPC change vs FDIP (%)")
    ax.set_title("Default FDIP / PDIP references: 10M warmup + 100M ROI")
    for ext in ("png", "pdf"):
        fig.savefig(a.out / "analysis" / ("comparison." + ext), dpi=160)
    plt.close(fig)
    record = dict(passed=True, completed=22, expected=22, archived_at=datetime.now(timezone.utc).isoformat(),
        source=str(a.source.resolve()), binary_sha256=binary_hash, residual_processes=0,
        warmup=10_000_000, measurement=100_000_000, measurement_core=1,
        input_verification="Original frozen input fingerprints retained in source-evidence/provenance.json; external inputs not rehashed during archival.",
        sha256={str(p.relative_to(a.out)): sha(p) for p in sorted(a.out.rglob("*")) if p.is_file()})
    (a.out / "archive-validation.json").write_text(json.dumps(record, indent=2) + "\n")
    verify(a.out)


if __name__ == "__main__":
    main()
