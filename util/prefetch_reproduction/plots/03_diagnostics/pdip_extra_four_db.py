#!/usr/bin/env python3
"""Run and validate four HBE+extra64 overflow DB diagnostics."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import sys

ROOT = Path('/data1/GB/gem5')
SCOPE = {'benchbase-noop': 0, 'kafka.final': 2,
         'tomcat.dacapo-new': 1, 'benchbase-voter': 3}
MASK64 = (1 << 64) - 1
sys.path.insert(0, str(ROOT / 'util/prefetch_reproduction'))
import common


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def verify(root):
    manifest = json.loads((root / 'manifest.json').read_text())
    for name, value in manifest['hashes'].items():
        require(digest(Path(name)) == value, 'changed artifact: ' + name)
    for x in manifest['inputs']:
        p = Path(x['path']); s = p.stat()
        require([s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]
                == x['identity'], 'changed input identity: ' + str(p))
        if 'sha256' in x:
            require(digest(p) == x['sha256'], 'changed input hash: ' + str(p))
    tasks = json.loads((root / 'commands.json').read_text())
    require({t['workload']: t['sid'] for t in tasks} == SCOPE and len(tasks) == 4,
            'incorrect scope')
    for t in tasks:
        c = t['command']; run = root / 'results' / t['workload'] / 'hbe_extra64' / f"simpoint-{t['sid']}"
        require(c[1] == '--outdir=' + str(run) and c[0] == str(ROOT / 'build/X86/gem5.fast'),
                'binary/output mismatch')
        for flag, val in (('--pdip-overflow-extra-entries','64'),
                          ('--warmup-insts','10000000'), ('--measurement-insts','100000000'),
                          ('--pdip-debug-mode','full'), ('--pdip-debug-db',str(run/'pdip.sqlite'))):
            require(c[c.index(flag)+1] == val, 'bad flag: ' + flag)
        require('--disable-ptw-cache' in c and '--ptw-cache-size' not in c, 'PTW not off')
    return tasks


def run(root, tasks):
    require((root / 'run-status.json').is_file(), 'wrapper required')
    require(not list((root / 'results').rglob('gem5.log')), 'fresh result paths required')
    common._stop_event.clear()
    signal.signal(signal.SIGINT, common._stop_all)
    signal.signal(signal.SIGTERM, common._stop_all)
    commands = {t['workload']: t['command'] for t in tasks}
    common.command_for_paper = lambda output, workload, config, *a, **kw: commands[workload]
    failures = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(common._run_paper_job, root/'results', t['workload'],
                    'hbe_extra64', Path('/data2'), Path('/data2'), 512, 8, 8192,
                    'lru', False, 12000, False, 'simpoint', 0, 10000000,
                    100000000, t['sid']): t['workload'] for t in tasks}
        for f in as_completed(futures):
            if not f.result():
                failures.append(futures[f])
                common._stop_all(signal.SIGTERM, None)
    require(not failures, 'failed workloads: ' + repr(failures))


def width(delta):
    return ((~delta).bit_length() + 1) if delta < 0 else delta.bit_length() + 1


def analyze(root, tasks):
    status = json.loads((root/'run-status.json').read_text())
    require(status['state'] == 'complete' and status['exit_code'] == 0 and
            status['progress']['complete'] == 4 and status['progress']['failed'] == 0,
            'wrapper must complete 4/4')
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal() or int(p.name) == os.getpid(): continue
        try: argv = p.joinpath('cmdline').read_bytes().decode(errors='replace').split('\0')
        except (FileNotFoundError, PermissionError, ProcessLookupError): continue
        if any(str(root) in x for x in argv) and any(Path(x).name in ('gem5.fast','time') for x in argv if x):
            raise ValueError('remaining experiment process ' + p.name)
    rows = []; grouped = []; pair_rows = []
    for task in tasks:
        run = root/'results'/task['workload']/'hbe_extra64'/f"simpoint-{task['sid']}"
        status = json.loads((run/'exit-status.json').read_text()); log = (run/'gem5.log').read_text(errors='replace')
        require(status['complete'] and status['exit_code'] == 0 and not status['timed_out'] and
                not status['cancelled'] and log.count('end of SimPoint interval') == 1 and
                log.count('end of warmup, starting to simulate SimPoint') == 1 and
                not re.search(r'fatal:|panic:|Traceback', log), 'run did not complete: '+str(run))
        require(json.loads((run/'command.json').read_text()) == task['command'], 'argv mismatch')
        board = json.loads((run/'config.json').read_text())['board']; h = board['cache_hierarchy']
        require(not h.get('mmucaches') and not h.get('mmubuses'), 'PTW cache or bus present')
        blocks = common.stats_blocks(run/'stats.txt'); require(len(blocks) == 2, 'stats block count')
        cpu = board['processor']['cores'][1]['core']['path']
        for s, n in zip(blocks, (10000000,100000000)):
            require(n <= s[cpu+'.thread_0.numInsts'] <= n+12, 'wrong instruction interval')
        for i, core in enumerate(board['processor']['cores']):
            for side in ('itb','dtb'):
                peer = core['core']['mmu'][side]['walker']['port']['peer']
                require(peer.startswith(h['l2buses'][i]['path']+'.'), 'PTW walker topology')
            pf = h['l1icaches'][i]['prefetcher']['prefetchers'][1]
            require(pf['overflow_extra_entries'] == 64 and pf['source_virtualization'] and
                    pf['source_relative_target_encoding'] and pf['target_encoding_payload_bits'] == 60 and
                    pf['target_mask_bits'] == 4 and pf['target_encoding_confidence_bits'] == 2,
                    'HBE configuration mismatch')
            db = Path(pf['pdip_debug_db']); require(db == run/f'pdip.sqlite.core{i}', 'DB path mismatch')
            con = sqlite3.connect(db.resolve().as_uri()+'?mode=ro', uri=True)
            try:
                require(con.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'SQLite integrity')
                query = ('SELECT object,reason,target_domain,source,target,delta_lines,delta_width,'
                         'required_bits,available_bits,mask_bits,confidence_bits,selected,stats_epoch '
                         'FROM pdip_target_overflow_events ORDER BY id')
                bins = Counter(); pairs = Counter(); epochs = set(); count = selected = 0
                for obj, reason, domain, src, dst, delta, bits, need, avail, mask, conf, sel, epoch in con.execute(query):
                    src &= MASK64; dst &= MASK64
                    d = (dst >> 6) - (src >> 6)
                    require(obj == pf['path'] and reason == 'va_delta_payload' and domain == 'VA' and
                            delta == d and bits == width(d) and need == bits+mask+conf and
                            avail == 60 and mask == 4 and conf == 2 and need > avail and sel in (0,1),
                            'overflow DB arithmetic or metadata mismatch')
                    direction = ('high' if src >> 63 else 'low')+'_to_'+('high' if dst >> 63 else 'low')
                    bins[(bits, direction, sel)] += 1; pairs[(src,dst,sel)] += 1
                    epochs.add(epoch); count += 1; selected += sel
            finally:
                con.close()
            s = blocks[-1]; prefix = pf['path']+'.'; n = lambda k: int(s[prefix+k])
            require(len(epochs) <= 1 and count == n('targetAddressOverflows') ==
                    n('targetAddressOverflowsVaPayload') == n('targetAddressOverflowDbRows') and
                    n('targetAddressOverflowsVaWidth') == 0 and selected == n('targetAddressOverflowsVaSelected') and
                    selected == n('overflowExtraAccepted')+n('overflowExtraUpdated')+n('overflowExtraEvicted') and
                    n('overflowExtraEntriesAtDump') <= 64 and n('overflowExtraCapacityAtDump') == 64 and
                    n('overflowExtraHits') <= n('overflowExtraLookups') and
                    n('overflowExtraCandidates') <= 2*n('overflowExtraHits'), 'counter closure')
            if i == 1:
                rows.append(dict(workload=task['workload'],sid=task['sid'],overflow=count,
                    sampled=selected,not_sampled=count-selected,inserted=n('overflowExtraAccepted'),
                    updated=n('overflowExtraUpdated'),evicted=n('overflowExtraEvicted'),
                    resident=n('overflowExtraEntriesAtDump'),lookups=n('overflowExtraLookups'),
                    hits=n('overflowExtraHits'),candidates=n('overflowExtraCandidates')))
                for (bits,direction,sel),v in sorted(bins.items()):
                    grouped.append(dict(workload=task['workload'],width=bits,direction=direction,selected=sel,events=v))
                for (src,dst,sel),v in pairs.most_common():
                    pair_rows.append(dict(workload=task['workload'],source=f'0x{src:016x}',
                                          target=f'0x{dst:016x}',selected=sel,events=v))
    out = root/'analysis'; require(not out.exists(), 'analysis output exists'); out.mkdir()
    for name,data in (('per-workload.csv',rows),('width-direction.csv',grouped),('source-target.csv',pair_rows)):
        if not data: continue
        with (out/name).open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(data[0])); writer.writeheader(); writer.writerows(data)
    (out/'validation.json').write_text(json.dumps({'passed':True,'completed':4,'total':4,'rows':rows,
        'limits':['extra table victim and post-eviction lookup are not logged',
                  'address bit63 direction is not a privilege classification',
                  'SQL overhead prevents wall-clock performance comparisons']},indent=2)+'\n')
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(9,4)); labels=[r['workload'] for r in rows]
    ax.bar(labels,[r['sampled'] for r in rows],label='sampled')
    ax.bar(labels,[r['not_sampled'] for r in rows],bottom=[r['sampled'] for r in rows],label='not sampled')
    ax.set_ylabel('Overflow operations (ROI)'); ax.legend(); ax.tick_params(axis='x',rotation=15); fig.tight_layout()
    for ext in ('png','pdf'): fig.savefig(out/('overflow-sampling.'+ext),dpi=160)
    print(json.dumps({'passed':True,'rows':rows,'analysis':str(out)},indent=2))


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('action',choices=('dry-run','run','analyze'))
    parser.add_argument('--root',type=Path,required=True); parser.add_argument('--jobs',type=int,default=4)
    parser.add_argument('--timeout',type=int,default=12000); args=parser.parse_args()
    root=args.root.resolve(); require(args.jobs == 4 and args.timeout == 12000,'scope mismatch')
    tasks=verify(root)
    if args.action == 'dry-run': print(json.dumps({'passed':True,'scope':SCOPE,'jobs':4,'timeout':12000}))
    elif args.action == 'run': run(root,tasks)
    else: analyze(root,tasks)


if __name__ == '__main__': main()
