"""Accept the complete MSHR-only diagnostic and report final-epoch owners."""
from pathlib import Path
import argparse
import csv
import json
import os
import sqlite3
import subprocess
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root', type=Path, required=True)
root = parser.parse_args().root.resolve()
runtime = root / 'runtime/util/prefetch_reproduction'
os.environ['PDIP_REPO_ROOT'] = '/data1/GB/gem5'
sys.path[:0] = [str(runtime), str(runtime / 'plots/05_smoke_setup'),
               str(runtime / 'plots/03_diagnostics')]
from common import stats_blocks
from pdip_baseline import EVENT_TRIGGER_BASELINE_PARAMS
from validate_mshr_trace import validate
from analyze_pdip_redirect_margin_buf import owned_processes


def main():
    subprocess.run([sys.executable, str(root / 'check_inputs.py')], check=True)
    assert json.loads((root / 'formal/run-status.json').read_text())['state'] == 'complete'
    assert not owned_processes(root), 'experiment processes remain'
    points = list(csv.DictReader((root / 'inputs/quick-points.csv').open()))
    assert len(points) == 11
    runs = list((root / 'formal').glob('*/pdip/simpoint-*/config.json'))
    assert len(runs) == 11, 'all 11 requested runs required'
    summaries = []
    for point in points:
        w, sid = point['workload'], point['sid']
        job = root / 'formal' / w / 'pdip' / ('simpoint-' + sid)
        log = (job / 'gem5.log').read_text()
        assert log.count('end of SimPoint interval') == 1
        assert log.count('end of warmup, starting to simulate SimPoint') == 1
        assert not any(s in log for s in ('fatal:', 'panic:', 'Traceback'))
        status = json.loads((job / 'exit-status.json').read_text())
        assert status['complete'] and status['exit_code'] == 0
        assert not status['timed_out'] and not status['cancelled']
        argv = json.loads((job / 'command.json').read_text())
        assert Path(argv[0]).resolve() == root / 'binary/gem5.fast'
        assert argv[argv.index('--warmup-insts') + 1] == '10000000'
        assert argv[argv.index('--measurement-insts') + 1] == '100000000'
        assert '--test-insts' not in argv
        b = json.loads((job / 'config.json').read_text())['board']
        for i, cache in enumerate(b['cache_hierarchy']['l1icaches']):
            children = cache['prefetcher']['prefetchers']
            assert [p['type'] for p in children] == ['FetchDirectedPrefetcher', 'PriorityDirectedPrefetcher']
            assert all(children[1][k] == v for k, v in EVENT_TRIGGER_BASELINE_PARAMS.items())
            core = b['processor']['cores'][i]['core']
            assert all(p['cpu'] == core['path'] for p in children)
            bp = core['branchPred']
            assert bp['btb']['numEntries'] == 8192 and bp['btb']['victimBtb'] is None
            assert not any(bp.get(k) for k in ('enableFecBtb', 'enableIdealFecBtb', 'enableIdealFecBim'))
            assert b['cache_hierarchy']['mmucaches'][i]['size'] == 32768
            dbpath = Path(cache['mshr_trace_db'])
            assert dbpath == job / f'mshr-trace.core{i}.sqlite'
            with sqlite3.connect(f'file:{dbpath}?mode=ro', uri=True) as db:
                assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
                assert not db.execute('PRAGMA foreign_key_check').fetchall()
                tables = {x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                assert tables == {'metadata', 'requests', 'allocations', 'events', 'boundaries', 'pdip_key_context'}
                assert db.execute("SELECT COUNT(*) FROM boundaries WHERE kind='exit'").fetchone()[0] == 1
        assert all(p.name.startswith('mshr-trace.core') for p in job.glob('*.sqlite*'))
        blocks = stats_blocks(job / 'stats.txt')
        assert len(blocks) == 2
        core = b['processor']['cores'][1]['core']['path']
        assert 10000000 <= blocks[0][core + '.thread_0.numInsts'] <= 10000012
        assert 100000000 <= blocks[-1][core + '.thread_0.numInsts'] <= 100000012
        result = validate(job / 'mshr-trace.core1.sqlite', job / 'stats.txt',
                          'board.cache_hierarchy.l1icaches1')
        result['ready'] = True
        out = root / 'analysis' / w
        out.mkdir(parents=True, exist_ok=True)
        (out / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
        subprocess.run([sys.executable, str(runtime / 'plots/03_diagnostics/analyze_mshr_provenance_roi.py'),
                        '--job', str(job), '--validation', str(out / 'validation.json'),
                        '--out', str(out / 'roi')], check=True)
        prefix = 'board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.prefetchMetricsV2.'
        summaries.append(dict(workload=w, sid=sid, status='passed', epoch=result['epoch'],
                              pdip_admission_mshr_hits=int(blocks[-1][prefix + 'duplicateMshr']),
                              pdip_admission_cache_hits=int(blocks[-1][prefix + 'duplicateCache']),
                              pdip_accepted=int(blocks[-1][prefix + 'accepted'])))
    out = root / 'analysis'
    with (out / 'per-workload.csv').open('w') as f:
        writer = csv.DictWriter(f, fieldnames=list(summaries[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(summaries)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 4))
    ax.bar([x['workload'] for x in summaries], [1] * len(summaries))
    ax.tick_params(axis='x', rotation=70)
    ax.set(ylim=(0, 1.2), yticks=[0, 1], yticklabels=['Pending', 'Passed'],
           title='MSHR-only event-trigger PDIP diagnostic acceptance')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('status.' + ext))
    (out / 'validation.json').write_text(json.dumps(dict(ready=True, completed=11, total=11,
                                                       rows=summaries), indent=2) + '\n')
    print('11/11 accepted; final-epoch MSHR owner CSV/figures generated')


if __name__ == '__main__':
    main()
