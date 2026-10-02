#!/usr/bin/env python3
"""Audit controlled line-window traces, including shared fills and retries."""
from __future__ import annotations
import argparse
import json
import sqlite3
from pathlib import Path

from analyze_fec_coarse_cause import ERROR_PATTERN, audit_events, final_stats, write_csv
from analyze_fec_control_line_window import validate_request_lifetime, validate_target_continuity


def validate(root, arm):
    run = root / arm
    row = dict(arm=arm, status="failed", errors="")
    try:
        log = (run / "gem5.log").read_text()
        if "end of controlled cache-line microbenchmark" not in log or ERROR_PATTERN.search(log):
            raise ValueError("controlled run did not complete cleanly")
        stats = final_stats(run / "stats.txt")
        prefix = "board.cache_hierarchy.l1icaches.prefetcher.prefetchers1."
        with sqlite3.connect((run / "pdip-debug.sqlite").resolve().as_uri()+"?mode=ro", uri=True) as c:
            if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("DB integrity failure")
            fec, cycles = audit_events(c, "active" if arm.endswith("active") else "passive")
            if (fec, cycles) != (int(stats[prefix+"finalizedFECs"]), int(stats[prefix+"fecDecodeStallCycles"])):
                raise ValueError("FEC stats/DB closure failure")
            row.update(validate_request_lifetime(c, fec, cycles,
                int(stats[prefix+"retiredMisses"]), int(stats[prefix+"filteredNoDecodeStall"])))
            known = c.execute("SELECT COUNT(*) FROM line_window_fec_events WHERE association_known=1").fetchone()[0]
            unknown = fec - known
            if not known:
                raise ValueError("controlled run has no known FEC window associations")
            duplicate = c.execute("SELECT COUNT(*) FROM (SELECT request_id FROM line_window_fec_events GROUP BY request_id HAVING COUNT(*)>1)").fetchone()[0]
            if duplicate or c.execute("SELECT COUNT(*) FROM line_window_counts WHERE requests!=hits+misses").fetchone()[0]:
                raise ValueError("duplicate FEC or invalid request denominators")
            early = c.execute("SELECT COUNT(*) FROM line_window_requests r JOIN line_window_controls c ON c.id=r.global_id WHERE r.confirm_tick>=0 AND r.access_tick<c.confirm_tick").fetchone()[0]
            shared = c.execute("SELECT COUNT(*) FROM (SELECT fill_id FROM line_window_requests WHERE fill_id>0 GROUP BY fill_id HAVING COUNT(*)>1)").fetchone()[0]
            cross = c.execute("""SELECT COUNT(*) FROM line_window_cross_line_sources
                WHERE first_virtual_line!=second_virtual_line
                  AND first_physical_line!=second_physical_line""").fetchone()[0]
            pages = c.execute("SELECT COUNT(*) FROM line_window_controls WHERE kind=1 AND (pc & -4096)!=(target & -4096)").fetchone()[0]
            reuse = c.execute("SELECT SUM(buffer_reuse) FROM line_window_counts").fetchone()[0]
            evicts = c.execute("SELECT SUM(evictions) FROM line_window_lines").fetchone()[0]
            retry = int(stats.get("board.processor.cores.core.fetch.status::icacheWaitRetry", 0))
            if not all((fec, early, cross, pages, reuse, evicts)):
                raise ValueError("required controlled scenario was not exercised")
            # One MSHR serializes accesses in stress runs; the ordinary runs
            # exercise demand merges, while stress runs exercise backpressure.
            if arm.startswith("stress-"):
                if not retry: raise ValueError("retry scenario was not exercised")
            elif not shared:
                raise ValueError("shared-refill scenario was not exercised")
            row.update(validate_target_continuity(c))
            row.update(status="ok", fec_events=fec, stall_cycles=cycles,
                early_target_misses=early, shared_fill_instances=shared,
                cross_line_second_source=cross, cross_page_calls=pages,
                buffer_reuse_visits=reuse, evictions=evicts, fetch_retry_cycles=retry,
                association_unknown_events=unknown)
    except (OSError, sqlite3.Error, ValueError, KeyError) as e:
        row["errors"] = str(e)
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    args = p.parse_args()
    rows = [validate(args.root, arm) for arm in ("passive", "active", "stress-passive", "stress-active")]
    fields = list(dict.fromkeys(key for row in rows for key in row))
    write_csv(args.root / "verification.csv", rows, fields)
    (args.root / "verification.json").write_text(json.dumps(rows, indent=2)+"\n")
    for row in rows:
        print(row, flush=True)
    good = sum(row["status"] == "ok" for row in rows)
    print(f"controlled trace gates: {good}/4")
    return 0 if good == 4 else 1


if __name__ == "__main__":
    raise SystemExit(main())
