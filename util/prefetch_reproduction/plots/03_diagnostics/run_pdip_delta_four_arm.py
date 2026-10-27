#!/usr/bin/env python3
"""Frozen four-arm signed line-displacement matrix; formal launch requires wrapper."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import sys

ARMS = ('base', 'direct', 'hier', 'hier_buffer_encode')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def identity(path):
    s = path.stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def verify(root):
    p = json.loads((root / 'provenance.json').read_text())
    for path, sha in p['frozen_sha256'].items():
        require(digest(root / path) == sha, 'frozen artifact changed: ' + path)
    for item in p['external_inputs']:
        path = Path(item['path'])
        require(identity(path) == item['identity'], 'external input changed: ' + str(path))
        if 'sha256' in item:
            require(digest(path) == item['sha256'], 'external hash changed: ' + str(path))
    return p


def options(arm):
    from pdip_baseline import RAW34_BASELINE_PROFILE
    flags = (*RAW34_BASELINE_PROFILE[2], '--pdip-key-mode', 'unified-trigger',
             '--l2-tlb-entries', '1536', '--l2-tlb-latency', '8')
    if arm == 'hier_buffer_encode':
        flags = tuple(x for x in flags if x != '--pdip-event-trigger-training')
        flags = list(flags)
        flags[flags.index('--pdip-row-replacement')+1] = 'max-confidence'
        flags += ['--pdip-buffered-trigger-training', '--pdip-buffered-trigger-entries', '6',
                  '--pdip-buffered-trigger-queue-margin', '10',
                  '--pdip-source-relative-target-encoding',
                  '--pdip-target-encoding-payload-bits', '60',
                  '--pdip-target-encoding-confidence-bits', '2']
        flags = tuple(flags)
    if arm != 'base':
        flags += ('--pdip-source-virtualization', '--pdip-local-entries',
                  '0' if arm == 'direct' else '512', '--pdip-local-assoc', '8',
                  '--pdip-backing-size', '40KiB' if arm == 'hier_buffer_encode' else '44KiB',
                  '--pdip-mmio-base', '0x100000000000')
    return flags


def install(root):
    os.environ.update(PDIP_REPO_ROOT='/data1/GB/gem5',
                      PDIP_GEM5_BIN=str(root / 'binary/gem5.fast'),
                      PDIP_GEM5_CONFIG=str(root / 'configuration/svr-simpoint-run-x86.py'))
    runtime = root / 'runtime/util/prefetch_reproduction'
    sys.path[:0] = [str(runtime), str(runtime / 'plots/05_smoke_setup')]
    import common
    common.config_flags = lambda arm: ('--pdip',)
    return common


def matrix(root, common):
    points = list(csv.DictReader((root / 'inputs/quick-points.csv').open()))
    require(len(points) == 11 and len({p['workload'] for p in points}) == 11,
            'expected 11 distinct fixed workload points')
    ckpt, sp = common.prepare_paper_inputs(root / 'input-links',
                                          [p['workload'] for p in points], 'simpoint')
    tasks = [(p, arm) for p in points for arm in ARMS]
    commands = [common.command_for_paper(root / 'formal/results', p['workload'], arm,
                ckpt, sp, 512, 8, 8192, 'lru', False, 'simpoint', 0, 10000000,
                100000000, simpoint_id=int(p['sid']), pdip_options=options(arm))
                for p, arm in tasks]
    return tasks, commands, ckpt, sp


def owned(root):
    result = []
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal() or int(p.name) == os.getpid():
            continue
        try:
            args = (p / 'cmdline').read_bytes().decode(errors='replace').split('\0')
            names = {Path(x).name for x in args}
            if any(str(root) in x for x in args) and names.intersection(
                    {'gem5.fast', 'run_experiment.py', 'run_pdip_va34_three_arm.py', 'run_pdip_delta_four_arm.py', 'time'}):
                result.append(dict(pid=int(p.name), argv=args))
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    return result


def check_sample(board, stats, arm, allow_db=False):
    from run_pdip_va34_three_arm import check_sample as check
    require(arm in ARMS, 'unknown arm')
    buffered = arm == 'hier_buffer_encode'
    check(board, stats, 'hier' if buffered else arm, allow_db=allow_db,
          encoded=buffered, buffered=buffered)


def analyze(root, common, commands, out):
    require(not owned(root), 'residual experiment process')
    require(len(list((root/'formal/results').rglob('gem5.log'))) == 44, 'require 44/44')
    rows = []
    for command in commands:
        run = Path(command[1].split('=',1)[1]); arm = run.parent.name
        require(json.loads((run/'command.json').read_text()) == command, 'argv changed')
        status = json.loads((run/'exit-status.json').read_text())
        require(status['complete'] and status['exit_code'] == 0 and
                not status['timed_out'] and not status['cancelled'], 'incomplete run')
        log = (run/'gem5.log').read_text()
        require(log.count('end of SimPoint interval') == 1 and
                log.count('end of warmup, starting to simulate SimPoint') == 1 and
                not re.search(r'fatal:|panic:|Traceback|Assertion .*failed',log), 'completion marker')
        require(not list(run.glob('*.sqlite*')), 'unexpected DB in stats-only formal run')
        board = json.loads((run/'config.json').read_text())['board']
        blocks = common.stats_blocks(run/'stats.txt'); require(len(blocks) == 2, 'stats blocks')
        cpu = board['processor']['cores'][1]['core']['path']
        for stats, expected in zip(blocks, (10000000,100000000)):
            require(expected <= stats[cpu+'.thread_0.numInsts'] <= expected+12, 'instruction scope')
            check_sample(board, stats, arm)
        s = blocks[-1]; multi = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['path']+'.'
        p = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']+'.'
        insts, cycles = s[cpu+'.commitStats0.numInsts'], s[cpu+'.numCycles']
        require(cycles > 0 and math.isclose(insts/cycles,s[cpu+'.ipc'],abs_tol=1e-6), 'IPC check')
        rows.append(dict(workload=run.parents[1].name,sid=int(run.name.split('-')[-1]),arm=arm,
                         instructions=int(insts),cycles=int(cycles),ipc=insts/cycles,
                         **{k:int(s[p+k]) for k in ('criticalBlocks','trainingEvents',
                         'targetAddressOverflowsVaWidth','targetAddressOverflowsVaPayload','targetTranslationRequests')},
                         **{'pdipMetadata.'+k:int(s[board['cache_hierarchy']['l2caches'][1]['path']+
                              '.pdipMetadata.'+k]) for k in ('reads','writes')},
                         **{k:int(s[p+'prefetchMetricsV2.'+k]) for k in
                            ('accepted','timelyUseful','lateUseful','unused','otherClosed','unknown','pending',
                             'timelyEpisodes','demandEpisodes')},
                         **{'all.'+k:int(s[multi+'prefetchMetricsV2.'+k]) for k in
                            ('accepted','timelyUseful','lateUseful','unused','otherClosed','unknown','pending',
                             'timelyEpisodes','demandEpisodes')}))
    # All gates precede output creation and every aggregate calculation.
    base = {r['workload']:r['ipc'] for r in rows if r['arm']=='base'}
    for row in rows:
        row['ipc_ratio_vs_base'] = row['ipc']/base[row['workload']]
    out.mkdir(parents=True,exist_ok=False)
    with (out/'per-workload.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    ratios = {arm:math.exp(sum(math.log(r['ipc_ratio_vs_base']) for r in rows
                  if r['arm']==arm)/11) for arm in ARMS}
    (out/'validation.json').write_text(json.dumps(dict(passed=True,completed=44,total=44,
        completed_at=datetime.now().astimezone().isoformat(),residual_processes=[],
        ipc_ratio_geomean=ratios,normalization='same-binary freshly measured base only'),indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(14,5)); labels=list(base)+['GeoMean']
    for i,arm in enumerate(ARMS):
        values=[next(r['ipc_ratio_vs_base'] for r in rows if r['workload']==wl and
                     r['arm']==arm) for wl in base]+[ratios[arm]]
        ax.bar([j+(i-1.5)*.20 for j in range(12)],values,width=.20,label=arm)
    ax.set_xticks(range(12),labels,rotation=65,ha='right');ax.set_ylabel('IPC / fresh base PDIP IPC')
    ax.legend();fig.tight_layout()
    for ext in ('png','pdf'):fig.savefig(out/('ipc-ratios.'+ext),dpi=150)
    plt.close(fig)
    print(json.dumps(dict(passed=True,completed=44,total=44,out=str(out))))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--action',choices=('dry-run','formal','analyze'),required=True)
    p.add_argument('--jobs',type=int,default=16)
    p.add_argument('--timeout',type=int,default=12000)
    p.add_argument('--out',type=Path)
    a=p.parse_args();require(1<=a.jobs<=44,'jobs must be 1..44');root=a.root.resolve()
    require(a.timeout > 0, 'timeout must be positive')
    provenance=verify(root)
    require(a.jobs<=16 or provenance.get('user_authorized_jobs')==a.jobs,
            'jobs above16 require recorded explicit user scope')
    common=install(root);tasks,commands,ckpt,sp=matrix(root,common)
    require(commands==json.loads((root/'dry-run-commands.json').read_text()),'frozen argv changed')
    if a.action=='dry-run':
        print('PASS: 44 commands; fixed signed delta34 plus buffered signed payload; no gem5 started')
    elif a.action=='analyze':
        analyze(root,common,commands,a.out.resolve() if a.out else root/'analysis')
    else:
        state=json.loads((root/'formal/run-status.json').read_text())
        require(state['state'] in ('starting','running') and state['expected_runs']==44
                and state['jobs']==a.jobs,'user-executed wrapper required')
        require(a.timeout==provenance['per_workload_timeout'], 'timeout differs from preflight')
        require(not list((root/'formal/results').rglob('gem5.log')),'output exists; use new experiment')
        ready=json.loads((root/'source-evidence/validation.json').read_text())
        require(ready['passed'] and ready['binary_sha256']==digest(root/'binary/gem5.fast'),
                'accepted smoke binary required')
        buffered_ready=json.loads((root/'smoke/validation.json').read_text())
        require(buffered_ready['passed'] and buffered_ready['binary_sha256']==ready['binary_sha256'],
                'buffered encode smoke must pass for the frozen binary')
        common._stop_event.clear()
        signal.signal(signal.SIGINT,common._stop_all);signal.signal(signal.SIGTERM,common._stop_all)
        failures=0
        with ThreadPoolExecutor(max_workers=a.jobs) as pool:
            pending=[pool.submit(common._run_paper_job,root/'formal/results',point['workload'],
                arm,ckpt,sp,512,8,8192,'lru',False,a.timeout,False,'simpoint',0,10000000,
                100000000,int(point['sid']),pdip_options=options(arm)) for point,arm in tasks]
            for f in as_completed(pending):
                try:failures+=not f.result()
                except Exception as e:failures+=1;print(str(e),file=sys.stderr,flush=True)
        require(not failures,f'{failures} failed jobs; no partial aggregate')


if __name__=='__main__':
    main()
