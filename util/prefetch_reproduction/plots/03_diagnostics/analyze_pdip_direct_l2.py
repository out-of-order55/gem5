#!/usr/bin/env python3
"""Analyze accepted direct-L2 PDIP data against explicitly named references.

No simulation is started. References differ in binary, PTW, address format and
capacity; every comparison is descriptive. Counts pool the eleven fixed ROIs,
without extrapolating their SimPoint weights to complete applications.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

from analyze_pdip_virtual_pair import require, stats_blocks

OUTCOMES = ['accepted', 'timelyUseful', 'lateUseful', 'unused', 'otherClosed', 'unknown', 'pending']
METRICS = OUTCOMES + ['dequeued', 'duplicateDropped', 'timelyEpisodes', 'demandEpisodes',
                     'demandMissEpisodes', 'carryInTimely', 'fillSamples', 'acceptToFillTicks',
                     'readyLeadTicks', 'lateWaitTicks', 'candidates', 'translationStarted',
                     'translationSuccess', 'translationFailed', 'translationPending',
                     'pfqEnqueued', 'pfqDequeued', 'pfqCanceled', 'pfqPending', 'preQueueDropped']
VIRTUAL = ['fallbacks', 'merged', 'restores', 'restoreMisses', 'restoreTicks', 'requestFull',
           'directResponses', 'directHits', 'directMisses', 'directIssued', 'directSquashed',
           'directContextChanged', 'directPackets', 'directFills', 'lookupDropped',
           'negativeHits', 'localReplacements', 'dirtyEvictions', 'writebackBypasses']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def ratio(a, b):
    return a / b if b else math.nan


def quality(r):
    return dict(accuracy_pct=100 * ratio(r['timelyUseful'] + r['lateUseful'], r['accepted']),
                timely_pct=100 * ratio(r['timelyUseful'], r['timelyUseful'] + r['lateUseful']),
                coverage_pct=100 * ratio(r['timelyEpisodes'], r['demandEpisodes']),
                yield_pct=100 * ratio(r['timelyUseful'], r['accepted']),
                ready_lead_cycles=ratio(r['readyLeadCyclesSum'], r['timelyUseful']),
                late_wait_cycles=ratio(r['lateWaitCyclesSum'], r['lateUseful']))


def metadata_rates(r):
    return dict(read_hit_pct=100 * ratio(r['hits'], r['reads']),
                read_latency_cycles=ratio(r['restoreCyclesSum'], r['restores'] + r['restoreMisses']),
                lookup_hit_pct=100 * ratio(r['directHits'], r['directResponses']),
                hit_squash_pct=100 * ratio(r['directSquashed'], r['directHits']),
                priority_wait_cycles_per_read=ratio(r['normalPriorityWaits'], r['reads']),
                reads_per_instruction=ratio(r['reads'], r['instructions']),
                port_bytes_per_instruction=ratio(r['bytes'], r['instructions']))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ['root', 'hierarchical', 'baseline', 'out']:
        p.add_argument('--' + key, type=Path, required=True)
    a = p.parse_args()
    root, hierarchical, baseline = a.root.resolve(), a.hierarchical.resolve(), a.baseline.resolve()
    hier_manifest = json.loads((hierarchical / 'manifest.json').read_text())
    hier_compressed = hier_manifest.get('compressed_event_nobuf', False)
    hier_arm = 'hier_compressed' if hier_compressed else 'hier_raw'
    require(not a.out.exists(), 'choose a new output directory; do not overwrite analysis')
    for parent in [root, hierarchical]:
        v = json.loads((parent / 'analysis/validation.json').read_text())
        require(v['accepted'] == v['total'] == 11 and not v['residual_processes'], 'unaccepted suite')
    manifest = json.loads((root / 'manifest.json').read_text())
    scope = [(e['workload'], str(e['sid'])) for e in manifest['runs']]
    require(len(scope) == len(set(scope)) == 11, 'wrong scope')
    arms = ['fdip', 'base_pdip', hier_arm, 'direct']
    qrows, caches, metadata, evidence, configs = [], [], [], [], []
    for workload, sid in scope:
        for arm in arms:
            parent = root if arm == 'direct' else hierarchical if arm == hier_arm else baseline
            directory = 'virtual-pdip' if arm in ['direct', hier_arm] else 'pdip' if arm == 'base_pdip' else 'fdip'
            run = parent / 'formal' / workload / directory / ('simpoint-' + sid)
            require((run / 'gem5.log').read_text().count('end of SimPoint interval') == 1, 'completion marker')
            board = json.loads((run / 'config.json').read_text())['board']
            h = board['cache_hierarchy']; pf = h['l1icaches'][1]['prefetcher']
            l1, l2 = h['l1icaches'][1]['path'], h['l2caches'][1]['path']
            core = board['processor']['cores'][1]['core']['path']; clock = board['clk_domain']['clock'][0]
            s = stats_blocks(run / 'stats.txt')[-1]
            inst, cycles = s[core + '.thread_0.numInsts'], s[core + '.numCycles']
            require(abs(inst - 100000000) <= 100, 'wrong last ROI')
            owners = [('all', pf['path'])] + [('fdip' if child['type'] == 'FetchDirectedPrefetcher' else 'pdip', child['path']) for child in pf['prefetchers']]
            current = {}
            for owner, path in owners:
                prefix = path + '.prefetchMetricsV2.'
                c = {k: int(s[prefix + k]) for k in METRICS}
                require(c['accepted'] == sum(c[k] for k in OUTCOMES[1:]), 'lifecycle closure')
                require(c['dequeued'] == c['accepted'] + c['duplicateDropped'], 'admission closure')
                r = dict(workload=workload, sid=sid, arm=arm, owner=owner, **c,
                         readyLeadCyclesSum=c['readyLeadTicks'] / clock,
                         lateWaitCyclesSum=c['lateWaitTicks'] / clock)
                r.update(quality(r))
                for field, emitted in [('accuracy_pct', 'accuracy'), ('timely_pct', 'timelyRate'), ('coverage_pct', 'timelyCoverage')]:
                    require(math.isclose(r[field] / 100, s[prefix + emitted], abs_tol=1e-6), 'formula mismatch')
                qrows.append(r); current[owner] = r
            require(all(current['all'][k] == sum(current[o][k] for o in current if o != 'all') for k in OUTCOMES), 'owner sum')
            require(all(current[o]['demandEpisodes'] == current['all']['demandEpisodes'] for o in current), 'shared coverage denominator')
            caches.append(dict(workload=workload, sid=sid, arm=arm, instructions=int(inst), cycles=int(cycles), ipc=inst / cycles,
                               l1i_misses=int(s[l1 + '.demandMisses::total']),
                               l1i_avg_miss_cycles=s[l1 + '.demandAvgMissLatency::total'] / clock,
                               icache_stall_cycles=int(s[core + '.fetchStats0.icacheStallCycles']),
                               l2_inst_misses=int(s[l2 + '.demandMisses::processor.cores1.core.inst']),
                               l2_data_misses=int(s[l2 + '.demandMisses::processor.cores1.core.data'])))
            pdip = next((c for c in pf['prefetchers'] if c['type'] == 'PriorityDirectedPrefetcher'), None)
            cfg = dict(workload=workload, arm=arm, ptw_size=h['mmucaches'][1]['size'] if h.get('mmucaches') else 0,
                       l2_rp=h['l2caches'][1]['replacement_policy']['type'], core_clock_ticks=clock,
                       pdip={k: pdip.get(k) for k in ['source_virtualization', 'local_entries', 'table_sets', 'table_assoc', 'virtual_targets',
                              'source_relative_target_encoding', 'event_trigger_training', 'buffered_trigger_training', 'training_probability']} if pdip else None)
            configs.append(cfg)
            if arm in ['direct', hier_arm]:
                v = pdip['path'] + '.virtualMetadata.'; m = l2 + '.pdipMetadata.'
                d = {k: int(s[m + k]) for k in ['reads', 'hits', 'misses', 'writes', 'bytes', 'evictions', 'normalPriorityWaits', 'capacityRecords', 'serializedRecordBytes']}
                d.update({k: int(s[v + k]) for k in VIRTUAL})
                d.update({k: int(s[pdip['path'] + '.' + k]) for k in ['trainingEvents', 'targetAddressOverflows', 'targetEncodingVictimEvictions']})
                d.update(instructions=int(inst), restoreCyclesSum=d['restoreTicks'] / clock)
                require(d['reads'] == d['hits'] + d['misses'], 'metadata closure')
                require(d['directResponses'] == d['directHits'] + d['directMisses'], 'response closure')
                require(d['directHits'] == d['directIssued'] + d['directSquashed'] + d['directContextChanged'], 'lookup closure')
                if arm == 'direct':
                    require(pdip['local_entries'] == 0 and all(d[k] == 0 for k in ['negativeHits', 'localReplacements', 'dirtyEvictions', 'writebackBypasses']), 'local shortcut')
                    require(s[pdip['path'] + '.tableEntryCapacityAtDump'] == s[pdip['path'] + '.tableEntriesResidentAtDump'] == 0, 'local capacity')
                    require(d['directPackets'] == current['pdip']['dequeued'], 'direct packet source')
                d.update(metadata_rates(d)); metadata.append(dict(workload=workload, sid=sid, arm=arm, **d))
            evidence.append(dict(workload=workload, sid=sid, arm=arm, stats=str(run / 'stats.txt'), stats_sha256=sha(run / 'stats.txt'), config_sha256=sha(run / 'config.json')))
    for arm in arms:
        for owner in ['all', 'fdip', 'pdip']:
            group = [r for r in qrows if r['arm'] == arm and r['owner'] == owner and r['workload'] != 'EventWeighted']
            if not group: continue
            require(len(group) == 11, 'incomplete quality scope')
            c = {k: sum(r[k] for r in group) for k in METRICS + ['readyLeadCyclesSum', 'lateWaitCyclesSum']}
            qrows.append(dict(workload='EventWeighted', sid='', arm=arm, owner=owner, **c, **quality(c)))
    for arm in [hier_arm, 'direct']:
        group = [r for r in metadata if r['arm'] == arm]
        sums = {k: sum(r[k] for r in group) for k in group[0] if k not in ['workload', 'sid', 'arm', 'capacityRecords', 'serializedRecordBytes'] and k not in metadata_rates(group[0])}
        metadata.append(dict(workload='EventWeighted', sid='', arm=arm, **{k: sums.get(k, group[0][k]) for k in group[0] if k not in ['workload', 'sid', 'arm'] and k not in metadata_rates(group[0])}, **metadata_rates(sums)))
    comparisons = []
    for workload, sid in scope:
        c = {arm: next(r for r in caches if r['workload'] == workload and r['arm'] == arm) for arm in arms}
        d = dict(workload=workload, sid=sid, direct_ipc=c['direct']['ipc'])
        for reference in ['fdip', 'base_pdip', hier_arm]:
            d['ipc_vs_' + reference] = c['direct']['ipc'] / c[reference]['ipc']
            for key in ['l1i_misses', 'icache_stall_cycles', 'l2_inst_misses', 'l2_data_misses']:
                d[key + '_change_vs_' + reference + '_pct'] = 100 * (ratio(c['direct'][key], c[reference][key]) - 1)
        comparisons.append(d)
    gm = dict(workload='GeoMean', sid='', direct_ipc='')
    for k in comparisons[0]:
        if k in gm: continue
        gm[k] = math.exp(sum(math.log(r[k]) for r in comparisons) / 11) if k.startswith('ipc_vs_') else ''
    comparisons.append(gm)
    a.out.mkdir(parents=True)
    for name, rows in [('quality', qrows), ('cache', caches), ('metadata', metadata), ('comparisons', comparisons)]:
        save(a.out / (name + '.csv'), rows)
    (a.out / 'evidence.json').write_text(json.dumps(dict(accepted=11, scope=scope, configs=configs, inputs=evidence,
         script_sha256=sha(Path(__file__)), controlled_causality=False,
         interpretation='EventWeighted pools eleven fixed ROIs, not full application SimPoint extrapolation; callback and read cohorts differ; normalPriorityWaits is deferral cycles, not CPU stall cycles.'), indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [w.replace('benchbase-', '').split('.')[0] for w, _ in scope]
    titles = {'fdip': 'Archived FDIP', 'base_pdip': 'Archived PDIP',
              hier_arm: 'Hierarchical ' + ('compressed' if hier_compressed else 'raw') + ' (512 local)',
              'direct': 'Direct L2 compressed (0 local)'}
    def finish(fig, name):
        fig.tight_layout()
        for ext in ['png', 'pdf']: fig.savefig(a.out / (name + '.' + ext), dpi=160)
        plt.close(fig)
    for owner in ['pdip', 'all']:
        fig, axs = plt.subplots(3, 1, figsize=(13, 10), sharex=True)
        for ax, metric in zip(axs, ['accuracy_pct', 'timely_pct', 'coverage_pct']):
            for arm in (arms[1:] if owner == 'pdip' else arms):
                values = [next((r[metric] for r in qrows if r['workload'] == w and r['arm'] == arm and r['owner'] == owner), math.nan) for w, _ in scope]
                ax.plot(range(11), values, marker='o', label=titles[arm])
            ax.set_ylabel(metric); ax.grid(alpha=.2)
        axs[0].legend(fontsize=8); axs[0].set_title(owner + ': cross-version descriptive comparison')
        axs[-1].set_xticks(range(11), labels, rotation=35, ha='right'); finish(fig, 'quality-' + owner)
    fig, axs = plt.subplots(2, 1, figsize=(13, 8), sharex=True)
    for ax, key in zip(axs, ['accepted', 'timelyUseful']):
        for arm in ['base_pdip', hier_arm, 'direct']:
            ax.plot(range(11), [next(r[key] for r in qrows if r['workload'] == w and r['owner'] == 'pdip' and r['arm'] == arm) / 1e6 for w, _ in scope], marker='o', label=titles[arm])
        ax.set_ylabel(key + ' (million)'); ax.grid(alpha=.2)
    axs[0].legend(fontsize=8); axs[-1].set_xticks(range(11), labels, rotation=35, ha='right'); finish(fig, 'pdip-counts')
    fig, axs = plt.subplots(3, 1, figsize=(13, 10), sharex=True)
    for ax, key in zip(axs, ['read_latency_cycles', 'hit_squash_pct', 'reads_per_instruction']):
        for arm in [hier_arm, 'direct']:
            ax.plot(range(11), [next(r[key] for r in metadata if r['workload'] == w and r['arm'] == arm) for w, _ in scope], marker='o', label=titles[arm])
        ax.set_ylabel(key); ax.grid(alpha=.2)
    axs[0].legend(fontsize=8); axs[-1].set_xticks(range(11), labels, rotation=35, ha='right'); finish(fig, 'metadata')
    print(json.dumps(dict(event_weighted=[r for r in qrows if r['workload'] == 'EventWeighted'], metadata_totals=[r for r in metadata if r['workload'] == 'EventWeighted'], comparisons=comparisons), indent=2))


if __name__ == '__main__':
    main()
