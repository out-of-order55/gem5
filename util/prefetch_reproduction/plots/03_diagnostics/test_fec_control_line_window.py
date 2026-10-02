#!/usr/bin/env python3
"""Scenario and randomized-oracle tests for dynamic line distances."""
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]


class AnalysisTest(unittest.TestCase):
    def test_signed_kernel_targets_are_observed_and_checked(self):
        import sqlite3
        from analyze_fec_control_line_window import validate_target_continuity
        # Canonical high addresses retain their two's-complement bits in SQLite.
        kernel_pc = 0xffff800000001020 - (1 << 64)
        with sqlite3.connect(":memory:") as c:
            c.execute("""CREATE TABLE line_window_controls(confirm_tick INTEGER,
                target INTEGER,observed_target INTEGER,observed_target_line INTEGER,
                target_matched INTEGER)""")
            c.executemany("INSERT INTO line_window_controls VALUES(?,?,?,?,?)", [
                (100, kernel_pc, kernel_pc, kernel_pc & -64, 1),
                (101, 0x2020, 0x2020, 0x2000, 1),
                (102, 0x3000, -1, -1, -1),
            ])
            result = validate_target_continuity(c)
            self.assertEqual(result["target_observed_controls"], 2)
            self.assertEqual(result["target_unknown_controls"], 1)
            self.assertEqual(result["target_negative_address_controls"], 1)
            c.execute("UPDATE line_window_controls SET target_matched=0 WHERE target<0")
            with self.assertRaisesRegex(ValueError, "continuity mismatches"):
                validate_target_continuity(c)
            c.execute("UPDATE line_window_controls SET target_matched=1,target=target+1 WHERE target<0")
            with self.assertRaisesRegex(ValueError, "continuity mismatches"):
                validate_target_continuity(c)

    def test_missing_request_is_detected_even_when_legacy_fec_closes(self):
        import sqlite3
        from analyze_fec_control_line_window import validate_request_lifetime
        with sqlite3.connect(":memory:") as c:
            c.executescript("""
                CREATE TABLE line_window_requests(request_id INTEGER,confirm_tick INTEGER,
                    retire_tick INTEGER,canonical_stall_cycles INTEGER,observed_stall_cycles INTEGER,access_in_roi INTEGER);
                CREATE TABLE line_window_fec_events(fec_event_id INTEGER,request_id INTEGER);
                CREATE TABLE passive_fec_events(id INTEGER,stall_cycles INTEGER);
                INSERT INTO line_window_requests VALUES(1,100,100,10,10,1),(2,101,-1,-1,8,1);
                INSERT INTO line_window_fec_events VALUES(1,1);
                INSERT INTO passive_fec_events VALUES(1,10);
            """)
            with self.assertRaisesRegex(ValueError, "canonical retirement"):
                validate_request_lifetime(c, 1, 10)
            c.execute("UPDATE line_window_requests SET retire_tick=101,canonical_stall_cycles=8 WHERE request_id=2")
            with self.assertRaisesRegex(ValueError, "independently observed"):
                validate_request_lifetime(c, 1, 10)
            c.executescript("INSERT INTO line_window_fec_events VALUES(2,2);INSERT INTO passive_fec_events VALUES(2,8);")
            result = validate_request_lifetime(c, 2, 18, 2, 0)
            self.assertEqual(result["confirmed_retired_misses"], 2)
            c.execute("UPDATE passive_fec_events SET stall_cycles=9 WHERE id=2")
            with self.assertRaisesRegex(ValueError, "per-request"):
                validate_request_lifetime(c, 2, 18, 2, 0)

    def test_overlap_aggregate_and_zero_denominators(self):
        from analyze_fec_control_line_window import group_for, make_rows
        from analyze_fec_coarse_cause import geomean
        self.assertEqual(group_for(2, 1, True, 2), "global_and_local")
        self.assertEqual(group_for(33, 1, True, 8), "local_only")
        self.assertEqual(group_for(1, 1, False, 32), "association_unknown")
        events = [
            (1, 0, 1, 1, 1, 0, "evicted", "no_prefetch", "itlb_hit", "refill", "unknown_or_overlap", "1-31", "1", 1, 10),
            (33, 33, 1, 1, 1, 1, "evicted", "no_prefetch", "itlb_hit", "refill", "unknown_or_overlap", "32-127", "1", 3, 90),
        ]
        counts = [(1, 1, 0, 1, 0, 20, 10, 9, 1, 10, 0, 0, 1),
                  (1, 1, 1, 33, 33, 60, 30, 27, 3, 30, 0, 0, 1)]
        data = dict(events=events, counts=counts, reuse_misses=[])
        rows, positions, evidence, reuse = make_rows("active", "example", data)
        n8 = {r['group']: r for r in rows if r['n']==8}
        self.assertEqual(sum(r['fec_events'] for r in n8.values()), 4)
        self.assertEqual(sum(r['stall_cycles'] for r in n8.values()), 100)
        self.assertAlmostEqual(n8['global_only']['stall_cycle_share'], .1)
        self.assertAlmostEqual(n8['global_only']['miss_rate'], .1)
        self.assertAlmostEqual(n8['outside_windows']['stall_cycles_per_line_visit'], 1.5)
        self.assertIsNone(n8['local_only']['miss_rate'])
        self.assertEqual(geomean([0, .5]), 0)
        self.assertIsNone(geomean([None, .5]))
        # Ratio of sums differs from an unweighted mean of workload shares.
        other = dict(data, events=[events[0][:-2] + (1, 900)])
        combined = dict(events=data['events']+other['events'], counts=counts*2, reuse_misses=[])
        aggregate = {r['group']:r for r in make_rows('active','Aggregate',combined)[0] if r['n']==8}
        self.assertAlmostEqual(aggregate['global_only']['stall_cycle_share'], .91)

    def test_unknown_association_keeps_its_request_denominators(self):
        from analyze_fec_control_line_window import make_rows
        data = dict(
            events=[(0, 0, 0, 0, 0, 0, "evicted", "no_prefetch", "itlb_hit",
                     "refill", "unknown_or_overlap", "1-31", "1", 2, 30)],
            counts=[(0, 0, 0, 0, 0, 5, 4, 2, 2, 1, 5, 0, 0)],
            reuse_misses=[(0, 0, "evicted", "1-31", "1", 0, 2)])
        rows, positions, evidence, reuse = make_rows("passive", "example", data)
        n8 = {r["group"]: r for r in rows if r["n"] == 8}
        self.assertEqual(n8["association_unknown"]["requests"], 4)
        self.assertEqual(n8["association_unknown"]["miss_rate"], .5)
        self.assertEqual(n8["association_unknown"]["stall_cycles_per_line_visit"], 6)
        self.assertEqual(n8["outside_windows"]["requests"], 0)
        unknown = [r for r in reuse if r["n"] == 8 and r["group"] == "association_unknown"]
        self.assertEqual(len(unknown), 1)
        self.assertEqual(unknown[0]["fec_events_per_miss"], 1)


class WindowEngineTest(unittest.TestCase):
    def test_correct_path_windows_and_exact_reuse(self):
        source = r'''
#include "mem/cache/prefetch/fec_control_window.hh"
#include <cassert>
#include <random>
#include <unordered_set>
#include <vector>
using namespace gem5::prefetch;
int main() {
    FecControlWindow w;
    FecWindowPosition p;
    assert(w.visit(64,4096,p) && p.visit==1 && p.globalPosition==0);
    assert(!w.visit(64,4096,p)); // many instructions / retries, same segment
    w.control(10,1,1); // correctly predicted call, including same-line target
    assert(w.visit(64,4096,p) && p.globalPosition==1 && p.globalKind==1);
    assert(w.visit(128,8192,p) && p.globalPosition==2);
    assert(w.visit(64,4096,p) && p.globalPosition==3); // A -> B -> A
    w.control(11,3,2); // local direction recovery inside the global window
    assert(w.visit(64,4096,p) && p.globalPosition==4 && p.localPosition==1);
    assert(p.globalId==10 && p.localId==11 && p.localPrediction==2);
    w.control(12,4,1); // new local target replaces only local anchor
    assert(w.visit(192,12288,p) && p.globalPosition==5 && p.localPosition==1);
    w.control(13,2,1); // nested return replaces global and clears local
    assert(w.visit(128,8192,p) && p.globalPosition==1 && p.localPosition==0);
    for (unsigned i=0;i<100;i++) w.visit(256+64*i,16384+64*i,p);
    assert(p.globalPosition==33); // saturated outside Nmax, never wraps
    w.discontinuity();
    assert(w.visit(64,4096,p) && !p.globalId && !p.localId);
    FecReuseDistance reuse;
    assert(reuse.access(1)==-1 && reuse.access(2)==-1);
    assert(reuse.access(1)==1 && reuse.access(1)==0);
    // Check growth and long recurrence against a separate naive oracle.
    FecReuseDistance randomReuse;
    std::mt19937 random(7);
    std::vector<uint64_t> history;
    for (unsigned i=0;i<20000;i++) {
        uint64_t line=random()%2000;
        std::unordered_set<uint64_t> intervening;
        int64_t expected=-1;
        for (auto it=history.rbegin();it!=history.rend();++it) {
            if (*it==line) { expected=intervening.size(); break; }
            intervening.insert(*it);
        }
        assert(randomReuse.access(line)==expected);
        history.push_back(line);
    }
}
'''
        with tempfile.TemporaryDirectory(prefix="fec-window-test-") as tmp:
            source_path = Path(tmp) / "test.cc"
            binary = Path(tmp) / "test"
            source_path.write_text(source)
            subprocess.run(["g++", "-std=c++17", "-O2", "-Wall", "-Wextra",
                            "-I", str(REPO / "src"), str(source_path), "-o", str(binary)],
                           check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
