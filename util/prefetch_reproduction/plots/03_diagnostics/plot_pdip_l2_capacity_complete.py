#!/usr/bin/env python3
"""Validate and plot a merged, complete PDIP L2 capacity matrix."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_pdip_l2_capacity as runner


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def write_csv(path, rows):
    with Path(path).open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=runner.DEFAULT_REFERENCE.parent /
                        'pdip-l2-capacity-20261104-103154')
    parser.add_argument('--retry', type=Path, required=True)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    source, retry = args.source.resolve(), args.retry.resolve()
    provenance = json.loads((source/'provenance.json').read_text())
    if digest(source/'binary/gem5.fast') != provenance['binary_sha256']:
        raise ValueError('frozen source binary hash mismatch')
    if digest(source/'commands.json') != provenance['commands_sha256']:
        raise ValueError('original command manifest changed')
    source_tasks = json.loads((source/'commands.json').read_text())
    retry_status = json.loads((retry/'run-status.json').read_text())
    if retry_status.get('state') != 'complete' or retry_status.get('complete') != 69:
        raise ValueError(f'retry run is not complete: {retry_status}')
    if retry_status.get('failed') or retry_status.get('residual_processes'):
        raise ValueError('retry has failed configurations or residual processes')
    retry_provenance = json.loads((retry/'provenance.json').read_text())
    if (Path(retry_provenance['source']).resolve() != source or
            retry_provenance['binary_sha256'] != provenance['binary_sha256']):
        raise ValueError('retry source or frozen binary differs from original matrix')

    # Recheck the inputs and the runtime Python configuration used by gem5.
    for item in json.loads((source/'external-inputs.json').read_text()):
        stat = Path(item['path']).stat()
        identity = [stat.st_dev, stat.st_ino, stat.st_size,
                    stat.st_mtime_ns, stat.st_ctime_ns]
        if identity != item['identity']:
            raise ValueError('frozen input changed: ' + item['path'])
    for name, expected in provenance['file_hashes'].items():
        path = Path(name)
        if path.is_relative_to(runner.REPO/'gem5-configs') and digest(path) != expected:
            raise ValueError('runtime gem5 configuration changed: ' + name)

    retry_tasks = json.loads((retry/'commands.json').read_text())
    retry_map = {}
    for task in retry_tasks:
        key = (task['workload'], task['bytes'], task['ways'], task['sid'])
        if key in retry_map:
            raise ValueError('duplicate retry task: ' + repr(key))
        retry_map[key] = task

    chosen, rows, needed_retry = {}, [], set()
    keys = set()
    for original in source_tasks:
        key = (original['workload'], original['bytes'], original['ways'], original['sid'])
        if key in keys:
            raise ValueError('duplicate source task: ' + repr(key))
        keys.add(key)
        candidates = [original]
        if key in retry_map:
            candidates.append(retry_map[key])
        accepted = None
        errors = []
        for task in candidates:
            try:
                config, stats = runner.check(task, provenance)
                accepted = (task, config, stats)
                break
            except (OSError, AssertionError, KeyError, ValueError) as error:
                errors.append(repr(error))
        if accepted is None:
            raise ValueError(f'no accepted result for {key}: {errors}')
        task, config, stats = accepted
        if task is not original:
            needed_retry.add(key)
        board = config
        cpu = board['processor']['cores'][1]['core']['path']
        ipc = stats[cpu+'.thread_0.numInsts'] / stats[cpu+'.numCycles']
        chosen[key] = str(Path(task['run']).resolve())
        rows.append(dict(workload=task['workload'], sid=task['sid'],
            backing_kib=task['bytes']//1024, backing_bytes=task['bytes'],
            ways=task['ways'], entries=task['entries'], ipc=ipc))
    expected_geometries = {tuple(x) for x in provenance['geometry']}
    if len(keys) != 264 or len(rows) != 264:
        raise ValueError(f'expected 264 source configurations, got {len(keys)} keys / {len(rows)} accepted')
    workloads = sorted({r['workload'] for r in rows})
    if len(workloads) != 11:
        raise ValueError(f'expected 11 workloads, found {workloads}')
    for workload in workloads:
        actual = {(r['backing_bytes'], r['ways']) for r in rows if r['workload'] == workload}
        if actual != expected_geometries:
            raise ValueError(f'{workload} geometry mismatch: {actual ^ expected_geometries}')
    if set(retry_map) != needed_retry:
        raise ValueError('retry task set does not match the unaccepted original task set')

    reference = {w: next(r['ipc'] for r in rows if r['workload'] == w
                         and r['backing_bytes'] == 40960 and r['ways'] == 16)
                 for w in workloads}
    detail = []
    geomean = []
    for row in rows:
        ratio = row['ipc'] / reference[row['workload']]
        detail.append(dict(**row, reference_ipc=reference[row['workload']],
                            ipc_speedup=ratio, speedup_pct=100*(ratio-1)))
    for size, ways in sorted(expected_geometries):
        ratios = [next(x['ipc_speedup'] for x in detail if x['workload'] == w
                       and x['backing_bytes'] == size and x['ways'] == ways)
                  for w in workloads]
        value = math.exp(sum(math.log(x) for x in ratios) / len(ratios))
        geomean.append(dict(backing_kib=size//1024, ways=ways,
                            geomean_speedup=value, geomean_speedup_pct=100*(value-1),
                            workloads=len(workloads)))

    out = (args.out or retry / ('analysis-complete-matrix-' +
           datetime.now().strftime('%Y%m%d-%H%M%S'))).resolve()
    out.mkdir(parents=True, exist_ok=False)
    detail.sort(key=lambda x: (x['workload'], x['backing_kib'], x['ways']))
    write_csv(out/'per-workload.csv', detail)
    write_csv(out/'geomean.csv', geomean)
    figure_dir = out/'workloads'
    figure_dir.mkdir()
    sizes, ways_list = (4, 8, 16, 24, 32, 40), (4, 8, 16, 32)
    for workload in workloads:
        subset = [x for x in detail if x['workload'] == workload]
        by_geometry = {(x['backing_kib'], x['ways']): x for x in subset}
        speed = np.array([[by_geometry[s, w]['ipc_speedup'] for w in ways_list]
                          for s in sizes])
        ipc = np.array([[by_geometry[s, w]['ipc'] for w in ways_list]
                        for s in sizes])
        loss = 100*(1-speed)
        limit = max(1.0, float(np.max(np.abs(loss))))
        fig, ax = plt.subplots(figsize=(9.4, 6.2), layout='constrained')
        image = ax.imshow(loss, cmap='RdYlGn_r', aspect='auto',
                          vmin=-limit, vmax=limit)
        ax.set_xticks(range(4), [f'{w}-way' for w in ways_list])
        ax.set_yticks(range(6), [f'{s}KiB' for s in sizes])
        ax.set_xlabel('Backing associativity')
        ax.set_ylabel('Backing capacity')
        ax.set_title(f'{workload}: IPC speedup vs 40KiB / 16-way\n'
                     f'Reference IPC = {reference[workload]:.6f}; labels show IPC and speedup')
        for i in range(6):
            for j in range(4):
                ax.text(j, i, f"{ipc[i,j]:.4f}\n{100*speed[i,j]:.2f}%",
                        ha='center', va='center', color='black', fontsize=9)
        fig.colorbar(image, ax=ax, label='IPC loss (%)  [negative = speedup]')
        stem = workload.replace('.', '_').replace('-', '_')
        fig.savefig(figure_dir/(stem+'-ipc-speedup.png'), dpi=180)
        fig.savefig(figure_dir/(stem+'-ipc-speedup.pdf'))
        plt.close(fig)

    matrix = np.array([[next(x['geomean_speedup'] for x in geomean
                             if x['backing_kib'] == s and x['ways'] == w)
                        for w in ways_list] for s in sizes])
    limit = max(1.0, float(np.max(np.abs(100*(1-matrix)))))
    fig, ax = plt.subplots(figsize=(9.4, 6.2), layout='constrained')
    image = ax.imshow(100*(1-matrix), cmap='RdYlGn_r', aspect='auto',
                      vmin=-limit, vmax=limit)
    ax.set_xticks(range(4), [f'{w}-way' for w in ways_list])
    ax.set_yticks(range(6), [f'{s}KiB' for s in sizes])
    ax.set_xlabel('Backing associativity')
    ax.set_ylabel('Backing capacity')
    ax.set_title('GeoMean IPC speedup across 11 workloads\nReference: each workload at 40KiB / 16-way')
    for i in range(6):
        for j in range(4):
            ax.text(j, i, f'{100*matrix[i,j]:.2f}%', ha='center', va='center', color='black')
    fig.colorbar(image, ax=ax, label='GeoMean IPC loss (%)  [negative = speedup]')
    fig.savefig(out/'geomean-ipc-speedup.png', dpi=190)
    fig.savefig(out/'geomean-ipc-speedup.pdf')
    plt.close(fig)

    artifacts = {}
    for row in detail:
        key = (row['workload'], row['backing_bytes'], row['ways'], row['sid'])
        path = Path(chosen[key])
        artifacts[str(path)] = {n: digest(path/n) for n in
                                ('gem5.log', 'exit-status.json', 'stats.txt', 'config.json')}
    validation = dict(passed=True, complete=264, total=264, workload_count=11,
        configurations_per_workload=24, retry_complete=retry_status['complete'],
        retry_failed=retry_status['failed'], retry_ended_at=retry_status['ended_at'],
        retry_residual_processes=retry_status['residual_processes'],
        source=str(source), retry=str(retry), reference='same workload, same binary, 40KiB/16-way',
        formula='IPC=core1 committed instructions/core1 cycles; speedup=candidate IPC/reference IPC; GeoMean over 11 equally weighted fixed SimPoints',
        selected_run_paths={repr(k): v for k, v in chosen.items()}, artifact_sha256=artifacts)
    (out/'validation.json').write_text(json.dumps(validation, indent=2)+'\n')
    print(json.dumps(dict(passed=True, workloads=workloads, complete=264,
                          output=str(out), reference='same workload 40KiB/16-way'), indent=2))


if __name__ == '__main__':
    main()
