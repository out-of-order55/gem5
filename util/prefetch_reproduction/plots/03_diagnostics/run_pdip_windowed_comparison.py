#!/usr/bin/env python3
"""Collect fixed-instruction-window stats for Base PDIP and HBE+extra."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO/'util/prefetch_reproduction'))
import common

BASE_SOURCE = REPO/'results/prefetch_reproduction/06_running/base-pdip-capacity-128to512-20261104-192527'
HBE_SOURCE = REPO/'results/prefetch_reproduction/06_running/pdip-l1-256-l2-4to80k-20261105-143958'
BASE_ARM = 'base-pdip-512sets-8ways'
HBE_ARM = 'hbe-extra64-l1-256-backing-40k-16ways'
CPU = 'board.processor.cores1.core'
L2 = 'board.cache_hierarchy.l2caches1'
FDIP = 'board.cache_hierarchy.l1icaches1.prefetcher.prefetchers0'
PDIP = 'board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1'
MEM = 'board.memory.mem_ctrl'

COUNTERS = {
    'committed_insts': CPU+'.thread_0.numInsts',
    'cycles': CPU+'.numCycles',
    'user_insts': CPU+'.commitStats0.numUserInsts',
    'icache_stall_cycles': CPU+'.fetchStats0.icacheStallCycles',
    'branch_mispredicts': CPU+'.commit.branchMispredicts',
    'rename_blocked_cycles': CPU+'.rename.status::Blocked',
    'ftq_locked_cycles': CPU+'.bac.status::FTQLocked',
    'dram_bytes_read': MEM+'.bytesReadSys',
    'dram_bytes_written': MEM+'.bytesWrittenSys',
    'dram_avg_access_latency_ticks': MEM+'.dram.avgMemAccLat',
    'fdip_accepted': FDIP+'.prefetchMetricsV2.accepted',
    'pdip_accepted': PDIP+'.prefetchMetricsV2.accepted',
    'pdip_timely_useful': PDIP+'.prefetchMetricsV2.timelyUseful',
    'pdip_late_useful': PDIP+'.prefetchMetricsV2.lateUseful',
    'pdip_unused': PDIP+'.prefetchMetricsV2.unused',
    'pdip_backing_reads': L2+'.pdipMetadata.reads',
    'pdip_backing_bytes': L2+'.pdipMetadata.bytes',
}


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write(path, value):
    tmp = Path(path).with_suffix(Path(path).suffix+'.tmp')
    tmp.write_text(json.dumps(value, indent=2)+'\n')
    tmp.replace(path)


def input_identity(item):
    s = Path(item['path']).stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def collect_inputs(tasks):
    paths = set()
    for task in tasks:
        command = task['command']
        options = {command[i]: command[i+1] for i in range(len(command)-1)
                   if command[i].startswith('--') and not command[i].startswith('--no-')}
        workload = options['--workload']
        sid = options['--sid']
        for flag in ('--kernel', '--disk'):
            paths.add(Path(options[flag]))
        checkpoint = Path(options['--checkpoint-dir'])/workload/f'cpt.SimPoint{sid}'
        if not checkpoint.is_dir():
            raise FileNotFoundError('checkpoint directory unavailable: '+str(checkpoint))
        paths.update(p for p in checkpoint.rglob('*') if p.is_file())
        simpoint = Path(options['--simpoint-dir'])/workload
        paths.update((simpoint/'results.simpts', simpoint/'results.weights'))
    items = []
    for path in sorted(paths):
        if not path.is_file():
            raise FileNotFoundError('experiment input unavailable: '+str(path))
        stat = path.stat()
        items.append(dict(path=str(path), identity=[stat.st_dev, stat.st_ino,
            stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]))
    return items


def verify_inputs(items):
    for item in items:
        if input_identity(item) != item['identity']:
            raise ValueError('frozen input changed: '+item['path'])


def commands_for(source, kind, binary, out, window, test_insts=None,
                 warmup_insts=None, measurement_insts=None):
    commands = json.loads((source/'commands.json').read_text())
    if kind == 'base':
        selected = [t for t in commands if t['sets'] == 512]
    else:
        selected = [t for t in commands if t['bytes'] == 40960 and t['ways'] == 16]
    smoke = test_insts is not None or warmup_insts is not None
    if smoke:
        selected = [t for t in selected if t['workload'] == 'kafka.final']
    if test_insts is None:
        expected_selected = 1 if smoke else 11
        if len(selected) != expected_selected:
            raise ValueError(f'{kind}: expected 11 selected fixed points, found {len(selected)}')
    elif len(selected) != 1:
        raise ValueError(f'{kind}: expected one Kafka smoke point, found {len(selected)}')
    result = []
    for t in selected:
        c = list(t['command'])
        arm = BASE_ARM if kind == 'base' else HBE_ARM
        run = out/'results'/t['workload']/arm/f"simpoint-{t['sid']}"
        c[0], c[1] = str(binary), '--outdir='+str(run)
        smoke_mode = None
        if test_insts is not None:
            for flag in ('--warmup-insts', '--measurement-insts'):
                if flag in c:
                    del c[c.index(flag):c.index(flag)+2]
            c += ['--test-insts', str(test_insts)]
            smoke_mode = 'short'
        elif warmup_insts is not None:
            for flag, value in (('--warmup-insts', warmup_insts),
                                ('--measurement-insts', measurement_insts)):
                c[c.index(flag)+1] = str(value)
            smoke_mode = 'roi'
        c += ['--stats-window-insts', str(window)]
        result.append(dict(kind=kind, workload=t['workload'], sid=t['sid'], arm=arm,
                           run=str(run), command=c,
                           expected_insts=(test_insts if test_insts is not None else
                                           measurement_insts if measurement_insts is not None else
                                           100_000_000),
                           warmup_insts=warmup_insts, smoke_mode=smoke_mode))
    return result


def parse_blocks(path):
    # Window dumps are large. Retain only fields used by validation/analysis.
    exact = set(COUNTERS.values()) | {L2+'.pdipMetadata.writes'}
    prefixes = (CPU+'.rename.status::', CPU+'.bac.status::', CPU+'.commit.')
    blocks, current = [], None
    with Path(path).open(errors='replace') as stream:
        for line in stream:
            if 'Begin Simulation Statistics' in line:
                if current is not None:
                    raise ValueError('nested stats block')
                current = {}
            elif 'End Simulation Statistics' in line:
                if current is None:
                    raise ValueError('stats block end without begin')
                blocks.append(current)
                current = None
            elif current is not None:
                fields = line.split(None, 2)
                if len(fields) >= 2 and (fields[0] in exact or fields[0].startswith(prefixes)):
                    current[fields[0]] = float(fields[1])
    if current is not None:
        raise ValueError('unterminated stats block')
    return blocks


def check_window_run(task, window, warmup):
    run = Path(task['run'])
    log = (run/'gem5.log').read_text(errors='replace')
    if task.get('smoke_mode') == 'short':
        n = math.ceil(task['expected_insts']/window)
        if log.count('ROI_WINDOW index=') != n or 'end of short instruction test' not in log:
            raise ValueError('smoke window markers do not close')
        blocks = parse_blocks(run/'stats.txt')
        if len(blocks) != n:
            raise ValueError(f'expected {n} window stats blocks, got {len(blocks)}')
        expected_sizes = [min(window, task['expected_insts']-i*window) for i in range(n)]
    else:
        n = math.ceil(task['expected_insts']/window)
        if log.count('ROI_WINDOW index=') != n or log.count('end of SimPoint interval') != 1:
            raise ValueError('ROI window markers do not close')
        if task.get('smoke_mode') == 'roi' and log.count('end of warmup, starting to simulate SimPoint') != 1:
            raise ValueError('warmup-to-ROI boundary marker is missing')
        blocks = parse_blocks(run/'stats.txt')
        if len(blocks) != n+1:
            raise ValueError(f'expected warmup + {n} windows, got {len(blocks)} stats blocks')
        warm = blocks[0]
        expected_warmup = task.get('warmup_insts') or warmup
        if not expected_warmup <= warm.get(CPU+'.thread_0.numInsts', 0) <= expected_warmup+12:
            raise ValueError('warmup instruction interval mismatch')
        blocks = blocks[1:]
        expected_sizes = [min(window, task['expected_insts']-i*window) for i in range(n)]
    rows = []
    config = json.loads((run/'config.json').read_text())['board']
    hierarchy = config['cache_hierarchy']
    pdip_config = hierarchy['l1icaches'][1]['prefetcher']['prefetchers'][1]
    if task['kind'] == 'base':
        if pdip_config['source_virtualization'] or pdip_config['table_sets'] != 512 or pdip_config['table_assoc'] != 8:
            raise ValueError('smoke did not instantiate Base PDIP 512x8')
    elif (not pdip_config['source_virtualization'] or pdip_config['local_entries'] != 256
          or pdip_config['backing_size'] != 40960 or pdip_config['overflow_extra_entries'] != 64):
        raise ValueError('smoke did not instantiate HBE+extra64 with L1=256 and 40KiB backing')
    for i, (block, expected) in enumerate(zip(blocks, expected_sizes)):
        if not all(key in block for key in (COUNTERS['committed_insts'], COUNTERS['cycles'])):
            raise ValueError(f'window {i}: CPU counters missing from selected stats root')
        insts = block[COUNTERS['committed_insts']]
        cycles = block[COUNTERS['cycles']]
        if not expected <= insts <= expected+12 or cycles <= 0:
            raise ValueError(f'window {i}: invalid instruction/cycle counts: {insts}/{cycles}, expected {expected}')
        row = dict(window=i, expected_insts=expected)
        for name, stat in COUNTERS.items():
            if stat in block:
                row[name] = block[stat]
        # Both status vectors use statistics::nozero (rename.cc/bac.cc).
        # Require evidence of the intended vector before accepting a missing
        # bucket as zero; missing objects must still fail validation.
        for name, prefix in (('rename_blocked_cycles', CPU+'.rename.status::'),
                             ('ftq_locked_cycles', CPU+'.bac.status::')):
            if name not in row and any(k.startswith(prefix) for k in block):
                row[name] = 0.0
        # commit.cc registers branchMispredicts with prereq(self).
        if ('branch_mispredicts' not in row and
                any(k.startswith(CPU+'.commit.') for k in block)):
            row['branch_mispredicts'] = 0.0
        for required in ('user_insts', 'icache_stall_cycles', 'branch_mispredicts',
                         'rename_blocked_cycles', 'ftq_locked_cycles',
                         'dram_bytes_read', 'dram_bytes_written', 'fdip_accepted',
                         'pdip_accepted', 'pdip_timely_useful', 'pdip_unused',
                         'pdip_backing_reads', 'pdip_backing_bytes'):
            if required not in row:
                raise ValueError(f'window {i}: selected object counter missing: {required}')
        if task['kind'] == 'base' and row['pdip_backing_reads'] != 0:
            raise ValueError(f'window {i}: Base PDIP unexpectedly accessed virtual backing')
        if task['kind'] == 'hbe' and row['pdip_backing_bytes'] != 10*(row['pdip_backing_reads']+block.get(L2+'.pdipMetadata.writes',0)):
            raise ValueError(f'window {i}: metadata byte closure failed')
        row['cycles_per_inst'] = cycles/insts
        row['cycles_per_100k_insts'] = cycles*100_000/insts
        rows.append(row)
    return rows


def run_one(task, window, warmup, timeout, stopping):
    if stopping.is_set():
        raise RuntimeError('cancelled before start')
    run = Path(task['run'])
    run.mkdir(parents=True, exist_ok=False)
    write(run/'command.json', task['command'])
    with (run/'gem5.log').open('w') as log:
        proc = subprocess.Popen(task['command'], stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)
        write(run/'process.json', dict(pid=proc.pid, pgid=proc.pid))
        deadline = time.monotonic()+timeout
        while proc.poll() is None:
            if stopping.is_set() or time.monotonic() >= deadline:
                timed_out = time.monotonic() >= deadline
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.wait()
                write(run/'exit-status.json', dict(exit_code=proc.returncode,
                    timed_out=timed_out, cancelled=stopping.is_set(), complete=False))
                raise RuntimeError(f'gem5 stopped: timeout={timed_out}, cancelled={stopping.is_set()}')
            stopping.wait(.25)
    text = (run/'gem5.log').read_text(errors='replace')
    if proc.returncode != 0 or any(x in text for x in ('fatal:', 'panic:', 'Traceback')):
        write(run/'exit-status.json', dict(exit_code=proc.returncode,
            timed_out=False, cancelled=False, complete=False))
        raise RuntimeError(f'gem5 failed with exit {proc.returncode}')
    task['smoke'] = task.get('smoke_mode') is not None
    rows = check_window_run(task, window, warmup)
    write(run/'window-counts.json', rows)
    write(run/'exit-status.json', dict(exit_code=0, timed_out=False,
        cancelled=False, complete=True, windows=len(rows)))
    return rows


def percentile(values, pct):
    values = sorted(values)
    return values[max(0, math.ceil(pct*len(values))-1)]


def run_action(args):
    root = args.out.resolve()
    spec = json.loads((root/'tasks.json').read_text())
    if digest(root/'binary/gem5.fast') != spec['binary_sha256']:
        raise ValueError('frozen binary hash mismatch')
    verify_inputs(spec['inputs'])
    status = dict(state='running', total=len(spec['tasks']), complete=0, failed=[],
                  started_at=datetime.now().astimezone().isoformat(), jobs=args.jobs,
                  timeout=args.timeout)
    write(root/'run-status.json', status)
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    detail = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(run_one, t, spec['window'], spec['warmup'], args.timeout, stopping): t
                   for t in spec['tasks']}
        for future in as_completed(pending):
            task = pending[future]
            label = task['kind']+'/'+task['workload']+'/'+str(task['sid'])
            try:
                rows = future.result()
                status['complete'] += 1
                detail.extend(dict(kind=task['kind'], workload=task['workload'],
                                   sid=task['sid'], arm=task['arm'], **row) for row in rows)
                print(label, 'PASS', flush=True)
            except Exception as error:
                status['failed'].append(dict(task=label, error=repr(error)))
                print(label, 'FAIL', repr(error), flush=True)
            write(root/'run-status.json', status)
    status.update(ended_at=datetime.now().astimezone().isoformat(), residual_processes=[])
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = (entry/'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        if any(x.startswith(b'--outdir='+str(root).encode()+b'/results/') for x in argv):
            status['residual_processes'].append(int(entry.name))
    status['state'] = 'complete' if not status['failed'] and not status['residual_processes'] else 'failed'
    write(root/'run-status.json', status)
    if status['state'] != 'complete':
        raise SystemExit(1)
    out = root/'analysis'
    out.mkdir()
    write_csv(out/'window-counters.csv', detail)
    summaries = []
    keys = sorted({(r['kind'], r['workload'], r['sid']) for r in detail})
    for kind, workload, sid in keys:
        rows = [r for r in detail if (r['kind'], r['workload'], r['sid']) == (kind, workload, sid)]
        vals = [r['cycles_per_inst'] for r in rows]
        summaries.append(dict(kind=kind, workload=workload, sid=sid,
            windows=len(rows), p50_cycles_per_inst=percentile(vals,.50),
            p95_cycles_per_inst=percentile(vals,.95), p99_cycles_per_inst=percentile(vals,.99),
            p99_cycles_per_100k=percentile([r['cycles_per_100k_insts'] for r in rows],.99)))
    write_csv(out/'p99-summary.csv', summaries)
    comparisons = []
    points = sorted({(r['workload'],r['sid']) for r in summaries})
    for workload, sid in points:
        get = lambda kind: next(x for x in summaries if x['kind']==kind and x['workload']==workload and x['sid']==sid)
        base, hbe = get('base'), get('hbe')
        comparisons.append(dict(workload=workload,sid=sid,
            base_p99_cycles_per_inst=base['p99_cycles_per_inst'],
            hbe_p99_cycles_per_inst=hbe['p99_cycles_per_inst'],
            hbe_over_base_p99_cycles_per_inst=hbe['p99_cycles_per_inst']/base['p99_cycles_per_inst']))
    write_csv(out/'p99-comparison.csv', comparisons)


def write_csv(path, rows):
    import csv
    if not rows:
        raise ValueError('cannot write empty CSV')
    with Path(path).open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('smoke', 'prepare', 'run'))
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--binary', type=Path, default=REPO/'build/X86/gem5.fast')
    parser.add_argument('--base-source', type=Path, default=BASE_SOURCE)
    parser.add_argument('--hbe-source', type=Path, default=HBE_SOURCE)
    parser.add_argument('--window-insts', type=int, default=100_000)
    parser.add_argument('--test-insts', type=int, default=400_000)
    parser.add_argument('--smoke-warmup-insts', type=int, default=100_000)
    parser.add_argument('--smoke-measurement-insts', type=int, default=400_000)
    parser.add_argument('--warmup-insts', type=int, default=10_000_000)
    parser.add_argument('--measurement-insts', type=int, default=100_000_000)
    parser.add_argument('--jobs', type=int, default=48)
    parser.add_argument('--timeout', type=int, default=24_000)
    parser.add_argument('--smoke-validation', type=Path)
    args = parser.parse_args()
    if args.window_insts <= 0 or args.warmup_insts <= 0 or args.measurement_insts <= 0:
        parser.error('window, warmup and measurement intervals must be positive')
    if not 1 <= args.jobs <= 48 or args.timeout <= 0:
        parser.error('jobs must be 1..48 and timeout positive')
    out = args.out.resolve()
    if args.action == 'smoke':
        if out.exists():
            raise ValueError('smoke output must be fresh: '+str(out))
        if not args.binary.is_file():
            raise ValueError('binary not found: '+str(args.binary))
        tasks = commands_for(args.base_source.resolve(),'base',args.binary.resolve(),out,
            args.window_insts,warmup_insts=args.smoke_warmup_insts,
            measurement_insts=args.smoke_measurement_insts)
        tasks += commands_for(args.hbe_source.resolve(),'hbe',args.binary.resolve(),out,
            args.window_insts,warmup_insts=args.smoke_warmup_insts,
            measurement_insts=args.smoke_measurement_insts)
        collect_inputs(tasks)
        out.mkdir(parents=True)
        results=[]
        stopping=threading.Event()
        for task in tasks:
            task['smoke']=True
            rows=run_one(task,args.window_insts,args.warmup_insts,args.timeout,stopping)
            results.append(dict(kind=task['kind'],workload=task['workload'],sid=task['sid'],
                                windows=len(rows),first=rows[0],last=rows[-1],run=task['run']))
        write(out/'validation.json',dict(passed=True,binary_sha256=digest(args.binary),
            warmup_insts=args.smoke_warmup_insts,
            measurement_insts=args.smoke_measurement_insts,
            window_insts=args.window_insts,results=results))
        print(json.dumps(dict(passed=True,output=str(out),results=results),indent=2))
        return
    if args.action == 'prepare':
        if out.exists():
            raise ValueError('formal output must be fresh: '+str(out))
        binary = args.binary.resolve()
        if not binary.is_file():
            raise FileNotFoundError(binary)
        if not args.smoke_validation:
            parser.error('prepare requires a passed same-binary --smoke-validation JSON')
        smoke = json.loads(args.smoke_validation.read_text())
        if (not smoke.get('passed') or smoke.get('binary_sha256') != digest(binary)
                or smoke.get('window_insts') != args.window_insts):
            raise ValueError('smoke did not validate this binary and window size')
        base_tasks = commands_for(args.base_source.resolve(),'base',binary,out,args.window_insts)
        hbe_tasks = commands_for(args.hbe_source.resolve(),'hbe',binary,out,args.window_insts)
        tasks = base_tasks+hbe_tasks
        if len(tasks) != 22 or len({(t['kind'],t['workload'],t['sid']) for t in tasks}) != 22:
            raise ValueError('expected 11 matched workloads in both arms')
        pairs = {(t['workload'],t['sid']) for t in base_tasks}
        if pairs != {(t['workload'],t['sid']) for t in hbe_tasks}:
            raise ValueError('Base and HBE workload/SimPoint sets differ')
        for task in tasks:
            c = task['command']
            if '--warmup-insts' not in c or c[c.index('--warmup-insts')+1] != str(args.warmup_insts):
                raise ValueError('unexpected warmup in source command')
            if '--measurement-insts' not in c or c[c.index('--measurement-insts')+1] != str(args.measurement_insts):
                raise ValueError('unexpected measurement interval in source command')
        inputs = collect_inputs(tasks)
        out.mkdir(parents=True)
        (out/'binary').mkdir()
        shutil.copy2(binary,out/'binary/gem5.fast')
        binary_copy = out/'binary/gem5.fast'
        for task in tasks:
            task['command'][0] = str(binary_copy)
        spec = dict(tasks=tasks, inputs=inputs, binary_sha256=digest(binary_copy),
            window=args.window_insts, warmup=args.warmup_insts,
            measurement=args.measurement_insts,
            sources=dict(base=str(args.base_source.resolve()),hbe=str(args.hbe_source.resolve())),
            reference='same workload and SimPoint: Base PDIP 512x8 vs HBE+extra64, L1 256, 40KiB/16-way',
            metric='fixed-instruction-window cycles/instruction distribution; not request latency P99')
        write(out/'tasks.json',spec)
        print(json.dumps(dict(prepared=True,tasks=len(tasks),workloads=11,
            window_insts=args.window_insts,output=str(out)),indent=2))
        return
    run_action(args)


if __name__ == '__main__':
    main()
