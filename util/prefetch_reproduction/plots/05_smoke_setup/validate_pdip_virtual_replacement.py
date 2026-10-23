#!/usr/bin/env python3
"""Audit actual local PDIP replacement methods with a bounded working-set trace.

The production allocateMetadata/findMetadata bodies are extracted verbatim.
Backing writes, set indexing, and measurements are stubs; this isolates local
replacement and does not establish benchmark IPC causality.
"""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess

from validate_pdip_metadata_record import function


PREFIX = r'''
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <map>
#include <memory>
#include <stdexcept>
#include <vector>
#include "mem/cache/pdip_metadata.hh"
#undef panic_if
#define panic_if(condition, ...) do { if (condition) \
    throw std::runtime_error("generation overflow"); } while (false)
namespace gem5::prefetch {
class PriorityDirectedPrefetcher {
  public:
    struct Measurement { PdipMetadataKey metadataKey; uint32_t generation = 0; };
    struct Entry {
        bool valid = false, dirty = false, nru = false, sourceResident = false;
        Addr trigger = 0, tag = 0;
        PdipMetadataKey metadataKey;
        uint32_t generation = 0;
        std::shared_ptr<Measurement> measurement;
    };
    std::vector<std::vector<Entry>> table{1, std::vector<Entry>(8)};
    std::map<PdipMetadataKey, unsigned> metadataWritebacks, metadataResidencies;
    uint32_t metadataGeneration = 0;
    struct { unsigned localReplacements = 0, requestFull = 0; } virtualStats;
    unsigned setIndex(Addr) { return 0; } // all inputs deliberately alias one set
    Addr tag(Addr source) { return source >> 6; }
    void writebackMetadata(Entry &) {} // rows are clean; no backing capacity effects
    std::shared_ptr<Measurement> createEntryMeasurement() {
        return std::make_shared<Measurement>();
    }
    Entry *allocateMetadata(const PdipMetadataKey &);
    Entry *allocateReference(const PdipMetadataKey &);
    Entry *findMetadata(const PdipMetadataKey &);
};
}
'''

MAIN = r'''
using P = gem5::prefetch::PriorityDirectedPrefetcher;
using gem5::PdipMetadataKey;
PdipMetadataKey key(unsigned n) { return {uint64_t(n + 1) * 4096, 0, 0, false}; }
void audit(bool reference, bool resident) {
    P p;
    auto allocate = [&](const PdipMetadataKey &k) {
        if (resident) p.metadataResidencies[k] = 1;
        return reference ? p.allocateReference(k) : p.allocateMetadata(k);
    };
    for (unsigned i = 0; i < 8; ++i) allocate(key(i));
    unsigned hits = 0;
    std::vector<unsigned> victim_ways;
    for (unsigned i = 0; i < 64; ++i) {
        const auto k = key(8 + i % 4);
        if (p.findMetadata(k)) {
            ++hits;
        } else {
            auto *entry = allocate(k);
            if (!entry) throw std::runtime_error("unexpected allocation failure");
            victim_ways.push_back(entry - p.table[0].data());
        }
    }
    unsigned cold = 0;
    for (auto &entry : p.table[0]) cold += entry.metadataKey.source <= key(7).source;
    if ((!reference && (hits != 0 || cold != 6 || victim_ways.size() != 64)) ||
        (reference && (hits != 60 || cold != 4 || victim_ways.size() != 4)))
        throw std::runtime_error("unexpected replacement trace");
    std::printf("%s,%u,64,%u,%u,%u,", reference ? "reference" : "production",
                unsigned(resident), hits, unsigned(victim_ways.size()), cold);
    for (auto way : victim_ways) std::printf("%u", way);
    std::puts("");
}
int main() {
    try {
        std::puts("policy,source_resident,accesses,hits,misses,cold_rows_retained,victim_ways");
        for (bool resident : {false, true}) {
            audit(false, resident);
            audit(true, resident);
        }
    } catch (const std::exception &e) {
        std::fprintf(stderr, "FAIL %s\n", e.what());
        return 1;
    }
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cxx", default="/usr/bin/g++")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[4]
    source_path = repo / "src/mem/cache/prefetch/pdip_virtual.cc"
    source = source_path.read_text()
    allocate = function(source, "PriorityDirectedPrefetcher::allocateMetadata")
    find = function(source, "PriorityDirectedPrefetcher::findMetadata")
    reset = "for (auto &entry : set) entry.nru = true;"
    if allocate.count(reset) != 1:
        raise ValueError("production replacement reset changed; re-audit fixture")
    # Diagnostic reference only. All candidates have the same residency in
    # this trace. A complete fix must handle residency and writeback eligibility.
    reference = allocate.replace("::allocateMetadata", "::allocateReference", 1).replace(
        reset, "if (std::none_of(set.begin(), set.end(), "
        "[](const Entry &e) { return e.nru; })) { " + reset + " }")
    args.out.mkdir(parents=True, exist_ok=False)
    cpp = args.out / "replacement.cc"
    cpp.write_text(PREFIX + "\nnamespace gem5::prefetch {\n" +
                   "PriorityDirectedPrefetcher::Entry *\n" + allocate + "\n" +
                   "PriorityDirectedPrefetcher::Entry *\n" + find + "\n" +
                   "PriorityDirectedPrefetcher::Entry *\n" + reference + "\n}\n" + MAIN)
    binary = (args.out / "replacement").resolve()
    command = [args.cxx, "-std=c++17", "-O1", "-g", "-fsanitize=address,undefined",
               "-fno-omit-frame-pointer", "-Isrc", "-Iinclude", "-Ibuild/X86", "-Iext",
               str(cpp.resolve()), "-o", str(binary)]
    build = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=120)
    (args.out / "build.log").write_text(build.stdout + build.stderr)
    result = dict(compile_exit=build.returncode, command=command, passed=False,
                  production_sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(),
                  limits="Actual allocation/find bodies; clean rows; all candidates have identical residency; no gem5 timing or IPC validation.")
    if build.returncode == 0:
        run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        (args.out / "test.log").write_text(run.stdout + run.stderr)
        result.update(exit_code=run.returncode, passed=run.returncode == 0)
        if run.returncode == 0:
            (args.out / "trace.csv").write_text(run.stdout)
            result["traces"] = list(csv.DictReader(run.stdout.splitlines()))
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            rows = result["traces"]
            labels = [r["policy"] + "\nresident=" + r["source_resident"] for r in rows]
            fig, axes = plt.subplots(1, 2, figsize=(10, 4))
            colors = ["#c76e38" if r["policy"] == "production" else "#386cb0" for r in rows]
            axes[0].bar(labels, [100 * int(r["hits"]) / int(r["accesses"]) for r in rows], color=colors)
            axes[0].set_ylabel("Local hit rate (%)")
            axes[0].set_ylim(0, 100)
            axes[1].bar(labels, [int(r["cold_rows_retained"]) for r in rows], color=colors)
            axes[1].set_ylabel("Initial cold rows retained (of 8 ways)")
            axes[1].set_ylim(0, 8)
            fig.suptitle("Actual-method fixture: 8 cold rows, then 64 accesses to 4 new sources")
            fig.tight_layout()
            for suffix in ("png", "pdf"):
                fig.savefig(args.out / ("replacement." + suffix), dpi=160)
            plt.close(fig)
    (args.out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
