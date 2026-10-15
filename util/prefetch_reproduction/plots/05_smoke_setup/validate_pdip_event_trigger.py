#!/usr/bin/env python3
"""Validate event-training smoke by dynamic FTQ identity and exact DB/stat closure."""
import argparse
import csv
import json
import math
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common import stats_blocks
from pdip_baseline import EVENT_TRIGGER_BASELINE_PARAMS, EVENT_TRIGGER_BASELINE_VERSION
from validate_mshr_trace import validate as validate_mshr


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ro(path):
    require(path.is_file(), f"missing database: {path}")
    db = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], str(path))
    require(not db.execute("PRAGMA foreign_key_check").fetchall(), "foreign keys")
    return db


def check_run(job, traced):
    log = job.with_suffix(".log").read_text()
    require(log.count("end of short instruction test") == 1, "completion marker")
    require(not re.search(r"fatal:|panic:|Traceback|Assertion .*failed", log), "bad log")
    status = json.loads((job / "exit-status.json").read_text())
    require(status["exit_code"] == 0 and not status["timed_out"], "exit status")
    board = json.loads((job / "config.json").read_text())["board"]
    cores = board["processor"]["cores"]
    caches = board["cache_hierarchy"]["l1icaches"]
    require(len(cores) == len(caches) == 3, "unexpected core topology")
    for i, cache in enumerate(caches):
        children = cache["prefetcher"]["prefetchers"]
        require([c["type"] for c in children] ==
                ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"], "prefetch topology")
        require(all(c["cpu"] == cores[i]["core"]["path"] for c in children), "CPU binding")
        for k, v in EVENT_TRIGGER_BASELINE_PARAMS.items():
            if k == "pdip_debug_db":
                require(bool(children[1][k]) == traced, "trace configuration")
            else:
                require(children[1].get(k) == v, f"core{i} {k}: {children[1].get(k)} != {v}")
        bp = cores[i]["core"]["branchPred"]
        require(bp["btb"]["numEntries"] == 8192 and bp["btb"]["victimBtb"] is None,
                "BTB configuration")
        require(not any(bp.get(k) for k in
                        ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim")), "FEC BTB enabled")
        hierarchy = board["cache_hierarchy"]
        mmu = hierarchy["mmucaches"][i]
        require(all(mmu[k] == v for k, v in {
            "size": 32768, "assoc": 4, "tag_latency": 1, "data_latency": 1,
            "response_latency": 1, "mshrs": 20, "tgts_per_mshr": 12}.items()), "MMUCache geometry")
        require(mmu["tags"]["block_size"] == 64, "line size")
        bus = hierarchy["mmubuses"][i]["path"]
        for side in ("itb", "dtb"):
            tlb = cores[i]["core"]["mmu"][side]
            require(tlb["size"] == 64 and tlb["next_level"] is None, "TLB capacity/hierarchy")
            require("ptw_cache_entries" not in tlb and "instruction_translation_pipeline" not in tlb,
                    "withdrawn TLB implementation")
            require(tlb["walker"]["port"]["peer"].startswith(bus + ".cpu_side_ports["), "walker binding")
        require(mmu["cpu_side"]["peer"] == bus + ".mem_side_ports[0]" and
                mmu["mem_side"]["peer"].startswith(hierarchy["l2buses"][i]["path"] + ".cpu_side_ports["),
                "MMUCache topology")
    blocks = stats_blocks(job / "stats.txt")
    require(len(blocks) == 1, "expected one smoke stats block")
    s = blocks[0]
    core = cores[1]["core"]["path"]
    require(1000000 <= s[core + ".thread_0.numInsts"] <= 1000012, "instruction scope")
    return board, s


def check_keys(job, board, stats):
    summaries = []
    for i, cache in enumerate(board["cache_hierarchy"]["l1icaches"]):
        p = cache["prefetcher"]["prefetchers"][1]
        with ro(Path(p["pdip_debug_db"])) as db:
            one = lambda q: db.execute(q).fetchone()[0]
            db.execute("CREATE TEMP TABLE lookups AS SELECT * FROM key_semantics_events WHERE action='lookup'")
            db.execute("CREATE INDEX temp.lookup_identity ON lookups(core,tid,ftq)")
            db.execute("CREATE INDEX temp.lookup_key_time ON lookups(table_lookup_key,tick)")
            db.execute("CREATE TEMP TABLE fecs AS SELECT * FROM key_semantics_events WHERE action='fec'")
            # IDs identify a dynamic query; ticks alone never identify a branch/FTQ.
            require(one("SELECT COUNT(*) FROM (SELECT core,tid,ftq FROM lookups GROUP BY 1,2,3 HAVING COUNT(*)!=1)") == 0,
                    "nonunique dynamic FTQ")
            checks = {
                "lookup_address": "SELECT COUNT(*) FROM lookups WHERE table_lookup_key != ((CASE WHEN branch_exit THEN ftq_end ELSE ftq_start END) & -64)",
                "event_line": "SELECT COUNT(*) FROM key_semantics_events WHERE event_trigger_pc!=-1 AND event_trigger_line!=(event_trigger_pc & -64)",
                "lookup_event_time": "SELECT COUNT(*) FROM lookups WHERE trigger_valid AND (event_tick<0 OR event_tick>tick)",
                "fec_snapshot": "SELECT COUNT(*) FROM fecs f LEFT JOIN lookups l ON l.core=f.core AND l.tid=f.tid AND l.ftq=f.ftq WHERE (l.id IS NULL AND f.trigger_valid) OR f.event_trigger_pc!=l.event_trigger_pc OR f.event_trigger_line!=l.event_trigger_line OR f.event_tick!=l.event_tick OR f.source_branch_seq!=l.source_branch_seq OR (f.trigger_valid AND (NOT l.trigger_valid OR f.event_tick>l.tick))",
                "fec_eligibility": "SELECT COUNT(*) FROM fecs WHERE training_eligible AND (NOT trigger_valid OR training_key!=event_trigger_line OR training_key=-1)",
                "sampling": "SELECT COUNT(*) FROM fecs WHERE trained>sampled OR sampled>training_eligible",
                "raw_va_target": "SELECT COUNT(*) FROM fecs WHERE training_target=-1 OR (training_target & 63)!=0",
                "source_query": "SELECT COUNT(*) FROM key_semantics_events e JOIN lookups s ON s.core=e.core AND s.tid=e.tid AND s.ftq=e.source_ftq WHERE e.source_lookup_tick!=-1 AND (s.table_lookup_key!=e.source_lookup_key OR s.tick!=e.source_lookup_tick OR s.tick>e.event_tick)",
                "source_match_flag": "SELECT COUNT(*) FROM key_semantics_events WHERE source_lookup_matches != (source_lookup_tick!=-1 AND source_lookup_tick<=event_tick AND source_lookup_key=event_trigger_line)",
            }
            for name, q in checks.items():
                require(one(q) == 0, f"core{i} {name}")
            n = lambda name: stats[p["path"] + "." + name]
            lookup, fec = one("SELECT COUNT(*) FROM lookups"), one("SELECT COUNT(*) FROM fecs")
            eligible = one("SELECT COALESCE(SUM(training_eligible),0) FROM fecs")
            sampled = one("SELECT COALESCE(SUM(sampled),0) FROM fecs")
            trained = one("SELECT COALESCE(SUM(trained),0) FROM fecs")
            require(lookup == n("tableLookups") == n("predictorHits") + n("predictorMisses"), "lookup closure")
            require(fec == n("finalizedFECs") and eligible == n("criticalBlocks") and
                    trained == n("trainingEvents"), "FEC/training closure")
            mismatch = one("SELECT COUNT(*) FROM fecs WHERE training_eligible AND training_key!=table_lookup_key")
            missing_source = one("SELECT COUNT(*) FROM fecs e WHERE e.trigger_valid AND NOT EXISTS(SELECT 1 FROM lookups s WHERE s.core=e.core AND s.tid=e.tid AND s.ftq=e.source_ftq AND s.tick=e.source_lookup_tick)")
            source_mismatch = one("SELECT COUNT(*) FROM fecs WHERE trigger_valid AND source_lookup_tick!=-1 AND NOT source_lookup_matches")
            revisit = one("SELECT COUNT(*) FROM fecs f WHERE trained AND EXISTS(SELECT 1 FROM lookups l WHERE l.table_lookup_key=f.training_key AND l.tick>f.tick)")
            summaries.append(dict(core=i, lookups=lookup, fecs=fec, eligible=eligible,
                                  sampled=sampled, trained=trained, different_downstream_key=mismatch,
                                  source_query_missing=missing_source, source_query_key_mismatch=source_mismatch,
                                  trained_with_later_same_key_lookup=revisit))
    require(summaries[1]["different_downstream_key"] > 0 and summaries[1]["trained"] > 0 and
            summaries[1]["trained_with_later_same_key_lookup"] > 0,
            "no event/downstream separation exercised")
    return summaries


def check_requests(job, board):
    cache = board["cache_hierarchy"]["l1icaches"][1]
    p = cache["prefetcher"]["prefetchers"][1]
    mshr = Path(cache["mshr_trace_db"])
    result = validate_mshr(mshr, job / "stats.txt", cache["path"])
    with ro(mshr) as db:
        db.execute("ATTACH DATABASE ? AS pdip", (str(Path(p["pdip_debug_db"]).resolve()),))
        db.execute("CREATE TEMP TABLE lookups AS SELECT * FROM pdip.key_semantics_events WHERE action='lookup'")
        db.execute("CREATE INDEX temp.lookup_identity ON lookups(core,tid,ftq)")
        db.execute("CREATE TEMP TABLE trained AS SELECT * FROM pdip.key_semantics_events WHERE action='fec' AND trained")
        db.execute("CREATE INDEX temp.training_identity ON trained(core,tid,training_key,training_target,tick)")
        one = lambda q: db.execute(q).fetchone()[0]
        require(one("SELECT COUNT(*) FROM requests r LEFT JOIN pdip_key_context c ON c.request=r.id WHERE r.origin='pdip' AND c.request IS NULL") == 0, "missing request context")
        require(one("SELECT COUNT(*) FROM pdip_key_context c JOIN requests r ON r.id=c.request WHERE r.origin!='pdip' OR r.trigger!=c.table_lookup_key") == 0, "request lookup key")
        require(one("SELECT COUNT(*) FROM pdip_key_context c JOIN requests r ON r.id=c.request LEFT JOIN lookups l ON l.core=r.core AND l.tid=r.tid AND l.ftq=r.ftq WHERE l.id IS NULL OR l.table_lookup_key!=c.table_lookup_key OR l.event_trigger_pc!=c.event_trigger_pc OR l.event_trigger_line!=c.event_trigger_line OR l.source_branch_seq!=c.source_branch_seq OR l.source_ftq!=c.source_ftq OR l.source_lookup_key!=c.source_lookup_key OR l.source_lookup_tick!=c.source_lookup_tick OR l.event_tick!=c.event_tick OR l.trigger_valid!=c.trigger_valid OR l.trigger_cause!=c.trigger_cause OR l.ftq_start!=c.ftq_start OR l.ftq_end!=c.ftq_end") == 0, "request/dynamic lookup context")
        result["pdip_request_contexts"] = one("SELECT COUNT(*) FROM pdip_key_context")
        require(result["pdip_request_contexts"] > 0, "no PDIP request coverage")
        # Address/time recurrence is observational: finite tags and replacement
        # prevent this join from proving which historic update supplied a row.
        result["requests_with_prior_same_key_target_training"] = one("SELECT COUNT(*) FROM requests r WHERE r.origin='pdip' AND EXISTS(SELECT 1 FROM trained f WHERE f.core=r.core AND f.tid=r.tid AND f.training_key=r.trigger AND f.training_target=r.origin_target AND f.tick<=r.created)")
        require(result["requests_with_prior_same_key_target_training"] > 0, "no trained address reissue")
    for c in board["cache_hierarchy"]["l1icaches"]:
        with ro(Path(c["mshr_trace_db"])) as db:
            require(db.execute("SELECT COUNT(*) FROM boundaries WHERE kind='exit'").fetchone()[0] == 1,
                    "MSHR exit boundary")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--job", type=Path, required=True)
    p.add_argument("--control", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    board, on = check_run(a.job, True)
    _, off = check_run(a.control, False)
    keys = {k for k in on if not k.startswith("host")}
    require(keys == {k for k in off if not k.startswith("host")}, "counter set changed")
    unequal = [k for k in keys if on[k] != off[k] and not (math.isnan(on[k]) and math.isnan(off[k]))]
    require(not unequal, f"debug on/off simulated counters differ: {unequal[:10]}")
    result = dict(version=EVENT_TRIGGER_BASELINE_VERSION, ready=True,
                  identical_simulated_counters=len(keys), cores=check_keys(a.job, board, on),
                  mshr=check_requests(a.job, board),
                  limitations="Bounded Twitter SP3 smoke only; same-address revisits are not causal row provenance or performance evidence.")
    a.out.mkdir(parents=True, exist_ok=True)
    with (a.out / "per-core.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(result["cores"][0]), lineterminator="\n")
        w.writeheader()
        w.writerows(result["cores"])
    with (a.out / "per-workload.csv").open("w") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["workload", "simpoint", "instructions", "db", "status"])
        w.writerows([["benchbase-twitter", 3, 1000000, arm, "passed"] for arm in ("on", "off")])
    (a.out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7, 3))
    ax.bar(["Twitter SP3\nDB on", "Twitter SP3\nDB off"], [1, 1], color="#398363")
    ax.set(ylim=(0, 1.2), yticks=[0, 1], yticklabels=["Pending", "Passed"],
           title="PDIP event training: 1M-instruction smoke validation")
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(a.out / f"status.{ext}")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
