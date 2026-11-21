#!/usr/bin/env python3
"""Replay shared-ATD decisions and close scored/excluded/tail counters."""
import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT/'util/prefetch_reproduction/plots/03_diagnostics'))
from h2dv_ducb_metrics import read_metrics
from h2dv_trace import connect, read_windows, read_summary
from common import stats_blocks


def validate(run, warmup, measurement):
    run = Path(run)
    metrics = read_metrics(run, warmup, measurement)
    board = json.loads((run/'config.json').read_text())['board']
    cfg = board['h2dv_bandit']; weight = cfg['atd_weight']
    assert weight in (1, 2, 4, 8) and cfg['atd_seed'] > 0
    pf = board['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
    v2 = bool(cfg.get('atd_l1s'))
    assert (pf['e2dv_sets'], pf['e2dv_ways']) == ((512, 6) if v2 else (1024, 6)) and pf['e2dv_lazy_claim']
    l2 = board['cache_hierarchy']['l2caches'][1]
    assert l2['size'] == 1048576 and l2['assoc'] == 16
    with connect(run) as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not conn.execute('PRAGMA foreign_key_check').fetchall()
        meta = dict(conn.execute('select key,value from metadata'))
        allowed = sorted(cfg.get('atd_arms') or range(15))
        assert len(set(allowed)) == len(allowed) and 9 in allowed and all(0 <= a < 15 for a in allowed)
        if 'atd_allowed_arms' in meta:
            assert [int(x) for x in meta['atd_allowed_arms'].split(',')] == allowed
        else:
            assert allowed == list(range(15))
        version = int(meta.get('atd_stream_version', 1))
        v3 = version == 3
        assert meta['schema_version'] == ('9' if version == 4 else '8' if v3 else '7' if v2 else '6') and int(meta['atd_weight']) == weight
        ignored_field = 'l1_prefetch_hits_ignored' if v3 else 'l1_prefetch_hits'
        bases = [int(x) for x in meta['atd_sample_bases'].split(',')]
        assert len(set(bases)) == 4 and all(i*16 <= b < (i+1)*16 for i,b in enumerate(bases))
        event_rows = [dict(r) for r in conn.execute('select * from atd_events order by window')] if v2 else []
        if v2:
            expected = [board['cache_hierarchy'][k][1]['path'] for k in ('l1icaches','l1dcaches')]
            assert meta['atd_l1_paths'].split(',') == expected
            assert [x['path'] if isinstance(x,dict) else x for x in cfg['atd_l1s']] == expected
        states = [dict(r) for r in conn.execute('select * from atd_scores order by window,arm')]
        assert conn.execute('select sum(samples) from arm_states').fetchone()[0] == 0
    ws = read_windows(run); summary = read_summary(run)
    assert ws and len(states) == len(ws)*15
    current = 9 if v2 else 12; totals = [[0]*15 for _ in range(3)]
    dq = mq = switches = 0
    for w in ws:
        arm = int(w['arm']); assert arm == current
        assert arm in allowed
        assert (w['sets'],w['ways']) == ([64,128,256,512,1024][arm//3],[6,12,18][arm%3])
        assert w['valid'] and not w['busy']
        assert w['reward'] == w['bandwidth_deduction'] == 0
        rows = states[(w['window']-1)*15:w['window']*15]
        assert [r['arm'] for r in rows] == list(range(15))
        data_q, meta_q = rows[0]['data_queries'], rows[0]['meta_queries']
        dq += data_q; mq += meta_q
        if v2:
            ev = event_rows[w['window']-1]
            assert ev['window'] == w['window']
            assert ev['l1_misses'] + (0 if v3 else ev[ignored_field]) == data_q
            assert 0 <= ev['training_allocations'] <= ev['training']
            assert 0 <= ev['prediction_no_allocate'] <= meta_q
            assert rows[14]['meta_hits'] + ev['prediction_no_allocate'] == meta_q
        for r in rows:
            assert (r['data_queries'],r['meta_queries']) == (data_q,meta_q)
            assert 0 <= r['data_hits'] <= data_q and 0 <= r['meta_hits'] <= meta_q
            assert r['score'] == r['data_hits'] + weight*r['meta_hits'] <= 0xffffffff
            for j,k in enumerate(('data_hits','meta_hits','score')): totals[j][r['arm']] += r[k]
        # LRU capacities and masks imply monotone hits within each fixed S.
        for si in range(5):
            a,b,c = rows[si*3:si*3+3]
            assert a['data_hits'] >= b['data_hits'] >= c['data_hits']
            assert a['meta_hits'] <= b['meta_hits'] <= c['meta_hits']
        nxt = current
        if data_q and meta_q:
            for r in rows:
                if r['arm'] not in allowed: continue
                if r['score'] > rows[nxt]['score']: nxt = r['arm']
        assert w['next_arm'] == nxt
        if w['switched']:
            switches += 1
            assert w['warmup_accesses'] >= cfg['switch_warmup_accesses']
        else:
            assert w['warmup_accesses'] == w['excluded_instructions'] == w['excluded_cpu_cycles'] == 0
        assert math.isclose(w['ipc'],w['instructions']/w['cpu_cycles'],rel_tol=1e-12)
        current = nxt
    assert summary['best_arm'] == current
    assert current in allowed
    assert summary['windows'] == len(ws) and summary['invalid'] == 0
    for field,idx,metric in [('instructions',6,'instructions'),('cpu_cycles',7,'cpu_cycles')]:
        assert sum(w[field] for w in ws)+summary['excluded_delta'][idx]+summary['partial_delta'][idx] == metrics[metric]
    stats = stats_blocks(run/'stats.txt')[-1]; prefix = cfg['path']+'.'
    for j,key in enumerate(('atdDataHits','atdMetaHits','atdScores')):
        for arm in range(15):
            label = f'S{[64,128,256,512,1024][arm//3]}W{[6,12,18][arm%3]}'
            assert stats[prefix+key+'::'+label] == totals[j][arm]
    assert stats[prefix+'atdDataQueries'] == dq and stats[prefix+'atdMetaQueries'] == mq
    assert dq and mq
    if v2:
        assert len(event_rows) == len(ws)
        event_fields = ['l1_misses',ignored_field,'training','training_allocations','prediction_no_allocate']
        event_stats = ['l1Miss','l1PrefetchHitIgnored' if v3 else 'l1PrefetchHit','acceptedTraining','trainingAllocation','predictionMissNoAllocate']
        event_totals = {k:sum(e[k] for e in event_rows) for k in event_fields}
        for key,stat in zip(event_fields,event_stats):
            assert stats[prefix+'atdEvents::'+stat] == event_totals[key]
        assert event_totals['training'] <= stats[pf['path']+'.trainingEvents']
    assert stats[prefix+'atdWarmData'] > 0 and stats[prefix+'atdWarmMeta'] > 0
    assert stats[prefix+'windows'] == len(ws)
    return dict(passed=True, stream_version=version,
        semantic_event_totals=event_totals if v2 else {}, weight=weight, windows=len(ws), best_arm=current,
        allowed_arms=allowed,
        closed_scored_data_queries=dq, closed_scored_meta_queries=mq,
        switched_windows=switches, warm_data=stats[prefix+'atdWarmData'],
        warm_meta=stats[prefix+'atdWarmMeta'], ipc=metrics['ipc'],
        checks=['geometry and core1 PTW-off scope','SQLite integrity/foreign keys',
                'all 15 scores equal data + weight*metadata', 'per-window selection and tie replay',
                'no DUCB updates', 'monotone capacity hit counts', 'warmup observed before ROI',
                *(['L1 prefetch hits excluded from query denominator'] if v3 else []),
                *(['per-S survival masks validated at each scored boundary'] if version >= 3 else []),
                'stats vector sums match closed-window SQLite', 'ROI scored/excluded/tail closure'])


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=Path,required=True)
    p.add_argument('--warmup-insts',type=int,default=10000000)
    p.add_argument('--measurement-insts',type=int,default=100000000)
    a=p.parse_args()
    print(json.dumps(validate(a.run,a.warmup_insts,a.measurement_insts),indent=2))
