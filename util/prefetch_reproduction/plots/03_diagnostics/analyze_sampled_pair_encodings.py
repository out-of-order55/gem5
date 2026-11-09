#!/usr/bin/env python3
"""Compare static encoding capacity on a validated buffered sampled-pair stream."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
import csv
from datetime import datetime
import hashlib
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / 'util/prefetch_reproduction'))
sys.path.insert(0, str(REPO / 'util/prefetch_reproduction/plots/05_smoke_setup'))
from common import stats_blocks
from validate_pdip_sampled_pairs import validate

U64 = (1 << 64) - 1
CODECS = ('slofetch8', 'old_delta60', 'new_shared60')


def width(value):
    return (value if value >= 0 else ~value).bit_length() + 1


def clusters(counts):
    """Identical ascending base+mask4 partition for both HBE representations."""
    result = []
    for target in sorted(counts):
        if not result or target - result[-1][0] > 4:
            result.append((target, []))
        result[-1][1].append(target)
    return result


def fits_old(source, bases):
    return len(bases) <= 4 and len(bases) * (
        max((width(b - source) for b in bases), default=0) + 6) <= 60


def fits_new(source, bases):
    n = len(bases)
    if not n:
        return True
    if n > 4:
        return False
    for anchor in bases:
        base_width = width(anchor - source)
        if base_width > 63 or base_width + 4 * n > 60:
            continue
        offset = (60 - base_width - 4 * n) // (n - 1) if n > 1 else 0
        if all(b == anchor or width(b - anchor) <= offset for b in bases):
            return True
    return False


def best_window(counts, weighted):
    targets = sorted(counts)
    left = total = best = 0
    selected = []
    for right, target in enumerate(targets):
        total += counts[target] if weighted else 1
        while target - targets[left] >= 8:
            total -= counts[targets[left]] if weighted else 1
            left += 1
        if total > best:
            best, selected = total, targets[left:right + 1]
    return best, selected


def best_slots(source, slots, counts, codec, weighted):
    bases = [s[0] for s in slots]
    scores = [sum(counts[t] if weighted else 1 for t in s[1]) for s in slots]
    best, selected = 0, []

    def choose(indices):
        nonlocal best, selected
        score = sum(scores[i] for i in indices)
        if score > best:
            best, selected = score, indices

    if codec == 'old_delta60':
        # Enumerate the common signed width; select the highest scoring slots
        # that fit that width. This is exact for the fixed common partition.
        for w in sorted({width(b - source) for b in bases}):
            cap = min(4, 60 // (w + 6))
            eligible = [i for i, b in enumerate(bases) if width(b - source) <= w]
            choose(sorted(eligible, key=lambda i: (-scores[i], bases[i]))[:cap])
    else:
        # For fixed anchor/count, the decoder-derived signed offset width
        # gives a contiguous allowed range. Choose the best n-1 other slots.
        for a, anchor in enumerate(bases):
            bw = width(anchor - source)
            for n in range(1, min(4, len(bases)) + 1):
                if bw > 63 or bw + 4 * n > 60:
                    continue
                if n == 1:
                    choose([a])
                    continue
                ow = (60 - bw - 4 * n) // (n - 1)
                if not ow:
                    continue
                lo = bisect_left(bases, anchor - (1 << (ow - 1)))
                hi = bisect_left(bases, anchor + (1 << (ow - 1)))
                others = [i for i in range(lo, hi) if i != a]
                if len(others) < n - 1:
                    continue
                choose([a] + sorted(others, key=lambda i: (-scores[i], bases[i]))[:n - 1])
    selected_bases = [bases[i] for i in selected]
    assert (fits_old if codec == 'old_delta60' else fits_new)(source, selected_bases)
    targets = sorted(t for i in selected for t in slots[i][1])
    assert best == sum(counts[t] if weighted else 1 for t in targets)
    return best, targets, selected_bases


def check_algorithms():
    """Independent exhaustive subset check, including negative and far deltas."""
    import random
    rng = random.Random(919)
    for _ in range(80):
        source = rng.choice((1000, 1 << 57))
        counts = Counter({source + rng.choice((-1, 1)) * rng.randint(1, 100000):
                          rng.randint(1, 20) for _ in range(8)})
        slots = clusters(counts)
        for codec in CODECS[1:]:
            fits = fits_old if codec == 'old_delta60' else fits_new
            for weighted in (False, True):
                best = 0
                for n in range(1, min(4, len(slots)) + 1):
                    for subset in combinations(slots, n):
                        if fits(source, [s[0] for s in subset]):
                            best = max(best, sum(counts[t] if weighted else 1
                                                 for _, ts in subset for t in ts))
                assert best == best_slots(source, slots, counts, codec, weighted)[0]
    return True


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_csv(path, rows):
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--points', type=Path, required=True)
    p.add_argument('--core', type=int, default=1)
    a = p.parse_args()
    root, out = a.root.resolve(), a.out.resolve()
    if out.exists():
        raise ValueError('new output directory required')
    check_algorithms()
    expected = list(csv.DictReader(a.points.open()))
    assert {str(p.parent.relative_to(root)) for p in root.glob(
        '*/pdip-monitor/simpoint-*/exit-status.json')} == {
        r['workload'] + '/pdip-monitor/simpoint-' + r['sid'] for r in expected}
    reports, provenance, rows, detail, pairs = [], [], [], [], []
    ends = []
    import sqlite3
    for point in expected:
        work, sid = point['workload'], int(point['sid'])
        run = root / work / 'pdip-monitor' / f'simpoint-{sid}'
        status = json.loads((run / 'exit-status.json').read_text())
        assert status['complete'] and status['exit_code'] == 0 and not status['timed_out']
        ends.append(status['ended_at'])
        report = validate(run, True, True)
        reports.append(report)
        config = json.loads((run / 'config.json').read_text())
        hierarchy = config['board']['cache_hierarchy']
        obj = hierarchy['l1icaches'][a.core]['prefetcher']['prefetchers'][1]
        assert obj['pdip_key_mode'] == 'unified-trigger'
        assert obj['buffered_trigger_entries'] == 6 and obj['buffered_trigger_queue_margin'] == 10
        assert obj['training_probability'] == 25 and obj['ignore_returns']
        assert not obj['event_trigger_training'] and not hierarchy.get('mmucaches')
        cmd = json.loads((run / 'command.json').read_text())
        for flag, value in (('--warmup-insts', '10000000'),
                            ('--measurement-insts', '100000000'),
                            ('--l2-tlb-entries', '1536'), ('--l2-tlb-latency', '8')):
            assert cmd[cmd.index(flag) + 1] == value
        assert '--disable-ptw-cache' in cmd
        stats = stats_blocks(run / 'stats.txt')[-1]
        cpu = config['board']['processor']['cores'][a.core]['core']['path']
        assert 100000000 <= stats[cpu + '.thread_0.numInsts'] <= 100000012
        db = Path(obj['pdip_debug_db'])
        groups = defaultdict(Counter)
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as con:
            for s, t, count in con.execute('SELECT trigger_addr,target_addr,COUNT(*) '
                                           'FROM sampled_trigger_targets GROUP BY trigger_addr,target_addr'):
                s, t = (s & U64) >> 6, (t & U64) >> 6
                groups[s][t] += count
                pairs.append(dict(workload=work, core=a.core, trigger_line_va=s,
                                  target_line_va=t, sampled_events=count))
        total = Counter(triggers=len(groups), events=sum(sum(g.values()) for g in groups.values()),
                        unique=sum(len(g) for g in groups.values()))
        assert total['events'] == int(stats[obj['path'] + '.samplePairSelected'])
        for source, counts in sorted(groups.items()):
            slots = clusters(counts)
            d = dict(workload=work, core=a.core, trigger_va=hex(source << 6),
                     events=sum(counts.values()), unique=len(counts), mask_slots=len(slots))
            for metric, weighted in (('events', True), ('unique', False)):
                for codec in CODECS:
                    if codec == 'slofetch8':
                        score, selected = best_window(counts, weighted)
                        bases = []
                    else:
                        score, selected, bases = best_slots(source, slots, counts, codec, weighted)
                    key = codec + '_' + metric
                    d[key], total[key] = score, total[key] + score
                    d[key + '_bases'] = ';'.join(hex(b << 6) for b in bases)
            detail.append(d)
        row = dict(workload=work, sid=sid, core=a.core, **total)
        for codec in CODECS:
            for metric in ('events', 'unique'):
                row[f'{codec}_{metric}_pct'] = 100 * total[f'{codec}_{metric}'] / total[metric]
        rows.append(row)
        provenance.append(dict(workload=work, binary=cmd[0], db=str(db),
                               db_sha256=sha(db), config_sha256=sha(run/'config.json'),
                               stats_sha256=sha(run/'stats.txt'), status=status))
        print(work, {codec: round(row[codec+'_events_pct'], 4) for codec in CODECS}, flush=True)
    residual = []
    pids = {str(v['status']['pid']) for v in provenance}
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            cmdline = (proc/'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        running_job = cmdline and (b'gem5' in cmdline[0] or any(
            part.endswith(b'run_prefetchers.py') for part in cmdline))
        if proc.name in pids or (running_job and str(root).encode() in b' '.join(cmdline)):
            residual.append(proc.name)
    assert not residual, residual
    binary_hashes = {v['binary']: sha(Path(v['binary'])) for v in provenance}
    assert len(set(binary_hashes.values())) == 1
    manifest = Path(next(iter(binary_hashes))).parent / 'manifest.json'
    assert json.loads(manifest.read_text())['sha256'] in binary_hashes.values()
    out.mkdir(parents=True)
    summed = {key: sum(r[key] for r in rows) for key in
              ['triggers', 'events', 'unique'] + [c+'_'+m for c in CODECS for m in ('events','unique')]}
    pooled = dict(workload='Pooled', sid='', core=a.core, **summed)
    for codec in CODECS:
        for metric in ('events','unique'):
            pooled[f'{codec}_{metric}_pct'] = 100 * summed[f'{codec}_{metric}'] / summed[metric]
    write_csv(out/'coverage.csv', rows + [pooled])
    write_csv(out/'per-trigger.csv', detail)
    write_csv(out/'trigger-target-pairs.csv', pairs)
    method = dict(scope='core%d, sampled ROI VA pairs grouped by trigger; tids merged as in current single-context model' % a.core,
                  denominator='events: all selected pair occurrences; unique: distinct (trigger,target) pairs. Not all FECs.',
                  grouping='ascending target lines partitioned into base+[1..4] mask clusters, identical for old/new; no fabricated targets',
                  objective='best feasible subset of these clusters per trigger, independently for events and unique objectives; whole-ROI static hindsight, no temporal replay',
                  slofetch8='best 8-consecutive-line window per trigger with unrestricted VA base; address-shape oracle upper bound. No 20-bit offset reach rejection. Not full SLOFetch hardware or equal-budget comparison.',
                  old_delta60='max 4 slots; n*(max signed trigger delta width + mask4 + confidence2)<=60',
                  new_shared60='max 4 slots; compactSharedLayout: anchor signed delta width b, mask4 per slot, common signed offset width floor((60-b-4*n)/(n-1)); confidence0. Same 60-bit payload/10B backing row, external header unchanged.',
                  limitations='static fixed-partition encoding capacity, not globally optimal over all possible mask partitions, not online residency/prefetch coverage or speedup; old/new includes removal of confidence2',
                  integer_domain='SQLite signed addresses restored to uint64 then shifted by 6; signed mathematical VA line deltas, no canonical-address collapse')
    (out/'method.json').write_text(json.dumps(method,indent=2)+'\n')
    validation=dict(passed=True,completed=len(rows),total=len(expected),
                    completion_time=max(ends),analysis_time=datetime.now().astimezone().isoformat(),
                    failures=0,retries=0,residual_pids=residual,exhaustive_algorithm_checks=True,
                    reports=reports,provenance=provenance,binary_hashes=binary_hashes,
                    script_sha256=sha(Path(__file__)))
    (out/'validation.json').write_text(json.dumps(validation,indent=2)+'\n')
    labels=['SLOFetch 8-line window (oracle base)', 'Old delta + mask4 + conf2', 'New shared-base + mask4']
    lines=['| Workload | Sampled events | SLOFetch 8-line % | Old % | New % | New - old pp |',
           '|---|---:|---:|---:|---:|---:|']
    for r in rows+[pooled]:
        vals=[r[c+'_events_pct'] for c in CODECS]
        lines.append(f"| {r['workload']} | {r['events']} | {vals[0]:.4f} | {vals[1]:.4f} | {vals[2]:.4f} | {vals[2]-vals[1]:+.4f} |")
    (out/'comparison.md').write_text('\n'.join(lines)+'\n')
    # Plot with the installed plotting interpreter, independently of gem5's Python.
    plotting = '''import csv,sys,matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from pathlib import Path
p=Path(sys.argv[1]);rows=list(csv.DictReader((p/'coverage.csv').open()))
codecs=('slofetch8','old_delta60','new_shared60')
labels=('SLOFetch 8-line window (oracle base)','Old delta + mask4 + conf2','New shared-base + mask4')
fig,axes=plt.subplots(2,1,figsize=(14,9),sharex=True)
for ax,metric in zip(axes,('events','unique')):
 for offset,c,label in zip((-.25,0,.25),codecs,labels):
  values=[float(r[c+'_'+metric+'_pct']) for r in rows]
  bars=ax.bar([i+offset for i in range(len(rows))],values,width=.24,label=label)
  for b in bars:ax.text(b.get_x()+b.get_width()/2,b.get_height()+.5,f'{b.get_height():.1f}',ha='center',va='bottom',rotation=90,fontsize=7)
 ax.set_ylim(0,108);ax.set_ylabel(('Dynamic sampled events' if metric=='events' else 'Distinct trigger-target pairs')+' covered (%)');ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True);ax.axvspan(len(rows)-1.5,len(rows)-.5,color='gray',alpha=.08)
axes[0].legend(fontsize=8,ncol=3,loc='upper left')
axes[1].set_xticks(range(len(rows)),[r['workload'].replace('benchbase-','').replace('.no_security_features','').replace('.dacapo-new','').replace('.final','') for r in rows],rotation=35,ha='right')
fig.suptitle('Encoding capacity on the same 25%-sampled buffered-trigger stream (core1)\\nStatic hindsight per trigger; old/new 60-bit payload; SLOFetch window uses unrestricted base',fontsize=11)
fig.tight_layout()
for ext in ('png','pdf'):fig.savefig(p/('coverage.'+ext),dpi=180)
'''
    subprocess.run(['/usr/bin/python3','-c',plotting,str(out)],check=True)
    print(json.dumps(pooled,indent=2))


if __name__ == '__main__':
    main()
