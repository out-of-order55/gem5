#!/usr/bin/env python3
"""Validate both continuous hierarchical profiles and report online ROI IPC."""
import argparse
from collections import Counter
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '05_smoke_setup'))
from validate_h2dv_hierarchical import validate
from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import differences, read_run
from h2dv_ducb_metrics import digest, read_metrics
from h2dv_trace import connect, read_summary, read_windows


def load(path):
    return json.loads(Path(path).read_text())


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n')


def write_csv(path, data):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator='\n')
        w.writeheader(); w.writerows(data)


def label(arm):
    return f'S{(64,128,256,512,1024)[arm//3]}W{(6,12,18)[arm%3]}'


def geo(values):
    values = list(values)
    return math.exp(sum(math.log(v) for v in values)/len(values))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment', type=Path, required=True)
    p.add_argument('--base-registry', type=Path, required=True)
    p.add_argument('--fixed-registry', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args(); root = a.experiment.resolve()
    assert not a.out.exists()
    base, fixed = load(a.base_registry), load(a.fixed_registry)
    assert base['status'] == fixed['status'] == 'validated'
    assert base['measurement_core'] == 1 and not base['ptw_cache_enabled']
    assert (base['warmup'], base['measurement']) == (10_000_000, 100_000_000)
    assert digest(base['binary_path']) == base['binary_sha256']
    fixed_path = Path(fixed['csv']); archive = Path(fixed['experiment_root'])
    expected = load(fixed['acceptance'])['artifact_sha256'][str(fixed_path.relative_to(archive))]
    assert digest(fixed_path) == expected
    with fixed_path.open() as f: grid = list(csv.DictReader(f))
    assert len(grid) == 341
    profiles = ('I5', 'I7'); names = load(root/'I5/manifest.json')['workloads']
    assert len(names) == len(set(names)) == 11
    bases, configs, baseline_config_differences = {}, {}, {}
    results, checks, rounds, occupancy, times, binary_hashes = [], [], [], [], [], []
    for name in names:
        row = next(r for r in base['runs'] if r['workload'] == name)
        run = Path(base['experiment_root'])/row['path']
        assert digest(run/'stats.txt') == row['stats_sha256']
        assert digest(run/'config.json') == row['config_sha256']
        cfg, measured = read_run(run, base['warmup'], base['measurement'], False)
        assert math.isclose(measured['ipc'], row['ipc'], rel_tol=1e-12)
        bases[name] = (cfg, measured)
    for profile in profiles:
        parent = root/profile; m, status = load(parent/'manifest.json'), load(parent/'status.json')
        assert status['completed'] == status['total'] == m['runs'] == 11 and status['failed'] == 0
        assert m['workloads'] == names and m['restart_search'] and not m['offline_results_reused']
        assert not residual(parent)
        assert digest(parent/'binary/gem5.fast') == m['binary_sha256']
        binary_hashes.append(m['binary_sha256'])
        commands = load(parent/'commands.json')
        assert len(commands) == len({r['workload'] for r in commands}) == 11
        for command in commands:
            name, run = command['workload'], Path(command['run'])
            e = load(run/'exit-status.json')
            assert e['complete'] and e['returncode'] == 0
            assert e['argv'] == command['argv']
            assert Path(command['argv'][0]).resolve() == (parent/'binary/gem5.fast').resolve()
            assert '--disable-ptw-cache' in command['argv'] and '--pdip-measurement-core-only' in command['argv']
            v = validate(run, m['warmup_insts'], m['measurement_insts'])
            assert v['continuous']
            cfg = load(run/'config.json'); configs[profile, name] = cfg
            c = cfg['board']['h2dv_bandit']
            for k in ('gamma','exploration','calibration_epochs','sets_epochs','ways_epochs',
                      'step_accesses','switch_warmup_accesses','ipc_bandwidth_penalty'):
                assert c[k] == m[k]
            measured = read_metrics(run, m['warmup_insts'], m['measurement_insts'])
            base_cfg, b = bases[name]
            assert run.name == Path(b['run']).name
            assert digest(cfg['board']['readfile']) == digest(base_cfg['board']['readfile'])
            baseline_config_differences[profile+'/'+name] = differences(base_cfg, cfg)
            windows, summary = read_windows(run), read_summary(run)
            cycles = Counter()
            for w in windows: cycles[w['arm']] += w['cpu_cycles']
            dominant = max(cycles, key=cycles.get)
            per_name = [r for r in grid if r['workload'] == name]
            fixed15 = [r for r in per_name if int(r['ways']) in (6,12,18)]
            best15 = max(fixed15, key=lambda r:float(r['ipc']))
            anchor = next(r for r in per_name if r['configuration'] == 'S256W12')
            item = dict(profile=profile, workload=name, ipc=measured['ipc'], base_pdip_ipc=b['ipc'],
                speedup_vs_base_pdip=measured['ipc']/b['ipc'],
                ipc_change_vs_base_pdip_pct=100*(measured['ipc']/b['ipc']-1),
                fixed_S256W12_ipc=float(anchor['ipc']), speedup_vs_fixed_S256W12=measured['ipc']/float(anchor['ipc']),
                best_fixed15=best15['configuration'], best_fixed15_ipc=float(best15['ipc']),
                speedup_vs_best_fixed15=measured['ipc']/float(best15['ipc']),
                windows=v['windows'], completed_rounds=v['completed_rounds'], switches=v['switches'],
                violations=v['violations'], calibration_windows=v['stage_windows'].get(0,0),
                sets_windows=v['stage_windows'].get(1,0), ways_windows=v['stage_windows'].get(2,0),
                final_stage=summary['hierarchy']['stage'], last_round_winner=label(summary['hierarchy']['locked_arm']),
                dominant_scored_configuration=label(dominant),
                dominant_scored_cycle_share=cycles[dominant]/sum(cycles.values()),
                excluded_cycle_share=summary['excluded_delta'][7]/measured['cpu_cycles'],
                partial_tail_cycle_share=summary['partial_delta'][7]/measured['cpu_cycles'],
                fec_mpki=measured['metrics'][0], l2_mpki=measured['metrics'][1],
                l2_l3_GB_s=measured['metrics'][2]*measured['sim_freq']/1e9,
                dram_GB_s=measured['metrics'][3]*measured['sim_freq']/1e9,
                run=str(run), stats_sha256=measured['stats_sha256'], config_sha256=measured['config_sha256'])
            results.append(item); checks.append(dict(profile=profile, workload=name, **v))
            for arm in range(15):
                occupancy.append(dict(profile=profile, workload=name, configuration=label(arm),
                    scored_windows=sum(w['arm']==arm for w in windows), scored_cycles=cycles[arm],
                    scored_cycle_share=cycles[arm]/sum(cycles.values())))
            with connect(run) as conn:
                for h in conn.execute('SELECT * FROM hierarchy_updates WHERE stage=2 AND next_stage=0 ORDER BY window'):
                    rounds.append(dict(profile=profile,workload=name,window=h['window'],winner=label(h['locked_arm'])))
            times.append((run/'exit-status.json').stat().st_mtime)
    assert len(results) == 22 and len(set(binary_hashes)) == 1
    for name in names:
        for path, before, after in differences(configs['I5',name],configs['I7',name]):
            assert path in ('.board.h2dv_bandit.gamma','.board.h2dv_bandit.exploration','.board.readfile'), path
    assert not residual(root/'I5') and not residual(root/'I7')
    summaries = [dict(profile=p,workloads=11,geomean_speedup_vs_base_pdip=geo(r['speedup_vs_base_pdip'] for r in results if r['profile']==p),
        geomean_speedup_vs_fixed_S256W12=geo(r['speedup_vs_fixed_S256W12'] for r in results if r['profile']==p),
        geomean_speedup_vs_best_fixed15=geo(r['speedup_vs_best_fixed15'] for r in results if r['profile']==p)) for p in profiles]
    acceptance = dict(passed=True,completed=22,total=22,failures=0,retries=0,residual_processes=[],
        completed_at=datetime.fromtimestamp(max(times)).astimezone().isoformat(),
        checked_at=datetime.now().astimezone().isoformat(),binary_sha256=binary_hashes[0],
        baseline_binary_sha256=base['binary_sha256'],same_binary_baseline=binary_hashes[0]==base['binary_sha256'],
        base_registry=str(a.base_registry.resolve()),fixed_registry=str(a.fixed_registry.resolve()),checks=checks,
        limitations=['Baseline and fixed-grid comparisons are descriptive across binaries; no same-binary static control in this experiment.',
            'Whole ROI IPC includes calibration, switching, excluded measurement and partial-tail cycles.',
            'Excluded cycles describe counters omitted from reward windows, not isolated causal switching overhead.',
            'Continuous search has no final locked fixed configuration; last completed winner is not a fixed replay result.',
            'Scored configuration shares omit excluded and partial-tail intervals; one SimPoint per workload, no repeated trials.'],
        command_argv=sys.argv)
    a.out.mkdir(parents=True)
    write_csv(a.out/'per-workload.csv',results); write_csv(a.out/'geomean.csv',summaries)
    write_csv(a.out/'round-winners.csv',rounds);write_csv(a.out/'configuration-occupancy.csv',occupancy)
    write_json(a.out/'validation.json',acceptance)
    write_json(a.out/'baseline-config-differences.json',baseline_config_differences)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(15,5),layout='constrained')
    for i,profile in enumerate(profiles):
        r=[next(r for r in results if r['profile']==profile and r['workload']==n) for n in names]
        values=[100*(x['speedup_vs_base_pdip']-1) for x in r]+[100*(summaries[i]['geomean_speedup_vs_base_pdip']-1)]
        bars=ax.bar([j+(i-.5)*.36 for j in range(12)],values,width=.36,label=profile)
        ax.bar_label(bars,fmt='%+.2f',fontsize=8,padding=3)
    ax.set_xticks(range(12),[n.removeprefix('benchbase-').replace('.no_security_features','').replace('.dacapo-new','').replace('.final','') for n in names]+['GeoMean'],rotation=35,ha='right')
    ax.set_ylabel('IPC change vs archived Base PDIP (%)')
    ax.set_title('Continuous hierarchical UCB | online ROI IPC | cross-binary baseline comparison')
    ax.axhline(0,color='black',linewidth=.7);ax.legend();ax.margins(y=.2)
    for ext in ('png','pdf'):fig.savefig(a.out/f'online-ipc-vs-base-pdip.{ext}',dpi=180)
    plt.close(fig)
    print(json.dumps(dict(validation={k:v for k,v in acceptance.items() if k not in ('checks','command_argv')},
        geomean=summaries,results=results),indent=2))


if __name__=='__main__': main()
