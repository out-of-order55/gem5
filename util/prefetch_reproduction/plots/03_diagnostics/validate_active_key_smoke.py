#!/usr/bin/env python3
"""Validate all eight 500K no-DB active key smoke runs."""
from __future__ import annotations
import argparse
import csv
from pathlib import Path
from active_seven_key_common import MODES, LABELS, validate_run


def validate(root: Path) -> list[dict[str, object]]:
    rows = []
    for mode, label in zip(MODES, LABELS):
        run = root / mode / 'benchbase-noop/pdip/simpoint-0'
        values = validate_run(run, mode, 0, test_insts=500_000)
        rows.append({'variant': label, 'key_mode': mode, 'workload': 'benchbase-noop',
                     'status': 'passed', 'path': str(run), **values})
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
