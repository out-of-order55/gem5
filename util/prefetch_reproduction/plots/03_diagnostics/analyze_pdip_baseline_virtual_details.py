#!/usr/bin/env python3
"""Describe cache and metadata behavior only after complete matrix acceptance."""
import argparse
import csv
import json
from pathlib import Path
from analyze_pdip_virtual_pair import stats_blocks, require


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    root = p.parse_args().root.resolve()
    accepted = json.loads((root/'analysis/validation.json').read_text())
    require(accepted['accepted'] == accepted['total'] == 22, 'accept every run first')
    manifest = json.loads((root/'manifest.json').read_text())
    rows, metadata, pairs = [], [], {}
    for e in manifest['runs']:
        run = Path(e['run_output'])
        board = json.loads((run/'config.json').read_text())['board']
        h = board['cache_hierarchy']
        core = board['processor']['cores'][1]['core']['path']
        l1, l2 = h['l1icaches'][1]['path'], h['l2caches'][1]['path']
        pf = h['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']
        clock = board['clk_domain']['clock'][0]
        s = stats_blocks(run/'stats.txt')[-1]
        r = dict(workload=e['workload'], arm=e['arm'], cycles=s[core+'.numCycles'],
            l1i_misses=s[l1+'.demandMisses::total'],
            l1i_wait_cycles=s[l1+'.demandAvgMissLatency::total']/clock,
            icache_stall_cycles=s[core+'.fetchStats0.icacheStallCycles'],
            l2_inst_misses=s[l2+'.demandMisses::processor.cores1.core.inst'],
            l2_data_misses=s[l2+'.demandMisses::processor.cores1.core.data'])
        for name in ['accepted','timelyUseful','lateUseful','unused','otherClosed','unknown','pending']:
            r['pdip_'+name] = s[pf+'.prefetchMetricsV2.'+name]
            r['all_'+name] = s[l1+'.prefetcher.prefetchMetricsV2.'+name]
        for owner in ['pdip','all']:
            r[owner+'_accuracy_pct'] = 100*(r[owner+'_timelyUseful']+r[owner+'_lateUseful'])/r[owner+'_accepted'] if r[owner+'_accepted'] else 0
        rows.append(r)
        pairs.setdefault(e['workload'], {})[e['arm']] = r
        if e['arm'] == 'virtual-pdip':
            v, m = pf+'.virtualMetadata.', l2+'.pdipMetadata.'
            d = dict(workload=e['workload'])
            for n in ['reads','hits','misses','writes','evictions','normalPriorityWaits']: d[n] = s[m+n]
            for n in ['directResponses','directHits','directSquashed','directIssued','directPackets','directFills','negativeHits','lookupDropped','fallbacks','retryEnqueued','retryDequeued','retryAtDump','localReplacements','restoreTicks','restores','restoreMisses']: d[n] = s[v+n]
            d['read_hit_pct'] = 100*d['hits']/d['reads']
            d['lookup_drop_pct'] = 100*d['lookupDropped']/d['fallbacks']
            d['response_mean_cycles'] = d['restoreTicks']/(d['restores']+d['restoreMisses'])/clock
            d['squash_pct'] = 100*d['directSquashed']/d['directHits'] if d['directHits'] else 0
            metadata.append(d)
    changes = []
    for workload, pair in pairs.items():
        b, v = pair['pdip'], pair['virtual-pdip']
        d = dict(workload=workload)
        for n in ['l1i_misses','l1i_wait_cycles','icache_stall_cycles','l2_inst_misses','l2_data_misses','pdip_accepted','pdip_timelyUseful','pdip_lateUseful','all_timelyUseful','all_accepted']:
            d[n+'_base'], d[n+'_virtual'] = b[n], v[n]
            d[n+'_change_pct'] = 100*(v[n]/b[n]-1) if b[n] else None
        changes.append(d)
    out = root/'analysis'
    for name, data in [('cache-prefetch.csv',rows),('cache-prefetch-changes.csv',changes),('metadata-details.csv',metadata)]:
        with (out/name).open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(data[0]),lineterminator=chr(10));writer.writeheader();writer.writerows(data)
    keys = ['l1i_misses','l2_inst_misses','l2_data_misses','icache_stall_cycles','pdip_accepted','pdip_timelyUseful','pdip_lateUseful','all_accepted','all_timelyUseful']
    aggregate = {arm:{n:sum(r[n] for r in rows if r['arm']==arm) for n in keys} for arm in ['pdip','virtual-pdip']}
    totals = {n:sum(r[n] for r in metadata) for n in metadata[0] if n!='workload' and not n.endswith('pct') and n!='response_mean_cycles'}
    report=dict(accepted=22,aggregate=aggregate,metadata_totals=totals,limits='Last complete ROI, core1. Metadata latency has ROI boundary effects. normalPriorityWaits counts arbitration deferrals, not CPU stalls. directIssued counts callbacks, not packets; directFills are not useful fills. Accuracy=(timely+late)/accepted; pending remains in denominator. This is a joint configuration comparison.')
    (out/'detail-validation.json').write_text(json.dumps(report,indent=2)+chr(10))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels=[r['workload'].replace('benchbase-','').replace('.no_security_features','').replace('.dacapo-new','').replace('.final','') for r in changes]
    fig,axes=plt.subplots(2,2,figsize=(13,8))
    for ax,key,title in zip(axes.flat,['l1i_misses_change_pct','icache_stall_cycles_change_pct','l2_inst_misses_change_pct','all_timelyUseful_change_pct'],['L1I demand misses (%)','I-cache stall cycles (%)','CPU instruction L2 misses (%)','FDIP+PDIP timely useful (%)']):
        ax.bar(labels,[r[key] for r in changes]);ax.axhline(0,color='black',linewidth=.6);ax.set_title(title);ax.tick_params(axis='x',labelrotation=55,labelsize=8)
    fig.suptitle(f"Virtual configuration vs baseline PDIP; {manifest['warmup'] / 1000000:g}M warmup + {manifest['measurement'] / 1000000:g}M ROI");fig.tight_layout()
    for ext in ['png','pdf']:fig.savefig(out/('diagnostics.'+ext),dpi=160)
    plt.close(fig)
    print(json.dumps(report,indent=2))
    for r in changes:print(r['workload'],{k:round(v,3) if isinstance(v,float) else v for k,v in r.items() if k.endswith('change_pct')})
    for r in metadata:print(r['workload'],'metadata',{k:round(r[k],3) for k in ['read_hit_pct','response_mean_cycles','lookup_drop_pct','squash_pct','directFills','writes']})


if __name__ == '__main__':
    main()
