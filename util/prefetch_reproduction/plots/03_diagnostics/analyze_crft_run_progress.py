#!/usr/bin/env python3
"""Audit CRFT completion and warmup snapshots without publishing performance."""

import argparse
import csv
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path


def stats_blocks(path):
    blocks = []
    current = None
    if not path.exists():
        return blocks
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
                    value = float(fields[1])
                except ValueError:
                    continue
                if math.isfinite(value):
                    current[fields[0]] = value
    return blocks


def write_csv(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def binary_hash(root):
    digest = hashlib.sha256()
    with (root / "binary/gem5.fast").open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--historical-root", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    status = json.loads((root / "run-status.json").read_text())
    launcher = (root / "launcher.log").read_text(errors="replace")
    with (root / "inputs/quick-points.csv").open(newline="") as handle:
        scope = list(csv.DictReader(handle))
    rows, closures, history = [], {}, []
    for point in scope:
        workload, sid = point["workload"], int(point["sid"])
        run = root / "formal" / workload / "crft" / f"simpoint-{sid}"
        log = (run / "gem5.log").read_text(errors="replace")
        blocks = stats_blocks(run / "stats.txt")
        warmup = log.count("end of warmup, starting to simulate SimPoint")
        completed = log.count("end of SimPoint interval")
        timeout = f"[{workload}/crft] TIMEOUT;" in launcher
        config = json.loads((run / "config.json").read_text())["board"]
        core = config["processor"]["cores"][1]["core"]
        cache = config["cache_hierarchy"]["l1icaches"][1]
        children = cache["prefetcher"]["prefetchers"]
        types = [child["type"] for child in children]
        if types != ["FetchDirectedPrefetcher", "CallRegionPrefetcher"]:
            raise ValueError(f"{workload}: unexpected prefetchers {types}")
        crft = children[1]
        expected = {"crft_enable": True, "crft_sets": 512, "crft_assoc": 8,
                    "request_budget": 4, "pfq_size": 40, "tq_size": 40}
        if any(crft.get(k) != v for k, v in expected.items()):
            raise ValueError(f"{workload}: unexpected CRFT configuration")
        if crft["cpu"] != core["path"]:
            raise ValueError(f"{workload}: CRFT CPU mismatch")
        predictor = core["branchPred"]
        if predictor["btb"]["numEntries"] != 8192 or any(
            predictor[name] for name in ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim")
        ):
            raise ValueError(f"{workload}: unexpected BTB configuration")
        row = {
            "workload": workload, "sid": sid, "timeout": timeout,
            "warmup_markers": warmup, "completion_markers": completed,
            "complete_stats_blocks": len(blocks),
            "state": "complete" if completed else (
                "timeout_after_warmup" if timeout and warmup else (
                    "timeout_before_warmup" if timeout else "incomplete")),
            "warmup_host_seconds": None, "warmup_core_instructions": None,
            "warmup_host_tick_rate": None,
            "snapshot_role": "none",
            "time_file_exists": (run / "time.txt").exists(),
            "exit_status_exists": (run / "exit-status.json").exists(),
            "config_checked": True,
        }
        # The first block is dumped before reset at the end of warmup.
        if warmup and blocks:
            snapshot = blocks[0]
            cp = core["path"] + "."
            pp = crft["path"] + "."
            row.update({"snapshot_role": "warmup_only",
                        "warmup_host_seconds": snapshot["hostSeconds"],
                        "warmup_core_instructions": snapshot[cp + "thread_0.numInsts"],
                        "warmup_host_tick_rate": snapshot["hostTickRate"]})
            for name in ("lookups", "hits", "misses", "trainAccepted",
                         "callTrainAccepted", "condTrainAccepted",
                         "translationRequests", "translationSuccess",
                         "translationFailures", "dataPrefetches", "targetPrefetches",
                         "unusefulFeedback", "confidencePenalties", "staleFeedback",
                         "pfIssued", "pfUseful", "icacheMissesObserved", "btbUpdates"):
                row["warmup_crft_" + name] = snapshot[pp + name]
            s = lambda name: snapshot[pp + name]
            checks = {
                "lookups": s("lookups") == s("hits") + s("misses"),
                "training": s("trainAccepted") == s("callTrainAccepted") + s("condTrainAccepted"),
                "requests": s("translationRequests") == s("dataPrefetches") + s("targetPrefetches"),
                "translations": s("translationRequests") == s("translationSuccess") + s("translationFailures"),
                "feedback": s("unusefulFeedback") == s("confidencePenalties") + s("staleFeedback"),
                "misses": s("icacheMissesObserved") == snapshot[cache["path"] + ".demandMisses::processor.cores1.core.inst"],
                "accepted": s("pfIssued") == snapshot[cache["path"] + ".HardPFReq.mshrMisses::" + crft["path"].removeprefix("board.")],
                "btb_disabled": s("btbUpdates") == 0,
            }
            closures[workload] = checks
        rows.append(row)
        if args.historical_root:
            for arm in ("fdip", "pdip"):
                historical_run = args.historical_root / "formal" / workload / arm / f"simpoint-{sid}"
                historical_blocks = stats_blocks(historical_run / "stats.txt")
                historical_log = (historical_run / "gem5.log").read_text(errors="replace")
                if len(historical_blocks) < 2 or "end of SimPoint interval" not in historical_log:
                    raise ValueError(f"{historical_run}: incomplete historical evidence")
                first = historical_blocks[0]
                history.append({"workload": workload, "sid": sid, "arm": arm,
                                "scope": "historical_warmup_diagnostic_only_different_binary",
                                "warmup_host_seconds": first["hostSeconds"],
                                "warmup_core_instructions": first[core["path"] + ".thread_0.numInsts"],
                                "warmup_host_tick_rate": first["hostTickRate"]})
    write_csv(args.out / "workload-status.csv", rows)
    if history:
        write_csv(args.out / "historical-warmup.csv", history)
    audit = {"audited_at": datetime.now(timezone.utc).isoformat(),
             "source_root": str(root), "wrapper_state": status["state"],
             "binary_sha256": binary_hash(root),
             "historical_binary_sha256": binary_hash(args.historical_root) if args.historical_root else None,
             "started_at": status["started_at"], "ended_at": status.get("ended_at"),
             "runner_exit_code": status.get("exit_code"), "expected": len(rows),
             "completed": sum(row["completion_markers"] == 1 for row in rows),
             "timed_out": sum(row["timeout"] for row in rows),
             "warmup_finished": sum(row["warmup_markers"] == 1 for row in rows),
             "warmup_closures": closures,
             "limits": ["Warmup snapshots are not final progress or performance results.",
                        "Historical host timing uses another binary and another launch time.",
                        "No IPC, MPKI, performance speedup or GeoMean is emitted.",
                        "Child pfUnused is broadcast by Multi and is not CRFT-only unused feedback."]}
    (args.out / "audit.json").write_text(json.dumps(audit, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    labels = [row["workload"].replace("benchbase-", "").replace(".no_security_features", "") for row in rows]
    fig, axes = plt.subplots(1, 2, figsize=(13, 6), constrained_layout=True)
    colors = ["#48996e" if row["completion_markers"] else (
        "#e4a446" if row["warmup_markers"] else "#b9bec2") for row in rows]
    axes[0].barh(labels, [1] * len(rows), color=colors)
    axes[0].set_title(f"CRFT completion: {audit['completed']}/{len(rows)}; all timed out")
    axes[0].set_xticks([])
    axes[0].legend(handles=[Patch(color="#e4a446", label="Warmup finished; measurement incomplete"),
                           Patch(color="#b9bec2", label="Warmup not finished")],
                   loc="upper left", bbox_to_anchor=(0, -.03), fontsize=8)
    for index, row in enumerate(rows):
        seconds = row["warmup_host_seconds"]
        if seconds is not None:
            axes[1].barh(index, seconds / 3600, color="#4b89a6")
            axes[1].text(seconds / 3600 + .06, index, f"{seconds:.0f}s", va="center", fontsize=8)
        else:
            axes[1].text(.1, index, "No warmup snapshot", va="center", fontsize=8)
    axes[1].set_yticks(range(len(rows)), labels)
    axes[1].set_xlim(0, 7.5)
    axes[1].set_xlabel("Host hours until warmup dump")
    axes[1].set_title("Warmup wall time; not final timeout progress")
    for axis in axes:
        axis.set_ylim(-.6, len(rows) - .4)
        axis.invert_yaxis()
    for suffix in ("png", "pdf"):
        fig.savefig(args.out / f"workload-status.{suffix}", dpi=160)
    plt.close(fig)
    print(json.dumps(audit, indent=2))


if __name__ == "__main__":
    main()
