#!/usr/bin/env python3
"""Accept one frozen compact-MSHR diagnostic and analyze the final ROI."""
import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '05_smoke_setup'))
from common import stats_blocks
from pdip_baseline import EVENT_TRIGGER_BASELINE_PARAMS
from validate_mshr_trace import validate as validate_mshr
from validate_prefetch_metrics_v2 import COUNTERS, SHARED, read_counts, check_counts


def require(ok, message):
    if not ok:
        raise ValueError(message)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def check_config(board, job=None):
    hierarchy = board['cache_hierarchy']
    cores, caches = board['processor']['cores'], hierarchy['l1icaches']
    require(len(cores) == len(caches) == 3, 'three cores required')
    for i, cache in enumerate(caches):
        core = cores[i]['core']
        children = cache['prefetcher']['prefetchers']
        require([p['type'] for p in children] ==
                ['FetchDirectedPrefetcher', 'PriorityDirectedPrefetcher'], 'FDIP+PDIP topology')
        require(all(p['cpu'] == core['path'] for p in children), 'CPU binding')
        for key, value in EVENT_TRIGGER_BASELINE_PARAMS.items():
            require(children[1].get(key) == value, f'core{i} {key} != {value}')
        require(cache['mshr_trace_mode'] == 'pdip-mshr', 'compact MSHR mode')
        if job is not None:
            require(Path(cache['mshr_trace_db']).resolve() ==
                    job / f'mshr-trace.core{i}.sqlite', 'MSHR DB path')
        bp = core['branchPred']
        require(bp['btb']['numEntries'] == 8192 and bp['btb']['victimBtb'] is None,
                'BTB geometry')
        require(not any(bp.get(k) for k in
                        ('enableFecBtb', 'enableIdealFecBtb', 'enableIdealFecBim')), 'FEC enabled')
        mmu = hierarchy['mmucaches'][i]
        require(all(mmu[k] == v for k, v in {
            'size': 32768, 'assoc': 4, 'tag_latency': 1, 'data_latency': 1,
            'response_latency': 1, 'mshrs': 20, 'tgts_per_mshr': 12}.items()),
            'MMUCache geometry')
        require(mmu['tags']['block_size'] == 64, 'MMUCache line size')
        bus = hierarchy['mmubuses'][i]['path']
        for side in ('itb', 'dtb'):
            tlb = core['mmu'][side]
            require(tlb['size'] == 64 and tlb['next_level'] is None, 'TLB changed')
            require(tlb['walker']['port']['peer'].startswith(bus + '.cpu_side_ports['),
                    'walker binding')


def residual_processes(root):
    rows = []
    for path in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            argv = path.read_bytes().split(b'\0')
            args = [a.decode(errors='replace') for a in argv if a]
            if not args or not any(str(root) in a for a in args):
                continue
            is_gem5 = Path(args[0]).name == 'gem5.fast'
            is_runner = any(Path(a).name == 'run_prefetchers.py' for a in args[1:3])
            is_wrapper = any(Path(a).name in ('run_experiment.py', 'run_experiment.sh')
                             for a in args[:3]) and 'run' in args
            if is_gem5 or is_runner or is_wrapper:
                rows.append({'pid': int(path.parent.name), 'argv': args})
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    subprocess.run([sys.executable, str(root / 'check_inputs.py')], check=True)
    formal = root / 'formal'
    require(json.loads((formal / 'run-status.json').read_text())['state'] == 'complete',
            'wrapper not complete')
    require(not residual_processes(root), 'runner/gem5 processes remain')
    job = formal / 'benchbase-twitter/pdip/simpoint-3'
    require(list(formal.glob('*/pdip/simpoint-*/config.json')) == [job / 'config.json'],
            'exactly Twitter SP3 required')
    log = (job / 'gem5.log').read_text()
    require(log.count('end of SimPoint interval') == 1 and
            log.count('end of warmup, starting to simulate SimPoint') == 1,
            'unique warmup/ROI markers required')
    require(not any(t in log for t in ('fatal:', 'panic:', 'Traceback')), 'simulation error')
    status = json.loads((job / 'exit-status.json').read_text())
    require(status['complete'] and status['exit_code'] == 0 and
            not status['timed_out'] and not status['cancelled'], 'process exit')
    argv = json.loads((job / 'command.json').read_text())
    require(Path(argv[0]).resolve() == root / 'binary/gem5.fast', 'wrong binary')
    for flag, value in [('--warmup-insts', '1000000'),
                        ('--measurement-insts', '10000000'),
                        ('--mshr-trace-mode', 'pdip-mshr')]:
        require(argv[argv.index(flag) + 1] == value, f'wrong {flag}')
    require('--test-insts' not in argv and '--pdip-debug-db' not in argv,
            'wrong test/debug scope')
    board = json.loads((job / 'config.json').read_text())['board']
    check_config(board, job)
    blocks = stats_blocks(job / 'stats.txt')
    require(len(blocks) == 2, 'warmup and ROI blocks required')
    core = board['processor']['cores'][1]['core']['path']
    for block, count in zip(blocks, (1000000, 10000000)):
        require(count <= block[core + '.thread_0.numInsts'] <= count + 12,
                'instruction interval mismatch')
    caches = board['cache_hierarchy']['l1icaches']
    for cache in caches:
        path = Path(cache['mshr_trace_db'])
        require(path.is_file(), f'missing {path}')
        with sqlite3.connect(f'file:{path}?mode=ro', uri=True) as db:
            require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'integrity')
            require(not db.execute('PRAGMA foreign_key_check').fetchall(), 'foreign keys')
            require(db.execute('SELECT schema_version,trace_mode FROM metadata').fetchall()
                    == [(3, 'pdip-mshr')], 'schema/mode')
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            require(tables == {'metadata', 'requests', 'allocations', 'events',
                               'boundaries', 'pdip_key_context'}, 'unexpected SQL tables')
            require(db.execute("SELECT COUNT(*) FROM boundaries WHERE kind='exit'").fetchone()[0]
                    == 1, 'exit boundary')
            resets = db.execute("SELECT tick,epoch FROM boundaries WHERE kind='reset' ORDER BY id").fetchall()
            require(len(resets) == 2 and [r[1] for r in resets] == [1, 2],
                    'initial restore reset and warmup-to-ROI reset required')
            dumps = db.execute("SELECT tick,epoch FROM boundaries WHERE kind='dump'").fetchall()
            require(dumps == [(resets[1][0], 1)], 'warmup dump and ROI reset alignment')
    require(not list(job.glob('pdip*sqlite*')), 'extra PDIP debug DB')
    cache = caches[1]
    validation = validate_mshr(Path(cache['mshr_trace_db']), job / 'stats.txt', cache['path'])
    require(validation['epoch'] == 2, 'ROI epoch must exclude warmup')
    require(validation['allocations'] == validation['retired'] + validation['pending'],
            'allocation lifecycle accounting mismatch')
    metrics = []
    for block_index, block in enumerate(blocks):
        counts = []
        for child in cache['prefetcher']['prefetchers']:
            c = read_counts(block, child['path'])
            _, ratios = check_counts(c, block, child['path'])
            counts.append(c)
            metrics.append({'interval': ('warmup', 'roi')[block_index],
                            'instance': child['path'], **c, **ratios})
        total = read_counts(block, cache['prefetcher']['path'])
        check_counts(total, block, cache['prefetcher']['path'])
        require(all(total[k] == sum(c[k] for c in counts) for k in COUNTERS if k not in SHARED),
                'wrapper sum mismatch')
        require(all(c[k] == total[k] for c in counts for k in SHARED),
                'shared demand denominators differ')
        require(total['demandEpisodes'] == sum(c['timelyEpisodes'] for c in counts)
                + total['demandMissEpisodes'] + total['demandUnknownEpisodes'],
                'demand episode accounting mismatch')
    out = root / 'analysis'
    out.mkdir(exist_ok=True)
    validation['ready'] = True
    write_json(out / 'validation.json', validation)
    roi = Path(__file__).with_name('analyze_mshr_provenance_roi.py')
    subprocess.run([sys.executable, str(roi), '--job', str(job), '--validation',
                    str(out / 'validation.json'), '--out', str(out / 'roi')], check=True)
    with (out / 'metrics-v2.csv').open('w') as f:
        writer = csv.DictWriter(f, fieldnames=list(metrics[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(metrics)
    pdip = metrics[-1]
    summary = {'ready': True, 'completed': 1, 'total': 1,
               'checked_at': datetime.now(timezone.utc).isoformat(),
               'workload': 'benchbase-twitter', 'sid': 3, 'epoch': validation['epoch'],
               'instructions': blocks[-1][core + '.thread_0.numInsts'],
               'cycles': blocks[-1][core + '.numCycles'], 'ipc': blocks[-1][core + '.ipc'],
               'pending_mshr_allocations_at_exit': validation['pending'],
               'pdip_dequeued': pdip['dequeued'], 'pdip_accepted': pdip['accepted'],
               'pdip_admission_mshr_hits': pdip['duplicateMshr'],
               'pdip_admission_cache_hits_scalar_only': pdip['duplicateCache'],
               'pdip_admission_mshr_fraction': (pdip['duplicateMshr'] / pdip['dequeued']
                                                if pdip['dequeued'] else None),
               'omissions': validation['not_recorded'],
               'limits': 'Final ROI only; cache-hit SQL detail not recorded. No matched control, '
                         'speedup, GeoMean or causal claim. Carry-in owners retained.'}
    write_json(out / 'acceptance.json', summary)
    with (out / 'per-workload.csv').open('w') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['workload', 'sid', 'roi_instructions', 'cycles', 'ipc', 'epoch'])
        writer.writerow([summary[k] for k in ('workload', 'sid', 'instructions', 'cycles', 'ipc', 'epoch')])
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
