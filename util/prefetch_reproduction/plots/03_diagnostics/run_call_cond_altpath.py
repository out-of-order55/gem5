#!/usr/bin/env python3
"""Sequential smoke/formal call first-taken diagnostics with mandatory records."""
from __future__ import annotations
import argparse,csv,datetime,hashlib,json,math,os,shlex,shutil,signal,subprocess,sys,time
from pathlib import Path
from analyze_call_cond_altpath import validate
from analyze_fec_coarse_cause import final_stats
ROOT=Path(__file__).resolve().parents[4]
HERE=Path(__file__).resolve().parent
REPORT=ROOT/'results/prefetch_reproduction/EXPERIMENT_RESULTS.md'
def now():return datetime.datetime.now().astimezone().isoformat()
def digest(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def processes(root):
    found=[]
    for path in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            argv=path.read_bytes().split(b'\0');pid=int(path.parent.name)
            if pid==os.getpid() or not argv:continue
            name=Path(os.fsdecode(argv[0])).name
            if (name.startswith('python') or name.startswith('gem5.')) and root.name.encode() in b' '.join(argv):
                found.append(dict(pid=pid,pgid=os.getpgid(pid),command=os.fsdecode(b' '.join(argv))))
        except (OSError,ValueError):pass
    return found
def cleanup(root):
    found=processes(root)
    for group in {x['pgid'] for x in found}:
        if group==os.getpgrp():continue
        try:os.killpg(group,signal.SIGTERM)
        except ProcessLookupError:pass
    until=time.monotonic()+5
    while processes(root) and time.monotonic()<until:time.sleep(.2)
    for group in {x['pgid'] for x in processes(root)}:
        if group==os.getpgrp():continue
        try:os.killpg(group,signal.SIGKILL)
        except ProcessLookupError:pass
    return dict(signalled=found,residual=processes(root))
def completed_detail(root):
    with (root/'analysis/altpath-icache-miss-by-workload.csv').open() as f:rows=list(csv.DictReader(f))
    selected={r['workload']:r for r in rows if r['taken_ordinal']=='1' and r['n']=='1' and r['key_type']=='0' and r['cohort']=='all'}
    lookup={(r['workload'],r['cohort']):r for r in rows if r['taken_ordinal']=='1' and r['n']=='1' and r['key_type']=='0'}
    text='所有 marker、配置对象、DB integrity、首个 taken / request / FEC 闭合和残留进程检查通过。下表为首个实际 taken cond 的 target 第一行；H/C 为独立历史定义。\n\n'
    text+='| workload | 全部正确路径 ROI miss | target miss | no-FEC | FEC | stall cycles | H + fallthrough miss | C + fallthrough miss |\n|---|---:|---:|---:|---:|---:|---:|---:|\n'
    for name,r in selected.items():
        values=[r[k] for k in ('all_correct_path_roi_misses','misses','miss_no_fec','miss_with_fec','stall_cycles')]
        values += [lookup[name,cohort]['misses'] for cohort in ('H_fallthrough','C_fallthrough')]
        text+='| '+name+' | '+' | '.join(values)+' |\n'
    rel=f'06_running/{root.name}'
    text+=f'\n完整 N=1/2/4/8、ordinal=1..4、callee/callsite 两种 key：[I-cache CSV]({rel}/analysis/altpath-icache-miss-by-workload.csv)、[FEC CSV]({rel}/analysis/altpath-fec-by-workload.csv)。\n\n'
    text+=f'[call / NT / no_taken]({rel}/analysis/call-cond-by-workload.csv)、[fallthrough 分类]({rel}/analysis/fallthrough-by-workload.csv)、[候选结果]({rel}/analysis/candidate-outcomes-by-workload.csv)、[提前量]({rel}/analysis/lead-time-by-workload.csv)、[定义及限制]({rel}/analysis/analysis-definition.json)、[验证]({rel}/analysis/verification.json)。\n\n'
    text+=f'![target miss 份额]({rel}/analysis/miss_share.png)\n\n![候选成本]({rel}/analysis/candidate_outcomes.png)\n\n![call 提前量]({rel}/analysis/call_lead_distribution.png)\n\n'
    text+='无界历史观测只说明机会，未实现真实预取，不能当作 miss/stall 降幅或 IPC 收益。候选时刻的驻留/outstanding 未采样，保留 unknown；cond ready 使用 fetch tick 加一周期的 proxy；有限表未重放。\n\n'
    doc=(root/'EXPERIMENT.md').read_text()
    text+='启动、完成检查、CSV和图生成命令见实验文档：\n\n'
    for line in doc.splitlines():
        if line.startswith(('- Launch command:','- Completion-check command:','- Analysis/CSV command:')):text+=line+'\n'
    text+='- 图生成：同 Analysis/CSV command，使用 `--figures png pdf`。\n'
    return text
def report(root,status,detail):
    a,b=f'<!-- {root.name}:start -->',f'<!-- {root.name}:end -->'
    block=f'{a}\n\n## {root.name}：call 内首个实际 taken cond 的 L1-I miss / FEC\n\n状态 `{now()}`：**{status}**。{detail}\n\n实验文档：[EXPERIMENT.md](06_running/{root.name}/EXPERIMENT.md)。\n\n{b}'
    old=REPORT.read_text()
    if a in old:old=old[:old.index(a)]+block+old[old.index(b)+len(b):]
    else:old+='\n\n'+block+'\n'
    REPORT.write_text(old)
def document(root,a,binary,points):
    cmd=shlex.join([sys.executable,str(Path(__file__).resolve()),*sys.argv[1:]])
    content=(ROOT/'util/prefetch_reproduction/EXPERIMENT_TEMPLATE.md').read_text()
    replacements={
        '- Experiment ID:':root.name,
        '- Status: `planned | smoke | running | complete | rejected`':'smoke' if a.stage=='smoke' else 'running',
        '- Purpose:':'统计 call frame 首个实际 taken conditional target 的全部正确路径 L1-I demand miss，同时输出 no-FEC/FEC/stall cycles。',
        '- Hypothesis or question:':'历史 strong-T candidate 能否提前覆盖本次首个 taken cond 的 target miss；NT不占taken ordinal。',
        '- Start time (ISO 8601 with timezone):':now(),'- End time (ISO 8601 with timezone):':'pending',
        '- Replacement experiment, if rejected:':'none',
        '- Repository branch:':subprocess.check_output(['git','branch','--show-current'],cwd=ROOT,text=True).strip(),
        '- Source commit:':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()+'; dirty snapshot retained in source-used.patch and status.txt',
        '- Binary path:':str(binary),'- Binary SHA256:':digest(binary),
        '- Configuration file and relevant parameters:':'gem5-configs/svr-simpoint-run-x86.py; pdip-monitor, call_cond_monitor=true; TAGE-SC-L, BTB=8192/victim=0/FEC-BTB off; target core1/monitor1; actual config verified. Controlled SE uses call_cond_microbench.py, core0, BTB=8192 or 8.',
        '- Workload/SimPoint list:':str(points)+('; smoke uses benchbase-noop sid0 and the directed SE program' if a.stage=='smoke' else '; exactly 11 frozen workload/SimPoint rows'),
        '- Warmup instructions:':str(a.warmup_insts),'- Measurement instructions:':str(a.measurement_insts),
        '- Per-workload timeout:':str(a.timeout)+' seconds','- Concurrency:':str(a.jobs)+'; one passive group; smoke on/off sequential',
        '- Launch command:':'`'+cmd+'`',
        '- Smoke command:':'same runner --stage smoke; directed on/off/conflict followed by FS on/off; see '+str((a.smoke_root or root)/'commands.json'),
        '- Expected completion marker:':'SE: end of controlled call-cond microbenchmark; FS: end of SimPoint interval',
        '- Expected values, bounds, or closure relations:':'See statistic table and validations below; first taken C after two NT; no-taken/no-cond/nested cases; positive miss and FEC/no-FEC observations; on/off architectural counters equal.',
        '- Smoke result and evidence:':'pending; smoke-validation.json and each analysis/verification.json' if a.stage=='smoke' else 'passed; '+str(a.smoke_root.resolve()/'smoke-validation.json')+'; binary SHA256 matched',
        '- Required completion marker for every workload:':'end of SimPoint interval; directed SE uses its explicit completion marker',
        '- Required nonempty files:':'gem5.log, stats.txt selected measurement block, config.json/ini, requested SQLite databases',
        '- Required database integrity checks:':'PRAGMA integrity_check=ok for every emitted core DB',
        '- Required residual-process check:':'runner child return codes recorded; no process command refers to this unique output directory',
        '- Required completed/total count:':'11/11 formal; all requested smoke scenarios and on/off checks',
        '- Completion-check command:':f'`{sys.executable} {HERE}/analyze_call_cond_altpath.py --root {root} --quick-points {points} --check-only`',
        '- Analysis/CSV command:':f'`{sys.executable} {HERE}/analyze_call_cond_altpath.py --root {root} --quick-points {points} --out {root}/analysis --taken-ordinals 1 2 3 4 --n 1 2 4 8`',
        '- Figure command:':'same analysis command --figures png pdf',
        '- Expected per-workload tables/figures:':'altpath-icache-miss-by-workload.csv, altpath-fec-by-workload.csv, candidate-outcomes-by-workload.csv, verification.json, miss_rate/miss_share/stall_share/miss_fec_split PNG/PDF',
        '- Normalization and GeoMean rule:':'raw requests/events/cycles summed; Aggregate ratio of sums; opportunity shares do not require GeoMean; no IPC performance claim',
        '- Known limitations and `unknown_or_overlap` cases:':'call trigger FTQ/predecode + one CPU cycle; cond_ready=final fetch_tick + one CPU cycle (proxy); history is unbounded, finite-capacity replay deferred because warmup LRU unavailable; call-time residency/outstanding unknown; missing lifecycle/frames unknown; dirty FEC dependencies preserved and frozen; no saved-cycle/IPC claim.',
        '- Final status:':'pending','- Completed/total:':'pending','- Failed or retried workloads:':'none yet',
        '- Evidence links:':'commands.json, run-status.json, source-used.patch, status.txt, analysis/verification.json',
        '- Interpretation:':'pending','- Causal/performance claims and limits:':'observation-only; does not establish causal miss reduction or IPC improvement',
    }
    for key,value in replacements.items():content=content.replace(key,key+' '+value,1)
    content=content.replace('|  |  |  |  |  |',
        '| cc_calls / cc_candidates | configured PDIP monitor core1 (SE core0) | SQLite | online call candidate snapshot; commit-only history | last_order < query_order; all generated outcomes retained |\n'
        '| cc_initial / cc_train | same | SQLite | warmup-end state; every own conditional T/NT commit update | independent ordered replay checks availability, PC, target, 2-bit counter, direction, confidence, update order/tick at every ROI candidate query |\n'
        '| cc_branches.taken_ordinal | same | SQLite | first actual taken conditional per own frame | ordinal=1 implies actual_taken=1; prior own cond are NT; child independent |\n'
        '| cc_branches prediction fields | same | lookup_valid/direction/confidence/early_detected/pred_taken/pred_target | real lookup snapshot and final fetch successor | dummy lookup direction/confidence invalid; exclusive fallthrough path types |\n'
        '| cc_calls outcomes / cc_discontinuities | same | SQLite | generated, pending, committed, return, squash, async/syscall; unknown retained | call outcome and candidate partition closure; no cond vs all NT separated |\n'
        '| cc_visits | same | SQLite | target line request/hit/miss/reuse independent of stall | visits partition; unique owner request; true executed successor |\n'
        '| cc_metadata.confirmed_requests/hits/misses | same | SQLite | ROI correct-path demand requests | requests=hits+misses; misses=confirmed access_in_roi request rows |\n'
        '| cache demandMisses::total | target core1 L1-I (SE core0) | final stats block + line_window_requests | all-path ROI demand misses | raw ROI DB demand misses = cache count; correct-path + unconfirmed wrong-path/boundary = all-path |\n'
        '| retiredMisses / filteredNoDecodeStall / finalizedFECs | same | selected stats block | all finalized correct-path misses / no-stall / FEC | retired=no-stall+FEC; independent request retirement DB closure |\n'
        '| fecDecodeStallCycles | same | stats and canonical request cycles | FEC cycle sum | exact DB/event/request closure |')
    (root/'EXPERIMENT.md').write_text(content)

def main():
    p=argparse.ArgumentParser();p.add_argument('--stage',choices=['smoke','formal'],required=True);p.add_argument('--arm',choices=['passive'],default='passive');p.add_argument('--binary',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--quick-points',type=Path,default=ROOT/'results/prefetch_reproduction/01_baseline/eval-pdip-baseline/quick-points.csv');p.add_argument('--workload',default='benchbase-noop');p.add_argument('--sid',type=int,default=0);p.add_argument('--btb-entries',type=int,default=8192);p.add_argument('--warmup-insts',type=int,default=10000000);p.add_argument('--measurement-insts',type=int,default=100000000);p.add_argument('--jobs',type=int,default=11);p.add_argument('--timeout',type=int,default=24000);p.add_argument('--smoke-root',type=Path);p.add_argument('--directed-root',type=Path)
    a=p.parse_args()
    if not 1<=a.jobs<=13:raise ValueError('max 13 workload threads')
    root=a.out.resolve()
    if root.exists():raise ValueError('output already exists; use a new timestamped directory')
    if ROOT/'results/prefetch_reproduction/06_running' not in root.parents:raise ValueError('new run must be under 06_running')
    root.mkdir(parents=True);(root/'binary').mkdir()
    binary=root/'binary/gem5.fast';shutil.copy2(a.binary.resolve(),binary)
    (root/'source-used.patch').write_bytes(subprocess.check_output(['git','diff','--binary'],cwd=ROOT))
    (root/'status.txt').write_bytes(subprocess.check_output(['git','status','--short'],cwd=ROOT))
    paths=set(subprocess.check_output(['git','diff','--name-only','--','src','gem5-configs','util'],cwd=ROOT,text=True).splitlines())
    paths.update(subprocess.check_output(['git','ls-files','--others','--exclude-standard','--','src','gem5-configs','util'],cwd=ROOT,text=True).splitlines())
    paths.update(['gem5-configs/svr-simpoint-run-x86.py','util/prefetch_reproduction/EXPERIMENT_TEMPLATE.md',
                  str((HERE/'analyze_fec_coarse_cause.py').relative_to(ROOT)),
                  str((HERE/'analyze_fec_control_line_window.py').relative_to(ROOT))])
    paths.update(['src/mem/cache/prefetch/call_cond_monitor.hh','src/mem/cache/prefetch/call_cond_monitor.cc',
                  'src/mem/cache/prefetch/pdip.hh','src/mem/cache/prefetch/pdip.cc',
                  'src/cpu/o3/bac.cc','src/cpu/o3/dyn_inst.hh','src/cpu/o3/ftq.hh',
                  'src/cpu/o3/fetch.hh','src/cpu/o3/fetch.cc',
                  'src/mem/cache/prefetch/Prefetcher.py','src/mem/cache/prefetch/SConscript',
                  'gem5-configs/util/arguments.py','gem5-configs/util/cache_configs.py',
                  'util/prefetch_reproduction/common.py','util/prefetch_reproduction/run_prefetchers.py'])
    paths.update(str((HERE/name).relative_to(ROOT)) for name in ('analyze_call_cond_altpath.py',
                 'run_call_cond_altpath.py','call_cond_microbench.S','call_cond_microbench.py','test_call_cond_altpath.py'))
    hashes={}
    for path in sorted(paths):
        if not (ROOT/path).is_file():continue
        dest=root/'source-used'/path;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/path,dest);hashes[path]=digest(dest)
    (root/'source-hashes.json').write_text(json.dumps(hashes,indent=2)+'\n')
    points=root/'quick-points.csv'
    if a.stage=='smoke':
        with points.open('w',newline='') as f:csv.writer(f).writerows([['workload','sid','speedup_over_fdip_pct'],[a.workload,a.sid,0]])
    else:
        shutil.copy2(a.quick_points.resolve(),points)
        if not a.smoke_root:raise ValueError('formal requires --smoke-root')
        proof=json.loads((a.smoke_root/'smoke-validation.json').read_text())
        if proof['status']!='passed' or proof['binary_sha256']!=digest(binary):raise ValueError('missing smoke gate or changed binary')
        with points.open() as f:
            if len(list(csv.DictReader(f)))!=11:raise ValueError('formal scope must be 11 workloads')
    document(root,a,binary,points)
    (root/'input-hashes.json').write_text(json.dumps(dict(quick_points=digest(points)),indent=2)+'\n')
    manifest=dict(status='smoke' if a.stage=='smoke' else 'running',started=now(),pid=os.getpid(),binary=str(binary),binary_sha256=digest(binary),jobs=a.jobs,stage=a.stage,commands=[])
    def save():(root/'run-status.json').write_text(json.dumps(manifest,indent=2)+'\n')
    save();report(root,manifest['status'],f'观察模式，warmup={a.warmup_insts}，measurement={a.measurement_insts}，jobs={a.jobs}；只启动 passive。')
    def interrupted(signum,frame):raise KeyboardInterrupt(f'received signal {signum}')
    signal.signal(signal.SIGTERM,interrupted)
    def execute(command,log,env=None):
        manifest['commands'].append(command);save();(root/'commands.json').write_text(json.dumps(manifest['commands'],indent=2)+'\n')
        print(now(),'START',shlex.join(command),flush=True)
        with log.open('w') as f:
            child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
            manifest['child_pid']=child.pid;save()
            started=time.monotonic()
            previous=''
            while child.poll() is None:
                if log.name=='gem5.log' and time.monotonic()-started>a.timeout:
                    os.killpg(child.pid,signal.SIGTERM);child.wait(timeout=10);raise TimeoutError(str(log))
                if a.stage=='formal':
                    logs=list((root/'passive').glob('*/*/simpoint-*/gem5.log'))
                    complete=sum('end of SimPoint interval' in x.read_text(errors='replace') for x in logs)
                    state=f'{complete}/11 complete; {len(logs)} workload logs'
                    if state!=previous:print(now(),state,flush=True);previous=state;manifest['progress']=state;save()
                time.sleep(15)
            rc=child.returncode
        manifest.pop('child_pid',None);save()
        if rc:raise RuntimeError(f'command failed rc={rc}: {log}')
    try:
        if a.stage=='smoke':
            exe=root/'micro-program'
            subprocess.run(['gcc','-nostdlib','-static','-Wl,-e,_start','-o',str(exe),str(HERE/'call_cond_microbench.S')],check=True,cwd=ROOT)
            symbols=subprocess.check_output(['nm','-n',str(exe)],text=True)
            (root/'micro-symbols.txt').write_text(symbols)
            for name,extra in [('micro-on',[]),('micro-off',['--trace-off']),('micro-conflict',['--btb-entries','8'])]:
                run=root/name
                if a.directed_root:
                    old=json.loads((a.directed_root/'run-status.json').read_text())
                    if old['binary_sha256']!=digest(binary):raise ValueError('reused directed trace binary differs')
                    shutil.copytree(a.directed_root/name,run)
                    (root/'directed-reuse.json').write_text(json.dumps(dict(source=str(a.directed_root.resolve()),binary_sha256=digest(binary),reason='revalidate NaN equality; simulator data valid'),indent=2)+'\n')
                else:
                    run.mkdir()
                    execute([str(binary),f'--outdir={run}',str(HERE/'call_cond_microbench.py'),'--binary',str(exe),'--db',str(run/'pdip-debug.sqlite'),*extra],run/'gem5.log')
                if name!='micro-off':validate(run,core=0,micro=True)
            on=final_stats(root/'micro-on/stats.txt');off=final_stats(root/'micro-off/stats.txt')
            diff={k:[v,off.get(k)] for k,v in on.items() if k.startswith('board.') and off.get(k)!=v and not (isinstance(v,float) and math.isnan(v) and math.isnan(off.get(k,float('nan'))))}
            if diff:raise ValueError('micro trace perturbed simulation: '+repr(diff))
            # Symbols independently identify C, rather than trusting a stored ordinal alone.
            import sqlite3
            sym={line.split()[2]:int(line.split()[0],16) for line in symbols.splitlines() if len(line.split())==3}
            with sqlite3.connect(root/'micro-on/pdip-debug.sqlite') as c:
                good=c.execute('SELECT COUNT(*) FROM cc_branches WHERE pc=? AND cond_ordinal=3 AND taken_ordinal=1 AND actual_taken=1',(sym['first_taken_c'],)).fetchone()[0]
                if not good:raise ValueError('NT,NT,T selection oracle not exercised')
                for entry in ('no_taken','no_cond'):
                    if not c.execute('SELECT COUNT(*) FROM cc_calls WHERE actual_entry=? AND taken=0 AND outcome=2',(sym[entry],)).fetchone()[0]:raise ValueError('no-taken return case missing: '+entry)
            env=os.environ.copy();env['PDIP_GEM5_BIN']=str(binary)
            base=[sys.executable,str(ROOT/'util/prefetch_reproduction/run_prefetchers.py'),'--config','pdip-monitor','--workload',a.workload,'--quick-points',str(points),'--btb-entries',str(a.btb_entries),'--warmup-insts',str(a.warmup_insts),'--measurement-insts',str(a.measurement_insts),'--jobs','1','--timeout',str(a.timeout)]
            execute([*base,'--call-cond-monitor','--out',str(root/'passive')],root/'passive-runner.log',env)
            run=root/'passive'/a.workload/'pdip-monitor'/f'simpoint-{a.sid}'
            proof=validate(run)
            execute([*base,'--out',str(root/'trace-off')],root/'trace-off-runner.log',env)
            off=final_stats(root/'trace-off'/a.workload/'pdip-monitor'/f'simpoint-{a.sid}'/'stats.txt');on=final_stats(run/'stats.txt')
            diff={k:[v,off.get(k)] for k,v in on.items() if k.startswith('board.') and off.get(k)!=v and not (isinstance(v,float) and math.isnan(v) and math.isnan(off.get(k,float('nan'))))}
            if diff:raise ValueError('FS trace perturbed simulation: '+repr(list(diff.items())[:10]))
            if not proof['no_stall_misses'] or not proof['fec_events']:raise ValueError('both non-FEC misses and FEC must be observed')
            (root/'smoke-validation.json').write_text(json.dumps(dict(status='passed',binary_sha256=digest(binary),micro_symbol_first_taken=good,trace_on_off_equal=True,workload=proof),indent=2)+'\n')
        else:
            env=os.environ.copy();env['PDIP_GEM5_BIN']=str(binary)
            execute([sys.executable,str(ROOT/'util/prefetch_reproduction/run_prefetchers.py'),'--config','pdip-monitor','--call-cond-monitor','--quick-points',str(points),'--btb-entries',str(a.btb_entries),'--warmup-insts',str(a.warmup_insts),'--measurement-insts',str(a.measurement_insts),'--jobs',str(a.jobs),'--timeout',str(a.timeout),'--out',str(root/'passive')],root/'passive-runner.log',env)
        execute([sys.executable,str(HERE/'analyze_call_cond_altpath.py'),'--root',str(root),'--quick-points',str(points),'--out',str(root/'analysis')],root/'analysis.log')
        residual=processes(root)
        if residual:raise ValueError('residual experiment processes: '+repr(residual))
        completed=len(json.loads((root/'analysis/verification.json').read_text()))
        manifest.update(status='complete',finished=now(),completed=completed,total=completed,residual_processes=residual);save()
        (root/'residual-process-check.json').write_text(json.dumps(dict(time=now(),residual=residual),indent=2)+'\n')
        doc=(root/'EXPERIMENT.md').read_text();doc=doc.replace('- Final status: pending','- Final status: complete').replace('- End time (ISO 8601 with timezone): pending','- End time (ISO 8601 with timezone): '+now()).replace('- Completed/total: pending',f'- Completed/total: {completed}/{completed} FS workloads'+('; smoke also checks three directed runs' if a.stage=='smoke' else '')).replace('- Failed or retried workloads: none yet','- Failed or retried workloads: none; residual process check empty')
        doc=doc.replace('- Status: `planned | smoke | running | complete | rejected` '+('smoke' if a.stage=='smoke' else 'running'),'- Status: `complete`')
        doc=doc.replace('- Interpretation: pending','- Interpretation: see full per-workload CSV/PNG/PDF in analysis and unified report; observation-only')
        if a.stage=='smoke':doc=doc.replace('- Smoke result and evidence: pending;','- Smoke result and evidence: passed;')
        (root/'EXPERIMENT.md').write_text(doc)
        report(root,'complete',completed_detail(root))
        print(now(),'COMPLETE',root,flush=True)
    except BaseException as e:
        stopped=cleanup(root)
        manifest.update(status='failed',finished=now(),error=str(e),cleanup=stopped);save();report(root,'failed',str(e)+'；未发布部分汇总。');raise
if __name__=='__main__':
    main()
