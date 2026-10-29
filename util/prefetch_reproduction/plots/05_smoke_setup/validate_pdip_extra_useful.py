#!/usr/bin/env python3
"""Validate actual PDIP instances, overflow admission and useful2 conservation."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import common


def objects(node):
    if isinstance(node, dict):
        if node.get('type') == 'PriorityDirectedPrefetcher':
            yield node
        for child in node.values():
            yield from objects(child)
    elif isinstance(node, list):
        for child in node:
            yield from objects(child)


def validate(run):
    blocks = common.stats_blocks(run / 'stats.txt')
    assert blocks, 'missing stats'
    result = []
    for pf in objects(json.loads((run / 'config.json').read_text())):
        prefix = pf['path'] + '.'
        for index, block in enumerate(blocks):
            get = lambda key: int(block[prefix + 'overflowExtra' + key])
            selected = int(block[prefix + 'targetAddressOverflowsVaSelected'])
            if pf['overflow_extra_entries']:
                assert selected == sum(get(k) for k in ['Accepted', 'Updated', 'Evicted', 'Deferred'])
            version = int(block.get(prefix + 'overflowExtraFeedbackVersion', 1))
            replacement = int(block.get(prefix + 'overflowExtraReplacementVersion', 0))
            initial = get('InitialUseful') if replacement else 0
            stale = get('UsefulStale') if version >= 2 else 0
            assert get('FetchMatches') == get('UsefulIncrements') + get('UsefulSaturated') + stale
            assert get('UsefulAtDump') == (get('UsefulAtReset') +
                initial * (get('Accepted') + get('Evicted')) +
                get('UsefulIncrements') - get('Aged'))
            if replacement == 1:
                assert initial == 2
                assert pf.get("overflow_extra_policy", "useful2") == "useful2"
                assert get('IssuedRequests') == get('SelectedTouches') + get('IssuedStale')
                assert get('IssuedRequests') <= int(block[prefix + 'prefetchMetricsV2.accepted'])
            elif replacement == 2:
                assert pf['overflow_extra_policy'] == 'original' and initial == 0
                assert all(get(k) == 0 for k in ['SelectedTouches', 'IssuedStale',
                    'Aged', 'Deferred', 'FetchMatches', 'UsefulIncrements',
                    'UsefulSaturated', 'UsefulStale', 'UsefulAtReset', 'UsefulAtDump'])
                assert get('IssuedRequests') <= int(block[prefix + 'prefetchMetricsV2.accepted'])
            else:
                assert replacement == 0
                assert get('SelectedTouches') == get('Candidates')
            assert get('Hits') <= get('Lookups')
            assert get('Candidates') <= pf['targets_per_entry'] * get('Hits')
            assert get('CapacityAtDump') == pf['overflow_extra_entries']
            assert get('EntriesAtDump') <= get('CapacityAtDump')
            assert 0 <= get('UsefulAtDump') <= 3 * get('EntriesAtDump')
            if not pf['overflow_extra_entries']:
                assert all(get(k) == 0 for k in ['FetchMatches', 'UsefulIncrements', 'UsefulSaturated', 'Aged', 'Deferred', 'SelectedTouches'])
                if replacement:
                    assert get('IssuedRequests') == get('IssuedStale') == 0
            row = dict(object=pf['path'], block=index, selected=selected,
                       ReplacementVersion=replacement, InitialUseful=initial,
                       IssuedRequests=get('IssuedRequests') if replacement else None,
                       IssuedStale=get('IssuedStale') if replacement else None,
                       FeedbackVersion=version, UsefulStale=stale,
                       **{k: get(k) for k in ['Accepted', 'Updated', 'Evicted', 'Deferred',
                           'FetchMatches', 'UsefulIncrements', 'UsefulSaturated',
                           'Aged', 'UsefulAtReset', 'UsefulAtDump', 'SelectedTouches']})
            result.append(row)
        if pf.get('pdip_debug_db'):
            db = Path(pf['pdip_debug_db'])
            with sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True) as con:
                assert con.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
                count, selected = con.execute('SELECT count(*),coalesce(sum(selected),0) FROM pdip_target_overflow_events WHERE object=?', (pf['path'],)).fetchone()
                assert count == int(blocks[-1][prefix + 'targetAddressOverflowDbRows'])
                assert count == int(blocks[-1][prefix + 'targetAddressOverflows'])
                assert selected == int(blocks[-1][prefix + 'targetAddressOverflowsVaSelected'])
    assert result, 'no configured PDIP instance found'
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    parser.add_argument('--expect-activity', action='store_true')
    parser.add_argument('--expect-protection', action='store_true')
    parser.add_argument('--expect-request-attribution', action='store_true')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    rows = validate(args.run_dir)
    if args.expect_request_attribution:
        assert all(x['FeedbackVersion'] == 2 for x in rows)
    if args.expect_activity:
        assert any(x['UsefulIncrements'] > 0 and x['SelectedTouches'] > 0 for x in rows)
    if args.expect_protection:
        assert any(x['Aged'] > 0 and x['Deferred'] > 0 for x in rows)
    report = dict(passed=True, rows=rows)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
