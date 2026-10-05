#!/usr/bin/env python3
"""Validate the repaired PDIP address path without publishing performance."""

import argparse
import csv
import json
from pathlib import Path
import sqlite3

from active_seven_key_common import (CORE, PREFIX, ERROR, check_closure,
                                     objects, read_stats)


def validate(run: Path, relative: bool) -> dict:
    for name in ("command.sh", "gem5.log", "stats.txt", "config.json"):
        if not (run / name).is_file() or not (run / name).stat().st_size:
            raise ValueError(f"{run}: missing {name}")
    log = (run / "gem5.log").read_text(errors="replace")
    if "end of short instruction test" not in log or ERROR.search(log):
        raise ValueError(f"{run}: completion/error gate failed")
    config = {o["path"]: o for o in objects(json.loads((run / "config.json").read_text()))}
    pdip = config[PREFIX.rstrip(".")]
    expected = {"pdip_key_mode": "unified-trigger", "monitor_only": False,
                "enabled": True, "cpu": CORE, "source_relative_target_encoding": relative,
                "timely_trigger": False}
    for key, value in expected.items():
        if pdip.get(key) != value:
            raise ValueError(f"{run}: {key} is not {value}")
    values = read_stats(run / "stats.txt", formal=False)
    check_closure(values)
    if not 500_000 <= values["committedInstructions"] <= 500_064:
        raise ValueError(f"{run}: short instruction count incorrect")
    raw = {}
    for line in (run / "stats.txt").read_text().splitlines():
        fields = line.split()
        if len(fields) >= 2:
            try:
                raw[fields[0]] = float(fields[1])
            except ValueError:
                pass
    for name in ("pfIssued", "pfUseful", "pdipPrefetchFills", "targetTranslationRequests",
                 "targetTranslationSuccess", "targetTranslationFailures"):
        values[name] = raw[PREFIX + name]
    if values["pfIssued"] != values["issued"] or values["pfUseful"] > values["pfIssued"]:
        raise ValueError(f"{run}: generic issued/useful closure failed")
    timely = values["admissionTimelyUsefulPrefetches"]
    unused = values["admissionUnusedPrefetches"]
    if timely > values["pfUseful"] or timely + unused > values["pdipPrefetchFills"]:
        raise ValueError(f"{run}: filled/useful/unused closure failed")
    if values["admissionLatePrefetches"] > values["issued"]:
        raise ValueError(f"{run}: late/issued closure failed")
    if relative:
        if values["targetTranslationRequests"] <= 0 or values["targetTranslationSuccess"] <= 0:
            raise ValueError(f"{run}: relative target translation not exercised")
    elif values["targetTranslationRequests"] != 0:
        raise ValueError(f"{run}: direct target unexpectedly translated")
    if min(values["issued"], values["pdipPrefetchFills"], values["pfUseful"], timely) <= 0:
        raise ValueError(f"{run}: PDIP issue/fill/useful path must be nonzero")
    # config.json preserves the historical running path after archival.
    db_path = run / Path(pdip["pdip_debug_db"]).name
    if not db_path.is_file():
        raise ValueError(f"{run}: missing bounded diagnostic SQLite")
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError(f"{run}: SQLite integrity failed")
        trained, physical_equal = db.execute(
            "SELECT COUNT(*), SUM(target_addr = target_physical_line) "
            "FROM active_lifecycle_events WHERE action = 'train_accept'").fetchone()
        if not trained or (not relative and trained != physical_equal):
            raise ValueError(f"{run}: direct training target does not equal physical line")
    return {"path": str(run), "relative": relative, "key_mode": "unified-trigger",
            "status": "passed", "training_rows": trained, **values}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    rows = []
    for arm, workloads in (("t0", ("benchbase-noop", "benchbase-sibench")),
                           ("relative-t0", ("benchbase-noop",))):
        for workload in workloads:
            row = validate(args.root / "smoke" / arm / workload / "pdip/simpoint-0",
                           relative=arm == "relative-t0")
            rows.append({"arm": arm, "workload": workload, **row})
    if not any(r["admissionLatePrefetches"] > 0 for r in rows):
        raise ValueError("late PDIP requests were not observed; further validation required")
    analysis = args.root / "analysis"
    analysis.mkdir(exist_ok=True)
    with (analysis / "request-smoke-validation.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (analysis / "validation.json").write_text(json.dumps({"passed": 3, "total": 3,
                                                         "rows": rows}, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(12, 4), constrained_layout=True)
    for ax, row in zip(axes, rows):
        names = ("pdipPrefetchFills", "admissionTimelyUsefulPrefetches",
                 "admissionLatePrefetches", "admissionUnusedPrefetches")
        bars = ax.bar(("Fill", "Timely use", "Late", "Unused"),
                      [row[n] for n in names], color=("#64748b", "#16a34a", "#f59e0b", "#dc2626"))
        ax.bar_label(bars, labels=[f"{int(row[n]):,}" for n in names], padding=3, fontsize=9)
        ax.set_title(f'{row["workload"].removeprefix("benchbase-")} / {row["arm"]}')
        ax.set_yscale("symlog", linthresh=1)
        ax.set_ylim(0, max(row[n] for n in names) * 4)
        ax.tick_params(axis="x", rotation=20)
        ax.set_ylabel("Raw count (500K short validation)")
    fig.suptitle("PDIP address repair validation; outcomes may overlap")
    fig.savefig(analysis / "request-smoke-counters.png", dpi=180)
    fig.savefig(analysis / "request-smoke-counters.pdf")
    plt.close(fig)
    print("3/3 short runs passed: physical training targets, fills, useful/late counters and closures")


if __name__ == "__main__":
    main()
