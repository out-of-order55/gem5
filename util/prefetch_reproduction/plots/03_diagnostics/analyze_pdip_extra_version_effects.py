#!/usr/bin/env python3
"""Diagnose completed version pairs using validated per-child metrics V2."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import sys

import compare_pdip_extra_versions as comparison

base = comparison.base
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '05_smoke_setup'))
from validate_prefetch_metrics_v2 import read_counts, check_counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--comparison', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    snapshot = json.loads(args.comparison.read_text())
    selected = [r['workload'] for r in snapshot['rows']]
    rows = []
    for version in ['old', 'new']:
        root = Path(snapshot[version + '_root'])
        tasks = {t['workload']: t for t in json.loads((root / 'commands.json').read_text())}
        for workload in selected:
            task = tasks[workload]
            board, _ = comparison.read_run(task, version == 'new')
            wrapper = board['cache_hierarchy']['l1icaches'][1]['prefetcher']
            children = wrapper['prefetchers']
            assert children[0]['type'] == 'FetchDirectedPrefetcher'
            assert children[1]['type'] == 'PriorityDirectedPrefetcher'
            blocks = base.common.stats_blocks(Path(task['run']) / 'stats.txt')
            for block in blocks:
                for obj in [wrapper] + children:
                    check_counts(read_counts(block, obj['path']), block, obj['path'])
            s = blocks[-1]
            cpu = board['processor']['cores'][1]['core']['path'] + '.'
            pdip = children[1]['path'] + '.'
            row = dict(workload=workload, version=version)
            for name, key in {
                'instructions': cpu + 'thread_0.numInsts', 'cycles': cpu + 'numCycles',
                'icache_stall_cycles': cpu + 'fetchStats0.icacheStallCycles',
                'fetch_instructions': cpu + 'fetchStats0.numInsts',
                'commit_branch_mispredicts': cpu + 'commit.branchMispredicts',
                'itlb_walks': cpu + 'mmu.itb.walks',
                'l1i_miss_probes': pdip + 'instCacheMisses',
                'extra_candidates': pdip + 'overflowExtraCandidates',
                'extra_evictions': pdip + 'overflowExtraEvicted',
                'pdip_translation_requests': pdip + 'targetTranslationRequests',
                'pdip_translation_failures': pdip + 'targetTranslationFailures',
                'pdip_queue_full_drops': pdip + 'droppedQueue',
            }.items():
                row[name] = int(s[key])
            for name in ['overflowExtraDeferred', 'overflowExtraFetchMatches',
                         'overflowExtraUsefulSaturated', 'overflowExtraUsefulIncrements',
                         'overflowExtraUsefulAtDump']:
                row[name] = int(s[pdip + name]) if pdip + name in s else None
            for label, obj in [('all', wrapper), ('fdip', children[0]), ('pdip', children[1])]:
                counts = read_counts(s, obj['path'])
                for key in ['dequeued', 'accepted', 'timelyUseful', 'lateUseful',
                            'unused', 'pending', 'unknown', 'duplicateDropped',
                            'translationTicks', 'pfqCanceled', 'lateWaitTicks']:
                    row[label + '_' + key] = counts[key]
                row[label + '_accuracy'] = ((counts['timelyUseful'] + counts['lateUseful']) /
                    counts['accepted']) if counts['accepted'] else None
            row['ipc'] = row['instructions'] / row['cycles']
            rows.append(row)
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out / 'metrics.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    base.write(args.out / 'metrics.json', dict(snapshot_at=datetime.now().astimezone().isoformat(),
        passed=True, workloads=selected, rows=rows, comparison=str(args.comparison.resolve()),
        analyzer_sha256=base.digest(Path(__file__)),
        checks='Completion/interval and admission closures; warmup and ROI metrics V2 closures for FDIP, PDIP and wrapper',
        limits='Whole-PDIP translation failures and useful outcomes are not attributed separately to extra. Counts are not a cycle partition or causal replay. No partial aggregate.'))
    print(json.dumps(dict(passed=True, workloads=len(selected), version_rows=len(rows), output=str(args.out.resolve())), indent=2))


if __name__ == '__main__':
    main()
