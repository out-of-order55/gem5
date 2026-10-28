#!/usr/bin/env python3
"""Separate encoded-payload rejection events from extra-table admission outcomes."""
import argparse
import csv
import json
from pathlib import Path
from types import SimpleNamespace

import run_pdip_extra_quick_compare as runner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root = args.out.resolve()
    provenance = json.loads((root / 'provenance.json').read_text())
    params = SimpleNamespace(warmup_insts=provenance['warmup_insts'],
                             measurement_insts=provenance['measurement_insts'])
    tasks = runner.verify(root, params)
    status = json.loads((root / 'run-status.json').read_text())
    assert status['state'] == 'complete' and status['complete'] == status['expected'] == 22
    rows = []
    for index in range(0, len(tasks), 2):
        a, b = tasks[index:index + 2]
        assert a['workload'] == b['workload'] and a['capacity'] == 0 and b['capacity'] == 64
        data = []
        for task in [a, b]:
            runner.check(task, params)
            run = Path(task['run'])
            board = json.loads((run / 'config.json').read_text())['board']
            pf = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]['path'] + '.'
            block = runner.common.stats_blocks(run / 'stats.txt')[-1]
            data.append({key: int(block[pf + key]) for key in [
                'targetAddressOverflowsVaPayload', 'targetAddressOverflowsVaSelected',
                'overflowExtraAccepted', 'overflowExtraUpdated', 'overflowExtraEvicted',
                'overflowExtraDeferred', 'overflowExtraAged', 'overflowExtraFetchMatches',
                'overflowExtraCandidates', 'overflowExtraEntriesAtDump',
                'instCacheMisses', 'criticalBlocks', 'pfIssued', 'pfUseful']})
        off, on = data
        row = dict(workload=a['workload'], sid=a['sid'])
        row.update({'hbe_' + key: value for key, value in off.items()})
        row.update({'extra64_' + key: value for key, value in on.items()})
        old, new = off['targetAddressOverflowsVaPayload'], on['targetAddressOverflowsVaPayload']
        row['overflow_event_reduction_pct'] = 100 * (1 - new / old) if old else None
        row['handled_admission_events'] = sum(on[k] for k in [
            'overflowExtraAccepted', 'overflowExtraUpdated', 'overflowExtraEvicted'])
        assert row['handled_admission_events'] + on['overflowExtraDeferred'] == on['targetAddressOverflowsVaSelected']
        rows.append(row)
    with (root / 'overflow-comparison.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = dict(passed=True, completed_pairs=11, rows=rows,
                  definition='Final 10M ROI stats block; actual target core cores[1]; raw counts are operations, not unique pairs',
                  limits='HBE versus new extra64, not old extra64 versus new extra64; payload failures count before extra admission; handled events do not imply retention or useful prefetch')
    runner.base.write(root / 'overflow-comparison.json', report)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 5), layout='constrained')
    positions = list(range(len(rows)))
    ax.bar([x - .2 for x in positions], [r['hbe_targetAddressOverflowsVaPayload'] for r in rows], .4, label='HBE')
    ax.bar([x + .2 for x in positions], [r['extra64_targetAddressOverflowsVaPayload'] for r in rows], .4, label='HBE + extra64 useful2')
    ax.set_xticks(positions, [r['workload'].replace('benchbase-', '') for r in rows], rotation=45)
    ax.set_ylabel('VA payload rejection events in 10M ROI')
    ax.set_title('Raw encoding overflow events (counted before extra admission)')
    ax.legend()
    for ext in ['png', 'pdf']:
        fig.savefig(root / ('overflow-comparison.' + ext), dpi=170)
    for r in rows:
        print(r['workload'], r['hbe_targetAddressOverflowsVaPayload'], '->',
              r['extra64_targetAddressOverflowsVaPayload'],
              'reduction_pct=', r['overflow_event_reduction_pct'],
              'evictions=', r['extra64_overflowExtraEvicted'],
              'deferred=', r['extra64_overflowExtraDeferred'])


if __name__ == '__main__':
    main()
