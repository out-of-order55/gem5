#!/usr/bin/env python3
"""Exercise production DUCB window methods with controlled counter snapshots.

The fixture supplies event/MMIO/output stubs; it does not model cache timing.
Real gem5 replay remains required for the probe and configured stats instance.
"""
import argparse
import sqlite3
import json
from pathlib import Path
import subprocess

from validate_pdip_metadata_record import function


PREFIX = r'''
#include <array>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <map>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include "mem/cache/prefetch/h2dv_ducb.hh"
#include "mem/cache/prefetch/h2dv_policy.hh"
#include "mem/cache/prefetch/h2dv_hierarchical.hh"
#include "mem/cache/prefetch/h2dv_trace.hh"
#define fatal_if(c, ...) do { if (c) throw std::runtime_error("fatal"); } while (0)
namespace gem5::prefetch {
uint64_t curTick() { return 0; }
struct Output {
    std::string path;
    std::string resolve(const char *name) { return path; }
} simout;
struct Event { bool pending = false; bool scheduled() const { return pending; } };
struct Pdip {
    unsigned sets = 256, ways = 12, pendingSets = 0, pendingWays = 0;
    bool busy = false, enabled = true;
    unsigned bytes = 32768, pendingBytes = 32768;
    std::string prefix = "fixture";
    std::string name() const { return "fixture.pdip"; }
    unsigned pdipMetadataSize() const { return bytes; }
    uint64_t metadataControlRead(unsigned offset) const {
        if (offset == 0) return enabled;
        if (offset == 8) return pendingBytes;
        if (offset == 16) return bytes;
        if (offset == 24) return busy;
        if (offset == 72) return sets;
        if (offset == 80) return ways;
        return 0;
    }
    void metadataControlWrite(unsigned offset, uint64_t value) {
        if (offset == 56) pendingSets = value;
        if (offset == 64) pendingWays = value;
        if (offset == 8) pendingBytes = value;
        if (offset == 0) { busy = true; enabled = value & 1; }
    }
    void commit() {
        if (pendingSets) sets = pendingSets;
        if (pendingWays) ways = pendingWays;
        bytes = pendingBytes; busy = false;
    }
};
class H2dvBandit {
  public:
    using Snapshot = std::array<double, 14>;
    Pdip storage, *pdip = &storage;
    H2dvDucb ducb{.99,.05};
    std::unique_ptr<H2dvPolicy> policy;
    std::unique_ptr<H2dvHierarchical> hierarchy;
    struct Observation {
        uint64_t window = 0; unsigned arm = 0; double ipc = 0;
        std::array<double, 4> value{}; bool forced = false;
    } leftReference, pendingCandidate;
    bool candidateForced = false;
    std::vector<double> policyRow;
    const unsigned step = 5000, switchWarmup = 1000;
    bool bandwidthPenalty = true, ipcMode = false;
    double referenceIpc = 1;
    const double ipcBandwidthPenalty = .05;
    Snapshot calibrationTotals{};
    Snapshot counters{}, begin{}, activeBegin{}, sampleBegin{}, excluded{};
    enum class Phase { Switching, Warmup, Measuring };
    Phase phase = Phase::Measuring;
    bool switched = false, running = false, initialized = true;
    unsigned current = 0, probeAccesses = 0;
    uint64_t windows = 0, invalid = 0, violations = 0, switches = 0;
    struct {
        uint64_t switches=0, windows=0, invalidWindows=0,
            bandwidthViolations=0, partialAccesses=0;
        std::array<uint64_t,H2dvDucb::Arms> armWindows{};
    } stats;
    std::array<double,4> reference{10,20,100,100};
    std::array<double,2> scale{10,20};
    std::array<double,4> rewardWeights{.35,.25,.20,.20};
    std::unique_ptr<H2dvTrace> trace;
    Event windowEvent;
    struct Metric { std::string name = "fixture"; } metric;
    static constexpr std::array<const char *, 6> AuditSuffixes{
        "virtualMetadata.restores", "virtualMetadata.restoreMisses",
        "virtualMetadata.writes", "trainingEvents", "tableLookups",
        "virtualMetadata.localReplacements"};
    std::vector<Metric *> auditInfo;
    Metric *reservedInfo=&metric;
    // Simulate the dump-only gauge remaining zero after an ROI stats reset.
    double read(Metric *) const { return 0; }
    Metric *cycleInfo=&metric, *instInfo=&metric, *fecInfo=&metric, *missInfo=&metric;
    std::string name() const { return "fixture"; }
    struct Params { std::string cpu_path="fixture.cpu", bus_path="fixture.bus", l3_path="fixture.l3";
        std::vector<std::string> dram_paths{"fixture.dram"};
        std::string selection_mode="legacy"; unsigned retest_interval=4;
    } parameters;
    const Params &params() const { return parameters; }
    Pdip *l2 = &storage;
    void resolveMetrics() {}
    Snapshot snapshot() { return counters; }
    void deschedule(Event &e) { e.pending=false; }
    void advance(unsigned demand, bool expensive=false) {
        counters[0] += 10*demand;
        counters[1] += demand;
        counters[2] += expensive ? demand : 0;
        counters[3] += expensive ? demand : 0;
        counters[4] += expensive ? 100*demand : 0;
        counters[5] += expensive ? 100*demand : 0;
        counters[6] += 10*demand;
        counters[7] += 5*demand;
    }
    void start(); void apply(unsigned); void reconfigured();
    void closeWindow(); void finish();
    unsigned policyObservation(bool, double, const std::array<double,4> &, double);
};
'''

MAIN = r'''
} // namespace gem5::prefetch
using namespace gem5::prefetch;
void require(bool yes, const char *why) {
    if (!yes) throw std::runtime_error(why);
}
void dump(const std::string &root, const std::string &name, H2dvBandit &b) {
    b.finish();
    std::ofstream out(root+"/"+name+"-roi.json"); out << '[';
    for (unsigned i=0;i<b.counters.size();++i) out << (i ? "," : "") << b.counters[i];
    out << ']';
}
int main(int argc, char **argv) {
    require(argc == 2, "output directory required");
    const std::string root = argv[1];
    {
        H2dvDucb d(.995, .01);
        H2dvHierarchical h(3, 15, 9);
        unsigned arm = H2dvHierarchical::Anchor;
        for (unsigned i = 0; i < 3; ++i) arm = h.observe(d, arm, 0);
        require(h.stage == H2dvHierarchical::Sets && arm == 1 && !h.learningUpdates,
                "calibration trained or chose the wrong first anchor");
        for (unsigned i = 0; i < 15; ++i) {
            require(H2dvDucb::ways(arm) == 12, "set stage changed ways");
            if (i < 5) require(arm == 1 + i * 3, "set initialization order");
            if (i >= 5) require(arm == 10, "UCB failed to favor the better set");
            arm = h.observe(d, arm, arm == 10 ? .3 : -.3);
        }
        require(h.stage == H2dvHierarchical::Ways && h.selectedSet == 512 && arm == 9,
                "set winner or fresh way-stage selection incorrect");
        require(std::all_of(d.samples.begin(), d.samples.end(), [](auto n) { return n == 0; }),
                "set-stage scores leaked into the way stage");
        for (unsigned i = 0; i < 9; ++i) {
            require(H2dvDucb::sets(arm) == 512, "way stage changed sets");
            if (i < 3) require(arm == 9 + i, "way initialization order");
            if (i >= 3) require(arm == 11, "UCB failed to favor the better way");
            arm = h.observe(d, arm, arm == 11 ? .4 : -.2);
        }
        const auto samples = d.samples;
        const auto counts = d.count;
        require(h.stage == H2dvHierarchical::Locked && arm == 11 && h.learningUpdates == 24,
                "wrong hierarchy budget or winner");
        for (unsigned i = 0; i < 10; ++i) require(h.observe(d, arm, -1) == 11, "lock changed");
        require(d.samples == samples && d.count == counts, "locked windows trained the learner");
    }
    {
        simout.path = root+"/complete.sqlite";
        H2dvBandit b; b.start();
        b.advance(9000,true); // Expensive drain must not consume warmup.
        require(b.phase == H2dvBandit::Phase::Switching, "not waiting for commit");
        b.pdip->commit(); b.reconfigured();
        b.advance(999,true); b.closeWindow();
        require(!b.windows && b.phase == H2dvBandit::Phase::Warmup,
                "warmup closed before 1000 accesses");
        b.advance(1,true); b.closeWindow();
        require(!b.windows && !b.ducb.samples[0] &&
                b.phase == H2dvBandit::Phase::Measuring, "warmup updated learner");
        b.advance(3999); b.closeWindow();
        require(!b.windows, "measurement closed before 4000 accesses");
        // Seed other arms so the following choice intentionally retains arm 0.
        for (unsigned i=1;i<H2dvDucb::Arms;++i) {
            b.ducb.samples[i]=1; b.ducb.count[i]=1; b.ducb.mean[i]=-1;
        }
        b.advance(1); b.closeWindow();
        require(b.windows == 1 && b.ducb.mean[0] == 1 && !b.switched &&
                b.phase == H2dvBandit::Phase::Measuring,
                "drain/warmup contaminated reward or retained arm warmed again");
        b.advance(4999); b.closeWindow();
        require(b.windows == 1, "retained arm measured fewer than 5000 accesses");
        b.advance(1); b.closeWindow();
        require(b.windows == 2 && b.switches == 1 && b.ducb.samples[0] == 2,
                "retained arm did not complete its full window");
        dump(root,"complete",b);
    }
    {
        H2dvBandit b;
        b.apply(15);
        require(b.switched && !b.storage.enabled && !b.storage.pendingBytes,
                "L1-only did not request backing release");
        b.storage.commit();
        require(b.storage.sets == 256 && b.storage.ways == 12 && !b.storage.bytes,
                "L1-only changed raw geometry or retained backing");
        b.apply(7); // Same geometry registers, but backing is absent.
        require(b.switched && b.storage.enabled && b.storage.pendingBytes == 32768,
                "return to same S/W failed to reenable backing");
        b.storage.commit();
        b.apply(7);
        require(!b.switched, "retained enabled geometry reconfigured");
    }
    // An ROI may end during drain, warmup, or an incomplete measurement.
    for (unsigned stage=0;stage<3;++stage) {
        simout.path = root+"/"+(stage == 0 ? "switching" : stage == 1 ? "warmup" : "measuring")+".sqlite";
        H2dvBandit b; b.start(); b.advance(50,true);
        if (stage) {
            b.pdip->commit(); b.reconfigured();
            b.advance(stage == 1 ? 500 : 1000,true);
            if (stage == 2) { b.closeWindow(); b.advance(1000); }
        }
        require(!b.windows && !b.ducb.samples[0], "partial interval trained");
        dump(root,stage == 0 ? "switching" : stage == 1 ? "warmup" : "measuring",b);
    }
    for (bool invalid : {false, true}) {
        const std::string label = invalid ? "invalid" : "hard-penalty";
        simout.path = root+"/"+label+".sqlite";
        H2dvBandit b; b.start();
        b.pdip->commit(); b.reconfigured();
        b.advance(1000); b.closeWindow();
        b.advance(4000);
        if (invalid) b.counters[6] = b.sampleBegin[6];
        else b.counters[4] += 200 * 40000.;
        b.closeWindow();
        require(invalid ? b.invalid == 1 && b.ducb.samples[0] == 0 :
                b.windows == 1 && b.ducb.mean[0] == -1, "invalid/penalty update");
        dump(root,label,b);
    }
    // Execute production calibration/window/trace code, including partial
    // ROIs. Unequal calibration IPCs distinguish pooled counters from means.
    for (unsigned completed : {2u, 3u, 20u, 32u, 27u, 28u, 30u, 54u, 56u, 60u}) {
        const bool repeat = completed != 2 && completed != 3 && completed != 20 && completed != 32;
        const std::string label = "hierarchy-" + std::to_string(completed);
        simout.path = root + "/" + label + ".sqlite";
        H2dvBandit b;
        b.hierarchy = std::make_unique<H2dvHierarchical>(3, 15, 9, repeat);
        b.parameters.selection_mode = "hierarchical";
        b.ipcMode = true; b.bandwidthPenalty = false;
        b.referenceIpc = 0; b.reference = {0,0,0,0};
        b.start();
        for (unsigned w = 0; w < completed; ++w) {
            if (b.switched) {
                b.pdip->commit(); b.reconfigured();
                b.advance(1000); b.closeWindow();
            }
            const auto cycles = b.counters[7];
            const auto demand = b.switched ? 4000u : 5000u;
            const unsigned local = repeat ? w % 27 : w;
            const double ipc = local < 3 ? (1u << local) * (1 + w / 27) : b.current == 10 ? 2.6 : 2;
            b.advance(demand);
            b.counters[7] = cycles + 10 * demand / ipc;
            b.closeWindow();
        }
        const unsigned local = repeat ? completed % 27 : completed;
        const double expectedRef = repeat && local < 3 ? 0 :
            (12. / 7) * (1 + (repeat ? completed / 27 : 0));
        if (completed >= 3 && (!repeat || local < 3))
            require(std::abs(b.referenceIpc - expectedRef) < 1e-12,
                    "calibration failed to pool or reset counters between rounds");
        require(b.hierarchy->completedRounds == (repeat ? completed / 27 : completed >= 27),
                "incorrect completed search rounds");
        require(b.hierarchy->stage == (local < 3 ? H2dvHierarchical::Calibration :
                local < 18 ? H2dvHierarchical::Sets :
                local < 27 ? H2dvHierarchical::Ways : H2dvHierarchical::Locked),
                "wrong stage at partial ROI boundary");
        dump(root,label,b);
    }
    // A candidate must remain unlearned until its right reference completes;
    // ROI completion with a pending candidate must close every SQL statement.
    for (unsigned completed : {2u, 3u}) {
        const std::string label = completed == 2 ? "pending-policy" : "complete-policy";
        simout.path = root+"/"+label+".sqlite";
        H2dvBandit b;
        b.policy = std::make_unique<H2dvPolicy>("nearby", 4, b.ducb.arms);
        b.parameters.selection_mode = "nearby";
        b.start();
        for (unsigned w=0; w<completed; ++w) {
            if (b.switched) {
                b.pdip->commit(); b.reconfigured();
                b.advance(1000); b.closeWindow();
            }
            b.advance(b.switched ? 4000 : 5000); b.closeWindow();
            if (w == 1)
                require(b.ducb.samples[0] == 0 && b.pendingCandidate.window == 2,
                        "candidate learned before its right reference");
        }
        if (completed == 3)
            require(b.ducb.samples[0] == 1 && b.ducb.mean[0] == 0 &&
                    b.leftReference.window == 3 && !b.pendingCandidate.window,
                    "bracketed IPC or shared right/left reference incorrect");
        dump(root,label,b);
    }
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    root = Path(__file__).resolve().parents[4]
    a.out.mkdir(parents=True, exist_ok=False)
    source = (root / 'src/mem/cache/prefetch/h2dv_bandit.cc').read_text()
    signatures = ['void\nH2dvBandit::' + name for name in
                  ('start(', 'apply(', 'reconfigured(', 'closeWindow(', 'finish(')]
    signatures.append('unsigned\nH2dvBandit::policyObservation(')
    fixture = a.out / 'fixture.cc'
    fixture.write_text(PREFIX + '\n'.join(function(source, s) for s in signatures) + MAIN)
    binary = a.out / 'fixture'
    subprocess.run(['g++', '-std=c++17', '-O1', '-g', '-fsanitize=address,undefined',
                    '-static-libasan', '-static-libubsan', '-no-pie',
                    '-fno-omit-frame-pointer', '-Isrc', str(fixture), 'src/mem/cache/prefetch/h2dv_trace.cc', '-lsqlite3', '-o', str(binary)],
                   cwd=root, check=True)
    subprocess.run([str(binary.resolve()), str(a.out.resolve())], check=True)
    for name in ('complete', 'switching', 'warmup', 'measuring'):
        with sqlite3.connect(a.out / (name + '.sqlite')) as conn:
            conn.row_factory = sqlite3.Row
            assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            rows = [dict(r) for r in conn.execute('SELECT * FROM windows ORDER BY window')]
            summary = json.loads(conn.execute('SELECT json FROM summary').fetchone()[0])
            assert conn.execute('SELECT count(*) FROM arm_states').fetchone()[0] == len(rows) * 15
            assert not conn.execute('PRAGMA foreign_key_check').fetchall()
        roi = json.loads((a.out / (name + '-roi.json')).read_text())
        columns = ('demand_accesses', 'fec_misses', 'l2_misses',
                   'l2_l3_bytes', 'dram_bytes', 'instructions', 'cpu_cycles',
                   'backing_read_hits', 'backing_read_misses', 'backing_writes',
                   'training_events', 'pdip_table_lookups', 'local_replacements')
        measured = [sum(float(r['end_tick']) - float(r['start_tick']) for r in rows)]
        measured += [sum(float(r[k]) for r in rows) for k in columns]
        assert all(m + e + t == total for m, e, t, total in zip(
            measured, summary['excluded_delta'], summary['partial_delta'], roi))
        assert len(measured) == len(roi) == len(summary['excluded_delta']) == 14
        assert all(float(r['ipc']) == 2 for r in rows)
        assert sum(float(r['excluded_cpu_cycles']) for r in rows) == summary['excluded_delta'][7]
        if name == 'complete':
            assert [int(r['demand_accesses']) for r in rows] == [4000, 5000]
            assert [int(r['warmup_accesses']) for r in rows] == [1000, 0]
            assert [float(r['reward']) for r in rows] == [1, 1]
            assert int(rows[0]['drain_accesses']) == 9000
        else:
            assert not rows and summary['windows'] == 0 and summary['partial_phase'] == name
    for name in ('invalid', 'hard-penalty'):
        with sqlite3.connect(a.out / (name + '.sqlite')) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute('SELECT * FROM decisions').fetchone()
            states = conn.execute('SELECT * FROM arm_states ORDER BY arm').fetchall()
            assert len(states) == 15 and sum(s['selected'] for s in states) == 1
            assert all(s['ucb'] is None for s in states[1:])
            if name == 'invalid':
                assert not row['valid'] and row['selection_reason'] == 'invalid-retain'
                assert row['next_arm'] == row['arm'] == 0
                assert all(s['discounted_count'] == s['before_count'] == 0 for s in states)
            else:
                assert row['hard_penalty'] == row['violation'] == row['valid'] == 1
                assert row['reward'] == -1 and row['next_arm'] == 1
                assert row['selection_reason'] == 'initialization'
                assert states[0]['samples'] == 1 and states[0]['mean'] == -1
    for name, expected in [('pending-policy', 0), ('complete-policy', 1)]:
        with sqlite3.connect(a.out / (name + '.sqlite')) as conn:
            assert conn.execute('SELECT reserved_bytes FROM windows WHERE window=1').fetchone()[0] == 32768
            rows = conn.execute('SELECT updated_arm,learning_reward FROM policy_updates ORDER BY window').fetchall()
            summary = json.loads(conn.execute('SELECT json FROM summary').fetchone()[0])
            assert rows[:2] == [(7, 0), (-1, None)]
            assert summary['arms'][0]['samples'] == expected
            assert summary['pending_candidate_window'] == (2 if not expected else 0)
            if expected: assert rows[2] == (0, 0)
    for completed in (27, 28, 30, 54, 56, 60):
        with sqlite3.connect(a.out / f'hierarchy-{completed}.sqlite') as conn:
            conn.row_factory = sqlite3.Row
            assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert not conn.execute('PRAGMA foreign_key_check').fetchall()
            rows = [dict(r) for r in conn.execute('SELECT * FROM windows ORDER BY window')]
            hs = [dict(r) for r in conn.execute('SELECT * FROM hierarchy_updates ORDER BY window')]
            summary = json.loads(conn.execute('SELECT json FROM summary').fetchone()[0])
            ref = None
            for offset, (r, h) in enumerate(zip(rows, hs)):
                local = offset % 27
                if local < 3:
                    assert r['arm'] == 7 and r['reward'] == 0 and h['reference_ipc'] is None
                    assert r['ipc_improvement'] == r['bandwidth_deduction'] == 0
                    if local == 2:
                        cal = rows[offset-2:offset+1]
                        ref = sum(c['instructions'] for c in cal) / sum(c['cpu_cycles'] for c in cal)
                else:
                    assert abs(h['reference_ipc'] - ref) < 1e-12
                    assert abs(r['ipc_improvement'] - (r['ipc'] / ref - 1)) < 1e-12
            assert summary['hierarchy']['completed_rounds'] == completed // 27
            if completed % 27 < 3:
                assert summary['hierarchy']['reference_ipc'] == 0
                assert all(arm['samples'] == 0 for arm in summary['arms'])
            else:
                assert abs(summary['hierarchy']['reference_ipc'] - ref) < 1e-12
    result = dict(passed=True, checks=['exact warmup and measurement boundaries',
        'hierarchical masked UCB favors higher reward instead of uniform sampling',
        'hierarchical 3/15/9 budgets, reset at way stage, lock without further learning',
        'online calibration pools unequal-IPC window counters',
        'continuous rounds reset references and learning state; partial recalibration is unscored',
        'ROI termination during calibration, sets, ways and locked stages',
        'drain excluded before warmup', 'all reward numerators and denominators reset',
        'no warmup on retained configuration', 'partial drain/warmup/measurement never train',
        'candidate learning delayed until right reference', 'incomplete comparison never learned',
        'shared bracketing reference and policy SQLite clean close',
        'measured/excluded/tail counter closure including CPU cycles',
        'IPC uses CPU cycles rather than elapsed ticks',
        'SQLite invalid windows preserve learner and selection',
        'SQLite hard penalty and untried-arm NULL UCB'])
    (a.out / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
