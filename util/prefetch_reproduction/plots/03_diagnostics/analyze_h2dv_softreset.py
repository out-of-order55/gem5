#!/usr/bin/env python3
"""Audit soft-reset runs and compare independently complete profiles offline."""
import argparse
from datetime import datetime
import csv
import json
import math
from pathlib import Path
import sys

from h2dv_ducb_metrics import digest, read_metrics
from h2dv_trace import connect, read_summary, read_windows
from analyze_h2dv_ducb import residual

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '05_smoke_setup'))
from validate_h2dv_hierarchical import validate


def write_csv(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def geometry(arm):
    return f'S{(64,128,256,512,1024)[arm // 3]}W{(6,12,18)[arm % 3]}'


def label(name):
    s = name.removeprefix('benchbase-').split('.')[0]
    return s.upper() if s in ('tatp', 'tpcc2', 'ycsb') else s.capitalize()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--base-registry', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    root = a.experiment.resolve()
    assert not a.out.exists(), 'Use a new output directory'
    assert not residual(root), 'Runner or gem5 processes still running'
    expected = ['I5-stable50', 'I5-stable100', 'I7-stable50', 'I7-stable100']
    base = json.loads(a.base_registry.read_text())
    assert base['status'] == 'validated'
    assert digest(Path(base['csv']['pdip'])) == base['baseline_csv_sha256']
    bases = {r['workload']: r['ipc'] for r in base['runs']}
    audit, rows, stages, local = {}, [], [], []
    traces, names = {}, None
    for profile in expected:
        directory = root / profile
        if not directory.exists():
            audit[profile] = dict(present=False, completed=0, total=11)
            continue
        manifest = json.loads((directory / 'manifest.json').read_text())
        status = json.loads((directory / 'status.json').read_text())
        assert digest(directory / 'binary/gem5.fast') == manifest['binary_sha256']
        if names is None:
            names = manifest['workloads']
        assert manifest['workloads'] == names and len(names) == 11
        results = {}
        for name in names:
            matches = list((directory / name).glob('online-hierarchical/*/simpoint-*'))
            assert len(matches) == 1
            run = matches[0]
            # The recorded scheduler status is preserved. Completion is checked
            # from the simulator marker, ROI, DB and controller replay directly.
            checked = validate(run, 10_000_000, 100_000_000, min_rounds=1)
            metrics = read_metrics(run, 10_000_000, 100_000_000)
            cfg = json.loads((run / 'config.json').read_text())['board']['h2dv_bandit']
            assert cfg['gamma'] == manifest['gamma']
            assert cfg['exploration'] == manifest['exploration']
            assert cfg['hierarchical_soft_reset_epochs'] == manifest['soft_reset_epochs']
            assert digest(directory / name / 'binary/gem5.fast') == manifest['binary_sha256']
            windows, summary = read_windows(run), read_summary(run)
            with connect(run) as con:
                updates = {r['window']: dict(r) for r in con.execute('SELECT * FROM hierarchy_updates')}
            merged = [dict(w, **{k: v for k, v in updates[w['window']].items() if k != 'window'})
                      for w in windows]
            traces[profile, name] = merged
            initial = next(r['locked_arm'] for r in merged if r['stage'] == 2 and r['next_stage'] == 3)
            stable = [r for r in merged if r['stage'] == 3]
            longest = current = 1
            for prev, now in zip(windows, windows[1:]):
                current = current + 1 if prev['arm'] == now['arm'] else 1
                longest = max(longest, current)
            excluded_cycles = summary['excluded_delta'][7]
            row = dict(profile=profile, workload=name, ipc=metrics['ipc'],
                archived_base_pdip_ipc=bases[name],
                descriptive_ipc_change_vs_archived_base_pct=100 * (metrics['ipc'] / bases[name] - 1),
                same_binary_as_archived_base=manifest['binary_sha256'] == base['binary_sha256'],
                windows=len(windows), switches=summary['switches'],
                completed_refinements=summary['hierarchy']['completed_refinements'],
                initial_locked_configuration=geometry(initial),
                final_incumbent_configuration=geometry(summary['hierarchy']['locked_arm']),
                final_active_configuration=geometry(windows[-1]['next_arm']),
                final_stage=summary['hierarchy']['stage'],
                stable_windows=len(stable), stable_window_pct=100 * len(stable) / len(windows),
                longest_same_arm_windows=longest,
                stable_scored_ipc=sum(r['instructions'] for r in stable) / sum(r['cpu_cycles'] for r in stable),
                switch_excluded_cycle_pct=100 * excluded_cycles / metrics['cpu_cycles'],
                reward_saturated_windows=sum(r['reward'] == 1 for r in merged),
                violations=summary['violations'],
                stats_sha256=metrics['stats_sha256'], config_sha256=metrics['config_sha256'])
            rows.append(row)
            for stage in range(5):
                selected = [r for r in merged if r['stage'] == stage]
                cycles = sum(r['cpu_cycles'] for r in selected)
                stages.append(dict(profile=profile, workload=name, stage=stage,
                    windows=len(selected), instructions=sum(r['instructions'] for r in selected),
                    cycles=cycles,
                    pooled_ipc=sum(r['instructions'] for r in selected)/cycles if cycles else None,
                    saturated_rewards=sum(r['reward'] == 1 for r in selected),
                    violations=sum(r['violation'] for r in selected)))
            refinement = 0
            for r in merged:
                if r['stage'] != 4:
                    continue
                if r['stage_epochs'] == 0:
                    refinement += 1
                local.append(dict(profile=profile, workload=name, refinement=refinement,
                    window=r['window'], configuration=geometry(r['arm']), ipc=r['ipc'],
                    reward=r['reward'], violation=r['violation'],
                    completed=r['next_stage'] == 3,
                    winning_configuration=geometry(r['locked_arm']) if r['next_stage'] == 3 else None))
            exit_path = run / 'exit-status.json'
            if exit_path.exists():
                exit_record = json.loads(exit_path.read_text())
                assert exit_record['complete'] and exit_record['returncode'] == 0
            results[name] = dict(**checked, run=str(run),
                runner_exit_record_present=exit_path.exists(),
                artifacts_last_updated=datetime.fromtimestamp(
                    max((run / 'stats.txt').stat().st_mtime, (run / 'gem5.log').stat().st_mtime)
                ).astimezone().isoformat())
        audit[profile] = dict(present=True, independently_validated=True,
            completed=len(results), total=11, binary_sha256=manifest['binary_sha256'],
            original_runner_status=status, workloads=results,
            latest_artifact_update=max(r['artifacts_last_updated'] for r in results.values()))
    # Aggregate only two independently complete 11-workload profiles. The
    # requested four-profile matrix remains incomplete while I7 is absent.
    assert all(audit[p].get('independently_validated') for p in expected[:2])
    assert audit[expected[0]]['binary_sha256'] == audit[expected[1]]['binary_sha256']
    comparisons = []
    for name in names:
        left, right = [next(r for r in rows if r['profile'] == p and r['workload'] == name)
                       for p in expected[:2]]
        # All measured history before the first soft reset must match exactly.
        # At epoch 77, stable50 enters LocalRefine while stable100 stays Locked.
        assert traces[expected[0], name][:76] == traces[expected[1], name][:76]
        comparisons.append(dict(workload=name, ipc50=left['ipc'], ipc100=right['ipc'],
            ipc_ratio_100_vs_50=right['ipc']/left['ipc'],
            ipc_change_100_vs_50_pct=100*(right['ipc']/left['ipc']-1)))
    geo = math.exp(sum(math.log(r['ipc_ratio_100_vs_50']) for r in comparisons)/len(names))
    matrix_complete = all(audit[p].get('independently_validated', False) for p in expected)
    a.out.mkdir(parents=True)
    write_csv(a.out / 'per-workload.csv', rows)
    write_csv(a.out / 'matched-100-vs-50.csv', comparisons)
    write_csv(a.out / 'stage-metrics.csv', stages)
    write_csv(a.out / 'local-refinement-windows.csv', local)
    (a.out / 'validation.json').write_text(json.dumps(dict(
        checked_at=datetime.now().astimezone().isoformat(), experiment=str(root),
        requested_matrix_complete=matrix_complete,
        requested_runs=44, independently_validated_runs=len(rows), residual_processes=[],
        profiles=audit, complete_I5_matched_geomean_ratio_100_vs_50=geo,
        archived_base_registry=str(a.base_registry.resolve()),
        archived_base_comparison='Descriptive cross-binary reference only; no aggregate normalized to it.',
        limitations=['Two I7 profiles are absent; no four-profile aggregate.',
            'Two I5-stable100 scheduler exit records are absent; raw artifacts independently pass.',
            'No same-binary Base PDIP or fixed matrix is included in this experiment.',
            'External workload paths are frozen in commands but input content hashes are not recorded.',
            'One SimPoint per workload and one trial per profile.',
            'Stage-specific IPCs cover different instruction intervals and are not causal speedups.'],
        command_argv=sys.argv),indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    plt.rcParams.update({'pdf.fonttype':42,'font.size':10,'axes.spines.top':False,
                         'axes.spines.right':False})
    fig, axes = plt.subplots(2,2,figsize=(18,10),layout='constrained')
    x = np.arange(len(names))
    colors = ['#4477AA','#EE7733']
    for ax, key, title in zip((axes[0,0],axes[1,0],axes[1,1]),
            ('ipc','switches','completed_refinements'),
            ('Whole 100M ROI IPC (10M warmup excluded)',
             'All reconfigurations, including final partial tail', 'Completed local refinement sweeps')):
        for i,p in enumerate(expected[:2]):
            values = [next(r[key] for r in rows if r['profile']==p and r['workload']==n) for n in names]
            ax.bar(x+(i-.5)*.38,values,.38,label=p,color=colors[i])
        ax.set_xticks(x,[label(n) for n in names],rotation=35,ha='right')
        ax.set_title(title);ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True);ax.legend(frameon=False)
    ax = axes[0,1]
    values = [r['ipc_change_100_vs_50_pct'] for r in comparisons]+[100*(geo-1)]
    bars = ax.bar(np.arange(12),values,color=['#228833' if v>=0 else '#CC6677' for v in values])
    ax.bar_label(bars,fmt='%+.3f%%',fontsize=8,padding=4)
    ax.set_xticks(np.arange(12),[label(n) for n in names]+['GeoMean'],rotation=35,ha='right')
    ax.set_ylim(min(values)-.22,max(values)+.3);ax.axhline(0,color='gray',lw=.8)
    ax.set_title('IPC change: I5-stable100 / I5-stable50 (same binary)')
    ax.set_ylabel('%');ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
    fig.suptitle('H2DV soft reset | both I5 profiles independently complete; I7 not started',fontsize=17)
    for ext in ('png','pdf'):
        fig.savefig(a.out / f'comparison.{ext}',dpi=170)
    plt.close(fig)
    fig, axes = plt.subplots(3,4,figsize=(18,11),layout='constrained')
    for ax,name in zip(axes.flat,names):
        for p,color in zip(expected[:2],colors):
            data=traces[p,name]
            ax.step([r['window'] for r in data],[r['arm'] for r in data],where='post',color=color,
                    lw=1,label=p)
        ax.set_yticks(range(0,15,3),[geometry(i) for i in range(0,15,3)],fontsize=8)
        ax.set_ylim(-.5,14.5);ax.set_xlabel('Completed epoch');ax.set_title(label(name));ax.grid(alpha=.15)
    ax=axes.flat[-1];ax.axis('off')
    from matplotlib.lines import Line2D
    ax.legend(handles=[Line2D([0],[0],color=c,label=p) for p,c in zip(expected[:2],colors)],
              loc='upper left',frameon=False)
    ax.text(0,.25,'Arm index ordered by sets, then W6/W12/W18.\nEach stable interval holds one arm.\nLocal sweeps test incumbent and up to 4 neighbours.\nFinal partial epoch is omitted.',fontsize=10,linespacing=1.7)
    fig.suptitle('Actual geometry over completed epochs | stability and periodic local sweeps',fontsize=17)
    for ext in ('png','pdf'):
        fig.savefig(a.out / f'configuration-traces.{ext}',dpi=170)
    plt.close(fig)
    print(json.dumps(dict(output=str(a.out.resolve()),validated_runs=len(rows),
        requested_matrix_complete=matrix_complete,matched_geomean_change_pct=100*(geo-1)),indent=2))


if __name__ == '__main__':
    main()
