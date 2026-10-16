#!/usr/bin/env python3
"""Accept frozen single-feature runs and compare raw measurement statistics."""
import argparse
import copy
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import sys
from datetime import datetime, timezone


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def write_csv(path, rows):
    with path.open('w') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def residual(roots):
    found = []
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal() or int(p.name) == os.getpid():
            continue
        try:
            a = (p / 'cmdline').read_bytes().decode(errors='replace').split(chr(0))
        except OSError:
            continue
        names = {Path(x).name for x in a}
        if names.intersection({'gem5.fast', 'run_experiment.py', 'run_experiment.sh',
                              'run_l2_tlb_feature_ablation.py', 'run_l2_tlb_three_arm.py', 'launch.sh'}) and any(str(r) in x for r in roots for x in a):
            found.append(dict(pid=int(p.name), argv=a))
    return found


def canonical(config):
    c = copy.deepcopy(config)
    c['board'].pop('readfile', None)
    for cache in c['board']['cache_hierarchy']['l1icaches']:
        children = cache['prefetcher']['prefetchers']
        if len(children) == 2:
            for k in ('virtual_targets', 'event_trigger_training', 'buffered_trigger_training',
                      'source_relative_target_encoding', 'target_encoding_usefulness_feedback'):
                children[1].pop(k)
    return c


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--parent', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    root, parent, out = args.root.resolve(), args.parent.resolve(), args.out.resolve()
    require(not out.exists(), 'choose a new output directory')
    runtime = parent / 'runtime/util/prefetch_reproduction'
    sys.path[:0] = [str(runtime), str(runtime / 'plots/05_smoke_setup'), str(runtime / 'plots/03_diagnostics')]
    import common
    import run_l2_tlb_three_arm as old
    from validate_prefetch_metrics_v2 import read_counts, check_counts, COUNTERS
    old.DISABLE_PTW_CACHE = True
    old.verify(parent)
    require(not residual([root, parent]), 'runner or gem5 remains')
    require(digest(root / 'binary/gem5.fast') == digest(parent / 'binary/gem5.fast') ==
            '5c90b6c0228d4654d96e8f592a8db66063df96d22a1379e5dbb940b595b197fd', 'binary differs')
    for f in (root / 'configuration').rglob('*.py'):
        require(digest(f) == digest(parent / f.relative_to(root)), 'configuration source differs')
    require(digest(root / 'runtime/util/prefetch_reproduction/common.py') == digest(runtime / 'common.py'), 'runner dependency differs')
    require((root / 'quick-points.csv').read_bytes() == (parent / 'inputs/quick-points.csv').read_bytes(), 'points differ')
    points = list(csv.DictReader((root / 'quick-points.csv').open()))
    for r, expected in ((root, 22), (parent, 33)):
        s = json.loads((r / 'formal/run-status.json').read_text())
        require(s['state'] == 'complete' and s['exit_code'] == 0 and s['progress']['complete'] == expected and
                s['progress']['discovered'] == expected and all(s['progress'][k] == 0 for k in ('failed', 'incomplete', 'pending')), 'wrapper incomplete')
        require(len(list((r / 'formal/results').glob('*/*/simpoint-*/stats.txt'))) == expected, 'wrong run count')
    previous = json.loads((parent / 'analysis/validation.json').read_text())
    for rel, sha in previous['raw_artifacts'].items():
        require(digest(parent / rel) == sha, 'parent raw changed: ' + rel)
    # Reuse all strict frozen-parent checks. Only the feature expectation table
    # differs for the new arms; no config or raw result is mutated.
    source = (runtime / 'plots/03_diagnostics/run_l2_tlb_three_arm.py').read_text()
    begin = source.index('            expected = dict(EVENT_TRIGGER_BASELINE_PARAMS')
    end = source.index('            require(all(children[1].get(k)', begin)
    replacement = '''            expected = dict(EVENT_TRIGGER_BASELINE_PARAMS if arm in ('pdip', 'pdip-encoding') else RAW_VA_BASELINE_PARAMS)
            if arm in ('pdip-encoding', 'pdip-opt'):
                expected.update(virtual_targets=False, source_relative_target_encoding=True,
                                target_encoding_usefulness_feedback=(arm == 'pdip-opt'),
                                target_encoding_payload_bits=60, target_encoding_confidence_bits=2)
            if arm in ('pdip-buffered', 'pdip-opt'):
                expected.update(buffered_trigger_training=True, buffered_trigger_entries=6,
                                buffered_trigger_queue_margin=10)
'''
    adapted = dict(__name__='frozen_checker_for_single_features')
    exec(compile(source[:begin] + replacement + source[end:], str(runtime / 'plots/03_diagnostics/run_l2_tlb_three_arm.py'), 'exec'), adapted)
    adapted['DISABLE_PTW_CACHE'] = True
    rows, metrics, hashes = [], [], {}
    configs, inputs = {}, {}
    arms = ('fdip', 'pdip', 'pdip-encoding', 'pdip-buffered', 'pdip-opt')
    scalar_keys = ('bufferedTriggerSelected bufferedTriggerTimelySelected bufferedTriggerFallback bufferedTriggerNoEligibleHistory '
                   'bufferedTriggerSquashed bufferedTriggerNoSourceTraining bufferedTriggerSourceLookupMissing '
                   'bufferedTriggerSourceLookupMismatch bufferedTriggerOriginalRedirect bufferedRedirectSeen bufferedTriggerObserved '
                   'targetEncodingVictimEvictions targetEncodingConfidenceIncrements targetEncodingConfidenceDecrements '
                   'targetEncodingConfidenceInvalidations targetEncodingMissingTriggerPaddr targetAddressOverflows '
                   'tableLookups predictorHits predictorMisses trainingEvents criticalBlocks').split()
    for point in points:
        w, sid = point['workload'], point['sid']
        for arm in arms:
            r = root if arm in ('pdip-encoding', 'pdip-buffered') else parent
            run = r / 'formal/results' / w / arm / ('simpoint-' + sid)
            row = adapted['check_run'](run, arm, 'formal', r, common)
            cfg = json.loads((run / 'config.json').read_text())
            cmd = json.loads((run / 'command.json').read_text())
            def opt(k):
                return cmd[cmd.index(k) + 1]
            require(opt('--workload') == common.GEM5_NAMES.get(w, w) and opt('--sid') == sid and '--test-insts' not in cmd, 'wrong scope')
            inp = {k: opt(k) for k in ('--kernel', '--disk', '--checkpoint-dir', '--simpoint-dir')}
            if arm == 'pdip':
                configs[w], inputs[w] = cfg, inp
            if arm in ('pdip-encoding', 'pdip-buffered', 'pdip-opt'):
                require(inp == inputs[w], 'input argv differs')
                require(canonical(cfg) == canonical(configs[w]), 'unexpected actual config difference: ' + str(run))
                require(Path(cfg['board']['readfile']).read_bytes() == Path(configs[w]['board']['readfile']).read_bytes(), 'readfile differs')
            for f in ('config.json', 'stats.txt', 'gem5.log', 'command.json', 'exit-status.json'):
                hashes[str(run / f)] = digest(run / f)
            st = common.stats_blocks(run / 'stats.txt')[-1]
            b = cfg['board']
            core = b['processor']['cores'][1]['core']
            multi = b['cache_hierarchy']['l1icaches'][1]['prefetcher']
            children = multi['prefetchers']
            for scope, obj in [('system', multi), ('fdip', children[0])] + ([] if arm == 'fdip' else [('pdip', children[1])]):
                c = read_counts(st, obj['path'])
                _, ratios = check_counts(c, st, obj['path'])
                metrics.append(dict(workload=w, sid=sid, arm=arm, scope=scope, **c, **ratios))
                for k in ('accepted', 'timelyUseful', 'lateUseful', 'timelyEpisodes', 'demandEpisodes', 'demandMissEpisodes', 'demandUnknownEpisodes', 'translationStarted', 'unknown', 'pending'):
                    row[scope + '_' + k] = c[k]
            for side in ('itb', 'dtb'):
                t = core['mmu'][side]['path'] + '.'
                for k in ('rdAccesses', 'wrAccesses', 'exAccesses', 'rdMisses', 'wrMisses', 'exMisses', 'l2Lookups', 'l2Hits', 'l2Misses', 'walks'):
                    row[side + '_' + k] = int(st[t + k])
            for k in scalar_keys:
                row[k] = int(st[children[-1]['path'] + '.' + k]) if arm != 'fdip' else 0
            for side in ('itb', 'dtb'):
                accesses = sum(row[side + '_' + m + 'Accesses'] for m in ('rd', 'wr', 'ex'))
                misses = sum(row[side + '_' + m + 'Misses'] for m in ('rd', 'wr', 'ex'))
                row[side + '_l1_miss_rate'] = misses / accesses if accesses else 0
                row[side + '_l2_hit_rate'] = row[side + '_l2Hits'] / row[side + '_l2Lookups'] if row[side + '_l2Lookups'] else 0
            rows.append(row)
    # FDIP has no PDIP instance: keep an explicit empty cell, not a fake zero.
    fields = list(dict.fromkeys(k for r in rows for k in r))
    rows = [{k: r.get(k, '') for k in fields} for r in rows]
    base = {x['workload']: float(x['ipc']) for x in csv.DictReader((root / 'baseline-pdip.csv').open())}
    require(all(math.isclose(r['ipc'], base[r['workload']], rel_tol=1e-14) for r in rows if r['arm'] == 'pdip'), 'copied baseline mismatch')
    ratios = []
    for point in points:
        w = point['workload']
        g = {r['arm']: r for r in rows if r['workload'] == w}
        rr = dict(workload=w, sid=point['sid'])
        for a in arms[1:]:
            for norm in ('fdip', 'pdip'):
                rr[a + '_over_' + norm] = g[a]['ipc'] / g[norm]['ipc']
        ratios.append(rr)
    keys = list(ratios[0])[2:]
    gm = {k: math.exp(sum(math.log(r[k]) for r in ratios) / len(ratios)) for k in keys}
    ratios.append(dict(workload='GeoMean', sid='', **gm))
    pooled = []
    for arm in arms:
        for scope in ('system', 'fdip', 'pdip'):
            group = [r for r in metrics if r['arm'] == arm and r['scope'] == scope]
            if not group:
                continue
            c = {k: sum(r[k] for r in group) for k in COUNTERS}
            useful = c['timelyUseful'] + c['lateUseful']
            pooled.append(dict(arm=arm, scope=scope, **c, accuracy=useful / c['accepted'],
                               timelyRate=c['timelyUseful'] / useful, timelyCoverage=c['timelyEpisodes'] / c['demandEpisodes']))
    sum_keys = ['instructions', 'cycles'] + scalar_keys + [s + '_' + k for s in ('itb', 'dtb') for k in ('rdAccesses', 'wrAccesses', 'exAccesses', 'rdMisses', 'wrMisses', 'exMisses', 'l2Lookups', 'l2Hits', 'l2Misses', 'walks')]
    sums = {a: {k: sum(r[k] for r in rows if r['arm'] == a) for k in sum_keys} for a in arms}
    require(not residual([root, parent]), 'process appeared')
    out.mkdir(parents=True)
    write_csv(out / 'per-workload.csv', rows)
    write_csv(out / 'prefetch-metrics.csv', metrics)
    write_csv(out / 'ipc-ratios.csv', ratios)
    write_csv(out / 'prefetch-pooled.csv', pooled)
    summary = dict(geomeans=gm, pooled_prefetch=pooled, summed_counters=sums,
                   normalization='Equal-weight 11 selected SimPoints, not full-suite weighted performance')
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    validation = dict(ready=True, completed_new=22, completed_parent=33, verified_at=datetime.now(timezone.utc).isoformat(),
                      binary_sha256=digest(root / 'binary/gem5.fast'),
                      external_input_identities_verified=len(json.loads((parent / 'provenance.json').read_text())['external_inputs']),
                      analyzer_sha256=digest(Path(__file__)), command=sys.argv,
                      raw_artifacts=hashes, checks='all cores/both blocks: config/input/ROI/V2/Multi/requestor/PDIP/buffer/L2 TLB; no residual process',
                      limitations=['OPT also enables feedback; feedback and interactions not isolated', 'No demand-only TLB pollution attribution', 'Buffered history is applied-redirect, not commit-only'])
    (out / 'validation.json').write_text(json.dumps(validation, indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    fig, axes = plt.subplots(3, 1, figsize=(15, 13))
    labels = [p['workload'].replace('benchbase-', '').replace('.no_security_features', '') for p in points] + ['GeoMean']
    x = np.arange(len(labels))
    for i, a in enumerate(('pdip-encoding', 'pdip-buffered', 'pdip-opt')):
        axes[0].bar(x + (i - 1) * .25, [(r[a + '_over_pdip'] - 1) * 100 for r in ratios], .25, label=a)
    axes[0].set_xticks(x, labels, rotation=25, ha='right')
    axes[0].set_ylabel('IPC change vs PDIP (%)')
    axes[0].axhline(0, color='black', lw=.5)
    axes[0].legend()
    x = np.arange(len(points))
    for i, a in enumerate(arms):
        rr = [next(r for r in rows if r['arm'] == a and r['workload'] == p['workload']) for p in points]
        axes[1].bar(x + (i - 2) * .16, [100 * r['system_timelyEpisodes'] / r['system_demandEpisodes'] for r in rr], .16, label=a)
        axes[2].bar(x + (i - 2) * .16, [r['itb_walks'] / 1e6 for r in rr], .16, label=a)
    for ax in axes[1:]:
        ax.set_xticks(x, labels[:-1], rotation=25, ha='right')
        ax.legend(ncol=5, fontsize=8)
    axes[1].set_ylabel('System timely coverage (%)')
    axes[2].set_ylabel('Instruction page walks (million)')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out / ('comparison.' + ext), dpi=160)
    plt.close(fig)
    print(json.dumps(dict(output=str(out), geomeans=gm, validated_new=22, validated_parent=33), indent=2))


if __name__ == '__main__':
    main()
