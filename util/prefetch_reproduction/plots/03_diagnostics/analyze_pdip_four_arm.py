#!/usr/bin/env python3
"""Compare four complete fixed-point PDIP schemes with explicit metric owners."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from analyze_pdip_virtual_pair import stats_blocks, require

ARMS = ['fdip', 'pdip', 'virtual_on', 'virtual_off']
COUNTERS = ['accepted', 'timelyUseful', 'lateUseful', 'unused', 'otherClosed', 'unknown', 'pending']


def save_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def gm(values):
    return math.exp(sum(math.log(x) for x in values) / len(values))


def short(name):
    return name.replace('benchbase-', '').replace('.no_security_features', '').replace('.dacapo-new', '').replace('.final', '')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--previous', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    args = parser.parse_args()
    root, previous, baseline = args.root.resolve(), args.previous.resolve(), args.baseline.resolve()
    for parent in [root, previous]:
        validation = json.loads((parent / 'analysis/validation.json').read_text())
        require(validation['accepted'] == validation['total'] == 11 and not validation['residual_processes'], 'unaccepted virtual suite')
    manifest = json.loads((root / 'manifest.json').read_text())
    workloads = [(e['workload'], e['sid']) for e in manifest['runs']]
    require(len(workloads) == 11 and len(set(workloads)) == 11, 'wrong scope')
    rows, diagnostics = [], []
    for workload, sid in workloads:
        for arm in ARMS:
            parent = baseline if arm in ['fdip', 'pdip'] else previous if arm == 'virtual_on' else root
            directory_arm = arm if arm in ['fdip', 'pdip'] else 'virtual-pdip'
            run = parent / 'formal' / workload / directory_arm / ('simpoint-' + str(sid))
            require((run / 'gem5.log').read_text().count('end of SimPoint interval') == 1, 'missing completion')
            board = json.loads((run / 'config.json').read_text())['board']
            h = board['cache_hierarchy']
            core = board['processor']['cores'][1]['core']['path']
            l1, l2 = h['l1icaches'][1]['path'], h['l2caches'][1]['path']
            pf = h['l1icaches'][1]['prefetcher']
            stats = stats_blocks(run / 'stats.txt')[-1]
            count, cycles = stats[core + '.thread_0.numInsts'], stats[core + '.numCycles']
            require(abs(count - 100000000) <= 100, 'wrong ROI')
            require(all(cache['replacement_policy']['type'] == 'LRURP' for cache in h['l2caches']), 'not LRU')
            owners = [('all', pf['path'])] + [('fdip' if p['type'] == 'FetchDirectedPrefetcher' else 'pdip', p['path']) for p in pf['prefetchers']]
            outcomes = {}
            for owner, path in owners:
                prefix = path + '.prefetchMetricsV2.'
                c = {key: int(stats[prefix + key]) for key in COUNTERS}
                require(c['accepted'] == sum(c[k] for k in COUNTERS[1:]), 'outcome closure')
                useful = c['timelyUseful'] + c['lateUseful']
                accuracy = useful / c['accepted'] if c['accepted'] else math.nan
                timely = c['timelyUseful'] / useful if useful else math.nan
                for key, value in [('accuracy', accuracy), ('timelyRate', timely)]:
                    require((math.isnan(value) and math.isnan(stats[prefix + key])) or math.isclose(value, stats[prefix + key], abs_tol=1e-6), 'formula mismatch')
                row = dict(workload=workload, sid=sid, arm=arm, owner=owner, instructions=int(count), cycles=int(cycles), ipc=count / cycles,
                           **c, accuracy_pct=100 * accuracy, timely_pct=100 * timely, stats_path=str(run / 'stats.txt'), stat_prefix=prefix)
                rows.append(row)
                outcomes[owner] = row
            require(all(outcomes['all'][k] == sum(outcomes[o][k] for o in outcomes if o != 'all') for k in COUNTERS), 'owner sum mismatch')
            clock = board['clk_domain']['clock'][0]
            d = dict(workload=workload, sid=sid, arm=arm, cycles=int(cycles),
                     l1i_misses=int(stats[l1 + '.demandMisses::total']),
                     l1i_avg_miss_cycles=stats[l1 + '.demandAvgMissLatency::total'] / clock,
                     icache_stall_cycles=int(stats[core + '.fetchStats0.icacheStallCycles']),
                     l2_misses=int(stats[l2 + '.demandMisses::total']),
                     l2_inst_misses=int(stats[l2 + '.demandMisses::processor.cores1.core.inst']),
                     l2_data_misses=int(stats[l2 + '.demandMisses::processor.cores1.core.data']),
                     l2_inst_miss_ticks=int(stats[l2 + '.demandMissLatency::processor.cores1.core.inst']),
                     l2_data_miss_ticks=int(stats[l2 + '.demandMissLatency::processor.cores1.core.data']))
            if arm.startswith('virtual'):
                pdip = pf['prefetchers'][1]['path']
                for key in ['reads', 'hits', 'misses', 'writes', 'evictions', 'normalPriorityWaits', 'bytes', 'serializedRecordBytes', 'capacityRecords', 'reservedBytes']:
                    d['metadata_' + key] = int(stats[l2 + '.pdipMetadata.' + key])
                for key in ['fallbacks', 'merged', 'localReplacements', 'restores', 'restoreMisses', 'restoreTicks', 'directHits', 'directIssued', 'directSquashed', 'directPackets', 'directFills', 'lookupDropped', 'negativeHits']:
                    d[key] = int(stats[pdip + '.virtualMetadata.' + key])
                d['trainingEvents'] = int(stats[pdip + '.trainingEvents'])
            diagnostics.append(d)
    lookup = {(r['workload'], r['arm'], r['owner']): r for r in rows}
    performance = []
    for workload, sid in workloads:
        p = {a: lookup[workload, a, 'all']['ipc'] for a in ARMS}
        performance.append(dict(workload=workload, sid=sid, **{a + '_ipc': p[a] for a in ARMS},
                                pdip_vs_fdip=p['pdip'] / p['fdip'], on_vs_fdip=p['virtual_on'] / p['fdip'],
                                off_vs_fdip=p['virtual_off'] / p['fdip'], off_vs_pdip=p['virtual_off'] / p['pdip'],
                                off_vs_on=p['virtual_off'] / p['virtual_on']))
    ratio_keys = ['pdip_vs_fdip', 'on_vs_fdip', 'off_vs_fdip', 'off_vs_pdip', 'off_vs_on']
    performance.append(dict(workload='GeoMean', sid='', **{a + '_ipc': '' for a in ARMS},
                            **{k: gm([r[k] for r in performance]) for k in ratio_keys}))
    for arm in ARMS:
        for owner in ['all', 'fdip', 'pdip']:
            group = [r for r in rows if r['arm'] == arm and r['owner'] == owner]
            if not group:
                continue
            require(len(group) == 11, 'incomplete owner')
            c = {k: sum(r[k] for r in group) for k in COUNTERS}
            useful = c['timelyUseful'] + c['lateUseful']
            total = dict(workload='EventWeighted', sid='', arm=arm, owner=owner,
                         instructions=sum(r['instructions'] for r in group), cycles=sum(r['cycles'] for r in group), ipc='',
                         **c, accuracy_pct=100 * useful / c['accepted'] if c['accepted'] else math.nan,
                         timely_pct=100 * c['timelyUseful'] / useful if useful else math.nan, stats_path='', stat_prefix='')
            rows.append(total)
            lookup['EventWeighted', arm, owner] = total
    diagnostic_keys = sorted(set().union(*(set(r) for r in diagnostics)))
    diagnostics = [{k: r.get(k, '') for k in diagnostic_keys} for r in diagnostics]
    changes = []
    for workload, sid in workloads:
        on = next(r for r in diagnostics if r['workload'] == workload and r['arm'] == 'virtual_on')
        off = next(r for r in diagnostics if r['workload'] == workload and r['arm'] == 'virtual_off')
        d = dict(workload=workload, sid=sid)
        for k in diagnostic_keys:
            if k in ['workload', 'sid', 'arm']:
                continue
            d[k + '_on'], d[k + '_off'] = on[k], off[k]
            d[k + '_change_pct'] = 100 * (off[k] / on[k] - 1) if on[k] else math.nan
        for owner in ['all', 'pdip']:
            for key in COUNTERS:
                onv, offv = lookup[workload, 'virtual_on', owner][key], lookup[workload, 'virtual_off', owner][key]
                d[owner + '_' + key + '_on'], d[owner + '_' + key + '_off'] = onv, offv
                d[owner + '_' + key + '_change_pct'] = 100 * (offv / onv - 1) if onv else math.nan
        changes.append(d)
    out = root / 'analysis/four-arm'
    out.mkdir(exist_ok=True)
    save_csv(out / 'performance.csv', performance)
    save_csv(out / 'outcomes.csv', rows)
    save_csv(out / 'cache-metadata.csv', diagnostics)
    save_csv(out / 'off-vs-on-details.csv', changes)
    tables = ['### Four-arm IPC', '', '| Workload | FDIP | PDIP | Virtual on/on | Virtual off/off | Off/FDIP | Off/PDIP | Off/On |',
              '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for r in performance:
        values = [f'{r[a + "_ipc"]:.6f}' if r[a + '_ipc'] != '' else '—' for a in ARMS]
        tables.append('| ' + ' | '.join([short(r['workload'])] + values + [f'{100 * (r[k] - 1):+.2f}%' for k in ['off_vs_fdip', 'off_vs_pdip', 'off_vs_on']]) + ' |')
    for scope in ['all', 'primary']:
        tables += ['', '### ' + scope + ' accuracy / timeliness (%)', '', '| Workload | FDIP | PDIP | Virtual on/on | Virtual off/off |', '| --- | ---: | ---: | ---: | ---: |']
        for workload in [w for w, _ in workloads] + ['EventWeighted']:
            values = []
            for arm in ARMS:
                owner = 'all' if scope == 'all' else ('fdip' if arm == 'fdip' else 'pdip')
                r = lookup[workload, arm, owner]
                values.append(f'{r["accuracy_pct"]:.2f} / {r["timely_pct"]:.2f}')
            tables.append('| ' + ' | '.join([short(workload)] + values) + ' |')
    (out / 'tables.md').write_text('\n'.join(tables) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [short(w) for w, _ in workloads]
    fig, ax = plt.subplots(figsize=(14, 5))
    for i, arm in enumerate(ARMS):
        vals = [lookup[w, arm, 'all']['ipc'] / lookup[w, 'fdip', 'all']['ipc'] for w, _ in workloads]
        vals.append(gm(vals))
        ax.bar([j + (i - 1.5) * .2 for j in range(12)], vals, .2, label=arm)
    ax.set_xticks(range(12), labels + ['GeoMean'], rotation=40, ha='right')
    ax.set_ylabel('IPC / archived FDIP IPC'); ax.axhline(1, color='black', linewidth=.6); ax.legend()
    ax.set_title('10M warmup +100M ROI; cross-version full-scheme comparison')
    fig.tight_layout()
    for ext in ['png', 'pdf']:
        fig.savefig(out / ('performance.' + ext), dpi=160)
    plt.close(fig)
    for scope in ['all', 'primary']:
        fig, axes = plt.subplots(2, 1, figsize=(14, 8), sharex=True)
        for ax, key in zip(axes, ['accuracy_pct', 'timely_pct']):
            for i, arm in enumerate(ARMS):
                owner = 'all' if scope == 'all' else ('fdip' if arm == 'fdip' else 'pdip')
                vals = [lookup[w, arm, owner][key] for w in [w for w, _ in workloads] + ['EventWeighted']]
                ax.bar([j + (i - 1.5) * .2 for j in range(12)], vals, .2, label=arm)
            ax.set_ylabel(key.replace('_pct', '') + ' (%)'); ax.set_ylim(0, 105)
        axes[0].legend(); axes[1].set_xticks(range(12), labels + ['Event weighted'], rotation=40, ha='right')
        fig.suptitle(scope + ' owner outcomes; cross-version binary/PTW/training/layout differences')
        fig.tight_layout()
        for ext in ['png', 'pdf']:
            fig.savefig(out / ('quality-' + scope + '.' + ext), dpi=160)
        plt.close(fig)
    totals = {arm: {k: sum(r[k] for r in diagnostics if r['arm'] == arm) for k in
               ['cycles', 'l1i_misses', 'icache_stall_cycles', 'l2_misses', 'l2_inst_misses', 'l2_data_misses']} for arm in ARMS}
    report = dict(passed=True, runs=44, workloads=11, ratios=performance[-1], cache_totals=totals,
                  outcome_totals=[r for r in rows if r['workload'] == 'EventWeighted'],
                  analyzer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  limits='Cross-version description. Buffer/training, raw layout, backing slots and binary change together. Total L2 demand includes upstream prefetch ReadReq. normalPriorityWaits is arbitration deferrals, not CPU stalls. Owner labels alone do not establish causal benefit.')
    (out / 'validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print('\n'.join(tables))
    print(json.dumps(dict(ratios=performance[-1], cache_totals=totals), indent=2))


if __name__ == '__main__':
    main()
