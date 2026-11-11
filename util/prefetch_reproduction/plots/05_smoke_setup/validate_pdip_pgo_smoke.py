#!/usr/bin/env python3
"""Close the configured HBE PGO counter bank against stats and event counts."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'03_diagnostics'))
from pdip_pgo_score import profile_from_bank, profile_from_stats, score, stats_blocks


def validate(run):
    config = json.loads((run/'config.json').read_text())['system']
    pf = config['cpu']['icache']['prefetcher']['prefetchers'][1]
    assert pf['pgo_enabled'] and pf['source_virtualization']
    assert pf['local_entries'] == pf['overflow_extra_entries'] == 0
    assert pf['backing_size'] == 327680 and config['l2']['pdip_metadata_assoc'] == 16
    assert pf['training_probability'] == 25 and pf['shared_base_target_encoding']
    assert not config.get('mmucaches')
    for side in ('itb', 'dtb'):
        assert config['cpu']['mmu'][side]['walker']['port']['peer'].startswith('system.l2bus.')
    blocks = stats_blocks(run/'stats.txt')
    banks = [run/'bank-warmup.json', run/'bank.json'] if (run/'bank-warmup.json').exists() else [run/'bank.json']
    assert len(blocks) == len(banks)
    summaries = []
    for block, bank in zip(blocks, banks):
        p = profile_from_stats(block, 'system.l2.pdipPgo')
        q = profile_from_bank(json.loads(bank.read_text()))
        assert all(p[key] == value for key, value in q.items()), 'MMIO/stats mismatch'
        assert len(p['bytes']) == 21
        assert list(zip(p['bytes'], p['ways'])) == [(s*1024, w) for s in (4,8,16,24,32,40,80) for w in (4,8,16)]
        prefix = pf['path']+'.'
        assert sum(p['fec_count']) + p['unknown_fec'] == block[prefix+'highCostFecsByCause::total']
        assert p['retired_useful'] <= p['timely_evidence'] <= block[prefix+'prefetchMetricsV2.timelyUseful']
        assert p['unknown_useful'] == p['unknown_fec'] == 0
        assert sum(map(sum, p['depth'])) + p['sampled_cold'] <= p['sampled_references']
        for i in range(21):
            for j in range(21):
                if p['sets'][i] <= p['sets'][j] and p['ways'][i] <= p['ways'][j]:
                    assert p['useful_hit'][i] <= p['useful_hit'][j]
                    assert p['useful_miss'][i] <= p['useful_miss'][j]
        meta = 'system.l2.pdipMetadata.'
        assert block[meta+'reservedBytes'] == 327680
        assert block[meta+'capacityRecords'] == 32768
        assert block[meta+'reads'] == block[meta+'hits']+block[meta+'misses']
        assert block[meta+'bytes'] == 64*(block[meta+'dataReadLines']+block[meta+'dataWriteLines'])
        rows = score(p)
        summaries.append(dict(retired_useful=p['retired_useful'], fec_count=p['fec_count'],
            fec_cycles=p['fec_cycles'], depth16_hits=[sum(d[15::16]) for d in p['depth']],
            valid_scores=sum(r['valid'] for r in rows),
            positive_cost_candidates=sum(r['estimated_l2_cost_cycles'] > 0 for r in rows)))
    assert any(s['retired_useful'] > 0 for s in summaries)
    assert any(sum(s['fec_count']) > 0 for s in summaries)
    assert any(sum(s['depth16_hits']) > 0 for s in summaries)
    return dict(passed=True, blocks=summaries, counter_bank_equal=True,
                configured_instance='system.l2.pdipPgo')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run', type=Path, required=True)
    a = p.parse_args()
    report = validate(a.run)
    (a.run/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
