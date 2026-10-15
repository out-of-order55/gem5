#!/usr/bin/env python3
"""Validate complete raw-VA/32KiB baseline runs, including reset and address evidence."""
import argparse
import csv
import json
import math
from pathlib import Path
import re
import sqlite3
import sys

sys.path[:0] = [str(Path(__file__).resolve().parents[2]),
                str(Path(__file__).resolve().parents[1] / "05_smoke_setup"),
                str(Path(__file__).resolve().parents[1] / "03_diagnostics")]
from common import stats_blocks
from pdip_baseline import RAW_VA_BASELINE_PARAMS, RAW_VA_BASELINE_VERSION
from prepare_pdip_raw_va import verify, digest, require
from validate_prefetch_metrics_v2 import COUNTERS, SHARED, read_counts, check_counts
from analyze_pdip_redirect_margin_buf import (check_ftq_lookup, check_source_lookup,
                                             sparse_histogram_bins, owned_processes)

def check_run(run, mode, binary, diagnostic=False):
    for name in ("config.json", "stats.txt", "gem5.log", "command.json", "exit-status.json"):
        require((run / name).is_file() and (run / name).stat().st_size, "missing " + str(run / name))
    log = (run / "gem5.log").read_text()
    marker = "end of short instruction test" if mode == "smoke" else "end of SimPoint interval"
    require(log.count(marker) == 1 and not re.search(r"fatal:|panic:|Traceback|Assertion .*failed", log),
            "invalid completion: " + str(run))
    status = json.loads((run / "exit-status.json").read_text())
    require(status["complete"] and status["exit_code"] == 0 and
            not status["timed_out"] and not status["cancelled"], "bad exit")
    argv = json.loads((run / "command.json").read_text())
    require(Path(argv[0]).resolve() == binary, "unexpected binary")
    require(("--test-insts" in argv) == (mode == "smoke"), "wrong test/ROI scope")
    require(argv[argv.index("--ptw-cache-size") + 1] == "32KiB", "wrong cache argument")
    config = json.loads((run / "config.json").read_text())
    board = config["board"]
    core = board["processor"]["cores"][1]["core"]
    cache = board["cache_hierarchy"]["l1icaches"][1]
    wrapper = cache["prefetcher"]
    children = wrapper["prefetchers"]
    require([c["type"] for c in children] ==
            ["FetchDirectedPrefetcher", "PriorityDirectedPrefetcher"], "wrong prefetch topology")
    expected = RAW_VA_BASELINE_PARAMS
    for core_id, l1 in enumerate(board["cache_hierarchy"]["l1icaches"]):
        require([c['type'] for c in l1['prefetcher']['prefetchers']] ==
                ['FetchDirectedPrefetcher', 'PriorityDirectedPrefetcher'],
                'unexpected extra prefetcher')
        require(all(c['cpu'] == board['processor']['cores'][core_id]['core']['path']
                    for c in l1['prefetcher']['prefetchers']), 'wrong configured CPU')
        p = l1["prefetcher"]["prefetchers"][1]
        require(all((p.get(k, False) if k == "event_trigger_training" else p.get(k)) == v for k, v in expected.items() if not (diagnostic and k == "pdip_debug_db")), "wrong PDIP instance config")
    bp = core["branchPred"]
    require(bp["btb"]["numEntries"] == 8192 and bp["btb"]["victimBtb"] is None and
            not any(bp.get(k) for k in ("enableFecBtb", "enableIdealFecBtb", "enableIdealFecBim")),
            "wrong BTB/ideal feature configuration")
    mmus = board["cache_hierarchy"]["mmucaches"]
    for i, mmu in enumerate(mmus):
        require(all(mmu[k] == v for k, v in {
            "size": 32768, "assoc": 4, "tag_latency": 1, "data_latency": 1,
            "response_latency": 1, "mshrs": 20, "tgts_per_mshr": 12}.items()), "wrong MMUCache geometry")
        require(mmu["tags"]["block_size"] == 64, "unexpected cache line size")
        bus = board["cache_hierarchy"]["mmubuses"][i]
        for side in ("itb", "dtb"):
            tlb = board["processor"]["cores"][i]["core"]["mmu"][side]
            require("ptw_cache_entries" not in tlb and "instruction_translation_pipeline" not in tlb,
                    "binary still contains withdrawn final-translation-cache implementation")
            require(tlb["size"] == 64 and tlb["next_level"] is None, "changed TLB capacity/hierarchy")
            require(tlb["walker"]["port"]["peer"].startswith(bus["path"] + ".cpu_side_ports["),
                    "walker not connected to the shared MMU bus")
        require(mmu["cpu_side"]["peer"] == bus["path"] + ".mem_side_ports[0]" and
                mmu["mem_side"]["peer"].startswith(
                    board["cache_hierarchy"]["l2buses"][i]["path"] + ".cpu_side_ports["),
                "changed MMUCache topology")
    blocks = stats_blocks(run / "stats.txt")
    require(len(blocks) == (1 if mode == "smoke" else 2), "unexpected stats blocks")
    measurement = 100000 if diagnostic else 1000000 if mode == "smoke" else 100000 if mode == "smoke-reset" else 100000000
    key = "--test-insts" if mode == "smoke" else "--measurement-insts"
    require(int(argv[argv.index(key) + 1]) == measurement, "wrong measurement interval")
    if mode != "smoke":
        warmup = 100000 if mode == "smoke-reset" else 10000000
        require(log.count("end of warmup, starting to simulate SimPoint") == 1,
                "missing unique ROI reset marker")
        require(int(argv[argv.index("--warmup-insts") + 1]) == warmup, "wrong warmup")
        require(warmup <= blocks[0][core["path"] + ".thread_0.numInsts"] <= warmup + 12,
                "wrong warmup instruction count")
    require(measurement <= blocks[-1][core["path"] + ".thread_0.numInsts"] <= measurement + 12,
            "wrong final instruction count")
    final_counts = None
    for stats in blocks:
        for l1 in board["cache_hierarchy"]["l1icaches"]:
            multi = l1["prefetcher"]
            counts = []
            for child in multi["prefetchers"]:
                path = child["path"]
                c = read_counts(stats, path)
                check_counts(c, stats, path)
                require(stats.get(l1["path"] + ".HardPFReq.mshrMisses::" + path.split(".", 1)[1], 0)
                        == c["accepted"], "cache/requestor acceptance mismatch")
                counts.append(c)
                if child["type"] == "PriorityDirectedPrefetcher":
                    prefix = path + "."
                    n = lambda name: stats[prefix + name]
                    check_ftq_lookup(stats, prefix)
                    require(n("tableLookups") == n("predictorHits") + n("predictorMisses"),
                            "table lookup hit/miss closure")
                    check_source_lookup(stats, prefix)
                    bins = sparse_histogram_bins(stats, prefix + "bufferedTriggerLeadCycles::")
                    require(n("bufferedTriggerSelected") == n("bufferedTriggerTimelySelected") +
                            n("bufferedTriggerFallback") == n("bufferedTriggerLeadCycles::samples") ==
                            sum(bins.values()), "selector closure")
                    require(n("bufferedRedirectSeen") == sum(n(name) for name in
                            ("bufferedTriggerObserved", "bufferedRedirectIgnored", "bufferedRedirectRejected",
                             "bufferedRedirectDuplicate")), "redirect closure")
                    require(all(n(name) == 0 for name in (
                        "bufferedRedirectSeen", "bufferedTriggerObserved", "bufferedTriggerLookups",
                        "bufferedTriggerSelected", "bufferedTriggerOriginalRedirect",
                        "bufferedTriggerNoSourceTraining", "bufferedTriggerNoSourceLookups",
                        "targetEncodingVictimEvictions", "targetEncodingConfidenceIncrements",
                        "targetEncodingConfidenceDecrements", "targetEncodingConfidenceInvalidations",
                        "targetAddressOverflows", "targetDictionaryLiveEntries")),
                        "disabled buffer/encoding/dictionary path executed")
                    require(c["physicalCandidates"] == 0,
                            "raw VA candidate bypassed translation")
                    require(n("targetTranslationRequests") == c["translationStarted"] and
                            n("targetTranslationSuccess") == c["translationSuccess"] and
                            n("targetTranslationFailures") == c["translationFailed"],
                            "PDIP/V2 translation mismatch")
                    require(n("pdipQueueIssued") == n("pdipAccepted") + n("pdipDropped") and
                            n("pdipAccepted") == n("pdipAcceptedRefills") + n("pdipOutstandingInflight") and
                            n("pdipAcceptedRefills") == c["fillSamples"] and
                            n("pdipAccepted") == c["accepted"], "PDIP request cohort closure")
                    if path == children[1]["path"]:
                        final_counts = c
            total = read_counts(stats, multi["path"])
            check_counts(total, stats, multi["path"])
            require(all(total[k] == sum(c[k] for c in counts) for k in COUNTERS if k not in SHARED),
                    "MultiPrefetcher sum mismatch")
            require(all(c[k] == total[k] for c in counts for k in SHARED), "shared demand mismatch")
            require(total["demandEpisodes"] == sum(c["timelyEpisodes"] for c in counts) +
                    total["demandMissEpisodes"] + total["demandUnknownEpisodes"], "coverage closure")
        for mmu in mmus:
            n = lambda field: stats.get(mmu["path"] + "." + field + "::total", 0)
            require(n("overallAccesses") == n("overallHits") + n("overallMisses"), "MMUCache closure")
    final = blocks[-1]
    core_prefix = core["path"] + "."
    ipc = final[core_prefix + "commitStats0.numInsts"] / final[core_prefix + "numCycles"]
    require(math.isclose(ipc, final[core_prefix + "ipc"], abs_tol=1e-6), "IPC mismatch")
    c = final_counts
    useful = c["timelyUseful"] + c["lateUseful"]
    mmu = mmus[1]["path"] + "."
    row = {"run": str(run), "ipc": ipc, "pdipAccepted": c["accepted"],
           "pdipDequeued": c["dequeued"], "accuracy": useful / c["accepted"] if c["accepted"] else None,
           "timelyRate": c["timelyUseful"] / useful if useful else None,
           "translationStarted": c["translationStarted"], "translationSuccess": c["translationSuccess"],
           "translationFailed": c["translationFailed"], "unknown": c["unknown"], "pending": c["pending"],
           "bufferSelected": int(final[children[1]["path"] + ".bufferedTriggerSelected"]),
           **{"mmu" + name: int(final.get(mmu + "overall" + name + "::total", 0))
              for name in ("Accesses", "Hits", "Misses")}}
    require(diagnostic or not list(run.glob("*.sqlite*")), "unexpected database")
    return row


def address_evidence(run):
    databases = [p for p in run.glob('*.sqlite*')
                 if not p.name.endswith(('-wal', '-shm', '-journal'))]
    require(databases, 'address smoke database missing')
    found = []
    for path in databases:
        with sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True) as db:
            require(db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', 'database corrupt')
            rows = db.execute("SELECT trigger_addr,target_addr,target_physical_line "
                              "FROM active_lifecycle_events WHERE action='target_insert' "
                              "AND target_addr != target_physical_line LIMIT 32").fetchall()
            found += [{'database': str(path), 'trigger': hex(t & ((1 << 64)-1)),
                       'targetVA': hex(v & ((1 << 64)-1)), 'targetPA': hex(p & ((1 << 64)-1))}
                      for t, v, p in rows if (v & ((1 << 64)-1)) >= (1 << 39)
                      and 0 <= p < (1 << 39) and v % 64 == p % 64 == 0]
    require(found, 'no training evidence for a full VA distinct from the physical line')
    return found


def plot(rows, out, mode):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(13, max(3.5, len(rows) * .4)))
    labels = [r.get('workload', Path(r['run']).parents[2].name) for r in rows]
    for ax, key, title in zip(axes, ('ipc', 'accuracy', 'timelyRate'),
                              ('IPC', 'PDIP accuracy', 'PDIP timely rate')):
        ax.barh(labels, [r[key] or 0 for r in rows])
        ax.invert_yaxis()
        ax.set_xlabel(title)
    fig.suptitle('Raw VA / 32KiB PTW baseline (' + mode + ')')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('metrics.' + ext), dpi=170)
    plt.close(fig)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--mode', choices=('smoke', 'formal'), required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    root, out = a.root.resolve(), a.out.resolve()
    require(not out.exists(), 'output exists; choose a new analysis directory')
    manifest = verify(root)
    require(not owned_processes(root), 'owned runner/gem5 remains')
    binary = root / 'binary/gem5.fast'
    rows, address_rows = [], []
    if a.mode == 'smoke':
        for mode in ('smoke', 'smoke-reset'):
            runs = list((root / mode).glob('*/pdip/simpoint-*/config.json'))
            require(len(runs) == 1, 'expected one ' + mode + ' run')
            rows.append(check_run(runs[0].parent, mode, binary))
        runs = list((root / 'smoke-address').glob('*/pdip/simpoint-*/config.json'))
        require(len(runs) == 1, 'address smoke required')
        check_run(runs[0].parent, 'smoke', binary, diagnostic=True)
        address_rows = address_evidence(runs[0].parent)
        require(all(r['translationStarted'] > 0 and r['translationSuccess'] > 0 and
                    r['pdipAccepted'] > 0 for r in rows), 'VA/physical issue not exercised')
        require(sum(r['translationFailed'] for r in rows) > 0, 'failed translation not exercised')
        require(all(r['mmuHits'] > 0 and r['mmuMisses'] > 0 for r in rows), 'MMU paths not exercised')
    else:
        state = json.loads((root / 'formal/run-status.json').read_text())['state']
        require(state == 'complete', 'wrapper not complete')
        points = list(csv.DictReader((root / 'inputs/quick-points.csv').open()))
        require(len(points) == 11 and
                len(list((root / 'formal/results').glob('*/pdip/simpoint-*/config.json'))) == 11,
                'require 11/11 before reporting')
        for point in points:
            run = root / 'formal/results' / point['workload'] / 'pdip' / ('simpoint-' + point['sid'])
            rows.append({'workload': point['workload'], 'sid': point['sid'],
                         **check_run(run, 'formal', binary)})
    out.mkdir(parents=True)
    with (out / 'per-workload.csv').open('w') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    raw = {str(p.relative_to(root)): digest(p) for directory in
           (('smoke', 'smoke-reset', 'smoke-address') if a.mode == 'smoke' else ('formal/results',))
           for p in (root / directory).rglob('*') if p.is_file() and
           (p.name in ('config.json', 'stats.txt', 'gem5.log', 'command.json', 'exit-status.json')
            or '.sqlite' in p.name)}
    (out / 'validation.json').write_text(json.dumps({
        'ready': True, 'baseline_definition': RAW_VA_BASELINE_VERSION,
        'binary_sha256': manifest['binary_sha256'], 'mode': a.mode,
        'completed': len(rows), 'raw_artifacts': raw, 'address_evidence': address_rows,
        'rows': rows}, indent=2) + '\n')
    plot(rows, out, a.mode)
    print('Validated', len(rows), 'runs; configuration, translation, lifecycle and MMU closures pass')


if __name__ == '__main__':
    main()
