#!/usr/bin/env python3
"""Snapshot completed E2DV points against same-matrix HBE and archived Base PDIP.

Incomplete matrices produce per-point results only; no aggregate is computed.
"""
import argparse
import csv
import hashlib
import json
import math
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction'))
from common import stats_blocks


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def differences(a, b, path=''):
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(a.keys() | b.keys()) for d in
                differences(a.get(k, '<missing>'), b.get(k, '<missing>'), path+'.'+k)]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in
                differences(x, y, path+f'[{i}]')]
    return [] if a == b else [(path, a, b)]


def read_run(run, warmup, measurement, metadata):
    e = json.loads((run/'exit-status.json').read_text())
    assert e['complete'] and e.get('returncode', e.get('exit_code')) == 0, run
    log = (run/'gem5.log').read_text(errors='replace')
    assert log.count('end of SimPoint interval') == 1, run
    assert log.count('end of warmup, starting to simulate SimPoint') == 1, run
    assert not any(s in log for s in ('fatal:', 'panic:', 'Traceback')), run
    cfg = json.loads((run/'config.json').read_text())
    b = cfg['board']; h = b['cache_hierarchy']
    assert not h.get('mmucaches') and not h.get('mmubuses'), run
    cpu = b['processor']['cores'][1]['core']['path']
    blocks = stats_blocks(run/'stats.txt')
    assert len(blocks) == 2, run
    for s, n in zip(blocks, (warmup, measurement)):
        assert n <= s[cpu+'.thread_0.numInsts'] <= n+12, run
    instructions = blocks[-1][cpu+'.commitStats0.numInsts']
    cycles = blocks[-1][cpu+'.numCycles']
    ipc = instructions/cycles
    assert math.isclose(ipc, blocks[-1][cpu+'.ipc'], abs_tol=1e-6), run
    if metadata:
        for ic, l2 in zip(h['l1icaches'], h['l2caches']):
            pf = ic['prefetcher']['prefetchers'][1]; q = l2['path']+'.pdipMetadata.'
            for k, v in dict(buffered_trigger_training=True, buffered_trigger_entries=6,
                             buffered_trigger_queue_margin=10, event_trigger_training=False,
                             local_entries=256, local_assoc=8, pdip_key_mode='unified-trigger',
                             overflow_extra_entries=0, pgo_enabled=False).items():
                assert pf[k] == v, (run, k)
            for s in blocks:
                assert s[q+'reads'] == s[q+'hits']+s[q+'misses'], run
                assert s[q+'bytes'] == 64*(s[q+'dataReadLines']+s[q+'dataWriteLines']), run
                assert s[q+'reservedBytes'] == pf['backing_size'], run
                assert s[q+'serializedRecordBytes'] == 10, run
                if pf['e2dv_enabled']:
                    ns, nw = pf['e2dv_sets'], pf['e2dv_ways']
                    assert s[q+'capacityRecords'] == ns*nw, run
                    assert pf['backing_size'] == 64*(ns*(nw//6)+(ns*(nw%6)+5)//6)
            total = lambda k: sum(s[q+k] for s in blocks)
            # Independent logical sets execute concurrently. End-of-ROI can
            # retain multiple unfinished transactions, at most one per set.
            sets = (pf['e2dv_sets'] if pf['e2dv_enabled'] else
                    int(blocks[-1][q+'capacityRecords'])//l2['pdip_metadata_assoc'])
            started, completed = total('transactionsStarted'), total('transactionsCompleted')
            evaluated = total('reads')+total('writes')
            assert 0 <= started-completed <= sets, run
            assert completed <= evaluated <= started, run
        for core in b['processor']['cores']:
            tlb = core['core']['mmu']['l2']
            assert tlb['size'] == 1536 and tlb['lookup_latency'] == 8, run
    for db in run.glob('*.sqlite*'):
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as c:
            assert c.execute('PRAGMA integrity_check').fetchone() == ('ok',), db
    return cfg, dict(ipc=ipc, instructions=int(instructions), cycles=int(cycles),
                     stats_sha256=digest(run/'stats.txt'), run=str(run))


def write_csv(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--matrix', type=Path, required=True)
    p.add_argument('--base-registry', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args(); a.matrix = a.matrix.resolve()
    commands = json.loads((a.matrix/'commands.json').read_text())
    matrix = json.loads((a.matrix/'matrix.json').read_text())
    reg = json.loads(a.base_registry.read_text())
    base = {}; configs = {}; data = {}; states = []; times = []
    for x in commands:
        run = Path(x['run']); arm, name, sid = run.relative_to(a.matrix).parts
        status_file = run/'exit-status.json'
        e = json.loads(status_file.read_text()) if status_file.exists() else {}
        status = ('complete' if e.get('complete') else 'timeout' if e.get('timeout')
                  else 'failed' if status_file.exists() else 'pending_or_running')
        states.append(dict(workload=name, configuration=arm, status=status, run=str(run)))
        if status != 'complete':
            continue
        cfg, d = read_run(run, matrix['warmup_insts'], matrix['measurement_insts'], True)
        configs[name, arm] = cfg; data[name, arm] = d
        times.append(status_file.stat().st_mtime)
    names = list(dict.fromkeys(x['workload'] for x in states))
    archived = {r['workload']: r for r in reg['runs']}
    base_diffs = {}; input_diffs = {}
    point_rows = list(csv.DictReader((Path(reg['experiment_root'])/'inputs/quick-points.csv').open()))
    for name in names:
        r = archived[name]; run = Path(reg['experiment_root'])/r['path']
        assert digest(run/'stats.txt') == r['stats_sha256']
        assert digest(run/'config.json') == r['config_sha256']
        cfg, d = read_run(run, matrix['warmup_insts'], matrix['measurement_insts'], False)
        assert math.isclose(d['ipc'], r['ipc'], rel_tol=1e-12)
        base[name] = d
        candidate = configs.get((name, 'HBE40K')) or next(
            c for (n, _), c in configs.items() if n == name)
        base_diffs[name] = differences(cfg, candidate)
        input_diffs[name] = next(x for x in point_rows if x['workload'] == name)
    allowed = re.compile(r'\.board\.cache_hierarchy\.l1icaches\[\d+\]\.prefetcher\.prefetchers\[1\]\.(e2dv_enabled|e2dv_sets|e2dv_ways|e2dv_shared_tail|backing_size)')
    rows = []; summary = []
    arms = [f'S{s}W{w}' for s in matrix['sets'] for w in matrix['ways']]
    for name in names:
        ref = data.get((name, 'HBE40K'))
        group = []
        for arm in arms:
            if (name, arm) not in data:
                continue
            d = data[name, arm]
            if ref:
                assert all(path == '.board.readfile' or allowed.fullmatch(path)
                           for path, _, _ in differences(configs[name, 'HBE40K'], configs[name, arm]))
            pf = configs[name, arm]['board']['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
            row = dict(workload=name, configuration=arm, backing_bytes=pf['backing_size'],
                       e2dv_ipc=d['ipc'], hbe40k_ipc=ref['ipc'] if ref else '',
                       speedup_vs_hbe40k=d['ipc']/ref['ipc'] if ref else '',
                       base_pdip_ipc=base[name]['ipc'], speedup_vs_historical_base=d['ipc']/base[name]['ipc'],
                       instructions=d['instructions'], cycles=d['cycles'], run=d['run'])
            rows.append(row); group.append(row)
        best = max(group, key=lambda r: r['e2dv_ipc'])
        summary.append(dict(workload=name, completed_e2dv=len(group), total_e2dv=len(arms),
                            hbe_complete=ref is not None, best_configuration=best['configuration'],
                            backing_bytes=best['backing_bytes'], best_ipc=best['e2dv_ipc'],
                            hbe40k_ipc=best['hbe40k_ipc'], speedup_vs_hbe40k=best['speedup_vs_hbe40k'],
                            base_pdip_ipc=best['base_pdip_ipc'],
                            speedup_vs_historical_base=best['speedup_vs_historical_base']))
    live = []
    for f in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            argv = f.read_bytes().split(b'\0')
            if any(x.startswith(('--outdir='+str(a.matrix)+'/').encode()) for x in argv):
                live.append(int(f.parent.name))
        except OSError:
            pass
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out/'all-completed-configurations.csv', rows)
    write_csv(a.out/'best-observed-per-workload.csv', summary)
    write_csv(a.out/'run-status.csv', states)
    for label, key in [('hbe40k', 'speedup_vs_hbe40k'), ('historical-base', 'speedup_vs_historical_base')]:
        wide = [dict(workload=n, **{arm: next((r[key] for r in rows if r['workload'] == n and r['configuration'] == arm), '')
                                   for arm in arms}) for n in names]
        write_csv(a.out/f'speedup-matrix-vs-{label}.csv', wide)
    evidence = dict(snapshot_at=datetime.now().astimezone().isoformat(), total=len(states),
                    completed=len(data), failed=sum(x['status'] in ('failed', 'timeout') for x in states),
                    last_completed_at=datetime.fromtimestamp(max(times)).astimezone().isoformat(),
                    completed_workloads=[r['workload'] for r in summary if r['completed_e2dv'] == len(arms) and r['hbe_complete']],
                    residual_gem5_pids=live, retries=0, aggregates_computed=False,
                    binary_sha256={f: digest(Path(f)) for f in {x['argv'][0] for x in commands}},
                    base_version=reg['measurement_version'], base_binary_sha256=reg['binary_sha256'],
                    base_comparison='Historical descriptive ratios; different binary and training architecture. Not a controlled same-binary Base comparison.',
                    base_configuration_differences=base_diffs, archived_base_input_points=input_diffs,
                    best_observed='Post-hoc maximum over completed static configurations; incomplete workloads may change.',
                    run_evidence=[dict(workload=n, configuration=c, **d) for (n,c),d in data.items()])
    (a.out/'validation.json').write_text(json.dumps(evidence, indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    fig, axes = plt.subplots(2, 1, figsize=(15, 11))
    for ax, key, title in zip(axes, ['speedup_vs_hbe40k', 'speedup_vs_historical_base'],
                              ['Same-matrix HBE40K reference', 'Historical Base PDIP reference (different binary/training)']):
        table = np.array([[next((r[key] for r in rows if r['workload']==n and r['configuration']==c and r[key]!=''), np.nan)
                           for c in arms] for n in names], dtype=float)
        cmap = plt.get_cmap('RdYlGn').copy(); cmap.set_bad('#dddddd')
        im = ax.imshow(table, aspect='auto', cmap=cmap, vmin=0.9, vmax=1.1)
        ax.set_xticks(range(len(arms)), arms, rotation=50, ha='right')
        ax.set_yticks(range(len(names)), [n.replace('benchbase-', '') for n in names])
        for y in range(len(names)):
            for x in range(len(arms)):
                ax.text(x,y, f'{table[y,x]:.3f}' if np.isfinite(table[y,x]) else '-',ha='center',va='center',fontsize=7)
        ax.set_title(title); fig.colorbar(im, ax=ax, label='IPC ratio')
    fig.suptitle('Live snapshot: completed points only; gray = pending run or reference; no aggregate')
    fig.tight_layout()
    for ext in ('png','pdf'):
        fig.savefig(a.out/f'speedup-matrices.{ext}',dpi=180)
    plt.close(fig)
    print(json.dumps({k:v for k,v in evidence.items() if k not in ('base_configuration_differences','archived_base_input_points','run_evidence')},indent=2))
    print(json.dumps(summary,indent=2))


if __name__ == '__main__':
    main()
