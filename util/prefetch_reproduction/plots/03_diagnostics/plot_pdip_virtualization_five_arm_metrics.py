#!/usr/bin/env python3
"""Export absolute IPC and separate accuracy/timeliness/coverage figures.

Consumes an accepted five-arm analysis, never starts gem5 or changes inputs.
Percentages are recomputed from integer counts; pooled ratios are not means
of per-point percentages. CSV retains full precision, plots label four decimals.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

ARMS = ['fdip', 'base_pdip', 'direct', 'hier_compressed', 'hier_buffered']
LABELS = ['FDIP', 'Base PDIP', '直接虚拟化', '层级虚拟化', '层级＋buf＋encode']
SHORT_LABELS = ['FDIP', 'Base\nPDIP', '直接\n虚拟化', '层级\n虚拟化', '层级＋\nbuf＋encode']
COLORS = ['#2878b5', '#f28e2b', '#349b49', '#df4945', '#9564b7']
METRICS = {
    'accuracy': ('准确率', 'accuracy_pct', ['timelyUseful', 'lateUseful'], ['accepted']),
    'timeliness': ('及时率', 'timely_pct', ['timelyUseful'], ['timelyUseful', 'lateUseful']),
    'coverage': ('及时覆盖率', 'coverage_pct', ['timelyEpisodes'], ['demandEpisodes']),
}


def read(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def write(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def percentage(rows, metric):
    _, _, numerator, denominator = METRICS[metric]
    n = sum(int(r[k]) for r in rows for k in numerator)
    d = sum(int(r[k]) for r in rows for k in denominator)
    assert d > 0
    return 100 * n / d


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    source = args.input.resolve()
    if args.out.exists():
        raise ValueError('Choose a new --out directory; existing results are preserved')
    validation = json.loads((source / 'validation.json').read_text())
    assert validation['accepted_runs'] == validation['expected_runs'] == 55
    quality = read(source / 'quality.csv')
    performance = read(source / 'performance-wide.csv')
    summary = read(source / 'summary.csv')
    assert [r['arm'] for r in summary] == ARMS
    points = [(r['workload'], r['sid']) for r in performance if r['workload'] != 'GeoMean']
    assert len(points) == len(set(points)) == 11
    lookup = {(r['workload'], r['sid'], r['arm'], r['owner']): r for r in quality}
    assert len(lookup) == len(quality) == 168
    for r in quality:
        for metric, (_, field, _, _) in METRICS.items():
            assert math.isclose(percentage([r], metric), float(r[field]), abs_tol=1e-10)
    for arm in ARMS:
        for owner in ['all', 'pdip']:
            if arm == 'fdip' and owner == 'pdip':
                continue
            rows = [lookup[w, sid, arm, owner] for w, sid in points]
            total = lookup['EventWeighted', '', arm, owner]
            for _, _, numerator, denominator in METRICS.values():
                for k in set(numerator + denominator):
                    assert sum(int(r[k]) for r in rows) == int(total[k])
    args.out.mkdir(parents=True)
    absolute = [dict(workload=r['workload'], sid=r['sid'], **{arm: r[arm + '_ipc'] for arm in ARMS})
                for r in performance if r['workload'] != 'GeoMean']
    write(args.out / 'ipc-absolute.csv', absolute)
    write(args.out / 'summary-exact.csv', summary)
    exact = []
    for r in performance[:-1]:
        for arm in ARMS:
            row = dict(workload=r['workload'], sid=r['sid'], arm=arm, ipc=r[arm + '_ipc'],
                       ipc_vs_fdip=r[arm + '_vs_fdip'])
            for owner in ['all', 'pdip']:
                counts = lookup.get((r['workload'], r['sid'], arm, owner))
                for key in ['accepted', 'timelyUseful', 'lateUseful', 'timelyEpisodes', 'demandEpisodes']:
                    row[owner + '_' + key] = int(counts[key]) if counts else ''
                for metric in METRICS:
                    row[owner + '_' + metric + '_pct'] = percentage([counts], metric) if counts else ''
            exact.append(row)
    write(args.out / 'exact-values.csv', exact)

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties
    font = Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')
    if font.exists():
        plt.rcParams['font.family'] = FontProperties(fname=str(font)).get_name()
    plt.rcParams['axes.unicode_minus'] = False
    labels = [w.replace('benchbase-', '').split('.')[0] for w, _ in points]
    outputs = []
    for owner in ['all', 'pdip']:
        indices = list(range(5)) if owner == 'all' else list(range(1, 5))
        owner_label = '整体预取（FDIP＋PDIP合计）' if owner == 'all' else '仅PDIP自身来源'
        for metric, (title, field, numerator, denominator) in METRICS.items():
            wide = []
            for w, sid in points + [('EventWeighted', '')]:
                wide.append(dict(workload=w, sid=sid, **{
                    ARMS[i]: percentage([lookup[w, sid, ARMS[i], owner]], metric) for i in indices}))
            name = metric + '-' + owner
            write(args.out / (name + '.csv'), wide)
            fig, (ax, pooled) = plt.subplots(1, 2, figsize=(19, 6),
                                            gridspec_kw={'width_ratios': [3.5, 1.5]})
            width = .82 / len(indices)
            for j, i in enumerate(indices):
                ax.bar([k + (j - (len(indices) - 1) / 2) * width for k in range(11)],
                       [r[ARMS[i]] for r in wide[:-1]], width, color=COLORS[i], label=LABELS[i])
            ax.set_xticks(range(11), labels, rotation=35, ha='right')
            ax.set_ylabel(title + '（%）'); ax.set_title('11个固定workload / SimPoint')
            ax.set_ylim(0, 105); ax.grid(axis='y', alpha=.18); ax.set_axisbelow(True)
            bars = pooled.bar(range(len(indices)), [wide[-1][ARMS[i]] for i in indices],
                              color=[COLORS[i] for i in indices], width=.65)
            pooled.set_xticks(range(len(indices)), [SHORT_LABELS[i] for i in indices], fontsize=9)
            pooled.set_ylim(0, 105); pooled.set_title('全部11点事件汇总')
            pooled.grid(axis='y', alpha=.18); pooled.set_axisbelow(True)
            for bar in bars:
                pooled.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1.5,
                            f'{bar.get_height():.4f}', ha='center', va='bottom', fontsize=8)
            fig.suptitle(title + '对比 — ' + owner_label, fontsize=16, y=.98)
            fig.legend(*ax.get_legend_handles_labels(), loc='upper center',
                       bbox_to_anchor=(.5, .925), ncol=len(indices), frameon=False, fontsize=10)
            fig.text(.5, .018,
                     '10M预热＋100M测量；汇总先累加事件再求比；不同binary / PTW / 训练配置，仅作现有方案比较。',
                     ha='center', fontsize=10)
            fig.subplots_adjust(left=.055, right=.985, top=.81, bottom=.22, wspace=.15)
            for extension in ['png', 'pdf', 'svg']:
                path = args.out / (name + '.' + extension)
                fig.savefig(path, dpi=180); outputs.append(path.name)
            plt.close(fig)
    definitions = dict(
        accepted_runs=55, points=11, new_simulations=0,
        source=str(source), source_hashes={n: digest(source / n) for n in
            ['validation.json', 'quality.csv', 'performance-wide.csv', 'summary.csv', 'evidence.json']},
        script_sha256=digest(Path(__file__)), outputs=outputs,
        definitions={name: dict(label=desc[0], numerator=desc[2], denominator=desc[3])
                     for name, desc in METRICS.items()},
        note='Coverage is timely episodes/shared demand episodes; includes carry-in timely supply. '
             'EventWeighted is a ratio of pooled counts, not arithmetic or geometric mean, '
             'and not a full-program SimPoint-weighted estimate. FDIP-only has no PDIP-owner metric.')
    (args.out / 'validation.json').write_text(json.dumps(definitions, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(dict(accepted_runs=55, exact_rows=len(exact), figures=6,
                          formats=['PNG', 'PDF', 'SVG'], out=str(args.out)), ensure_ascii=False))


if __name__ == '__main__':
    main()
