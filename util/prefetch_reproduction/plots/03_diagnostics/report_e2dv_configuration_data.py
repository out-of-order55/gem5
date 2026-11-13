#!/usr/bin/env python3
"""Validate a static E2DV matrix and export per-workload tables and heatmaps.

Incomplete runs are explicitly blank. A workload's best configuration requires
its complete candidate set; aggregate ratios require the entire matrix.
"""
import argparse
import collections
import csv
import html
import json
import math
import re
from datetime import datetime
from pathlib import Path

from analyze_pdip_e2dv_matched import digest, differences, read_run, write_csv
from common import stats_blocks
from plot_pdip_e2dv_workloads import LABELS, miss_metrics
from analyze_pdip_e2dv_traffic import metrics


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--matrix', required=True, type=Path)
    p.add_argument('--out', required=True, type=Path)
    a = p.parse_args()
    root = a.matrix.resolve()
    matrix = json.loads((root / 'matrix.json').read_text())
    commands = json.loads((root / 'commands.json').read_text())
    names = list(dict.fromkeys(Path(r['run']).relative_to(root).parts[1]
                               for r in commands))
    arms = [f'S{s}W{w}' for s in matrix['sets'] for w in matrix['ways']]
    assert len(commands) == len(names) * len(arms)
    assert not matrix['include_hbe_baseline'], 'This reporter uses in-matrix S256W16 only'
    allowed = re.compile(r'\.board\.cache_hierarchy\.l1icaches\[\d+\]'
                         r'\.prefetcher\.prefetchers\[1\]\.'
                         r'(backing_size|e2dv_sets|e2dv_ways)')
    rows, configs, times, statuses = [], {}, [], []
    reference_cfgs, seen = {}, set()
    binaries = {r['argv'][0] for r in commands}
    binary_hashes = {b: digest(Path(b)) for b in binaries}
    for command in commands:
        run = Path(command['run'])
        arm, name, sid = run.relative_to(root).parts
        assert (name, arm) not in seen
        seen.add((name, arm))
        status_path = run / 'exit-status.json'
        status = json.loads(status_path.read_text()) if status_path.exists() else {}
        assert not status or status['argv'] == command['argv'], run
        complete = status.get('complete') and status.get('returncode') == 0
        state = 'complete' if complete else 'timeout' if status.get('timeout') else 'incomplete'
        row = dict(workload=name, label=LABELS.get(name, name), simpoint=sid,
                   configuration=arm, status=state, sets='', ways='', backing_bytes='',
                   ipc='', instructions='', cycles='', speedup_vs_default='',
                   change_vs_default_pct='', l2_misses_total='', l2_misses_cpu_inst='',
                   l2_misses_cpu_data='', l2_l3_payload_bytes='', dram_total_bytes='',
                   l2_l3_GB_per_second='', dram_GB_per_second='', run=str(run),
                   stats_sha256='')
        if complete:
            cfg, perf = read_run(run, matrix['warmup_insts'], matrix['measurement_insts'], True)
            assert cfg['board']['readfile'] and '--disable-ptw-cache' in command['argv']
            for ic in cfg['board']['cache_hierarchy']['l1icaches']:
                pf = ic['prefetcher']['prefetchers'][1]
                assert pf['e2dv_mapping'] == matrix['mapping']
                assert pf['e2dv_shared_tail'] == matrix['shared_tail']
                assert f"S{pf['e2dv_sets']}W{pf['e2dv_ways']}" == arm
            if name not in reference_cfgs:
                reference_cfgs[name] = cfg
            assert all(path == '.board.readfile' or allowed.fullmatch(path)
                       for path, _, _ in differences(reference_cfgs[name], cfg)), run
            configs[name, arm] = cfg
            # Both helpers validate their requestor/burst closure relations.
            miss = miss_metrics(run, cfg)
            _, traffic = metrics(run, matrix)
            row.update(sets=pf['e2dv_sets'], ways=pf['e2dv_ways'],
                       backing_bytes=pf['backing_size'], **{k: perf[k] for k in
                       ('ipc', 'instructions', 'cycles', 'stats_sha256')},
                       **{k: miss[k] for k in ('l2_misses_total', 'l2_misses_cpu_inst',
                                               'l2_misses_cpu_data')},
                       **{k: traffic[k] for k in ('l2_l3_payload_bytes', 'dram_total_bytes')},
                       l2_l3_GB_per_second=traffic['l2_l3_payload_GB_per_second'],
                       dram_GB_per_second=traffic['dram_GB_per_second'])
            times.append(status_path.stat().st_mtime)
        rows.append(row)
        statuses.append(dict(workload=name, configuration=arm, status=state, run=str(run)))

    live = []
    for proc in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            args = proc.read_bytes().split(b'\0')
            if any(x.startswith(('--outdir=' + str(root) + '/').encode()) for x in args) or (
                any(b'run_pdip_e2dv_matrix.py' in x for x in args) and
                str(root).encode() in args):
                live.append(int(proc.parent.name))
        except OSError:
            pass
    by = {(r['workload'], r['configuration']): r for r in rows}
    best = []
    for name in names:
        group = [by[name, arm] for arm in arms]
        default = by[name, 'S256W16']
        for row in group:
            if row['status'] == default['status'] == 'complete':
                row['speedup_vs_default'] = row['ipc'] / default['ipc']
                row['change_vs_default_pct'] = 100 * (row['speedup_vs_default'] - 1)
        ok = [r for r in group if r['status'] == 'complete']
        complete = len(ok) == len(arms)
        top = max(ok, key=lambda r: r['ipc']) if complete else None
        best.append(dict(workload=name, label=LABELS.get(name, name),
                         completed=len(ok), total=len(arms),
                         best_configuration=top['configuration'] if top else '',
                         best_ipc=top['ipc'] if top else '',
                         backing_bytes=top['backing_bytes'] if top else '',
                         default_ipc=default['ipc'],
                         change_vs_default_pct=top['change_vs_default_pct'] if top else ''))
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out / 'all-configurations.csv', rows)
    write_csv(a.out / 'best-per-workload.csv', best)
    write_csv(a.out / 'run-status.csv', statuses)
    for filename, metric in [('ipc-matrix', 'ipc'),
                              ('speedup-vs-default-matrix', 'speedup_vs_default')]:
        wide = [dict(workload=n, **{arm: by[n, arm][metric] for arm in arms}) for n in names]
        if all(r['status'] == 'complete' for r in rows) and not live and metric != 'ipc':
            wide.append(dict(workload='GeoMean', **{
                arm: math.exp(sum(math.log(by[n, arm][metric]) for n in names) / len(names))
                for arm in arms}))
        write_csv(a.out / f'{filename}.csv', wide)
    per = a.out / 'per-workload'
    per.mkdir()
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    page = ['<!doctype html><meta charset="utf-8"><title>E2DV configuration data</title>',
            '<style>body{font-family:sans-serif;margin:24px}table{border-collapse:collapse}'
            'td,th{border:1px solid #ddd;padding:6px}img{max-width:100%}</style>',
            '<h1>E2DV bit-reverse: per-workload configurations</h1>',
            '<p>IPC: committed instructions / cycles, final measurement block. '
            'Ratios use this matrix S256W16. Missing cells are incomplete; '
            'no aggregate or best configuration for an incomplete candidate set.</p>',
            '<p><a href="all-configurations.csv">All data CSV</a> | '
            '<a href="ipc-matrix.csv">IPC matrix</a> | '
            '<a href="best-per-workload.csv">Best configurations</a></p>']
    fig, axes = plt.subplots(4, 3, figsize=(15, 19), layout='constrained')
    for index, name in enumerate(names):
        group = [by[name, arm] for arm in arms]
        slug = name.replace('.', '_')
        write_csv(per / f'{slug}.csv', group)
        values = np.array([[float(by[name, f'S{s}W{w}']['ipc'] or np.nan)
                            for w in matrix['ways']] for s in matrix['sets']])
        def draw(ax):
            im = ax.imshow(np.ma.masked_invalid(values), cmap='YlGnBu', aspect='auto')
            ax.set_xticks(range(len(matrix['ways'])), [f'W{w}' for w in matrix['ways']])
            ax.set_yticks(range(len(matrix['sets'])), [f'S{s}' for s in matrix['sets']])
            for i in range(len(matrix['sets'])):
                for j in range(len(matrix['ways'])):
                    v = values[i, j]
                    ax.text(j, i, f'{v:.4f}' if np.isfinite(v) else 'TIMEOUT',
                            ha='center', va='center', fontsize=8,
                            color='white' if np.isfinite(v) and im.norm(v) > .6 else 'black')
            ax.set_title(LABELS.get(name, name))
            return im
        im = draw(axes.flat[index]); fig.colorbar(im, ax=axes.flat[index], label='IPC')
        single, ax = plt.subplots(figsize=(6, 5), layout='constrained')
        im = draw(ax); single.colorbar(im, ax=ax, label='IPC')
        for ext in ('png', 'pdf'):
            single.savefig(per / f'{slug}.{ext}', dpi=160)
        plt.close(single)
        page.extend([f'<h2>{html.escape(LABELS.get(name, name))}</h2>',
                     f'<p><a href="per-workload/{slug}.csv">CSV</a> | '
                     f'<a href="per-workload/{slug}.pdf">PDF</a></p>',
                     f'<img src="per-workload/{slug}.png">',
                     '<table><tr><th>Configuration</th><th>Backing B</th><th>IPC</th>'
                     '<th>Change vs S256W16</th><th>Status</th></tr>'])
        for r in group:
            ipc = f"{r['ipc']:.6f}" if r['ipc'] != '' else 'N/A'
            delta = f"{r['change_vs_default_pct']:+.2f}%" if r['change_vs_default_pct'] != '' else 'N/A'
            page.append(f"<tr><td>{r['configuration']}</td><td>{r['backing_bytes']}</td>"
                        f"<td>{ipc}</td><td>{delta}</td><td>{r['status']}</td></tr>")
        page.append('</table>')
    for ax in axes.flat[len(names):]:
        ax.axis('off')
    fig.suptitle('E2DV bit-reverse | IPC per workload/configuration | '
                 'independent color scale per workload; missing = timeout')
    for ext in ('png', 'pdf'):
        fig.savefig(a.out / f'all-workloads-ipc.{ext}', dpi=160)
    plt.close(fig)
    (a.out / 'index.html').write_text('\n'.join(page))
    evidence = dict(checked_at=datetime.now().astimezone().isoformat(),
                    last_task_finished_at=datetime.fromtimestamp(max(times)).astimezone().isoformat(),
                    last_status_at=datetime.fromtimestamp(max((Path(r['run']) / 'exit-status.json').stat().st_mtime for r in commands)).astimezone().isoformat(),
                    completed=sum(r['status'] == 'complete' for r in rows), total=len(rows),
                    timeouts=sum(r['status'] == 'timeout' for r in rows),
                    failures=sum(r['status'] == 'incomplete' for r in rows), retries=0,
                    residual_pids=live, binary_sha256=binary_hashes,
                    stats_block='final measurement block, measured switched core',
                    baseline='same matrix bit-reverse S256W16; Smallbank baseline timed out',
                    aggregates_computed=all(r['status'] == 'complete' for r in rows) and not live,
                    incomplete=[r for r in statuses if r['status'] != 'complete'],
                    command=f'python3 {Path(__file__).relative_to(Path.cwd())} --matrix {root} --out {a.out.resolve()}')
    (a.out / 'validation.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print(json.dumps(evidence, indent=2))
    print(json.dumps(best, indent=2))


if __name__ == '__main__':
    main()
