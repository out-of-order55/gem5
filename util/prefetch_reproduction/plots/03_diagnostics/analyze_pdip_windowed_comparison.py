#!/usr/bin/env python3
"""Revalidate existing window dumps without rerunning gem5. No area assumed."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import math
from pathlib import Path
import subprocess

import run_pdip_windowed_comparison as runner


def plot_scores(out):
    import csv
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    rows = list(csv.DictReader((out/'comparison.csv').open()))
    scores = [float(r['hbe_score_area_within_budget']) for r in rows]
    overall = math.exp(sum(math.log(s) for s in scores)/len(scores))
    labels = [r['workload'].replace('benchbase-', '').replace('.no_security_features', '')
              for r in rows]+['GeoMean']
    fig, ax = plt.subplots(figsize=(12, 4))
    ax.bar(labels, scores+[overall], color='#4679ac', label='HBE proxy score')
    ax.axhline(100, color='black', linestyle='--', label='Base PDIP = 100')
    ax.set_ylim(0, 115)
    ax.set_ylabel('Score (Base-relative budgets; area within budget)')
    ax.tick_params(axis='x', rotation=30)
    ax.legend()
    fig.tight_layout()
    for suffix in ('png', 'pdf'):
        fig.savefig(out/f'scores.{suffix}', dpi=160)
    return overall


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root, out = args.input.resolve(), args.output.resolve()
    if out.exists():
        raise ValueError('analysis output must be fresh')
    spec = json.loads((root/'tasks.json').read_text())
    runner.verify_inputs(spec['inputs'])
    if runner.digest(root/'binary/gem5.fast') != spec['binary_sha256']:
        raise ValueError('binary changed')
    live = []
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():
            continue
        try:
            argv = (proc/'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        if (any(x.startswith(b'--outdir='+str(root).encode()+b'/') for x in argv)
                or any(x.endswith(b'run_pdip_windowed_comparison.py') for x in argv)):
            live.append(int(proc.name))
    if live:
        raise ValueError(f'residual runner/gem5: {live}')

    def read(task):
        run = Path(task['run'])
        log = (run/'gem5.log').read_text(errors='replace')
        if any(x in log for x in ('fatal:', 'panic:', 'Traceback')):
            raise ValueError(f'simulator failure: {run}')
        # The original runner only reaches window validation after exit zero.
        # This stdlib config prints its own final completion message.
        if f"Ran SimPoint {task['sid']} with weight" not in log:
            raise ValueError(f'missing simulator exit: {run}')
        for db in run.rglob('*.db'):
            import sqlite3
            with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
                if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                    raise ValueError(f'invalid database: {db}')
        rows = runner.check_window_run(task, spec['window'], spec['warmup'])
        config = json.loads((run/'config.json').read_text())['board']
        period = config['clk_domain']['clock'][0]
        print(task['kind'], task['workload'], len(rows), 'windows PASS', flush=True)
        return task, rows, period

    # All requested points must pass before outputting metrics.
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(read, spec['tasks']))
    detail, summaries = [], []
    for task, rows, period in results:
        detail.extend(dict(kind=task['kind'], workload=task['workload'], sid=task['sid'], **r)
                      for r in rows)
        insts = sum(r['committed_insts'] for r in rows)
        cycles = sum(r['cycles'] for r in rows)
        total_bytes = sum(r['dram_bytes_read']+r['dram_bytes_written'] for r in rows)
        summaries.append(dict(kind=task['kind'], workload=task['workload'], sid=task['sid'],
            windows=len(rows), instructions=insts, cycles=cycles, ipc=insts/cycles,
            p50_cpi=runner.percentile([r['cycles_per_inst'] for r in rows], .50),
            p95_cpi=runner.percentile([r['cycles_per_inst'] for r in rows], .95),
            p99_cpi=runner.percentile([r['cycles_per_inst'] for r in rows], .99),
            dram_bytes=total_bytes, dram_bytes_per_inst=total_bytes/insts,
            dram_bytes_per_cycle=total_bytes/cycles,
            dram_GB_per_second=total_bytes/(cycles*period/1e12)/1e9))
    comparisons = []
    for workload, sid in sorted({(s['workload'], s['sid']) for s in summaries}):
        pair = {s['kind']: s for s in summaries if s['workload']==workload and s['sid']==sid}
        b, h = pair['base'], pair['hbe']
        speed = h['ipc']/b['ipc']
        tail = h['p99_cpi']/b['p99_cpi']
        bw = h['dram_bytes_per_cycle']/b['dram_bytes_per_cycle']
        comparisons.append(dict(workload=workload, sid=sid,
            base_ipc=b['ipc'], hbe_ipc=h['ipc'], ipc_ratio=speed,
            base_p99_cpi=b['p99_cpi'], hbe_p99_cpi=h['p99_cpi'], p99_ratio=tail,
            base_dram_GB_per_second=b['dram_GB_per_second'],
            hbe_dram_GB_per_second=h['dram_GB_per_second'], bandwidth_ratio=bw,
            traffic_per_inst_ratio=h['dram_bytes_per_inst']/b['dram_bytes_per_inst'],
            # Explicit scenario: Base sets all workload-relative budgets;
            # both designs fit the area budget. These are proxy scores.
            base_score_area_within_budget=100.0,
            hbe_score_area_within_budget=100*speed/(max(1.,bw)*max(1.,tail))))
    out.mkdir(parents=True)
    runner.write_csv(out/'window-counters.csv', detail)
    runner.write_csv(out/'per-arm.csv', summaries)
    runner.write_csv(out/'comparison.csv', comparisons)
    ratios = ['ipc_ratio', 'p99_ratio', 'bandwidth_ratio', 'traffic_per_inst_ratio']
    geomean = {k: math.exp(sum(math.log(r[k]) for r in comparisons)/len(comparisons))
               for k in ratios}
    runner.write(out/'validation.json', dict(passed=True, total=len(results),
        analysis_at=datetime.now().astimezone().isoformat(),
        original_status=json.loads((root/'run-status.json').read_text()),
        residual_processes=live, binary_sha256=spec['binary_sha256'],
        parser_revision=subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip(),
        parser_sha256=runner.digest(Path(runner.__file__)),
        analyzer_sha256=runner.digest(Path(__file__)),
        geomean=geomean,
        metric='S=100*(T/T0)/(max(1,A/Amax)*max(1,B/Bmax)*max(1,L99/LSLO)). '
               'Proxy scenario uses T=IPC, T0=Base IPC, Bmax=Base DRAM bandwidth, '
               'LSLO=Base window P99 CPI, and both areas within Amax. '
               'Actual area budget and request throughput/latency remain unmeasured. '
               'DRAM bandwidth is aggregate controller read+write bytes divided by ROI duration.'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    labels = [r['workload'].replace('benchbase-', '').replace('.no_security_features','')
              for r in comparisons]+['GeoMean']
    x = np.arange(len(labels))
    fig, axes = plt.subplots(3, 1, figsize=(12, 9), sharex=True)
    for ax, key, label in zip(axes, ratios[:3],
            ('IPC HBE / Base (higher is better)', 'Window P99 CPI HBE / Base (lower is better)',
             'DRAM bandwidth HBE / Base')):
        ax.bar(x, [r[key] for r in comparisons]+[geomean[key]], color='#4679ac')
        ax.axhline(1, color='black', linewidth=.8)
        ax.set_ylabel(label, fontsize=9)
        ax.set_ylim(.85, max(1.3, max(r[key] for r in comparisons)*1.05))
        ax.grid(axis='y', alpha=.2)
    axes[-1].set_xticks(x, labels, rotation=30, ha='right')
    fig.tight_layout()
    for suffix in ('png', 'pdf'):
        fig.savefig(out/f'comparison.{suffix}', dpi=160)
    plot_scores(out)
    print(json.dumps(dict(complete=len(results), geomean=geomean, output=str(out)), indent=2))


if __name__ == '__main__':
    main()
