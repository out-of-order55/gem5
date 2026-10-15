#!/usr/bin/env python3
"""Freeze and gate the versioned raw-VA PDIP baseline; formal is user-launched."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

REPO = Path(os.environ.get('PDIP_REPO_ROOT', '/data1/GB/gem5')).resolve()
ORIGIN = REPO / 'results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def identity(path):
    s = Path(path).stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def freeze(root):
    require(not (root / 'provenance.json').exists(), 'already frozen; use a new ID')
    before = json.loads((root / 'source/build-input-sha256.json').read_text())
    require(all(digest(REPO / p) == h for p, h in before.items()), 'source changed during build')
    binary = root / 'build/X86/gem5.fast'
    require(binary.is_file(), 'build missing')
    with (root / 'build/helper-tests.log').open('w') as log:
        for name in ('metrics_v2', 'pdip_buffered_trigger', 'pdip_target_encoding'):
            subprocess.run([str(root / ('build/X86/mem/cache/prefetch/' + name + '.test.opt'))],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
    inputs = json.loads((ORIGIN / 'provenance.json').read_text())['external_inputs']
    require(all(identity(x['path']) == x['identity'] for x in inputs), 'frozen external inputs changed')
    (root / 'binary').mkdir()
    shutil.copy2(binary, root / 'binary/gem5.fast')
    for src, dst in (('gem5-configs', 'configuration'),
                     ('util/prefetch_reproduction', 'runtime/util/prefetch_reproduction')):
        shutil.copytree(REPO / src, root / dst,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    subprocess.run(['tar', '--exclude=__pycache__', '--exclude=*.pyc', '-czf',
                    str(root / 'source/built-source.tar.gz'), 'src', 'SConstruct',
                    'build_tools', 'gem5-configs', 'util/prefetch_reproduction'], cwd=REPO, check=True)
    (root / 'source/built-tracked.patch').write_bytes(subprocess.check_output(
        ['git', 'diff', 'HEAD', '--', 'src', 'gem5-configs', 'util/prefetch_reproduction'], cwd=REPO))
    frozen = {str(p.relative_to(root)): digest(p) for d in
              ('binary', 'configuration', 'runtime', 'inputs')
              for p in (root / d).rglob('*') if p.is_file()}
    frozen['source/built-source.tar.gz'] = digest(root / 'source/built-source.tar.gz')
    sha = digest(root / 'binary/gem5.fast')
    write_json(root / 'provenance.json', {
        'built_at': datetime.now().astimezone().isoformat(), 'binary_sha256': sha,
        'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip(),
        'dirty_source': True, 'frozen_sha256': frozen, 'external_inputs': inputs,
        'input_hash_origin': str(ORIGIN / 'provenance.json'), 'build_and_helper_tests': 'passed'})
    for name in ('EXPERIMENT.md', 'formal/EXPERIMENT.md'):
        p = root / name
        p.write_text(p.read_text().replace('@BINARY_SHA256@', sha))
    print('Frozen binary SHA256:', sha)


def verify(root):
    manifest = json.loads((root / 'provenance.json').read_text())
    for name, sha in manifest['frozen_sha256'].items():
        require(digest(root / name) == sha, 'changed frozen artifact: ' + name)
    require(all(identity(x['path']) == x['identity'] for x in manifest['external_inputs']),
            'changed external inputs')
    return manifest


def run(root, action):
    manifest = verify(root)
    if action == 'formal':
        ready = json.loads((root / 'smoke-validation/validation.json').read_text())
        require(ready['ready'] and ready['binary_sha256'] == manifest['binary_sha256'], 'smoke required')
        require(all(digest(root / p) == h for p, h in ready['raw_artifacts'].items()), 'smoke evidence changed')
        state = json.loads((root / 'formal/run-status.json').read_text())['state']
        require(state in ('starting', 'running'), 'use the user-executed outer wrapper')
    out = root / ('formal/results' if action == 'formal' else action)
    require(not list(out.rglob('gem5.log')), 'outputs exist; use a new experiment ID')
    command = [sys.executable, str(root / 'runtime/util/prefetch_reproduction/run_prefetchers.py'),
               '--config', 'pdip', '--pdip-profile', 'raw-va-ftq-v2', '--pdip-key-mode', 'unified-trigger',
               '--ptw-cache-size', '32KiB', '--btb-entries', '8192',
               '--jobs', '16' if action == 'formal' else '1',
               '--timeout', '24000' if action == 'formal' else '600',
               '--quick-points', str(root / 'inputs/quick-points.csv'), '--out', str(out)]
    if action != 'formal':
        command += ['--workload', 'benchbase-twitter']
    if action in ('smoke', 'smoke-address'):
        command += ['--test-insts', '1000000' if action == 'smoke' else '100000']
        if action == 'smoke-address':
            command += ['--pdip-debug-db']
    else:
        command += ['--warmup-insts', '10000000' if action == 'formal' else '100000',
                    '--measurement-insts', '100000000' if action == 'formal' else '100000']
    env = {**os.environ, 'PDIP_REPO_ROOT': str(REPO),
           'PDIP_GEM5_BIN': str(root / 'binary/gem5.fast'),
           'PDIP_GEM5_CONFIG': str(root / 'configuration/svr-simpoint-run-x86.py')}
    subprocess.run(command, cwd=REPO, env=env, check=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', required=True, type=Path)
    p.add_argument('--action', required=True,
                   choices=('freeze', 'verify', 'smoke', 'smoke-reset', 'smoke-address', 'formal'))
    a = p.parse_args()
    root = a.root.resolve()
    if a.action == 'freeze':
        freeze(root)
    elif a.action == 'verify':
        verify(root)
        print('Frozen artifacts and inputs match')
    else:
        run(root, a.action)
