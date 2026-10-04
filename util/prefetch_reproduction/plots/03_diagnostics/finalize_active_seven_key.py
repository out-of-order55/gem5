#!/usr/bin/env python3
"""Close a fully validated seven-key matrix after its orchestrator exits."""
from __future__ import annotations
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import sys
import time

DIAGNOSTICS = Path(__file__).resolve().parent
sys.path.insert(0, str(DIAGNOSTICS.parents[2]))
from active_seven_key_common import MODES, WORKLOADS, load_points, validate_run


def finalize(root: Path) -> Path:
    root = root.resolve()
    if not (root / 'formal-complete.json').is_file():
        raise ValueError('formal gate has not completed; no aggregate may be published')
    gate = json.loads((root / 'formal-complete.json').read_text())
    if (gate.get('status') != 'complete' or gate.get('completed') != 88 or
            gate.get('residual_processes') != [] or not gate.get('analysis')):
        raise ValueError('formal completion record does not satisfy the 88-run gate')
    points = load_points(root / 'quick-points.csv')
    for mode in MODES:
        status = json.loads((root / 'formal' / mode / 'status.json').read_text())
        if status['return_code'] != 0 or status['completed'] != 11 or status['failures']:
            raise ValueError(f'{mode}: failed arm')
        for workload, sid in points.items():
            validate_run(root / 'formal' / mode / workload / 'pdip' / f'simpoint-{sid}', mode, sid)
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            args = (proc / 'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        if any(root.name.encode() in a for a in args) and any(
                a.endswith((b'gem5.fast', b'run_prefetchers.py', b'run_active_seven_key.py'))
                for a in args):
            raise ValueError(f'residual runner/gem5: {proc.name}')
    analysis = root / 'analysis'
    stems = ('ipc', 'fec-stall', 'hit-issued-table-pressure', 'trigger-key-gains')
    for stem in stems:
        for extension in ('png', 'pdf'):
            path = analysis / f'active-seven-key-{stem}.{extension}'
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f'missing figure: {path}')
    with (analysis / 'active-seven-key-comparison.csv').open() as handle:
        comparisons = list(csv.DictReader(handle))
    with (analysis / 'active-seven-key-per-workload.csv').open() as handle:
        per_workload = list(csv.DictReader(handle))
    if len(per_workload) != 88 or len(comparisons) != 96:
        raise ValueError('incorrect complete-matrix CSV row count')
    results = root.parents[1]
    destination = results / '03_diagnostics' / root.name
    if destination.exists():
        raise ValueError(f'final category already exists: {destination}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone().isoformat()
    report = results / 'EXPERIMENT_RESULTS.md'
    contents = report.read_text()
    start_marker = f'<!-- active-seven-key:{root.name}:start -->'
    end_marker = f'<!-- active-seven-key:{root.name}:end -->'
    if start_marker not in contents or end_marker not in contents:
        raise ValueError('running report markers are missing')
    text = (root / 'EXPERIMENT.md').read_text()
    text = text.replace('- Status: `running`', '- Status: `complete`')
    text = text.replace(
        '- End time (ISO 8601 with timezone): pending formal completion; smoke end recorded separately.',
        f'- End time (ISO 8601 with timezone): `{now}`.')
    final_start = text.index('## Final result')
    next_section = text.find('\n## ', final_start + 1)
    following = text[next_section:] if next_section != -1 else ''
    text = text[:final_start] + f'''## Final result

- Final status: `complete`
- End time: `{now}`
- Completed/total: `88/88` formal and `8/8` smoke runs.
- Failed or retried workloads: none.
- Residual-process check: no matching orchestrator, runner, or gem5 process after orchestration exited.
- SQLite integrity: formal SQLite disabled; validation checks any unexpected DB before accepting output.
- Evidence: per-arm status.json, per-run command.sh/config.json/gem5.log/stats.txt; analysis CSV and PNG/PDF.
- Archived location: `{destination}`. Commands and launch metadata above retain the original running location.
- Normalization: all workload IPC ratios vs A0 baseline; GeoMean only over normalized IPC ratios. Raw counters are summed in counter-totals.csv.
- Limits: zero useful/late counters are an observation limit, not proof of zero benefit; context labels and replay accuracy do not establish causal attribution.
''' + following
    (root / 'EXPERIMENT.md').write_text(text)
    root.rename(destination)
    old = str(root)
    for csv_path in (destination / 'analysis').glob('*.csv'):
        csv_path.write_text(csv_path.read_text().replace(old, str(destination)))
    rel = f'03_diagnostics/{root.name}'
    geos = {r['variant']: float(r['ipc_ratio_vs_A0']) for r in comparisons if r['workload'] == 'GeoMean'}
    section = f'''{start_marker}
## 已完成：Active 七种 Trigger 收益验证（{root.name}）

- 状态：`complete`，结束时间 `{now}`；`88/88` formal、`8/8` smoke，所有完成标记、目标实例、measurement stats block、统计闭合、配置与残留进程门槛通过；无失败/重试。
- 输出：[实验记录]({rel}/EXPERIMENT.md)、[逐 workload 原始指标 CSV]({rel}/analysis/active-seven-key-per-workload.csv)、[IPC/FEC 比较 CSV]({rel}/analysis/active-seven-key-comparison.csv)、[表压力 CSV]({rel}/analysis/active-seven-key-table-pressure.csv)、[outcome CSV]({rel}/analysis/active-seven-key-outcomes.csv)、[增量比较 CSV]({rel}/analysis/active-seven-key-increments.csv)、[raw-counter 总和 CSV]({rel}/analysis/active-seven-key-counter-totals.csv)。
- 图：[IPC PNG]({rel}/analysis/active-seven-key-ipc.png)、[IPC PDF]({rel}/analysis/active-seven-key-ipc.pdf)、[FEC PNG]({rel}/analysis/active-seven-key-fec-stall.png)、[表压力 PNG]({rel}/analysis/active-seven-key-hit-issued-table-pressure.png)、[增量收益 PNG]({rel}/analysis/active-seven-key-trigger-key-gains.png)；各图同时生成 PDF。
- 各 key 的 A0-normalized IPC GeoMean：{'; '.join(f'{k}={v:.6f}x' for k,v in geos.items())}。
- 解释边界：在线 IPC 衡量实际性能变化；hit、issued、unused、replacement 与 live references 仅表征行为/表压力。useful/late 为零时保留观测限制，不解释成零预取收益；离线准确率与在线收益的关系需用同 workload/字段口径对照，context/FEC 标签不能证明因果。

| workload | baseline IPC | T0 ratio | T0C ratio | T1a ratio | T1b ratio | T1 ratio | T2 ratio | T3 ratio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
'''
    by_key = {(r['variant'],r['workload']):r for r in comparisons}
    for workload in WORKLOADS:
        ratios = [float(by_key[(label,workload)]['ipc_ratio_vs_A0']) for label in ('T0','T0C','T1a','T1b','T1','T2','T3')]
        section += f"| {workload} | {float(by_key[('baseline',workload)]['ipc']):.6f} | " + ' | '.join(f'{v:.6f}' for v in ratios) + ' |\n'
    section += '| GeoMean | — | ' + ' | '.join(f'{geos[k]:.6f}' for k in ('T0','T0C','T1a','T1b','T1','T2','T3')) + f' |\n\n{end_marker}'
    contents = report.read_text()
    left=contents.index(start_marker)
    right=contents.index(end_marker,left)+len(end_marker)
    report.write_text(contents[:left]+section+contents[right:])
    print(f'closed complete 88/88 matrix: {destination}',flush=True)
    return destination


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--wait-pid',type=int)
    args=parser.parse_args()
    if args.wait_pid:
        while True:
            try:
                if not Path(f'/proc/{args.wait_pid}/cmdline').read_bytes():
                    break
            except OSError:
                break
            time.sleep(1)
    finalize(args.root)


if __name__=='__main__':
    main()
