#!/usr/bin/env python3
"""Validate and summarize PDIP-filled-line branch observations.

The parser deliberately selects the configured PDIP stats instance from the
generated stats file instead of trusting a directory name.  SQLite events are
optional and are used for smoke/debug closure only.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
from pathlib import Path


OFFSETS = ("BaseFec", "Successor1", "Successor2", "Successor3", "Successor4Plus")
BRANCH_TYPES = (
    "NoBranch", "DirectCond", "DirectUncond", "IndirectCond",
    "IndirectUncond", "CallDirect", "CallIndirect", "Return",
)
CAUSES = ("NoControlFlow", "LastTaken", "Resteer", "DirectionMispredict", "BtbTargetMiss")


def read_stats(path: Path) -> dict[str, float]:
    values: dict[str, float] = {}
    for line in path.read_text(errors="replace").splitlines():
        match = re.match(r"^(\S+)\s+(\S+)", line)
        if not match:
            continue
        name, value = match.groups()
        try:
            values[name] = float(value)
        except ValueError:
            continue
    return values


def candidates(values: dict[str, float], suffix: str) -> dict[str, float]:
    return {name: value for name, value in values.items() if name.endswith(suffix)}


def choose_instance(values: dict[str, float]) -> str:
    commits = candidates(values, ".pdipPrefetchBranchCommits")
    if not commits:
        raise ValueError("pdipPrefetchBranchCommits is missing")
    # Prefer the configured measurement core's L1I instance.  If the config
    # uses a compact name, choose the nonzero instance with the most fills.
    def score(name: str) -> tuple[int, float, int]:
        prefix = name[: -len(".pdipPrefetchBranchCommits")]
        fills = values.get(prefix + ".pdipPrefetchFilledLines", 0.0)
        return (1 if ".l1icaches1." in prefix else 0, fills, int(values[name]))
    return max(commits, key=score)[: -len(".pdipPrefetchBranchCommits")]


def scalar(values: dict[str, float], prefix: str, name: str) -> int:
    return int(round(values.get(prefix + "." + name, 0.0)))


def vector(values: dict[str, float], prefix: str, name: str, labels: tuple[str, ...]) -> list[int]:
    return [scalar(values, prefix, f"{name}::{label}") for label in labels]


def core_mispredicts(values: dict[str, float]) -> int | None:
    total = 0
    found = False
    for name, value in values.items():
        if ".mispredicted::" in name and "pdipPrefetch" not in name:
            total += int(round(value))
            found = True
    return total if found else None


def sqlite_events(paths: list[Path]) -> tuple[int, list[str]]:
    count = 0
    errors: list[str] = []
    for path in paths:
        with sqlite3.connect(path) as db:
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                errors.append(f"{path}: integrity_check={integrity}")
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "pdip_prefetch_branch_events" not in tables:
                continue
            rows = db.execute(
                "SELECT residency_id, tid, seq_num, target_offset, fetch_tick, fill_tick "
                "FROM pdip_prefetch_branch_events"
            ).fetchall()
            count += len(rows)
            seen: set[tuple[int, int]] = set()
            for residency, tid, seq, offset, fetch, fill in rows:
                key = (int(tid), int(seq))
                if key in seen:
                    errors.append(f"{path}: duplicate branch identity {key}")
                seen.add(key)
                if int(residency) <= 0:
                    errors.append(f"{path}: non-positive residency_id")
                if not 0 <= int(offset) <= 4:
                    errors.append(f"{path}: target_offset={offset} outside [0,4]")
                if int(fetch) < int(fill):
                    errors.append(f"{path}: fetch_tick={fetch} < fill_tick={fill}")
    return count, errors


def summarize(stats_path: Path, db_paths: list[Path], allow_zero: bool) -> tuple[dict, list[str]]:
    values = read_stats(stats_path)
    prefix = choose_instance(values)
    commits = scalar(values, prefix, "pdipPrefetchBranchCommits")
    mispred = scalar(values, prefix, "pdipPrefetchBranchMispredicts")
    correct = scalar(values, prefix, "pdipPrefetchBranchCorrect")
    commit_offsets = vector(values, prefix, "pdipPrefetchBranchCommitsByOffset", OFFSETS)
    mispred_offsets = vector(values, prefix, "pdipPrefetchBranchMispredictsByOffset", OFFSETS)
    mispred_types = vector(values, prefix, "pdipPrefetchBranchMispredictsByBranchType", BRANCH_TYPES)
    mispred_causes = vector(values, prefix, "pdipPrefetchBranchMispredictsByCause", CAUSES)
    fills = scalar(values, prefix, "pdipPrefetchFilledLines")
    events, errors = sqlite_events(db_paths)
    if sum(commit_offsets) != commits:
        errors.append(f"{stats_path}: commit offset sum {sum(commit_offsets)} != {commits}")
    if sum(mispred_offsets) != mispred:
        errors.append(f"{stats_path}: mispredict offset sum {sum(mispred_offsets)} != {mispred}")
    if sum(mispred_types) != mispred:
        errors.append(f"{stats_path}: branch type sum {sum(mispred_types)} != {mispred}")
    if sum(mispred_causes) != mispred:
        errors.append(f"{stats_path}: cause sum {sum(mispred_causes)} != {mispred}")
    if mispred + correct != commits:
        errors.append(f"{stats_path}: mispred+correct != commits")
    if mispred > commits:
        errors.append(f"{stats_path}: mispred > commits")
    if not allow_zero and (fills == 0 or commits == 0):
        errors.append(f"{stats_path}: zero PDIP fill or attributed branch observation")
    total = core_mispredicts(values)
    if total is not None and mispred > total:
        errors.append(f"{stats_path}: PDIP-line mispred {mispred} > core total {total}")
    row = {
        "workload": stats_path.parent.parent.parent.name,
        "stats": str(stats_path),
        "instance": prefix,
        "pdip_fills": fills,
        "branch_commits": commits,
        "branch_correct": correct,
        "branch_mispredicts": mispred,
        "mispred_rate": mispred / commits if commits else 0.0,
        "sql_events": events,
        **{f"commit_{OFFSETS[i]}": commit_offsets[i] for i in range(5)},
        **{f"mispred_{OFFSETS[i]}": mispred_offsets[i] for i in range(5)},
        **{f"mispred_type_{BRANCH_TYPES[i]}": mispred_types[i] for i in range(len(BRANCH_TYPES))},
        **{f"mispred_cause_{CAUSES[i]}": mispred_causes[i] for i in range(len(CAUSES))},
    }
    return row, errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--allow-zero", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    errors: list[str] = []
    for stats_path in sorted(args.root.rglob("stats.txt")):
        db_paths = sorted(
            path for path in stats_path.parent.glob("pdip-debug.sqlite*")
            if path.is_file() and not path.name.endswith(("-wal", "-shm"))
        )
        try:
            row, row_errors = summarize(stats_path, db_paths, args.allow_zero)
        except ValueError as exc:
            errors.append(f"{stats_path}: {exc}")
            continue
        rows.append(row)
        errors.extend(row_errors)
    if not rows:
        errors.append("no stats.txt with the new PDIP branch counters")
    if rows:
        fields = sorted({key for row in rows for key in row})
        with (args.out / "pdip-prefetch-branch-mispredict.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        try:
            import matplotlib.pyplot as plt

            labels = [row["workload"] for row in rows]
            base = [row["mispred_BaseFec"] for row in rows]
            mask = [sum(row[f"mispred_{offset}"] for offset in OFFSETS[1:]) for row in rows]
            fig, ax = plt.subplots(figsize=(max(6, 1.4 * len(rows)), 4))
            positions = range(len(rows))
            ax.bar(positions, base, label="base")
            ax.bar(positions, mask, bottom=base, label="mask successors")
            ax.set_xticks(list(positions), labels, rotation=35, ha="right")
            ax.set_ylabel("committed branch mispredicts")
            ax.legend()
            fig.tight_layout()
            fig.savefig(args.out / "mispredict-by-offset.png", dpi=180)
            fig.savefig(args.out / "mispredict-by-offset.pdf")
            plt.close(fig)

            fig, ax = plt.subplots(figsize=(max(6, 1.4 * len(rows)), 4))
            ax.bar(list(positions), [row["mispred_rate"] for row in rows])
            ax.set_xticks(list(positions), labels, rotation=35, ha="right")
            ax.set_ylabel("mispredict rate")
            fig.tight_layout()
            fig.savefig(args.out / "mispredict-rate.png", dpi=180)
            fig.savefig(args.out / "mispredict-rate.pdf")
            plt.close(fig)
        except ImportError:
            errors.append("matplotlib is unavailable; CSV/validation still generated")
    report = {"rows": rows, "errors": errors, "valid": not errors}
    (args.out / "validation.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
