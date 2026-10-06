#!/usr/bin/env python3
"""Export online FEC line BTB metadata and BIM snapshots as a reviewable CSV."""
import argparse
import csv
import sqlite3
from pathlib import Path

TYPES = ("NoBranch", "Return", "CallDirect", "CallIndirect", "DirectCond",
         "DirectUncond", "IndirectCond", "IndirectUncond")


def export(path, output, latest=False):
    with sqlite3.connect(f"file:{Path(path) / 'ideal-fec-btb.sqlite'}?mode=ro", uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity failure")
        if db.execute("SELECT value FROM metadata WHERE key='schema'").fetchone()[0] != "3":
            raise ValueError("FEC BIM export requires schema3")
        query = """SELECT b.selection,b.tid,b.space,b.mode,b.cs,b.vline,b.version,
            b.pc,b.type,b.length,b.target,b.bim_valid,b.bim_index,
            b.bim_hysteresis_index,b.bim_prediction,b.bim_hysteresis,
            b.bim_trained,b.tick,s.offset,s.epoch FROM warmup_branches b
            JOIN selections s ON s.id=b.selection"""
        if latest:
            # Aggregate once, then use the (selection,pc) primary key. A
            # correlated max() scans the full event table for every row.
            query = """WITH latest AS (
                SELECT max(selection) AS selection, pc FROM warmup_branches
                GROUP BY tid,space,mode,cs,vline,version,pc)
                """ + query + " JOIN latest l ON l.selection=b.selection AND l.pc=b.pc"
        query += " ORDER BY b.selection,b.pc"
        columns = ("selection", "thread", "address_space", "execution_mode", "cs_base",
                   "fec_va_line", "code_version", "branch_va", "branch_type", "instruction_length",
                   "direct_target", "bim_valid", "bim_index", "bim_hysteresis_index",
                   "bim_prediction", "bim_hysteresis", "bim_trained", "ready_tick",
                   "source_offset", "epoch", "line_offset", "source")
        with Path(output).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            count = 0
            for row in db.execute(query):
                data = dict(zip(columns, row))
                data["line_offset"] = row[7] - row[5]
                data["source"] = "base" if row[18] == 0 else "mask"
                data["branch_type"] = TYPES[row[8]]
                for key in ("address_space", "execution_mode", "cs_base", "fec_va_line", "branch_va", "direct_target"):
                    data[key] = hex(data[key] & ((1 << 64) - 1))
                if not data["bim_valid"]:
                    for key in ("bim_index", "bim_hysteresis_index", "bim_prediction", "bim_hysteresis", "bim_trained"):
                        data[key] = ""
                writer.writerow(data)
                count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--latest", action="store_true", help="Last selection per context/version/branch")
    args = parser.parse_args()
    print(f"Exported {export(args.out, args.csv, args.latest)} branch snapshots to {args.csv}")
