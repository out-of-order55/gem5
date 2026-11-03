#!/usr/bin/env python3
"""Ordered L2 backing replay. Fixed-stream locality evidence, never an IPC model."""
import argparse
from collections import Counter, OrderedDict
import csv
import json
from pathlib import Path

FIELDS = ('accesses writes reads write_hits read_hits read_misses evictions '
          'reference_read_hits lost_reference_hits gained_reference_misses '
          'reference_content_matches reference_content_mismatches').split()


def empty_counts():
    return Counter({k: 0 for k in FIELDS})


class Table:
    def __init__(self, size, ways):
        self.capacity = size // 10 // ways * ways
        if self.capacity < ways:
            raise ValueError('capacity smaller than ways')
        self.ways = ways
        self.sets = [OrderedDict() for _ in range(self.capacity // ways)]
        self.resident = 0

    def access(self, key, hashed, write, payload):
        entries = self.sets[hashed % len(self.sets)]
        hit = key in entries
        old = entries.get(key)
        evicted = False
        if write:
            if not hit and len(entries) == self.ways:
                entries.popitem(last=False)
                evicted = True
            if not hit and not evicted:
                self.resident += 1
            entries[key] = payload
        if hit or write:
            entries.move_to_end(key)
        return hit, old, evicted


def replay(trace, geometries, event_window=100000):
    tables = {g: Table(*g) for g in geometries}
    totals, windows = {}, {}
    distinct, window_distinct = {}, {}
    epoch, accesses, previous_seq = 0, 0, 0
    actual = None
    with Path(trace).open() as stream:
        for row in csv.DictReader(stream):
            seq = int(row['sequence'])
            if seq != previous_seq + 1:
                raise ValueError('trace sequence gap')
            previous_seq = seq
            event = row['event']
            if event == 'resize':
                tables = {g: Table(*g) for g in geometries}
                actual = Table(int(row['bytes']), int(row['ways'])) if int(row['bytes']) else None
                continue
            if event == 'reset':
                epoch += 1
                accesses = 0
                continue
            if event == 'dump':
                for g in geometries:
                    counts = totals.setdefault((epoch, g), empty_counts())
                    counts['resident_at_end'] = tables[g].resident
                    counts['resident_peak'] = max(counts.get('resident_peak', 0), tables[g].resident)
                continue
            if event != 'access':
                continue
            if actual is None:
                raise ValueError('access without initialized backing')
            key = tuple(int(row[k]) for k in ('source', 'address_space', 'context', 'secure'))
            hashed, write, observed = int(row['hash']), int(row['write']), int(row['hit'])
            payload = row['payload']
            if (write or observed) and len(payload) != 20:
                raise ValueError('incomplete encoded payload')
            hit, old, _ = actual.access(key, hashed, write, payload)
            if hit != bool(observed) or (not write and hit and old != payload):
                raise ValueError(f'actual geometry replay mismatch at {seq}')
            window = accesses // event_window
            accesses += 1
            distinct.setdefault((epoch, write), set()).add(key)
            window_distinct.setdefault((epoch, window, write), set()).add(key)
            for g, table in tables.items():
                h, content, evicted = table.access(key, hashed, write, payload)
                delta = Counter(accesses=1, writes=write, reads=1-write,
                                write_hits=int(write and h), read_hits=int(not write and h),
                                read_misses=int(not write and not h), evictions=int(evicted),
                                reference_read_hits=int(not write and observed),
                                lost_reference_hits=int(not write and observed and not h),
                                gained_reference_misses=int(not write and not observed and h),
                                reference_content_matches=int(not write and observed and h and content == payload),
                                reference_content_mismatches=int(not write and observed and h and content != payload))
                totals.setdefault((epoch, g), empty_counts()).update(delta)
                windows.setdefault((epoch, window, g), empty_counts()).update(delta)
                for counts in (totals[epoch, g], windows[epoch, window, g]):
                    counts['resident_at_end'] = table.resident
                    counts['resident_peak'] = max(counts.get('resident_peak', 0), table.resident)
    rows, phases = [], []
    for (e, g), counts in sorted(totals.items()):
        rows.append(dict(epoch=e, bytes=g[0], ways=g[1], entries=Table(*g).capacity,
            unique_read_keys=len(distinct.get((e, 0), ())),
            unique_write_keys=len(distinct.get((e, 1), ())), **counts))
    for (e, w, g), counts in sorted(windows.items()):
        phases.append(dict(epoch=e, metadata_event_window=w, bytes=g[0], ways=g[1],
            unique_read_keys=len(window_distinct.get((e,w,0), ())),
            unique_write_keys=len(window_distinct.get((e,w,1), ())), **counts))
    return rows, phases


def write_csv(path, rows):
    if not rows:
        raise ValueError('no data')
    with Path(path).open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--trace', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--sizes-kib', type=int, nargs='+', default=[4, 8, 16, 24, 32, 40])
    p.add_argument('--ways', type=int, nargs='+', default=[4, 8, 16, 32])
    p.add_argument('--event-window', type=int, default=100000)
    p.add_argument('--fully-associative', action='store_true', help='Also replay a one-set model per size; diagnostic only.')
    a = p.parse_args()
    if min(a.sizes_kib + a.ways + [a.event_window]) <= 0:
        p.error('positive sizes, ways and window required')
    geometries = [(s*1024, w) for s in a.sizes_kib for w in a.ways]
    if a.fully_associative:
        geometries += [(s*1024, s*1024//10) for s in a.sizes_kib]
    rows, phases = replay(a.trace, geometries, a.event_window)
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out/'capacity.csv', rows)
    write_csv(a.out/'windows.csv', phases)
    (a.out/'scope.json').write_text(json.dumps(dict(
        actual_geometry_replay_verified=True,
        windows='100000 L2 metadata accesses by default; NOT instruction windows',
        limits='Fixed reference read/write stream; no alternative training, useful-prefetch or IPC prediction. Read misses never allocate; read hits and writes update LRU. Warmup/reset preserves residents. Reconfiguration clears backing.'), indent=2)+'\n')


if __name__ == '__main__':
    main()
