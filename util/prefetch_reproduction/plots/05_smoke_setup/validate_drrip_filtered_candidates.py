#!/usr/bin/env python3
"""Exercise the production Dueling::getVictim body with filtered candidates.

Sub-policy and monitor fixtures isolate dispatch/restoration; bounded gem5
smokes separately exercise actual BRRIP/SRRIP and physical sampling geometry.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


PREFIX = r'''
#include <cassert>
#include <memory>
#include <stdexcept>
#include <vector>
#include <iostream>
#define panic_if(c, ...) do { if (c) throw std::runtime_error("rejected"); } while (false)
struct ReplacementData { virtual ~ReplacementData() = default; };
struct ChildData : ReplacementData {};
struct ReplaceableEntry {
    unsigned set;
    unsigned getSet() const { return set; }
    std::shared_ptr<ReplacementData> replacementData;
};
using ReplacementCandidates = std::vector<ReplaceableEntry *>;
struct Dueling {
    struct DuelerReplData : ReplacementData {
        bool sample = false, team = false;
        std::shared_ptr<ReplacementData> replDataA = std::make_shared<ChildData>();
        std::shared_ptr<ReplacementData> replDataB = std::make_shared<ChildData>();
    };
    using Dueler = DuelerReplData;
    struct Monitor {
        bool winner = false;
        bool getWinner() const { return winner; }
        bool isSample(Dueler *d, bool &team) const { team = d->team; return d->sample; }
    } duelingMonitor;
    struct Policy {
        ReplaceableEntry *getVictim(const ReplacementCandidates &c) const {
            for (auto *e : c) assert(dynamic_cast<ChildData *>(e->replacementData.get()));
            return c.back();
        }
    } a, b;
    Policy *replPolicyA = &a, *replPolicyB = &b;
    mutable struct { unsigned selectedA = 0, selectedB = 0; } duelingStats;
    struct Params { unsigned team_size = 16; } p;
    const Params &params() const { return p; }
    ReplaceableEntry *getVictim(const ReplacementCandidates &) const;
};
'''

MAIN = r'''
struct Fixture {
    Dueling d;
    std::vector<ReplaceableEntry> entries{17};
    ReplacementCandidates candidates;
    Fixture(unsigned set, unsigned n) {
        for (auto &e : entries) {
            e.set = set;
            auto data = std::make_shared<Dueling::DuelerReplData>();
            data->sample = set % 32 == 0 || set % 32 == 31;
            data->team = set % 32 == 31;
            e.replacementData = data;
        }
        for (unsigned i = 0; i < n; ++i) candidates.push_back(&entries[i]);
    }
};
int main() {
    unsigned cases = 0;
    for (unsigned set : {0u, 31u, 1u}) {
        for (unsigned n : {16u, 15u, 1u}) {
            for (bool winner : {false, true}) {
                Fixture f(set, n);
                f.d.duelingMonitor.winner = winner;
                // With 15 candidates, filter way0, exactly like reservation.
                if (n == 15) {
                    f.candidates.clear();
                    for (unsigned i = 1; i < 16; ++i) f.candidates.push_back(&f.entries[i]);
                }
                std::vector<std::shared_ptr<ReplacementData>> saved;
                for (auto *e : f.candidates) saved.push_back(e->replacementData);
                assert(f.d.getVictim(f.candidates) == f.candidates.back());
                bool expectedA = set == 0 || (set == 1 && winner);
                assert(f.d.duelingStats.selectedA == unsigned(expectedA));
                assert(f.d.duelingStats.selectedB == unsigned(!expectedA));
                for (unsigned i = 0; i < saved.size(); ++i)
                    assert(saved[i] == f.candidates[i]->replacementData);
                ++cases;
            }
        }
    }
    for (unsigned bad = 0; bad < 5; ++bad) {
        Fixture f(0, bad == 0 ? 0 : bad == 1 ? 17 : 16);
        if (bad == 2) f.entries[1].set = 1;
        if (bad == 3 || bad == 4) {
            auto data = std::static_pointer_cast<Dueling::DuelerReplData>(f.entries[1].replacementData);
            if (bad == 3) data->sample = false;
            else data->team = true;
        }
        bool rejected = false;
        try { f.d.getVictim(f.candidates); } catch (const std::runtime_error &) { rejected = true; }
        assert(rejected);
        ++cases;
    }
    std::cout << cases << " candidate-filter cases passed\n";
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)
    source = Path('src/mem/cache/replacement_policies/dueling_rp.cc').read_text()
    start = source.index('ReplaceableEntry*\nDueling::getVictim(')
    end = source.index('\nstd::shared_ptr<ReplacementData>', start)
    body = source[start:end]
    fixture = a.out / 'candidate-test.cc'
    fixture.write_text(PREFIX + body + MAIN)
    binary = a.out / 'candidate-test'
    subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Wno-sign-compare',
                    '-fsanitize=address,undefined', '-static-libasan', '-static-libubsan',
                    '-g', str(fixture), '-o', str(binary)], check=True)
    result = subprocess.run([str(binary.resolve())], check=True, text=True, capture_output=True)
    (a.out / 'test.log').write_text(result.stdout + result.stderr)
    report = dict(passed=True, cases=23, source_body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                  scope='actual getVictim body; fixture monitor/subpolicies; ASan/UBSan; not benchmark performance')
    (a.out / 'validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(result.stdout)


if __name__ == '__main__':
    main()
