#!/usr/bin/env python3
"""Finish the experiment record after the matched pipeline exits."""
from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
NS = (1, 2, 4, 8, 16, 32)
GROUPS = ("global_only", "local_only", "global_and_local",
          "outside_windows", "association_unknown")


def rows(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def audit(root):
    verification = rows(root / "fec-control-line-verification.csv")
    metadata = json.loads((root / "fec-control-line-metadata.json").read_text())
    expected = {(a, w) for a in metadata["arms"] for w in metadata["workloads"]}
    if len(expected) != 22 or len(verification) != 22:
        raise ValueError("matched matrix requires exactly 22 workload results")
    if {(r["arm"], r["workload"]) for r in verification} != expected:
        raise ValueError("verification workload coverage differs from input scope")
    for r in verification:
        if r["status"] != "ok" or r["integrity_check"] != "ok":
            raise ValueError("workload completion/integrity gate failed")
        if (int(r["independently_observed_fec_events"]) != int(r["fec_events"]) or
                int(r["independently_observed_stall_cycles"]) != int(r["stall_cycles"])):
            raise ValueError("independent request counters do not close")
        if int(r["target_continuity_mismatches"]) or int(r["cross_line_source_mismatches"]):
            raise ValueError("target or cross-line source gate failed")
    breakdown = rows(root / "fec-control-line-by-workload.csv")
    if len(breakdown) != 2 * 12 * len(NS) * len(GROUPS):
        raise ValueError("incomplete workload/N/group breakdown")
    for arm in metadata["arms"]:
        for n in NS:
            for workload in (*metadata["workloads"], "Aggregate"):
                group = [r for r in breakdown if
                         (r["arm"], r["workload"], int(r["n"])) == (arm, workload, n)]
                if len(group) != 5 or {r["group"] for r in group} != set(GROUPS):
                    raise ValueError("missing or repeated breakdown category")
                for value, total in (("fec_events", "total_fec_events"),
                                     ("stall_cycles", "total_stall_cycles")):
                    if sum(int(r[value]) for r in group) != int(group[0][total]):
                        raise ValueError("breakdown event/cycle closure failed")
                if workload != "Aggregate":
                    verified = next(r for r in verification if
                                    (r["arm"], r["workload"]) == (arm, workload))
                    if sum(int(r["requests"]) for r in group) != int(verified["correct_path_requests"]):
                        raise ValueError("breakdown request denominators do not close")
            for category in GROUPS:
                selected = [r for r in breakdown if
                            r["arm"] == arm and int(r["n"]) == n and r["group"] == category]
                aggregate = next(r for r in selected if r["workload"] == "Aggregate")
                for field in ("fec_events", "stall_cycles", "visits", "requests", "misses"):
                    if int(aggregate[field]) != sum(int(r[field]) for r in selected
                                                    if r["workload"] != "Aggregate"):
                        raise ValueError("Aggregate does not match summed workload counters")
    stems = [f"breakdown-n{n}" for n in NS] + [
        "n-coverage", "geomean", "position-miss-rate",
        "position-stall-cycles-per-line-visit",
        "evicted-reuse-distance-fec-rate", "evicted-resident-demand-uses-fec-rate"]
    for stem in stems:
        for ext in ("png", "pdf"):
            if not (root / f"fec-control-line-{stem}.{ext}").stat().st_size:
                raise ValueError("empty plot artifact")
    return breakdown, rows(root / "fec-control-line-geomean.csv")


def finish(root, original, state):
    breakdown, geo = audit(root)
    if state.get("residual_pids"):
        raise ValueError("residual simulator/runner process gate failed")
    if state.get("final_record_status") == "verified":
        print(f"Final record already verified: {root}", flush=True)
        return
    original_binary = Path(state["binary"])
    current_binary = (root / original_binary.relative_to(original)
                      if original_binary.is_relative_to(original) else original_binary)
    if not current_binary.is_file():
        raise ValueError("archived simulator binary is missing")
    state.update(current_binary=str(current_binary), final_record_status="verified",
                 derived_breakdown_closure="ok", final_record_residual_pipeline=False)
    path = root / "run-status.json"
    path.write_text(json.dumps(state, indent=2) + "\n")
    record = root / "EXPERIMENT.md"
    text = record.read_text().replace("- Status: formal_running", "- Status: complete")
    text = text.replace("- End time (ISO 8601 with timezone): pending",
                        f"- End time (ISO 8601 with timezone): {state['finished']}")
    text = text.replace(f"- Binary path: {original_binary}", f"- Binary path: {current_binary}")
    text = text.replace("- Final status: pending", "- Final status: complete, all gates passed")
    text = text.replace("- Completed/total: pending", "- Completed/total: passive 11/11, active 11/11; 22/22")
    text = text.replace("- Failed or retried workloads: pending", "- Failed or retried workloads: none")
    text = text.replace("- Evidence links: pending",
        "- Evidence links: [verification](fec-control-line-verification.csv), "
        "[workload breakdown](fec-control-line-by-workload.csv), "
        "[N=8 PNG](fec-control-line-breakdown-n8.png), [GeoMean](fec-control-line-geomean.csv)")
    text = text.replace("- Interpretation: pending",
        "- Interpretation: dynamic target-window association, with overlapping cycles counted once; "
        "Aggregate uses sums of stall cycles, and GeoMean is independent.")
    for line in text.splitlines():
        if line.startswith(("- Completion-check command:", "- Analysis/CSV command:")):
            text = text.replace(line, line.replace(str(original), str(root)))
    text += "\n## Final window coverage\n\n"
    text += "| N | passive Aggregate | active Aggregate | passive GeoMean | active GeoMean |\n"
    text += "|---:|---:|---:|---:|---:|\n"
    for n in NS:
        values = []
        for arm in ("passive", "active"):
            selected = [r for r in breakdown if
                        (r["arm"], r["workload"], int(r["n"])) == (arm, "Aggregate", n)]
            union = sum(int(r["stall_cycles"]) for r in selected if r["group"] in GROUPS[:3])
            values.append(f"{union / int(selected[0]['total_stall_cycles']):.3%}")
        for arm in ("passive", "active"):
            value = next(r["control_union_stall_cycle_share"] for r in geo if
                         r["arm"] == arm and int(r["n"]) == n)
            values.append(f"{float(value):.3%}" if value else "undefined")
        text += f"| {n} | " + " | ".join(values) + " |\n"
    text += "\n22 completion logs, 66 core DB integrity checks, request-level event/cycle closure, "
    text += "target/cross-line checks, derived breakdown closure and all 24 PNG/PDF artifacts passed. "
    text += "Runners and the experiment pipeline exited before archival.\n"
    record.write_text(text)
    print(f"Final record verified: {root}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--wait", action="store_true")
    args = parser.parse_args()
    original = args.root.resolve()
    archived = REPO / "results/prefetch_reproduction/03_diagnostics" / original.name
    while True:
        root = archived if archived.exists() else original
        state = json.loads((root / "run-status.json").read_text())
        status = state["status"]
        if status == "complete" and not (Path("/proc") / str(state["pid"])).exists():
            finish(root, original, state)
            return 0
        if status.startswith("failed") or status == "residual_process_gate_failed":
            raise SystemExit(f"Pipeline gate failed: {status}; formal results not finalized")
        if not (Path("/proc") / str(state["pid"])).exists():
            raise SystemExit(f"Pipeline exited without completion: {status}")
        if not args.wait:
            raise SystemExit(f"Pipeline not finished: {status}")
        time.sleep(30)


if __name__ == "__main__":
    raise SystemExit(main())
