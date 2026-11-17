#!/usr/bin/env python3
"""Accept a complete fresh core1 fixed matrix; compare same-batch PDIP and archived FDIP."""
import argparse
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import re

from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import differences, read_run
from common import stats_blocks
from h2dv_ducb_metrics import digest, read_metrics
from run_pdip_e2dv_matrix import backing_bytes


def load(path):
    return json.loads(Path(path).read_text())


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader(); writer.writerows(rows)


def geo(values):
    values = list(values)
    return math.exp(sum(math.log(v) for v in values) / len(values))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--fdip-registry', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args(); root = a.experiment.resolve()
    assert not a.out.exists()
    m, status = load(root/'manifest.json'), load(root/'status.json')
    assert status['completed'] == status['total'] == m['runs'] == 352 and not status['failed']
    assert not residual(root)
    assert digest(root/'binary/gem5.fast') == m['binary_sha256']
    assert m['fixed_only'] and m['pdip_measurement_core_only']
    warmup, measurement = m['warmup_insts'], m['measurement_insts']
    assert (warmup, measurement) == (10_000_000, 100_000_000)
    names, labels = m['workloads'], m['configuration_labels']
    assert len(names) == 11 and len(labels) == 32 and 'Base-PDIP' in labels
    commands = load(root/'commands.json')
    assert len(commands) == len({(r['workload'], r['arm']) for r in commands}) == 352
    data, configs, argv_by_workload, times = {}, {}, {}, []
    for entry in commands:
        name, arm, run = entry['workload'], entry['arm'], Path(entry['run'])
        assert name in names and arm in labels
        e = load(run/'exit-status.json')
        assert e['complete'] and e['returncode'] == 0 and e['argv'] == entry['argv']
        assert Path(entry['argv'][0]).resolve() == (root/'binary/gem5.fast').resolve()
        assert '--disable-ptw-cache' in entry['argv'] and '--pdip-measurement-core-only' in entry['argv']
        cfg, d = read_run(run, warmup, measurement, False)
        b = cfg['board']; h = b['cache_hierarchy']; blocks = stats_blocks(run/'stats.txt')
        assert 'h2dv_bandit' not in b
        for i in (0, 2):
            assert [p['type'] for p in h['l1icaches'][i]['prefetcher']['prefetchers']] == ['FetchDirectedPrefetcher']
            q = h['l2caches'][i]['path'] + '.pdipMetadata.'
            assert all(s[q+k] == 0 for s in blocks for k in (
                'reservedBytes', 'reads', 'writes', 'bytes', 'transactionsStarted', 'transactionsCompleted'))
        p = h['l1icaches'][1]['prefetcher']['prefetchers'][1]
        q = h['l2caches'][1]['path'] + '.pdipMetadata.'
        if arm == 'Base-PDIP':
            assert not p['source_virtualization'] and not p['e2dv_enabled']
            assert p['event_trigger_training'] and not p['buffered_trigger_training']
            assert (p['table_sets'], p['table_assoc'], p['tag_bits'], p['training_probability']) == (512, 8, 10, 25)
            assert all(s[q+k] == 0 for s in blocks for k in ('reservedBytes', 'reads', 'writes', 'bytes'))
            expected_bytes = 0
        else:
            audited = read_metrics(run, warmup, measurement)
            assert math.isclose(d['ipc'], audited['ipc'], rel_tol=1e-12)
            assert p['source_virtualization'] and (p['local_entries'], p['local_assoc']) == (256, 8)
            if arm == 'L1-only':
                expected_bytes = 0
                assert p['backing_size'] == 0
                assert all(s[q+k] == 0 for s in blocks for k in ('reads', 'writes', 'bytes'))
            else:
                ns, nw = entry['sets'], entry['ways']
                assert arm == f'S{ns}W{nw}' and (p['e2dv_sets'], p['e2dv_ways']) == (ns, nw)
                expected_bytes = backing_bytes(ns, nw, True)
                assert p['backing_size'] == expected_bytes
                assert all(s[q+'capacityRecords'] == ns*nw for s in blocks)
                assert blocks[-1][q+'reads'] > 0
            assert all(s[q+'reservedBytes'] == expected_bytes for s in blocks)
        assert not list(run.glob('*.sqlite*')) and not list(run.glob('*.db'))
        d.update(workload=name, configuration=arm, config_sha256=digest(run/'config.json'),
            backing_bytes=expected_bytes, sets=entry.get('sets', 0), ways=entry.get('ways', 0))
        data[name, arm], configs[name, arm] = d, cfg
        times.append((run/'exit-status.json').stat().st_mtime)
        inputs = {f: entry['argv'][entry['argv'].index(f)+1] for f in (
            '--workload', '--sid', '--kernel', '--disk', '--checkpoint-dir', '--simpoint-dir')}
        if name in argv_by_workload: assert argv_by_workload[name] == inputs
        argv_by_workload[name] = inputs
    # All non-prefetch configuration and readfile contents must match within a workload.
    interrupts = re.compile(r'\.board\.processor\.cores\[[012]\]\.core\.interrupts\[0\]\.(pio|int_responder)\.peer')
    for name in names:
        anchor = configs[name, 'S256W12']
        for arm in labels:
            for path, before, after in differences(anchor, configs[name, arm]):
                if path == '.board.readfile':
                    assert digest(before) == digest(after)
                elif interrupts.fullmatch(path):
                    assert before.startswith('board.cache_hierarchy.membus.mem_side_ports[')
                    assert after.startswith('board.cache_hierarchy.membus.mem_side_ports[')
                else:
                    assert any(k in path for k in ('.l1icaches[1].prefetcher.prefetchers[1].',
                        '.pdip_metadata_controls', '.membus.mem_side_ports')), (name, arm, path)
    registry = load(a.fdip_registry)
    assert registry['status'] == 'validated' and not registry['params']['ptw_cache_enabled']
    assert (registry['warmup'], registry['measurement']) == (warmup, measurement)
    assert digest(registry['binary_path']) == registry['binary_sha256']
    archive_validation = load(registry['acceptance'])
    assert archive_validation['passed']
    fdip, fdip_diffs = {}, {}
    for name in names:
        r = next(r for r in registry['runs'] if r['workload'] == name and r['arm'] == 'fdip')
        run = Path(registry['experiment_root'])/r['path']
        for file in ('config.json', 'stats.txt'):
            rel = str((run/file).relative_to(registry['experiment_root']))
            assert digest(run/file) == archive_validation['sha256'][rel]
        cfg, d = read_run(run, warmup, measurement, False)
        assert math.isclose(d['ipc'], r['ipc'], rel_tol=1e-12)
        assert run.name == Path(data[name, 'Base-PDIP']['run']).name
        assert digest(cfg['board']['readfile']) == digest(configs[name, 'Base-PDIP']['board']['readfile'])
        fdip[name] = d
        fdip_diffs[name] = differences(cfg, configs[name, 'Base-PDIP'])
    # Aggregate only after the complete matrix and all references pass acceptance.
    rows = []
    for arm in labels:
        for name in names:
            d = data[name, arm]
            rows.append(dict(d, fdip_ipc=fdip[name]['ipc'], pdip_ipc=data[name, 'Base-PDIP']['ipc'],
                speedup_vs_fdip=d['ipc']/fdip[name]['ipc'],
                speedup_vs_pdip=d['ipc']/data[name, 'Base-PDIP']['ipc']))
    summaries = [dict(configuration=arm, workloads=len(names),
        geomean_speedup_vs_fdip=geo(r['speedup_vs_fdip'] for r in rows if r['configuration']==arm),
        geomean_speedup_vs_pdip=geo(r['speedup_vs_pdip'] for r in rows if r['configuration']==arm)) for arm in labels]
    fixed = [arm for arm in labels if arm != 'Base-PDIP']
    best = [max((r for r in rows if r['workload']==name and r['configuration'] in fixed), key=lambda r:r['ipc']) for name in names]
    best_summary = dict(configuration='Per-workload best of 31 (offline upper bound)', workloads=len(names),
        geomean_speedup_vs_fdip=geo(r['speedup_vs_fdip'] for r in best),
        geomean_speedup_vs_pdip=geo(r['speedup_vs_pdip'] for r in best))
    assert not residual(root)
    a.out.mkdir(parents=True)
    write_csv(a.out/'all-configurations.csv', rows)
    write_csv(a.out/'geomean.csv', summaries + [best_summary])
    write_csv(a.out/'best-per-workload.csv', best)
    write_csv(a.out/'references.csv', [dict(workload=n, fdip_ipc=fdip[n]['ipc'],
        pdip_ipc=data[n, 'Base-PDIP']['ipc'], fdip_run=fdip[n]['run'], pdip_run=data[n, 'Base-PDIP']['run']) for n in names])
    for ref in ('fdip', 'pdip'):
        matrix = [dict(workload=n, **{arm:next(r['speedup_vs_'+ref] for r in rows
            if r['workload']==n and r['configuration']==arm) for arm in labels}) for n in names]
        matrix.append(dict(workload='GeoMean', **{s['configuration']:s['geomean_speedup_vs_'+ref] for s in summaries}))
        write_csv(a.out/f'speedup-vs-{ref}-matrix.csv', matrix)
    validation = dict(passed=True, completed=352, total=352, failures=0, retries=0,
        completed_at=datetime.fromtimestamp(max(times)).astimezone().isoformat(),
        checked_at=datetime.now().astimezone().isoformat(), residual_processes=[],
        binary_sha256=m['binary_sha256'], fdip_binary_sha256=registry['binary_sha256'],
        fdip_registry=str(a.fdip_registry.resolve()), fdip_configuration_differences=fdip_diffs,
        source_manifest_sha256=digest(root/'manifest.json'), command_argv=__import__('sys').argv,
        limitations=['FDIP is the user-selected historical cross-binary reference; no same-binary FDIP arm in this batch.',
            'PDIP reference is the freshly measured same-binary core1-only Base-PDIP arm.',
            '31 fixed configurations, each has 11 workloads, one SimPoint per workload, no repeated trials.',
            'Per-workload best is an offline upper bound, not one universal fixed configuration.'])
    (a.out/'validation.json').write_text(json.dumps(validation, indent=2)+'\n')
    plot(a.out, rows, summaries, names, labels)
    print(json.dumps(dict(validation={k:v for k,v in validation.items() if k!='fdip_configuration_differences'},
        geomean=summaries, best_per_workload_geomean=best_summary),indent=2))


def plot(out, rows, summaries, names, labels):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    short = lambda n:n.removeprefix('benchbase-').replace('.no_security_features','').replace('.final','').replace('.dacapo-new','')
    for ref in ('fdip', 'pdip'):
        data = np.array([[next(r['speedup_vs_'+ref] for r in rows if r['workload']==n and r['configuration']==arm)
            for n in names] + [next(s['geomean_speedup_vs_'+ref] for s in summaries if s['configuration']==arm)] for arm in labels])
        values = (data-1)*100
        limit = max(1, abs(values).max())
        fig, ax = plt.subplots(figsize=(18,17),constrained_layout=True)
        im=ax.imshow(values,aspect='auto',cmap='RdYlGn',vmin=-limit,vmax=limit)
        ax.set_xticks(range(len(names)+1),[short(n) for n in names]+['GeoMean'],rotation=40,ha='right')
        ax.set_yticks(range(len(labels)),labels)
        for i in range(len(labels)):
            for j in range(len(names)+1):ax.text(j,i,f'{values[i,j]:+.2f}',ha='center',va='center',fontsize=7)
        ax.set_title('Fixed core1 H2DV | IPC change vs '+('archived FDIP (cross-binary)' if ref=='fdip' else 'same-batch Base PDIP')+' (%)')
        fig.colorbar(im,ax=ax,label='100 * (IPC / reference IPC - 1) (%)')
        for ext in ('png','pdf'):fig.savefig(out/f'speedup-vs-{ref}.{ext}',dpi=180)
        plt.close(fig)


if __name__=='__main__':main()
