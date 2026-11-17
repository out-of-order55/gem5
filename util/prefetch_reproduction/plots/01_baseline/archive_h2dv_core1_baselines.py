#!/usr/bin/env python3
"""Archive an accepted core1 fixed matrix and select its fixed/PDIP references."""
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
DIAG = ROOT/'util/prefetch_reproduction/plots/03_diagnostics'
sys.path.insert(0, str(DIAG))
from analyze_h2dv_ducb import residual
from analyze_pdip_e2dv_matched import read_run
from h2dv_ducb_metrics import digest
from archive_pdip_ptwoff_base import link_to, write_json


def load(path):
    return json.loads(Path(path).read_text())


def rows(path):
    with Path(path).open(newline='') as stream:
        return list(csv.DictReader(stream))


def write_csv(path, records):
    with path.open('w', newline='') as stream:
        w = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator='\n')
        w.writeheader(); w.writerows(records)


def snapshot_runtime(out):
    todo = [Path(__file__).resolve(), DIAG/'report_h2dv_fixed_core1.py']
    seen = set()
    while todo:
        source = todo.pop()
        if source in seen: continue
        seen.add(source)
        dest = out/'runtime'/source.relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        for node in ast.walk(ast.parse(source.read_text())):
            modules = [node.module] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names] if isinstance(node, ast.Import) else []
            for module in filter(None, modules):
                for directory in (source.parent, DIAG, ROOT/'util/prefetch_reproduction',
                                  ROOT/'util/prefetch_reproduction/plots/05_smoke_setup'):
                    p = directory/(module.split('.')[0]+'.py')
                    if p.is_file(): todo.append(p); break


def verify(out):
    out = out.resolve(); v = load(out/'archive-validation.json')
    assert v['format'] == 'h2dv-core1-fixed-and-pdip-v1'
    assert v['passed'] and v['completed'] == v['total'] == 352
    for rel, expected in v['artifact_sha256'].items():
        assert digest(out/rel) == expected, rel
    for rel, target in v['internal_symlinks'].items():
        p = out/rel
        assert p.is_symlink() and os.readlink(p) == target
        assert p.resolve().is_relative_to(out)
    all_rows = rows(out/'fixed-configurations.csv')
    assert len(all_rows) == len({(r['workload'], r['configuration']) for r in all_rows}) == 341
    pdip = load(out/'pdip-registration.json')
    assert len(pdip['runs']) == 11 and digest(out/'baseline-pdip.csv') == pdip['baseline_csv_sha256']
    points = all_rows + [dict(workload=r['workload'], configuration='Base-PDIP',
        run=str(out/r['path']), fixed_ipc=r['ipc'], stats_sha256=r['stats_sha256'],
        config_sha256=r['config_sha256']) for r in pdip['runs']]
    for r in points:
        run = Path(r['run']); assert run.is_relative_to(out)
        assert digest(run/'stats.txt') == r['stats_sha256'] and digest(run/'config.json') == r['config_sha256']
        _, d = read_run(run, pdip['warmup'], pdip['measurement'], False)
        assert math.isclose(d['ipc'], float(r['fixed_ipc']), rel_tol=1e-12)
    assert not residual(out)
    return dict(passed=True, fixed_points=341, pdip_points=11, completed=352,
        total=352, residual_processes=[], hashed_artifacts=len(v['artifact_sha256']), archive=str(out))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--pdip-version')
    p.add_argument('--verify-only', action='store_true')
    a = p.parse_args(); out = a.out.absolute()
    if a.verify_only:
        print(json.dumps(verify(out), indent=2)); return
    assert a.source and a.pdip_version
    source = a.source.resolve(); baseline = ROOT/'results/prefetch_reproduction/01_baseline'
    assert out.parent == baseline and not out.exists()
    records = baseline/'registry'
    assert not (records/(out.name+'.json')).exists() and not (records/(a.pdip_version+'.json')).exists()
    m, status = load(source/'manifest.json'), load(source/'status.json')
    analysis = source/'analysis/fdip-pdip-speedup'; accepted = load(analysis/'validation.json')
    assert accepted['passed'] and accepted['completed'] == accepted['total'] == m['runs'] == 352
    assert status['completed'] == status['total'] == 352 and not status['failed']
    assert not residual(source) and digest(source/'binary/gem5.fast') == accepted['binary_sha256'] == m['binary_sha256']
    measurements = rows(analysis/'all-configurations.csv')
    assert len(measurements) == 352
    for r in measurements:
        run = Path(r['run'])
        assert digest(run/'stats.txt') == r['stats_sha256'] and digest(run/'config.json') == r['config_sha256']
    old = {k:load(records/('latest-'+k+'.json')) for k in ('pdip','h2dv-fixed')}
    # Preserve both previous selections independently of mutable latest records.
    fdip_hash = digest(records/'latest.json')
    shutil.copytree(source, out, symlinks=True)
    for entry in out.rglob('*'):
        if entry.is_symlink():
            original = entry.resolve()
            assert original.is_relative_to(source)
            target = out/original.relative_to(source)
            link_to(entry, os.path.relpath(target, entry.parent))
    evidence = out/'source-evidence'; evidence.mkdir()
    for key, record in old.items(): write_json(evidence/('previous-'+key+'-registration.json'), record)
    write_json(evidence/'historical-fdip-registration.json', load(records/'latest.json'))
    snapshot_runtime(out)
    commands = load(source/'commands.json'); command_by_run = {r['run']:r for r in commands}
    normalized, fixed, base_runs, params, input_points = [], [], [], [], []
    for r in measurements:
        old_run = Path(r['run']); rel = old_run.relative_to(source); run = out/rel
        entry = command_by_run[str(old_run)]
        # Exact original argv is useful to existing runners that clone a Base command.
        write_json(run/'command.json', entry['argv'])
        item = dict(r, source_run=str(old_run), run=str(run))
        normalized.append(item)
        if r['configuration'] != 'Base-PDIP':
            fixed.append(dict(item, fixed_ipc=r['ipc'], status='complete'))
        else:
            sid = int(run.name.split('-')[-1])
            base_runs.append(dict(workload=r['workload'], sid=sid, arm='base', path=str(rel),
                ipc=float(r['ipc']), stats_sha256=r['stats_sha256'], config_sha256=r['config_sha256'],
                gem5_log_sha256=digest(run/'gem5.log')))
            b = load(run/'config.json')['board']; pf = b['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
            keys = ('table_sets','table_assoc','tag_bits','training_probability','targets_per_entry',
                'target_address_bits','pdip_key_mode','event_trigger_training','ignore_returns',
                'repeat_trigger_filter','source_virtualization','source_relative_target_encoding',
                'buffered_trigger_training','row_replacement')
            params.append({k:pf[k] for k in keys})
            argv = entry['argv']
            input_points.append(dict(workload=r['workload'], sid=sid, **{f.removeprefix('--').replace('-','_'):
                argv[argv.index(f)+1] for f in ('--kernel','--disk','--checkpoint-dir','--simpoint-dir')}))
    assert all(p == params[0] for p in params)
    write_csv(out/'fixed-configurations.csv',fixed)
    write_csv(out/'fixed-configurations-vs-base-pdip.csv',fixed)
    write_csv(out/'all-configurations.csv',normalized)
    write_csv(out/'baseline-pdip.csv',[dict(workload=r['workload'], sid=r['sid'], ipc=r['ipc']) for r in base_runs])
    write_json(out/'inputs.json',input_points)
    now = datetime.now().astimezone().isoformat()
    common = dict(status='validated', selected_by_user='2026-11-17', registered_at=now,
        experiment_root=str(out), source_experiment=str(source), source_commit=m['source_commit'],
        binary_sha256=m['binary_sha256'], binary_path=str(out/'binary/gem5.fast'),
        warmup=m['warmup_insts'], measurement=m['measurement_insts'], measurement_core=1,
        pdip_measurement_core_only=True, other_cores='FDIP only; no PDIP', ptw_cache_enabled=False,
        jobs=m['jobs'], timeout=m['timeout'], completed_at=accepted['completed_at'],
        inputs=str(out/'inputs.json'), verify_tool='util/prefetch_reproduction/plots/01_baseline/archive_h2dv_core1_baselines.py',
        reuse_rule='Match binary, actual configuration, frozen workload/SimPoint inputs and 10M/100M scope. '
            'Only core1 has PDIP. Source, binary, input, nonprefetch config or scope changes require a new version.')
    pdip = dict(common, definition='fdip-pdip-event-trigger-delta34-base-core1only-ptwoff',
        measurement_version=a.pdip_version, default_for='Base PDIP reference unless explicitly overridden',
        validated_at=now, result_root=str(out), acceptance=str(out/'pdip-archive-validation.json'),
        arms=['base'], arm_description='Shared FDIP plus Base PDIP on core1; core0/core2 FDIP only.',
        csv={'pdip':str(out/'baseline-pdip.csv')}, baseline_csv_sha256=digest(out/'baseline-pdip.csv'),
        params=params[0], workloads=[dict(workload=r['workload'],sid=r['sid']) for r in base_runs], runs=base_runs,
        historical_fdip_reference='01_baseline/latest-fdip-pdip/baseline-fdip.csv; different binary; descriptive only.',
        supersedes=old['pdip']['measurement_version'])
    fixed_reg = dict(common, dataset_version=out.name,
        default_for='H2DV fixed-configuration data, comparisons, heatmaps and geometry grid unless explicitly overridden',
        sets=m['arm_sets'], ways=m['arm_ways'], include_l1_only=True, configurations=31, workloads=11,
        complete_points=341, total_points=341, missing_points=[], local_entries=256,local_assoc=8,
        mapping='bit-reverse',shared_tail=True,csv=str(out/'fixed-configurations.csv'),
        acceptance=str(out/'archive-validation.json'),base_pdip_version=a.pdip_version,
        base_pdip_registry=str(records/(a.pdip_version+'.json')), aggregate_computed=True,
        analysis=str(out/'analysis/fdip-pdip-speedup'),supersedes=old['h2dv-fixed']['dataset_version'],
        known_observations=['Sibench S256W12: IPC change vs same-batch Base PDIP is -39.0648536774%; '
            'completion/configuration/ROI checks passed; cause unresolved; retained in all aggregates.'],
        scope='Complete same-binary core1-only 31-configuration matrix; one SimPoint/workload, no repeated trials. '
            'Default dataset selection does not select a single winning geometry or change online action spaces.')
    write_json(out/'registration.json',fixed_reg);write_json(out/'pdip-registration.json',pdip)
    (out/'README.md').write_text(
        '# 默认固定配置与 Base PDIP baseline\n\n'
        '用户于 2026-11-17 指定本归档为新的固定配置和 PDIP 默认 baseline。\n\n'
        '- 固定配置 31 项、11 个 workload，共 341/341；同批 Base PDIP 11/11；合计 352/352。\n'
        '- 仅 core1 开启 PDIP，其他核仅 FDIP；PTW cache 关闭；10M 预热、100M 测量。\n'
        '- 固定表：sets 64/128/256/512/1024，ways 4/6/8/12/16/18，加 L1-only；本地表 256 entries / 8 ways；bit-reverse、shared-tail。\n'
        '- Base PDIP 为同二进制下的 event-trigger signed delta34，512 sets / 8 ways，10-bit tag，25% training。\n'
        '- 原始 stats/config/log/commands 原样保存；CSV 的 run 指向归档，source_run 指向来源。每个 run 新增 command.json 保存原始 argv，供 runner 复用。\n'
        '- 原始目录保留；归档中的 binary 符号链接已改为归档内部链接。原始 config/argv 中的绝对路径作为历史证据保留。\n'
        '- Sibench S256W12 的约 39.06% IPC 下降原因未定位，保留该点；未做重复试验，不宣称微小排名差异稳定。\n'
        '- 历史 FDIP 和旧 baseline 不变；FDIP 图表仍是跨二进制描述性比较。\n'
        '- runtime/ 冻结本次验收/归档脚本，不代表其源码重建了测量二进制；binary/gem5.fast 和原始 source_commit 为测量证据。\n\n'
        '校验：\n\n```sh\npython3 util/prefetch_reproduction/plots/01_baseline/archive_h2dv_core1_baselines.py '
        '--verify-only --out results/prefetch_reproduction/01_baseline/latest-h2dv-fixed\n```\n')
    pdip_files = [out/'baseline-pdip.csv',out/'pdip-registration.json',out/'binary/gem5.fast']
    pdip_files += [p for r in base_runs for p in (out/r['path']).rglob('*') if p.is_file()]
    write_json(out/'pdip-archive-validation.json',dict(passed=True, completed=11,total=11,failed=0,retries=0,
        residual_processes=[],archived_at=now,binary_sha256=m['binary_sha256'],
        baseline_csv_sha256=digest(out/'baseline-pdip.csv'),
        artifact_sha256={str(p.relative_to(out)):digest(p) for p in pdip_files}))
    hashes = {str(p.relative_to(out)):digest(p) for p in out.rglob('*') if p.is_file()}
    links = {str(p.relative_to(out)):os.readlink(p) for p in out.rglob('*') if p.is_symlink()}
    write_json(out/'archive-validation.json',dict(format='h2dv-core1-fixed-and-pdip-v1',passed=True,
        completed=352,total=352,fixed_complete=341,pdip_complete=11,failures=0,retries=0,
        residual_processes=[],archived_at=now,artifact_sha256=hashes,internal_symlinks=links))
    result = verify(out)
    assert not residual(source) and digest(records/'latest.json') == fdip_hash
    for key, value in old.items():
        assert load(records/('latest-'+key+'.json')) == value, 'selection changed during archival'
    write_json(records/(out.name+'.json'),fixed_reg)
    write_json(records/(a.pdip_version+'.json'),pdip)
    for key, value in (('h2dv-fixed',fixed_reg),('pdip',pdip)):
        link_to(baseline/('latest-'+key),out.name)
        write_json(records/('latest-'+key+'.json'),value)
    assert digest(records/'latest.json') == fdip_hash
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
