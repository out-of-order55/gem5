"""Static accepted-address coverage, not a prefetch performance simulation."""
import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path


def width(value):
    return (value if value >= 0 else ~value).bit_length() + 1


def window_score(counts, length, weighted):
    addresses = sorted(counts)
    left = total = best = 0
    for right, address in enumerate(addresses):
        total += counts[address] if weighted else 1
        while address - addresses[left] >= length:
            total -= counts[addresses[left]] if weighted else 1
            left += 1
        best = max(best, total)
    return best


def clusters(counts):
    """Canonical static five-line masks; preserves all observed addresses."""
    result = []
    for address in sorted(counts):
        if not result or address - result[-1][0] > 4:
            result.append([address, set()])
        result[-1][1].add(address)
    return sorted(result, key=lambda item: (-sum(counts[t] for t in item[1]), item[0]))


def anchor_cost(source, selected):
    bases = [base for base, _ in selected]
    return min(width(base-source) + (len(bases)-1)*max(
        [width(t-base) for t in bases if t != base] or [0]) for base in bases) + 6*len(bases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_root', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root, out = args.run_root.resolve(), args.output.resolve()
    source = root/'analysis-trigger-target/trigger-target-pairs.csv'
    groups = defaultdict(Counter)
    for row in csv.DictReader(source.open()):
        groups[(row['workload'], row['tier'], int(row['trigger_line_va']))][int(row['target_line_va'])] += int(row['accepted_events'])
    totals = defaultdict(Counter)
    detail = []
    for (workload, tier, trigger), counts in sorted(groups.items()):
        values = dict(triggers=1, unique=len(counts), events=sum(counts.values()))
        for length in [8, 20]:
            for weighted, suffix in [(False, 'unique'), (True, 'events')]:
                values[f'window{length}_{suffix}'] = window_score(counts, length, weighted)
        slots = clusters(counts)
        values['mask_slots'] = len(slots)
        represented = set()
        for k in range(1, min(4, len(slots))+1):
            subset = slots[:k]
            bits = k*(max(width(base-trigger) for base, _ in subset)+6)
            if bits <= 60:
                represented = set().union(*(s[1] for s in subset))
        values['hbe60_unique'] = len(represented)
        values['hbe60_events'] = sum(counts[t] for t in represented)
        # Two 6-bit width fields, 3-bit count; chosen anchor stored first.
        # 15 bits is a proposed concrete header, not the current hardware layout.
        for budget, header in [(36, 15), (60, 15), (60, 0)]:
            represented = set()
            for k in range(1, min(4, len(slots))+1):
                selected = slots[:k]
                if anchor_cost(trigger, selected)+header <= budget:
                    represented = set().union(*(s[1] for s in selected))
            prefix = f'anchor{budget}_header{header}'
            values[prefix+'_unique'] = len(represented)
            values[prefix+'_events'] = sum(counts[t] for t in represented)
        for name, value in values.items():
            totals[(workload, tier)][name] += value
        detail.append(dict(workload=workload,tier=tier,trigger_line=trigger,**values))
    out.mkdir(parents=True, exist_ok=False)
    summary = []
    for (workload, tier), values in sorted(totals.items()):
        row = dict(workload=workload, tier=tier, **values)
        for name in list(values):
            if name.startswith(('window', 'anchor', 'hbe')):
                row[name+'_coverage'] = values[name]/values['events' if name.endswith('_events') else 'unique']
        summary.append(row)
    for name, rows in [('summary.csv',summary),('per-trigger.csv',detail)]:
        with (out/name).open('w') as stream:
            writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    (out/'method.json').write_text(json.dumps(dict(
        input=str(source),sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        scope='All recorded accepted training, cumulative per trigger. No temporal prediction or residency simulation.',
        window='Offline oracle best window separately for unique-address and event-weighted objectives; unrestricted full VA base, no 20-bit reachability rejection. Window20 is a hypothetical 60-bit extension, not original SLOFetch.',
        masks='Static ascending five-line grouping, not online rebase/replacement replay; exact observed coverage, no invented mask bits.',
        anchor='Top-frequency cluster prefixes, at most four slots, offline best anchor; signed trigger-anchor plus common signed offsets. Each slot mask4+confidence2.',
        hbe='Same static clusters and frequency prefixes; common signed trigger-relative width; up to four slots; 60-bit target payload including mask4+confidence2 per slot. Existing row headers outside this payload. Not observed live HBE coverage.',
        header='Concrete proposal: width6+width6+count3=15 bits. Anchor ordered first. No mode bit. Also report zero-header optimistic bound.',
        limits='Accepted events are policy-selected, not all future demands; frequency is not usefulness. No performance/accuracy claim.'),indent=2))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    selected = [r for r in summary if r['tier']=='combined']
    absolute_rows = []
    fig, axes = plt.subplots(2,1,figsize=(15,9))
    for ax, metric in zip(axes,['unique','events']):
        for offset,key,label in [(-.30,'window8','SLOFetch: 8-line oracle (36b)'),(-.10,'window20','20-line oracle (60b)'),(.10,'hbe60','HBE delta+mask model (60b payload)'),(.30,'anchor60_header0','Shared-base+mask (60b payload)')]:
            values = [r[f'{key}_{metric}_coverage'] for r in selected]
            gm = math.exp(sum(math.log(v) for v in values)/len(values))
            for row, value in zip(selected, values):
                absolute_rows.append(dict(workload=row['workload'],metric=metric,encoding=key,coverage_percent=100*value))
            absolute_rows.append(dict(workload='GeoMean',metric=metric,encoding=key,coverage_percent=100*gm))
            print(f'Absolute GeoMean {metric} {key}: {100*gm:.6f}%')
            bars = ax.bar([i+offset for i in range(len(selected)+1)],[100*v for v in values+[gm]],width=.19,label=label)
            for bar in bars:
                ax.text(bar.get_x()+bar.get_width()/2,bar.get_height()+.7,f'{bar.get_height():.1f}',ha='center',va='bottom',rotation=90,fontsize=7)
        ax.set_xticks(range(len(selected)+1),[r['workload'].replace('benchbase-','').split('.')[0] for r in selected]+['GeoMean'],rotation=35,ha='right')
        ax.set_ylabel(metric+' coverage (%)');ax.set_ylim(0,105);ax.legend(fontsize=8,ncol=2);ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
    fig.suptitle('Absolute accepted-training coverage (%) with equal-workload GeoMean\nHBE and shared-base: equal 60-bit target payload, row headers excluded for BOTH\nStatic combined HBE + extra relations; not runtime prefetch accuracy',fontsize=11)
    fig.tight_layout()
    fig.savefig(out/'coverage.png',dpi=180);fig.savefig(out/'coverage.pdf')
    fig.savefig(out/'coverage.svg')
    with (out/'absolute-coverage-geomean.csv').open('w') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(absolute_rows[0]));writer.writeheader();writer.writerows(absolute_rows)
    normalized = []
    fig2, axes2 = plt.subplots(2, 1, figsize=(16, 9))
    series = [(-.30,'window8','SLOFetch 8-line'),(-.10,'window20','20-line window'),
              (.10,'hbe60','HBE delta+mask'),(.30,'anchor60_header0','Shared-base+mask')]
    for ax, metric in zip(axes2, ['unique', 'events']):
        for offset, key, label in series:
            ratios = [r[f'{key}_{metric}_coverage']/r[f'hbe60_{metric}_coverage'] for r in selected]
            assert all(value > 0 for value in ratios)
            gm = math.exp(sum(math.log(value) for value in ratios)/len(ratios))
            for row, ratio in zip(selected, ratios):
                normalized.append(dict(workload=row['workload'], metric=metric, encoding=key, ratio_to_hbe=ratio))
            normalized.append(dict(workload='GeoMean', metric=metric, encoding=key, ratio_to_hbe=gm))
            bars = ax.bar([i+offset for i in range(len(selected)+1)],ratios+[gm],width=.19,label=label)
            for bar in bars:
                ax.text(bar.get_x()+bar.get_width()/2,bar.get_height()+.01,f'{bar.get_height():.3f}',ha='center',va='bottom',rotation=90,fontsize=7)
            print(f'GeoMean {metric} {key}: {gm:.6f}')
        ax.set_xticks(range(len(selected)+1),[r['workload'].replace('benchbase-','').split('.')[0] for r in selected]+['GeoMean'],rotation=35,ha='right')
        ax.set_ylim(0,1.30);ax.axhline(1,color='gray',linestyle='--',linewidth=.8)
        ax.set_ylabel(metric+' coverage / HBE coverage');ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
        ax.legend(fontsize=8,ncol=4)
    fig2.suptitle('Coverage normalized to HBE (HBE = 1), with equal-workload GeoMean\nHBE/shared-base: equal 60-bit target payload, both row headers excluded; static models',fontsize=11)
    fig2.tight_layout()
    for extension in ['png','pdf','svg']:
        fig2.savefig(out/('coverage-normalized-geomean.'+extension),dpi=180)
    with (out/'normalized-geomean.csv').open('w') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(normalized[0]));writer.writeheader();writer.writerows(normalized)
    for r in selected:
        print(r['workload'], ' '.join(f"{key}:{100*r[key+'_unique_coverage']:.1f}/{100*r[key+'_events_coverage']:.1f}" for key in ['window8','window20','anchor36_header15','anchor60_header15','anchor60_header0']))
    print(out)


if __name__ == '__main__':
    main()
