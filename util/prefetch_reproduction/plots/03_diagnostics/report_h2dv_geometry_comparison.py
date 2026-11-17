#!/usr/bin/env python3
"""Compare an accepted online profile with an archived fixed geometry."""
import argparse
import csv
import json
import math
from pathlib import Path
from h2dv_ducb_metrics import digest, read_metrics


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--online-analysis', type=Path, required=True)
    p.add_argument('--fixed-registry', type=Path, required=True)
    p.add_argument('--geometry', required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    assert not a.out.exists()
    validation = json.loads((a.online_analysis/'validation.json').read_text())
    assert validation['passed'] and validation['completed'] == validation['total'] == 176
    registry = json.loads(a.fixed_registry.read_text())
    assert registry['status'] == 'validated' and registry['binary_sha256'] == validation['binary_sha256']
    grid_path = Path(registry['csv'])
    archived = json.loads(Path(registry['acceptance']).read_text())['artifact_sha256']
    assert digest(grid_path) == archived[str(grid_path.relative_to(registry['experiment_root']))]
    grid = list(csv.DictReader(grid_path.open()))
    online = list(csv.DictReader((a.online_analysis/'per-workload.csv').open()))
    assert len(online) == 11
    rows = []
    for r in online:
        f, = [f for f in grid if f['workload'] == r['workload'] and f['configuration'] == a.geometry]
        run = Path(f['run']); m = read_metrics(run, registry['warmup'], registry['measurement'])
        assert m['stats_sha256'] == f['stats_sha256'] and m['config_sha256'] == f['config_sha256']
        assert math.isclose(m['ipc'], float(f['ipc']), rel_tol=1e-12)
        entry = dict(workload=r['workload'], fixed_geometry=a.geometry)
        for k, fixed, current in (
            ('ipc', m['ipc'], float(r['online_ipc'])),
            ('l2_l3_GB_s', m['metrics'][2]*m['sim_freq']/1e9, float(r['online_l2_l3_GB_s'])),
            ('dram_GB_s', m['metrics'][3]*m['sim_freq']/1e9, float(r['online_dram_GB_s']))):
            entry.update({k+'_fixed':fixed, k+'_online':current, k+'_ratio':current/fixed,
                          k+'_change_pct':100*(current/fixed-1)})
        rows.append(entry)
    geo = math.exp(sum(math.log(r['ipc_ratio']) for r in rows)/len(rows))
    a.out.mkdir(parents=True)
    with (a.out/'per-workload.csv').open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n'); w.writeheader(); w.writerows(rows)
    report = dict(passed=True, workloads=11, fixed_geometry=a.geometry,
        binary_sha256=registry['binary_sha256'], geomean_ipc_ratio=geo,
        online_acceptance=str((a.online_analysis/'validation.json').resolve()),
        fixed_registry=str(a.fixed_registry.resolve()),
        scope='Whole 100M ROI; core1 L2-to-L3 payload, system DRAM read+write bursts; same binary; external input content hashes not frozen by online runner')
    (a.out/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(3, 1, figsize=(14, 11), layout='constrained')
    labels = [r['workload'].removeprefix('benchbase-').split('.')[0] for r in rows]
    for ax, k, title in zip(axes, ('ipc','l2_l3_GB_s','dram_GB_s'), ('IPC','Core1 L2 to L3 payload bandwidth','System DRAM read + write burst bandwidth')):
        values = [r[k+'_change_pct'] for r in rows]
        names = labels
        if k == 'ipc': values = values+[100*(geo-1)]; names = labels+['GeoMean']
        bars = ax.bar(range(len(values)), values)
        ax.bar_label(bars, fmt='%+.2f', padding=3, fontsize=8)
        ax.set_xticks(range(len(values)), names, rotation=25, ha='right')
        ax.set_ylabel('Change (%)'); ax.set_title('I5 online vs fixed '+a.geometry+' | '+title)
        ax.axhline(0, color='black', lw=.7); ax.margins(y=.25)
    for ext in ('png','pdf'): fig.savefig(a.out/f'comparison.{ext}', dpi=160)
    plt.close(fig)
    print(json.dumps(dict(report=report, rows=rows), indent=2))


if __name__ == '__main__': main()
