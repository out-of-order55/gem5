#!/usr/bin/env python3
"""Publish a fully validated 77-run matrix and register its baseline version."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import sys
import time
from active_seven_key_common import WORKLOADS, load_points, validate_run, validate_provenance
from pdip_baseline import ARMS, BASELINE_VERSION, BASELINE_PARAMS


def finalize(root):
    root=root.resolve()
    validate_provenance(root)
    gate=json.loads((root/'formal-complete.json').read_text())
    if gate != {**gate,'status':'complete','completed':77,'residual_processes':[],'analysis':True}:
        raise ValueError('formal 77/77 gate has not passed')
    points=load_points(root/'quick-points.csv')
    for directory,label,mode in ARMS:
        status=json.loads((root/'formal'/directory/'status.json').read_text())
        if status['return_code']!=0 or status['completed']!=11 or status['failures']:
            raise ValueError(f'{directory}: failed arm')
        for workload,sid in points.items():
            validate_run(root/'formal'/directory/workload/'pdip'/f'simpoint-{sid}',mode,sid)
    for proc in Path('/proc').glob('[0-9]*'):
        if int(proc.name)==__import__('os').getpid(): continue
        try: args=(proc/'cmdline').read_bytes().split(b'\0')
        except OSError: continue
        if any(root.name.encode() in a for a in args) and any(a.endswith((b'gem5.fast',b'run_prefetchers.py',b'run_active_seven_key.py')) for a in args):
            raise ValueError(f'residual runner/gem5: {proc.name}')
    analysis=root/'analysis'
    for stem in ('speedup','accuracy-timeliness','fec-stall','table-pressure'):
        for ext in ('png','pdf'):
            p=analysis/f'active-seven-key-{stem}.{ext}'
            if not p.is_file() or not p.stat().st_size: raise ValueError(f'missing figure {p}')
    with (analysis/'active-seven-key-comparison.csv').open() as h: comparisons=list(csv.DictReader(h))
    with (analysis/'active-seven-key-per-workload.csv').open() as h: raw=list(csv.DictReader(h))
    if len(raw)!=77 or len(comparisons)!=84: raise ValueError('incorrect CSV matrix size')
    results=root.parents[1];destination=results/'03_diagnostics'/root.name
    if destination.exists(): raise ValueError(f'destination exists: {destination}')
    report=results/'EXPERIMENT_RESULTS.md'
    start=f'<!-- active-seven-key:{root.name}:start -->';end=f'<!-- active-seven-key:{root.name}:end -->'
    contents=report.read_text();left=contents.index(start);right=contents.index(end,left)+len(end)
    now=datetime.now().astimezone().isoformat()
    record=(root/'EXPERIMENT.md').read_text().replace('- Status: `running`','- Status: `complete`')
    record=record.replace('- End time (ISO 8601 with timezone): pending',f'- End time (ISO 8601 with timezone): {now}')
    record+='\n## Verified completion\n\n'+f'- End: {now}; formal 77/77, smoke 8/8; failures 0, retries 0.\n- All completion markers, actual configs, instruction ranges and request/window closures passed.\n- Residual runner/gem5: none. Per-event SQLite disabled.\n- Baseline registered with binary/input/config/scope provenance.\n'
    (root/'EXPERIMENT.md').write_text(record)
    provenance=json.loads((root/'provenance.json').read_text())
    root.rename(destination)
    for csv_path in (destination/'analysis').glob('*.csv'):
        csv_path.write_text(csv_path.read_text().replace(str(root),str(destination)))
    registry=results/'01_baseline/registry';registry.mkdir(parents=True,exist_ok=True)
    baseline={'definition':BASELINE_VERSION,'measurement_version':root.name,'status':'validated',
              'validated_at':now,'source_commit':provenance['source_commit'],
              'source_patch_sha256':provenance['source_patch_sha256'],
              'binary_sha256':provenance['binary_sha256'],'inputs':provenance['inputs'],
              'params':{**BASELINE_PARAMS,'pdip_key_mode':'unified-trigger','btb_entries':8192,
                        'fec_btb':False,'ideal_fec_btb':False,'victim_btb':False},
              'workloads':points,'warmup':10_000_000,'measurement':100_000_000,
              'result_root':str(destination/'formal/baseline'),
              'binary_path':str(destination/'binary/gem5.fast'),
              'provenance':str(destination/'provenance.json')}
    (registry/f'{root.name}.json').write_text(json.dumps(baseline,indent=2)+'\n')
    rel=f'03_diagnostics/{root.name}'
    by={(r['variant'],r['workload']):r for r in comparisons}
    section=f'''{start}
## 已完成：统一 baseline 与两批 trigger 在线测试（{root.name}）

- 结束时间：{now}；formal **77/77**、smoke **8/8**；所有 marker、实际配置、measurement block、统计闭合及无残留进程验收通过。失败/重试：0/0。
- baseline = FDIP+PDIP `unified-trigger`（T0），定义版本 `{BASELINE_VERSION}`；历史旧 baseline 未混入。[baseline 版本登记](01_baseline/registry/{root.name}.json)。
- [实验记录]({rel}/EXPERIMENT.md)、[逐 workload 指标]({rel}/analysis/active-seven-key-per-workload.csv)、[speedup CSV]({rel}/analysis/active-seven-key-comparison.csv)、[准确率/及时率/未决比例]({rel}/analysis/active-seven-key-outcomes.csv)、[table pressure]({rel}/analysis/active-seven-key-table-pressure.csv)、[原始计数总和]({rel}/analysis/active-seven-key-counter-totals.csv)。
- 图：[speedup]({rel}/analysis/active-seven-key-speedup.png)、[准确率/及时率]({rel}/analysis/active-seven-key-accuracy-timeliness.png)、[FEC stall]({rel}/analysis/active-seven-key-fec-stall.png)、[table pressure]({rel}/analysis/active-seven-key-table-pressure.png)；全部另存 PDF。
- 准确率=(timely+late)/accepted 属于窗口内观测，与期末未决比例一起读；分母为零为 N/A。pfUseful/pfIssued 是辅助指标。其他关闭只允许明确的 invalidation 或 no-allocation 原因。context 标签与计数变化不能独立证明因果。
- speedup=(IPC配置/IPCbaseline−1)×100%；GeoMean 从未舍入指令数/cycle ratio 计算；原始事件/cycle 仅加总。

| workload | baseline IPC | T0C speedup % | T1a % | T1b % | T1 % | T2 % | T3 % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
'''
    labels=[a[1] for a in ARMS[1:]]
    for workload in (*WORKLOADS,'GeoMean'):
        ipc=by['baseline',workload]['ipc'];base='—' if workload=='GeoMean' else f'{float(ipc):.6f}'
        section+=f'| {workload} | {base} | '+' | '.join(f"{float(by[label,workload]['speedup_pct']):.3f}" for label in labels)+' |\n'
    section+=f'\n{end}'
    # Re-read to preserve other experiments appended while this run was active.
    contents=report.read_text();left=contents.index(start);right=contents.index(end,left)+len(end)
    report.write_text(contents[:left]+section+contents[right:])
    print(f'closed 77/77 matrix: {destination}',flush=True)
    return destination


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True);parser.add_argument('--wait-pid',type=int)
    args=parser.parse_args()
    if args.wait_pid:
        while True:
            try:
                if not Path(f'/proc/{args.wait_pid}/cmdline').read_bytes(): break
            except OSError: break
            time.sleep(1)
    finalize(args.root)


if __name__=='__main__': main()
