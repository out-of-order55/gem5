#!/usr/bin/env python3
"""Plot each completed E2DV workload's performance, L2 misses and traffic."""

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


def curves(ax, rows, key, sets, ways, scale=1):
    by = {r['configuration']: r for r in rows}
    for w in ways:
        ax.plot(sets, [by[f'S{s}W{w}'][key] / scale for s in sets],
                marker='o', markersize=4, linewidth=1.6, label=f'{w} ways')
    ax.set_xscale('log', base=2)
    ax.set_xticks(sets, [str(s) for s in sets])
    ax.set_xlabel('PDIP sets')
    ax.grid(alpha=0.22)


def plot_speedup(rows, title, sets, ways, path):
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.7))
    for ax, key, label in zip(axes, SPEEDUPS, (
            'Archived Base PDIP\n(different binary and training)',
            'Same-matrix HBE40K', 'Default E2DV S256W16')):
        curves(ax, rows, key, sets, ways)
        ax.axhline(1, color='black', linestyle='--', linewidth=1)
        ax.set_title(label)
        ax.set_ylabel('IPC speedup (reference = 1)')
    axes[0].legend(fontsize=8)
    fig.suptitle(title + ' | all 20 measured static configurations')
    fig.tight_layout()
    save(fig, path)


def plot_memory(rows, title, reference, default, sets, ways, path):
    fig, axes = plt.subplots(2, 2, figsize=(13, 9))
    specifications = (
        ('l2_misses_total', 1000, 'L2 total miss requests (thousands)',
         'Measured-core L2; includes FDIP/PDIP and PTW'),
        ('l2_misses_cpu_i_d', 1000, 'CPU I + D miss requests (thousands)',
         'Measured-core L2; CPU instruction/data requestors only'),
        ('l2_l3_payload_bytes', 2**20, 'L2-L3 payload (MiB)',
         'Measured-core connection, both directions; excludes headers'),
        ('dram_total_bytes', 2**20, 'DRAM issued burst bytes (MiB)',
         'All system controllers/requestors; read + write'),
    )
    for ax, (key, scale, ylabel, subtitle) in zip(axes.flat, specifications):
        curves(ax, rows, key, sets, ways, scale)
        ax.axhline(reference[key] / scale, color='black', linestyle='--',
                   linewidth=1.2, label='HBE40K')
        ax.axhline(default[key] / scale, color='#666666', linestyle=':',
                   linewidth=1.4, label='Default S256W16')
        ax.set_ylabel(ylabel)
        ax.set_title(subtitle, fontsize=10)
        ax.set_ylim(bottom=0)
    axes[0, 0].legend(fontsize=8, ncol=2)
    fig.suptitle(title + ' | ROI L2 misses and traffic (lower is less)')
    zero = [r['configuration'] for r in rows if r['l2_zero_suppressed']]
    if zero:
        fig.text(0.5, 0.01, ', '.join(zero) + ': no ordinary L2 tag accesses in ROI; '
                 'uncacheable requests excluded. Zero misses do not prove capacity benefit.',
                 ha='center', fontsize=8)
    fig.tight_layout(rect=(0, 0.035 if zero else 0, 1, 1))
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
    links = []
    for n in names:
        label = LABELS.get(n, n)
        group = [r for r in rows if r['workload'] == n]
        stem = re.sub('[^a-zA-Z0-9_-]', '_', n)
        directory = a.out / 'workloads'
        write_csv(directory / (stem + '.csv'), group)
        plot_speedup(group, label, m['sets'], m['ways'], directory / (stem + '-speedup'))
        plot_memory(group, label, raw[n, 'HBE40K'], raw[n, 'S256W16'],
                    m['sets'], m['ways'], directory / (stem + '-memory'))
        links.append('<tr><td>' + html.escape(label) + '</td>' + ''.join(
            f'<td><a href="workloads/{stem}-{kind}.{ext}">{kind} {ext.upper()}</a></td>'
            for kind in ('speedup', 'memory') for ext in ('png', 'pdf')) + '</tr>')
    geo = [dict(configuration=arm, **{k: math.exp(sum(math.log(
        raw_row[k]) for raw_row in rows if raw_row['configuration'] == arm) / len(names))
        for k in SPEEDUPS}) for arm in arms]
    write_csv(a.out / 'geomean-speedup.csv', geo)
    plot_speedup(geo, 'GeoMean over 11 fixed SimPoints', m['sets'], m['ways'],
                 a.out / 'geomean-speedup')
    (a.out / 'index.html').write_text(
        '<!doctype html><meta charset="utf-8"><title>E2DV workload figures</title>'
        '<style>body{font:16px sans-serif;max-width:1100px;margin:35px auto}'
        'td,th{padding:10px;border:1px solid #ccc}table{border-collapse:collapse}</style>'
        '<h1>E2DV: figures for all 11 workloads</h1>'
        '<p>20 configurations per workload; 10M warmup / 100M ROI; PTW cache off. '
        'Default E2DV: S256W16, shared-tail, 43,712 B physical reservation. '
        'Archived Base PDIP uses a different binary/training architecture.</p>'
        '<p>Memory figures: total L2 misses; CPU I+D L2 misses; measured-core L2-L3 '
        'bidirectional payload; all-system DRAM issued read/write burst bytes. '
        'These traffic scopes are different; they must not be added together.</p>'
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
        figures=dict(workload_speedup=len(names), workload_memory=len(names),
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
