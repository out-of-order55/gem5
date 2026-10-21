#!/usr/bin/env python3
"""Validate configured observer, epoch closure and exact on/off noninterference."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "03_diagnostics"))
from analyze_phr_stability import analyze, stats_blocks

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--root", type=Path, required=True)
a = p.parse_args()
prefix = "system.cpu.icache.prefetcher.prefetchers1"
evidence = {}
for arm in ("off", "on", "reset"):
    run = a.root / arm
    log = (a.root / (arm + "-launcher.log")).read_text()
    assert log.count("PHR stability smoke exit: exiting with last active thread context (code 0)") == 1
    cfg = json.loads((run / "config.json").read_text())["system"]["cpu"]["icache"]["prefetcher"]["prefetchers"][1]
    assert cfg["path"] == prefix
    assert bool(cfg["phr_stability_db"]) == (arm != "off")
    blocks = stats_blocks(run / "stats.txt")
    if arm == "off":
        assert not (run / "phr.sqlite").exists()
        continue
    with sqlite3.connect(f"file:{(run / 'phr.sqlite').resolve()}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        epochs = list(db.execute("SELECT * FROM counters ORDER BY epoch"))
        # gem5 resets statistics at simulation startup without dumping a block.
        # Its empty initialization epoch must exist but has no stats partner.
        if len(epochs) == len(blocks) + 1:
            assert all(epochs[0][k] == 0 for k in ("queries", "fecs", "calls", "returns", "conds", "missing", "boundary"))
            epochs = epochs[1:]
        assert len(epochs) == len(blocks), (arm, len(epochs), len(blocks))
        for epoch, s in zip(epochs, blocks):
            n, cycles = db.execute("SELECT COUNT(*),COALESCE(SUM(stall_cycles),0) FROM fec WHERE epoch=?", (epoch["epoch"],)).fetchone()
            assert n == epoch["fecs"] == int(s[prefix + ".finalizedFECs"])
            assert cycles == int(s[prefix + ".fecDecodeStallCycles"])
        summary, _, _, roi, meta = analyze(db, epochs[-1]["epoch"], arm)
        assert all(s["valid"] > 0 for s in summary)
        assert all(epochs[-1][k] > 0 for k in ("queries", "fecs", "calls", "returns", "conds"))
        assert meta["history_stage"].startswith("commit_only")
        assert all(0 <= r[k] < (1 << 23) for r in roi for k in ("global_sig", "local_sig", "call_sig", "call_global", "call_cond"))
        evidence[arm] = dict(epochs=len(epochs), counters=[dict(e) for e in epochs], modes=summary)
off = stats_blocks(a.root / "off/stats.txt")[-1]
on = stats_blocks(a.root / "on/stats.txt")[-1]
# Compare all functional core/prefetch scalar counters, including RNG-dependent
# PDIP training. Ignore host time and non-scalar distribution formatting.
keys = [k for k in off if (k.startswith("system.cpu.") and not k.endswith("pwrStateResidencyTicks::UNDEFINED"))]
assert {k: off[k] for k in keys} == {k: on[k] for k in keys}, [k for k in keys if off[k] != on[k]][:30]
residual = []
for proc in Path("/proc").glob("[0-9]*/cmdline"):
    try:
        argv = [x.decode(errors="replace") for x in proc.read_bytes().split(b"\0") if x]
    except OSError:
        continue
    if argv and Path(argv[0]).name == "gem5.fast" and any(str(a.root.resolve()) in x for x in argv):
        residual.append(str(proc))
assert not residual
result = dict(passed=True, smoke_runs=3, configured_instance=prefix,
    exact_noninterference_counters=len(keys), residual_processes=residual, evidence=evidence)
(a.root / "smoke-validation.json").write_text(json.dumps(result, indent=2) + "\n")
print("PASS: 3/3 smoke; DB/stat/epoch closure; all modes nonzero; exact on/off core and prefetch counters; no residual gem5")
