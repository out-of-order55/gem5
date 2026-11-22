#!/usr/bin/env python3
"""Replay an ATD switch margin on recorded scores; never infer online IPC."""
import argparse
from collections import Counter
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import sys

from analyze_h2dv_atd import label
from h2dv_ducb_metrics import digest
from h2dv_trace import connect, read_summary, read_windows

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'05_smoke_setup'))
from validate_h2dv_atd import validate


def choose(scores, current, allowed, evidence, margin):
    best = current
    if evidence:
        for arm in allowed:
            if scores[arm] > scores[best]:
                best = arm
    return best if scores[best] - scores[current] > margin else current


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment', type=Path, required=True)
    p.add_argument('--margin', type=int, default=10,
                   help='Switch only when the best score minus incumbent score exceeds this value')
    p.add_argument('--weights', type=int, nargs='+', default=[1, 2])
    p.add_argument('--base-registry', type=Path, required=True)
    p.add_argument('--fixed-registry', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    if a.margin < 0 or not a.weights or len(set(a.weights)) != len(a.weights):
        p.error('margin must be nonnegative and weights must be unique')
    root = a.experiment.resolve()
    read = lambda path: json.loads(path.read_text())
    manifest = read(root/'manifest.json')
    status = read(root/'status.json')
    assert status['completed'] == status['total'] and status['failed'] == 0
    assert set(a.weights) <= set(manifest['atd_weights'])
    base_reg = read(a.base_registry)
    fixed_reg = read(a.fixed_registry)
    assert base_reg['status'] == fixed_reg['status'] == 'validated'
    base = {r['workload']: r['ipc'] for r in base_reg['runs']}
    with Path(fixed_reg['csv']).open() as stream:
        fixed = {(r['workload'], r['configuration']): r for r in csv.DictReader(stream)}
    names = manifest['workloads']
    allowed = sorted(manifest['allowed_arm_ids'])
    original_margin = manifest.get('atd_switch_margin', 0)
    checked_fixed = set()
    results, decisions = [], []
    pct = lambda value, ref: 100 * (value / ref - 1)
    for command in read(root/'commands.json'):
        weight = command['atd_weight']
        if weight not in a.weights:
            continue
        name, run = command['workload'], Path(command['run'])
        checked = validate(run, manifest['warmup_insts'], manifest['measurement_insts'])
        assert checked == read(run/'atd-validation.json') and checked['passed']
        assert checked['allowed_arms'] == allowed and checked['weight'] == weight
        windows, summary = read_windows(run), read_summary(run)
        with connect(run) as conn:
            assert conn.execute('pragma integrity_check').fetchone()[0] == 'ok'
            rows = [dict(r) for r in conn.execute('select * from atd_scores order by window,arm')]
        assert len(rows) == 15 * len(windows)
        original = replayed = manifest['initial_arm']
        original_switches = replay_switches = unchanged_original_skips = reversed_decisions = 0
        departures, replay_dwells = [], Counter()
        for window in windows:
            k = window['window']
            bank = rows[(k-1)*15:k*15]
            assert [r['arm'] for r in bank] == list(range(15))
            assert all(r['window'] == k for r in bank)
            scores = {r['arm']: r['score'] for r in bank}
            evidence = bank[0]['data_queries'] > 0 and bank[0]['meta_queries'] > 0
            assert original == window['arm']
            before = replayed
            replay_dwells[before] += 1
            original_next = choose(scores, original, allowed, evidence, original_margin)
            assert original_next == window['next_arm']
            replay_next = choose(scores, replayed, allowed, evidence, a.margin)
            switched = replay_next != replayed
            if switched:
                assert scores[replay_next] - scores[replayed] > a.margin
                replay_switches += 1
                reversed_decisions += bool(departures and departures[-1] == (k-1, replay_next, replayed))
                departures.append((k, replayed, replay_next))
            original_switches += original_next != original
            unchanged_original_skips += original == replayed and original_next != original and replay_next == replayed
            candidate = choose(scores, replayed, allowed, evidence, 0)
            decisions.append(dict(workload=name, weight=weight, window=k,
                original_current=label(original), original_next=label(original_next),
                replay_current=label(replayed), candidate=label(candidate), replay_next=label(replay_next),
                incumbent_score=scores[replayed], candidate_score=scores[candidate],
                candidate_gap=scores[candidate]-scores[replayed], switched=switched))
            original, replayed = original_next, replay_next
        assert original == summary['best_arm'] and original_switches == summary['switches']
        for arm in (original, replayed):
            key = name, label(arm)
            if key not in checked_fixed:
                row = fixed[key]
                assert digest(Path(row['run'])/'stats.txt') == row['stats_sha256']
                assert digest(Path(row['run'])/'config.json') == row['config_sha256']
                checked_fixed.add(key)
        old_ipc, new_ipc = (float(fixed[name, label(arm)]['ipc']) for arm in (original, replayed))
        original_margins = [rows[(w['window']-1)*15+w['next_arm']]['score'] -
                            rows[(w['window']-1)*15+w['arm']]['score']
                            for w in windows if w['next_arm'] != w['arm']]
        dominant, count = replay_dwells.most_common(1)[0]
        results.append(dict(workload=name, weight=weight, windows=len(windows),
            original_switches=original_switches, original_switches_gap_le_margin=sum(g <= a.margin for g in original_margins),
            replay_switches=replay_switches, replay_immediate_returns=reversed_decisions,
            skipped_original_when_same_current=unchanged_original_skips,
            original_selected=label(original), replay_selected=label(replayed),
            replay_dominant=label(dominant), replay_dominant_windows=count,
            replay_final_config_windows=replay_dwells[replayed],
            original_fixed_ipc=old_ipc, replay_fixed_ipc=new_ipc,
            original_fixed_pct=pct(old_ipc, base[name]), replay_fixed_pct=pct(new_ipc, base[name]),
            replay_fixed_vs_original_pct=pct(new_ipc, old_ipc),
            original_fixed_ratio=old_ipc/base[name], replay_fixed_ratio=new_ipc/base[name]))
    assert len(results) == len(names) * len(a.weights)
    assert len({(r['workload'], r['weight']) for r in results}) == len(results)
    aggregates = []
    for weight in a.weights:
        for scope in ('all11', 'without-Kafka'):
            subset = [r for r in results if r['weight'] == weight and (scope == 'all11' or r['workload'] != 'kafka.final')]
            gm = lambda key: 100 * math.expm1(sum(math.log(r[key]) for r in subset)/len(subset))
            aggregates.append(dict(weight=weight, scope=scope,
                original_fixed_geomean_pct=gm('original_fixed_ratio'), replay_fixed_geomean_pct=gm('replay_fixed_ratio'),
                original_switches=sum(r['original_switches'] for r in subset),
                replay_switches=sum(r['replay_switches'] for r in subset)))
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out/'per-workload.csv', results)
    write_csv(a.out/'every-decision.csv', decisions)
    write_csv(a.out/'aggregate.csv', aggregates)
    (a.out/'validation.json').write_text(json.dumps(dict(passed=True,
        analyzed_at=datetime.now().astimezone().isoformat(), experiment=str(root),
        margin=a.margin, strict_comparison='best_score - replay_current_score > margin',
        weights=a.weights, evaluated_runs=len(results), scored_windows=len(decisions),
        online_ipc_estimated=False, original_decisions_reproduced=True,
        limitations=['Scores remain frozen on the original execution stream.',
                     'Different decisions change accesses, shadow recency, switch warmup and feedback epochs.',
                     'Final IPC values are archived eager fixed lookups, not replayed online IPC.']), indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    fig, axes = plt.subplots(len(a.weights), 1, figsize=(13, 3.3*len(a.weights)),
                             squeeze=False, constrained_layout=True)
    short = lambda n: n.replace('benchbase-', '').replace('.no_security_features', '').replace('.final', '').replace('.dacapo-new', '')
    for ax, weight in zip(axes[:, 0], a.weights):
        subset = [next(r for r in results if r['workload'] == name and r['weight'] == weight) for name in names]
        positions = np.arange(len(names))
        for offset, field, legend in ((-.2, 'original_switches', 'Recorded decisions'),
                                      (.2, 'replay_switches', f'Replay: gap > {a.margin}')):
            ax.bar(positions+offset, [r[field] for r in subset], width=.4, label=legend)
        ax.set_xticks(positions, [short(n) for n in names], rotation=25, ha='right')
        ax.set_ylabel('Switch decisions')
        ax.set_title(f'Useful weight {weight}; scores frozen on recorded execution')
        ax.legend()
    for ext in ('png', 'pdf'):
        fig.savefig(a.out/f'switches.{ext}', dpi=180)
    plt.close(fig)
    print(json.dumps(dict(output=str(a.out), aggregates=aggregates), indent=2))


if __name__ == '__main__':
    main()
