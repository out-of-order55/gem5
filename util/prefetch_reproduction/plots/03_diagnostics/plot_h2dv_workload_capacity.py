#!/usr/bin/env python3
"""Plot measured workload-dependent H2DV fixed geometry and backing capacity."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path
from h2dv_ducb_metrics import digest


def write_csv(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader(); w.writerows(rows)


def short(name):
    label = name.removeprefix('benchbase-').split('.')[0]
    return label.upper() if label in ('tatp', 'tpcc2', 'ycsb') else label.capitalize()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fixed-registry', type=Path, required=True)
    p.add_argument('--base-registry', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args(); assert not a.out.exists()
    fixed = json.loads(a.fixed_registry.read_text()); base = json.loads(a.base_registry.read_text())
    assert fixed['status'] == base['status'] == 'validated'
    assert fixed['binary_sha256'] == base['binary_sha256']
    archive = Path(fixed['experiment_root']); accepted = json.loads(Path(fixed['acceptance']).read_text())
    assert accepted['passed'] and accepted['completed'] == accepted['total'] == 352
    csv_path = Path(fixed['csv'])
    assert digest(csv_path) == accepted['artifact_sha256'][str(csv_path.relative_to(archive))]
    assert digest(Path(base['csv']['pdip'])) == base['baseline_csv_sha256']
    grid = list(csv.DictReader(csv_path.open())); assert len(grid) == 341
    names = list(dict.fromkeys(r['workload'] for r in grid)); assert len(names) == 11
    bases = {r['workload']:r['ipc'] for r in base['runs']}
    rows, best = [], []
    for name in names:
        candidates = [r for r in grid if r['workload'] == name]; assert len(candidates) == 31
        for r in candidates:
            ratio = float(r['ipc'])/bases[name]
            assert math.isclose(ratio, float(r['speedup_vs_pdip']), rel_tol=1e-12)
            rows.append(dict(workload=name, configuration=r['configuration'], sets=int(r['sets']), ways=int(r['ways']),
                backing_bytes=int(r['backing_bytes']), backing_KiB=int(r['backing_bytes'])/1024,
                ipc=float(r['ipc']), base_pdip_ipc=bases[name], ipc_ratio=ratio, ipc_change_pct=100*(ratio-1)))
        best.append(max(rows[-31:], key=lambda r:r['ipc']))
    geo = math.exp(sum(math.log(r['ipc_ratio']) for r in best)/11)
    a.out.mkdir(parents=True)
    write_csv(a.out/'all-fixed-points.csv', rows); write_csv(a.out/'best-per-workload.csv', best)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    import numpy as np
    plt.rcParams.update({'font.size':10, 'axes.spines.top':False, 'axes.spines.right':False,
        'pdf.fonttype':42, 'savefig.facecolor':'white'})
    colors = dict(zip((4,6,8,12,16,18), ('#4477AA','#228833','#66CCEE','#AA3377','#CCBB44','#EE6677')))
    fig, (ax, gain) = plt.subplots(2, 1, figsize=(15,8.5), layout='constrained', gridspec_kw={'height_ratios':[1.3,1]})
    x = np.arange(11)
    bars = ax.bar(x, [r['backing_KiB'] for r in best], color=[colors[r['ways']] for r in best], width=.66)
    for bar,r in zip(bars,best):
        ax.text(bar.get_x()+bar.get_width()/2,bar.get_height()+2,
            f"{r['configuration']}\n{r['backing_KiB']:.2f} KiB", ha='center', va='bottom', fontsize=9)
    ax.set_xticks(x, [short(n) for n in names]); ax.set_ylim(0,165)
    ax.set_ylabel('L2 backing reservation (KiB)')
    ax.set_title('Different workloads select different fixed geometries and capacities', loc='left', weight='bold', fontsize=15)
    ax.grid(axis='y', alpha=.18); ax.set_axisbelow(True)
    ax.legend(handles=[Line2D([0],[0],marker='s',color='none',markerfacecolor=colors[w],markersize=9,label=f'W{w}') for w in (4,6,8,12,16,18)],
        ncol=6, loc='upper left', frameon=False, title='Ways (geometry also matters)')
    vals=[r['ipc_change_pct'] for r in best]+[100*(geo-1)]
    bs=gain.bar(np.arange(12),vals,color=['#228833' if v>=0 else '#CC6677' for v in vals[:-1]]+['#4477AA'],width=.66)
    gain.bar_label(bs,fmt='%+.3f%%',padding=4,fontsize=9)
    gain.set_xticks(np.arange(12),[short(n) for n in names]+['GeoMean'])
    gain.set_ylim(-.65,6.5);gain.axhline(0,color='#444444',lw=.8)
    gain.set_ylabel('IPC change vs Base PDIP (%)');gain.grid(axis='y',alpha=.18);gain.set_axisbelow(True)
    gain.set_title('Best measured fixed point of 31 per workload; one SimPoint, no repeated trials', loc='left', fontsize=11)
    fig.supxlabel('Backing only; local table is fixed at 256 entries / 8 ways. Negative bars still lose to Base PDIP.', fontsize=10)
    for ext in ('png','pdf'): fig.savefig(a.out/f'best-capacity-and-speedup.{ext}',dpi=190)
    plt.close(fig)
    fig, axes=plt.subplots(3,4,figsize=(18,11),layout='constrained')
    for ax,name,b in zip(axes.flat,names,best):
        data=[r for r in rows if r['workload']==name]
        for ways in (4,6,8,12,16,18):
            pts=[r for r in data if r['ways']==ways]
            ax.scatter([r['backing_KiB'] for r in pts],[r['ipc_change_pct'] for r in pts],color=colors[ways],s=28,alpha=.85)
        l1=next(r for r in data if r['configuration']=='L1-only')
        ax.scatter([0],[l1['ipc_change_pct']],marker='x',color='#666666',s=45)
        ax.scatter([b['backing_KiB']],[b['ipc_change_pct']],marker='*',s=190,color='#111111',zorder=5)
        ax.set_xscale('symlog',base=2,linthresh=4);ax.set_xticks([0,8,32,128]);ax.set_xticklabels(['0','8','32','128'])
        ax.axhline(0,color='#555555',lw=.7,ls='--');ax.grid(alpha=.15);ax.margins(y=.18)
        ax.set_title(f"{short(name)} | best {b['configuration']}\n{b['backing_KiB']:.2f} KiB, {b['ipc_change_pct']:+.3f}%",fontsize=11)
        ax.set_xlabel('Backing reservation (KiB)');ax.set_ylabel('IPC change vs PDIP (%)')
        if name=='benchbase-sibench':
            anomaly=next(r for r in data if r['configuration']=='S256W12')
            ax.annotate('S256W12 anomaly\nretained; cause unresolved',xy=(anomaly['backing_KiB'],anomaly['ipc_change_pct']),
                xytext=(7,-23),arrowprops={'arrowstyle':'->','color':'#666666'},fontsize=8)
    ax=axes.flat[-1];ax.axis('off')
    handles=[Line2D([0],[0],marker='o',ls='',color=colors[w],label=f'W{w} (5 sets choices)') for w in (4,6,8,12,16,18)]
    handles += [Line2D([0],[0],marker='*',ls='',color='black',markersize=13,label='Best measured fixed point'),Line2D([0],[0],marker='x',ls='',color='#666666',label='L1-only (zero backing)')]
    ax.legend(handles=handles,loc='upper left',frameon=False,fontsize=9,
        ncol=2, columnspacing=.8, handletextpad=.5, labelspacing=.8)
    ax.text(.02,.04,'31 configurations per workload\nLocal table fixed: 256 entries / 8 ways\nSame capacity may have different geometry\nBest measured size is not a minimum requirement\nPanel y-axis scales differ',transform=ax.transAxes,fontsize=9,linespacing=1.5)
    fig.suptitle('Workload-dependent capacity sensitivity | all 341 accepted fixed measurements',fontsize=17,weight='bold')
    for ext in ('png','pdf'):fig.savefig(a.out/f'per-workload-capacity-sensitivity.{ext}',dpi=170)
    plt.close(fig)
    (a.out/'validation.json').write_text(json.dumps(dict(passed=True,points=341,workloads=11,configurations=31,
        baseline_points=11,same_binary=True,binary_sha256=fixed['binary_sha256'],geomean_best_fixed_ratio=geo,
        fixed_registry=str(a.fixed_registry.resolve()),base_registry=str(a.base_registry.resolve()),
        checked_at=datetime.now().astimezone().isoformat(),command_argv=__import__('sys').argv,
        limitations=['One SimPoint per workload; no repetitions or confidence intervals.',
            'Offline per-workload selection; not online controller performance or a single geometry.',
            'Backing reservation excludes the common local table; capacity alone does not specify geometry.',
            'Sibench S256W12 anomaly is retained.']),indent=2)+'\n')
    print(json.dumps(dict(passed=True,output=str(a.out.resolve()),best_geomean_change_pct=100*(geo-1)),indent=2))


if __name__=='__main__':main()
