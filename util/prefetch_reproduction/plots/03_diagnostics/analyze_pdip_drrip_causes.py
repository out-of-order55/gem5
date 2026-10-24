#!/usr/bin/env python3
"""Export per-workload DRRIP evidence after full matrix acceptance.

Historical LRU results, when supplied, are context only. Their binary and
source identities are recorded; they are never used as a controlled baseline.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

from analyze_pdip_virtual_pair import require, stats_blocks


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def csv_rows(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def save_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--historical-root', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    out = root / 'analysis'
    accepted = json.loads((out / 'validation.json').read_text())
    require(accepted['accepted'] == accepted['total'] == 22, 'accept all 22 runs first')
    require(json.loads((out / 'replacement-validation.json').read_text())['passed'],
            'DRRIP acceptance missing')
    require(sha256(root / 'binary/gem5.fast') == accepted['binary_sha256'], 'binary changed')
    for rel, expected in json.loads((root / 'validation/input-sha256.json').read_text()).items():
        require(sha256(root / rel) == expected, 'frozen input changed: ' + rel)
    manifest = json.loads((root / 'manifest.json').read_text())
    replacement, cache, speedup = {}, {}, {}
    for name, target in [('replacement.csv', replacement), ('cache-prefetch.csv', cache)]:
        for row in csv_rows(out / name):
            target[(row['workload'], row['arm'])] = row
    for row in csv_rows(out / 'speedup.csv'):
        speedup[row['workload']] = row
    metadata = {r['workload']: r for r in csv_rows(out / 'metadata-details.csv')}
    extra, raw_hashes = {}, {}
    fields = ['tableEntriesResidentAtDump', 'tableEntryCapacityAtDump', 'trainingEvents',
              'droppedCacheSnoop', 'droppedMSHR', 'droppedQueue', 'targetTranslationFailures']
    vfields = ['localReplacements', 'dirtyEvictions', 'negativeHits', 'lookupDropped',
               'retryAtReset', 'retryEnqueued', 'retryDequeued', 'retryAtDump']
    run_rows = []
    for entry in manifest['runs']:
        run = Path(entry['run_output'])
        config = json.loads((run / 'config.json').read_text())['board']
        hierarchy = config['cache_hierarchy']
        pf = hierarchy['l1icaches'][1]['prefetcher']['prefetchers'][1]['path']
        blocks = stats_blocks(run / 'stats.txt')
        final = blocks[-1]
        row = dict(workload=entry['workload'], arm=entry['arm'])
        row.update({field: int(final[pf + '.' + field]) for field in fields})
        row.update({field: int(final[pf + '.virtualMetadata.' + field]) for field in vfields})
        mp = hierarchy['l2caches'][1]['path'] + '.pdipMetadata.writes'
        row['warmup_metadata_writes'] = int(blocks[0][mp])
        row['roi_metadata_writes'] = int(final[mp])
        extra[(entry['workload'], entry['arm'])] = row
        run_rows.append(row)
        raw_hashes[str(run / 'stats.txt')] = sha256(run / 'stats.txt')
    rows = []
    for entry in manifest['workloads']:
        workload = entry['workload']
        row = dict(workload=workload, sid=entry['sid'],
                   ipc_change_pct=float(speedup[workload]['change_percent']))
        for arm, suffix in [('pdip', 'base'), ('virtual-pdip', 'virtual')]:
            rep, c = replacement[(workload, arm)], cache[(workload, arm)]
            row['ipc_' + suffix] = float(speedup[workload]['base_ipc' if suffix == 'base' else 'virtual_ipc'])
            row['l2_misses_' + suffix] = int(rep['demandMisses::total'])
            row['brrip_dispatch_pct_' + suffix] = 100 * int(rep['selectedA']) / (int(rep['selectedA']) + int(rep['selectedB']))
            for key in ['l1i_misses', 'l1i_wait_cycles', 'icache_stall_cycles', 'l2_inst_misses',
                        'l2_data_misses', 'pdip_accepted', 'pdip_timelyUseful', 'all_accepted', 'all_timelyUseful']:
                row[key + '_' + suffix] = float(c[key])
        for key in ['l2_misses', 'l1i_misses', 'l1i_wait_cycles', 'icache_stall_cycles',
                    'l2_inst_misses', 'l2_data_misses', 'pdip_accepted', 'pdip_timelyUseful', 'all_timelyUseful']:
            row[key + '_delta'] = row[key + '_virtual'] - row[key + '_base']
            row[key + '_change_pct'] = 100 * (row[key + '_virtual'] / row[key + '_base'] - 1)
        for key, value in metadata[workload].items():
            if key != 'workload':
                row['metadata_' + key] = float(value)
        rows.append(row)
    save_csv(out / 'cause-evidence.csv', rows)
    save_csv(out / 'training-path.csv', run_rows)
    provenance = dict(accepted=22, binary_sha256=accepted['binary_sha256'], stats_sha256=raw_hashes,
                      analyzer_sha256=sha256(Path(__file__).resolve()),
                      limits='Joint configuration comparison. L2 demandMisses includes upstream prefetch ReadReq. '
                             'Waits and stalls overlap other work; they cannot be added as recoverable cycles. '
                             'Metadata misses are record absence, not DRAM misses. No capacity event DB in this run.')
    if args.historical_root:
        old = args.historical_root.resolve()
        valid = json.loads((old / 'analysis/validation.json').read_text())
        require(valid['accepted'] == valid['total'] == 22, 'historical experiment incomplete')
        require(sha256(old / 'binary/gem5.fast') == valid['binary_sha256'], 'historical binary changed')
        old_rows = {r['workload']: r for r in csv_rows(old / 'analysis/speedup.csv')}
        require(set(old_rows) == set(speedup), 'historical scope differs')
        context = [dict(workload=w, historical_lru_gap_pct=float(old_rows[w]['change_percent']),
                        current_drrip_gap_pct=float(speedup[w]['change_percent']),
                        controlled_policy_effect=False) for w in speedup]
        save_csv(out / 'historical-lru-context.csv', context)
        old_source = json.loads((old / 'source-evidence/source-sha256.json').read_text())
        current_source = json.loads((root / 'source-evidence/source-sha256.json').read_text())
        changed = [name for name in sorted(old_source.keys() & current_source.keys())
                   if old_source[name] != current_source[name]]
        provenance['historical'] = dict(root=str(old), binary_sha256=valid['binary_sha256'],
            changed_common_source_files=changed, same_binary=False,
            controlled_policy_effect=False,
            warning='Different binaries and PDIP/metadata source; historical gaps cannot isolate LRU versus DRRIP.')
    (out / 'cause-provenance.json').write_text(json.dumps(provenance, indent=2) + '\n')
    print(json.dumps(dict(accepted=22, workloads=len(rows), outputs=['cause-evidence.csv',
                     'training-path.csv', 'cause-provenance.json'], historical_context=bool(args.historical_root))))


if __name__ == '__main__':
    main()
