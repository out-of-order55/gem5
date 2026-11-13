#!/usr/bin/env python3
"""Independently replay DUCB, rewards, geometry, stats and lifecycle closure."""
import argparse
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'))
from h2dv_ducb_metrics import read_metrics, reward
from common import stats_blocks


def validate(run, reference_path, warmup=None, measurement=None):
    run = Path(run)
    reference = json.loads(Path(reference_path).read_text())
    metrics = read_metrics(run, warmup, measurement)
    cfg = json.loads((run / 'config.json').read_text())['board']['h2dv_bandit']
    gamma, c, step = cfg['gamma'], cfg['exploration'], cfg['step_accesses']
    rows = list(csv.DictReader((run / 'h2dv-windows.csv').open()))
    summary = json.loads((run / 'h2dv-summary.json').read_text())
    # Derive the recorded action space so historical 20-arm traces remain
    # independently replayable after the 15-arm full-line configuration.
    geometries = [(arm['sets'], arm['ways']) for arm in summary['arms']]
    ways = sorted({w for _, w in geometries})
    assert ways in ([4, 8, 12, 16], [6, 12, 18])
    assert geometries == [(s, w) for s in [64, 128, 256, 512, 1024] for w in ways]
    arms = len(geometries)
    assert len(rows) >= arms, 'all arms must be explored in the smoke validation'
    count, sums, samples = [0.] * arms, [0.] * arms, [0] * arms
    sums_delta = dict.fromkeys(['demand_accesses', 'fec_misses', 'l2_misses',
                               'l2_l3_bytes', 'dram_bytes', 'instructions'], 0.)
    invalid = violations = 0
    expected_arm = 0
    previous_end = None
    for index, raw in enumerate(rows, 1):
        r = {k: float(v) for k, v in raw.items()}
        arm = int(r['arm'])
        assert arm == expected_arm
        assert r['window'] == index
        assert (r['sets'], r['ways']) == geometries[arm]
        assert r['active_sets'] == r['sets'] and r['active_ways'] == r['ways']
        assert not r['busy'] and r['demand_accesses'] >= step
        if previous_end is not None: assert r['start_tick'] == previous_end
        previous_end = r['end_tick']
        for key in sums_delta: sums_delta[key] += r[key]
        if r['valid']:
            ticks = r['end_tick'] - r['start_tick']
            value = [1000 * r['fec_misses'] / r['instructions'],
                     1000 * r['l2_misses'] / r['instructions'],
                     r['l2_l3_bytes'] / ticks, r['dram_bytes'] / ticks]
            for actual, key in zip(value, ['fec_mpki', 'l2_mpki',
                                          'l2_l3_bytes_per_tick', 'dram_bytes_per_tick']):
                assert math.isclose(actual, r[key], rel_tol=1e-12, abs_tol=1e-14)
            expected = reward(value, reference['metrics'], reference['mpki_scale'])
            assert math.isclose(expected, r['reward'], abs_tol=1e-12)
            violation = any(value[j] > 1.05 * reference['metrics'][j] for j in (2, 3))
            assert bool(r['violation']) == violation
            violations += violation
            count = [gamma * n for n in count]
            sums = [gamma * s for s in sums]
            count[arm] += 1; sums[arm] += expected; samples[arm] += 1
            if 0 in samples:
                expected_arm = samples.index(0)
            else:
                total = sum(count)
                score = [sums[i] / count[i] + c * math.sqrt(
                    math.log(max(1, total)) / max(1e-12, count[i])) for i in range(arms)]
                expected_arm = max(range(arms), key=score.__getitem__)
        else:
            invalid += 1
        assert r['next_arm'] == expected_arm
    assert all(samples) and summary['invalid'] == invalid == 0
    assert summary['windows'] == len(rows) and summary['violations'] == violations
    for i, arm in enumerate(summary['arms']):
        assert arm['samples'] == samples[i]
        assert math.isclose(arm['count'], count[i], rel_tol=1e-11)
        assert math.isclose(arm['mean'], sums[i] / count[i], abs_tol=1e-10)
    best = max(range(arms), key=lambda i: sums[i] / count[i])
    assert summary['best_arm'] == best
    tail = summary['partial_delta']
    assert tail[0] >= 0 and tail[1] >= 0
    for key, delta in zip(sums_delta, tail[1:]):
        assert sums_delta[key] + delta == metrics[key], (key, sums_delta[key], delta, metrics[key])
    assert sum(float(r['end_tick']) - float(r['start_tick']) for r in rows) + tail[0] == metrics['ticks']
    stats = stats_blocks(run / 'stats.txt')[-1]
    prefix = 'board.h2dv_bandit.'
    assert stats[prefix + 'windows'] == stats[prefix + 'armWindows::total'] == len(rows)
    assert stats[prefix + 'invalidWindows'] == 0
    assert stats[prefix + 'bandwidthViolations'] == violations
    assert stats[prefix + 'switches'] == summary['switches']
    assert stats[prefix + 'partialAccesses'] == tail[1]
    return dict(passed=True, windows=len(rows), arms_explored=arms,
                violations=violations, best_arm=best,
                best_sets=summary['arms'][best]['sets'], best_ways=summary['arms'][best]['ways'],
                checks=['counter delta closure including tail', 'ROI stats instance',
                        'four-metric reward replay', 'single-discount DUCB replay',
                        'active geometry', 'metadata lifecycle', 'DRAM burst bytes'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--reference', type=Path, required=True)
    p.add_argument('--warmup', type=int)
    p.add_argument('--measurement', type=int)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    result = validate(a.run, a.reference, a.warmup, a.measurement)
    a.out.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__': main()
