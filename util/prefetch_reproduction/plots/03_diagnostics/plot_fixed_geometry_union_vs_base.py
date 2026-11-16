#!/usr/bin/env python3
"""Validate and plot historical fixed geometries, preserving source boundaries.

The E2DV all-core sweep and H2DV measurement-core sweep are not one controlled
experiment. Overlapping E2DV 12-way points are exported separately. Incomplete
points remain gray; this report deliberately computes no aggregate or ranking.
"""
import argparse
import csv
import json
import math
import sys
from datetime import datetime
from pathlib import Path

from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import read_run
from h2dv_ducb_metrics import digest, read_metrics
from report_h2dv_ipc_results import checked_base
from common import stats_blocks

SETS = (64, 128, 256, 512, 1024)
WAYS = (4, 6, 8, 12, 16, 18)
NAMES = (
    'verilator', 'kafka.final', 'benchbase-tpcc2.no_security_features',
    'tomcat.dacapo-new', 'benchbase-ycsb', 'benchbase-twitter',
    'benchbase-voter', 'benchbase-smallbank', 'benchbase-tatp',
    'benchbase-sibench', 'benchbase-noop',
)
WARMUP, MEASUREMENT = 10_000_000, 100_000_000


def load(path):
    return json.loads(path.read_text())


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def input_scope(argv):
    keys = ('--workload', '--sid', '--kernel', '--disk', '--checkpoint-dir',
            '--simpoint-dir', '--warmup-insts', '--measurement-insts')
    return {key: argv[argv.index(key) + 1] for key in keys}


def check_l1_only(run, cfg):
    """Require retained local activity and zero backing activity in both blocks."""
    read_metrics(run, WARMUP, MEASUREMENT)  # Metadata/DRAM/FEC closure and DBs.
    h = cfg['board']['cache_hierarchy']
    assert not h.get('h2dv_bandit'), run
    blocks = stats_blocks(run / 'stats.txt')
    for core, (ic, l2) in enumerate(zip(h['l1icaches'], h['l2caches'])):
        pf = ic['prefetcher']['prefetchers'][1]
        assert pf['local_entries'] == 256 and pf['local_assoc'] == 8, run
        assert (pf['e2dv_sets'], pf['e2dv_ways']) == (256, 12), run
        assert pf['backing_size'] == (0 if core == 1 else 32768), run
        q = l2['path'] + '.pdipMetadata.'
        for block in blocks:
            assert block[q + 'reservedBytes'] == pf['backing_size'], run
            assert block[q + 'capacityRecords'] == (0 if core == 1 else 3072), run
            if core == 1:
                for key in ('reads', 'writes', 'bytes', 'dataReadLines',
                            'dataWriteLines', 'transactionsStarted',
                            'transactionsCompleted'):
                    assert block[q + key] == 0, (run, key)
                for key in ('trainingEvents', 'tableLookups'):
                    assert block[pf['path'] + '.' + key] > 0, (run, key)


def plot(out, rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.colors import Normalize

    values = {(r['workload'], r['configuration']): r['ipc_change_pct']
              for r in rows if r['status'] == 'complete'}
    limit = max(1, max(abs(v) for v in values.values()))
    cmap = plt.get_cmap('RdYlGn').copy()
    cmap.set_bad('#d9d9d9')
    norm = Normalize(-limit, limit)
    fig = plt.figure(figsize=(21, 20))
    outer = fig.add_gridspec(4, 3, left=.055, right=.91, bottom=.065,
                            top=.925, wspace=.29, hspace=.40)
    axes = []
    for index, name in enumerate(NAMES):
        sub = outer[index // 3, index % 3].subgridspec(2, 1,
                    height_ratios=(5, 1), hspace=.48)
        ax = fig.add_subplot(sub[0]); axes.append(ax)
        data = np.array([[values.get((name, f'S{s}W{w}'), np.nan)
                          for w in WAYS] for s in SETS])
        im = ax.imshow(data, cmap=cmap, norm=norm, aspect='auto')
        title = name.removeprefix('benchbase-').replace('.no_security_features', '')
        ax.set_title(title, fontsize=13, fontweight='bold', pad=9)
        ax.set_xticks(range(len(WAYS)), [str(w) + ('*' if w in (4, 8, 16) else '')
                                          for w in WAYS], fontsize=10)
        ax.set_yticks(range(len(SETS)), [str(s) for s in SETS], fontsize=10)
        ax.set_ylabel('Sets', fontsize=10)
        ax.set_xlabel('Ways (* = all-core historical sweep)', fontsize=9, labelpad=3)
        ax.set_xticks(np.arange(-.5, len(WAYS), 1), minor=True)
        ax.set_yticks(np.arange(-.5, len(SETS), 1), minor=True)
        ax.grid(which='minor', color='white', linewidth=1.1)
        ax.tick_params(which='minor', bottom=False, left=False)
        for y in range(len(SETS)):
            for x in range(len(WAYS)):
                v = data[y, x]
                color = 'white' if np.isfinite(v) and abs(v) > .77 * limit else '#151515'
                label = f'{v:+.2f}%' if np.isfinite(v) else 'timeout'
                ax.text(x, y, label, ha='center', va='center', fontsize=8.2, color=color)
        strip = fig.add_subplot(sub[1]); axes.append(strip)
        v = values[name, 'L1-only']
        strip.imshow([[v]], cmap=cmap, norm=norm, aspect='auto')
        strip.set_xticks([]); strip.set_yticks([])
        strip.text(0, 0, f'L1-only (core 1):  {v:+.2f}%', ha='center', va='center',
                   fontsize=10, color='white' if abs(v) > .77 * limit else '#151515')
        for spine in strip.spines.values(): spine.set_color('#888888')
    note = fig.add_subplot(outer[-1, -1]); note.axis('off')
    note.text(0, 1,
        'Fixed configurations only\n\n'
        'Cell = (fixed IPC / Base PDIP IPC - 1) x 100%\n'
        'Green: faster; red: slower\n'
        'Shared symmetric scale, no clipping\n\n'
        '4*, 8*, 16*: E2DV, all cores vary\n'
        '6, 12, 18: H2DV, only core 1 varies\n'
        'L1-only: core 1 backing disabled\n'
        'Local table: 256 entries / 8 ways\n\n'
        '339 / 341 complete points; 2 gray timeouts\n'
        'Smallbank: S128W16, S256W16\n'
        'No aggregate or best-config ranking\n\n'
        '10M warmup / 100M ROI; PTW cache off\n'
        'Historical Base PDIP denominator\n'
        'Different binaries / training / core scope:\n'
        'descriptive comparison only.',
        va='top', fontsize=11, linespacing=1.45)
    fig.suptitle('Fixed configurations | IPC change vs archived Base PDIP (%)',
                 fontsize=20, y=.978)
    fig.text(.5, .950, '11 workloads | 30 geometries + L1-only | mixed historical sources, not one controlled sweep',
             ha='center', fontsize=12, color='#555555')
    cax = fig.add_axes([.935, .18, .015, .62])
    fig.colorbar(im, cax=cax, label='IPC change vs Base PDIP (%)')
    fig.text(.055, .027,
             '12-way cells use the H2DV core-1 sweep. Overlapping historical E2DV 12-way measurements are retained in a separate CSV.',
             fontsize=10, color='#555555')
    for ext in ('png', 'pdf'):
        fig.savefig(out / f'all-workloads-speedup-vs-base-pdip.{ext}', dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--e2dv', required=True, type=Path)
    parser.add_argument('--h2dv', required=True, type=Path)
    parser.add_argument('--l1-only', required=True, type=Path)
    parser.add_argument('--base-registry', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    roots = {'e2dv-all-cores': args.e2dv.resolve(), 'h2dv-core1': args.h2dv.resolve(),
             'l1-only-core1': args.l1_only.resolve()}
    assert not args.out.exists(), args.out
    registry = load(args.base_registry)
    assert registry['status'] == 'validated' and not registry['ptw_cache_enabled']
    assert registry['warmup'] == WARMUP and registry['measurement'] == MEASUREMENT
    assert digest(Path(registry['binary_path'])) == registry['binary_sha256']
    bases = {n: checked_base(registry, n, WARMUP, MEASUREMENT) for n in NAMES}
    rows, overlaps, evidence = [], [], {}
    scopes, hashes = {}, {}
    for family, root in roots.items():
        live = residual(root)
        assert not live, (root, live)
        commands = load(root / 'commands.json')
        if family != 'e2dv-all-cores':
            manifest = load(root / 'manifest.json')
            status = load(root / 'status.json')
            assert status['completed'] == status['total'] == manifest['runs']
            assert status['failed'] == 0
        else:
            manifest = load(root / 'matrix.json')
        assert manifest['warmup_insts'] == WARMUP
        assert manifest['measurement_insts'] == MEASUREMENT
        binaries = {}
        expected = len(NAMES) * (20 if family == 'e2dv-all-cores' else
                                 15 if family == 'h2dv-core1' else 1)
        selected = [c for c in commands if c.get('arm') != 'online']
        assert len(selected) == expected, (root, len(selected), expected)
        complete = 0; failed = []; times = []
        for c in selected:
            run = Path(c['run'])
            scope = input_scope(c['argv']); name = run.parent.name
            assert name in NAMES and run.name == 'simpoint-' + str(bases[name][0]['sid'])
            if name in scopes:
                assert scope == scopes[name], (run, 'input scope mismatch')
            scopes[name] = scope
            binary = c['argv'][0]
            if binary not in hashes:
                hashes[binary] = digest(Path(binary))
            binaries[binary] = hashes[binary]
            if family != 'e2dv-all-cores':
                assert hashes[binary] == manifest['binary_sha256'], binary
            arm = c.get('arm', run.relative_to(root).parts[0])
            state = load(run / 'exit-status.json')
            good = state.get('complete') and state.get('returncode', state.get('exit_code')) == 0
            row = dict(workload=name, configuration=arm, source_family=family,
                       sets='' if arm == 'L1-only' else int(arm[1:].split('W')[0]),
                       ways='' if arm == 'L1-only' else int(arm.split('W')[1]),
                       status='complete' if good else 'timeout' if state.get('timeout') else 'failed',
                       base_pdip_ipc=bases[name][2]['ipc'], fixed_ipc='', ipc_ratio='',
                       ipc_change_pct='', instructions='', cycles='', backing_bytes='',
                       stats_sha256='', config_sha256='', binary_sha256=hashes[binary], run=str(run))
            if good:
                cfg, d = read_run(run, WARMUP, MEASUREMENT, family != 'l1-only-core1')
                h = cfg['board']['cache_hierarchy']
                assert not h.get('h2dv_bandit'), run
                for core, ic in enumerate(h['l1icaches']):
                    pf = ic['prefetcher']['prefetchers'][1]
                    ns, nw = (row['sets'], row['ways']) if family == 'e2dv-all-cores' or (
                        family == 'h2dv-core1' and core == 1) else (256, 12)
                    assert (pf['e2dv_sets'], pf['e2dv_ways']) == (ns, nw), run
                    assert pf['e2dv_shared_tail'] and pf['e2dv_mapping'] == 'bit-reverse', run
                if family == 'l1-only-core1':
                    check_l1_only(run, cfg)
                ratio = d['ipc'] / row['base_pdip_ipc']
                assert math.isfinite(ratio) and ratio > 0
                row.update(fixed_ipc=d['ipc'], ipc_ratio=ratio, ipc_change_pct=100*(ratio-1),
                           instructions=d['instructions'], cycles=d['cycles'],
                           backing_bytes=h['l1icaches'][1]['prefetcher']['prefetchers'][1]['backing_size'],
                           stats_sha256=d['stats_sha256'], config_sha256=digest(run / 'config.json'))
                complete += 1
            else:
                failed.append(dict(workload=name, configuration=arm, status=row['status'], run=str(run)))
            times.append((run / 'exit-status.json').stat().st_mtime)
            (overlaps if family == 'e2dv-all-cores' and row['ways'] == 12 else rows).append(row)
        evidence[family] = dict(root=str(root), complete=complete, total=expected,
            incomplete=failed, residual_processes=live, binary_sha256=binaries,
            last_exit_status_at=datetime.fromtimestamp(max(times)).astimezone().isoformat(),
            retries=0, retry_evidence='one exit-status record per saved command; no retry entries')
        print(f'{family}: {complete}/{expected} validated', flush=True)
    expected_keys = {(n, f'S{s}W{w}') for n in NAMES for s in SETS for w in WAYS}
    expected_keys |= {(n, 'L1-only') for n in NAMES}
    assert len(rows) == len(expected_keys) == 341
    assert {(r['workload'], r['configuration']) for r in rows} == expected_keys
    # Never silently omit a newly failed point or change this snapshot's note.
    missing = {(r['workload'], r['configuration'], r['status']) for r in rows if r['status'] != 'complete'}
    assert missing == {('benchbase-smallbank', f'S{s}W16', 'timeout') for s in (128, 256)}, missing
    assert all(not residual(root) for root in roots.values())
    args.out.mkdir(parents=True, exist_ok=False)
    write_csv(args.out / 'fixed-configurations-vs-base-pdip.csv', rows)
    write_csv(args.out / 'overlapping-e2dv-12way-vs-base-pdip.csv', overlaps)
    validation = dict(checked_at=datetime.now().astimezone().isoformat(),
        command_argv=sys.argv, plotted_complete=339, plotted_total=341,
        aggregate_computed=False, source_validation=evidence,
        base_version=registry['measurement_version'], base_binary_sha256=registry['binary_sha256'],
        input_scope=scopes, intervals=dict(warmup=WARMUP, measurement=MEASUREMENT),
        limitation='Historical descriptive comparison across binary/training/core-scope differences; '
                   'not a controlled sweep. Two timeouts excluded from values; no aggregate or ranking.',
        l1_only_checks=['Both stats blocks: zero backing reservation, capacity, reads, writes and transactions',
                        'Positive local training and lookup; local 256 entries / 8 ways',
                        'Other cores retain S256W12; PTW off; no online controller',
                        'Final ROI block; metadata, FEC and DRAM closure; SQLite integrity'])
    (args.out / 'validation.json').write_text(json.dumps(validation, indent=2) + '\n')
    plot(args.out, rows)
    print(f'Wrote {args.out}: 339/341 cells + 55 overlapping historical 12-way points')


if __name__ == '__main__':
    main()
