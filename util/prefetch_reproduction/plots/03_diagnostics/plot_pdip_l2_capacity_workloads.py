#!/usr/bin/env python3
"""Create one IPC/speedup heatmap per workload from a validated capacity run."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--analysis', type=Path, required=True,
                        help='Existing analysis directory containing per-workload.csv')
    args = parser.parse_args()
    analysis = args.analysis.resolve()
    source = analysis/'per-workload.csv'
    with source.open(newline='') as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 231:
        raise ValueError(f'Expected 231 validated rows, got {len(rows)}')
    sizes = sorted({int(r['bytes'])//1024 for r in rows})
    ways = sorted({int(r['ways']) for r in rows})
    if sizes != [4, 8, 16, 24, 32, 40, 80] or ways != [4, 8, 16]:
        raise ValueError(f'Unexpected sweep geometry: sizes={sizes}, ways={ways}')
    workloads = sorted({r['workload'] for r in rows})
    if len(workloads) != 11:
        raise ValueError(f'Expected 11 workloads, got {len(workloads)}')
    out = analysis/'workloads'
    out.mkdir(exist_ok=False)
    for workload in workloads:
        subset = [r for r in rows if r['workload'] == workload]
        if len(subset) != 21:
            raise ValueError(f'{workload}: expected 21 configurations, got {len(subset)}')
        by_geometry = {(int(r['bytes'])//1024, int(r['ways'])): r for r in subset}
        reference = float(by_geometry[40, 16]['ipc'])
        ipc = np.array([[float(by_geometry[s, w]['ipc']) for w in ways] for s in sizes])
        speedup = ipc/reference
        delta = 100*(speedup-1)
        limit = max(0.5, float(np.max(np.abs(delta))))
        fig, ax = plt.subplots(figsize=(8.8, 6.0), layout='constrained')
        image = ax.imshow(delta, cmap='RdYlGn', aspect='auto',
                          vmin=-limit, vmax=limit)
        ax.set_xticks(range(len(ways)), [f'{w}-way' for w in ways])
        ax.set_yticks(range(len(sizes)), [f'{s}KiB' for s in sizes])
        ax.set_xlabel('L2 backing associativity')
        ax.set_ylabel('L2 backing capacity')
        ax.set_title(f"{workload}: IPC and speedup\nReference 40KiB/16-way, IPC={reference:.6f}")
        for i in range(len(sizes)):
            for j in range(len(ways)):
                ax.text(j, i, f'{ipc[i,j]:.5f}\n{100*speedup[i,j]:.2f}%',
                        ha='center', va='center', color='black', fontsize=9)
        fig.colorbar(image, ax=ax, label='IPC speedup (%)')
        stem = workload.replace('.', '_').replace('-', '_')
        fig.savefig(out/(stem+'-ipc-speedup.png'), dpi=180)
        fig.savefig(out/(stem+'-ipc-speedup.pdf'))
        plt.close(fig)
    print(f'Generated {2*len(workloads)} figures in {out}')


if __name__ == '__main__':
    main()
