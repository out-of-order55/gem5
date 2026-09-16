#!/usr/bin/env python3
import csv
from pathlib import Path
import matplotlib.pyplot as plt

ROOT = Path('results/prefetch_reproduction/03_diagnostics/fdip-quick-fec-breakdown-v4')
src = ROOT / 'fec-history-breakdown.csv'
out = ROOT / 'fec-line-breakdown-full-cycle'
fields = ('staticHistoryFecLines', 'oneShotFecLines', 'fecBiasedDynamicLines', 'balancedDynamicFecLines', 'nonFecBiasedDynamicLines')
rows = list(csv.DictReader(src.open()))
merged = []
for row in rows:
    static = int(row['staticHistoryFecLines'])
    dynamic = sum(int(row[f]) for f in fields[1:])
    merged.append({'workload': row['workload'], 'Static FEC': static, 'Dynamic FEC': dynamic})
with out.with_suffix('.csv').open('w', newline='') as fp:
    w = csv.DictWriter(fp, fieldnames=('workload', 'Static FEC', 'Dynamic FEC'))
    w.writeheader(); w.writerows(merged)
labels = [r['workload'] for r in merged]
static = [r['Static FEC'] for r in merged]
dynamic = [r['Dynamic FEC'] for r in merged]
totals = [a + b for a, b in zip(static, dynamic)]
fig, ax = plt.subplots(figsize=(14, 7)); x = list(range(len(labels)))
sp = [100*a/t for a,t in zip(static, totals)]
dp = [100*b/t for b,t in zip(dynamic, totals)]
ax.bar(x, sp, color='#4c78a8', label='Static FEC')
ax.bar(x, dp, bottom=sp, color='#f58518', label='Dynamic FEC')
for i, (a, b, t) in enumerate(zip(static, dynamic, totals)):
    ax.text(i, sp[i]/2, f'{sp[i]:.1f}%', ha='center', va='center', color='white')
    ax.text(i, sp[i]+dp[i]/2, f'{dp[i]:.1f}%', ha='center', va='center', color='white')
ax.set_ylim(0, 100); ax.set_ylabel('Share of FEC lines (%)')
ax.set_title('FDIP quick-checkpoint FEC-line breakdown (full-cycle line history)')
ax.set_xticks(x, labels, rotation=35, ha='right'); ax.legend(frameon=False)
fig.tight_layout(); fig.savefig(out.with_suffix('.png'), dpi=220); fig.savefig(out.with_suffix('.pdf'))
print(f'wrote {out}.csv/.png/.pdf')
