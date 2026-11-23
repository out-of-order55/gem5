#!/usr/bin/env python3
"""Freeze a user-selected, fully checked functional workload subset as baseline.

The incomplete parent experiment stays in 06_running. No simulator is launched.
"""
import argparse
import ast
import csv
from datetime import datetime
import json
import math
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[4]
DIAG = ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'
sys.path.insert(0, str(DIAG))
from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import read_run
from h2dv_ducb_metrics import digest
from plot_h2dv_functional_capacity import plot, records, write_csv


def load(path):
    return json.loads(path.read_text())


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def snapshot_runtime(out):
    todo = [Path(__file__).resolve(), Path(__file__).with_name('plot_h2dv_functional_capacity.py'),
            DIAG / 'report_h2dv_functional_fixed.py', DIAG / 'run_h2dv_ducb.py',
            ROOT / 'gem5-configs/svr-simpoint-run-x86.py']
    seen = set()
    while todo:
        source = todo.pop()
        if source in seen:
            continue
        seen.add(source)
        target = out / 'runtime' / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        for node in ast.walk(ast.parse(source.read_text())):
            modules = ([node.module] if isinstance(node, ast.ImportFrom) else
                       [a.name for a in node.names] if isinstance(node, ast.Import) else [])
            for module in filter(None, modules):
                for directory in (source.parent, DIAG, ROOT / 'util/prefetch_reproduction',
                                  ROOT / 'util/prefetch_reproduction/plots/05_smoke_setup'):
                    candidate = directory / (module.split('.')[0] + '.py')
                    if candidate.is_file():
                        todo.append(candidate)
                        break


def verify(out):
    out = out.resolve()
    accepted = load(out / 'archive-validation.json')
    assert accepted['passed'] and accepted['scope'] == 'complete-functional-workload-subset'
    for rel, expected in accepted['artifact_sha256'].items():
        assert digest(out / rel) == expected, rel
    rows = records(out / 'all-configurations.csv')
    assert len(rows) == accepted['total'] == accepted['completed']
    assert len({(r['workload'], r['configuration']) for r in rows}) == len(rows)
    counts = {}
    for row in rows:
        run = Path(row['run'])
        assert run.is_relative_to(out) and run.is_dir()
        assert digest(run / 'stats.txt') == row['stats_sha256']
        assert digest(run / 'config.json') == row['config_sha256']
        _, data = read_run(run, 10_000_000, 100_000_000, False)
        assert math.isclose(data['ipc'], float(row['ipc']), rel_tol=1e-12)
        counts[row['workload']] = counts.get(row['workload'], 0) + 1
    assert set(counts.values()) == {33}
    assert not residual(out)
    return dict(passed=True, workloads=len(counts), points=len(rows),
                fixed_points=len(counts) * 31, residual_processes=[],
                hashed_artifacts=len(accepted['artifact_sha256']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--analysis', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    out = args.out.absolute()
    if args.verify_only:
        print(json.dumps(verify(out), indent=2))
        return
    assert args.source and args.analysis
    source, analysis = args.source.resolve(), args.analysis.resolve()
    assert not out.exists() and out.parent == ROOT / 'results/prefetch_reproduction/01_baseline'
    baseline = out.parent
    manifest, validation = load(source / 'manifest.json'), load(analysis / 'validation.json')
    summaries = [r for r in records(analysis / 'workload-summary.csv') if r['status'] == 'validated_complete']
    names = [r['workload'] for r in summaries]
    assert names and manifest['checkpoint_kind'] == 'functional'
    assert all(any(c['workload'] == n and c['passed'] and c['points'] == 33
                   for c in validation['workload_checks']) for n in names)
    assert digest(source / 'binary/gem5.fast') == manifest['binary_sha256'] == validation['binary_sha256']
    points = records(analysis / 'per-configuration.csv')
    assert len(points) == len(names) * 33 and {r['workload'] for r in points} == set(names)
    for name in names:
        assert not residual(source / name)
    commands = [c for c in load(source / 'commands.json') if c['workload'] in names]
    command_by_run = {c['run']: c for c in commands}
    out.mkdir()
    (out / 'binary').mkdir()
    shutil.copy2(source / 'binary/gem5.fast', out / 'binary/gem5.fast')
    normalized = []
    for row in points:
        old = Path(row['run'])
        assert digest(old / 'stats.txt') == row['stats_sha256']
        assert digest(old / 'config.json') == row['config_sha256']
        new = out / 'runs' / row['workload'] / row['configuration']
        new.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(old, new)
        write_json(new / 'command.json', command_by_run[str(old)]['argv'])
        normalized.append(dict(row, source_run=str(old), run=str(new)))
    fixed = [r for r in normalized if not r['configuration'].startswith('Base-')]
    write_csv(out / 'all-configurations.csv', normalized)
    write_csv(out / 'fixed-configurations.csv', fixed)
    write_csv(out / 'workload-summary.csv', summaries)
    for arm, filename in [('Base-FDIP', 'baseline-fdip.csv'), ('Base-PDIP', 'baseline-pdip.csv')]:
        write_csv(out / filename, [dict(workload=r['workload'], ipc=r['ipc'], run=r['run'],
            stats_sha256=r['stats_sha256'], config_sha256=r['config_sha256'])
            for r in normalized if r['configuration'] == arm])
    write_json(out / 'commands.json', commands)
    write_json(out / 'inputs.json', {n: load(source / 'inputs.json')[n] for n in names})
    evidence = out / 'source-evidence'
    evidence.mkdir()
    for name in ('manifest.json', 'status.json', 'inputs.json', 'commands.json'):
        shutil.copy2(source / name, evidence / name)
    shutil.copytree(analysis, evidence / 'accepted-analysis')
    snapshot_runtime(out)
    limitations = [
        'User-selected complete 25-workload subset; parent 27-workload experiment remains incomplete.',
        'Hyadapt and TPCH are excluded, not successful measurements; CHBenchmark was excluded at launch.',
        'Functional restore plus 10M warmup / 100M core1 instructions; not representative SimPoints.',
        'Single measurement per configuration; no confidence intervals; offline best is not online performance.',
        'CPU IPC and whole-interval elapsed simulated time differ; scheduling/wait phases can differ.',
        'Lusearch has a major execution-phase mismatch: Base PDIP ROI 79.76079683s, S256W16 ROI 2.2189943135s. '
        'Retained as descriptive measurements, not causal prefetch speedup.',
        'Large Cassandra/H2/Spring/Tomcat IPC gains do not imply equal elapsed-time or business-throughput gains.',
        'Reuse requires matching binary, inputs, actual nonprefetch configuration and measurement scope.']
    now = datetime.now().astimezone().isoformat()
    registration = dict(status='validated-measurements-with-phase-caveats', dataset_version=out.name,
        selected_by_user=now, default_for='Functional H2DV fixed configurations and matched Base FDIP/Base PDIP only',
        experiment_root=str(out), source_experiment=str(source), source_analysis=str(analysis),
        scope='complete-functional-workload-subset', source_experiment_complete=False,
        source_requested_workloads=27, workloads=names, workload_count=len(names),
        excluded_incomplete_workloads=[n for n in manifest['workloads'] if n not in names],
        fixed_configurations=31, fixed_points=len(fixed), baseline_fdip_points=len(names),
        baseline_pdip_points=len(names), completed=len(points), total=len(points),
        binary_sha256=manifest['binary_sha256'], binary_path=str(out / 'binary/gem5.fast'),
        source_commit=manifest['source_commit'], warmup=10_000_000, measurement=100_000_000,
        measurement_core=1, pdip_measurement_core_only=True, other_cores='FDIP only',
        ptw_cache_enabled=False, database_enabled=False, local_entries=256, local_assoc=8,
        sets=manifest['arm_sets'], ways=manifest['arm_ways'], include_l1_only=True,
        mapping='bit-reverse', shared_tail=True, checkpoint_kind='functional',
        csv={k: str(out / v) for k, v in dict(fixed='fixed-configurations.csv',
             fdip='baseline-fdip.csv', pdip='baseline-pdip.csv', summary='workload-summary.csv').items()},
        acceptance=str(out / 'archive-validation.json'), limitations=limitations,
        verify_tool=str(Path(__file__).relative_to(ROOT)))
    metrics = plot(out, out / 'plots')
    registration['geomeans'] = metrics
    write_json(out / 'registration.json', registration)
    (out / 'README.md').write_text(
        '# Functional 默认固定配置与 FDIP/PDIP 参考\n\n'
        '用户于 2026-11-23 指定：之后 functional（func）数据默认以本归档为准。\n\n'
        f'- 版本：`{out.name}`；25 个完整 workload，每个 31 固定配置及同二进制 FDIP/PDIP，共 825/825。\n'
        '- 这是完整 workload 子集；源实验仍未全部完成。Hyadapt、TPCH 不在本参考范围。\n'
        '- core1 测量，其他核仅 FDIP；10M 预热、100M 测量；PTW/DB 关闭，reverse/shared-tail。\n'
        '- `baseline-fdip.csv`、`baseline-pdip.csv` 是本批 functional 分母；不能换用 11-workload SimPoint 分母。\n'
        '- `fixed-configurations.csv` 保存 775 个固定点；`runs/` 保留 825 个原始结果；`binary/` 保留二进制。\n'
        '- `commands.json` 与 `source-evidence/` 保留原始命令及路径，不伪装成已执行的归档路径命令。\n'
        '- GeoMean：PDIP/FDIP +4.282%；逐 workload 最优/PDIP +6.771%；逐 workload 最优/FDIP +11.343%。\n'
        '- Lusearch 的执行阶段显著不一致；Java 的大 IPC 增益不能直接解释为耗时或业务吞吐收益。\n'
        '- 本参考归档实测值并保留上述限制，不认证所有性能差异均由预取导致。\n\n'
        '## 验证与重绘\n\n```sh\ncd /data1/GB/gem5\n'
        f'python3 {Path(__file__).relative_to(ROOT)} --verify-only --out {out.relative_to(ROOT)}\n'
        '```\n\n详细配置、逐点哈希、范围及限制见 `registration.json` 和 `archive-validation.json`。\n')
    hashes = {str(p.relative_to(out)): digest(p) for p in sorted(out.rglob('*')) if p.is_file()}
    write_json(out / 'archive-validation.json', dict(passed=True,
        scope='complete-functional-workload-subset', source_experiment_complete=False,
        completed=len(points), total=len(points), workloads=len(names), checked_at=now,
        residual_processes=[], artifact_sha256=hashes, limitations=limitations))
    result = verify(out)
    # Select the reference only after independent checks of the copied archive pass.
    registry = baseline / 'registry'
    registry.mkdir(exist_ok=True)
    assert not (registry / (out.name + '.json')).exists()
    write_json(registry / (out.name + '.json'), registration)
    latest = registry / 'latest-h2dv-functional.json'
    if latest.exists():
        previous = load(latest)
        write_json(evidence / 'previous-functional-registration.json', previous)
        raise RuntimeError('Existing functional default requires explicit version-preserving selection')
    write_json(latest, registration)
    link = baseline / 'latest-h2dv-functional'
    assert not os.path.lexists(link)
    link.symlink_to(out.name, target_is_directory=True)
    print(json.dumps(dict(result, archive=str(out), geomeans=metrics), indent=2))


if __name__ == '__main__':
    main()
