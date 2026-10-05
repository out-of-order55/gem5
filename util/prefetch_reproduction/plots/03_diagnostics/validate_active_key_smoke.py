#!/usr/bin/env python3
"""Validate seven noop and one baseline Sibench 500K no-DB active key smoke runs."""
from __future__ import annotations
import argparse
import csv
from pathlib import Path
from active_seven_key_common import validate_run
from pdip_baseline import ARMS


def validate(root: Path) -> list[dict[str, object]]:
    rows = []
    for directory, label, mode in ARMS:
        workloads = ('benchbase-noop', 'benchbase-sibench') if label == 'baseline' else ('benchbase-noop',)
        for workload in workloads:
            run = root / directory / workload / 'pdip/simpoint-0'
            values = validate_run(run, mode, 0, test_insts=500_000)
            rows.append({'variant': label, 'key_mode': mode, 'workload': workload,
                         'status': 'passed', 'path': str(run), **values})
    baseline = [r for r in rows if r['variant'] == 'baseline']
    for metric in ('pdipAccepted', 'pdipAcceptedRefills', 'admissionTimelyUsefulPrefetches',
                   'admissionLatePrefetches', 'admissionUnusedPrefetches'):
        if not any(r[metric] > 0 for r in baseline):
            raise ValueError(f'baseline smoke does not cover nonzero {metric}')
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args()
    rows = validate(args.root)
    with (args.root / 'smoke-validation.csv').open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    print(f'validated {len(rows)}/8 smoke runs, configured instances, complete stats blocks and closures')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
