#!/usr/bin/env python3
"""Plot sampled-event encoding coverage with an equal-workload GeoMean."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    source, out = args.input.resolve(), args.out.resolve()
    validation = json.loads((source.parent / 'validation.json').read_text())
    assert validation['passed'] and validation['completed'] == validation['total'] == 11
    rows = [r for r in csv.DictReader(source.open()) if r['workload'] != 'Pooled']
    assert len(rows) == len({r['workload'] for r in rows}) == 11
    codecs = ('slofetch8', 'old_delta60', 'new_shared60')
    labels = ('SLOFetch 8-line window (oracle base)',
              'Old: delta + mask4 + conf2', 'New: shared-base + mask4')
    colors = ('#4C78A8', '#F2A541', '#46A06B')
    result = []
    for row in rows:
        entry = {'workload': row['workload']}
        for codec in codecs:
            numerator = int(row[codec + '_events'])
            denominator = int(row['events'])
            value = 100 * numerator / denominator
            assert 0 < value <= 100
            assert math.isclose(value, float(row[codec + '_events_pct']), abs_tol=1e-10)
            entry[codec + '_coverage_pct'] = value
        result.append(entry)
    gm = {'workload': 'GeoMean'}
    for codec in codecs:
        key = codec + '_coverage_pct'
        gm[key] = math.exp(math.fsum(math.log(r[key]) for r in result) / len(result))
    result.append(gm)
    out.mkdir(parents=True, exist_ok=False)
    with (out / 'coverage-geomean.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(result[0]))
        writer.writeheader()
        writer.writerows(result)
    fig, ax = plt.subplots(figsize=(14, 5.7))
    for offset, codec, label, color in zip((-.25, 0, .25), codecs, labels, colors):
        values = [r[codec + '_coverage_pct'] for r in result]
        bars = ax.bar([i + offset for i in range(len(result))], values,
                      width=.235, label=label, color=color)
        ax.bar_label(bars, labels=[f'{v:.1f}' for v in values],
                     padding=3, fontsize=8, rotation=90)
    ax.axvspan(10.5, 11.5, color='#657180', alpha=.10)
    ax.axvline(10.5, color='#657180', linewidth=.8, linestyle='--')
    names = [r['workload'].replace('benchbase-', '').replace('.no_security_features', '')
             .replace('.dacapo-new', '').replace('.final', '') for r in result]
    ax.set_xticks(range(len(names)), names, rotation=30, ha='right')
    ax.set_ylabel('Sampled target-event encoding coverage (%)')
    ax.set_ylim(0, 105)
    ax.grid(axis='y', alpha=.2)
    ax.set_axisbelow(True)
    ax.legend(loc='upper center', bbox_to_anchor=(.5, 1.01), ncol=3,
              fontsize=9, frameon=False)
    ax.set_title('Encoding coverage by workload and GeoMean', pad=25, fontsize=14)
    fig.text(.5, .015,
             'Core1, 25% sampled buffered-trigger pairs | Static encoding capacity | '
             'GeoMean: equal weight across 11 workloads\n'
             'Old/new: 60-bit payload; SLOFetch: unrestricted-base 8-line window upper bound',
             ha='center', fontsize=9, color='#444444')
    fig.tight_layout(rect=(0, .10, 1, 1))
    for ext in ('png', 'pdf', 'svg'):
        fig.savefig(out / ('coverage-geomean.' + ext), dpi=200)
    plt.close(fig)
    (out / 'method.json').write_text(json.dumps({
        'input': str(source), 'input_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
        'source_validation_passed': True,
        'formula': '100 * exp(sum(log(covered_events_i / sampled_events_i))/11)',
        'aggregation': 'Equal-workload geometric mean of absolute coverage; excludes Pooled row',
        'geomean_pct': gm,
        'encoding_method': str(source.parent / 'method.json'),
    }, indent=2) + '\n')
    print(json.dumps(gm, indent=2))


if __name__ == '__main__':
    main()
