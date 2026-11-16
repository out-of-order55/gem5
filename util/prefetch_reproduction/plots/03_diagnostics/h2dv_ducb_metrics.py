"""Exact four-metric definitions shared by DUCB validation and reporting."""
import hashlib
import json
import math
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction'))
from common import stats_blocks


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def read_metrics(run, warmup=None, measurement=None):
    run = Path(run)
    cfg = json.loads((run / 'config.json').read_text())
    board = cfg['board']; hierarchy = board['cache_hierarchy']
    cpu = board['processor']['cores'][1]['core']['path']
    l2 = hierarchy['l2caches'][1]['path']
    pf = hierarchy['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']
    bus = hierarchy['l3bus']['path']; l3 = hierarchy['l3cache']['path']
    blocks = stats_blocks(run / 'stats.txt')
    assert blocks
    s = blocks[-1]
    log = (run / 'gem5.log').read_text(errors='replace')
    assert not any(x in log for x in ('fatal:', 'panic:', 'Traceback'))
    if measurement is not None:
        assert log.count('end of SimPoint interval') == 1
        assert log.count('end of warmup, starting to simulate SimPoint') == 1
        assert len(blocks) == 2
        assert warmup <= blocks[0][cpu + '.thread_0.numInsts'] <= warmup + 12
        assert measurement <= s[cpu + '.thread_0.numInsts'] <= measurement + 12
    assert not hierarchy.get('mmucaches') and not hierarchy.get('mmubuses')
    for core in board['processor']['cores']:
        tlb = core['core']['mmu']['l2']
        assert tlb['size'] == 1536 and tlb['lookup_latency'] == 8
    for ic, cache in zip(hierarchy['l1icaches'], hierarchy['l2caches']):
        q = cache['path'] + '.pdipMetadata.'
        if len(ic['prefetcher']['prefetchers']) == 1:
            assert ic['prefetcher']['prefetchers'][0]['type'] == 'FetchDirectedPrefetcher'
            for block in blocks:
                for key in ('reservedBytes', 'reads', 'writes', 'bytes',
                            'transactionsStarted', 'transactionsCompleted'):
                    assert block[q + key] == 0, (ic['path'], key)
            continue
        p = ic['prefetcher']['prefetchers'][1]; q = cache['path'] + '.pdipMetadata.'
        for k, v in dict(buffered_trigger_training=True, buffered_trigger_entries=6,
                         buffered_trigger_queue_margin=10, event_trigger_training=False,
                         local_entries=256, local_assoc=8, pdip_key_mode='unified-trigger',
                         overflow_extra_entries=0, e2dv_enabled=True,
                         e2dv_shared_tail=True, e2dv_mapping='bit-reverse').items():
            assert p[k] == v, (k, p.get(k), v)
        for block in blocks:
            assert block[q + 'reads'] == block[q + 'hits'] + block[q + 'misses']
            assert block[q + 'bytes'] == 64 * (block[q + 'dataReadLines'] + block[q + 'dataWriteLines'])
        started = sum(block[q + 'transactionsStarted'] for block in blocks)
        completed = sum(block[q + 'transactionsCompleted'] for block in blocks)
        assert 0 <= started - completed <= 1024
    inst = s[cpu + '.commitStats0.numInsts']; ticks = s['simTicks']
    bytes23 = s[bus + '.pktSize_' + l2 + '.mem_side_port::' + l3 + '.cpu_side_port']
    controllers = board['memory']['mem_ctrl']
    if isinstance(controllers, dict): controllers = [controllers]
    dram_bytes = 0
    for ctrl in controllers:
        dram = ctrl['dram']; q = dram['path'] + '.'
        burst = dram['device_bus_width'] * dram['devices_per_rank'] * dram['burst_length'] // 8
        assert s[q + 'dramBytesRead'] == s[q + 'readBursts'] * burst
        assert s[q + 'dramBytesWritten'] == s[q + 'writeBursts'] * burst
        dram_bytes += s[q + 'dramBytesRead'] + s[q + 'dramBytesWritten']
    fec = s[pf + '.finalizedFECs']; miss = s[l2 + '.demandMisses::total']
    assert fec == s[pf + '.fecLinesByCause::total']
    metrics = [1000 * fec / inst, 1000 * miss / inst, bytes23 / ticks, dram_bytes / ticks]
    assert all(math.isfinite(v) and v >= 0 for v in metrics)
    for db in list(run.glob('*.sqlite*')) + list(run.glob('*.db')):
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
            assert conn.execute('PRAGMA integrity_check').fetchone() == ('ok',)
    return dict(metrics=metrics, fec_misses=int(fec), l2_misses=int(miss),
                l2_l3_bytes=int(bytes23), dram_bytes=int(dram_bytes),
                instructions=int(inst), ticks=int(ticks),
                cpu_cycles=int(s[cpu + '.numCycles']),
                ipc=inst / s[cpu + '.numCycles'],
                demand_accesses=int(s[l2 + '.demandAccesses::total']),
                sim_freq=s['simFreq'], stats_sha256=digest(run / 'stats.txt'),
                config_sha256=digest(run / 'config.json'))


def reward(value, reference, scale, bandwidth_penalty=True, weights=(.35, .25, .20, .20)):
    if bandwidth_penalty and (value[2] > 1.05 * reference[2] or
                              value[3] > 1.05 * reference[3]):
        return -1.0
    clip = lambda x: min(1, max(-1, x))
    bw = lambda j: clip(1 - value[j] / reference[j]) if reference[j] else 0
    return clip(weights[0] * clip((reference[0] - value[0]) / scale[0]) +
                weights[1] * clip((reference[1] - value[1]) / scale[1]) +
                weights[2] * bw(2) + weights[3] * bw(3))


def ipc_reward(ipc, reference_ipc, value, reference, penalty=.05):
    if not (math.isfinite(ipc) and ipc >= 0 and math.isfinite(reference_ipc) and
            reference_ipc > 0 and math.isfinite(penalty) and penalty >= 0):
        raise ValueError('invalid IPC objective parameters')
    violation = any(value[j] > 1.05 * reference[j] for j in (2, 3))
    return min(1, max(-1, ipc / reference_ipc - 1 - (penalty if violation else 0)))
