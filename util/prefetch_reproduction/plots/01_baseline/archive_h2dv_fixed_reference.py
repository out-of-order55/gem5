#!/usr/bin/env python3
"""Archive a checked fixed-configuration snapshot, including its missing cells.

This registers a historical per-point reference, not a fully complete controlled
measurement baseline. No simulations are launched and no source output is moved.
"""
import argparse
import ast
import csv
import json
import math
from datetime import datetime
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[4]
DIAGNOSTICS = ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'
sys.path.insert(0, str(DIAGNOSTICS))
from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import read_run
from h2dv_ducb_metrics import digest
from plot_fixed_geometry_union_vs_base import check_l1_only


def load(path):
    return json.loads(path.read_text())


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def read_csv(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def snapshot_runtime(out):
    """Preserve the plotting/validation helpers and local import dependencies."""
    todo = [DIAGNOSTICS / 'plot_fixed_geometry_union_vs_base.py', Path(__file__).resolve()]
    seen = set()
    while todo:
        source = todo.pop()
        if source in seen:
            continue
        seen.add(source)
        dest = out / 'runtime' / source.relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        for node in ast.walk(ast.parse(source.read_text())):
            modules = ([node.module] if isinstance(node, ast.ImportFrom) else
                       [alias.name for alias in node.names] if isinstance(node, ast.Import) else [])
            for module in modules:
                if not module:
                    continue
                for directory in (source.parent, DIAGNOSTICS, ROOT / 'util/prefetch_reproduction'):
                    candidate = directory / (module.split('.')[0] + '.py')
                    if candidate.is_file():
                        todo.append(candidate)
                        break


def verify(out):
    validation = load(out / 'archive-validation.json')
    assert validation['passed']
    for rel, expected in validation['artifact_sha256'].items():
        assert digest(out / rel) == expected, rel
    rows = read_csv(out / 'fixed-configurations-vs-base-pdip.csv')
    assert len(rows) == 341 and sum(r['status'] == 'complete' for r in rows) == 339
    assert all(Path(r['run']).is_relative_to(out) for r in rows)
    return dict(passed=True, complete=339, total=341,
                archived_artifacts=len(validation['artifact_sha256']), archive=str(out))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    out = args.out.resolve()
    if args.verify_only:
        print(json.dumps(verify(out)))
        return
    assert args.source is not None
    source = args.source.resolve()
    baseline = ROOT / 'results/prefetch_reproduction/01_baseline'
    assert out.parent == baseline and not out.exists()
    version_record = baseline / 'registry' / (out.name + '.json')
    latest_record = baseline / 'registry/latest-h2dv-fixed.json'
    alias = baseline / 'latest-h2dv-fixed'
    assert not version_record.exists() and not latest_record.exists()
    assert not alias.exists() and not alias.is_symlink()
    selected = load(source / 'validation.json')
    assert selected['plotted_complete'] == 339 and selected['plotted_total'] == 341
    assert not selected['aggregate_computed']
    base_record = baseline / 'registry/latest-pdip.json'
    base_hash = digest(base_record)
    base = load(base_record)
    assert base['measurement_version'] == selected['base_version']
    families = selected['source_validation']
    assert all(not residual(Path(f['root'])) for f in families.values())
    tables = {name: read_csv(source / name) for name in (
        'fixed-configurations-vs-base-pdip.csv', 'overlapping-e2dv-12way-vs-base-pdip.csv')}
    assert sum(map(len, tables.values())) == 396
    out.mkdir()
    shutil.copytree(source, out / 'source-analysis')
    for ext in ('png', 'pdf'):
        shutil.copy2(source / f'all-workloads-speedup-vs-base-pdip.{ext}', out)
    (out / 'binary').mkdir()
    binaries = {}
    for family, evidence in families.items():
        meta = out / 'source-evidence' / family
        meta.mkdir(parents=True)
        for name in ('commands.json', 'status.json', 'manifest.json', 'matrix.json'):
            src = Path(evidence['root']) / name
            if src.is_file():
                shutil.copy2(src, meta / name)
        for path, expected in evidence['binary_sha256'].items():
            assert digest(Path(path)) == expected, path
            if expected not in binaries:
                dest = out / 'binary' / (expected + '.gem5.fast')
                shutil.copy2(path, dest)
                binaries[expected] = str(dest.relative_to(out))
    for filename, rows in tables.items():
        for row in rows:
            src = Path(row['run'])
            rel = Path('runs' if row['status'] == 'complete' else 'incomplete-evidence')
            rel /= Path(row['source_family']) / row['configuration'] / row['workload'] / src.name
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dest)  # Independent copies; do not retain mutable symlinks.
            if row['status'] == 'complete':
                assert digest(dest / 'stats.txt') == row['stats_sha256'], src
                assert digest(dest / 'config.json') == row['config_sha256'], src
                cfg, measured = read_run(dest, 10_000_000, 100_000_000,
                                         row['source_family'] != 'l1-only-core1')
                assert math.isclose(measured['ipc'], float(row['fixed_ipc']), rel_tol=1e-12)
                if row['source_family'] == 'l1-only-core1':
                    check_l1_only(dest, cfg)
            row['source_run'] = str(src)
            row['run'] = str(dest)
            row['archive_relative_run'] = str(rel)
            row['archived_binary'] = binaries[row['binary_sha256']]
        write_csv(out / filename, rows)
        print(f'Archived and revalidated {filename}: {len(rows)} rows', flush=True)
    snapshot_runtime(out)
    now = datetime.now().astimezone().isoformat()
    registration = dict(dataset_version=out.name, status='validated-per-point-incomplete-grid',
        selected_by_user='2026-11-16', registered_at=now, experiment_root=str(out),
        default_for='H2DV fixed-configuration data and geometry grid unless explicitly overridden',
        sets=[64, 128, 256, 512, 1024], ways=[4, 6, 8, 12, 16, 18],
        include_l1_only=True, configurations=31, workloads=11, complete_points=339,
        total_points=341, missing_points=families['e2dv-all-cores']['incomplete'],
        warmup=10_000_000, measurement=100_000_000, measurement_core=1,
        ptw_cache_enabled=False, local_entries=256, local_assoc=8,
        mapping='bit-reverse', shared_tail=True,
        sources={k: dict(root=v['root'], complete=v['complete'], total=v['total'],
                        last_exit_status_at=v['last_exit_status_at'],
                        residual_processes=v['residual_processes'], retries=v['retries'])
                 for k, v in families.items()},
        column_source={'4,8,16': 'e2dv-all-cores', '6,12,18': 'h2dv-core1',
                       'L1-only': 'l1-only-core1'},
        other_cores={'e2dv-all-cores': 'same geometry as measurement core',
                     'h2dv-core1': 'fixed S256W12', 'l1-only-core1': 'fixed S256W12'},
        csv=str(out / 'fixed-configurations-vs-base-pdip.csv'),
        overlapping_12way_csv=str(out / 'overlapping-e2dv-12way-vs-base-pdip.csv'),
        binary_by_sha256=binaries, base_pdip_version=selected['base_version'],
        base_pdip_registry=str(base_record), base_registry_sha256=base_hash,
        aggregate_computed=False, source_analysis=str(source),
        reuse_rule='Use completed per-point values only. Preserve source-family and binary labels. '
                   'Two Smallbank 16-way timeouts remain missing. This selects a fixed reference set, '
                   'not a single winning configuration or a new online action-space definition.',
        limitation=selected['limitation'])
    write_json(out / 'registration.json', registration)
    (out / 'README.md').write_text(
        '# 默认 H2DV 固定配置参考集\n\n'
        '用户于 2026-11-16 指定：后续未特殊说明时，固定配置数据及扫描几何集合使用本归档。\n\n'
        '- 5 种 sets、6 种 ways（4/6/8/12/16/18），加 L1-only，共 31 项；11 个 workload。\n'
        '- 主表 341 点，其中 339 点验收通过；Smallbank 的 S128W16、S256W16 超时，保持缺失。\n'
        '- 4/8/16-way 来自 E2DV 所有核扫描；6/12/18-way 及 L1-only 仅改变 core1，其他核固定 S256W12。\n'
        '- 12-way 主表使用 H2DV 数据；另保留 55 点 E2DV 12-way 历史数据，不能静默去重替换。\n'
        '- 本地表 256 entries / 8 ways，bit-reverse、shared-tail，10M warmup / 100M ROI，PTW cache off。\n'
        '- 跨二进制、训练和核范围的历史逐点参考，不是完整受控矩阵；不计算整体排名或 GeoMean。\n'
        '- 相对 Base PDIP 的分母继续由 registry/latest-pdip.json 选择；本次不替换 Base PDIP。\n'
        '- CSV 的 run 指向独立归档副本，source_run 保留来源；原始命令和 config 原样保留其中的历史路径。\n'
        '- runs/ 为完整点；incomplete-evidence/ 仅存超时证据；binary/ 按哈希保留三个版本，runtime/ 保留分析工具。\n\n'
        '校验归档：\n\n```sh\n'
        'python3 util/prefetch_reproduction/plots/01_baseline/archive_h2dv_fixed_reference.py '
        '--verify-only --out results/prefetch_reproduction/01_baseline/latest-h2dv-fixed\n```\n')
    assert all(not residual(Path(f['root'])) for f in families.values())
    hashes = {str(p.relative_to(out)): digest(p) for p in out.rglob('*') if p.is_file()}
    write_json(out / 'archive-validation.json', dict(passed=True, archived_at=now,
        complete_points=339, total_points=341, retained_overlap_points=55,
        incomplete_points=2, source_outputs_moved=False, aggregate_computed=False,
        artifact_sha256=hashes))
    result = verify(out)
    assert digest(base_record) == base_hash
    write_json(version_record, registration)
    alias.symlink_to(out.name)
    write_json(latest_record, registration)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
