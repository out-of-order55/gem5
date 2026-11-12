#!/usr/bin/env python3
"""Plot annotated heatmaps for each E2DV workload and the full workload set."""

import argparse
import csv
import html
import json
import math
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import Normalize
from matplotlib.patches import Rectangle

from analyze_pdip_e2dv_matched import differences, digest, write_csv
from analyze_pdip_e2dv_traffic import metrics


LABELS = {
    'verilator': 'Verilator', 'kafka.final': 'Kafka',
    'benchbase-tpcc2.no_security_features': 'TPCC2',
    'tomcat.dacapo-new': 'Tomcat', 'benchbase-ycsb': 'YCSB',
    'benchbase-twitter': 'Twitter', 'benchbase-voter': 'Voter',
    'benchbase-smallbank': 'Smallbank', 'benchbase-tatp': 'TATP',
    'benchbase-sibench': 'Sibench', 'benchbase-noop': 'Noop',
}
SPEEDUPS = ('speedup_vs_historical_base', 'speedup_vs_hbe40k',
            'speedup_vs_default_e2dv')


def miss_metrics(run, cfg):
    from common import stats_blocks

    h = cfg['board']['cache_hierarchy']
    l2 = h['l2caches'][1]['path']
    cpu = cfg['board']['processor']['cores'][1]['core']['path']
    pfs = h['l1icaches'][1]['prefetcher']['prefetchers']
    s = stats_blocks(run / 'stats.txt')[-1]
    prefix = l2 + '.overallMisses::'
    suppressed_zero = prefix + 'total' not in s
    if suppressed_zero:
        # The cache formulas use nozero. Accept an omitted total only with
        # independent evidence of no ordinary tag accesses in this ROI.
        assert s[l2 + '.tags.tagAccesses'] == 0, run
        assert l2 + '.overallAccesses::total' not in s, run
    total = int(s.get(prefix + 'total', 0))
    components = {k[len(prefix):]: int(v) for k, v in s.items()
                  if k.startswith(prefix) and k != prefix + 'total'}
    assert sum(components.values()) == total, run
    requestor = lambda path: path.removeprefix('board.')
    inst = int(s.get(l2 + '.demandMisses::' + requestor(cpu) + '.inst', 0))
    data = int(s.get(l2 + '.demandMisses::' + requestor(cpu) + '.data', 0))
    assert inst == components.get(requestor(cpu) + '.inst', 0), run
    assert data == components.get(requestor(cpu) + '.data', 0), run
    fdip = components.get(requestor(pfs[0]['path']), 0)
    pdip = components.get(requestor(pfs[1]['path']), 0)
    ptw = sum(v for k, v in components.items() if k.endswith('.walker'))
    other = total - inst - data - fdip - pdip - ptw
    accesses = int(s.get(l2 + '.overallAccesses::total', 0))
    assert other >= 0 and accesses >= total >= 0, run
    return dict(l2_misses_total=total, l2_misses_cpu_inst=inst,
                l2_misses_cpu_data=data, l2_misses_cpu_i_d=inst + data,
                l2_misses_fdip=fdip, l2_misses_pdip=pdip,
                l2_misses_ptw=ptw, l2_misses_other=other,
                l2_accesses_total=accesses,
                l2_miss_rate=total / accesses if accesses else '',
                l2_zero_suppressed=suppressed_zero,
                l2_uncacheable_mshr_requests=int(s.get(
                    l2 + '.overallMshrUncacheable::total', 0)))


def save(fig, path):
    for ext in ('png', 'pdf'):
        fig.savefig(path.with_suffix('.' + ext), dpi=170)
    plt.close(fig)


SPEED_LABELS = (
    'Archived Base PDIP (different binary/training)',
    'Same-matrix HBE40K', 'Default E2DV S256W16',
)
MEMORY_SPECS = (
    ('l2_misses_total', 'L2 total miss requests', 1, 'requests',
     'Measured-core L2, including FDIP/PDIP and PTW'),
    ('l2_misses_cpu_i_d', 'CPU I + D L2 miss requests', 1, 'requests',
     'Measured-core L2; CPU instruction/data requestors only'),
    ('l2_l3_payload_bytes', 'L2-L3 payload', 2**20, 'MiB',
     'Measured-core link, both directions; excludes headers'),
    ('dram_total_bytes', 'DRAM issued burst bytes', 2**20, 'MiB',
     'All system controllers; read + write'),
)
ZERO_NOTE = ('TATP S512W12: no ordinary L2 tag accesses; uncacheable requests '
             'excluded. Zero misses/low traffic do not prove capacity benefit.')


def cell_value(row, key):
    value = row[key]
    if value == '':
        return math.nan
    return 100 * (value - 1) if key in SPEEDUPS else float(value)


def color_limits(rows):
    keys = (*SPEEDUPS, *(k + '_change_vs_hbe40k_pct' for k, *_ in MEMORY_SPECS))
    return {key: max(0.01, *(abs(cell_value(r, key)) for r in rows
                            if math.isfinite(cell_value(r, key)))) for key in keys}


def heatmap(ax, rows, key, sets, ways, limit, mark_default=False):
    by = {r['configuration']: r for r in rows}
    values = np.array([[cell_value(by[f'S{s}W{w}'], key) for w in ways] for s in sets])
    cmap = plt.get_cmap('RdYlGn' if key in SPEEDUPS else 'RdYlGn_r').copy()
    cmap.set_bad('#dddddd')
    norm = Normalize(vmin=-limit, vmax=limit)
    im = ax.imshow(np.ma.masked_invalid(values), cmap=cmap, norm=norm, aspect='auto')
    ax.set_xticks(range(len(ways)), [f'{w}-way' for w in ways])
    ax.set_yticks(range(len(sets)), [f'{s} sets' for s in sets])
    ax.set_xticks(np.arange(len(ways) + 1) - 0.5, minor=True)
    ax.set_yticks(np.arange(len(sets) + 1) - 0.5, minor=True)
    ax.grid(which='minor', color='white', linewidth=1.3)
    ax.tick_params(which='both', length=0, labelsize=9)
    for i, s in enumerate(sets):
        for j, w in enumerate(ways):
            value = values[i, j]
            text = f'{value:+.2f} %' if math.isfinite(value) else 'N/A'
            if math.isfinite(value) and abs(value) < 0.005:
                text = '0.00 %'
            baseline = mark_default and s == 256 and w == 16
            if baseline:
                text = 'BASE\n0.00 %'
                ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fill=False,
                                       edgecolor='#555555', linewidth=1.5))
            rgba = cmap(norm(value)) if math.isfinite(value) else (0.8, 0.8, 0.8, 1)
            luminance = sum(c * t for c, t in zip(rgba[:3], (0.2126, 0.7152, 0.0722)))
            ax.text(j, i, text, ha='center', va='center', fontsize=9,
                    fontweight='bold' if baseline else 'normal',
                    color='white' if luminance < 0.4 else 'black')
    return im


def plot_speedup(rows, title, sets, ways, limits, path):
    fig, axes = plt.subplots(1, 3, figsize=(16, 5.1), layout='constrained')
    for ax, key, label in zip(axes, SPEEDUPS, SPEED_LABELS):
        im = heatmap(ax, rows, key, sets, ways, limits[key], key == SPEEDUPS[2])
        ax.set_title(label.replace(' (', '\n('), fontsize=10)
        fig.colorbar(im, ax=ax, shrink=0.85, label='IPC change (%)')
    fig.suptitle(title + ' | IPC change (%) | green = faster', fontsize=15)
    save(fig, path)


def plot_memory(rows, title, reference, sets, ways, limits, path):
    fig, axes = plt.subplots(2, 2, figsize=(14, 11))
    for ax, (metric, label, scale, unit, subtitle) in zip(axes.flat, MEMORY_SPECS):
        key = metric + '_change_vs_hbe40k_pct'
        im = heatmap(ax, rows, key, sets, ways, limits[key])
        base = reference[metric] / scale
        ax.set_title(f'{label} | HBE40K: {base:,.2f} {unit}\n{subtitle}', fontsize=10)
        fig.colorbar(im, ax=ax, shrink=0.85, label='Change vs HBE40K (%)')
    fig.suptitle(title + ' | change vs same-matrix HBE40K (%) | green = less', fontsize=15)
    zero = any(r['l2_zero_suppressed'] for r in rows)
    fig.text(0.5, 0.015, ZERO_NOTE if zero else
             'L2 misses are tag/permission miss requests, including merges; not causal capacity misses.',
             ha='center', fontsize=8)
    fig.tight_layout(rect=(0, 0.04, 1, 0.96))
    save(fig, path)


def plot_overview(rows, names, raw, key, title, sets, ways, limits, path,
                  reference_arm=None, metric=None, scale=1, unit=''):
    fig, axes = plt.subplots(math.ceil((len(names) + 1) / 3), 3, figsize=(15, 18))
    for ax, name in zip(axes.flat, names):
        group = [r for r in rows if r['workload'] == name]
        im = heatmap(ax, group, key, sets, ways, limits[key], key == SPEEDUPS[2])
        subtitle = ''
        if reference_arm:
            base = raw[name, reference_arm][metric] / scale
            subtitle = f' | base {base:,.5f}' if metric == 'ipc' else f' | base {base:,.2f} {unit}'
        ax.set_title(LABELS.get(name, name) + subtitle, fontsize=11)
    for ax in list(axes.flat)[len(names):]:
        ax.axis('off')
    speed = key in SPEEDUPS
    note = ('Every panel: one workload\nRows: PDIP sets; columns: ways\n'
            'Cells: relative change (%)\n\n' +
            ('Positive = faster; green = faster' if speed else
             'Negative = less; green = less') +
            '\nShared symmetric color scale; no clipping\n\n'
            '10M warmup / 100M measurement\nPTW cache off; 231 / 231 runs validated\n'
            'Default E2DV: S256W16\n\n'
            'Capacity varies with sets and ways.\nSee CSV for physical backing bytes.')
    list(axes.flat)[len(names)].text(0, 0.9, note, va='top', fontsize=11, linespacing=1.5)
    fig.suptitle('E2DV | ' + title, fontsize=18, y=0.985)
    footer = ('Historical Base PDIP: different binary/training; descriptive comparison only.'
              if key == SPEEDUPS[0] else ZERO_NOTE)
    fig.text(0.5, 0.015, footer, ha='center', fontsize=9)
    fig.subplots_adjust(left=0.065, right=0.88, top=0.94, bottom=0.055, hspace=0.22, wspace=0.22)
    cax = fig.add_axes((0.91, 0.21, 0.018, 0.58))
    fig.colorbar(im, cax=cax, label='IPC change (%)' if speed else 'Change vs HBE40K (%)')
    save(fig, path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--matrix', type=Path, required=True)
    p.add_argument('--performance-analysis', type=Path, required=True,
                   help='Completed analysis containing all-configurations-three-references.csv')
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    a.matrix = a.matrix.resolve()
    m = json.loads((a.matrix / 'matrix.json').read_text())
    commands = json.loads((a.matrix / 'commands.json').read_text())
    perf_validation = json.loads(
        (a.performance_analysis / 'complete-validation.json').read_text())
    assert perf_validation['passed'] and perf_validation['completed'] == len(commands)
    performance = {(r['workload'], r['configuration']): r for r in csv.DictReader(
        (a.performance_analysis / 'all-configurations-three-references.csv').open())}
    accepted = {(r['workload'], r['configuration']): r for r in json.loads(
        (a.performance_analysis / 'validation.json').read_text())['run_evidence']}
    raw, configs, finished, evidence = {}, {}, [], []
    allowed = re.compile(
        r'\.board\.cache_hierarchy\.l1icaches\[\d+\]\.prefetcher\.prefetchers\[1\]\.'
        r'(e2dv_enabled|e2dv_sets|e2dv_ways|e2dv_shared_tail|backing_size)')
    for task in commands:
        run = Path(task['run'])
        arm, name, _ = run.relative_to(a.matrix).parts
        cfg, row = metrics(run, m)
        assert row['stats_sha256'] == accepted[name, arm]['stats_sha256'], run
        row.update(miss_metrics(run, cfg))
        pf = cfg['board']['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
        row.update(workload=name, configuration=arm, backing_bytes=pf['backing_size'])
        raw[name, arm], configs[name, arm] = row, cfg
        finished.append((run / 'exit-status.json').stat().st_mtime)
        evidence.append(dict(workload=name, configuration=arm, run=str(run),
                             stats_sha256=row['stats_sha256']))
    names = list(dict.fromkeys(r['workload'] for r in raw.values()))
    arms = [f'S{s}W{w}' for s in m['sets'] for w in m['ways']]
    assert len(raw) == len(names) * (len(arms) + 1) == len(commands)
    live = []
    for f in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            argv = [v.decode(errors='replace') for v in f.read_bytes().split(b'\0') if v]
            if argv and ('gem5' in Path(argv[0]).name or any(
                    v.endswith('run_pdip_e2dv_matrix.py') for v in argv)):
                if any(str(a.matrix) in v for v in argv):
                    live.append(int(f.parent.name))
        except OSError:
            pass
    assert not live, live
    rows = []
    for n in names:
        ref, default = raw[n, 'HBE40K'], raw[n, 'S256W16']
        for arm in arms:
            assert all(path == '.board.readfile' or allowed.fullmatch(path)
                       for path, _, _ in differences(configs[n, 'HBE40K'], configs[n, arm]))
            row = dict(raw[n, arm])
            old = performance[n, arm]
            assert Path(old['run']).resolve() == Path(row['run']).resolve()
            assert math.isclose(row['ipc'], float(old['e2dv_ipc']), rel_tol=1e-12)
            for k in SPEEDUPS:
                row[k] = float(old[k])
            assert math.isclose(row[SPEEDUPS[1]], row['ipc'] / ref['ipc'], rel_tol=1e-12)
            assert math.isclose(row[SPEEDUPS[2]], row['ipc'] / default['ipc'], rel_tol=1e-12)
            for k in ('l2_misses_total', 'l2_misses_cpu_i_d', 'l2_l3_payload_bytes',
                      'dram_total_bytes'):
                for label, reference in (('hbe40k', ref), ('default', default)):
                    row[f'{k}_change_vs_{label}_pct'] = (
                        100 * (row[k] / reference[k] - 1) if reference[k] else '')
            rows.append(row)
    a.out.mkdir(parents=True, exist_ok=False)
    (a.out / 'workloads').mkdir()
    write_csv(a.out / 'all-configurations.csv', rows)
    write_csv(a.out / 'reference-configurations.csv', [raw[n, arm]
              for n in names for arm in ('HBE40K', 'S256W16')])
    limits = color_limits(rows)
    links = []
    for n in names:
        label = LABELS.get(n, n)
        group = [r for r in rows if r['workload'] == n]
        stem = re.sub('[^a-zA-Z0-9_-]', '_', n)
        directory = a.out / 'workloads'
        write_csv(directory / (stem + '.csv'), group)
        plot_speedup(group, label, m['sets'], m['ways'], limits, directory / (stem + '-speedup'))
        plot_memory(group, label, raw[n, 'HBE40K'],
                    m['sets'], m['ways'], limits, directory / (stem + '-memory'))
        links.append('<tr><td>' + html.escape(label) + '</td>' + ''.join(
            f'<td><a href="workloads/{stem}-{kind}.{ext}">{kind} {ext.upper()}</a></td>'
            for kind in ('speedup', 'memory') for ext in ('png', 'pdf')) + '</tr>')
    geo = [dict(configuration=arm, **{k: math.exp(sum(math.log(
        raw_row[k]) for raw_row in rows if raw_row['configuration'] == arm) / len(names))
        for k in SPEEDUPS}) for arm in arms]
    write_csv(a.out / 'geomean-speedup.csv', geo)
    plot_speedup(geo, f'GeoMean over {len(names)} fixed SimPoints', m['sets'], m['ways'],
                 limits, a.out / 'geomean-speedup')
    overview_links = []
    for key, label, suffix, reference_arm in zip(SPEEDUPS, SPEED_LABELS,
            ('base', 'hbe40k', 'default'), (None, 'HBE40K', 'S256W16')):
        stem = 'all-workloads-speedup-vs-' + suffix
        plot_overview(rows, names, raw, key, 'IPC change vs ' + label + ' (%)',
                      m['sets'], m['ways'], limits, a.out / stem,
                      reference_arm=reference_arm, metric='ipc')
        overview_links.append((stem, 'IPC change vs ' + label))
    for (metric, label, scale, unit, _), suffix in zip(MEMORY_SPECS,
            ('l2-misses', 'l2-cpu-i-d-misses', 'l2-l3-traffic', 'dram-traffic')):
        stem = 'all-workloads-' + suffix
        plot_overview(rows, names, raw, metric + '_change_vs_hbe40k_pct',
                      label + ': change vs HBE40K (%)', m['sets'], m['ways'],
                      limits, a.out / stem, reference_arm='HBE40K',
                      metric=metric, scale=scale, unit=unit)
        overview_links.append((stem, label + ' vs HBE40K'))
    (a.out / 'index.html').write_text(
        '<!doctype html><meta charset="utf-8"><title>E2DV workload figures</title>'
        '<style>body{font:16px sans-serif;max-width:1100px;margin:35px auto}'
        'td,th{padding:10px;border:1px solid #ccc}table{border-collapse:collapse}</style>'
        '<h1>E2DV: figures for all 11 workloads</h1>'
        '<p>Annotated heatmaps: rows are sets, columns are ways; cells show percent change. '
        '20 configurations per workload; 10M warmup / 100M ROI; PTW cache off. '
        'Default E2DV: S256W16, shared-tail, 43,712 B physical reservation. '
        'Archived Base PDIP uses a different binary/training architecture.</p>'
        '<p>Memory figures show percent change vs same-matrix HBE40K: total L2 misses; '
        'CPU I+D L2 misses; measured-core L2-L3 bidirectional payload; '
        'all-system DRAM issued read/write burst bytes. Green means faster IPC or less misses/traffic. '
        'Each metric/reference uses a shared symmetric color scale across workloads; no clipping. '
        'Traffic scopes differ and must not be added together.</p>'
        '<p>' + html.escape(ZERO_NOTE) + '</p>'
        '<h2>All-workload panels</h2><ul>' + ''.join(
            '<li>' + html.escape(label) + ': ' + ' | '.join(
                f'<a href="{stem}.{ext}">{ext.upper()}</a>' for ext in ('png', 'pdf')) + '</li>'
            for stem, label in overview_links) + '</ul><h2>Individual workloads</h2>'
        '<table><tr><th>Workload</th><th colspan="2">Speedup</th>'
        '<th colspan="2">L2 misses and traffic</th></tr>' + ''.join(links) + '</table>'
        '<p><a href="geomean-speedup.png">GeoMean speedup</a> | '
        '<a href="all-configurations.csv">All configuration data</a></p>')
    validation = dict(passed=True, validated_at=datetime.now().astimezone().isoformat(),
        matrix=str(a.matrix), completed=len(raw), total=len(commands), workloads=len(names),
        e2dv_configurations=len(arms), failed=0, retries=0, residual_processes=live,
        completed_at=datetime.fromtimestamp(max(finished)).astimezone().isoformat(),
        performance_analysis=str(a.performance_analysis.resolve()),
        binary_sha256={x: digest(Path(x)) for x in {t['argv'][0] for t in commands}},
        l2_miss_source='core1 L2 overallMisses by requestor; sum checked against total. '
            'CPU I/D use core1 inst/data demandMisses; prefetchers may use demand commands.',
        l2_miss_caveat='Tag/permission miss requests, including merged misses; not unique '
            'memory transactions and not proof of capacity-induced misses. '
            'Uncacheable requests are excluded from ordinary L2 misses.',
        zero_access_runs=[dict(workload=r['workload'], configuration=r['configuration'],
                              uncacheable_mshr_requests=r['l2_uncacheable_mshr_requests'])
                          for r in raw.values() if r['l2_zero_suppressed']],
        traffic_sources='Core1 L2/L3 pktSize payload (both directions, no headers); '
            'all-controller DRAM issued read/write burst bytes, checked against burst counts.',
        closures=['L2 requestor miss components sum to total',
                  'L2 metadata bytes equal 64 times read/write lines',
                  'DRAM bytes equal issued bursts times configured burst size',
                  'IPC and ratios match accepted performance analysis'],
        figures=dict(chart_type='annotated heatmaps', workload_speedup=len(names), workload_memory=len(names),
                     all_workloads=len(overview_links), color_scale='shared symmetric per metric/reference; unclipped',
                     geomean_speedup=1, formats=['png', 'pdf']),
        command=[sys.executable, *sys.argv], evidence=evidence)
    (a.out / 'validation.json').write_text(json.dumps(validation, indent=2) + '\n')
    with zipfile.ZipFile(a.out / 'workload-figures.zip', 'x', zipfile.ZIP_DEFLATED) as z:
        for f in sorted(a.out.rglob('*')):
            if f.is_file() and f.suffix != '.zip':
                z.write(f, f.relative_to(a.out))
    print(json.dumps({k: v for k, v in validation.items() if k != 'evidence'}, indent=2))


if __name__ == '__main__':
    main()
