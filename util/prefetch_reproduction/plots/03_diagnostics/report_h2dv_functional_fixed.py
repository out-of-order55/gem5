#!/usr/bin/env python3
"""Validate complete workload rows and plot an incomplete functional matrix.

No cross-workload aggregate is published while any requested point is absent.
"""
import argparse
from collections import defaultdict, Counter
from datetime import datetime
import json
import math
from pathlib import Path
import re

from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import differences, read_run, write_csv
from common import stats_blocks
from h2dv_ducb_metrics import digest, read_metrics
from run_pdip_e2dv_matrix import backing_bytes


def load(path):
    return json.loads(path.read_text())


def accept(entry, root, warmup, measurement):
    run, arm = Path(entry['run']), entry['arm']
    exit_status = load(run / 'exit-status.json')
    assert exit_status['argv'] == entry['argv']
    assert Path(entry['argv'][0]).resolve() == (root / 'binary/gem5.fast').resolve()
    assert '--disable-ptw-cache' in entry['argv']
    cfg, data = read_run(run, warmup, measurement, False)
    board = cfg['board']
    h = board['cache_hierarchy']
    assert 'h2dv_bandit' not in board
    blocks = stats_blocks(run / 'stats.txt')
    assert not list(run.glob('*.sqlite*')) and not list(run.glob('*.db'))
    for core in board['processor']['cores']:
        tlb = core['core']['mmu']['l2']
        assert (tlb['size'], tlb['lookup_latency']) == (1536, 8)
    for i in (0, 2):
        assert [p['type'] for p in h['l1icaches'][i]['prefetcher']['prefetchers']] == ['FetchDirectedPrefetcher']
        q = h['l2caches'][i]['path'] + '.pdipMetadata.'
        assert all(b[q + k] == 0 for b in blocks for k in (
            'reads', 'writes', 'bytes', 'reservedBytes', 'transactionsStarted', 'transactionsCompleted'))
    prefetchers = h['l1icaches'][1]['prefetcher']['prefetchers']
    q = h['l2caches'][1]['path'] + '.pdipMetadata.'
    if arm == 'Base-FDIP':
        assert [p['type'] for p in prefetchers] == ['FetchDirectedPrefetcher']
        assert all(b[q + k] == 0 for b in blocks for k in ('reads', 'writes', 'bytes', 'reservedBytes'))
    else:
        assert [p['type'] for p in prefetchers] == ['FetchDirectedPrefetcher', 'PriorityDirectedPrefetcher']
        assert '--pdip-measurement-core-only' in entry['argv']
        pf = prefetchers[1]
        if arm == 'Base-PDIP':
            assert not pf['source_virtualization'] and not pf['e2dv_enabled']
            assert pf['event_trigger_training'] and not pf['buffered_trigger_training']
            assert (pf['table_sets'], pf['table_assoc'], pf['tag_bits'], pf['training_probability']) == (512, 8, 10, 25)
            assert all(b[q + k] == 0 for b in blocks for k in ('reads', 'writes', 'bytes', 'reservedBytes'))
        else:
            audited = read_metrics(run, warmup, measurement)
            assert math.isclose(data['ipc'], audited['ipc'], rel_tol=1e-12)
            assert (pf['local_entries'], pf['local_assoc']) == (256, 8)
            assert pf['e2dv_shared_tail'] and pf['e2dv_mapping'] == 'bit-reverse'
            assert not pf.get('e2dv_lazy_claim', False)
            size = 0 if arm == 'L1-only' else backing_bytes(entry['sets'], entry['ways'], True)
            assert pf['backing_size'] == size
            if arm != 'L1-only':
                assert (pf['e2dv_sets'], pf['e2dv_ways']) == (entry['sets'], entry['ways'])
                assert all(b[q + 'capacityRecords'] == entry['sets'] * entry['ways'] for b in blocks)
            assert all(b[q + 'reservedBytes'] == size for b in blocks)
    last = blocks[-1]
    key = 'board.cache_hierarchy.l3bus.pktSize_' + h['l2caches'][1]['path'] + '.mem_side_port::' + h['l3cache']['path'] + '.cpu_side_port'
    data.update(workload=entry['workload'], configuration=arm,
        config_sha256=digest(run / 'config.json'),
        l2_l3_gbs=last[key] / last['simTicks'] * last['simFreq'] / 1e9,
        dram_gbs=(last['board.memory.mem_ctrl.dram.dramBytesRead'] +
                  last['board.memory.mem_ctrl.dram.dramBytesWritten']) /
                 last['simTicks'] * last['simFreq'] / 1e9)
    return cfg, data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    root = a.experiment.resolve()
    m, status = load(root / 'manifest.json'), load(root / 'status.json')
    assert m['fixed_only'] and m['pdip_measurement_core_only']
    assert digest(root / 'binary/gem5.fast') == m['binary_sha256']
    warmup, measurement = m['warmup_insts'], m['measurement_insts']
    assert (warmup, measurement) == (10_000_000, 100_000_000)
    commands = load(root / 'commands.json')
    groups = defaultdict(list)
    for entry in commands:
        groups[entry['workload']].append(entry)
    expected = {f'S{s}W{w}' for s in (64, 128, 256, 512, 1024) for w in (4, 6, 8, 12, 16, 18)} | {'L1-only', 'Base-PDIP', 'Base-FDIP'}
    assert len(commands) == len(groups) * 33
    point_rows, summaries, checks = [], [], []
    interrupt_peer = re.compile(r'\.board\.processor\.cores\[[012]\]\.core\.interrupts\[0\]\.(pio|int_responder)\.peer')
    for name in m['workloads']:
        entries = groups[name]
        assert {r['arm'] for r in entries} == expected and len(entries) == 33
        counts = Counter(status['arms'][name + '/' + r['arm']] for r in entries)
        summary = dict(workload=name, completed=counts['complete'], failed=counts['failed'], total=33,
                       status='incomplete', fdip_ipc='', pdip_ipc='', pdip_vs_fdip_pct='',
                       best_configuration='', best_ipc='', best_vs_pdip_pct='', best_vs_fdip_pct='',
                       best_backing_configuration='', best_backing_vs_pdip_pct='',
                       s256w8_vs_pdip_pct='', s256w12_vs_pdip_pct='',
                       best_l2_l3_vs_pdip_pct='', best_dram_vs_pdip_pct='')
        summaries.append(summary)
        if counts['complete'] != 33:
            print(name, dict(counts), 'not ranked', flush=True)
            continue
        assert not residual(root / name), name
        configs, data = {}, {}
        try:
            for entry in entries:
                cfg, row = accept(entry, root, warmup, measurement)
                configs[entry['arm']], data[entry['arm']] = cfg, row
            inputs = ('--workload', '--sid', '--kernel', '--disk', '--checkpoint-dir', '--simpoint-dir')
            signature = lambda entry: tuple(entry['argv'][entry['argv'].index(flag) + 1] for flag in inputs)
            assert len({signature(entry) for entry in entries}) == 1
            for arm, cfg in configs.items():
                for path, before, after in differences(configs['S256W12'], cfg):
                    if path == '.board.readfile':
                        assert digest(Path(before)) == digest(Path(after))
                    elif interrupt_peer.fullmatch(path):
                        assert before.startswith('board.cache_hierarchy.membus.mem_side_ports[')
                        assert after.startswith('board.cache_hierarchy.membus.mem_side_ports[')
                    else:
                        assert any(s in path for s in ('.l1icaches[1].prefetcher.prefetchers',
                            '.pdip_metadata_controls', '.membus.mem_side_ports')), (name, arm, path)
        except Exception as error:
            summary['status'] = 'validation_failed'
            checks.append(dict(workload=name, passed=False, error=repr(error)))
            print(name, 'VALIDATION_FAILED', repr(error), flush=True)
            continue
        fdip, pdip = data['Base-FDIP']['ipc'], data['Base-PDIP']['ipc']
        fixed = [row for arm, row in data.items() if not arm.startswith('Base-')]
        best = max(fixed, key=lambda row: row['ipc'])
        backing = max((row for row in fixed if row['configuration'] != 'L1-only'), key=lambda row: row['ipc'])
        for row in data.values():
            row.update(speedup_vs_pdip=row['ipc'] / pdip, speedup_vs_fdip=row['ipc'] / fdip)
        summary.update(status='validated_complete', fdip_ipc=fdip, pdip_ipc=pdip,
            pdip_vs_fdip_pct=(pdip / fdip - 1) * 100,
            best_configuration=best['configuration'], best_ipc=best['ipc'],
            best_vs_pdip_pct=(best['ipc'] / pdip - 1) * 100,
            best_vs_fdip_pct=(best['ipc'] / fdip - 1) * 100,
            best_backing_configuration=backing['configuration'],
            best_backing_vs_pdip_pct=(backing['ipc'] / pdip - 1) * 100,
            s256w8_vs_pdip_pct=(data['S256W8']['ipc'] / pdip - 1) * 100,
            s256w12_vs_pdip_pct=(data['S256W12']['ipc'] / pdip - 1) * 100,
            best_l2_l3_vs_pdip_pct=(best['l2_l3_gbs'] / data['Base-PDIP']['l2_l3_gbs'] - 1) * 100,
            best_dram_vs_pdip_pct=(best['dram_gbs'] / data['Base-PDIP']['dram_gbs'] - 1) * 100)
        point_rows.extend(data.values())
        checks.append(dict(workload=name, passed=True, points=33,
            checks=['end marker and exit 0', '10M/100M stats blocks', 'CPU1 scope and PTW off',
                    'frozen binary path', 'same inputs and non-prefetch config',
                    'metadata layout/counter closure', 'no DB', 'no residual per-workload processes']))
        print(name, best['configuration'], f"{summary['best_vs_pdip_pct']:+.3f}% vs PDIP", flush=True)
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out / 'workload-summary.csv', summaries)
    if point_rows:
        write_csv(a.out / 'per-configuration.csv', point_rows)
    (a.out / 'validation.json').write_text(json.dumps(dict(checked_at=datetime.now().astimezone().isoformat(),
        experiment_complete=False, aggregates_published=False, snapshot_status=status,
        binary_sha256=m['binary_sha256'], workload_checks=checks,
        residual_processes=residual(root),
        limitation='Functional restore intervals; single run per geometry; best is an offline upper bound. Incomplete workload rows are not ranked.'), indent=2) + '\n')
    plot(a.out, summaries, point_rows)


def plot(out, summaries, points):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.colors import TwoSlopeNorm
    import numpy as np
    labels = ['L1-only'] + [f'S{s}W{w}' for s in (64, 128, 256, 512, 1024) for w in (4, 6, 8, 12, 16, 18)]
    by = {(row['workload'], row['configuration']): row for row in points}
    for ref in ('pdip', 'fdip'):
        data = np.array([[(by[row['workload'], arm]['speedup_vs_' + ref] - 1) * 100
                          if row['status'] == 'validated_complete' else np.nan for arm in labels]
                         for row in summaries])
        fig, ax = plt.subplots(figsize=(17, 12), layout='constrained')
        cmap = plt.get_cmap('RdBu_r').copy()
        cmap.set_bad('#dedede')
        im = ax.imshow(data, cmap=cmap, norm=TwoSlopeNorm(vmin=-10, vcenter=0, vmax=10), aspect='auto')
        ax.set_xticks(range(len(labels)), labels, rotation=90)
        ax.set_yticks(range(len(summaries)), [row['workload'].replace('benchbase-', '').replace('dacapo-', '').replace('renaissance-', '') +
            ('' if row['status'] == 'validated_complete' else f" [{row['completed']}/33]") for row in summaries])
        for y, row in enumerate(summaries):
            if row['status'] == 'validated_complete':
                x = labels.index(row['best_configuration'])
                ax.scatter(x, y, s=80, marker='*', facecolors='#ffe66d', edgecolors='black', linewidths=.6)
                change = (by[row['workload'], row['best_configuration']]['speedup_vs_' + ref] - 1) * 100
                ax.text(len(labels) - .25, y, f" {row['best_configuration']}  {change:+.2f}%", va='center', fontsize=8)
        ax.set_xlim(-.5, len(labels) + 5)
        for x in [0.5, 6.5, 12.5, 18.5, 24.5]:
            ax.axvline(x, color='white', linewidth=1)
        title = f'Functional H2DV fixed configurations: IPC change vs matched Base {ref.upper()}'
        ax.set_title(title + '\nComplete workload rows only | star: best of 31 | gray: unfinished/failed | colors clipped at +/-10% | no GeoMean')
        fig.colorbar(im, ax=ax, label='IPC change (%)', extend='both', shrink=.75)
        for extension in ('png', 'pdf'):
            fig.savefig(out / f'configuration-heatmap-vs-{ref}.{extension}', dpi=160)
        plt.close(fig)


if __name__ == '__main__':
    main()
