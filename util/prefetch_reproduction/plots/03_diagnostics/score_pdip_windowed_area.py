#!/usr/bin/env python3
"""Score existing window results with an explicit storage-area proxy."""
import argparse
import csv
import json
import math
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--hbe-extra-control-bytes', type=float,
                        help='Optional independently budgeted overhead beyond 256 packed rows; '
                             'includes local identity tags, extra64 and virtualization control.')
    args = parser.parse_args()
    if args.hbe_extra_control_bytes is not None and args.hbe_extra_control_bytes < 0:
        parser.error('overhead must be nonnegative')
    if args.output.exists():
        raise ValueError('output must be fresh')
    source = args.input/'comparison.csv'
    validation = json.loads((args.input/'validation.json').read_text())
    if not validation.get('passed') or validation['total'] != 22:
        raise ValueError('requires accepted 22-run input')
    rows = list(csv.DictReader(source.open()))
    base_bytes, hbe_record_bytes = 4096*88/8, 256*80/8
    multiplier = base_bytes/hbe_record_bytes
    scores = []
    for row in rows:
        raw = 100*float(row['ipc_ratio'])/(
            max(1., float(row['bandwidth_ratio']))*max(1., float(row['p99_ratio'])))
        score = dict(workload=row['workload'], sid=row['sid'], base_score=100.,
            hbe_before_area=raw, base_main_table_bytes=base_bytes,
            hbe_packed_records_bytes=hbe_record_bytes,
            main_table_area_multiplier=multiplier,
            hbe_score_main_table_proxy=raw*multiplier,
            # Full score = this numerator / (2560 + overhead_bytes).
            full_area_score_numerator_bytes=raw*base_bytes)
        if args.hbe_extra_control_bytes is not None:
            score['assumed_hbe_overhead_bytes'] = args.hbe_extra_control_bytes
            score['hbe_score_with_budgeted_overhead'] = raw*base_bytes/(
                hbe_record_bytes+args.hbe_extra_control_bytes)
        scores.append(score)
    args.output.mkdir(parents=True)
    with (args.output/'scores.csv').open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(scores[0]))
        writer.writeheader()
        writer.writerows(scores)
    overall = math.exp(sum(math.log(s['hbe_score_main_table_proxy']) for s in scores)/len(scores))
    model = dict(input=str(args.input.resolve()),
        formula='100 * IPC_ratio * (Base_area/HBE_area) / '
                '(max(1, DRAM_bandwidth_ratio) * max(1, window_P99_CPI_ratio))',
        base_main_table_bytes=base_bytes, hbe_packed_records_bytes=hbe_record_bytes,
        multiplier=multiplier, score_geomean_main_table_proxy=overall,
        hbe_extra_control_bytes=args.hbe_extra_control_bytes,
        limitations='Main-table packed storage proxy, not total area or synthesized mm2. '
                    'HBE local source/context identity, extra64, queues, backing tags and '
                    'virtualization controls are not included in the main-table proxy. '
                    '40KiB backing consumes existing L2; resource opportunity cost remains separate. '
                    'IPC and window P99 are proxies for service throughput and request P99.')
    (args.output/'area-model.json').write_text(json.dumps(model, indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [r['workload'].replace('benchbase-', '').replace('.no_security_features', '')
              for r in scores]+['GeoMean']
    fig, ax = plt.subplots(figsize=(12, 4.5))
    ax.bar(labels, [r['hbe_score_main_table_proxy'] for r in scores]+[overall],
           color='#4679ac', label='HBE: packed main-table storage proxy only')
    ax.axhline(100, color='black', linestyle='--', label='Base PDIP = 100')
    ax.set_ylabel('Score (not full hardware area)')
    ax.tick_params(axis='x', rotation=30)
    ax.legend()
    fig.tight_layout()
    for suffix in ('png', 'pdf'):
        fig.savefig(args.output/f'scores-main-table-proxy.{suffix}', dpi=160)
    print(json.dumps(model, indent=2))


if __name__ == '__main__':
    main()
