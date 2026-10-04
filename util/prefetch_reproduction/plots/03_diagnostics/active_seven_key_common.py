"""Shared strict configuration, stats-block, and closure checks for active keys."""
from __future__ import annotations
import csv
import json
import math
import shlex
from pathlib import Path
import re
import sqlite3

MODES = ('baseline', 'unified-trigger', 't0c-context', 't1a-context',
         't1b-context', 't1-context', 't2-context', 't3-context')
LABELS = ('baseline', 'T0', 'T0C', 'T1a', 'T1b', 'T1', 'T2', 'T3')
WORKLOADS = ('verilator', 'kafka.final', 'benchbase-tpcc2.no_security_features',
             'tomcat.dacapo-new', 'benchbase-ycsb', 'benchbase-twitter',
             'benchbase-voter', 'benchbase-smallbank', 'benchbase-tatp',
             'benchbase-sibench', 'benchbase-noop')
CORE = 'board.processor.cores1.core'
PREFIX = 'board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.'
COUNTERS = ('finalizedFECs', 'fecDecodeStallCycles', 'criticalBlocks',
            'trainingEvents', 'tableLookups', 'predictorHits', 'predictorMisses',
            'tableInsertions', 'tableReplacements', 'candidates', 'issued',
            'admissionTimelyUsefulPrefetches', 'admissionLatePrefetches',
            'admissionUnusedPrefetches', 'admissionLiveDuplicateTargetReferences',
            'admissionUniqueLiveTargets', 'admissionLiveTargetsWithMultipleTriggers',
            'admissionMaxTriggersPerLiveTarget', 'pdipWindowHits',
            'pdipWindowsClosed', 'pdipWindowsUnclosed')
ERROR = re.compile(r'\b(?:fatal|panic)\s*:|Assertion .*failed|assertion failed|TIMEOUT', re.I)


def load_points(path: Path) -> dict[str, int]:
    with path.open(newline='') as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != len(WORKLOADS) or {r['workload'] for r in rows} != set(WORKLOADS):
        raise ValueError(f'{path}: require exactly the 11 quick workloads')
    points = {r['workload']: int(r['sid']) for r in rows}
    if any(sid < 0 for sid in points.values()):
        raise ValueError(f'{path}: negative SimPoint')
    return points


def objects(value):
    if isinstance(value, dict):
        if 'type' in value and 'path' in value:
            yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def read_stats(path: Path, formal: bool = False) -> dict[str, float]:
    blocks = []
    current = None
    for line in path.read_text(errors='replace').splitlines():
        if 'Begin Simulation Statistics' in line:
            current = {}
        elif 'End Simulation Statistics' in line:
            if current is not None:
                blocks.append(current)
            current = None
        elif current is not None:
            f = line.split()
            if len(f) >= 2:
                try:
                    current[f[0]] = float(f[1])
                except ValueError:
                    pass
    expected = 2 if formal else 1
    if len(blocks) != expected or current is not None:
        raise ValueError(f'{path}: expected {expected} complete stats blocks, got {len(blocks)}')
    last = blocks[-1]
    required = [CORE + '.ipc', CORE + '.numCycles', CORE + '.commitStats0.numInsts']
    required += [PREFIX + counter for counter in COUNTERS]
    missing = [key for key in required if key not in last]
    if missing:
        raise ValueError(f'{path}: missing measurement stats: {missing}')
    values = {counter: last[PREFIX + counter] for counter in COUNTERS}
    values.update(ipc=last[CORE + '.ipc'], numCycles=last[CORE + '.numCycles'],
                  committedInstructions=last[CORE + '.commitStats0.numInsts'])
    if any(not math.isfinite(v) or v < 0 for v in values.values()):
        raise ValueError(f'{path}: invalid or negative metric')
    return values


def check_closure(values: dict[str, float]) -> None:
    relations = (
        ('hits + misses = lookups', values['predictorHits'] + values['predictorMisses'] == values['tableLookups']),
        ('window hits = predictor hits', values['pdipWindowHits'] == values['predictorHits']),
        ('closed + unclosed = window hits', values['pdipWindowsClosed'] + values['pdipWindowsUnclosed'] == values['pdipWindowHits']),
        ('issued <= candidates', values['issued'] <= values['candidates']),
        ('replacements <= insertions <= training', values['tableReplacements'] <= values['tableInsertions'] <= values['trainingEvents']),
        ('multi-trigger live targets <= unique live targets', values['admissionLiveTargetsWithMultipleTriggers'] <= values['admissionUniqueLiveTargets']),
    )
    for name, valid in relations:
        if not valid:
            raise ValueError(f'counter closure failed: {name}')
    if values['tableLookups'] <= 0 or values['trainingEvents'] <= 0 or values['ipc'] <= 0:
        raise ValueError('expected nonzero lookup, training, and IPC on the selected workload')


def validate_run(run: Path, mode: str, sid: int, test_insts: int = 0,
                 warmup: int = 10_000_000, measurement: int = 100_000_000) -> dict[str, float]:
    marker = 'end of short instruction test' if test_insts else 'end of SimPoint interval'
    for name in ('command.sh', 'gem5.log', 'stats.txt', 'config.json'):
        if not (run / name).is_file() or not (run / name).stat().st_size:
            raise ValueError(f'{run}: missing nonempty {name}')
    log = (run / 'gem5.log').read_text(errors='replace')
    if marker not in log or ERROR.search(log):
        raise ValueError(f'{run}: missing completion marker or simulator error')
    command = (run / 'command.sh').read_text()
    args = shlex.split(command)
    expected = {'--sid': sid}
    if test_insts:
        expected['--test-insts'] = test_insts
    else:
        expected.update({'--warmup-insts': warmup, '--measurement-insts': measurement})
    for flag, value in expected.items():
        if flag not in args or args[args.index(flag) + 1] != str(value):
            raise ValueError(f'{run}: command does not use {flag} {value}')
    if any(a.startswith('--pdip-debug-db') for a in args):
        raise ValueError(f'{run}: per-event SQLite must be disabled')
    config = json.loads((run / 'config.json').read_text())
    by_path = {o['path']: o for o in objects(config)}
    pdip = by_path.get(PREFIX[:-1], {})
    if not (pdip.get('type') == 'PriorityDirectedPrefetcher' and pdip.get('cpu') == CORE):
        raise ValueError(f'{run}: wrong configured measurement-core PDIP instance')
    expected_params = {'pdip_key_mode': mode, 'monitor_only': False, 'enabled': True,
                       'table_sets': 512, 'table_assoc': 8, 'tag_bits': 10,
                       'training_probability': 25, 'targets_per_entry': 2,
                       'source_relative_target_encoding': False, 'timely_trigger': False,
                       'pdip_debug_db': ''}
    for key, value in expected_params.items():
        if pdip.get(key) != value:
            raise ValueError(f'{run}: configured {key}={pdip.get(key)}, expected {value}')
    fdip = by_path.get(PREFIX.replace('prefetchers1.', 'prefetchers0').rstrip('.'), {})
    if fdip.get('type') != 'FetchDirectedPrefetcher':
        raise ValueError(f'{run}: missing FDIP companion')
    branch = by_path.get(CORE + '.branchPred', {})
    if branch.get('enableIdealFecBtb', False) or branch.get('enableFecBtb', False):
        raise ValueError(f'{run}: baseline companion must not enable FEC-BTB/oracle')
    values = read_stats(run / 'stats.txt', formal=not test_insts)
    try:
        check_closure(values)
    except ValueError as error:
        raise ValueError(f'{run}: {error}') from error
    expected_insts = test_insts or measurement
    if not expected_insts <= values['committedInstructions'] <= expected_insts + 64:
        raise ValueError(f'{run}: incorrect measured instruction count')
    for db in run.glob('*.sqlite*'):
        if db.is_file():
            with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
                if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise ValueError(f'{db}: SQLite integrity failed')
    return values
