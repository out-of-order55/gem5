#!/usr/bin/env python3
"""Validate bounded FS runs with PDIP instantiated only on measurement core 1."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '03_diagnostics'))
from analyze_pdip_e2dv_matched import differences
from h2dv_ducb_metrics import digest, read_metrics
from run_pdip_e2dv_matrix import backing_bytes
from common import stats_blocks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--warmup-insts', type=int, required=True)
    parser.add_argument('--measurement-insts', type=int, required=True)
    a = parser.parse_args()
    checks, configs = [], {}
    commands = json.loads((a.root / 'commands.json').read_text())
    assert {r['arm'] for r in commands} == {
        *(f'S256W{w}' for w in (4, 6, 8, 12, 16, 18)), 'L1-only', 'Base-PDIP'}
    for row in commands:
        run = Path(row['run'])
        assert json.loads((run / 'exit-status.json').read_text())['complete']
        assert (run / 'gem5.log').read_text().count('end of SimPoint interval') == 1
        cfg = json.loads((run / 'config.json').read_text())
        h = cfg['board']['cache_hierarchy']; configs[row['arm']] = cfg
        assert not h.get('h2dv_bandit') and not h.get('mmucaches') and not h.get('mmubuses')
        blocks = stats_blocks(run / 'stats.txt'); assert len(blocks) == 2
        children = h['l1icaches'][1]['prefetcher']['prefetchers']
        assert [p['type'] for p in children] == ['FetchDirectedPrefetcher', 'PriorityDirectedPrefetcher']
        p = children[1]
        for i in (0, 2):
            assert [p['type'] for p in h['l1icaches'][i]['prefetcher']['prefetchers']] == ['FetchDirectedPrefetcher']
            q = h['l2caches'][i]['path'] + '.pdipMetadata.'
            for s in blocks:
                for key in ('reservedBytes', 'reads', 'writes', 'bytes',
                            'transactionsStarted', 'transactionsCompleted'):
                    assert s[q + key] == 0, (row['arm'], i, key)
        q = h['l2caches'][1]['path'] + '.pdipMetadata.'
        expected = 0
        if row['arm'] == 'Base-PDIP':
            assert not p['source_virtualization'] and not p['e2dv_enabled']
            assert p['event_trigger_training'] and not p['buffered_trigger_training']
            assert (p['table_sets'], p['table_assoc'], p['tag_bits'], p['training_probability']) == (512, 8, 10, 25)
            assert not h.get('pdip_metadata_controls')
            assert all(s[q + 'reservedBytes'] == s[q + 'reads'] == s[q + 'writes'] == 0 for s in blocks)
        else:
            read_metrics(run, a.warmup_insts, a.measurement_insts)
            assert p['source_virtualization'] and (p['local_entries'], p['local_assoc']) == (256, 8)
            if row['arm'] != 'L1-only':
                ways = int(row['arm'].split('W')[1])
                expected = backing_bytes(256, ways, True)
                assert (p['e2dv_sets'], p['e2dv_ways']) == (256, ways)
                assert all(s[q + 'capacityRecords'] == 256 * ways for s in blocks)
                assert blocks[-1][q + 'reads'] > 0
            else:
                assert all(s[q + 'reads'] == s[q + 'writes'] == s[q + 'bytes'] == 0 for s in blocks)
            assert all(s[q + 'reservedBytes'] == expected for s in blocks)
            controls = h.get('pdip_metadata_controls', []); assert len(controls) == 1
            assert controls[0]['pdip'] == p['path'] and controls[0]['pio_addr'] == 0x100000001000
        for key in ('tableLookups', 'trainingEvents'):
            assert blocks[-1][p['path'] + '.' + key] > 0
        core = cfg['board']['processor']['cores'][1]['core']['path']
        for s, target in zip(blocks, (a.warmup_insts, a.measurement_insts)):
            assert target <= s[core + '.thread_0.numInsts'] <= target + 12
        checks.append(dict(arm=row['arm'], core1_reserved_bytes=expected,
            other_cores='FDIP only; no PDIP; zero metadata activity',
            core1_metadata_reads=blocks[-1][q + 'reads'], core1_metadata_writes=blocks[-1][q + 'writes'],
            stats_sha256=digest(run / 'stats.txt'), config_sha256=digest(run / 'config.json')))
    interrupt_peer = re.compile(r'\.board\.processor\.cores\[[012]\]\.core\.interrupts\[0\]\.(pio|int_responder)\.peer')
    for arm, cfg in configs.items():
        for path, before, after in differences(configs['S256W12'], cfg):
            if interrupt_peer.fullmatch(path):
                # Removing the metadata MMIO device renumbers interrupt ports.
                assert before.startswith('board.cache_hierarchy.membus.mem_side_ports[')
                assert after.startswith('board.cache_hierarchy.membus.mem_side_ports[')
                continue
            assert path == '.board.readfile' or any(part in path for part in (
                '.l1icaches[1].prefetcher.prefetchers[1].',
                '.pdip_metadata_controls', '.membus.mem_side_ports')), (arm, path)
    result = dict(passed=True, completed=len(checks), total=8,
        warmup=a.warmup_insts, measurement=a.measurement_insts, checks=checks,
        command_argv=sys.argv,
        scope='Short configuration and core-isolation validation; not a formal performance experiment',
        limitations='Core1 backing reads exercised; backing writes may remain zero in the short interval')
    (a.root / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
