#!/usr/bin/env python3
"""Validate sampled-pair SQL against the configured observer's ROI counters."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common import stats_blocks


def validate(run, require_nonzero=False, require_marker=False):
    config = json.loads((run / 'config.json').read_text())
    stats = stats_blocks(run / 'stats.txt')
    if not stats:
        raise ValueError('no completed stats block')
    final = stats[-1]
    objects = []

    def visit(value):
        if isinstance(value, dict):
            if value.get('type') == 'PriorityDirectedPrefetcher':
                objects.append(value)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(config)
    if not objects:
        raise ValueError('no configured PDIP observer')
    rows = []
    for obj in objects:
        path = obj['path']
        if not (obj['monitor_only'] and obj['buffered_trigger_training'] and
                obj['pdip_debug_mode'] == 'sampled-pairs' and
                not obj['source_virtualization'] and
                not obj['phr_stability_db'] and not obj['call_cond_monitor']):
            raise ValueError(f'{path}: unexpected observer configuration')

        def counter(key):
            return int(final[path + '.' + key])

        candidates = counter('samplePairCandidates')
        selected = counter('samplePairSelected')
        rejected = counter('samplePairRejected')
        if candidates != selected + rejected:
            raise ValueError(f'{path}: candidate closure')
        probability = obj['training_probability']
        if (probability == 0 and selected) or (probability == 100 and rejected):
            raise ValueError(f'{path}: sampling boundary')
        for key in ('trainingEvents', 'pfIssued', 'candidates',
                    'targetAddressOverflows', 'admissionUniqueLiveTargets'):
            if counter(key):
                raise ValueError(f'{path}: unexpected {key}')
        db = Path(obj['pdip_debug_db'])
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as con:
            if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError(f'{db}: integrity check')
            tables = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if tables != {'sampled_trigger_targets'}:
                raise ValueError(f'{db}: unexpected tables {tables}')
            count, low, high = con.execute(
                'SELECT COUNT(*),MIN(tick),MAX(tick) FROM sampled_trigger_targets'
            ).fetchone()
            if count != selected:
                raise ValueError(f'{db}: SQL rows {count} != selected {selected}')
            if con.execute('SELECT COUNT(*) FROM sampled_trigger_targets '
                           'WHERE (trigger_addr & 63)!=0 OR (target_addr & 63)!=0 '
                           'OR trigger_addr=target_addr OR tid<0').fetchone()[0]:
                raise ValueError(f'{db}: invalid pair')
            if count and not (final['finalTick'] - final['simTicks'] <= low <=
                              high <= final['finalTick']):
                raise ValueError(f'{db}: warmup leakage or tick outside ROI')
        rows.append(dict(object=path, candidates=candidates, selected=selected,
                         rejected=rejected, self_lines=counter('samplePairSelfLines'),
                         database=str(db), database_bytes=db.stat().st_size))
    if require_nonzero and not sum(r['selected'] for r in rows):
        raise ValueError('no selected pairs; collection path not exercised')
    if (require_marker and 'end of SimPoint interval' not in
            (run / 'gem5.log').read_text()):
        raise ValueError('missing SimPoint completion marker')
    return dict(passed=True, run=str(run), objects=rows)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--require-nonzero', action='store_true')
    p.add_argument('--require-marker', action='store_true')
    a = p.parse_args()
    print(json.dumps(validate(a.run.resolve(), a.require_nonzero, a.require_marker),
                     indent=2))
