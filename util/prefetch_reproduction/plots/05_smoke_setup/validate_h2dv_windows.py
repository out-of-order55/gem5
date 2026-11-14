#!/usr/bin/env python3
"""Exercise production DUCB window methods with controlled counter snapshots.

The fixture supplies event/MMIO/output stubs; it does not model cache timing.
Real gem5 replay remains required for the probe and configured stats instance.
"""
import argparse
import csv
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
#define fatal_if(c, ...) do { if (c) throw std::runtime_error("fatal"); } while (0)
namespace gem5::prefetch {
struct Output {
    struct File { std::ostringstream data; std::ostream *stream() { return &data; } };
    std::map<std::string, std::unique_ptr<File>> files;
    File *create(const char *name) {
        files[name] = std::make_unique<File>(); return files[name].get();
    }
} simout;
struct Event { bool pending = false; bool scheduled() const { return pending; } };
struct Pdip {
    unsigned sets = 256, ways = 12, pendingSets = 0, pendingWays = 0;
    bool busy = false;
    uint64_t metadataControlRead(unsigned offset) const {
        if (offset == 24) return busy;
        if (offset == 72) return sets;
        if (offset == 80) return ways;
        return 0;
    }
    void metadataControlWrite(unsigned offset, uint64_t value) {
        if (offset == 56) pendingSets = value;
        if (offset == 64) pendingWays = value;
        if (offset == 0) busy = true;
    }
    void commit() { sets = pendingSets; ways = pendingWays; busy = false; }
};
class H2dvBandit {
  public:
    using Snapshot = std::array<double, 8>;
    Pdip storage, *pdip = &storage;
    H2dvDucb ducb{.99,.05};
    const unsigned step = 5000, switchWarmup = 1000;
    const bool bandwidthPenalty = true;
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
    std::ostream *trace = nullptr;
    Event windowEvent;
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
    std::ofstream(root+"/"+name+".csv") << simout.files.at("h2dv-windows.csv")->data.str();
    std::ofstream(root+"/"+name+".json") << simout.files.at("h2dv-summary.json")->data.str();
    std::ofstream out(root+"/"+name+"-roi.json"); out << '[';
    for (unsigned i=0;i<b.counters.size();++i) out << (i ? "," : "") << b.counters[i];
    out << ']';
}
int main(int argc, char **argv) {
    require(argc == 2, "output directory required");
    const std::string root = argv[1];
    {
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
    // An ROI may end during drain, warmup, or an incomplete measurement.
    for (unsigned stage=0;stage<3;++stage) {
        H2dvBandit b; b.start(); b.advance(50,true);
        if (stage) {
            b.pdip->commit(); b.reconfigured();
            b.advance(stage == 1 ? 500 : 1000,true);
            if (stage == 2) { b.closeWindow(); b.advance(1000); }
        }
        require(!b.windows && !b.ducb.samples[0], "partial interval trained");
        dump(root,stage == 0 ? "switching" : stage == 1 ? "warmup" : "measuring",b);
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
    fixture = a.out / 'fixture.cc'
    fixture.write_text(PREFIX + '\n'.join(function(source, s) for s in signatures) + MAIN)
    binary = a.out / 'fixture'
    subprocess.run(['g++', '-std=c++17', '-O1', '-g', '-fsanitize=address,undefined',
                    '-static-libasan', '-static-libubsan', '-no-pie',
                    '-fno-omit-frame-pointer', '-Isrc', str(fixture), '-o', str(binary)],
                   cwd=root, check=True)
    subprocess.run([str(binary.resolve()), str(a.out.resolve())], check=True)
    for name in ('complete', 'switching', 'warmup', 'measuring'):
        rows = list(csv.DictReader((a.out / (name + '.csv')).open()))
        summary = json.loads((a.out / (name + '.json')).read_text())
        roi = json.loads((a.out / (name + '-roi.json')).read_text())
        columns = ('demand_accesses', 'fec_misses', 'l2_misses',
                   'l2_l3_bytes', 'dram_bytes', 'instructions', 'cpu_cycles')
        measured = [sum(float(r['end_tick']) - float(r['start_tick']) for r in rows)]
        measured += [sum(float(r[k]) for r in rows) for k in columns]
        assert all(m + e + t == total for m, e, t, total in zip(
            measured, summary['excluded_delta'], summary['partial_delta'], roi))
        assert len(measured) == len(roi) == len(summary['excluded_delta']) == 8
        assert all(float(r['ipc']) == 2 for r in rows)
        assert sum(float(r['excluded_cpu_cycles']) for r in rows) == summary['excluded_delta'][7]
        if name == 'complete':
            assert [int(r['demand_accesses']) for r in rows] == [4000, 5000]
            assert [int(r['warmup_accesses']) for r in rows] == [1000, 0]
            assert [float(r['reward']) for r in rows] == [1, 1]
            assert int(rows[0]['drain_accesses']) == 9000
        else:
            assert not rows and summary['windows'] == 0 and summary['partial_phase'] == name
    result = dict(passed=True, checks=['exact warmup and measurement boundaries',
        'drain excluded before warmup', 'all reward numerators and denominators reset',
        'no warmup on retained configuration', 'partial drain/warmup/measurement never train',
        'measured/excluded/tail counter closure including CPU cycles',
        'IPC uses CPU cycles rather than elapsed ticks'])
    (a.out / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
