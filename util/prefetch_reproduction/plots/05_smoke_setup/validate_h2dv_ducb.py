#!/usr/bin/env python3
"""Independently replay DUCB, rewards, geometry, stats and lifecycle closure."""
import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction/plots/03_diagnostics'))
from h2dv_ducb_metrics import read_metrics, reward
from h2dv_trace import read_windows, read_summary, connect
from common import stats_blocks


def validate(run, reference_path, warmup=None, measurement=None):
    run = Path(run)
    cfg = json.loads((run / 'config.json').read_text())['board']['h2dv_bandit']
    if cfg.get('selection_mode', 'legacy') != 'legacy':
        from validate_h2dv_policy import validate as validate_policy
        return validate_policy(run, reference_path, warmup, measurement)
    reference = json.loads(Path(reference_path).read_text())
    metrics = read_metrics(run, warmup, measurement)
    board = json.loads((run / 'config.json').read_text())['board']
    cfg = board['h2dv_bandit']
    gamma, c, step = cfg['gamma'], cfg['exploration'], cfg['step_accesses']
    switch_warmup = cfg.get('switch_warmup_accesses', 0)
    assert 0 <= switch_warmup < step
    rows = read_windows(run)
    has_cycles = bool(rows and 'cpu_cycles' in rows[0])
    bandwidth_penalty = cfg.get('bandwidth_penalty', True)
    mode = cfg.get('reward_mode', 'mpki')
    ipc_penalty = cfg.get('ipc_bandwidth_penalty', .05)
    assert mode in ('mpki', 'ipc')
    assert math.isfinite(ipc_penalty) and ipc_penalty >= 0
    if mode == 'ipc':
        reference_ipc = reference['raw']['instructions'] / reference['raw']['cpu_cycles']
        assert math.isfinite(reference_ipc) and reference_ipc > 0 and not bandwidth_penalty
        assert math.isclose(reference['raw']['ipc'], reference_ipc, rel_tol=1e-12)
        assert cfg['reference_ipc'] == reference['raw']['ipc']
    else:
        reference_ipc = 0
    weights = cfg.get('reward_weights', [.35, .25, .20, .20])
    assert len(weights) == 4 and all(math.isfinite(w) and w >= 0 for w in weights)
    assert math.isclose(sum(weights), 1, abs_tol=1e-9)
    summary = read_summary(run)
    db_states = None
    if (run / 'h2dv.sqlite').exists():
        assert not (run / 'h2dv-windows.csv').exists()
        assert not (run / 'h2dv-summary.json').exists()
        with connect(run) as conn:
            assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert not conn.execute('PRAGMA foreign_key_check').fetchall()
            db_states = [dict(r) for r in conn.execute('SELECT * FROM arm_states ORDER BY window,arm')]
            metadata = dict(conn.execute('SELECT key,value FROM metadata'))
            assert metadata['controller'] == cfg['path']
            assert json.loads(metadata['reward_weights']) == weights
            assert json.loads(metadata['reference']) == reference['metrics']
            assert json.loads(metadata['gamma_exploration']) == [gamma, c]
            assert json.loads(metadata['step_switch_warmup']) == [step, switch_warmup]
            assert json.loads(metadata['mpki_scale']) == reference['mpki_scale']
            assert json.loads(metadata['bandwidth_penalty']) == bandwidth_penalty
            if metadata['schema_version'] in ('2', '3'):
                assert metadata['reward_mode'] == mode
                assert json.loads(metadata['reference_ipc']) == [cfg['reference_ipc']]
                assert json.loads(metadata['ipc_bandwidth_penalty']) == [ipc_penalty]
            else:
                assert metadata['schema_version'] == '1' and mode == 'mpki'
            reasons = [r[0] for r in conn.execute('SELECT selection_reason FROM decisions ORDER BY window')]
        if cfg.get('path'):
            assert metadata['cpu_cycles_stat'] == cfg['cpu_path'] + '.numCycles'
            assert metadata['instructions_stat'] == cfg['cpu_path'] + '.commitStats0.numInsts'
            assert metadata['fec_stat'] == cfg['pdip'] + '.finalizedFECs'
            assert metadata['l2_misses_stat'] == cfg['l2'] + '.demandMisses'
            assert metadata['demand_accesses_stat'] == cfg['l2'] + '.demandAccesses'
            assert metadata['l2_l3_bytes_stat'] == (cfg['bus_path'] + '.pktSize_' + cfg['l2'] +
                '.mem_side_port::' + cfg['l3_path'] + '.cpu_side_port')
            assert metadata['dram_bytes_stats'].split(',') == [path + '.' + counter
                for path in cfg['dram_paths'] for counter in ('dramBytesRead', 'dramBytesWritten')]
        # The only-DB mode is also proven by actual artifacts.
        databases = set(run.glob('*.sqlite*')) | set(run.glob('*.db'))
        assert databases == {run / 'h2dv.sqlite'}, databases
    # Derive the recorded action space so historical 20-arm traces remain
    # independently replayable after the 15-arm full-line configuration.
    geometries = [(arm['sets'], arm['ways']) for arm in summary['arms']]
    include_l1_only = cfg.get('include_l1_only', False)
    enabled_geometries = geometries[:-1] if include_l1_only else geometries
    ways = sorted({w for _, w in enabled_geometries})
    assert ways in ([4, 8, 12, 16], [6, 12, 18])
    assert geometries == [(s, w) for s in [64, 128, 256, 512, 1024] for w in ways] + ([(0, 0)] if include_l1_only else [])
    arms = len(geometries)
    initial_order = cfg.get('initial_order', 'ascending')
    assert initial_order in ('ascending', 'max-snake', 'four-tier-max', 'four-tier-performance')
    initialization = list(range(arms))
    active = list(range(arms))
    if initial_order in ('four-tier-max', 'four-tier-performance'):
        assert ways == [6, 12, 18] and arms == 15 and not include_l1_only
        initialization = [13, 9, 4, 12] if initial_order == 'four-tier-performance' else [13, 12, 9, 4]
        active = [4, 9, 12, 13]
    if initial_order == 'max-snake':
        assert ways == [6, 12, 18] and arms == 15 and not include_l1_only
        initialization = [14, 13, 12, 9, 10, 11, 8, 7, 6, 3, 4, 5, 2, 1, 0]
    if db_states is not None:
        assert metadata.get('initial_order', 'ascending') == initial_order
    if db_states is not None:
        assert len(db_states) == len(rows) * arms
    assert len(rows) >= len(active), 'all enabled arms must be explored in the smoke validation'
    count, sums, samples = [0.] * arms, [0.] * arms, [0] * arms
    sums_delta = dict.fromkeys(['demand_accesses', 'fec_misses', 'l2_misses',
                               'l2_l3_bytes', 'dram_bytes', 'instructions'], 0.)
    if has_cycles: sums_delta['cpu_cycles'] = 0.
    audit_keys = ['backing_read_hits', 'backing_read_misses', 'backing_writes',
                  'training_events', 'pdip_table_lookups', 'local_replacements']
    if rows and 'backing_enabled' in rows[0]:
        for key in audit_keys: sums_delta[key] = 0.
        assert json.loads(metadata['include_l1_only']) == include_l1_only
        expected_audit = ['virtualMetadata.restores', 'virtualMetadata.restoreMisses',
                          'virtualMetadata.writes', 'trainingEvents', 'tableLookups',
                          'virtualMetadata.localReplacements']
        for j, suffix in enumerate(expected_audit):
            assert metadata['audit_stat_' + str(j)] == cfg['pdip'] + '.' + suffix
        assert metadata['reserved_bytes_stat'] == cfg['l2'] + '.pdipMetadata.reservedBytes'
        selected_stats = stats_blocks(run / 'stats.txt')[-1]
        for key, suffix in zip(audit_keys, expected_audit):
            metrics[key] = selected_stats[cfg['pdip'] + '.' + suffix]
    invalid = violations = 0
    expected_arm = initialization[0]
    previous_end = None
    pf = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
    previous_geometry = (pf['e2dv_sets'], pf['e2dv_ways'])
    excluded_ticks = excluded_accesses = excluded_instructions = excluded_cycles = 0
    switched_windows = retained_windows = 0
    for index, raw in enumerate(rows, 1):
        r = {k: float(v) for k, v in raw.items()}
        before_count, before_sums, before_samples = count[:], sums[:], samples[:]
        arm = int(r['arm'])
        assert arm == expected_arm
        assert r['window'] == index
        assert (r['sets'], r['ways']) == geometries[arm]
        if r['sets']:
            assert r['active_sets'] == r['sets'] and r['active_ways'] == r['ways']
        if 'backing_enabled' in r:
            assert bool(r['backing_enabled']) == bool(r['sets'])
            expected_bytes = r['sets'] * r['ways'] / 6 * 64
            assert r['backing_bytes'] == r['reserved_bytes'] == expected_bytes
            if not r['sets']:
                assert r['backing_read_hits'] == r['backing_read_misses'] == r['backing_writes'] == 0
        assert not r['busy']
        if 'switched' in r:
            switched = geometries[arm] != previous_geometry
            assert bool(r['switched']) == switched
            assert r['window_start_tick'] <= r['active_start_tick'] <= r['start_tick']
            assert r['drain_accesses'] >= 0 and r['excluded_instructions'] >= 0
            if switched:
                switched_windows += 1
                assert r['warmup_accesses'] >= switch_warmup
                if not switch_warmup: assert r['warmup_accesses'] == 0
            else:
                retained_windows += 1
                assert r['warmup_accesses'] == r['drain_accesses'] == 0
                assert r['window_start_tick'] == r['active_start_tick'] == r['start_tick']
                assert r['excluded_instructions'] == 0
            assert r['demand_accesses'] >= step - (switch_warmup if switched else 0)
            if previous_end is not None: assert r['window_start_tick'] == previous_end
            excluded_ticks += r['start_tick'] - r['window_start_tick']
            excluded_accesses += r['drain_accesses'] + r['warmup_accesses']
            excluded_instructions += r['excluded_instructions']
            if has_cycles: excluded_cycles += r['excluded_cpu_cycles']
        else:
            assert not switch_warmup and r['demand_accesses'] >= step
            if previous_end is not None: assert r['start_tick'] == previous_end
        previous_geometry = geometries[arm]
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
            if has_cycles:
                assert r['cpu_cycles'] > 0
                assert math.isclose(r['ipc'], r['instructions'] / r['cpu_cycles'], rel_tol=1e-12)
            violation = any(value[j] > 1.05 * reference['metrics'][j] for j in (2, 3))
            if mode == 'ipc':
                # Independent raw-counter replay: clip only after subtracting
                # the once-per-window deduction, even when both links violate.
                gain = (r['instructions'] / r['cpu_cycles']) / reference_ipc - 1
                expected = min(1, max(-1, gain - (ipc_penalty if violation else 0)))
            else:
                expected = reward(value, reference['metrics'], reference['mpki_scale'], bandwidth_penalty, weights)
            assert math.isclose(expected, r['reward'], abs_tol=1e-12)
            assert bool(r['violation']) == violation
            violations += violation
            count = [gamma * n for n in count]
            sums = [gamma * s for s in sums]
            count[arm] += 1; sums[arm] += expected; samples[arm] += 1
            if any(not samples[i] for i in active):
                expected_arm = next(i for i in initialization if not samples[i])
            else:
                total = sum(count)
                score = {i: sums[i] / count[i] + c * math.sqrt(
                    math.log(max(1, total)) / max(1e-12, count[i])) for i in active}
                expected_arm = max(active, key=score.__getitem__)
        else:
            invalid += 1
        assert r['next_arm'] == expected_arm
        if db_states is not None:
            clip = lambda x: min(1, max(-1, x))
            components = ([clip((reference['metrics'][j] - value[j]) / reference['mpki_scale'][j])
                           for j in range(2)] +
                          [clip(1 - value[j] / reference['metrics'][j]) if reference['metrics'][j] else 0
                           for j in (2, 3)]) if r['valid'] else [0.] * 4
            for j, key in enumerate(('fec', 'l2', 'bw23', 'dram')):
                assert math.isclose(r[key + '_improvement'], components[j], abs_tol=1e-12)
                assert math.isclose(r[key + '_contribution'], 0 if mode == 'ipc' else weights[j] * components[j], abs_tol=1e-12)
            objective = (r['instructions'] / r['cpu_cycles'] / reference_ipc - 1
                         if r['valid'] else 0) if mode == 'ipc' else sum(w * x for w, x in zip(weights, components))
            assert math.isclose(r['objective_reward'], clip(objective), abs_tol=1e-12)
            assert bool(r['hard_penalty']) == bool(r['valid'] and bandwidth_penalty and r['violation'])
            if 'ipc_improvement' in r:
                assert math.isclose(r['ipc_improvement'], objective if mode == 'ipc' else 0, abs_tol=1e-12)
                assert r['bandwidth_deduction'] == (ipc_penalty if mode == 'ipc' and r['valid'] and r['violation'] else 0)
                for j, key in ((2, 'bw23_violation'), (3, 'dram_violation')):
                    assert bool(r[key]) == bool(r['valid'] and value[j] > 1.05 * reference['metrics'][j])
            assert reasons[index - 1] == ('invalid-retain' if not r['valid'] else
                                          'initialization' if any(not samples[i] for i in active) else 'ucb')
            states = db_states[(index - 1) * arms:index * arms]
            assert sum(s['selected'] for s in states) == 1
            learned_best = max((i for i in range(arms) if samples[i]),
                               key=lambda i: sums[i] / count[i], default=None)
            for i, state in enumerate(states):
                assert state['window'] == index and state['arm'] == i
                assert (state['sets'], state['ways']) == geometries[i]
                expected_mean = sums[i] / count[i] if samples[i] else 0
                previous_mean = before_sums[i] / before_count[i] if before_samples[i] else 0
                for actual, expected_value in ((state['before_count'], before_count[i]),
                        (state['before_mean'], previous_mean), (state['discounted_count'], count[i]),
                        (state['mean'], expected_mean), (state['total_count'], sum(count))):
                    assert math.isclose(actual, expected_value, rel_tol=1e-11, abs_tol=1e-10)
                assert state['samples'] == samples[i] and state['before_samples'] == before_samples[i]
                assert bool(state['selected']) == (i == expected_arm)
                assert bool(state['best_mean']) == (i == learned_best)
                assert bool(state['untried']) == (i in active and samples[i] == 0)
                if samples[i]:
                    bonus = c * math.sqrt(math.log(max(1, sum(count))) / max(1e-12, count[i]))
                    assert math.isclose(state['exploration_bonus'], bonus, abs_tol=1e-12)
                    assert math.isclose(state['ucb'], expected_mean + bonus, abs_tol=1e-10)
                else:
                    assert state['ucb'] is state['exploration_bonus'] is None
    assert all(samples[i] for i in active) and summary['invalid'] == invalid == 0
    assert all(samples[i] == 0 for i in range(arms) if i not in active)
    assert summary['windows'] == len(rows) and summary['violations'] == violations
    for i, arm in enumerate(summary['arms']):
        assert arm['samples'] == samples[i]
        assert math.isclose(arm['count'], count[i], rel_tol=1e-11)
        assert math.isclose(arm['mean'], sums[i] / count[i] if samples[i] else 0, abs_tol=1e-10)
    best = max(active, key=lambda i: sums[i] / count[i])
    assert summary['best_arm'] == best
    tail = summary['partial_delta']
    assert all(v >= 0 for v in tail)
    excluded = summary.get('excluded_delta', [0] * 7)
    assert all(v >= 0 for v in excluded)
    if 'excluded_delta' in summary:
        assert excluded[0] == excluded_ticks and excluded[1] == excluded_accesses
        assert excluded[6] == excluded_instructions
        if has_cycles: assert excluded[7] == excluded_cycles
        expected_switches = switched_windows + (geometries[expected_arm] != previous_geometry)
        assert summary['switches'] == expected_switches
        assert summary['partial_phase'] in ('switching', 'warmup', 'measuring')
    assert len(tail) == len(excluded) == len(sums_delta) + 1
    for key, delta, skip in zip(sums_delta, tail[1:], excluded[1:]):
        assert sums_delta[key] + delta + skip == metrics[key], (
            key, sums_delta[key], delta, skip, metrics[key])
    assert (sum(float(r['end_tick']) - float(r['start_tick']) for r in rows)
            + tail[0] + excluded[0] == metrics['ticks'])
    stats = stats_blocks(run / 'stats.txt')[-1]
    prefix = 'board.h2dv_bandit.'
    assert stats[prefix + 'windows'] == stats[prefix + 'armWindows::total'] == len(rows)
    assert stats[prefix + 'invalidWindows'] == 0
    assert stats[prefix + 'bandwidthViolations'] == violations
    assert stats[prefix + 'switches'] == summary['switches']
    assert stats[prefix + 'partialAccesses'] == tail[1]
    if rows and 'backing_enabled' in rows[0]:
        for arm in summary['arms']:
            label = 'L1-only' if not arm['sets'] else f"S{arm['sets']}W{arm['ways']}"
            assert stats[prefix + 'armWindows::' + label] == arm['samples']
    return dict(passed=True, windows=len(rows), arms_explored=len(active),
                initial_order=initial_order,
                switched_windows=switched_windows, retained_windows=retained_windows,
                excluded_accesses=excluded_accesses,
                violations=violations, bandwidth_penalty=bandwidth_penalty,
                reward_mode=mode, reference_ipc=reference_ipc, ipc_bandwidth_penalty=ipc_penalty,
                per_window_ipc=has_cycles, include_l1_only=include_l1_only,
                l1_only_windows=sum(not r['sets'] for r in rows),
                l1_only_exits=sum(not prev['sets'] and bool(curr['sets']) for prev, curr in zip(rows, rows[1:])),
                l1_only_training_events=sum(r.get('training_events', 0) for r in rows if not r['sets']),
                l1_only_lookups=sum(r.get('pdip_table_lookups', 0) for r in rows if not r['sets']), sqlite_trace=db_states is not None,
                decision_state_rows=len(db_states) if db_states is not None else 0,
                reward_weights=weights, gamma=gamma,
                exploration=c, step_accesses=step, best_arm=best,
                switch_warmup_accesses=switch_warmup,
                best_sets=summary['arms'][best]['sets'], best_ways=summary['arms'][best]['ways'],
                checks=['counter delta closure including tail', 'ROI stats instance',
                        ('IPC gain and once-per-window bandwidth deduction replay'
                         if mode == 'ipc' else 'four-metric reward replay'), 'single-discount DUCB replay',
                        'active geometry', 'metadata lifecycle', 'DRAM burst bytes'] +
                       (['SQLite integrity and foreign keys', f'{arms} arm states per window',
                         'before/after counts and means replay', 'UCB and initialization selection replay',
                         'reward component decomposition', 'full stat-path provenance',
                         'only DUCB database emitted'] if db_states is not None else []) +
                       (['post-switch warmup excluded', 'measured/excluded/tail ROI closure']
                        if 'excluded_delta' in summary else []))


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
