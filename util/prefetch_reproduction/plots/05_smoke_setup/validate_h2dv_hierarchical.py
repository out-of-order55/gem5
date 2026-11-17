#!/usr/bin/env python3
"""Independently replay online calibration, masked UCB and ROI counter closure."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '03_diagnostics'))
from h2dv_ducb_metrics import read_metrics
from h2dv_trace import connect, read_summary, read_windows
from common import stats_blocks

SETS = (64, 128, 256, 512, 1024)
WAYS = (6, 12, 18)


def close(a, b):
    assert math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-9), (a, b)


def validate(run, warmup, measurement, require_locked=False, min_rounds=0, min_refinements=0):
    run = Path(run)
    metrics = read_metrics(run, warmup, measurement)
    board = json.loads((run / 'config.json').read_text())['board']
    cfg = board['h2dv_bandit']; hierarchy = board['cache_hierarchy']
    assert cfg['selection_mode'] == 'hierarchical' and cfg['reward_mode'] == 'ipc'
    assert not cfg['auto_start'] and not cfg['include_l1_only'] and not cfg['bandwidth_penalty']
    assert cfg['reference_ipc'] == 0 and cfg['reference'] == [0, 0, 0, 0]
    assert stats_blocks(run / 'stats.txt')[0][cfg['path'] + '.windows'] == 0
    for i in (0, 2):
        assert [p['type'] for p in hierarchy['l1icaches'][i]['prefetcher']['prefetchers']] == ['FetchDirectedPrefetcher']
    pf = hierarchy['l1icaches'][1]['prefetcher']['prefetchers'][1]
    assert (pf['e2dv_sets'], pf['e2dv_ways']) == (256, 12)
    assert pf['e2dv_mapping'] == 'bit-reverse' and pf['e2dv_shared_tail']
    rows, summary = read_windows(run), read_summary(run)
    with connect(run) as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not conn.execute('PRAGMA foreign_key_check').fetchall()
        info = dict(conn.execute('SELECT key,value FROM metadata'))
        stages = {r['window']: dict(r) for r in conn.execute('SELECT * FROM hierarchy_updates')}
        states = {}
        for r in conn.execute('SELECT * FROM arm_states ORDER BY window,arm'):
            states.setdefault(r['window'], []).append(dict(r))
        assert info['schema_version'] == '5'
        assert info['reference_source'].startswith('Online S256W12 pooled counters')
        assert info['instructions_stat'] == board['processor']['cores'][1]['core']['path'] + '.commitStats0.numInsts'
    assert len(stages) == len(rows) and all(len(v) == 15 for v in states.values())
    count, mean, samples = [0.] * 15, [0.] * 15, [0] * 15
    active, stage, epochs, current, selected_set, locked = [1, 4, 7, 10, 13], 0, 0, 7, 0, 7
    calibration, updates, violations, switches = [], 0, 0, 0
    rounds = 0
    continuous = cfg['hierarchical_continuous']
    soft_reset = cfg.get('hierarchical_soft_reset_epochs', 0)
    assert not (continuous and soft_reset)
    refinements, fresh_rewards = 0, []
    reference, reference_ipc = None, None
    stage_counts = Counter()
    gamma, exploration = cfg['gamma'], cfg['exploration']

    def best():
        seen = [i for i in active if samples[i]]
        return max(seen, key=lambda i: mean[i]) if seen else active[0]

    def choose():
        unseen = [i for i in active if not samples[i]]
        if unseen:
            return unseen[0]
        total = sum(count[i] for i in active)
        return max(active, key=lambda i: mean[i] + exploration * math.sqrt(
            math.log(max(1., total)) / max(1e-12, count[i])))

    for row in rows:
        w, h = row['window'], stages[row['window']]
        assert row['arm'] == current and h['stage'] == stage and h['stage_epochs'] == epochs
        assert row['sets'] == SETS[current // 3] and row['ways'] == WAYS[current % 3]
        assert row['active_sets'] == row['sets'] and row['active_ways'] == row['ways']
        assert not row['busy'] and row['valid']
        assert row['reserved_bytes'] == 64 * row['sets'] * (row['ways'] // 6)
        stage_counts[stage] += 1
        learning = stage in (1, 2) or bool(soft_reset and stage in (3, 4))
        assert bool(h['learning_update']) == learning and bool(h['reference_ready']) == (stage != 0)
        for i, state in enumerate(states[w]):
            close(state['before_count'], count[i]); close(state['before_mean'], mean[i])
            assert state['before_samples'] == samples[i]
        close(row['ipc'], row['instructions'] / row['cpu_cycles'])
        close(row['fec_mpki'], 1000 * row['fec_misses'] / row['instructions'])
        close(row['l2_mpki'], 1000 * row['l2_misses'] / row['instructions'])
        ticks = row['end_tick'] - row['start_tick']
        close(row['l2_l3_bytes_per_tick'], row['l2_l3_bytes'] / ticks)
        close(row['dram_bytes_per_tick'], row['dram_bytes'] / ticks)
        if not stage:
            assert current == 7 and row['reward'] == 0 and not row['violation']
            assert h['reference_ipc'] is None and h['reference_bw23'] is None and h['reference_dram'] is None
            calibration.append(row); epochs += 1
            if epochs == cfg['calibration_epochs']:
                inst = sum(r['instructions'] for r in calibration)
                cycles = sum(r['cpu_cycles'] for r in calibration)
                time = sum(r['end_tick'] - r['start_tick'] for r in calibration)
                reference_ipc = inst / cycles
                reference = [1000 * sum(r['fec_misses'] for r in calibration) / inst,
                    1000 * sum(r['l2_misses'] for r in calibration) / inst,
                    sum(r['l2_l3_bytes'] for r in calibration) / time,
                    sum(r['dram_bytes'] for r in calibration) / time]
                stage, epochs = 1, 0
            next_arm = 7 if not stage else choose()
        else:
            close(h['reference_ipc'], reference_ipc)
            close(h['reference_bw23'], reference[2]); close(h['reference_dram'], reference[3])
            violation = (row['l2_l3_bytes_per_tick'] > reference[2] * 1.05 or
                         row['dram_bytes_per_tick'] > reference[3] * 1.05)
            penalty = cfg['ipc_bandwidth_penalty'] if violation else 0
            expected_reward = min(1, max(-1, row['ipc'] / reference_ipc - 1 - penalty))
            close(row['ipc_improvement'], row['ipc'] / reference_ipc - 1)
            close(row['reward'], expected_reward); close(row['bandwidth_deduction'], penalty)
            assert bool(row['violation']) == violation
            violations += violation
            if learning:
                assert current in active
                count = [n * gamma for n in count]
                count[current] += 1
                mean[current] += (expected_reward - mean[current]) / count[current]
                samples[current] += 1
                epochs += 1; updates += 1
                if stage == 1 and epochs == cfg['sets_epochs']:
                    selected_set = SETS[best() // 3]
                    first = best() // 3 * 3
                    active = [first, first + 1, first + 2]
                    if not soft_reset:
                        count, mean, samples = [0.] * 15, [0.] * 15, [0] * 15
                    stage, epochs = 2, 0
                elif stage == 2 and epochs == cfg['ways_epochs']:
                    locked, stage, epochs = best(), 3, 0
                    rounds += 1
                    if continuous:
                        count, mean, samples = [0.] * 15, [0.] * 15, [0] * 15
                        active, stage, selected_set = [1, 4, 7, 10, 13], 0, 0
                        calibration, reference, reference_ipc = [], None, None
                elif stage == 3 and soft_reset:
                    assert current == locked
                    if epochs == soft_reset:
                        s, way = divmod(locked, 3)
                        active = [locked]
                        if s > 0: active.append(locked - 3)
                        if s < 4: active.append(locked + 3)
                        if way > 0: active.append(locked - 1)
                        if way < 2: active.append(locked + 1)
                        fresh_rewards = []
                        stage, epochs = 4, 0
                elif stage == 4:
                    assert current == active[epochs - 1]
                    fresh_rewards.append(expected_reward)
                    if epochs == len(active):
                        # First maximum retains the incumbent on ties.
                        locked = active[max(range(len(active)), key=fresh_rewards.__getitem__)]
                        selected_set = SETS[locked // 3]
                        refinements += 1
                        stage, epochs = 3, 0
            next_arm = (7 if stage == 0 else locked if stage == 3 else
                        active[epochs] if stage == 4 else choose())
        assert (h['next_stage'], h['next_stage_epochs'], h['selected_set'], h['locked_arm']) == (stage, epochs, selected_set, locked)
        assert row['next_arm'] == next_arm
        for i, state in enumerate(states[w]):
            close(state['discounted_count'], count[i]); close(state['mean'], mean[i])
            assert state['samples'] == samples[i] and bool(state['selected']) == (i == next_arm)
        switched = w > 1 and row['arm'] != rows[w - 2]['arm']
        assert bool(row['switched']) == switched
        switches += switched
        assert row['warmup_accesses'] == (cfg['switch_warmup_accesses'] if switched else 0)
        assert row['demand_accesses'] == cfg['step_accesses'] - row['warmup_accesses']
        current = next_arm
    h = summary['hierarchy']
    assert h['continuous'] == continuous and h['completed_rounds'] == rounds
    assert h.get('soft_reset_epochs', 0) == soft_reset
    assert h.get('completed_refinements', 0) == refinements
    assert refinements >= min_refinements
    assert rounds >= min_rounds
    if continuous:
        assert not stage_counts[3]
        assert sum(key.startswith('calibrated_reference_ipc_round_') for key in info) == rounds + int(stage != 0)
    assert h['reference_ready'] == (stage != 0)
    assert (h['stage'], h['stage_epochs'], h['selected_set'], h['locked_arm'], h['learning_updates']) == (stage, epochs, selected_set, locked, updates)
    expected_best = 7 if stage == 0 else locked if stage in (3, 4) else best()
    assert summary['best_arm'] == expected_best
    if require_locked:
        assert stage == 3 and stage_counts[0] == cfg['calibration_epochs']
        assert stage_counts[1] == cfg['sets_epochs'] and stage_counts[2] == cfg['ways_epochs']
        assert stage_counts[3] > 0
    if reference is None:
        assert h['reference_ipc'] == 0 and h['reference'] == [0, 0, 0, 0]
    if reference is not None:
        close(h['reference_ipc'], reference_ipc)
        for actual, expected in zip(h['reference'], reference): close(actual, expected)
    for i, arm in enumerate(summary['arms']):
        close(arm['count'], count[i]); close(arm['mean'], mean[i]); assert arm['samples'] == samples[i]
    columns = ('demand_accesses', 'fec_misses', 'l2_misses', 'l2_l3_bytes', 'dram_bytes',
               'instructions', 'cpu_cycles', 'backing_read_hits', 'backing_read_misses',
               'backing_writes', 'training_events', 'pdip_table_lookups', 'local_replacements')
    measured = [sum(r['end_tick'] - r['start_tick'] for r in rows)]
    measured += [sum(r[k] for r in rows) for k in columns]
    stats = stats_blocks(run / 'stats.txt')[-1]
    audit = [stats[pf['path'] + '.' + name] for name in (
        'virtualMetadata.restores', 'virtualMetadata.restoreMisses', 'virtualMetadata.writes',
        'trainingEvents', 'tableLookups', 'virtualMetadata.localReplacements')]
    roi = [metrics[k] for k in ('ticks', 'demand_accesses', 'fec_misses', 'l2_misses',
        'l2_l3_bytes', 'dram_bytes', 'instructions', 'cpu_cycles')] + audit
    for scored, excluded, tail, total in zip(measured, summary['excluded_delta'], summary['partial_delta'], roi):
        close(scored + excluded + tail, total)
    assert summary['windows'] == len(rows) and summary['invalid'] == 0
    assert summary['violations'] == violations
    # The final decision can start a switch that belongs to the partial tail.
    assert summary['switches'] == switches + int(bool(rows) and rows[-1]['next_arm'] != rows[-1]['arm'])
    assert stats[cfg['path'] + '.windows'] == stats[cfg['path'] + '.armWindows::total'] == len(rows)
    assert stats[cfg['path'] + '.switches'] == summary['switches']
    assert stats[cfg['path'] + '.bandwidthViolations'] == violations
    for arm in range(15):
        label = f'S{SETS[arm // 3]}W{WAYS[arm % 3]}'
        assert stats[cfg['path'] + '.armWindows::' + label] == sum(r['arm'] == arm for r in rows)
    assert {p.name for p in run.iterdir() if '.sqlite' in p.name or p.suffix == '.db'} == {'h2dv.sqlite'}
    return dict(passed=True, windows=len(rows), stage_windows=dict(stage_counts),
        selected_sets=selected_set, selected_ways=WAYS[expected_best % 3],
        locked=stage == 3, continuous=continuous, completed_rounds=rounds,
        soft_reset_epochs=soft_reset, completed_refinements=refinements,
        learning_updates=updates, reference_ipc=reference_ipc,
        switches=summary['switches'], violations=violations,
        global_warmup_selection_steps=0, offline_reference=False,
        checks=['pooled online calibration', 'masked per-epoch UCB replay',
                'retained way-stage history' if soft_reset else 'fresh way-stage estimates',
                'frozen references',
                'stable updates and fresh local sweep' if soft_reset else 'locked state does not learn',
                'measured/excluded/tail ROI closure', 'per-window state replay',
                'core1-only PDIP', 'SQLite integrity and foreign keys'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--warmup', type=int, required=True)
    p.add_argument('--measurement', type=int, required=True)
    p.add_argument('--require-locked', action='store_true')
    p.add_argument('--min-rounds', type=int, default=0)
    p.add_argument('--min-refinements', type=int, default=0)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    result = validate(a.run, a.warmup, a.measurement, a.require_locked, a.min_rounds, a.min_refinements)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
