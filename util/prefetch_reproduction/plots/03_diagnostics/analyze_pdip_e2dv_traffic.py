#!/usr/bin/env python3
"""Report ROI metadata-array traffic, L2/L3 payload and DRAM burst bytes."""
import argparse
import json
from datetime import datetime
from pathlib import Path

from analyze_pdip_e2dv_matched import differences, digest, read_run, write_csv
from common import stats_blocks


def metrics(run, matrix):
    cfg, perf = read_run(run, matrix['warmup_insts'], matrix['measurement_insts'], True)
    b = cfg['board']; h = b['cache_hierarchy']
    s = stats_blocks(run/'stats.txt')[-1]
    l2 = h['l2caches'][1]['path']; q = l2+'.pdipMetadata.'
    # Use exact ticks: simSeconds is rounded in stats.txt.
    seconds = s['simTicks']/s['simFreq']
    read_bytes = 64*int(s[q+'dataReadLines'])
    write_bytes = 64*int(s[q+'dataWriteLines'])
    assert read_bytes+write_bytes == s[q+'bytes']
    bus = h['l3bus']['path']
    # pktSize payload on the measured core's L2-to-L3 connection, both
    # directions. Headers are excluded. Do not add snoopTraffic: coherent
    # routing can count snoop responses in pktSize too.
    key = bus+'.pktSize_'+l2+'.mem_side_port::'+h['l3cache']['path']+'.cpu_side_port'
    payload = int(s[key])
    assert payload >= 0 and payload <= s[bus+'.pktSize::total']
    controllers = b['memory']['mem_ctrl']
    if isinstance(controllers, dict):
        controllers = [controllers]
    dram_reads = dram_writes = 0
    for ctrl in controllers:
        dram = ctrl['dram']; dq = dram['path']+'.'
        burst_bytes = dram['device_bus_width']*dram['devices_per_rank']*dram['burst_length']//8
        rd = int(s[dq+'dramBytesRead']); wr = int(s[dq+'dramBytesWritten'])
        assert rd == int(s[dq+'readBursts'])*burst_bytes, run
        assert wr == int(s[dq+'writeBursts'])*burst_bytes, run
        dram_reads += rd; dram_writes += wr
    transactions = int(s[q+'transactionsStarted'])
    row = dict(ipc=perf['ipc'], instructions=perf['instructions'], cycles=perf['cycles'],
               roi_seconds=seconds, metadata_read_bytes=read_bytes,
               metadata_write_bytes=write_bytes, metadata_total_bytes=read_bytes+write_bytes,
               metadata_MiB=(read_bytes+write_bytes)/2**20,
               metadata_B_per_instruction=(read_bytes+write_bytes)/perf['instructions'],
               metadata_B_per_cycle=(read_bytes+write_bytes)/perf['cycles'],
               metadata_GB_per_second=(read_bytes+write_bytes)/seconds/1e9,
               metadata_transactions=transactions,
               metadata_read_lines=int(s[q+'dataReadLines']),
               metadata_write_lines=int(s[q+'dataWriteLines']),
               read_lines_per_started_transaction=s[q+'dataReadLines']/transactions,
               metadata_normal_priority_wait_events=int(s[q+'normalPriorityWaits']),
               l2_l3_payload_bytes=payload, l2_l3_payload_MiB=payload/2**20,
               l2_l3_payload_GB_per_second=payload/seconds/1e9,
               dram_read_bytes=dram_reads, dram_write_bytes=dram_writes,
               dram_total_bytes=dram_reads+dram_writes,
               dram_MiB=(dram_reads+dram_writes)/2**20,
               dram_GB_per_second=(dram_reads+dram_writes)/seconds/1e9,
               stats_sha256=perf['stats_sha256'], run=str(run))
    return cfg, row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--matrix', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args(); a.matrix = a.matrix.resolve()
    matrix = json.loads((a.matrix/'matrix.json').read_text())
    commands = json.loads((a.matrix/'commands.json').read_text())
    raw = {}; cfgs = {}; status = []; finish = []
    for x in commands:
        run = Path(x['run']); arm, name, _ = run.relative_to(a.matrix).parts
        f = run/'exit-status.json'; e = json.loads(f.read_text()) if f.exists() else {}
        state = ('complete' if e.get('complete') else 'timeout' if e.get('timeout')
                 else 'failed' if f.exists() else 'pending_or_running')
        status.append(dict(workload=name, configuration=arm, status=state))
        if state != 'complete':
            continue
        cfgs[name, arm], raw[name, arm] = metrics(run, matrix)
        finish.append(f.stat().st_mtime)
    names = list(dict.fromkeys(x['workload'] for x in status))
    arms = [f'S{s}W{w}' for s in matrix['sets'] for w in matrix['ways']]
    rows = []; best = []
    import re
    allowed = re.compile(r'\.board\.cache_hierarchy\.l1icaches\[\d+\]\.prefetcher\.prefetchers\[1\]\.(e2dv_enabled|e2dv_sets|e2dv_ways|e2dv_shared_tail|backing_size)')
    for name in names:
        ref = raw.get((name, 'HBE40K')); group = []
        for arm in arms:
            if (name, arm) not in raw:
                continue
            d = raw[name, arm]
            if ref:
                assert all(path == '.board.readfile' or allowed.fullmatch(path)
                           for path, _, _ in differences(cfgs[name, 'HBE40K'], cfgs[name, arm]))
            row = dict(workload=name, configuration=arm, **d)
            for k in ('metadata_total_bytes', 'metadata_read_bytes', 'metadata_write_bytes',
                      'metadata_GB_per_second', 'l2_l3_payload_bytes', 'l2_l3_payload_GB_per_second',
                      'dram_read_bytes', 'dram_write_bytes', 'dram_total_bytes', 'dram_GB_per_second'):
                row['hbe_'+k] = ref[k] if ref else ''
                row[k+'_change_pct'] = 100*(d[k]/ref[k]-1) if ref and ref[k] else ''
            row['speedup_vs_hbe'] = d['ipc']/ref['ipc'] if ref else ''
            rows.append(row); group.append(row)
        if group:
            best.append(max(group, key=lambda r: r['ipc']))
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out/'all-configurations-traffic.csv', rows)
    write_csv(a.out/'best-ipc-configurations-traffic.csv', best)
    write_csv(a.out/'hbe40k-traffic.csv', [dict(workload=n, **raw[n,'HBE40K']) for n in names if (n,'HBE40K') in raw])
    write_csv(a.out/'run-status.csv', status)
    for filename, key in [('metadata-traffic-change-matrix', 'metadata_total_bytes_change_pct'),
                          ('l2-l3-payload-change-matrix', 'l2_l3_payload_bytes_change_pct'),
                          ('dram-traffic-change-matrix', 'dram_total_bytes_change_pct')]:
        write_csv(a.out/(filename+'.csv'), [dict(workload=n, **{
            c:next((r[key] for r in rows if r['workload']==n and r['configuration']==c),'')
            for c in arms}) for n in names])
    live = []
    for f in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            if any(x.startswith(('--outdir='+str(a.matrix)+'/').encode()) for x in f.read_bytes().split(b'\0')):
                live.append(int(f.parent.name))
        except OSError:
            pass
    evidence = dict(snapshot_at=datetime.now().astimezone().isoformat(), completed=len(raw),
                    total=len(commands), failures=sum(x['status'] in ('failed','timeout') for x in status),
                    retries=0, last_completed_at=datetime.fromtimestamp(max(finish)).astimezone().isoformat(),
                    live_gem5_pids=live, aggregate_computed=False,
                    binary_sha256={s:digest(Path(s)) for s in {x['argv'][0] for x in commands}},
                    metadata_source='measurement-core L2 pdipMetadata.bytes, ROI stats block; 64*(dataReadLines+dataWriteLines)',
                    payload_source='l3bus.pktSize measured-core L2 mem_side_port to L3 cpu_side_port, both directions; excludes headers; may include routed snoop responses, do not add snoopTraffic',
                    dram_source='Sum configured memory controllers DRAMInterface.dramBytesRead + dramBytesWritten; issued DRAM bursts, all system requestors; each direction checked against burst count and configured burst size',
                    time_source='ROI simTicks/simFreq; GB/s uses decimal 1e9; MiB uses 2**20',
                    caveat='Metadata is internal L2 array traffic. Do not add it to interconnect payload or interpret it as DRAM traffic. Priority wait events are repeated scheduler checks, not unique blocked cycles.')
    (a.out/'validation.json').write_text(json.dumps(evidence,indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    fig, axes = plt.subplots(3,1,figsize=(15,16))
    for ax,key,title in zip(axes,['metadata_total_bytes_change_pct','l2_l3_payload_bytes_change_pct','dram_total_bytes_change_pct'],
                             ['Internal L2 metadata-array byte change vs HBE40K (%)',
                              'Measured-core L2/L3 pktSize payload byte change vs HBE40K (%)',
                              'System DRAM issued read + write burst bytes change vs HBE40K (%)']):
        table = np.array([[next((r[key] for r in rows if r['workload']==n and r['configuration']==c and r[key]!=''),np.nan)
                           for c in arms] for n in names],dtype=float)
        cmap=plt.get_cmap('RdBu_r').copy();cmap.set_bad('#dddddd')
        bound=max(abs(np.nanmin(table)),abs(np.nanmax(table)),1)
        im=ax.imshow(table,aspect='auto',cmap=cmap,vmin=-bound,vmax=bound)
        ax.set_xticks(range(len(arms)),arms,rotation=50,ha='right')
        ax.set_yticks(range(len(names)),[n.replace('benchbase-','') for n in names])
        for y in range(len(names)):
            for x in range(len(arms)):
                ax.text(x,y,f'{table[y,x]:+.1f}' if np.isfinite(table[y,x]) else '-',ha='center',va='center',fontsize=7)
        ax.set_title(title);fig.colorbar(im,ax=ax,label='Change (%)')
    fig.suptitle('Completed points only; gray = missing point or same-matrix reference; no aggregate')
    fig.tight_layout()
    for ext in ('png','pdf'):
        fig.savefig(a.out/f'traffic-changes.{ext}',dpi=180)
    plt.close(fig)
    print(json.dumps(evidence,indent=2))
    for r in best:
        print(r['workload'],r['configuration'],'meta MiB',round(r['metadata_MiB'],2),
              'meta change',r['metadata_total_bytes_change_pct'],
              'L2/L3 change',r['l2_l3_payload_bytes_change_pct'],
              'DRAM change',r['dram_total_bytes_change_pct'])


if __name__ == '__main__':
    main()
