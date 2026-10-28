#!/usr/bin/env python3
"""Register an accepted PTW-off Base PDIP measurement without altering history."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp-' + str(os.getpid()))
    temp.write_text(json.dumps(obj, indent=2) + '\n')
    temp.replace(path)


def link_to(path, target):
    require(not path.exists() or path.is_symlink(), 'refuse to replace a non-symlink: ' + str(path))
    temp = path.with_name(path.name + '.tmp-' + str(os.getpid()))
    temp.symlink_to(target)
    temp.replace(path)


def verify_archive(out):
    v = json.loads((out / 'archive-validation.json').read_text())
    require(v['passed'] and v['completed'] == v['total'] == 11, 'invalid acceptance')
    for name, value in v['artifact_sha256'].items():
        require(digest(out / name) == value, 'archive artifact changed: ' + name)
    require(digest(out / 'baseline-pdip.csv') == v['baseline_csv_sha256'], 'baseline CSV changed')
    rows = list(csv.DictReader((out / 'baseline-pdip.csv').open()))
    require(len(rows) == len({(r['workload'], r['sid']) for r in rows}) == 11, '11 unique points required')
    return v


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--version')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    out = args.out.resolve()
    if args.verify_only:
        v = verify_archive(out)
        print(json.dumps({'passed': True, 'points': 11, 'archive': str(out),
                          'baseline_csv_sha256': v['baseline_csv_sha256']}))
        return
    require(args.source is not None and args.version, '--source and --version required')
    source = args.source.resolve()
    repo = Path(__file__).resolve().parents[4]
    baseline = repo / 'results/prefetch_reproduction/01_baseline'
    require(out.parent == baseline and out.name == args.version, 'versioned baseline destination required')
    require(not out.exists(), 'archive already exists')
    registry_dir = baseline / 'registry'
    record = registry_dir / (args.version + '.json')
    require(not record.exists(), 'measurement version already registered')
    old_registry = json.loads((registry_dir / 'latest-pdip.json').read_text())
    old_target = os.readlink(baseline / 'latest-pdip')
    require((baseline / old_target).resolve() == Path(old_registry['experiment_root']),
            'previous latest pointer/registry disagree')
    history_hashes = {str(p): digest(p) for p in (
        registry_dir / (old_registry['measurement_version'] + '.json'), registry_dir / 'latest.json',
        baseline / 'latest-fdip-pdip/baseline-fdip.csv', baseline / 'latest-fdip-pdip/baseline-pdip.csv',
        baseline / old_target / 'baseline-pdip.csv')}
    runtime = source / 'runtime/util/prefetch_reproduction'
    sys.path[:0] = [str(runtime), str(runtime / 'plots/03_diagnostics'),
                    str(runtime / 'plots/05_smoke_setup')]
    import run_pdip_ptwoff_five_arm as frozen
    previous, common = frozen.install(source)
    provenance = previous.verify(source)
    status = json.loads((source / 'formal/run-status.json').read_text())
    accepted = json.loads((source / 'analysis/validation.json').read_text())
    require(status['state'] == 'complete' and status['exit_code'] == 0 and
            status['progress']['complete'] == 44 and status['progress']['failed'] == 0,
            'source wrapper must complete all 44 points')
    require(accepted['passed'] and accepted['completed'] == accepted['total'] == 44 and
            accepted['ptw_cache_enabled'] is False, 'accepted PTW-off analysis required')
    _, commands, _, _ = frozen.matrix(source, common)
    require(commands == json.loads((source / 'dry-run-commands.json').read_text()), 'frozen commands changed')
    rows = frozen.validate_runs(source, common, commands)
    by_workload = {r['workload']: r for r in rows if r['arm'] == 'base'}
    points = list(csv.DictReader((source / 'inputs/quick-points.csv').open()))
    require(len(by_workload) == len(points) == 11, '11 base points required')
    report = json.loads((source / 'analysis-report-v1/summary.json').read_text())
    for name, value in report['raw_artifact_sha256'].items():
        require(digest(source / name) == value, 'accepted source evidence changed: ' + name)
    out.mkdir()
    for name in ('binary', 'configuration', 'runtime', 'source-evidence', 'inputs'):
        shutil.copytree(source / name, out / name, symlinks=True)
    shutil.copy2(source / 'provenance.json', out / 'source-evidence/provenance.json')
    shutil.copy2(source / 'EXPERIMENT.md', out / 'source-experiment.md')
    shutil.copy2(source / 'dry-run-commands.json', out / 'source-evidence/source-matrix-commands.json')
    shutil.copytree(source / 'analysis', out / 'source-analysis')
    shutil.copytree(source / 'analysis-report-v1', out / 'source-analysis-report')
    (out / 'formal').mkdir()
    for name in ('run-status.json', 'EXPERIMENT.md', 'launch-command.sh', 'launcher.log', 'progress.log'):
        shutil.copy2(source / 'formal' / name, out / 'formal' / name)
    runs = []
    configs = []
    for p in points:
        work, sid = p['workload'], int(p['sid'])
        row = by_workload[work]
        require(int(row['sid']) == sid, 'SimPoint mismatch')
        rel = Path('formal/results') / work / 'base' / ('simpoint-' + str(sid))
        shutil.copytree(source / rel, out / rel, symlinks=True)
        board = json.loads((out / rel / 'config.json').read_text())['board']
        frozen.check_config(board)
        configs.append(board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1])
        runs.append({'workload': work, 'sid': sid, 'arm': 'base', 'path': str(rel),
                     'ipc': row['ipc'], 'stats_sha256': digest(out / rel / 'stats.txt'),
                     'config_sha256': digest(out / rel / 'config.json'),
                     'gem5_log_sha256': digest(out / rel / 'gem5.log')})
    keys = ('table_sets', 'table_assoc', 'tag_bits', 'training_probability', 'targets_per_entry',
            'target_address_bits', 'pdip_key_mode', 'event_trigger_training', 'ignore_returns',
            'repeat_trigger_filter', 'source_virtualization', 'source_relative_target_encoding',
            'buffered_trigger_training', 'row_replacement')
    params = {k: configs[0][k] for k in keys}
    require(all({k: c[k] for k in keys} == params for c in configs), 'base config differs')
    with (out / 'baseline-pdip.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=('workload', 'sid', 'ipc'))
        writer.writeheader()
        writer.writerows({k: by_workload[p['workload']][k] for k in ('workload', 'sid', 'ipc')}
                         for p in points)
    metrics = [r for r in csv.DictReader((source / 'analysis-report-v1/per-workload.csv').open())
               if r['arm'] == 'base']
    (out / 'analysis').mkdir()
    with (out / 'analysis/per-workload.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(metrics[0]))
        writer.writeheader(); writer.writerows(metrics)
    now = datetime.now().astimezone().isoformat()
    binary = out / 'binary/gem5.fast'
    require(digest(binary) == accepted['binary_sha256'] == provenance['binary_sha256'], 'binary hash mismatch')
    registration = dict(definition='fdip-pdip-event-trigger-delta34-base-ptwoff',
        measurement_version=args.version, status='validated', selected_by_user='2026-10-28',
        default_for='Future matched PTW-off PDIP comparisons; shared FDIP plus Base PDIP',
        validated_at=now, source_commit=provenance['head'], runner_commit=provenance['runner_commit'],
        binary_sha256=digest(binary), binary_path=str(binary), experiment_root=str(out),
        source_experiment=str(source), result_root=str(out / 'formal/results'),
        provenance=str(out / 'source-evidence/provenance.json'),
        run_status=str(out / 'formal/run-status.json'), acceptance=str(out / 'archive-validation.json'),
        arms=['base'], arm_description='Shared FDIP plus Base PDIP; not PDIP-only.',
        csv={'pdip': str(out / 'baseline-pdip.csv')}, baseline_csv_sha256=digest(out / 'baseline-pdip.csv'),
        params=params, ptw_cache_enabled=False,
        configuration_source='All 11 actual config.json checked; PTW caches/MMU buses absent; walkers directly connect L2.',
        workloads=[{'workload': p['workload'], 'sid': int(p['sid'])} for p in points],
        warmup=10000000, measurement=100000000, measurement_core=1, jobs=status['jobs'], timeout=12000,
        started_at=status['started_at'], completed_at=status['ended_at'],
        analysis=str(out / 'source-analysis/validation.json'), runs=runs,
        previous_default=old_registry['measurement_version'],
        historical_fdip_reference='latest-fdip-pdip/baseline-fdip.csv; different binary; descriptive only.',
        reuse_rule='Match binary SHA256, nonprefetch config, frozen inputs/workload/SimPoint and 10M/100M. Rerun after changes.')
    write_json(out / 'registration.json', registration)
    write_json(out / 'analysis/summary.json', report['per_arm']['base'])
    (out / 'archive-tool').mkdir()
    shutil.copy2(Path(__file__), out / 'archive-tool' / Path(__file__).name)
    (out / 'EXPERIMENT.md').write_text(
        '# Registered PTW-off Base PDIP baseline\n\n'
        f'- Version: `{args.version}`; user-selected 2026-10-28.\n'
        f'- Source: `{source}`; 44/44 matrix accepted; archived Base arm 11/11.\n'
        '- Shared FDIP + Base PDIP; signed VA delta34 v6, event-trigger25%, NRU512x8/tag10, two delta34+mask4, 44KiB.\n'
        '- Encoding/buffer/virtualization/repeat filter disabled; Return ignored.\n'
        '- PTW cache OFF; no MMU buses, walkers directly to L2; L1 ITLB/DTLB64, shared L2 TLB1536/8cycles.\n'
        '- 10M warmup / 100M ROI, core1; source jobs16, timeout12000s.\n'
        f'- Binary SHA256: `{digest(binary)}`.\n'
        '- `baseline-pdip.csv`: selected 11 workload/SimPoint IPC values; `analysis/per-workload.csv`: quality, coverage and TLB counts.\n'
        '- Raw output: `formal/results/`; frozen binary/config/runtime/source/inputs archived.\n'
        '- `formal/run-status.json` and source analyses describe the complete source matrix, not extra archived arms.\n'
        f'- Previous PTW32 reference preserved: `{old_target}`; use it only for matched PTW32 comparisons.\n'
        '- Original pure FDIP pair remains unchanged; cross-binary speedups are descriptive.\n\n'
        'Verify without simulation:\n\n```sh\n'
        f'python3 util/prefetch_reproduction/plots/01_baseline/archive_pdip_ptwoff_base.py --verify-only --out {out}\n```\n')
    hashes = {str(p.relative_to(out)): digest(p) for p in out.rglob('*') if p.is_file()}
    acceptance = dict(passed=True, completed=11, total=11, failed=0, retries=0, residual_processes=[],
        source_completed=44, source_total=44, source_experiment=str(source), archived_at=now,
        baseline_csv_sha256=digest(out / 'baseline-pdip.csv'), binary_sha256=digest(binary),
        ptw_cache_enabled=False, artifact_sha256=hashes)
    write_json(out / 'archive-validation.json', acceptance)
    verify_archive(out)
    if old_registry.get('definition', '').endswith('ptw32'):
        alias = baseline / 'latest-pdip-ptw32'
        require(not alias.exists() or alias.resolve() == (baseline / old_target).resolve(),
                'existing PTW32 alias disagrees')
        link_to(alias, old_target)
    write_json(record, registration)
    link_to(baseline / 'latest-pdip', args.version)
    write_json(registry_dir / 'latest-pdip.json', registration)
    require((baseline / 'latest-pdip').resolve() == out, 'latest pointer mismatch')
    require(json.loads((registry_dir / 'latest-pdip.json').read_text()) == registration, 'latest registry mismatch')
    require(all(digest(Path(p)) == value for p, value in history_hashes.items()), 'historical baseline changed')
    print(json.dumps({'passed': True, 'points': 11, 'version': args.version, 'out': str(out),
                      'baseline_csv_sha256': acceptance['baseline_csv_sha256'],
                      'historical_versions_preserved': True}, indent=2))


if __name__ == '__main__':
    main()
