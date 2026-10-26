#!/usr/bin/env python3
"""Read-only address and event-chain analysis of accepted overflow smoke DBs."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess

MASK64 = (1 << 64) - 1
MASK48 = (1 << 48) - 1


def hex64(value):
    return f'0x{value & MASK64:016x}'


def write_csv(path, rows):
    with path.open('w') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--checkpoint', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    root = a.root.resolve()
    accepted = json.loads((root / 'analysis-final/validation.json').read_text())
    assert accepted['passed'] and accepted['completed'] == accepted['expected'] == 9
    pairs, chains = [], []
    integrity = {}
    chosen = []
    for arm in ('direct', 'hier_compressed', 'hier_buffered'):
        path = root / 'trace' / arm / 'pdip.sqlite.core1'
        # Analysis must use the already accepted, unchanged database.
        assert hashlib.sha256(path.read_bytes()).hexdigest() == accepted['artifact_sha256'][str(path.relative_to(root))]
        db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        integrity[arm] = 'ok'
        db.row_factory = sqlite3.Row
        events = list(db.execute('SELECT * FROM pdip_target_overflow_events ORDER BY id'))
        for (source, target), count in Counter((e['source'], e['target']) for e in events).items():
            s, t = source & MASK64, target & MASK64
            assert all((v & MASK48) | (0xffff000000000000 if v & (1 << 47) else 0) == v for v in (s, t))
            pairs.append(dict(workload='benchbase-twitter', sid=3, arm=arm,
                source_va=hex64(s), target_va=hex64(t), rejections=count,
                raw_xor_width=((s >> 6) ^ (t >> 6)).bit_length(),
                low48_xor_width=(((s & MASK48) >> 6) ^ ((t & MASK48) >> 6)).bit_length()))
        if arm != 'hier_compressed':
            db.close()
            continue
        config = json.loads((root / 'trace' / arm / 'config.json').read_text())
        assert config['board']['processor']['cores'][1]['core']['clk_domain'] == 'board.clk_domain'
        period = config['board']['clk_domain']['clock'][0]
        key_events = defaultdict(list)
        for k in db.execute("SELECT * FROM key_semantics_events WHERE action='fec'"):
            key_events[(k['epoch'], k['tick'], k['training_key'], k['training_target'])].append(k)
        selected_keys = []
        for e in events:
            matches = key_events[(e['fec_epoch'], e['tick'], e['source'], e['target'])]
            assert len(matches) == 1 and not e['metadata_replay']
            selected_keys.append((e, matches[0]))
        ftqs = sorted({k[f] for _, k in selected_keys for f in ('ftq', 'source_ftq')})
        query = "SELECT * FROM key_semantics_events WHERE action='lookup' AND core=1 AND tid=0 AND ftq IN (" + ','.join('?' for _ in ftqs) + ')'
        lookup = {k['ftq']: k for k in db.execute(query, ftqs)}
        for e, k in selected_keys:
            source, target = lookup[k['source_ftq']], lookup[k['ftq']]
            assert source['tick'] == k['source_lookup_tick']
            assert source['table_lookup_key'] == k['source_lookup_key'] == e['source']
            assert k['source_lookup_matches'] == k['trigger_valid'] == 1
            assert target['table_lookup_key'] == e['target']
            chains.append(dict(workload='benchbase-twitter', sid=3, arm=arm,
                overflow_row=e['id'], fec_row=k['id'], source_ftq=k['source_ftq'],
                target_ftq=k['ftq'], source_branch_seq=k['source_branch_seq'],
                source_va=hex64(e['source']), branch_pc=hex64(k['event_trigger_pc']),
                target_va=hex64(e['target']), target_start_pc=hex64(target['ftq_start']),
                source_lookup_tick=source['tick'], event_tick=k['event_tick'],
                target_insert_tick=target['tick'], rejection_tick=e['tick'],
                clock_period_ticks=period,
                event_to_target_insert_cycles=(target['tick'] - k['event_tick']) / period,
                lookup_to_target_insert_cycles=(target['tick'] - source['tick']) / period,
                event_to_rejection_cycles=(e['tick'] - k['event_tick']) / period))
            if e['id'] in (1, 6):
                chosen.append(dict(e))
        db.close()
    a.out.mkdir(parents=True, exist_ok=False)
    write_csv(a.out / 'address-pairs.csv', pairs)
    write_csv(a.out / 'event-chains.csv', chains)
    user = chosen[0]
    assert user['target'] > 0
    memory = a.checkpoint / 'board.physmem.store0.pmem'
    with gzip.open(memory, 'rb') as f:
        f.seek(user['target_physical_line'])
        code = f.read(128)
    # The source PC seen in the reverse chain is at offset0x3d in this line.
    assert code[56:63] == bytes.fromhex('b8010000000f05')
    (a.out / 'checkpoint-user-code.bin').write_bytes(code)
    command = ['objdump', '-D', '-b', 'binary', '-m', 'i386:x86-64',
               '--adjust-vma=' + hex64(user['target']), str(a.out / 'checkpoint-user-code.bin')]
    disassembly = subprocess.check_output(command, text=True)
    (a.out / 'checkpoint-user-code.asm').write_text(disassembly)
    validation = dict(passed=True, source='accepted smoke artifacts only; no new simulation',
        integrity=integrity, exact_event_chains=len(chains),
        pair_counts={arm: sum(x['rejections'] for x in pairs if x['arm'] == arm) for arm in integrity},
        event_to_insert_cycle_counts=dict(Counter(str(x['event_to_target_insert_cycles']) for x in chains)),
        checkpoint=str(a.checkpoint.resolve()), physical_line=hex64(user['target_physical_line']),
        user_line=hex64(user['target']), syscall_pc=hex64(user['target'] + 61),
        checkpoint_bytes_56_to_62=code[56:63].hex(), checkpoint_extract_sha256=hashlib.sha256(code).hexdigest(),
        interpretation='checkpoint bytes are consistent with EAX=1; syscall at the exact recorded source PC',
        limitations=['No runtime opcode trace: bytes are from the input checkpoint, using the measured PA mapping.',
                     'Low48 widths are an offline representation calculation, not an implemented codec.',
                     'Buffered mode lacks selected-trigger identity/timestamps in these DBs.',
                     'passive_fec_events.timely_selected is hardcoded false at the active record call; do not use it to infer buffered selection.'])
    (a.out / 'validation.json').write_text(json.dumps(validation, indent=2) + '\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6.8, 3.6))
    ax.bar(['SYSRET to user', 'User to kernel entry'], [chains[0]['event_to_target_insert_cycles'],
        next(c['event_to_target_insert_cycles'] for c in chains if c['overflow_row'] == 6)])
    ax.set_ylabel('Applied event to target FTQ insertion (cycles)')
    ax.set_title('Twitter SP3: large VA spans, adjacent control-flow events')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(a.out / ('event-to-ftq.' + ext), dpi=160)
    plt.close(fig)
    print(json.dumps(validation, indent=2))


if __name__ == '__main__':
    main()
