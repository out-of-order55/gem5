#!/usr/bin/env python3
"""Create four five-scheme figures and their exact numerical tables."""
import argparse
import json
import math
from pathlib import Path
import zipfile

from plot_pdip_virtualization_five_arm_metrics import (
    ARMS, COLORS, LABELS, METRICS, SHORT_LABELS, digest, percentage, read, write,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--aggregate', choices=['pooled', 'geomean'], default='pooled',
                        help='Geomean places the 11 workloads and GeoMean on one shared x axis')
    parser.add_argument('--ipc-display', choices=['ratio', 'gain'], default='ratio',
                        help='Gain plots 100*(IPC/FDIP-1) and omits the FDIP bars')
    args = parser.parse_args()
    if args.ipc_display == 'gain' and args.aggregate != 'geomean':
        parser.error('--ipc-display gain requires --aggregate geomean')
    source = args.input.resolve()
    if args.out.exists():
        raise ValueError('Choose a new --out directory to preserve existing output')
    accepted = json.loads((source / 'validation.json').read_text())
    assert accepted['accepted_runs'] == accepted['expected_runs'] == 55
    performance, quality = read(source / 'performance-wide.csv'), read(source / 'quality.csv')
    points = [(r['workload'], r['sid']) for r in performance if r['workload'] != 'GeoMean']
    assert len(points) == len(set(points)) == 11
    lookup = {(r['workload'], r['sid'], r['arm']): r for r in quality if r['owner'] == 'all'}
    assert len(lookup) == 60
    tables = {}
    event_pooled = []
    for metric, (_, field, _, _) in METRICS.items():
        table = []
        for workload, sid in points + [('EventWeighted', '')]:
            values = {arm: percentage([lookup[workload, sid, arm]], metric) for arm in ARMS}
            for arm, value in values.items():
                assert math.isclose(value, float(lookup[workload, sid, arm][field]), abs_tol=1e-10)
            table.append(dict(workload=workload, sid=sid, **values))
        for arm in ARMS:
            pooled = percentage([lookup[w, sid, arm] for w, sid in points], metric)
            assert math.isclose(pooled, table[-1][arm], abs_tol=1e-10)
        event_pooled.append(dict(metric=metric, **{arm: table[-1][arm] for arm in ARMS}))
        if args.aggregate == 'geomean':
            values = {}
            for arm in ARMS:
                samples = [row[arm] for row in table[:-1]]
                assert all(value > 0 for value in samples)
                values[arm] = math.exp(sum(math.log(value) for value in samples) / 11)
            table[-1] = dict(workload='GeoMean', sid='', **values)
        tables[metric] = table
    ipc = [dict(workload=r['workload'], sid=r['sid'], **{a: float(r[a + '_ipc']) for a in ARMS}) for r in performance[:-1]]
    normalized = [dict(workload=r['workload'], sid=r['sid'], **{a: float(r[a + '_vs_fdip']) for a in ARMS}) for r in performance]
    for arm in ARMS:
        assert math.isclose(normalized[-1][arm], math.exp(sum(math.log(r[arm]) for r in normalized[:-1]) / 11), abs_tol=1e-12)
    gains = [dict(workload=r['workload'], sid=r['sid'], **{arm: 100 * (r[arm] - 1) for arm in ARMS[1:]})
             for r in normalized]
    summary = [dict(scheme=LABELS[i], arm=arm, ipc_ratio_vs_fdip=normalized[-1][arm],
                    ipc_gain_pct=100 * (normalized[-1][arm] - 1),
                    accuracy_pct=tables['accuracy'][-1][arm],
                    timeliness_pct=tables['timeliness'][-1][arm],
                    timely_coverage_pct=tables['coverage'][-1][arm]) for i, arm in enumerate(ARMS)]
    exact = []
    for row in performance[:-1]:
        for arm in ARMS:
            counts = lookup[row['workload'], row['sid'], arm]
            exact.append(dict(workload=row['workload'], sid=row['sid'], scheme=LABELS[ARMS.index(arm)], arm=arm,
                              ipc=float(row[arm + '_ipc']), ipc_ratio_vs_fdip=float(row[arm + '_vs_fdip']),
                              ipc_gain_pct=100 * (float(row[arm + '_vs_fdip']) - 1),
                              **{name + '_pct': percentage([counts], name) for name in METRICS},
                              **{name: int(counts[name]) for name in ['accepted', 'timelyUseful', 'lateUseful', 'timelyEpisodes', 'demandEpisodes']}))
    args.out.mkdir(parents=True)
    for name, rows in [('ipc', ipc), ('ipc-normalized', normalized), ('ipc-gain', gains), ('summary', summary), ('exact-values', exact),
                       ('event-pooled', event_pooled), *tables.items()]:
        write(args.out / (name + '.csv'), rows)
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
    for metric in ['ipc', *METRICS]:
        is_ipc = metric == 'ipc'
        gain_display = is_ipc and args.ipc_display == 'gain'
        title = ('IPC增幅' if gain_display else 'IPC') if is_ipc else METRICS[metric][0]
        integrated = args.aggregate == 'geomean'
        table = (normalized if is_ipc else tables[metric]) if integrated else (ipc if is_ipc else tables[metric][:-1])
        if gain_display:
            table = gains
        aggregate = normalized[-1] if is_ipc else tables[metric][-1]
        if integrated:
            fig, ax = plt.subplots(figsize=(20, 7))
        else:
            fig, (ax, pooled) = plt.subplots(1, 2, figsize=(20, 7), gridspec_kw={'width_ratios': [3.7, 1.5]})
        plot_arms = ARMS[1:] if gain_display else ARMS
        width = .8 / len(plot_arms)
        for j, arm in enumerate(plot_arms):
            i = ARMS.index(arm)
            bars = ax.bar([k + (j - (len(plot_arms) - 1) / 2) * width for k in range(len(table))], [r[arm] for r in table],
                          width, color=COLORS[i], label=LABELS[i])
            ax.bar_label(bars, fmt='%+.2f%%' if gain_display else '%.4f' if is_ipc else '%.2f', padding=2, rotation=90, fontsize=7)
        ax.set_xticks(range(len(table)), labels + (['GeoMean'] if integrated else []), rotation=30, ha='right')
        ax.set_ylabel('相对FDIP的IPC增幅（%）' if gain_display else (('IPC / 同workload FDIP IPC' if integrated else 'IPC（指令/周期）') if is_ipc else title + '（%）'))
        ax.set_title('11个workload＋GeoMean：具体数值标于柱顶' if integrated else '11个固定workload / SimPoint：具体数值标于柱顶')
        if integrated:
            ax.axvspan(10.5, 11.5, color='#edf0f5', zorder=-1)
            ax.axvline(10.5, color='#aab1bc', linewidth=.8, linestyle='--')
            ax.set_xlim(-.6, 11.6)
        else:
            bars = pooled.bar(range(5), [aggregate[a] for a in ARMS], color=COLORS, width=.65)
            pooled.set_xticks(range(5), SHORT_LABELS, fontsize=9)
            pooled.bar_label(bars, fmt='%.4f', padding=4, fontsize=9)
            pooled.set_title('IPC/FDIP：11点GeoMean' if is_ipc else '全部11点事件汇总（%）')
        for panel in ([ax] if integrated else [ax, pooled]):
            panel.grid(axis='y', alpha=.18); panel.set_axisbelow(True)
            panel.spines[['top', 'right']].set_visible(False)
        if is_ipc:
            if gain_display:
                values = [r[a] for r in table for a in plot_arms]
                ax.set_ylim(min(0, min(values)) - 2, max(0, max(values)) * 1.22 + 1)
                ax.axhline(0, color='#555555', linewidth=.8)
                from matplotlib.ticker import PercentFormatter
                ax.yaxis.set_major_formatter(PercentFormatter(xmax=100))
            else:
                ax.set_ylim(0, max(r[a] for r in table for a in ARMS) * 1.25)
            if integrated and not gain_display:
                ax.axhline(1, color='#555555', linewidth=.7)
            elif not integrated:
                pooled.set_ylim(0, max(aggregate[a] for a in ARMS) * 1.2)
                pooled.axhline(1, color='#555555', linewidth=.7)
        else:
            ax.set_ylim(0, 115)
            if not integrated:
                pooled.set_ylim(0, 110)
        fig.suptitle(title + (' — 相对FDIP的四组方案' if gain_display else ' — 五组方案对比') + ('' if is_ipc else '（整体FDIP＋PDIP）'), fontsize=17, y=.97)
        fig.legend(*ax.get_legend_handles_labels(), loc='upper center', bbox_to_anchor=(.5, .92), ncol=len(plot_arms), frameon=False)
        note = ('GeoMean为11个workload等权几何平均；IPC使用相对FDIP比值，后三项使用各点百分比。事件汇总另存CSV。'
                if integrated else '比率汇总先累加事件再计算。')
        if gain_display:
            note = '增幅=(IPC/FDIP−1)×100%；GeoMean增幅=(11点IPC比值的几何平均−1)×100%。FDIP为0%，不单独绘柱。'
        fig.text(.5, .045, '10M预热＋100M测量；' + note + '\n直接和层级组均已编码；不同binary/PTW/训练配置为现有方案比较。', ha='center', fontsize=10)
        fig.subplots_adjust(left=.05, right=.985, top=.78, bottom=.22, wspace=.2)
        for ext in ['png', 'pdf', 'svg']:
            path = args.out / (metric + '.' + ext)
            fig.savefig(path, dpi=180); outputs.append(path.name)
        plt.close(fig)
    (args.out / 'validation.json').write_text(json.dumps(dict(
        accepted_runs=55, workloads=11, figures=4, exact_rows=len(exact), new_simulations=0,
        owner='all: FDIP + PDIP combined', source=str(source),
        source_hashes={n: digest(source / n) for n in ['validation.json', 'quality.csv', 'performance-wide.csv', 'evidence.json']},
        script_sha256=digest(Path(__file__)), helper_sha256=digest(Path(__file__).with_name('plot_pdip_virtualization_five_arm_metrics.py')),
        checks='55 point IPCs and ratios reused from accepted source; all percentage formulas and event-pooled values recomputed and checked; IPC geometric mean checked',
        outputs=outputs, aggregate=args.aggregate, ipc_display=args.ipc_display,
        ipc_gain_definition='100*(IPC/FDIP-1); GeoMean:100*(geomean(IPC/FDIP)-1), never geomean of signed gains',
        definitions={name: dict(numerator=v[2], denominator=v[3]) for name, v in METRICS.items()},
        note=('Shared axis: 11workloads plus equal-weight GeoMean; IPC normalized to same-workload FDIP; rates geometric mean of percentages; event-pooled ratios retained separately.'
              if args.aggregate == 'geomean' else 'IPC plot left: absolute IPC; right: IPC/FDIP geometric mean. Percentages are pooled event ratios.'),
        coverage_note='Timely episode coverage includes carry-in timely supply; each workload is one fixed SimPoint, not a whole-application estimate.'
    ), ensure_ascii=False, indent=2) + '\n')
    with zipfile.ZipFile(args.out / 'four-figures-and-values.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(args.out.iterdir()):
            if path.suffix != '.zip':
                archive.write(path, path.name)
    print(json.dumps(dict(figures=4, exact_rows=len(exact), out=str(args.out)), ensure_ascii=False))


if __name__ == '__main__':
    main()
