#!/usr/bin/env python3
"""Frozen-command overflow diagnostics; formal measurements are user-launched.

LRU replay measures recurrence of rejected VA pairs during training. It is
not a prefetch lookup simulation and does not estimate IPC or useful coverage.
"""
import argparse
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
from datetime import datetime
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import sys

CAPACITIES = (16, 32, 64)
MASK64 = (1 << 64)-1
TWO_POINT_SCOPE = [('benchbase-voter', 3), ('kafka.final', 2)]
ALL_POINT_SCOPE = [
    ('verilator', 0), ('kafka.final', 2),
    ('benchbase-tpcc2.no_security_features', 2), ('tomcat.dacapo-new', 1),
    ('benchbase-ycsb', 3), ('benchbase-twitter', 3), ('benchbase-voter', 3),
    ('benchbase-smallbank', 1), ('benchbase-tatp', 0),
    ('benchbase-sibench', 0), ('benchbase-noop', 0),
]


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def identity(path):
    s = path.stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def load_runtime(root):
    os.environ['PDIP_REPO_ROOT'] = '/data1/GB/gem5'
    runtime = root/'runtime/util/prefetch_reproduction'
    sys.path[:0] = [str(runtime), str(runtime/'plots/03_diagnostics'),
                   str(runtime/'plots/05_smoke_setup')]
    import common
    return common


def verify(root):
    p = json.loads((root/'provenance.json').read_text())
    for name, expected in p['frozen_sha256'].items():
        require(digest(root/name) == expected, 'frozen file changed: '+name)
    for item in json.loads((root/'inputs/external-inputs.json').read_text()):
        path = Path(item['path'])
        require(identity(path) == item['identity'], 'external input changed: '+str(path))
        if 'sha256' in item:
            require(digest(path) == item['sha256'], 'external hash mismatch: '+str(path))
    tasks = json.loads((root/'commands.json').read_text())
    scope = [(t['workload'], t['sid']) for t in tasks]
    require(scope in (TWO_POINT_SCOPE, ALL_POINT_SCOPE)
            and p['formal_expected'] == len(tasks), 'wrong workload scope')
    for task in tasks:
        c = task['command']
        require(c[0] == str(root/'binary/gem5.fast')
                and c[1] == '--outdir='+task['run']
                and c[2] == str(root/'configuration/svr-simpoint-run-x86.py'),
                'binary/config/output changed')
        require('--disable-ptw-cache' in c and '--ptw-cache-size' not in c,
                'explicit PTW off required')
        require(task['run'] == str(root/'formal/results'/task['workload']
                                  /'hier_buffer_encode'/f"simpoint-{task['sid']}")
                and c[c.index('--sid')+1] == str(task['sid'])
                and c[c.index('--pdip-debug-db')+1] == str(Path(task['run'])/'pdip.sqlite'),
                'workload destination or diagnostic DB changed')
        for flag, value in (('--warmup-insts', '1000000'),
                            ('--measurement-insts', '10000000'),
                            ('--pdip-debug-mode', 'full')):
            require(c[c.index(flag)+1] == value, 'wrong command scope: '+flag)
    return tasks


def run(root, jobs, timeout):
    require(1 <= jobs <= 16 and timeout == 12000, 'launch scope changed')
    require((root/'formal/run-status.json').is_file(),
            'user must launch via run_experiment.sh run')
    tasks = verify(root)
    require(not list((root/'formal/results').rglob('gem5.log')), 'fresh output required')
    common = load_runtime(root)
    # Reuse the frozen runner's timeout, cancellation, process-group cleanup,
    # exit-status.json and command recording, with exact preflight argv.
    commands = {t['workload']: t['command'] for t in tasks}
    def command_for_paper(output, workload, config, *args, **kwargs):
        require(output == root/'formal/results' and config == 'hier_buffer_encode',
                'unexpected run destination')
        return commands[workload]
    common.command_for_paper = command_for_paper
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    failures = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(common._run_paper_job, root/'formal/results',
                   t['workload'], 'hier_buffer_encode',
                   Path(t['command'][t['command'].index('--checkpoint-dir')+1]),
                   Path(t['command'][t['command'].index('--simpoint-dir')+1]),
                   512, 8, 8192, 'lru', False, timeout, False, 'simpoint',
                   0, 1000000, 10000000, t['sid']): t['workload'] for t in tasks}
        for future in as_completed(futures):
            if not future.result():
                failures.append(futures[future])
    require(not failures, 'failed measurements: '+str(failures))


def signed_width(value):
    return ((~value).bit_length()+1) if value < 0 else value.bit_length()+1


def validate_db(run_dir, common, formal=True):
    board = json.loads((run_dir/'config.json').read_text())['board']
    blocks = common.stats_blocks(run_dir/'stats.txt')
    require(len(blocks) == (2 if formal else 1), 'unexpected stats blocks')
    log = (run_dir/'gem5.log').read_text()
    marker = 'end of SimPoint interval' if formal else 'end of short instruction test'
    require(log.count(marker) == 1 and not re.search(r'fatal:|panic:|Traceback', log),
            'missing completion marker or simulator failure')
    if formal:
        status = json.loads((run_dir/'exit-status.json').read_text())
        require(status['complete'] and status['exit_code'] == 0
                and not status['timed_out'] and not status['cancelled'], 'bad exit status')
        require(log.count('end of warmup, starting to simulate SimPoint') == 1,
                'warmup marker missing')
        h = board['cache_hierarchy']
        require(not h.get('mmucaches') and not h.get('mmubuses'), 'PTW cache/bus present')
        for i, core in enumerate(board['processor']['cores']):
            for side in ('itb', 'dtb'):
                peer = core['core']['mmu'][side]['walker']['port']['peer']
                require(peer.startswith(h['l2buses'][i]['path']+'.'), 'walker not on L2 bus')
        cpu = board['processor']['cores'][1]['core']['path']
        for stats, expected in zip(blocks, (1000000, 10000000)):
            require(expected <= stats[cpu+'.thread_0.numInsts'] <= expected+12,
                    'warmup/ROI scope mismatch')
        from run_pdip_ptwoff_five_arm import check_sample
        # The parent validator describes a stats-only arm and requires an
        # empty DB path. Permit only our preflighted trace-path difference;
        # the ORIGINAL board's configured DBs are checked below, unchanged.
        stats_only_board = copy.deepcopy(board)
        for cache in stats_only_board['cache_hierarchy']['l1icaches']:
            cache['prefetcher']['prefetchers'][1]['pdip_debug_db'] = ''
        for i, stats in enumerate(blocks):
            check_sample(stats_only_board, stats, 'hier_buffer_encode',
                         prior=blocks[i-1] if i else None)
    stats, core1_events, db_checks = blocks[-1], [], []
    for core_index, cache in enumerate(board['cache_hierarchy']['l1icaches']):
        pf = cache['prefetcher']['prefetchers'][1]
        require(pf['source_relative_target_encoding'] and pf['buffered_trigger_training']
                and pf['source_virtualization'] and pf['local_entries'] == 512
                and pf['backing_size'] == 40960
                and pf['target_encoding_payload_bits'] == 60
                and pf['target_encoding_confidence_bits'] == 2
                and pf['target_mask_bits'] == 4, 'HBE configuration mismatch')
        db_path = Path(pf['pdip_debug_db'])
        require(db_path.parent == run_dir and db_path.is_file(), 'missing configured DB')
        if formal:
            require(db_path == run_dir/f'pdip.sqlite.core{core_index}'
                    and pf['pdip_debug_mode'] == 'full', 'unexpected diagnostic DB path/mode')
        conn = sqlite3.connect(db_path.resolve().as_uri()+'?mode=ro', uri=True)
        require(conn.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'SQLite integrity')
        conn.row_factory = sqlite3.Row
        events = [dict(r) for r in conn.execute('SELECT * FROM pdip_target_overflow_events ORDER BY id')]
        conn.close()
        prefix = pf['path']+'.'
        n = lambda key: int(stats[prefix+key])
        require(len(events) == n('targetAddressOverflowDbRows') == n('targetAddressOverflows')
                == n('targetAddressOverflowsVaPayload') and n('targetAddressOverflowsVaWidth') == 0,
                'DB/overflow reason closure')
        widths, directions, selected, epochs = Counter(), Counter(), 0, set()
        for e in events:
            source, target = e['source'] & MASK64, e['target'] & MASK64
            delta = (target >> 6)-(source >> 6)
            require(source % 64 == target % 64 == 0 and e['object'] == pf['path'],
                    'VA alignment/object')
            require(e['target_domain'] == 'VA' and e['reason'] == 'va_delta_payload'
                    and e['delta_lines'] == delta and e['delta_width'] == signed_width(delta),
                    'signed VA delta arithmetic')
            require(e['mask_bits'] == 4 and e['confidence_bits'] == 2
                    and e['required_bits'] == e['delta_width']+6
                    and e['available_bits'] == 60 and e['required_bits'] > 60
                    and e['selected'] in (0, 1), 'payload/selection validation')
            widths[e['delta_width']] += 1
            directions[((source >> 63) << 1) | (target >> 63)] += 1
            selected += e['selected']; epochs.add(e['stats_epoch'])
        require(len(epochs) <= 1 and selected == n('targetAddressOverflowsVaSelected'),
                'mixed epochs or sampled-count mismatch')
        for i in range(65):
            require(widths[i] == n('targetAddressOverflowVaWidths::Bits'+str(i)), 'width histogram')
        for i, name in enumerate(('LowToLow', 'LowToHigh', 'HighToLow', 'HighToHigh')):
            require(directions[i] == n('targetAddressOverflowVaDirections::'+name), 'direction histogram')
        require(n('bufferedTriggerSelected') == n('bufferedTriggerTimelySelected')
                + n('bufferedTriggerFallback'), 'buffer selection closure')
        db_checks.append(dict(core=core_index, db=str(db_path), overflow=len(events), selected=selected))
        if core_index == 1:
            core1_events = events
    return core1_events, db_checks


def locality(events, capacity):
    cache, hits, cold, seen = OrderedDict(), 0, 0, set()
    for e in events:
        key = (e['source'] & MASK64, e['target'] & MASK64)
        if key in cache:
            hits += 1; cache.move_to_end(key)
        else:
            cold += key not in seen
            cache[key] = None
            if len(cache) > capacity:
                cache.popitem(last=False)
        seen.add(key)
    return dict(operations=len(events), distinct_pairs=len(seen), hits=hits,
                cold_misses=cold, capacity_misses=len(events)-hits-cold,
                update_reuse_pct=100*hits/len(events) if events else None)


def self_test():
    def stream(keys):
        return [dict(source=a, target=b) for a, b in keys]
    r = locality(stream([(64, 128), (64, 128), (64, 192), (64, 128)]), 1)
    require((r['hits'], r['cold_misses'], r['capacity_misses']) == (1, 2, 1), 'LRU capacity1')
    require(locality(stream([(64, 128), (64, 128), (64, 192), (64, 128)]), 2)['hits'] == 2,
            'LRU capacity2')
    require(locality([], 16)['update_reuse_pct'] is None, 'empty stream is unknown')
    require(signed_width(-1) == 1 and signed_width(511) == 10
            and signed_width(-(1 << 58)) == 59, 'signed widths')
    print('PASS: cold/repeat/capacity LRU and signed-width checks')


def write_csv(path, rows, fields):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader(); writer.writerows(rows)


def analyze(root, out):
    tasks = verify(root)
    require(not out.exists(), 'new analysis directory required')
    wrapper = json.loads((root/'formal/run-status.json').read_text())
    require(wrapper['state'] == 'complete' and wrapper['exit_code'] == 0,
            'wrapper has not completed successfully')
    require(wrapper['expected_runs'] == len(tasks)
            and wrapper['progress']['complete'] == len(tasks)
            and wrapper['progress']['failed'] == 0, 'wrapper scope/completion mismatch')
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal() or int(proc.name) == os.getpid():
            continue
        try:
            argv = (proc/'cmdline').read_bytes().decode(errors='replace').split('\0')
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        names = {Path(arg).name for arg in argv if arg}
        require(not (any(str(root) in arg for arg in argv)
                     and ({'gem5.fast', 'time'} & names
                          or ('pdip_hbe_overflow_probe.py' in names and 'run' in argv))),
                'runner or gem5 process remains: '+proc.name)
    # Validate the complete requested workload scope before publishing results.
    common, samples, db_checks = load_runtime(root), {}, []
    for task in tasks:
        run_dir = Path(task['run'])
        require(json.loads((run_dir/'command.json').read_text()) == task['command'], 'argv changed')
        events, checks = validate_db(run_dir, common)
        samples[task['workload']] = events; db_checks.extend(checks)
    summary, curves, pairs, event_rows = [], [], [], []
    for task in tasks:
        workload, events = task['workload'], samples[task['workload']]
        sampled = [e for e in events if e['selected']]
        counts = Counter((e['source'] & MASK64, e['target'] & MASK64) for e in events)
        selected_counts = Counter((e['source'] & MASK64, e['target'] & MASK64) for e in sampled)
        run_dir = Path(task['run'])
        pf = json.loads((run_dir/'config.json').read_text())['board']['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
        candidates = int(common.stats_blocks(run_dir/'stats.txt')[-1][pf['path']+'.criticalBlocks'])
        summary.append(dict(workload=workload, sid=task['sid'], overflow_operations=len(events),
                            sampled_overflows=len(sampled), distinct_sources=len({k[0] for k in counts}),
                            distinct_target_vas=len({k[1] for k in counts}), distinct_va_pairs=len(counts),
                            distinct_sampled_va_pairs=len(selected_counts),
                            candidate_operations=candidates,
                            overflow_candidate_pct=100*len(events)/candidates if candidates else None,
                            singleton_va_pairs=sum(n == 1 for n in counts.values()),
                            singleton_sampled_va_pairs=sum(n == 1 for n in selected_counts.values()),
                            sampled_unlimited_update_reuse_pct=100*(len(sampled)-len(selected_counts))/len(sampled) if sampled else None))
        for (source, target), count in counts.most_common():
            pairs.append(dict(workload=workload, source_va=f'0x{source:016x}',
                              target_va=f'0x{target:016x}', occurrences=count,
                              sampled_occurrences=selected_counts[source, target]))
        for e in events:
            event_rows.append(dict(workload=workload, **e))
        for label, stream in (('all_overflows', events), ('sampled_overflows', sampled)):
            frequency = Counter((e['source'] & MASK64, e['target'] & MASK64) for e in stream)
            for capacity in CAPACITIES:
                curves.append(dict(workload=workload, stream=label, capacity=capacity,
                                   **locality(stream, capacity),
                                   topk_occurrence_share_pct=100*sum(n for _, n in frequency.most_common(capacity))
                                   /len(stream) if stream else None))
    out.mkdir(parents=True)
    write_csv(out/'per-workload.csv', summary, list(summary[0]))
    write_csv(out/'capacity-replay.csv', curves, list(curves[0]))
    write_csv(out/'distinct-pairs.csv', pairs, ['workload', 'source_va', 'target_va', 'occurrences', 'sampled_occurrences'])
    write_csv(out/'overflow-events.csv', event_rows,
              list(event_rows[0]) if event_rows else ['workload', 'id'])
    report = dict(passed=True, completed=len(tasks), total=len(tasks), analyzed_at=datetime.now().astimezone().isoformat(),
                  db_checks=db_checks, summary=summary,
                  limits=['ROI cold-start fully associative LRU of VA pairs on rejected training operations.',
                          'All and sampled streams are separate models; neither is a prefetch lookup hit rate.',
                          'DB has no ASID/context key: identical VAs across contexts may collapse.',
                          'No actual extra table, latency, pollution, IPC benefit, or useful coverage is modeled.'])
    (out/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
    lines = ['| workload | overflow operations | sampled | distinct source VAs | distinct target VAs | distinct VA pairs |',
             '|---|---:|---:|---:|---:|---:|']
    for row in summary:
        lines.append('| '+row['workload']+' | '+' | '.join(str(row[k]) for k in
                     ('overflow_operations', 'sampled_overflows', 'distinct_sources',
                      'distinct_target_vas', 'distinct_va_pairs'))+' |')
    lines += ['', '| workload | stream | entries | update reuse | top-K occurrence share |',
              '|---|---|---:|---:|---:|']
    for row in curves:
        values = [('unknown' if row[k] is None else f'{row[k]:.3f}%')
                  for k in ('update_reuse_pct', 'topk_occurrence_share_pct')]
        lines.append(f"| {row['workload']} | {row['stream']} | {row['capacity']} | "
                     + ' | '.join(values)+' |')
    lines += ['', *report['limits']]
    (out/'analysis.md').write_text('\n'.join(lines)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    ncols = min(3, len(tasks))
    nrows = (len(tasks)+ncols-1)//ncols
    fig, axes = plt.subplots(nrows, ncols, figsize=(5.5*ncols, 3.8*nrows),
                             sharey=True, squeeze=False)
    axes = axes.flatten()
    for ax, task in zip(axes, tasks):
        for label in ('all_overflows', 'sampled_overflows'):
            rr = [r for r in curves if r['workload'] == task['workload'] and r['stream'] == label]
            ax.plot(CAPACITIES, [r['update_reuse_pct'] if r['update_reuse_pct'] is not None
                                else float('nan') for r in rr], marker='o', label=label)
        ax.set_title(task['workload']); ax.set_xlabel('Extra-table entries (locality model)')
        ax.set_xticks(CAPACITIES); ax.set_ylim(0, 101); ax.grid(alpha=.25); ax.legend(fontsize=8)
    axes[0].set_ylabel('Rejected training update reuse (%)')
    for ax in axes[len(tasks):]:
        ax.set_visible(False)
    fig.suptitle('VA-pair recurrence only; not prefetch hit rate or IPC gain')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out/('capacity-replay.'+ext), dpi=170)
    plt.close(fig)
    print(json.dumps(report, indent=2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('dry-run', 'run', 'analyze', 'validate-smoke', 'self-test'))
    p.add_argument('--root', type=Path)
    p.add_argument('--out', type=Path)
    p.add_argument('--run-dir', type=Path)
    p.add_argument('--jobs', type=int, default=16)
    p.add_argument('--timeout', type=int, default=12000)
    a = p.parse_args()
    if a.action == 'self-test':
        self_test(); return
    root = a.root.resolve()
    if a.action == 'dry-run':
        print(json.dumps(verify(root), indent=2)); print('PASS: no gem5 process started')
    elif a.action == 'run':
        run(root, a.jobs, a.timeout)
    elif a.action == 'validate-smoke':
        events, checks = validate_db(a.run_dir.resolve(), load_runtime(root), formal=False)
        print(json.dumps(dict(passed=True, core1_overflows=len(events), db_checks=checks), indent=2))
    else:
        analyze(root, a.out.resolve())


if __name__ == '__main__':
    main()
