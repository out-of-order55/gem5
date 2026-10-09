#!/usr/bin/env python3
"""Plot completed CRFT IPC ratios against historical FDIP/PDIP measurements."""

import argparse
import csv
import hashlib
import importlib.util
import json
import math
from datetime import datetime
from pathlib import Path


LABELS = (
    "Verilator", "Kafka", "TPCC2", "Tomcat", "YCSB", "Twitter", "Voter",
    "Smallbank", "TATP", "Sibench", "Noop",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crft-root", type=Path, required=True)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--baseline-registry", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True,
                        help="New output directory; existing output is never overwritten")
    args = parser.parse_args()
    crft_root, baseline_root = args.crft_root.resolve(), args.baseline_root.resolve()
    repo = Path(__file__).resolve().parents[4]
    crft = load_module("crft_frozen_analysis", crft_root / "runtime/analyze_crft_11workloads.py")
    baseline = load_module("baseline_analysis", repo / "util/prefetch_reproduction/plots/01_baseline/analyze_fdip_pdip_unified_formal.py")
    manifest = json.loads((crft_root / "frozen-manifest.json").read_text())
    registry = json.loads(args.baseline_registry.read_text())
    require(Path(registry["experiment_root"]).resolve() == baseline_root,
            "Baseline registry belongs to another experiment")
    for root, expected in ((crft_root, manifest["binary_sha256"]),
                           (baseline_root, registry["binary_sha256"])):
        require(sha256(root / "binary/gem5.fast") == expected, "Binary checksum mismatch")
        status = json.loads((root / "run-status.json").read_text())
        require(status["state"] == "complete" and status["exit_code"] == 0
                and status["progress"]["complete"] == status["progress"]["expected"]
                and status["progress"]["failed"] == 0, "Experiment is incomplete")
    for relative, expected in manifest["files"].items():
        require(sha256(crft_root / relative) == expected, f"Frozen file changed: {relative}")
    old_inputs = {item["path"]: item for item in registry["inputs"]}
    require(old_inputs.keys() == manifest["external_inputs"].keys(), "Input sets differ")
    for path, item in manifest["external_inputs"].items():
        require(item["sha256"] == old_inputs[path]["sha256"], f"Input fingerprints differ: {path}")
        metadata = Path(path).stat()
        require(metadata.st_size == item["size"] and metadata.st_mtime_ns == item["mtime_ns"],
                f"Live input size or mtime changed: {path}")

    rows, source_hashes = [], {}
    for workload in crft.WORKLOADS:
        measured = crft.check_run(crft_root, workload, history=True)
        sid = measured["simpoint"]
        row = {"workload": workload, "simpoint": sid, "crft_ipc": measured["ipc"]}
        for arm in ("fdip", "pdip"):
            run = baseline_root / "formal" / workload / arm / f"simpoint-{sid}"
            baseline.check_run(run, arm)
            baseline.metrics(run, arm)
            registered = next(item for item in registry["runs"]
                              if item["path"] == str(run.relative_to(baseline_root)))
            for filename, expected in registered["files_sha256"].items():
                require(sha256(run / filename) == expected, f"Baseline artifact changed: {run / filename}")
            values = crft.stats_from(run / "stats.txt")
            board = json.loads((run / "config.json").read_text())["board"]
            core_path = board["processor"]["cores"][1]["core"]["path"]
            instructions = values[core_path + ".thread_0.numInsts"]
            cycles = values[core_path + ".numCycles"]
            require(100_000_000 <= instructions <= 100_000_012 and cycles > 0,
                    f"Unexpected measurement scope: {run}")
            command = (run / "command.sh").read_text()
            require("--warmup-insts 10000000" in command
                    and "--measurement-insts 100000000" in command, f"Scope differs: {run}")
            row[arm + "_ipc"] = instructions / cycles
            ratio = measured["ipc"] / row[arm + "_ipc"]
            row["crft_vs_" + arm + "_ratio"] = ratio
            row["crft_vs_" + arm + "_pct"] = (ratio - 1) * 100
            source_hashes[str(run / "stats.txt")] = sha256(run / "stats.txt")
        run = crft_root / "formal" / workload / "crft" / f"simpoint-{sid}"
        source_hashes[str(run / "stats.txt")] = sha256(run / "stats.txt")
        rows.append(row)
    require(len(rows) == 11, "All 11 workloads are required")
    summary = {"workload": "GeoMean", "simpoint": ""}
    for arm in ("fdip", "pdip"):
        ratio = math.exp(sum(math.log(row["crft_vs_" + arm + "_ratio"])
                             for row in rows) / len(rows))
        summary["crft_vs_" + arm + "_ratio"] = ratio
        summary["crft_vs_" + arm + "_pct"] = (ratio - 1) * 100
    plotted = rows + [summary]
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / "crft-speedup-reference.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(plotted)
    evidence = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "comparison": "Historical reference using different binaries; not an isolated CRFT performance result",
        "formula": "IPC(FDIP+CRFT) / IPC(baseline); chart shows (ratio - 1) * 100",
        "geomean": "Unweighted geometric mean of the 11 IPC ratios; historical reference only",
        "crft_root": str(crft_root), "baseline_root": str(baseline_root),
        "crft_binary_sha256": manifest["binary_sha256"],
        "baseline_binary_sha256": registry["binary_sha256"],
        "completed_crft": "11/11", "completed_baseline": "22/22",
        "source_stats_sha256": source_hashes,
        "summary": summary,
    }
    (args.out / "provenance.json").write_text(json.dumps(evidence, indent=2) + "\n")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MultipleLocator, FuncFormatter

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "pdf.fonttype": 42})
    fig, ax = plt.subplots(figsize=(15.5, 6.3))
    fig.subplots_adjust(left=.075, right=.985, bottom=.24, top=.76)
    positions = list(range(11)) + [11.7]
    ax.axvspan(11.15, 12.25, color="#f1f3f5", zorder=0)
    for arm, offset, color, label in (("fdip", -.19, "#2878b5", "CRFT vs FDIP"),
                                      ("pdip", .19, "#dd8452", "CRFT vs FDIP+PDIP (T0)")):
        gains = [row["crft_vs_" + arm + "_pct"] for row in plotted]
        bars = ax.bar([x + offset for x in positions], gains, width=.34,
                      color=color, label=label, zorder=3)
        for bar, gain in zip(bars, gains):
            ax.annotate(f"{gain:+.2f}",
                        (bar.get_x() + bar.get_width() / 2, gain),
                        xytext=(0, 5 if gain >= 0 else -5), textcoords="offset points",
                        ha="center", va="bottom" if gain >= 0 else "top", fontsize=9,
                        color="#30343b", fontweight="medium")
    ax.axhline(0, color="#30343b", linewidth=1.1, zorder=2)
    ax.set_ylim(-2.85, 4.15)
    ax.set_xlim(-.65, 12.25)
    ax.set_xticks(positions, list(LABELS) + ["GeoMean"])
    ax.tick_params(axis="x", length=0, pad=10)
    ax.tick_params(axis="y", length=0)
    ax.yaxis.set_major_locator(MultipleLocator(1))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:+.0f}%" if value else "0%"))
    ax.set_ylabel("IPC speedup (%)", labelpad=12)
    ax.grid(axis="y", color="#e4e7eb", linewidth=.8, zorder=0)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.035), ncol=2, frameon=False)
    fig.text(.075, .94, "CRFT IPC speedup", fontsize=22, weight="bold", color="#20252b")
    fig.text(.075, .885, "11 workloads  |  core1  |  10M warmup + 100M measurement  |  higher is better",
             fontsize=11, color="#59616c")
    fig.text(.075, .125, "CRFT = FDIP+CRFT. Speedup = [IPC(CRFT) / IPC(baseline) - 1] × 100%.",
             fontsize=10, color="#59616c")
    fig.text(.075, .082, "Historical reference: CRFT and FDIP/PDIP use different binaries; these ratios do not isolate the CRFT effect.",
             fontsize=10, color="#8c4c2c")
    fig.text(.075, .038, f"Binary SHA256: CRFT {manifest['binary_sha256'][:12]}…   FDIP/PDIP {registry['binary_sha256'][:12]}…",
             fontsize=9, color="#6d747d")
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / f"crft-speedup-reference.{suffix}", dpi=180, facecolor="white")
    plt.close(fig)
    print(json.dumps({"output": str(args.out.resolve()), "summary": summary}, indent=2))


if __name__ == "__main__":
    main()
