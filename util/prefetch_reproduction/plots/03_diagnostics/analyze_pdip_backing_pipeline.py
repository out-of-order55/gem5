#!/usr/bin/env python3
"""Check a completed single-workload PDIP backing run, preserving timing limits."""

import argparse
import csv
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parent / '05_smoke_setup'))
from common import stats_blocks
from validate_prefetch_metrics_v2 import read_counts, check_counts


def analyze(run, out):
    config = json.loads((run / 'config.json').read_text())['board']
    receipt = json.loads((run / 'completion.json').read_text())
    excerpt = (run / 'terminal-completion-excerpt.txt').read_text()
    assert receipt['exit_code'] == 0 and 'end of SimPoint interval' in excerpt
    assert receipt['residual_processes'] == 0
    core = config['processor']['cores'][1]['core']
    cache = config['cache_hierarchy']['l1icaches'][1]
    l2 = config['cache_hierarchy']['l2caches'][1]
    children = cache['prefetcher']['prefetchers']
    pdip = next(c for c in children if c['type'] == 'PriorityDirectedPrefetcher')
    assert pdip['source_virtualization'] and pdip['backing_size'] == 40960
    assert l2['pdip_metadata_assoc'] == 16 and l2['size'] == 1048576
    clock = config['clk_domain']['clock'][0]
    assert l2['clk_domain'] == core['clk_domain'] == config['clk_domain']['path']
    blocks = stats_blocks(run / 'stats.txt')
    assert len(blocks) == 2
    rows = []
    all_checks = []
    for phase, expected_insts, stats in zip(('warmup', 'measurement'),
                                           (1000000, 10000000), blocks):
        def backing(name):
            return stats[l2['path'] + '.pdipMetadata.' + name]

        def front(name):
            return stats[pdip['path'] + '.virtualMetadata.' + name]

        instructions = stats[core['path'] + '.thread_0.numInsts']
        assert expected_insts <= instructions <= expected_insts + 16
        reads, writes = backing('reads'), backing('writes')
        checks = {
            'read_hit_miss': reads == backing('hits') + backing('misses'),
            'restore_hits': reads == front('restores') + front('restoreMisses'),
            'matching_hits': backing('hits') == front('restores'),
            'matching_misses': backing('misses') == front('restoreMisses'),
            'matching_writes': writes == front('writes'),
            'three_read_lines_per_transaction':
                backing('dataReadLines') == 3 * (reads + writes),
            'transfer_bytes': backing('bytes') == 64 *
                (backing('dataReadLines') + backing('dataWriteLines')),
            'transaction_closure_at_this_boundary':
                backing('transactionsStarted') == backing('transactionsCompleted')
                == reads + writes,
            'callback_bins': front('directResponses') ==
                front('directHits') + front('directMisses'),
            'hit_delivery': front('directHits') == front('directIssued') +
                front('directSquashed') + front('directContextChanged'),
            'lookup_lifecycle': front('fallbacks') == front('directResponses') +
                front('lookupDropped') + front('pendingAtDump'),
        }
        for child in children:
            check_counts(read_counts(stats, child['path']), stats, child['path'])
        assert all(checks.values()), (phase, checks)
        all_checks.append(dict(phase=phase, checks=checks))
        cycles = stats[core['path'] + '.numCycles']
        row = dict(workload='benchbase-ycsb', simpoint=3, phase=phase,
                   instructions=int(instructions), cycles=int(cycles),
                   ipc=instructions / cycles, reads=int(reads), writes=int(writes),
                   hits=int(backing('hits')), misses=int(backing('misses')))
        for name in ('transactionsStarted', 'transactionsCompleted',
                     'dataReadLines', 'dataWriteLines', 'bytes'):
            row[name] = int(backing(name))
        for name in ('fallbacks', 'merged', 'negativeHits', 'lookupDropped',
                     'pendingAtDump', 'writebacksAtDump', 'directHits',
                     'directResponses', 'directIssued', 'directPackets', 'directFills'):
            row[name] = int(front(name))
        row.update(hit_rate=backing('hits') / reads,
                   restore_mean_cycles_including_queue=front('restoreTicks') / reads / clock,
                   dropped_per_local_miss=front('lookupDropped') / front('fallbacks'),
                   negative_hits_per_local_miss=front('negativeHits') / front('fallbacks'),
                   internal_array_GBps=backing('bytes') / (stats['simTicks'] / 1e12) / 1e9,
                   metadata_line_issue_fraction=(backing('dataReadLines') +
                                                 backing('dataWriteLines')) / cycles)
        rows.append(row)
    out.mkdir(parents=True, exist_ok=True)
    with (out / 'per-workload.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    evidence = dict(
        functional_counter_checks_passed=True, completion=receipt,
        checks=all_checks, results=rows,
        timing_and_arbitration_validated=False, reusable_baseline_accepted=False,
        limits=[
            'Completion observed in PTY; no original full gem5.log was captured.',
            'Fingerprints were taken after the run, not frozen before launch.',
            'No per-line issue/response trace; counters do not prove 11/12/13 timing.',
            'normalPriorityWaits counts blocked candidate examinations, not unique cycles; excluded.',
            'Ordinary refill data writes are not registered in metadataNormalWayUntil.',
            'sequential_access=false tag model counts all-way data reads, while metadata arbitration uses only the hit way.',
            'One frontend pending key remains at ROI end; no full frontend drain claim.',
            'Bandwidth is metadata internal L2 array transfers, not DRAM or external L2 traffic.',
        ])
    (out / 'validation.json').write_text(json.dumps(evidence, indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    roi = rows[1]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4))
    axes[0].bar(['hit', 'miss'], [roi['hits'], roi['misses']], color=['#287d8e', '#b9c5cf'])
    axes[0].set_ylabel('Backing reads')
    axes[0].ticklabel_format(style='plain', axis='y')
    axes[0].set_title('YCSB SP3: 10M ROI')
    axes[1].bar(['1M warmup', '10M ROI'],
                [r['restore_mean_cycles_including_queue'] for r in rows],
                color=['#287d8e', '#b9c5cf'])
    axes[1].set_ylabel('L2 cycles')
    axes[1].set_title('Average restore latency, including queueing')
    fig.tight_layout()
    for extension in ('png', 'pdf'):
        fig.savefig(out / ('backing.' + extension), dpi=160)
    plt.close(fig)
    print(json.dumps(evidence, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    analyze(args.run.resolve(), args.out.resolve())
