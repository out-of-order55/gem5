#!/usr/bin/env python3
"""Audit complete PDIP baseline request stages without conflating denominators."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(REPO / 'util/prefetch_reproduction'),
                str(Path(__file__).resolve().parents[1] / '05_smoke_setup')]
from common import stats_blocks
from validate_prefetch_metrics_v2 import COUNTERS, read_counts, check_counts


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as handle:
        for data in iter(lambda: handle.read(1024 * 1024), b''):
            value.update(data)
    return value.hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    assert not out.exists(), 'choose new output'
    ready = json.loads((root / 'analysis/validation.json').read_text())
    assert ready['ready'] and ready['completed'] == 11 and ready['mode'] == 'formal'
    assert digest(root / 'binary/gem5.fast') == ready['binary_sha256']
    for name, sha in ready['raw_artifacts'].items():
        assert digest(root / name) == sha, 'accepted artifact changed: ' + name
    source_hashes = json.loads((root / 'source/build-input-sha256.json').read_text())
    semantics = ('src/mem/cache/prefetch/pdip.cc', 'src/mem/cache/prefetch/metrics_v2.hh',
                 'src/mem/cache/base.cc', 'src/mem/cache/prefetch/base.cc',
                 'src/mem/cache/prefetch/multi.cc')
    assert all(digest(REPO / name) == source_hashes[name] for name in semantics), 'source drift'
    rows = []
    extras = ('droppedCacheSnoop', 'droppedQueue', 'targetTranslationQueueFull',
              'droppedMSHR', 'pfIssued', 'pfHitInCache', 'pfHitInMSHR', 'pfUnused')
    for point in csv.DictReader((root / 'inputs/quick-points.csv').open()):
        run = root / 'formal/results' / point['workload'] / 'pdip' / ('simpoint-' + point['sid'])
        config = json.loads((run / 'config.json').read_text())['board']
        l1 = config['cache_hierarchy']['l1icaches'][1]
        pf = l1['prefetcher']['prefetchers'][1]
        assert pf['type'] == 'PriorityDirectedPrefetcher' and pf['cache_snoop']
        assert pf['virtual_targets'] and not pf['source_relative_target_encoding']
        assert not pf['buffered_trigger_training'] and not pf['target_encoding_usefulness_feedback']
        assert config['cache_hierarchy']['mmucaches'][1]['size'] == 32768
        blocks = stats_blocks(run / 'stats.txt')
        assert len(blocks) == 2
        final = blocks[-1]
        path = pf['path']
        c = read_counts(final, path)
        check_counts(c, final, path)
        assert c['dequeued'] == final[path + '.pdipQueueIssued'] == final[path + '.pfIssued']
        assert c['accepted'] == final[path + '.pdipAccepted'] == final.get(
            l1['path'] + '.HardPFReq.mshrMisses::' + path.split('.', 1)[1], 0)
        row = dict(workload=point['workload'], sid=point['sid'], **c,
                   **{k: int(final.get(path + '.' + k, 0)) for k in extras})
        rows.append(row)
    def rates(row):
        return dict(
            snoop_over_translations=row['droppedCacheSnoop'] / row['translationStarted'],
            cache_over_dequeued=row['duplicateCache'] / row['dequeued'],
            mshr_over_dequeued=row['duplicateMshr'] / row['dequeued'],
            wb_over_dequeued=row['duplicateWB'] / row['dequeued'],
            accepted_over_dequeued=row['accepted'] / row['dequeued'],
            unused_over_accepted=row['unused'] / row['accepted'],
            useful_over_accepted=(row['timelyUseful'] + row['lateUseful']) / row['accepted'],
            useful_over_dequeued=(row['timelyUseful'] + row['lateUseful']) / row['dequeued'])
    total = {k: sum(row[k] for row in rows) for k in (*COUNTERS, *extras)}
    total.update(rates(total))
    for row in rows:
        row.update(rates(row))
    out.mkdir(parents=True)
    with (out / 'per-workload.csv').open('w') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader(); writer.writerows(rows)
    (out / 'summary.json').write_text(json.dumps(total, indent=2) + '\n')
    (out / 'validation.json').write_text(json.dumps(dict(
        ready=True, completed=11, analyzed_at=datetime.now().astimezone().isoformat(),
        binary_sha256=ready['binary_sha256'], source_semantics_verified=list(semantics),
        accepted_evidence_hashes_verified=len(ready['raw_artifacts']),
        checks='final core1 PDIP V2 closures and requestor acceptance; original 11/11 accepted data',
        limits='droppedCacheSnoop combines cache/MSHR checks and may also count uncacheable success; cannot split early cache/MSHR with existing counters. MSHR duplicate owner unknown; no extra memory request. Legacy child pfHit=0 and pfUnused are not attributed PDIP counts.'
    ), indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    data = rows + [dict(workload='Pooled', **total)]
    labels = [r['workload'].replace('benchbase-', '').replace('.no_security_features', '')
              .replace('.dacapo-new', '').replace('.final', '') for r in data]
    fig, axes = plt.subplots(1, 3, figsize=(16, 8), sharey=True)
    y = np.arange(len(data))
    axes[0].barh(y, [r['snoop_over_translations'] * 100 for r in data], color='#678dae')
    axes[0].set_title('Before PFQ: droppedCacheSnoop / translations\nCombined cache/MSHR/possible uncacheable')
    left = np.zeros(len(data))
    for key, label, color in [('cache_over_dequeued', 'Cache duplicate', '#eea44e'),
                             ('mshr_over_dequeued', 'MSHR duplicate', '#ca6262'),
                             ('wb_over_dequeued', 'WB duplicate', '#9887b7'),
                             ('accepted_over_dequeued', 'Accepted', '#67a388')]:
        values = np.array([r[key] * 100 for r in data])
        axes[1].barh(y, values, left=left, label=label, color=color)
        left += values
    axes[1].set_title('After PFQ dequeue\nCache/MSHR/WB drops vs new admission')
    axes[1].legend(fontsize=8, loc='lower left')
    axes[2].barh(y, [r['unused_over_accepted'] * 100 for r in data], color='#ca6262')
    for i, r in enumerate(data):
        axes[2].text(r['unused_over_accepted'] * 100 + .5, i,
                     f"{r['unused_over_accepted'] * 100:.1f}%", va='center', fontsize=9)
    axes[2].set_title('After admission\nEvicted without use / accepted')
    axes[0].set_yticks(y, labels); axes[0].invert_yaxis()
    for ax in axes:
        ax.set_xlim(0, 105); ax.set_xlabel('% (stage-specific denominator)')
    fig.suptitle('PDIP raw VA / PTW32 baseline: 11 final 100M ROIs; Pooled sums raw events')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('stages.' + ext), dpi=170)
    plt.close(fig)
    print(json.dumps(total, indent=2))


if __name__ == '__main__':
    main()
