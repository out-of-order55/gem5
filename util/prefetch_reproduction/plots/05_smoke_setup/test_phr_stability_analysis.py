#!/usr/bin/env python3
"""Directed tests: future-training leakage, missing contexts and key folding."""
import sqlite3
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "03_diagnostics"))
from analyze_phr_stability import analyze, combine

FIELDS = "id epoch tid domain ftn pline vline query_id query_epoch query_order train_order query_tick miss_tick refill_tick finalize_tick stall_cycles high_cost backend_stalled global_sig local_sig call_sig global_valid call_valid global_tick local_tick call_tick call_global call_cond".split()


class TemporalReplay(unittest.TestCase):
    def fixture(self, samples):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE metadata(key TEXT,value TEXT)")
        db.executemany("INSERT INTO metadata VALUES(?,?)", [("schema", "1"), ("clock_period", "10")])
        db.execute("CREATE TABLE counters(epoch INTEGER, queries INTEGER, fecs INTEGER, calls INTEGER, returns INTEGER, conds INTEGER, missing INTEGER, boundary INTEGER)")
        db.execute("CREATE TABLE fec(" + ",".join(f + " INTEGER" for f in FIELDS) + ")")
        for n, sample in enumerate(samples, 1):
            r = dict.fromkeys(FIELDS, 0)
            r.update(id=n, tid=0, domain=0, ftn=n, pline=4096, vline=8192,
                query_id=n, query_tick=100, miss_tick=150, refill_tick=200,
                finalize_tick=300, stall_cycles=3, global_sig=1, global_valid=1,
                call_valid=1, call_sig=1, call_global=1)
            r.update(sample)
            db.execute("INSERT INTO fec VALUES(" + ",".join("?" for _ in FIELDS) + ")", [r[f] for f in FIELDS])
        db.execute("INSERT INTO counters VALUES(0,5,?,1,1,1,?,0)",
            (len(samples), sum(s.get("query_id", 1) == 0 for s in samples)))
        return db

    def test_no_future_training_and_invalid_breaks_adjacency(self):
        db = self.fixture([
            dict(query_order=10, train_order=40),
            dict(query_order=20, train_order=50),
            dict(query_order=60, train_order=70),
            dict(query_id=0, query_order=0, train_order=80),
            dict(query_order=90, train_order=100),
        ])
        summary, _, replay, _, _ = analyze(db, 0, "directed")
        for s in summary:
            self.assertEqual(s["valid"], 4)
            self.assertEqual(s["learned_before_query"], 2)
            self.assertEqual(s["adjacent_pairs"], 2)
        for r in replay:
            if r["fec_id"] == 2:
                self.assertFalse(r["learned_before_query"])

    def test_fold_collision_is_not_raw_pair_repeat(self):
        self.assertEqual(combine(1, 0), combine(2049, 1))
        db = self.fixture([
            dict(query_order=10, train_order=20),
            dict(query_order=30, train_order=40, global_sig=2049, local_sig=1),
        ])
        summary, _, _, _, _ = analyze(db, 0, "collision")
        s = next(r for r in summary if r["mode"] == "global-cond")
        self.assertEqual(s["adjacent_same_pct"], 100)
        self.assertEqual(s["adjacent_raw_same_pct"], 0)
        self.assertEqual(s["signatures_multiple_raw_keys"], 1)


if __name__ == "__main__":
    unittest.main()
