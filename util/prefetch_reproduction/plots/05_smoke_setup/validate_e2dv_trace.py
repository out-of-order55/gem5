#!/usr/bin/env python3
"""Replay E2DV metadata transactions against physical slots across reconfiguration.

Uses the emitted production trace to independently check short tags, NRU,
in-place full-block retention, tail invalidation and read payloads. No workload
IPC or hypothetical prefetch benefit is inferred from this replay.
"""
import argparse
import collections
import csv
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trace', required=True, type=Path)
    parser.add_argument('--stats', required=True, type=Path)
    parser.add_argument('--physical-sets', required=True, type=int)
    parser.add_argument('--mapping', choices=['stride', 'bit-reverse'], required=True)
    parser.add_argument('--shared-tail', action='store_true')
    parser.add_argument('--allow-cold-only', action='store_true',
                        help='Allow local-table runs with no backing evictions/hits')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    physical = args.physical_sets
    assert physical > 0 and physical & (physical - 1) == 0
    width = physical.bit_length() - 1
    state = {}
    sets = ways = active = 0
    events = collections.Counter()
    phases = collections.defaultdict(collections.Counter)

    def location(s, w):
        if args.shared_tail and w >= ways // 6 * 6:
            tail = s * (ways % 6) + w % 6
            return tail // 6 * (physical // sets), ways // 6, tail % 6
        p = (int(f'{s:0{width}b}'[::-1], 2)
             if args.mapping == 'bit-reverse' else s * (physical // sets))
        return p, w // 6, w % 6

    def tag(source):
        x = source >> 6
        x = ((x ^ (x >> 30)) * 0xbf58476d1ce4e5b9) & ((1 << 64) - 1)
        x = ((x ^ (x >> 27)) * 0x94d049bb133111eb) & ((1 << 64) - 1)
        return (x ^ (x >> 31)) & 1023

    def count(row):
        return ((row & 1) << 2) | ((row >> 78) & 3)

    with args.trace.open() as stream:
        for row in csv.DictReader(stream):
            event = row['event']
            if event == 'resize':
                new_bytes, new_ways = int(row['bytes']), int(row['ways'])
                candidates = []
                for k in range(width + 1):
                    s = 1 << k
                    lines = (s * (new_ways // 6) + (s * (new_ways % 6) + 5) // 6
                             if args.shared_tail else s * ((new_ways + 5) // 6))
                    if lines * 64 == new_bytes:
                        candidates.append(s)
                if not new_bytes:
                    state.clear()
                    active = 0
                    continue
                assert len(candidates) == 1, (row, candidates)
                new_sets = candidates[0]
                if args.mapping == 'stride' or not active or new_sets > sets:
                    state.clear()
                elif (new_sets, new_ways) != (sets, ways):
                    state = {key: value for key, value in state.items()
                             if key[0] % (physical // new_sets) == 0 and
                             key[1] < min(ways // 6, new_ways // 6)}
                sets, ways, active = new_sets, new_ways, new_bytes
                events['resizes'] += 1
                continue
            if event != 'access':
                continue
            assert (int(row['bytes']), int(row['ways'])) == (active, ways)
            s = (int(row['source']) >> 6) % sets
            expected_tag = tag(int(row['source']))
            coords = [location(s, w) for w in range(ways)]
            records = [state.get(key, 0) for key in coords]
            hits = [w for w, value in enumerate(records)
                    if count(value) and (value >> 2) & 1023 == expected_tag]
            hit = hits[0] if hits else None
            assert int(row['hit']) == bool(hits), ('hit mismatch', row)
            phase = phases[f'S{sets}W{ways}']
            phase['hits' if hits else 'misses'] += 1
            if int(row['write']):
                incoming = int.from_bytes(bytes.fromhex(row['payload']), 'little')
                if count(incoming) or hits:
                    victim = hit
                    if victim is None:
                        victim = next((w for w, value in enumerate(records)
                                       if not count(value)), None)
                    if victim is None:
                        victim = next((w for w, value in enumerate(records)
                                       if value & 2), None)
                    if victim is None:
                        for key in coords:
                            state[key] = state.get(key, 0) | 2
                        victim = 0
                    incoming = (incoming & ~((1023 << 2) | 2)) | expected_tag << 2
                    state[coords[victim]] = incoming
                events['writes'] += 1
                phase['writes'] += 1
            else:
                if hits:
                    state[coords[hit]] = records[hit] & ~2
                    payload = int.from_bytes(bytes.fromhex(row['payload']), 'little')
                    assert state[coords[hit]] == payload, ('payload mismatch', row)
                else:
                    assert not row['payload']
                events['reads'] += 1
                phase['reads'] += 1

    blocks = args.stats.read_text().split('---------- Begin Simulation Statistics ----------')
    stats = {}
    for line in blocks[-1].splitlines():
        fields = line.split()
        if len(fields) >= 2:
            try:
                stats[fields[0]] = float(fields[1])
            except ValueError:
                pass
    prefix = 'system.l2.pdipMetadata.'
    assert stats[prefix + 'reads'] == events['reads']
    assert stats[prefix + 'writes'] == events['writes']
    assert stats[prefix + 'hits'] + stats[prefix + 'misses'] == events['reads']
    assert stats[prefix + 'transactionsStarted'] == stats[prefix + 'transactionsCompleted']
    assert stats[prefix + 'transactionsCompleted'] == events['reads'] + events['writes']
    assert stats[prefix + 'bytes'] == 64 * (
        stats[prefix + 'dataReadLines'] + stats[prefix + 'dataWriteLines'])
    assert stats[prefix + 'reservedBytes'] == active
    assert stats[prefix + 'capacityRecords'] == (sets * ways if active else 0)
    if not args.allow_cold_only:
        assert events['writes'] and stats[prefix + 'hits']
    result = dict(passed=True, events=dict(events),
                  phases={k: dict(v) for k, v in phases.items()},
                  final=dict(sets=sets, ways=ways, bytes=active))
    args.out.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
