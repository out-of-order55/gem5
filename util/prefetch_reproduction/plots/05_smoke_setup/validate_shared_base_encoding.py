"""Check the configured encoding instance, final stats block and DB integrity."""
import argparse
import json
import sqlite3
from pathlib import Path


def stats(path):
    result = {}
    for line in path.read_text().splitlines():
        if 'Begin Simulation Statistics' in line:
            result = {}
        fields = line.split()
        if len(fields) > 1:
            try:
                result[fields[0]] = float(fields[1])
            except ValueError:
                pass
    return result


def check(run, full_system=False, shared=True, require_restore=True):
    config = json.loads((run/'config.json').read_text())
    if full_system:
        pf = config['board']['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
    else:
        pf = config['system']['cpu']['icache']['prefetcher']['prefetchers'][1]
    assert pf['shared_base_target_encoding'] == shared
    assert pf['source_relative_target_encoding']
    assert pf['target_encoding_payload_bits'] == 60
    assert pf['target_mask_bits'] == 4
    assert pf['target_encoding_confidence_bits'] == (0 if shared else 2)
    if shared:
        assert pf['row_replacement'] == 'nru'
    values = stats(run/'stats.txt')
    prefix = pf['path']+'.'
    def get(key):
        return values[prefix+key]
    modes = [get('targetEncodingModeEntries::'+name) for name in
             ['Mode1Target','Mode2Targets','Mode3Targets','Mode4Targets']]
    if shared:
        for count, rows in enumerate(modes, 1):
            targets = sum(get(f'targetEncodingConfidenceByTargetCount::Targets{count}_Confidence{c}') for c in range(4))
            assert targets == count*rows, (count, targets, rows)
            assert get(f'targetEncodingConfidenceByTargetCount::Targets{count}_Confidence0') == targets
            assert all(get(f'targetEncodingConfidenceByTargetCount::Targets{count}_Confidence{c}') == 0 for c in range(1,4))
    assert sum(modes) <= get('tableEntriesResidentAtDump')
    assert get('trainingEvents') > 0
    assert get('targetTranslationSuccess') > 0
    assert get('targetTranslationRequests') == get('targetTranslationSuccess')+get('targetTranslationFailures')
    result = dict(instance=pf['path'], shared=shared, training_events=get('trainingEvents'),
                  live_modes=modes, translation_requests=get('targetTranslationRequests'),
                  translation_success=get('targetTranslationSuccess'),
                  translation_failures=get('targetTranslationFailures'))
    if full_system:
        assert get('virtualMetadata.writes') > 0
        if require_restore:
            assert get('virtualMetadata.restores') > 0
        result.update(backing_writes=get('virtualMetadata.writes'),backing_restores=get('virtualMetadata.restores'))
        with sqlite3.connect('file:'+pf['pdip_debug_db']+'?mode=ro',uri=True) as conn:
            assert conn.execute('pragma integrity_check').fetchall() == [('ok',)]
            accepted = conn.execute("select count(*) from active_lifecycle_events where action='train_accept'").fetchone()[0]
            assert accepted >= get('trainingEvents')
            result['accepted_db_events_including_warmup'] = accepted
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    args = parser.parse_args()
    results = []
    for name, shared in [('se-shared-v2',True),('se-delta-v2',False)]:
        assert 'exiting with last active thread context (code 0)' in (args.root/(name+'.log')).read_text()
        results.append(check(args.root/name,shared=shared))
    assert 'end of SimPoint interval' in (args.root/'fs-shared.log').read_text()
    results.append(check(args.root/'fs-shared-10k100k',full_system=True,require_restore=False))
    assert 'end of SimPoint interval' in (args.root/'fs-forced-restore.log').read_text()
    results.append(check(args.root/'fs-forced-restore',full_system=True))
    databases = list(args.root.glob('fs-*/pdip.sqlite*'))
    databases = [p for p in databases if '-wal' not in p.name and '-shm' not in p.name]
    for db in databases:
        with sqlite3.connect('file:'+str(db.resolve())+'?mode=ro',uri=True) as conn:
            assert conn.execute('pragma integrity_check').fetchall() == [('ok',)]
    report = dict(passed=True,runs=results,sqlite_databases_checked=len(databases))
    (args.root/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()
