#!/usr/bin/env python3
"""Report accepted PTW-off PDIP results, coverage, and configured-core TLBs."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import sys

ARMS = ('base', 'direct', 'hier', 'hier_buffer_encode')
SHORT = {'base': 'Base PDIP', 'direct': 'Direct', 'hier': 'Hier',
         'hier_buffer_encode': 'Hier + buffer + encode'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def percent(numerator, denominator):
    return 100 * numerator / denominator if denominator else None


def geomean(values):
    return math.exp(sum(math.log(v) for v in values) / len(values))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root, out = args.root.resolve(), args.out.resolve()
    require(not out.exists(), 'use a new output directory')
    validation = json.loads((root / 'analysis/validation.json').read_text())
    require(validation['passed'] and validation['completed'] == validation['total'] == 44,
            'complete frozen-runner acceptance required')
    status = json.loads((root / 'formal/run-status.json').read_text())
    require(status['state'] == 'complete' and status['exit_code'] == 0
            and status['progress']['complete'] == 44, 'wrapper not complete')
    require(sha(root / 'binary/gem5.fast') == validation['binary_sha256'], 'binary changed')
    runtime = root / 'runtime/util/prefetch_reproduction'
    sys.path[:0] = [str(runtime), str(runtime / 'plots/05_smoke_setup'),
                    str(runtime / 'plots/03_diagnostics')]
    import common
    import run_pdip_ptwoff_five_arm as frozen
    from validate_prefetch_metrics_v2 import read_counts, check_counts
    previous, _ = frozen.install(root)
    previous.verify(root)
    require(not frozen.owned(root), 'residual experiment processes')
    references = list(csv.DictReader((root / 'inputs/fdip-reference.csv').open()))
    workloads = [r['workload'] for r in references]
    fdip = {r['workload']: float(r['ipc']) for r in references}
    rows = list(csv.DictReader((root / 'analysis/per-workload.csv').open()))
    require(len(rows) == len({(r['workload'], r['arm']) for r in rows}) == 44,
            '44 unique workload/arm pairs required')
    base = {r['workload']: float(r['ipc']) for r in rows if r['arm'] == 'base'}
    result = []
    artifacts = {'analysis/validation.json': sha(root / 'analysis/validation.json'),
                 'analysis/per-workload.csv': sha(root / 'analysis/per-workload.csv')}
    for work in workloads:
        for arm in ARMS:
            source = next(r for r in rows if r['workload'] == work and r['arm'] == arm)
            run = root / 'formal/results' / work / arm / ('simpoint-' + source['sid'])
            board = json.loads((run / 'config.json').read_text())['board']
            counts = common.stats_blocks(run / 'stats.txt')[-1]
            frozen.check_config(board)
            cpu = board['processor']['cores'][1]['core']
            wrapper = board['cache_hierarchy']['l1icaches'][1]['prefetcher']
            row = dict(workload=work, sid=int(source['sid']), arm=arm,
                       instructions=int(source['instructions']), cycles=int(source['cycles']),
                       ipc=float(source['ipc']), fdip_reference_ipc=fdip[work])
            row.update(speedup_vs_fdip=row['ipc']/fdip[work],
                       speedup_vs_base=row['ipc']/base[work])
            for reference in ('fdip', 'base'):
                row['ipc_gain_vs_' + reference + '_pct'] = 100 * (row['speedup_vs_' + reference] - 1)
            obj_counts = []
            for owner, obj in (('system', wrapper), ('fdip_child', wrapper['prefetchers'][0]),
                               ('pdip', wrapper['prefetchers'][1])):
                c = read_counts(counts, obj['path'])
                check_counts(c, counts, obj['path'])
                obj_counts.append(c)
                for k, value in c.items():
                    row[owner + '_' + k] = value
                row[owner + '_accuracy_pct'] = percent(c['timelyUseful'] + c['lateUseful'], c['accepted'])
                row[owner + '_timely_rate_pct'] = percent(c['timelyUseful'], c['timelyUseful'] + c['lateUseful'])
                row[owner + '_timely_coverage_pct'] = percent(c['timelyEpisodes'], c['demandEpisodes'])
                for metric in ('accuracy_pct', 'timely_rate_pct'):
                    key = owner + '_' + metric
                    if key in source:
                        require(math.isclose(row[key], float(source[key]), abs_tol=1e-9),
                                'prior accepted result mismatch: ' + key)
            system, current_fdip, pdip = obj_counts
            require(system['timelyEpisodes'] == current_fdip['timelyEpisodes'] + pdip['timelyEpisodes'],
                    'timely coverage child sum')
            require(system['demandEpisodes'] == system['timelyEpisodes'] + system['demandMissEpisodes']
                    + system['demandUnknownEpisodes'], 'demand episode closure')
            for side, kinds in (('itb', ('ex',)), ('dtb', ('rd', 'wr'))):
                prefix = cpu['mmu'][side]['path'] + '.'
                for key in tuple(mode + name for mode in kinds for name in ('Accesses', 'Misses')) + (
                        'l2Lookups', 'l2Hits', 'l2Misses', 'walks'):
                    row[side + '_' + key] = int(counts[prefix + key])
                accesses = sum(row[side + '_' + mode + 'Accesses'] for mode in kinds)
                misses = sum(row[side + '_' + mode + 'Misses'] for mode in kinds)
                row[side + '_miss_rate_pct'] = percent(misses, accesses)
            prefix = wrapper['prefetchers'][1]['path'] + '.'
            for key in ('targetAddressOverflows', 'targetAddressOverflowsVaWidth',
                        'targetAddressOverflowsVaPayload', 'targetTranslationRequests',
                        'targetTranslationSuccess', 'targetTranslationFailures',
                        'trainingEvents', 'bufferedTriggerSelected'):
                row[key] = int(counts[prefix + key])
            result.append(row)
            for name in ('config.json', 'stats.txt', 'command.json', 'exit-status.json', 'gem5.log'):
                path = run / name
                artifacts[str(path.relative_to(root))] = sha(path)
    summary = {}
    for arm in ARMS:
        group = [r for r in result if r['arm'] == arm]
        s = {key + '_geomean': geomean([r[key] for r in group])
             for key in ('speedup_vs_fdip', 'speedup_vs_base')}
        for owner in ('pdip', 'system', 'fdip_child'):
            a, t, l, te, de = [sum(r[owner + '_' + k] for r in group)
                              for k in ('accepted', 'timelyUseful', 'lateUseful', 'timelyEpisodes', 'demandEpisodes')]
            s.update({owner + '_accuracy_pct': percent(t+l, a),
                      owner + '_timely_rate_pct': percent(t, t+l),
                      owner + '_timely_coverage_pct': percent(te, de)})
        s['itb_miss_rate_pct'] = percent(sum(r['itb_exMisses'] for r in group),
                                        sum(r['itb_exAccesses'] for r in group))
        summary[arm] = s
    out.mkdir(parents=True)
    with (out / 'per-workload.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(result[0]))
        writer.writeheader(); writer.writerows(result)
    report = {'passed': True, 'completed': 44, 'total': 44,
              'generated_at': datetime.now().astimezone().isoformat(),
              'binary_sha256': validation['binary_sha256'], 'ptw_cache_enabled': False,
              'definitions': {'accuracy': '(timelyUseful+lateUseful)/accepted',
                              'timeliness': 'timelyUseful/(timelyUseful+lateUseful)',
                              'timely_coverage': 'timelyEpisodes/demandEpisodes',
                              'geomean': 'equal-weight geometric mean of 11 IPC ratios',
                              'pooled_rates': 'sum relevant counters before division',
                              'itb': 'shared demand+FDIP+PDIP instruction translation counters'},
              'limitations': ['FDIP-only reference is historical, from a different binary',
                              'All four measured arms include the shared FDIP child',
                              'Rates include speculative demand and ROI censoring',
                              'buffer+encode also changes replacement/confidence/storage layout'],
              'per_arm': summary, 'raw_artifact_sha256': artifacts}
    (out / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
    lines = ['# PTW-off 四组 PDIP 结果（44/44 已验收）',
             '10M warmup / 100M ROI；core1；signed VA displacement v6。',
             '历史 FDIP IPC 只作跨 binary 描述性参考；本轮 base 可作同 binary 分母。',
             'GeoMean 仅对 IPC 比值计算；质量和 TLB 汇总均先求和原始计数再相除。']
    for metric in ('ipc', 'ipc_gain_vs_fdip_pct', 'ipc_gain_vs_base_pct',
                   'pdip_accuracy_pct', 'pdip_timely_rate_pct', 'pdip_timely_coverage_pct',
                   'system_accuracy_pct', 'system_timely_rate_pct', 'system_timely_coverage_pct',
                   'itb_miss_rate_pct'):
        lines += ['', '## ' + metric, '', '| workload | ' + ' | '.join(ARMS) + ' |',
                  '|---|' + '---:|' * len(ARMS)]
        for work in workloads:
            vals = [next(r[metric] for r in result if r['workload'] == work and r['arm'] == arm)
                    for arm in ARMS]
            lines.append('| ' + work + ' | ' + ' | '.join(f'{v:.6f}' for v in vals) + ' |')
        if metric.startswith('ipc_gain_'):
            key = 'speedup_vs_' + ('fdip' if 'fdip' in metric else 'base') + '_geomean'
            vals = [100*(summary[a][key]-1) for a in ARMS]; label = 'GeoMean gain (%)'
        elif metric != 'ipc':
            vals = [summary[a][metric] for a in ARMS]; label = 'Pooled counts (%)'
        else:
            continue
        lines.append('| ' + label + ' | ' + ' | '.join(f'{v:.6f}' for v in vals) + ' |')
    (out / 'per-workload.md').write_text('\n'.join(lines) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [w.replace('benchbase-', '').replace('.no_security_features', '')
              .replace('.dacapo-new', '').replace('.final', '') for w in workloads]
    plots = [('ipc_gain_vs_fdip_pct', 'IPC gain vs archived FDIP (%)', 'ipc-gain'),
             ('pdip_accuracy_pct', 'PDIP accuracy (%)', 'accuracy'),
             ('pdip_timely_rate_pct', 'PDIP timeliness (%)', 'timeliness'),
             ('pdip_timely_coverage_pct', 'PDIP timely demand coverage (%)', 'timely-coverage')]
    for metric, ylabel, filename in plots:
        fig, ax = plt.subplots(figsize=(14.5, 5.2))
        for i, arm in enumerate(ARMS):
            vals = [next(r[metric] for r in result if r['workload'] == w and r['arm'] == arm)
                    for w in workloads]
            vals += [100*(summary[arm]['speedup_vs_fdip_geomean']-1)
                     if filename == 'ipc-gain' else summary[arm][metric]]
            ax.bar([j + (i-1.5)*.19 for j in range(12)], vals, width=.19, label=SHORT[arm],
                   color=('#4c78a8', '#f58518', '#54a24b', '#b279a2')[i])
        ax.set_xticks(range(12), labels + ['GeoMean' if filename == 'ipc-gain' else 'Pooled counts'],
                      rotation=32, ha='right')
        ax.set_ylabel(ylabel)
        if filename == 'ipc-gain':
            ax.axhline(0, color='#444444', linewidth=.7)
            ax.set_title('PTW off; 10M warmup / 100M ROI; historical FDIP uses a different binary')
        else:
            ax.set_ylim(0, 100)
        ax.grid(axis='y', alpha=.2); ax.set_axisbelow(True)
        ax.legend(ncol=4, loc='upper center', bbox_to_anchor=(.5, 1.18), frameon=False)
        fig.tight_layout()
        for ext in ('png', 'pdf'):
            fig.savefig(out / (filename + '.' + ext), dpi=170)
        plt.close(fig)
    print(json.dumps({'passed': True, 'runs': len(result), 'per_arm': summary, 'out': str(out)}, indent=2))


if __name__ == '__main__':
    main()
