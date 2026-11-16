#!/usr/bin/env python3
"""Replay policy scheduling, delayed learning, raw counters and ROI closure."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'))
from common import stats_blocks
from h2dv_ducb_metrics import read_metrics
from h2dv_trace import connect, read_summary, read_windows


def validate(run, reference_path, warmup=None, measurement=None):
    run = Path(run)
    board = json.loads((run / 'config.json').read_text())['board']
    cfg = board['h2dv_bandit']
    mode = cfg['selection_mode']
    assert mode in ('retest', 'nearby', 'combined')
    assert cfg['reward_mode'] == 'ipc' and not cfg['bandwidth_penalty']
    assert not cfg['auto_start']
    nearby, retest = mode in ('nearby', 'combined'), mode in ('retest', 'combined')
    reference = json.loads(Path(reference_path).read_text())
    assert cfg['reference'] == reference['metrics']
    assert cfg['reference_ipc'] == reference['raw']['ipc']
    metrics = read_metrics(run, warmup, measurement)
    rows, summary = read_windows(run), read_summary(run)
    with connect(run) as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not conn.execute('PRAGMA foreign_key_check').fetchall()
        metadata = dict(conn.execute('SELECT key,value FROM metadata'))
        updates = [dict(r) for r in conn.execute('SELECT * FROM policy_updates ORDER BY window')]
        states = [dict(r) for r in conn.execute('SELECT * FROM arm_states ORDER BY window,arm')]
    assert metadata['schema_version'] == '4' and metadata['selection_mode'] == mode
    assert metadata['controller'] == cfg['path']
    assert metadata['instructions_stat'] == cfg['cpu_path'] + '.commitStats0.numInsts'
    assert metadata['cpu_cycles_stat'] == cfg['cpu_path'] + '.numCycles'
    assert metadata['fec_stat'] == cfg['pdip'] + '.finalizedFECs'
    assert metadata['l2_misses_stat'] == cfg['l2'] + '.demandMisses'
    assert metadata['reserved_bytes_source'] == cfg['l2'] + '.pdipMetadataSize() live state'
    assert json.loads(metadata['reference']) == reference['metrics']
    assert json.loads(metadata['gamma_exploration']) == [cfg['gamma'], cfg['exploration']]
    assert json.loads(metadata['step_switch_warmup']) == [cfg['step_accesses'], cfg['switch_warmup_accesses']]
    n = len(summary['arms'])
    assert n == 15 + cfg['include_l1_only']
    geometries = [(s, w) for s in (64, 128, 256, 512, 1024) for w in (6, 12, 18)]
    if cfg['include_l1_only']: geometries.append((0, 0))
    assert [(a['sets'], a['ways']) for a in summary['arms']] == geometries
    assert len(updates) == len(rows) and len(states) == n * len(rows)
    count, sums, samples, last = [0.] * n, [0.] * n, [0] * n, [0] * n
    clock = choices = forced = comparisons = 0
    expected_arm, next_forced = (7 if nearby else 0), False
    left = pending = None
    geometry = (256, 12)
    switches = 0
    close = lambda a, b: math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-10)
    clip = lambda x: min(1, max(-1, x))
    def reward(r, ipc):
        violation = any(r[key] > cfg['reference'][j] * 1.05 for j, key in
            ((2, 'l2_l3_bytes_per_tick'), (3, 'dram_bytes_per_tick')))
        return clip(r['ipc'] / ipc - 1 - (cfg['ipc_bandwidth_penalty'] if violation else 0))
    for index, (r, u) in enumerate(zip(rows, updates), 1):
        assert r['window'] == u['window'] == index and r['arm'] == expected_arm
        assert r['valid'] and not r['busy']
        assert (r['sets'], r['ways']) == geometries[expected_arm]
        if r['sets']:
            assert (r['active_sets'], r['active_ways']) == geometries[expected_arm]
        assert bool(r['backing_enabled']) == bool(r['sets'])
        assert r['backing_bytes'] == r['reserved_bytes'] == r['sets'] * r['ways'] / 6 * 64
        if not r['sets']:
            assert r['backing_read_hits'] == r['backing_read_misses'] == r['backing_writes'] == 0
        changed = geometry != geometries[expected_arm]
        assert bool(r['switched']) == changed
        switches += changed; geometry = geometries[expected_arm]
        assert r['window_start_tick'] <= r['active_start_tick'] <= r['start_tick'] < r['end_tick']
        assert r['demand_accesses'] >= cfg['step_accesses'] - (cfg['switch_warmup_accesses'] if changed else 0)
        if changed:
            assert r['warmup_accesses'] >= cfg['switch_warmup_accesses']
        else:
            assert r['warmup_accesses'] == r['drain_accesses'] == r['excluded_instructions'] == 0
        if index > 1: assert r['window_start_tick'] == rows[index - 2]['end_tick']
        assert close(r['ipc'], r['instructions'] / r['cpu_cycles'])
        ticks = r['end_tick'] - r['start_tick']
        for key, expected in [('fec_mpki', 1000 * r['fec_misses'] / r['instructions']),
                ('l2_mpki', 1000 * r['l2_misses'] / r['instructions']),
                ('l2_l3_bytes_per_tick', r['l2_l3_bytes'] / ticks),
                ('dram_bytes_per_tick', r['dram_bytes'] / ticks)]:
            assert close(r[key], expected)
        assert close(r['reward'], reward(r, cfg['reference_ipc']))
        assert bool(r['violation']) == bool(r['bw23_violation'] or r['dram_violation'])
        assert r['bandwidth_deduction'] == (cfg['ipc_bandwidth_penalty'] if r['violation'] else 0)
        before_count, before_sums, before_samples = count[:], sums[:], samples[:]
        update_arm, learned = -1, None
        if not nearby:
            assert u['role'] == 0 and bool(u['forced']) == next_forced
            update_arm, learned = r['arm'], r['reward']
        elif r['arm'] != 7:
            assert u['role'] == 2 and bool(u['forced']) == next_forced
            assert left is not None and pending is None
            pending = r
        else:
            assert u['role'] == 1
            if pending is not None:
                assert (u['left_window'], u['candidate_window'], u['right_window'], u['candidate_arm']) == (
                    left['window'], pending['window'], r['window'], pending['arm'])
                local = (left['ipc'] + r['ipc']) / 2
                assert close(local, u['local_reference_ipc'])
                update_arm, learned = pending['arm'], reward(pending, local)
                assert bool(u['forced']) == next_forced
                comparisons += 1; pending = None
            else:
                assert left is None
                update_arm, learned = 7, 0
            left = r
        assert u['updated_arm'] == update_arm and bool(u['learning_update']) == (learned is not None)
        if learned is not None:
            assert close(learned, u['learning_reward'])
            count = [cfg['gamma'] * x for x in count]
            sums = [cfg['gamma'] * x for x in sums]
            count[update_arm] += 1; sums[update_arm] += learned; samples[update_arm] += 1
            clock += 1; last[update_arm] = clock
        else: assert u['learning_reward'] is None
        if nearby and r['arm'] != 7:
            expected_arm, reason = 7, 4
        else:
            eligible = [a for a in range(n) if not nearby or a != 7]
            unseen = [a for a in eligible if samples[a] == 0]
            if unseen:
                expected_arm, reason = unseen[0], 1
            else:
                choices += int(retest)
                if retest and choices % cfg['retest_interval'] == 0:
                    expected_arm = min(eligible, key=lambda a: last[a]); reason = 3; forced += 1
                else:
                    total = sum(count)
                    expected_arm = max(eligible, key=lambda a: sums[a] / count[a] + cfg['exploration'] *
                        math.sqrt(math.log(max(1, total)) / max(1e-12, count[a])))
                    reason = 2
            next_forced = reason == 3
        assert r['next_arm'] == expected_arm and u['next_reason'] == reason
        ss = states[(index - 1) * n:index * n]
        for a, state in enumerate(ss):
            assert state['arm'] == a and state['window'] == index
            assert state['before_samples'] == before_samples[a] and state['samples'] == samples[a]
            assert close(state['before_count'], before_count[a]) and close(state['discounted_count'], count[a])
            assert close(state['before_mean'], before_sums[a] / before_count[a] if before_samples[a] else 0)
            assert close(state['mean'], sums[a] / count[a] if samples[a] else 0)
            assert state['selected'] == (a == expected_arm)
    assert all(samples), 'short validation must explore every action'
    best = max(range(n), key=lambda a: sums[a] / count[a])
    assert summary['best_arm'] == best
    assert summary['pending_candidate_window'] == (pending['window'] if pending else 0)
    assert summary['switches'] == switches + (geometry != geometries[expected_arm])
    keys = ['demand_accesses', 'fec_misses', 'l2_misses', 'l2_l3_bytes', 'dram_bytes', 'instructions',
            'cpu_cycles', 'backing_read_hits', 'backing_read_misses', 'backing_writes',
            'training_events', 'pdip_table_lookups', 'local_replacements']
    blocks = stats_blocks(run / 'stats.txt'); stats = blocks[-1]; prefix = cfg['path'] + '.'
    for key, suffix in zip(keys[7:], ('virtualMetadata.restores', 'virtualMetadata.restoreMisses',
            'virtualMetadata.writes', 'trainingEvents', 'tableLookups', 'virtualMetadata.localReplacements')):
        assert metadata['audit_stat_' + str(keys.index(key) - 7)] == cfg['pdip'] + '.' + suffix
        metrics[key] = stats[cfg['pdip'] + '.' + suffix]
    for j, key in enumerate(keys, 1):
        assert sum(r[key] for r in rows) + summary['excluded_delta'][j] + summary['partial_delta'][j] == metrics[key], key
    assert sum(r['end_tick'] - r['start_tick'] for r in rows) + summary['excluded_delta'][0] + summary['partial_delta'][0] == metrics['ticks']
    assert sum(r['start_tick'] - r['window_start_tick'] for r in rows) == summary['excluded_delta'][0]
    assert sum(r['excluded_instructions'] for r in rows) == summary['excluded_delta'][6]
    assert sum(r['excluded_cpu_cycles'] for r in rows) == summary['excluded_delta'][7]
    assert len(blocks) >= 2
    assert blocks[0].get(prefix + 'windows', 0) == blocks[0].get(prefix + 'switches', 0) == 0
    assert blocks[0]['finalTick'] == int(metadata['start_tick']) == rows[0]['window_start_tick']
    assert stats[prefix + 'windows'] == stats[prefix + 'armWindows::total'] == len(rows) == summary['windows']
    assert stats[prefix + 'invalidWindows'] == summary['invalid'] == 0
    assert stats[prefix + 'bandwidthViolations'] == summary['violations'] == sum(r['violation'] for r in rows)
    assert stats[prefix + 'switches'] == summary['switches']
    assert stats[prefix + 'partialAccesses'] == summary['partial_delta'][1]
    physical = Counter(r['arm'] for r in rows)
    for a, arm in enumerate(summary['arms']):
        label = f"S{arm['sets']}W{arm['ways']}" if arm['sets'] else 'L1-only'
        assert stats[prefix + 'armWindows::' + label] == physical[a]
        assert arm['samples'] == samples[a] and close(arm['count'], count[a]) and close(arm['mean'], sums[a] / count[a])
    if retest: assert forced > 0, 'validation must reach forced retesting'
    if nearby: assert comparisons >= n - 1
    return dict(passed=True, selection_mode=mode, windows=len(rows), arms_explored=n,
        forced_choices=forced, comparisons=comparisons, best_arm=best,
        best_sets=summary['arms'][best]['sets'], best_ways=summary['arms'][best]['ways'],
        switched_windows=switches, retained_windows=len(rows)-switches,
        step_accesses=cfg['step_accesses'], switch_warmup_accesses=cfg['switch_warmup_accesses'],
        gamma=cfg['gamma'], exploration=cfg['exploration'], reward_mode='ipc',
        reference_ipc=cfg['reference_ipc'], ipc_bandwidth_penalty=cfg['ipc_bandwidth_penalty'],
        reward_weights=cfg['reward_weights'], bandwidth_penalty=False,
        violations=summary['violations'], include_l1_only=cfg['include_l1_only'],
        sqlite_trace=True, global_warmup_selection_steps=0,
        checks=['SQLite integrity and foreign keys', 'configured counter instance',
                'physical-window and learning-update distinction', 'independent delayed reward replay',
                'oldest-candidate forced scheduling', 'before/after learner replay',
                'zero controller steps throughout global warmup', 'switch warmup excluded',
                'measured/excluded/final-tail raw counter closure', 'L1-only backing remains zero'])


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
