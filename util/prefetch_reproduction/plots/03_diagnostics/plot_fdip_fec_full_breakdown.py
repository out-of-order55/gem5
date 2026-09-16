#!/usr/bin/env python3
import csv
from pathlib import Path
import matplotlib.pyplot as plt

ROOT = Path('results/prefetch_reproduction/03_diagnostics/fdip-quick-fec-breakdown-v4')
SRC = ROOT / 'fec-history-breakdown.csv'
OUT = ROOT / 'fec-line-breakdown-full-cycle-detailed'
FIELDS = ('staticHistoryFecLines', 'oneShotFecLines', 'fecBiasedDynamicLines',
          'balancedDynamicFecLines', 'nonFecBiasedDynamicLines')
NAMES = ('Static FEC', 'One-shot FEC', 'FEC-biased dynamic',
         'Balanced dynamic', 'non-FEC-biased dynamic')
COLORS = ('#4c78a8', '#e45756', '#f58518', '#54a24b', '#b279a2')
rows = [r for r in csv.DictReader(SRC.open()) if r['workload'] != 'Overall']
total = {f: sum(int(r[f]) for r in rows) for f in FIELDS}
rows.append({'workload': 'Overall', **{f: str(total[f]) for f in FIELDS}})
with OUT.with_suffix('.csv').open('w', newline='') as fp:
    w = csv.DictWriter(fp, fieldnames=('workload', *FIELDS)); w.writeheader(); w.writerows(rows)
labels = [r['workload'] for r in rows]; x = list(range(len(labels))); bottom = [0.0] * len(rows)
fig, ax = plt.subplots(figsize=(15, 7))
for field, name, color in zip(FIELDS, NAMES, COLORS):
    vals = [int(r[field]) for r in rows]
    denom = [sum(int(r[f]) for f in FIELDS) for r in rows]
    pct = [100.0*v/d for v, d in zip(vals, denom)]
    ax.bar(x, pct, bottom=bottom, color=color, label=name)
    for i, p in enumerate(pct):
        if p >= 3.0:
            ax.text(i, bottom[i] + p/2, f'{p:.1f}%', ha='center', va='center', color='white', fontsize=9)
    bottom = [a+b for a,b in zip(bottom, pct)]
ax.set_ylim(0, 100); ax.set_ylabel('Share of FEC lines (%)')
ax.set_title('FDIP quick-checkpoint FEC-line breakdown (full-cycle history)')
ax.set_xticks(x, labels, rotation=35, ha='right'); ax.legend(frameon=False, ncol=3)
fig.tight_layout(); fig.savefig(OUT.with_suffix('.png'), dpi=220); fig.savefig(OUT.with_suffix('.pdf'))
print(f'wrote {OUT}.csv/.png/.pdf')
