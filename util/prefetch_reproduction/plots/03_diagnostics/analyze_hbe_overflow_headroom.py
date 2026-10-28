#!/usr/bin/env python3
"""Audit completed v6 HBE overflows and model a proposed 80-bit escape row.

This is offline analysis. The escape row is a packing model, not a change to
gem5, an integrated codec validation, or an estimate of achievable IPC gain.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def packing_model():
    # Retain the existing count-code, NRU, and tag locations. Unused raw count
    # code 5 denotes ONE fixed-width59 target, so width bits become payload.
    # delta[12:70], mask[71:74], confidence[75:76], bit77 spare.
    tested = 0
    for delta in (-(1 << 58), -(1 << 58)+1, -(1 << 57), -1,
                  1, 1 << 57, (1 << 58)-1):
        for mask in range(16):
            for confidence in range(4):
                tag, nru = 1023, 1
                value = (1 | (nru << 1) | (tag << 2) | (1 << 78)
                         | ((delta & ((1 << 59)-1)) << 12)
                         | (mask << 71) | (confidence << 75))
                encoded = value.to_bytes(10, 'little')
                value = int.from_bytes(encoded, 'little')
                code = (value >> 12) & ((1 << 59)-1)
                decoded = code - (1 << 59) if code & (1 << 58) else code
                require(((value & 1) << 2) | ((value >> 78) & 3) == 5,
                        'escape marker collision')
                require(decoded == delta and ((value >> 71) & 15) == mask
                        and ((value >> 75) & 3) == confidence
                        and ((value >> 2) & 1023) == tag
                        and ((value >> 1) & 1) == nru, 'packing model failed')
                tested += 1
    return dict(passed=True, modeled_roundtrips=tested, bytes=10,
                escape_raw_count=5, implicit_target_count=1,
                implicit_delta_width=59, delta_offset=12, mask_offset=71,
                confidence_offset=75, used_bits=79, spare_bits=1,
                scope='Standalone arithmetic model only; existing gem5 rejects count5.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    root, out = a.root.resolve(), a.out.resolve()
    require(not out.exists(), 'new output directory required')
    acceptance = root/'analysis/validation.json'
    valid = json.loads(acceptance.read_text())
    require(valid['passed'] and valid['completed'] == valid['total'] == 44,
            'full source matrix must pass acceptance first')
    binary = root/'binary/gem5.fast'
    require(sha(binary) == valid['binary_sha256'], 'binary fingerprint mismatch')
    sys.path.insert(0, str(root/'runtime/util/prefetch_reproduction'))
    from common import stats_blocks
    reference = root/'inputs/fdip-reference.csv'
    order = [r['workload'] for r in csv.DictReader(reference.open())]
    paths = list(root.glob('formal/results/*/hier_buffer_encode/simpoint-*/config.json'))
    require(len(paths) == len(order) == 11, '11 HBE points required')
    fields = ('criticalBlocks', 'trainingEvents', 'targetAddressOverflows',
              'targetAddressOverflowsVaWidth', 'targetAddressOverflowsVaPayload',
              'targetAddressOverflowsVaSelected', 'targetEncodingVictimEvictions')
    directions = ('LowToLow', 'LowToHigh', 'HighToLow', 'HighToHigh')
    rows, totals = [], Counter()
    artifacts = {str(path): sha(path) for path in (acceptance, binary, reference)}
    for path in paths:
        run = path.parent
        pf = json.loads(path.read_text())['board']['cache_hierarchy']['l1icaches'][1]['prefetcher']['prefetchers'][1]
        require(pf['source_relative_target_encoding'] and pf['source_virtualization']
                and pf['buffered_trigger_training'] and pf['local_entries'] == 512
                and pf['backing_size'] == 40960
                and pf['target_encoding_payload_bits'] == 60
                and pf['target_mask_bits'] == 4
                and pf['target_encoding_confidence_bits'] == 2, 'wrong HBE config')
        status = json.loads((run/'exit-status.json').read_text())
        require(status['complete'] and status['exit_code'] == 0
                and not status.get('timed_out', False), 'failed run')
        require((run/'gem5.log').read_text().count('end of SimPoint interval') == 1,
                'completion marker missing')
        blocks = stats_blocks(run/'stats.txt')
        require(len(blocks) == 2, 'warmup/ROI blocks required')
        stats, prefix = blocks[-1], pf['path']+'.'
        counts = {field: int(stats[prefix+field]) for field in fields}
        counts.update({'width59': int(stats[prefix+'targetAddressOverflowVaWidths::Bits59'])})
        widths = sum(int(stats[prefix+'targetAddressOverflowVaWidths::Bits'+str(i)])
                     for i in range(65))
        counts.update({d: int(stats[prefix+'targetAddressOverflowVaDirections::'+d])
                       for d in directions})
        require(counts['targetAddressOverflows'] == counts['targetAddressOverflowsVaWidth']
                + counts['targetAddressOverflowsVaPayload'], 'reason closure')
        require(widths == sum(counts[d] for d in directions)
                == counts['targetAddressOverflowsVaPayload'], 'histogram closure')
        require(counts['targetAddressOverflowsVaWidth'] == 0
                and counts['targetAddressOverflowsVaSelected'] <= widths
                and counts['targetAddressOverflows'] <= counts['criticalBlocks'],
                'invalid counts or scope')
        totals.update(counts)
        rows.append(dict(workload=run.parents[1].name,
                         sid=int(run.name.split('-')[-1]), **counts,
                         overflow_candidate_pct=100*counts['targetAddressOverflows']
                                                /counts['criticalBlocks']))
        for name in ('config.json', 'stats.txt', 'gem5.log', 'exit-status.json'):
            artifacts[str(run/name)] = sha(run/name)
    require({r['workload'] for r in rows} == set(order), 'workload scope mismatch')
    rows.sort(key=lambda row: order.index(row['workload']))
    summary = dict(totals, overflow_candidate_pct=100*totals['targetAddressOverflows']
                   /totals['criticalBlocks'])
    model = packing_model()
    out.mkdir(parents=True)
    with (out/'per-workload.csv').open('w', newline='') as stream:
        w = csv.DictWriter(stream, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    report = dict(passed=True, completed=11, total=11,
                  generated_at=datetime.now().astimezone().isoformat(),
                  summary=summary, proposed_packing_model=model,
                  artifact_sha256=artifacts,
                  limits=['Counts are rejected training operations, not distinct pairs.',
                          'Selected overflows are sampled operations, not useful prefetches.',
                          'No counter measures alternative encodable timely triggers.',
                          'Escape mode may displace useful short targets; IPC gain is unknown.',
                          'No gem5 source changes or new measurements in this analysis.'])
    (out/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
    lines = ['| Workload | Candidate operations | Overflow | Sampled overflow | Overflow / candidates |',
             '|---|---:|---:|---:|---:|']
    for row in rows + [dict(workload='Pooled', **summary)]:
        lines.append(f"| {row['workload']} | {row['criticalBlocks']} | "
                     f"{row['targetAddressOverflows']} | {row['targetAddressOverflowsVaSelected']} | "
                     f"{row['overflow_candidate_pct']:.3f}% |")
    (out/'per-workload.md').write_text('\n'.join(lines)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    labels = [w.replace('benchbase-', '').replace('.no_security_features', '')
              .replace('.final', '').replace('.dacapo-new', '') for w in order]+['Pooled']
    fig, ax = plt.subplots(figsize=(12, 4.6))
    values = [row['overflow_candidate_pct'] for row in rows]+[summary['overflow_candidate_pct']]
    bars = ax.bar(labels, values, color=['#4C78A8']*11+['#F58518'])
    ax.bar_label(bars, fmt='%.1f%%', padding=3, fontsize=9)
    ax.set_ylabel('Overflow / eligible critical training operations (%)')
    ax.set_title('HBE v6, PTW off: all observed overflows need signed delta59 + mask4 + confidence2')
    ax.tick_params(axis='x', rotation=30); ax.set_ylim(0, max(values)*1.2)
    ax.grid(axis='y', alpha=.2); ax.set_axisbelow(True); fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(out/('overflow-headroom.'+ext), dpi=170)
    plt.close(fig)
    print(json.dumps(dict(passed=True, summary=summary, proposed_packing_model=model), indent=2))


if __name__ == '__main__':
    main()
