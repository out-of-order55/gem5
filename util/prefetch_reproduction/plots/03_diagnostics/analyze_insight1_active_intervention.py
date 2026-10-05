#!/usr/bin/env python3
"""Validate all 77 runs before producing normalized metrics or figures."""
from __future__ import annotations
import argparse
import csv
import math
from pathlib import Path
from active_seven_key_common import COUNTERS, WORKLOADS, load_points, validate_run, validate_provenance
from pdip_baseline import ARMS, KEY_DEFINITIONS
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

VARIANTS = tuple((directory, label, mode, (directory,)) for directory,label,mode in ARMS)
METRICS = ('numCycles', 'committedInstructions', *COUNTERS)
PAIRS = (('T0C','baseline'), ('T1a','baseline'), ('T1b','baseline'),
         ('T1','T1a'), ('T1','T1b'), ('T2','T1'), ('T3','T2'))


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ('variant','workload'), lineterminator='\n')
        writer.writeheader(); writer.writerows(rows)


def collect(root, points, warmup=10_000_000, measurement=100_000_000):
    rows = []
    for directory,label,mode in ARMS:
        for workload in WORKLOADS:
            sid = points[workload]
            run = root / directory / workload / 'pdip' / f'simpoint-{sid}'
            values = validate_run(run,mode,sid,warmup=warmup,measurement=measurement)
            rows.append({'variant':label,'key_mode':mode,'variant_dir':directory,
                         'workload':workload,'simpoint':sid,'path':str(run),**values})
    if len(rows) != 77:
        raise ValueError('require full 77/77 matrix')
    return rows, []


def geomean(values):
    if not values or any(not math.isfinite(v) or v<=0 for v in values):
        raise ValueError('GeoMean requires positive finite IPC ratios')
    return math.exp(sum(math.log(v) for v in values)/len(values))


def fraction(numerator, denominator):
    return numerator/denominator if denominator else 'N/A'


def outcome_rows(rows):
    result=[]
    for r in rows:
        used=r['admissionTimelyUsefulPrefetches']+r['admissionLatePrefetches']
        pending=r['pdipOutstandingInflight']+r['pdipResidentUnconsumed']
        result.append({**r, 'window_observed_accuracy':fraction(used,r['pdipAccepted']),
                       'timely_rate':fraction(r['admissionTimelyUsefulPrefetches'],used),
                       'end_pending_fraction':fraction(pending,r['pdipAccepted']),
                       'aux_pfUseful_over_pfIssued':fraction(r['pfUseful'],r['pfIssued'])})
    return result


def make_comparison(rows):
    by={(r['variant'],r['workload']):r for r in rows}
    result=[]
    for directory,label,mode in ARMS:
        ratios=[]
        for workload in WORKLOADS:
            row=by[label,workload];base=by['baseline',workload]
            ratio=row['ipc']/base['ipc'];ratios.append(ratio)
            result.append({'variant':label,'key_mode':mode,'workload':workload,
                           'ipc':row['ipc'],'ipc_ratio_vs_baseline':ratio,
                           'speedup_pct':100*(ratio-1),
                           'fec_stall_cycle_ratio_vs_baseline':fraction(row['fecDecodeStallCycles'],base['fecDecodeStallCycles'])})
        geo=geomean(ratios)
        result.append({'variant':label,'key_mode':mode,'workload':'GeoMean','ipc':'N/A',
                       'ipc_ratio_vs_baseline':geo,'speedup_pct':100*(geo-1),
                       'fec_stall_cycle_ratio_vs_baseline':'N/A'})
    return result


def incremental_rows(rows):
    by={(r['variant'],r['workload']):r for r in rows};output=[]
    for child,parent in PAIRS:
        pairs=[]
        for workload in WORKLOADS:
            ratio=by[child,workload]['ipc']/by[parent,workload]['ipc']
            pairs.append({'comparison':f'{child} vs {parent}','workload':workload,
                          'ipc_ratio':ratio,'ipc_gain_pct':100*(ratio-1)})
        geo=geomean([r['ipc_ratio'] for r in pairs])
        output.extend(pairs)
        output.append({'comparison':f'{child} vs {parent}','workload':'GeoMean',
                       'ipc_ratio':geo,'ipc_gain_pct':100*(geo-1)})
    return output


def save(fig,path):
    fig.savefig(path.with_suffix('.png'),dpi=200)
    fig.savefig(path.with_suffix('.pdf'));plt.close(fig)


def bars(axis,rows,field,workloads,labels,annotate=False):
    width=0.84/len(labels)
    for i,label in enumerate(labels):
        values=[next(r[field] for r in rows if r['variant']==label and r['workload']==w) for w in workloads]
        numbers=[math.nan if v=='N/A' else v for v in values]
        artists=axis.bar([x+(i-(len(labels)-1)/2)*width for x in range(len(workloads))],numbers,
                         width=width,label=f'{label}: {KEY_DEFINITIONS[label]}' if annotate else label)
        if annotate:
            axis.bar_label(artists,labels=[f'{v:.2f}' for v in numbers],fontsize=6,rotation=90,padding=2)
    axis.set_xticks(range(len(workloads)),workloads,rotation=40,ha='right',fontsize=8)
    axis.grid(axis='y',alpha=.2);axis.set_axisbelow(True)
    axis.spines[['top','right']].set_visible(False)


def plots(out,rows,comparisons,outcomes):
    labels=[a[1] for a in ARMS]
    fig,ax=plt.subplots(figsize=(21,7))
    bars(ax,comparisons,'speedup_pct',[*WORKLOADS,'GeoMean'],labels[1:],True)
    ax.axhline(0,color='black',linewidth=.8);ax.set_ylabel('Speedup vs unified-trigger baseline (%)')
    ax.legend(frameon=False,ncol=3,fontsize=8);ax.margins(y=.25);fig.tight_layout()
    save(fig,out/'active-seven-key-speedup')
    fig,axes=plt.subplots(3,1,figsize=(20,15),constrained_layout=True)
    for ax,field,title in zip(axes,('window_observed_accuracy','timely_rate','end_pending_fraction'),
                             ('Window observed accuracy: used / accepted','Timely / (timely + late)','End pending / accepted')):
        bars(ax,outcomes,field,WORKLOADS,labels);ax.set_title(title+'; undefined denominators = N/A');ax.set_ylim(0,1.08)
    axes[0].legend(frameon=False,ncol=7);save(fig,out/'active-seven-key-accuracy-timeliness')
    fig,ax=plt.subplots(figsize=(20,6));bars(ax,rows,'fecDecodeStallCycles',WORKLOADS,labels)
    ax.set_ylabel('FEC decode stall cycles');ax.legend(frameon=False,ncol=7);fig.tight_layout()
    save(fig,out/'active-seven-key-fec-stall')
    fig,axes=plt.subplots(4,2,figsize=(22,20),constrained_layout=True)
    for ax,field in zip(axes.flat,('tableLookups','predictorHits','tableInsertions','tableReplacements',
                                 'pdipQueueIssued','pdipAccepted','admissionLiveDuplicateTargetReferences','admissionUniqueLiveTargets')):
        bars(ax,rows,field,WORKLOADS,labels);ax.set_title(field)
    axes[0,0].legend(frameon=False,ncol=7);save(fig,out/'active-seven-key-table-pressure')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True);parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--quick-points',type=Path,required=True)
    parser.add_argument('--warmup-insts',type=int,default=10_000_000)
    parser.add_argument('--measurement-insts',type=int,default=100_000_000)
    parser.add_argument('--allow-missing-db',action='store_true')
    args=parser.parse_args()
    validate_provenance(args.root.parent)
    rows,_=collect(args.root,load_points(args.quick_points),args.warmup_insts,args.measurement_insts)
    args.out.mkdir(parents=True,exist_ok=True)
    comparisons=make_comparison(rows);outcomes=outcome_rows(rows)
    write_csv(args.out/'active-seven-key-per-workload.csv',rows)
    write_csv(args.out/'active-seven-key-comparison.csv',comparisons)
    write_csv(args.out/'active-seven-key-outcomes.csv',outcomes)
    write_csv(args.out/'active-seven-key-table-pressure.csv',rows)
    write_csv(args.out/'active-seven-key-increments.csv',incremental_rows(rows))
    totals=[{'variant':label,'key_mode':mode,**{metric:sum(r[metric] for r in rows if r['variant']==label)
            for metric in METRICS if metric!='admissionMaxTriggersPerLiveTarget'}} for _,label,mode in ARMS]
    write_csv(args.out/'active-seven-key-counter-totals.csv',totals)
    plots(args.out,rows,comparisons,outcomes)
    print('validated_runs=77 workloads=11 variants=7')
    return 0


if __name__=='__main__':
    raise SystemExit(main())
