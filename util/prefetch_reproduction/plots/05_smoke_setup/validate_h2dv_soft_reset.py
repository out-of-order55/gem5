#!/usr/bin/env python3
"""Accept bounded local-refinement runs and plot their state-machine coverage."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import sys

from validate_h2dv_hierarchical import validate

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '03_diagnostics'))
from analyze_h2dv_ducb import residual
from h2dv_ducb_metrics import digest
from h2dv_trace import connect


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment', type=Path, nargs='+', required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    assert not a.out.exists()
    accepted, coverage, transitions = [], [], []
    for root in a.experiment:
        root = root.resolve()
        manifest = json.loads((root/'manifest.json').read_text())
        status = json.loads((root/'status.json').read_text())
        assert status['completed'] == status['total'] == manifest['runs'] == 1
        assert status['failed'] == 0 and not residual(root)
        assert digest(root/'binary/gem5.fast') == manifest['binary_sha256']
        command, = json.loads((root/'commands.json').read_text())
        run = Path(command['run'])
        exit_status = json.loads((run/'exit-status.json').read_text())
        assert exit_status['complete'] and exit_status['returncode'] == 0
        assert command['argv'] == exit_status['argv']
        result = validate(run, manifest['warmup_insts'], manifest['measurement_insts'], min_refinements=1)
        assert result['soft_reset_epochs'] == manifest['soft_reset_epochs']
        assert manifest['preserve_learning_history'] and manifest['reference_frozen_for_roi']
        with connect(run) as conn:
            for row in conn.execute('SELECT * FROM hierarchy_updates WHERE stage=4 AND next_stage=3 ORDER BY window'):
                # The independent validator has already checked all fresh
                # rewards, next-arm decisions and exact persistent Q states.
                transitions.append(dict(test=root.name, window=row['window'], locked_arm=row['locked_arm']))
        result.update(test=root.name, run=str(run), binary_sha256=manifest['binary_sha256'],
            stats_sha256=digest(run/'stats.txt'), config_sha256=digest(run/'config.json'),
            database_sha256=digest(run/'h2dv.sqlite'))
        accepted.append(result)
        coverage.append(dict(test=root.name, interval=result['soft_reset_epochs'], **{
            stage:result['stage_windows'].get(i, 0) for i, stage in enumerate(
                ('calibration', 'sets', 'ways', 'stable', 'local_refine'))}))
    assert {r['interval'] for r in coverage} >= {50, 100}
    a.out.mkdir(parents=True)
    for filename, records in (('stage-coverage.csv', coverage), ('refinement-winners.csv', transitions)):
        with (a.out/filename).open('w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(records[0]), lineterminator='\n')
            w.writeheader(); w.writerows(records)
    report = dict(passed=True, completed=len(accepted), total=len(accepted), failures=0,
        checked_at=datetime.now().astimezone().isoformat(), tests=accepted, residual_processes=[],
        scope='Bounded controller correctness at 50/100 stable epochs; no formal performance claim',
        command_argv=sys.argv)
    (a.out/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 4), layout='constrained')
    bottom = [0] * len(coverage)
    for stage in ('calibration', 'sets', 'ways', 'stable', 'local_refine'):
        values = [r[stage] for r in coverage]
        ax.bar(range(len(coverage)), values, bottom=bottom, label=stage)
        bottom = [a+b for a, b in zip(bottom, values)]
    ax.set_xticks(range(len(coverage)), [f"{r['interval']} stable epochs" for r in coverage])
    ax.set_ylabel('Validated windows'); ax.set_title('Soft-reset correctness smoke | state coverage')
    ax.legend()
    for ext in ('png', 'pdf'): fig.savefig(a.out/f'stage-coverage.{ext}', dpi=150)
    plt.close(fig)
    print(json.dumps(report, indent=2))


if __name__ == '__main__': main()
