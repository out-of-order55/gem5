#!/usr/bin/env python3
"""Check retained PDIP behavior against the pre-cleanup binary in bounded SE tests."""
import argparse
import csv
import json
import math
from pathlib import Path
import sqlite3
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--root', type=Path, required=True)
a = p.parse_args()
r = a.root.resolve()
out = r / 'analysis'
out.mkdir(exist_ok=True)
checks, rows = {}, []
prefix = 'system.cpu.icache.prefetcher.'
vp, bp = prefix + 'virtualMetadata.', 'system.l2.pdipMetadata.'
retired_params = ['timely_trigger', 'timely_trigger_history_entries',
                  'target_dictionary', 'target_dictionary_entries',
                  'target_dictionary_assoc', 'target_dictionary_xor_index',
                  'buffered_trigger_service_latency']
if (r / 'retired-stats.json').exists():
    retired_params += ['fec_filter_confirmation', 'fec_filter_entries',
                       'fec_bloom_filter', 'fec_btb_owner', 'fec_btb_decoder']
retired_stats = json.loads((r / 'retired-stats.json').read_text()) if (r / 'retired-stats.json').exists() else None
def stats(path):
    text = path.read_text()
    blocks = [part.split('---------- End Simulation Statistics')[0]
              for part in text.split('---------- Begin Simulation Statistics ----------')[1:]
              if '---------- End Simulation Statistics' in part]
    assert blocks, path
    result = {}
    for line in blocks[-1].splitlines():
        w = line.split()
        if len(w) > 1:
            try:
                result[w[0]] = float(w[1])
            except ValueError:
                pass
    return result
for item in json.loads((r / 'smoke-commands.json').read_text()):
    checks[item['phase'] + '/' + item['mode'] + '/exit'] = item['exit'] == 0
for mode in ['buffered', 'event', 'encoded', 'virtualized']:
    b, c = [stats(r / phase / mode / 'stats.txt') for phase in ['before', 'after']]
    keys = [k for k in c if k.startswith((prefix, bp)) or k in ['simTicks', 'simInsts', 'simOps']]
    differences = [k for k in keys if k not in b or
                   (b[k] != c[k] and not (math.isnan(b[k]) and math.isnan(c[k])))]
    checks[mode + '/identical_retained_counters'] = not differences
    if retired_stats is not None:
        disappeared = [k for k in b if k.startswith((prefix, bp)) and k not in c]
        checks[mode + '/only_retired_stats_removed'] = all(
            k.removeprefix(prefix).split('::')[0] in retired_stats
            for k in disappeared)
        checks[mode + '/all_retired_stats_removed'] = all(
            prefix + name not in c for name in retired_stats)
    if differences:
        print(json.dumps({mode: {k: [b.get(k), c.get(k)] for k in differences}}, indent=2))
    config = json.loads((r / 'after' / mode / 'config.json').read_text())['system']['cpu']['icache']['prefetcher']
    checks[mode + '/retained_configuration'] = (
        config['pdip_key_mode'] == 'unified-trigger' and
        config['source_virtualization'] == (mode == 'virtualized') and
        config['buffered_trigger_training'] == (mode != 'event') and
        config['event_trigger_training'] == (mode == 'event') and
        config['source_relative_target_encoding'] == (mode in ('encoded', 'virtualized')))
    checks[mode + '/removed_params'] = all(k not in config for k in retired_params)
    checks[mode + '/nonzero_training_issue'] = c[prefix + 'trainingEvents'] > 0 and c[prefix + 'issued'] > 0
    checks[mode + '/retry_closure'] = c[vp + 'retryAtReset'] + c[vp + 'retryEnqueued'] == c[vp + 'retryDequeued'] + c[vp + 'retryAtDump']
    checks[mode + '/read_closure'] = c[bp + 'reads'] == c[bp + 'hits'] + c[bp + 'misses']
    checks[mode + '/bytes_closure'] = c[bp + 'bytes'] == 10 * (c[bp + 'reads'] + c[bp + 'writes'])
    checks[mode + '/settled'] = c[vp + 'pendingAtDump'] == c[vp + 'writebacksAtDump'] == c[vp + 'retryAtDump'] == 0
    checks[mode + '/lookup_closure'] = c[vp + 'directResponses'] == c[vp + 'directHits'] + c[vp + 'directMisses']
    if mode == 'encoded':
        checks[mode + '/feedback_active'] = c[prefix + 'targetEncodingConfidenceIncrements'] > 0
    if mode == 'virtualized':
        checks[mode + '/backing_active'] = c[bp + 'hits'] > 0 and c[bp + 'writes'] > 0
        checks[mode + '/effective_feedback_disabled'] = c[prefix + 'targetEncodingConfidenceIncrements'] == c[prefix + 'targetEncodingConfidenceDecrements'] == 0
    for phase in ['before', 'after']:
        job = r / phase / mode
        checks[phase + '/' + mode + '/normal_exit'] = 'exiting with last active thread context (code 0)' in (job / 'gem5.log').read_text()
        with sqlite3.connect('file:' + str(job / 'pdip.db') + '?mode=ro', uri=True) as db:
            checks[phase + '/' + mode + '/sqlite'] = db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
    rows.append(dict(mode=mode, compared=len(keys), differences=len(differences),
                     training=int(c[prefix + 'trainingEvents']), issued=int(c[prefix + 'issued'])))
for name in ['record', 'direct_lookup', 'restore_repair']:
    checks[name + '/sanitizer_fixture'] = json.loads((r / 'validation' / name / 'validation.json').read_text())['passed']
processes = subprocess.check_output(['ps', '-eo', 'comm,args'], text=True)
checks['no_residual_gem5'] = not any(line.startswith('gem5.fast ') and str(r) in line for line in processes.splitlines())
report = dict(passed=all(checks.values()), checks=checks, modes=rows,
              limits='Bounded SE tests and extracted-method fixtures; no formal performance or exhaustive MMIO claim.')
(out / 'validation.json').write_text(json.dumps(report, indent=2) + '\n')
with (out / 'counters.csv').open('w') as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(7, 3))
ax.bar([x['mode'] for x in rows], [x['compared'] for x in rows])
ax.set_ylabel('Identical retained counters'); ax.set_title('PDIP cleanup correctness: four bounded SE modes')
fig.tight_layout()
for ext in ['png', 'pdf']:
    fig.savefig(out / ('counter-validation.' + ext), dpi=160)
plt.close(fig)
print(json.dumps(report, indent=2))
raise SystemExit(0 if report['passed'] else 1)
