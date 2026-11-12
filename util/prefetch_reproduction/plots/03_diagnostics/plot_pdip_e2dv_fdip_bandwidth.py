#!/usr/bin/env python3
"""Compare accepted E2DV traffic and bandwidth with the selected historical FDIP."""
import argparse
import csv
import html
import json
import math
import sys
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from analyze_pdip_e2dv_matched import digest, differences, read_run, write_csv
from common import stats_blocks
from plot_pdip_e2dv_workloads import LABELS, ZERO_NOTE, heatmap, save

SPECS = (
    ('l2_l3_payload_bytes', 'L2-L3 payload bytes', 'l2-l3-traffic', 'MiB', 2**20),
    ('dram_total_bytes', 'DRAM issued read + write burst bytes', 'dram-traffic', 'MiB', 2**20),
    ('l2_l3_payload_GB_per_second', 'L2-L3 average bandwidth', 'l2-l3-bandwidth', 'GB/s', 1),
    ('dram_GB_per_second', 'DRAM average bandwidth', 'dram-bandwidth', 'GB/s', 1),
)
CAVEAT = ('Historical FDIP uses a different binary; cross-version descriptive comparison. '
          'Lower bandwidth alone does not imply better performance.')


def fdip_metrics(run, archive, hashes, warmup, measurement):
    for filename in ('stats.txt', 'config.json', 'gem5.log', 'exit-status.json'):
        f = run / filename
        assert digest(f) == hashes[str(f.relative_to(archive))], f
    cfg, perf = read_run(run, warmup, measurement, False)
    h = cfg['board']['cache_hierarchy']
    assert len(h['l1icaches'][1]['prefetcher']['prefetchers']) == 1, run
    s = stats_blocks(run / 'stats.txt')[-1]
    seconds = s['simTicks'] / s['simFreq']
    assert seconds > 0
    l2, l3, bus = h['l2caches'][1]['path'], h['l3cache']['path'], h['l3bus']['path']
    payload = int(s[bus + '.pktSize_' + l2 + '.mem_side_port::' + l3 + '.cpu_side_port'])
    assert 0 <= payload <= s[bus + '.pktSize::total']
    controllers = cfg['board']['memory']['mem_ctrl']
    if isinstance(controllers, dict):
        controllers = [controllers]
    reads = writes = 0
    for ctrl in controllers:
        dram = ctrl['dram']
        prefix = dram['path'] + '.'
        burst = dram['device_bus_width'] * dram['devices_per_rank'] * dram['burst_length'] // 8
        rd, wr = int(s[prefix + 'dramBytesRead']), int(s[prefix + 'dramBytesWritten'])
        assert rd == int(s[prefix + 'readBursts']) * burst
        assert wr == int(s[prefix + 'writeBursts']) * burst
        reads += rd
        writes += wr
    return cfg, dict(**perf, roi_seconds=seconds, l2_l3_payload_bytes=payload,
                     dram_total_bytes=reads + writes,
                     l2_l3_payload_GB_per_second=payload / seconds / 1e9,
                     dram_GB_per_second=(reads + writes) / seconds / 1e9)


def plot(rows, names, reference, key, label, scale, unit, sets, ways, path):
    change = key + '_change_vs_fdip_pct'
    limit = max(0.01, *(abs(r[change]) for r in rows))
    fig, axes = plt.subplots(math.ceil((len(names) + 1) / 3), 3, figsize=(15, 18))
    for ax, name in zip(axes.flat, names):
        im = heatmap(ax, [r for r in rows if r['workload'] == name], change,
                     sets, ways, limit)
        base = reference[name][key] / scale
        ax.set_title(f'{LABELS.get(name, name)} | FDIP {base:,.3f} {unit}', fontsize=11)
    for ax in list(axes.flat)[len(names):]:
        ax.axis('off')
    list(axes.flat)[len(names)].text(0, 0.93,
        'Each panel: one workload\nRows: sets; columns: ways\nCells: change vs historical FDIP (%)\n\n'
        'Green: fewer bytes / lower GB/s\nRed: more bytes / higher GB/s\nShared symmetric scale; no clipping\n\n'
        'L2-L3: measured core, bidirectional\nDRAM: all controllers, read + write\n'
        'Bandwidth uses exact ROI ticks\n\n10M warmup / 100M measurement\nPTW cache off\n'
        'Default E2DV: S256W16', va='top', fontsize=11, linespacing=1.5)
    fig.suptitle('E2DV vs historical FDIP | ' + label + ' change (%)', fontsize=17, y=0.985)
    fig.text(0.5, 0.026, CAVEAT, ha='center', fontsize=9)
    fig.text(0.5, 0.012, ZERO_NOTE, ha='center', fontsize=8)
    fig.subplots_adjust(left=0.065, right=0.88, top=0.94, bottom=0.06, hspace=0.22, wspace=0.22)
    fig.colorbar(im, cax=fig.add_axes((0.91, 0.21, 0.018, 0.58)), label='Change vs historical FDIP (%)')
    save(fig, path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--analysis', type=Path, required=True)
    p.add_argument('--fdip-archive', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    a.fdip_archive = a.fdip_archive.resolve()
    validated = json.loads((a.analysis / 'validation.json').read_text())
    assert validated['passed'] and validated['completed'] == validated['total'] == 231
    assert not validated['residual_processes']
    matrix = Path(validated['matrix'])
    m = json.loads((matrix / 'matrix.json').read_text())
    av = json.loads((a.fdip_archive / 'archive-validation.json').read_text())
    assert av['passed'] and av['completed'] == av['expected'] and not av['residual_processes']
    source = list(csv.DictReader((a.analysis / 'all-configurations.csv').open()))
    names = list(dict.fromkeys(r['workload'] for r in source))
    fdip_points = {r['workload']: r for r in csv.DictReader((a.fdip_archive / 'baseline-fdip.csv').open())}
    reference, cfg_diffs, completion = {}, {}, []
    for name in names:
        point = fdip_points[name]
        run = a.fdip_archive / 'formal' / name / 'fdip' / ('simpoint-' + point['sid'])
        cfg, ref = fdip_metrics(run, a.fdip_archive, av['sha256'],
                               m['warmup_insts'], m['measurement_insts'])
        assert math.isclose(ref['ipc'], float(point['ipc']), rel_tol=1e-12)
        reference[name] = dict(workload=name, **ref)
        candidate = next(r for r in source if r['workload'] == name and r['configuration'] == 'S256W16')
        assert Path(candidate['run']).name == run.name
        cfg_diffs[name] = differences(cfg, json.loads((Path(candidate['run']) / 'config.json').read_text()))
        completion.append((run / 'exit-status.json').stat().st_mtime)
    accepted = {(e['workload'], e['configuration']): e for e in validated['evidence']}
    rows = []
    for r in source:
        assert digest(Path(r['run']) / 'stats.txt') == r['stats_sha256'] == accepted[r['workload'], r['configuration']]['stats_sha256']
        ref = reference[r['workload']]
        row = dict(workload=r['workload'], configuration=r['configuration'],
                   roi_seconds=float(r['roi_seconds']), fdip_roi_seconds=ref['roi_seconds'])
        for key, *_ in SPECS:
            value = float(r[key])
            assert ref[key] > 0
            row[key], row['fdip_' + key] = value, ref[key]
            row[key + '_change_vs_fdip_pct'] = 100 * (value / ref[key] - 1)
        for key, *_ in SPECS[2:]:
            byte_key = 'l2_l3_payload_bytes' if key.startswith('l2') else 'dram_total_bytes'
            assert math.isclose(row[key], float(r[byte_key]) / row['roi_seconds'] / 1e9, rel_tol=1e-12)
        row['stats_sha256'] = r['stats_sha256']
        rows.append(row)
    assert len(rows) == len(names) * len(m['sets']) * len(m['ways']) == 220
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out / 'all-configurations-vs-fdip.csv', rows)
    write_csv(a.out / 'default-e2dv-vs-fdip.csv', [r for r in rows if r['configuration'] == 'S256W16'])
    write_csv(a.out / 'fdip-reference.csv', list(reference.values()))
    for key, label, suffix, unit, scale in SPECS:
        plot(rows, names, reference, key, label, scale, unit, m['sets'], m['ways'], a.out / suffix)
    (a.out / 'index.html').write_text('<!doctype html><meta charset="utf-8"><title>E2DV vs FDIP</title>'
        '<h1>E2DV vs historical FDIP: traffic and bandwidth</h1><p>' + html.escape(CAVEAT) + '</p><p>' +
        html.escape(ZERO_NOTE) + '</p><p>Rows: sets; columns: ways. Bandwidth: decimal GB/s, bytes divided by ROI time. '
        'L2-L3 is measured-core bidirectional payload without headers; DRAM is all-system issued bursts.</p>' +
        ''.join(f'<p>{html.escape(label)}: <a href="{suffix}.png">PNG</a> | '
                f'<a href="{suffix}.pdf">PDF</a></p>' for _, label, suffix, *_ in SPECS) +
        '<p><a href="default-e2dv-vs-fdip.csv">Default E2DV vs FDIP</a> | '
        '<a href="all-configurations-vs-fdip.csv">All configurations</a></p>')
    evidence = dict(passed=True, validated_at=datetime.now().astimezone().isoformat(),
        candidate_completed=validated['completed'], candidate_total=validated['total'],
        candidate_completed_at=validated['completed_at'], candidate_failed=validated['failed'],
        candidate_retries=validated['retries'], candidate_residual_processes=validated['residual_processes'],
        fdip_completed=len(reference), fdip_total=len(names), fdip_failed=0,
        fdip_last_completed_at=datetime.fromtimestamp(max(completion)).astimezone().isoformat(),
        fdip_archive=str(a.fdip_archive), fdip_binary_sha256=av['binary_sha256'],
        candidate_binary_sha256=validated['binary_sha256'], caveat=CAVEAT,
        candidate_csv_sha256=digest(a.analysis / 'all-configurations.csv'),
        source_analysis=str(a.analysis.resolve()), configuration_differences=cfg_diffs,
        fdip_evidence=list(reference.values()), command=[sys.executable, *sys.argv])
    (a.out / 'validation.json').write_text(json.dumps(evidence, indent=2) + '\n')
    for r in rows:
        if r['configuration'] == 'S256W16':
            print(r['workload'], *(f'{r[k + "_change_vs_fdip_pct"]:+.2f}%' for k, *_ in SPECS))
    print('Output:', a.out)


if __name__ == '__main__':
    main()
