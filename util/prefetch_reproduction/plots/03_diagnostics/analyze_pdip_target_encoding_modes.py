#!/usr/bin/env python3
"""Break down encoded PDIP capacity snapshots and update-event samples."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_csv(path, rows):
    with path.open('w') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--parent', type=Path, required=True)
    ap.add_argument('--acceptance', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    root, parent, out = args.root.resolve(), args.parent.resolve(), args.out.resolve()
    require(not out.exists(), 'choose a new output directory')
    sys.path.insert(0, str(parent / 'runtime/util/prefetch_reproduction'))
    from common import stats_blocks
    accepted = json.loads(args.acceptance.read_text())
    require(accepted['ready'] and accepted['completed_new'] == 22 and accepted['completed_parent'] == 33, 'full matrix acceptance required')
    points = list(csv.DictReader((root / 'quick-points.csv').open()))
    records, confidence, hashes = [], [], {}
    mode_labels = ('Mode1Target', 'Mode2Targets', 'Mode3Targets', 'Mode4Targets')
    count_labels = ('Count0', 'Count1', 'Count2', 'Count3', 'Count4Plus')
    for arm, r in (('pdip-encoding', root), ('pdip-opt', parent)):
        for point in points:
            run = r / 'formal/results' / point['workload'] / arm / ('simpoint-' + point['sid'])
            for name in ('config.json', 'stats.txt', 'gem5.log', 'command.json', 'exit-status.json'):
                path = run / name
                sha = digest(path)
                require(accepted['raw_artifacts'][str(path)] == sha, 'changed accepted raw: ' + str(path))
                hashes[str(path)] = sha
            cfg = json.loads((run / 'config.json').read_text())['board']
            core = cfg['processor']['cores'][1]['core']
            pf = cfg['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
            require(pf['cpu'] == core['path'] and pf['source_relative_target_encoding'] and pf['target_encoding_payload_bits'] == 60 and pf['target_encoding_confidence_bits'] == 2 and pf['target_mask_bits'] == 4 and pf['block_size'] == 64, 'wrong configured object')
            blocks = stats_blocks(run / 'stats.txt')
            require(len(blocks) == 2 and 100000000 <= blocks[-1][core['path'] + '.thread_0.numInsts'] <= 100000012, 'wrong ROI')
            for index, st in enumerate(blocks):
                prefix = pf['path'] + '.'
                def n(key):
                    v = st[prefix + key]
                    require(v >= 0 and v.is_integer(), 'invalid count: ' + key)
                    return int(v)
                modes = [n('targetEncodingModeEntries::' + label) for label in mode_labels]
                lc = [[n(f'targetEncodingConfidenceByTargetCount::Targets{i}_Confidence{c}') for c in range(4)] for i in range(1, 5)]
                gc = [n('targetEncodingGlobalTargetCount::' + label) for label in count_labels]
                gconf = [[n(f'targetEncodingGlobalConfidenceByTargetCount::{count_labels[i]}_Confidence{c}') for c in range(4)] for i in range(1, 5)]
                all_conf = [n(f'targetEncodingGlobalConfidenceByTargetCount::All_Confidence{c}') for c in range(4)]
                require(all(sum(lc[i - 1]) % i == 0 for i in range(1, 5)), 'live target-to-row closure')
                actual_rows = [sum(lc[i - 1]) // i for i in range(1, 5)]
                require(sum(modes) == sum(actual_rows) <= 4096, 'live row closure')
                require(all(sum(actual_rows[i:]) <= sum(modes[i:]) for i in range(1, 4)), 'capacity bound')
                require(all(sum(gconf[i - 1]) == i * gc[i] for i in range(1, 5)), 'event target-to-row closure')
                require(all(all_conf[c] == sum(gconf[i][c] for i in range(4)) for c in range(4)), 'global confidence closure')
                require(sum(gc) == n('trainingEvents') + n('targetEncodingConfidenceIncrements') + n('targetEncodingConfidenceDecrements'), 'update sample closure')
                if index == 0:
                    continue
                rec = dict(workload=point['workload'], sid=point['sid'], arm=arm, live_rows=sum(modes), live_targets=sum(map(sum, lc)), capacity_slots=sum((i + 1) * x for i, x in enumerate(modes)))
                for i in range(4):
                    rec[f'mode{i + 1}_rows'] = modes[i]
                    rec[f'actual{i + 1}_rows'] = actual_rows[i]
                for i in range(5):
                    rec[f'event_count{i}'] = gc[i]
                for k in ('trainingEvents', 'targetEncodingVictimEvictions', 'targetEncodingConfidenceIncrements', 'targetEncodingConfidenceDecrements', 'targetEncodingConfidenceInvalidations', 'targetAddressOverflows'):
                    rec[k] = n(k)
                records.append(rec)
                for scope, matrix in (('live_snapshot', lc), ('update_event_samples', gconf)):
                    for i in range(4):
                        confidence.append(dict(workload=point['workload'], sid=point['sid'], arm=arm, scope=scope, actual_target_count=i + 1, **{f'confidence{c}': matrix[i][c] for c in range(4)}))
    pooled = []
    conf_pooled = []
    for arm in ('pdip-encoding', 'pdip-opt'):
        selected = [r for r in records if r['arm'] == arm]
        pooled.append(dict(arm=arm, **{k: sum(r[k] for r in selected) for k in records[0] if k not in ('workload', 'sid', 'arm')}))
        for scope in ('live_snapshot', 'update_event_samples'):
            for count in range(1, 5):
                g = [r for r in confidence if r['arm'] == arm and r['scope'] == scope and r['actual_target_count'] == count]
                conf_pooled.append(dict(arm=arm, scope=scope, actual_target_count=count, **{f'confidence{c}': sum(r[f'confidence{c}'] for r in g) for c in range(4)}))
    out.mkdir(parents=True)
    write_csv(out / 'per-workload.csv', records)
    write_csv(out / 'confidence.csv', confidence)
    write_csv(out / 'pooled.csv', pooled)
    write_csv(out / 'confidence-pooled.csv', conf_pooled)
    (out / 'validation.json').write_text(json.dumps(dict(ready=True, runs=22, stats_blocks=44, command=sys.argv, analyzer_sha256=digest(Path(__file__)), raw_artifacts=hashes, checks='prior acceptance hashes; configured core1; live row, capacity, event-confidence and update sample closure on both blocks', semantics={'mode': 'final live nonempty row capacity snapshot, not dynamic mode usage', 'actual': 'final actual descriptor count derived from confidence histogram', 'event': 'row state sampled after training or feedback; event-weighted, not time or lookup weighted'}), indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    colors = ('#6b8bb8', '#e7ac56', '#70a883', '#a088b6')
    fig, axes = plt.subplots(2, 2, figsize=(15, 10))
    for col, arm in enumerate(('pdip-encoding', 'pdip-opt')):
        group = [r for r in records if r['arm'] == arm]
        x = list(range(len(group)))
        for row, stem in ((0, 'mode'), (1, 'actual')):
            bottom = [0.] * len(group)
            for i, color in enumerate(colors, 1):
                values = [100 * r[f'{stem}{i}_rows'] / r['live_rows'] for r in group]
                axes[row, col].bar(x, values, bottom=bottom, color=color, label=f'{stem} {i}')
                bottom = [a + b for a, b in zip(bottom, values)]
            axes[row, col].set_xticks(x, [r['workload'].replace('benchbase-', '').replace('.no_security_features', '') for r in group], rotation=40, ha='right')
            axes[row, col].set_ylim(0, 100)
            axes[row, col].set_ylabel('Share of final live rows (%)')
            axes[row, col].set_title(arm + (' / capacity mode' if row == 0 else ' / actual target count'))
            axes[row, col].legend(ncol=2, fontsize=8)
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('encoding-modes.' + ext), dpi=160)
    plt.close(fig)
    print(json.dumps(dict(pooled=pooled, confidence_pooled=conf_pooled), indent=2))


if __name__ == '__main__':
    main()
