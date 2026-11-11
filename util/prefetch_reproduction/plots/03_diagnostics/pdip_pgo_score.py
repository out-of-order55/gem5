#!/usr/bin/env python3
"""Rank masked max-HBE candidates from aggregate counters, without a trace.

Benefit uses class-mean retired high-cost FEC decode stalls. Cost uses sampled
LRU capacity misses times observed CPU demand L2 miss-minus-hit service latency.
Both are estimates on the profiling access stream, not predicted exact IPC.
"""
import argparse
import csv
import json
import math
from pathlib import Path


def stats_blocks(path):
    blocks, block = [], None
    for line in Path(path).read_text().splitlines():
        if 'Begin Simulation Statistics' in line:
            block = {}
        elif 'End Simulation Statistics' in line and block is not None:
            blocks.append(block)
            block = None
        elif block is not None:
            fields = line.split()
            if len(fields) > 1:
                try:
                    block[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    if not blocks:
        raise ValueError(f'No complete stats block: {path}')
    return blocks


def profile_from_stats(stats, prefix):
    def scalar(name):
        value = stats[prefix + '.' + name]
        if not math.isfinite(value) or value < 0:
            raise ValueError(f'Invalid PGO counter {name}: {value}')
        return value

    def vector(name, count):
        return [scalar(f'{name}::{i}') for i in range(count)]

    if scalar('schemaVersion') != 1:
        raise ValueError('Unsupported PGO counter ABI')
    count = len([key for key in stats if key.startswith(prefix + '.candidateBytes::')
                 and key.rsplit('::', 1)[-1].isdigit()])
    samples = int(scalar('sampleSetCount'))
    return dict(schema=1, physical_sets=int(scalar('physicalSetCount')),
                physical_ways=int(scalar('physicalWayCount')),
                sample_sets=samples, cpu_period=scalar('cpuClockPeriod'),
                scale=scalar('sampleScale'), retired_useful=scalar('retiredUseful'),
                unknown_useful=scalar('unknownUseful'), unknown_fec=scalar('unknownFec'),
                timely_evidence=scalar('timelyEvidence'),
                sampled_references=scalar('sampledReferences'),
                sampled_cold=scalar('sampledColdMisses'),
                bytes=vector('candidateBytes', count), sets=vector('candidateSets', count),
                ways=vector('candidateWays', count), useful_hit=vector('usefulHit', count),
                useful_miss=vector('usefulMiss', count), fec_count=vector('fecCount', 2),
                fec_cycles=vector('fecStallCycles', 2), hit_count=vector('hitCount', 2),
                hit_ticks=vector('hitTicks', 2), miss_count=vector('missCount', 2),
                miss_ticks=vector('missTicks', 2), physical=vector('samplePhysicalSets', samples),
                depth=[vector('depthInst', samples * 16), vector('depthData', samples * 16)])


def profile_from_bank(words):
    """The same input may be captured by privileged MMIO reads on hardware.

    +32 selects a 64-bit word, +40 reads it, +48=1 freezes all counters.
    Header[0:16], candidates[bytes,sets,ways,usefulHit,usefulMiss], then
    samples[physicalSet,instDepth1..16,dataDepth1..16], then two latency
    tuples[hitCount,hitTicks,missCount,missTicks].
    """
    if len(words) < 16 or words[0] != 1:
        raise ValueError('Unsupported or incomplete PGO bank')
    count, samples = int(words[1]), int(words[2])
    if len(words) != 16 + 5 * count + 33 * samples + 8:
        raise ValueError('Wrong PGO bank length')
    columns = list(zip(*(words[16 + 5*i:21 + 5*i] for i in range(count))))
    base = 16 + 5 * count
    physical, depth = [], [[], []]
    for i in range(samples):
        row = words[base + 33*i:base + 33*(i+1)]
        physical.append(row[0])
        depth[0].extend(row[1:17])
        depth[1].extend(row[17:33])
    latency = words[base + 33 * samples:]
    return dict(schema=1, physical_sets=words[3], physical_ways=words[4],
                sample_sets=samples, cpu_period=words[5], scale=words[6],
                retired_useful=words[7], unknown_useful=words[8], unknown_fec=words[9],
                fec_count=[words[10], words[12]], fec_cycles=[words[11], words[13]],
                timely_evidence=words[14], sampled_references=words[15],
                bytes=list(columns[0]), sets=list(columns[1]), ways=list(columns[2]),
                useful_hit=list(columns[3]), useful_miss=list(columns[4]),
                physical=physical, depth=depth,
                hit_count=latency[0::4], hit_ticks=latency[1::4],
                miss_count=latency[2::4], miss_ticks=latency[3::4])


def validate_use_closure(profile, stats, prefetcher):
    """PGO counts first uses in this epoch, including warmup-originated supply.

    MetricsV2 separates these uses by the prefetch's acceptance epoch. PGO's
    demand/retirement epoch counters must therefore include carryInTimely in
    their upper bound. This does not change either counter's semantics.
    """
    prefix = prefetcher + '.prefetchMetricsV2.'
    current = stats[prefix + 'timelyUseful']
    carry = stats[prefix + 'carryInTimely']
    retired, evidence = profile['retired_useful'], profile['timely_evidence']
    if not 0 <= retired <= evidence <= current + carry:
        raise ValueError(
            f'{prefetcher}: PGO use closure failed: retired={retired}, '
            f'evidence={evidence}, timelyUseful={current}, carryInTimely={carry}; '
            'require 0 <= retired <= evidence <= timelyUseful + carryInTimely')


def score(profile, penalty_weight=1.0):
    p = profile
    assert p['physical_ways'] == 16 and p['cpu_period'] > 0
    assert p['scale'] * p['sample_sets'] == p['physical_sets']
    assert len(set(p['physical'])) == p['sample_sets']
    assert p['retired_useful'] <= p['timely_evidence']
    assert p['unknown_useful'] <= p['retired_useful']
    assert math.isfinite(penalty_weight) and penalty_weight >= 0
    rows = []
    for c, (size, sets, ways) in enumerate(zip(p['bytes'], p['sets'], p['ways'])):
        size, sets, ways = int(size), int(sets), int(ways)
        assert sets == size // (10 * ways)
        uses = [p['useful_hit'][c], p['useful_miss'][c]]
        assert sum(uses) <= p['retired_useful'] - p['unknown_useful']
        missing, benefit = [], 0.0
        for k in range(2):
            if uses[k] and not p['fec_count'][k]:
                missing.append(f'no FEC calibration for service class {k}')
            elif p['fec_count'][k]:
                benefit += uses[k] * p['fec_cycles'][k] / p['fec_count'][k]
        extra, cost = [], 0.0
        for k in range(2):
            tail = 0
            for i, physical in enumerate(p['physical']):
                lines = size // 64
                reserved = lines // p['physical_sets'] + (physical < lines % p['physical_sets'])
                assert reserved < 16
                tail += sum(p['depth'][k][i*16 + 16-reserved:(i+1)*16])
            misses = tail * p['scale']
            extra.append(misses)
            if misses:
                if not p['hit_count'][k] or not p['miss_count'][k]:
                    missing.append(f'no demand latency calibration for class {k}')
                else:
                    delta = (p['miss_ticks'][k] / p['miss_count'][k] -
                             p['hit_ticks'][k] / p['hit_count'][k]) / p['cpu_period']
                    if delta < 0:
                        missing.append(f'negative miss-minus-hit latency for class {k}')
                    else:
                        cost += misses * delta
        valid = not missing
        rows.append(dict(candidate=c, kib=size/1024, bytes=size, sets=sets, ways=ways,
                         useful_l2_hit=uses[0], useful_l2_miss=uses[1],
                         estimated_benefit_cycles=benefit,
                         estimated_extra_inst_misses=extra[0], estimated_extra_data_misses=extra[1],
                         estimated_l2_cost_cycles=cost,
                         score_cycles=benefit-penalty_weight*cost if valid else None,
                         valid=valid, missing='; '.join(missing)))
    valid = sorted((r for r in rows if r['valid']),
                   key=lambda r: (-r['score_cycles'], r['bytes'], r['ways']))
    for rank, row in enumerate(valid, 1):
        row['rank'] = rank
    for row in rows:
        row.setdefault('rank', None)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--stats', type=Path)
    source.add_argument('--bank', type=Path, help='JSON array of MMIO 64-bit words')
    parser.add_argument('--prefix', help='Exact target L2 pdipPgo stats object')
    parser.add_argument('--block', type=int, default=-1, help='Complete stats block index; default last')
    parser.add_argument('--penalty-weight', type=float, default=1.0)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if args.stats:
        if not args.prefix:
            parser.error('--stats requires --prefix to select the intended L2 instance')
        profile = profile_from_stats(stats_blocks(args.stats)[args.block], args.prefix)
    else:
        profile = profile_from_bank(json.loads(args.bank.read_text()))
    rows = score(profile, args.penalty_weight)
    args.out.mkdir(parents=True, exist_ok=False)
    with (args.out/'scores.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    # An uncalibrated candidate cannot be silently dropped from the search.
    best = next((r for r in rows if r['rank'] == 1), None) if all(r['valid'] for r in rows) else None
    result = dict(selected=best, candidates=len(rows), penalty_weight=args.penalty_weight,
                  unknown_useful=profile['unknown_useful'], unknown_fec=profile['unknown_fec'],
                  limits=['Mask-based attribution on the max-table stream.',
                          'Class-average FEC benefit and L2 service latency estimates; no exact IPC claim.',
                          'Sampled functional LRU capacity model; no candidate timing replay or metadata queue cost.',
                          'No division by 25%: actual prefetched uses already reflect training sampling.'])
    (args.out/'selection.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))
    if best is None:
        raise SystemExit('Insufficient calibration; no valid configuration selected')


if __name__ == '__main__':
    main()
