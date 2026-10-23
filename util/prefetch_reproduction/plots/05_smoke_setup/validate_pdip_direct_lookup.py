#!/usr/bin/env python3
"""Exercise the production async lookup callback with retired/squashed FTQs.

This fixture extracts issueTargets verbatim. Cache service and packet delivery
are stubs; a separate gem5 smoke must verify translation and L1I filling.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from validate_pdip_metadata_record import function


PREFIX = r'''
#include <algorithm>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <stdexcept>
#include <cstdio>
#include <vector>
#include "mem/cache/pdip_metadata.hh"
namespace gem5::prefetch {
namespace o3 { using FTSeqNum = uint64_t; }
class PriorityDirectedPrefetcher {
  public:
    using ThreadID = unsigned;
    static constexpr Addr MaxAddr = ~Addr(0);
    struct Entry { bool fillRestored = false; Addr decodedTarget = 0; };
    struct FTQState {
        PdipMetadataKey metadataKey;
        std::shared_ptr<bool> metadataSquashed = std::make_shared<bool>(false);
        bool metadataDirect = false;
        uint64_t ftn = 7, start = 0x400000, end = 0x400040;
        unsigned tid = 0, cause = 4;
        Addr startPc = 0x400000, endPc = 0x40007f, trigger = 0x400000;
        bool branchExitLookup = true, resteerPath = true;
        uint64_t insertTick = 9;
        std::shared_ptr<unsigned> eventTrigger;
    } state;
    struct Victim { bool reused = false; uint64_t epoch = 0; };
    std::map<Addr, Victim> replacementShadow;
    unsigned fecEpochIndex = 0;
    bool monitorOnly = false, eventTriggerTraining = false, debugDb = false;
    bool sourceVirtualization = true, metadataReconfiguring = false;
    bool metadataEnabled = true, metadataReplay = false;
    bool repeatTriggerFilterEnabled = false, squashPrefetches = true;
    bool live = true, local = false;
    unsigned localFinds = 0, issueCalls = 0;
    Addr issuedTarget = 0, addressSpace = 0x1000;
    Entry resident;
    PdipMetadataKey metadataOperationKey;
    std::map<std::pair<ThreadID, uint64_t>, std::weak_ptr<bool>> metadataLookupSquashes;
    std::function<void(const Entry &)> pending;
    struct {
        unsigned repeatTriggerChecks = 0, repeatTriggerSuppressed = 0;
        unsigned repeatTriggerPassed = 0, tableLookups = 0;
        unsigned replacementVictimsReused = 0, replacementVictimsReusedWithin1Epoch = 0;
        unsigned replacementVictimsReusedWithin4Epochs = 0, predictorMisses = 0;
        unsigned admissionVictimReuseGap[16] = {};
    } stats;
    struct {
        unsigned pausedOperations = 0, fallbacks = 0, directSquashed = 0;
        unsigned directContextChanged = 0, directIssued = 0, directWithoutFtq = 0;
        unsigned earlyHits = 0;
    } virtualStats;
    struct Filter { bool matches(unsigned, Addr) { return false; } } repeatTriggerFilter;
    Addr blockAddress(Addr a) { return a & ~Addr(63); }
    PdipMetadataKey metadataKey(Addr a, ThreadID tid) { return {blockAddress(a), addressSpace, uint16_t(tid), false}; }
    FTQState *findFTQByNum(uint64_t, ThreadID) { return live ? &state : nullptr; }
    Entry *findMetadata(const PdipMetadataKey &) { ++localFinds; return local ? &resident : nullptr; }
    Entry *find(Addr a) { return findMetadata(metadataKey(a, 0)); }
    void restoreMetadata(const PdipMetadataKey &, std::function<void()>, bool,
                         std::function<void(const Entry &)> callback) { pending = std::move(callback); }
    void issueTargets(Addr, ThreadID, o3::FTSeqNum);
    void issueEntryTargets(Entry &entry, Addr, ThreadID, uint64_t,
                          const FTQState *saved = nullptr) {
        if (saved && (!(saved->metadataKey == state.metadataKey) || saved->cause != 4 ||
                      saved->startPc != 0x400000 || !saved->resteerPath))
            throw std::runtime_error("lost issue snapshot");
        ++issueCalls;
        issuedTarget = entry.decodedTarget;
    }
    void debugKeySemantics(const char *, const FTQState &, Addr) {}
    template<class... Args> void debugActiveLifecycleEvent(Args...) {}
    unsigned lifetimeGapBucket(uint64_t) { return 0; }
    void begin() {
        state.metadataKey = metadataKey(0x400000, 0);
        issueTargets(0x400000, 0, 7);
        if (!pending) throw std::runtime_error("lookup not submitted");
    }
};
}
'''

MAIN = r'''
using P = gem5::prefetch::PriorityDirectedPrefetcher;
void require(bool ok) { if (!ok) throw std::runtime_error("direct callback assertion"); }
int main() {
    try {
        P::Entry returned;
        returned.decodedTarget = 0x500000;
        P retired;
        retired.begin();
        const auto calls = retired.localFinds;
        retired.live = false;
        retired.pending(returned);
        require(retired.issueCalls == 1 && retired.issuedTarget == 0x500000);
        require(retired.localFinds == calls && !retired.local);
        require(retired.virtualStats.directIssued == 1 && retired.virtualStats.directWithoutFtq == 1);
        P squashed;
        squashed.begin();
        *squashed.metadataLookupSquashes.at({0, 7}).lock() = true;
        squashed.live = false;
        squashed.pending(returned);
        require(squashed.issueCalls == 0 && squashed.virtualStats.directSquashed == 1);
        P changed;
        changed.begin();
        changed.addressSpace = 0x2000;
        changed.pending(returned);
        require(changed.issueCalls == 0 && changed.virtualStats.directContextChanged == 1);
        P retain;
        retain.squashPrefetches = false;
        retain.begin();
        *retain.state.metadataSquashed = true;
        retain.live = false;
        retain.pending(returned);
        require(retain.issueCalls == 1 && retain.virtualStats.directSquashed == 0);
        P local;
        local.local = true;
        local.state.metadataKey = local.metadataKey(0x400000, 0);
        local.resident.decodedTarget = 0x600000;
        local.issueTargets(0x400000, 0, 7);
        require(local.issueCalls == 1 && !local.pending && local.issuedTarget == 0x600000);
        std::puts("PASS retired_ftq_direct=1 no_local_refetch=1 squash_cancel=1 address_space_cancel=1 squash_disabled=1 local_hit=1");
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
    source_path = repo / "src/mem/cache/prefetch/pdip.cc"
    production = source_path.read_text()
    method = function(production, "void\nPriorityDirectedPrefetcher::issueTargets")
    args.out.mkdir(parents=True, exist_ok=False)
    source = args.out / "direct-lookup.cc"
    source.write_text(PREFIX + "\nnamespace gem5::prefetch {\n" + method + "\n}\n" + MAIN)
    command = [args.cxx, "-std=c++17", "-O1", "-g", "-fsanitize=address,undefined",
               "-fno-omit-frame-pointer", "-Isrc", "-Iinclude", "-Ibuild/X86", "-Iext",
               str(source.resolve()), "-o", str((args.out / "direct-lookup").resolve())]
    compiled = subprocess.run(command, cwd=repo, capture_output=True, text=True)
    (args.out / "build.log").write_text(compiled.stdout + compiled.stderr)
    result = dict(compile_exit=compiled.returncode, command=command, passed=False,
                  production_sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(),
                  limits="Actual issueTargets with stubbed backing service/issue; gem5 smoke validates L1I fill.")
    if compiled.returncode == 0:
        run = subprocess.run([str((args.out / "direct-lookup").resolve())], capture_output=True, text=True, timeout=30)
        (args.out / "test.log").write_text(run.stdout + run.stderr)
        result.update(passed=run.returncode == 0, exit_code=run.returncode, output=run.stdout)
    (args.out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
