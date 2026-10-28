#!/usr/bin/env python3
"""Run actual PDIP record methods in a standalone bounded C++ fixture.

Production function bodies are extracted verbatim, not reimplemented. The
fixture supplies a local row/measurement, feedback lookup stubs, and reserved
64B data blocks; it does not model cache tags, event timing, MMIO, or
asynchronous feedback. Confidence updates and generation checks use the
production method; the feedback lookup is restricted to one installed row.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def function(source, signature):
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    for pos in range(opening, len(source)):
        depth += (source[pos] == "{") - (source[pos] == "}")
        if depth == 0:
            return source[start:pos + 1]
    raise ValueError("unterminated function: " + signature)


PREFIX = r'''
#include <algorithm>
#include <array>
#include <cstdio>
#include <functional>
#include <memory>
#include <stdexcept>
#include <vector>
#include "mem/cache/pdip_metadata.hh"
#include "mem/cache/prefetch/pdip_raw34_layout.hh"
#undef panic_if
#define panic_if(condition, ...) do { if (condition) \
    throw std::runtime_error("rejected metadata layout"); } while (false)
namespace gem5 {
class BaseCache {
  public:
    struct Block { uint8_t data[64]; };
    const unsigned blkSize = 64;
    unsigned metadataRecordBytes = PdipMetadataRecordBytes;
    std::array<Block, 640> blocks;
    std::vector<Block *> metadataBlocks;
    BaseCache() { for (auto &b : blocks) metadataBlocks.push_back(&b); }
    PdipMetadataRecord readPdipMetadataRecord(unsigned slot) const;
    void writePdipMetadataRecord(unsigned slot, const PdipMetadataRecord &r);
};
namespace prefetch {
class PriorityDirectedPrefetcher {
  public:
    struct Target {
        uint64_t address = 0, mask = 0;
        uint8_t confidence = 0;
    };
    struct Measurement { PdipMetadataKey metadataKey; uint32_t generation; };
    using EntryMeasurementPtr = std::shared_ptr<Measurement>;
    struct FecCorrelation { Addr trigger, target; };
    struct Entry {
        PdipMetadataKey metadataKey;
        uint32_t generation = 17;
        uint64_t tag = 0x2ab;
        bool nru = true, dirty = true, valid = true;
        uint8_t targetEncodingBits = 0;
        std::vector<Target> targets;
        std::shared_ptr<Measurement> measurement;
    };
    unsigned targetMaskBits = 4, targetEncodingConfidenceBits = 2;
    unsigned targetEncodingPayloadBits = 60;
    bool sourceRelativeTargetEncoding = true;
    bool targetEncodingUsefulnessFeedback = true, sourceVirtualization = true;
    bool metadataEnabled = true, metadataReconfiguring = false;
    bool metadataReplay = false;
    unsigned lBlkSize = 6;
    PdipMetadataKey metadataOperationKey;
    Entry *feedbackEntry = nullptr;
    struct { unsigned pausedOperations = 0, staleFeedback = 0; } virtualStats;
    struct {
        unsigned targetEncodingConfidenceIncrements = 0;
        unsigned targetEncodingConfidenceDecrements = 0;
        unsigned targetEncodingConfidenceInvalidations = 0;
    } stats;
    Addr blockAddress(Addr address) const { return address & ~Addr(63); }
    Entry *findMetadata(const PdipMetadataKey &key) {
        return feedbackEntry && feedbackEntry->metadataKey == key ?
            feedbackEntry : nullptr;
    }
    Entry *find(Addr trigger) {
        auto key = metadataOperationKey;
        key.source = blockAddress(trigger);
        return findMetadata(key);
    }
    void restoreMetadata(const PdipMetadataKey &, std::function<void()>) {
        throw std::runtime_error("fixture does not model asynchronous restore");
    }
    void recordGlobalTargetState(const Entry &) {}
    void recomputeTargetEncodingWidth(Entry &entry) {
        const unsigned width = encodedTargetWidth(entry.targets);
        entry.targetEncodingBits = width;
    }
    Addr targetAddress(const Entry &, const Target &, Addr) const;
    uint8_t maxTargetConfidence() const;
    void updateTargetConfidence(const FecCorrelation &, int,
                                const EntryMeasurementPtr &);
    std::shared_ptr<Measurement> createEntryMeasurement() {
        return std::make_shared<Measurement>();
    }
    PdipMetadataRecord packMetadata(const Entry &e) const;
    void unpackMetadata(Entry &e, const PdipMetadataRecord &r);
};
}}
'''

MAIN = r'''
using gem5::PdipMetadataRecord;
using gem5::prefetch::signExtendTargetCode;
using gem5::prefetch::displacedTargetAddress;
using Prefetcher = gem5::prefetch::PriorityDirectedPrefetcher;
void require(bool ok, const char *what) {
    if (!ok) throw std::runtime_error(what);
}
int main() {
    try {
        static_assert(sizeof(PdipMetadataRecord) == gem5::PdipRawRecordBytes);
        Prefetcher p;
        unsigned roundtrips = 0, rejected = 0, slotChecks = 0;
        std::array<PdipMetadataRecord, 5> samples;
        for (unsigned count = 0; count <= 4; ++count) {
            for (unsigned width = 0; width <= 63; ++width) {
                Prefetcher::Entry source;
                source.tag = (count * 137 + width * 17) & 1023;
                source.nru = (count + width) & 1;
                source.targetEncodingBits = width;
                source.metadataKey = {0x400000, 0x1000, 3, false};
                for (unsigned i = 0; i < count; ++i) {
                    uint64_t code = width ? ((uint64_t(1) << (width - 1)) |
                        ((i + 1) & ((uint64_t(1) << width) - 1))) : 0;
                    code = signExtendTargetCode(code, width);
                    source.targets.push_back({code, uint64_t((i * 5) & 15),
                                               uint8_t(i & 3)});
                }
                if ((count && width == 0) || count * (width + 6) > 60) {
                    bool caught = false;
                    try { p.packMetadata(source); }
                    catch (const std::runtime_error &) { caught = true; }
                    require(caught, "pack accepted overflowing payload");
                    ++rejected;
                    continue;
                }
                auto record = p.packMetadata(source);
                require(record.targetCount() == count, "target count lost");
                require(record.getBits(1, 1) == source.nru, "NRU damaged");
                require(record.getBits(2, 10) == source.tag, "tag damaged");
                require(record.getBits(12, 6) == width, "width damaged");
                Prefetcher::Entry restored;
                restored.tag = source.tag ^ 1023;
                restored.nru = !source.nru;
                restored.metadataKey = source.metadataKey;
                restored.generation = source.generation;
                p.unpackMetadata(restored, record);
                require(restored.tag == source.tag && restored.nru == source.nru,
                        "unpack lost tag or replacement state");
                require(restored.targets.size() == count, "unpack lost targets");
                require(restored.targetEncodingBits == width, "unpack width");
                require(!restored.dirty, "restored row remains dirty");
                require(restored.measurement->metadataKey == source.metadataKey,
                        "measurement key lost");
                require(restored.measurement->generation == source.generation,
                        "measurement generation lost");
                for (unsigned i = 0; i < count; ++i) {
                    const auto &a = source.targets[i], &b = restored.targets[i];
                    require(a.address == b.address && a.mask == b.mask &&
                        a.confidence == b.confidence, "target payload changed");
                    for (uint64_t trigger : {uint64_t(0x400000),
                                             uint64_t(0xffff800012340000)}) {
                        require(p.targetAddress(restored, b, trigger) ==
                                displacedTargetAddress(trigger, a.address),
                                "compressed VA recovery changed");
                    }
                }
                samples[count] = record;
                ++roundtrips;
            }
        }
        for (unsigned count = 5; count < 8; ++count) {
            PdipMetadataRecord corrupt;
            corrupt.targetCount(count);
            Prefetcher::Entry restored;
            bool caught = false;
            try { p.unpackMetadata(restored, corrupt); }
            catch (const std::runtime_error &) { caught = true; }
            require(caught, "unpack accepted invalid target count");
            ++rejected;
        }
        for (unsigned count = 1; count <= 4; ++count) {
            PdipMetadataRecord corrupt;
            corrupt.targetCount(count);
            corrupt.putBits(12, 6, 60 / count - 6 + 1);
            Prefetcher::Entry restored;
            bool caught = false;
            try { p.unpackMetadata(restored, corrupt); }
            catch (const std::runtime_error &) { caught = true; }
            require(caught, "unpack accepted overflowing payload");
            ++rejected;
        }
        Prefetcher::Entry invalid;
        invalid.targets.resize(5);
        bool caught = false;
        try { p.packMetadata(invalid); }
        catch (const std::runtime_error &) { caught = true; }
        require(caught, "pack accepted five targets");
        ++rejected;
        invalid.targets.clear(); invalid.targetEncodingBits = 64;
        caught = false;
        try { p.packMetadata(invalid); }
        catch (const std::runtime_error &) { caught = true; }
        require(caught, "pack truncated six-bit width");
        ++rejected;

        gem5::BaseCache cache;
        std::array<uint8_t, 40960> expected;
        expected.fill(0xa5);
        for (auto &block : cache.blocks)
            std::fill(std::begin(block.data), std::end(block.data), 0xa5);
        unsigned crossing = 0;
        for (unsigned slot = 0; slot < 4096; ++slot) {
            auto record = samples[slot % 5];
            cache.writePdipMetadataRecord(slot, record);
            std::copy(record.bytes.begin(), record.bytes.begin() + gem5::PdipMetadataRecordBytes,
                      expected.begin() + slot * 10);
            require(cache.readPdipMetadataRecord(slot).bytes == record.bytes,
                    "L2 record roundtrip failed");
            if ((slot * 10) % 64 > 54) ++crossing;
            // Includes preceding/following records and line-boundary padding.
            for (unsigned byte = 0; byte < expected.size(); ++byte)
                require(cache.blocks[byte / 64].data[byte % 64] == expected[byte],
                        "write damaged neighboring record");
            ++slotChecks;
        }
        for (unsigned slot = 0; slot < 4096; ++slot)
            require(cache.readPdipMetadataRecord(slot).bytes ==
                    samples[slot % 5].bytes, "later write damaged old record");

        Prefetcher::Entry source, restored;
        source.metadataKey = {0x400000, 0x1000, 3, false};
        source.targetEncodingBits = 4;
        for (unsigned i = 0; i < 4; ++i)
            source.targets.push_back({i + 1, i, uint8_t(i)});
        restored.metadataKey = source.metadataKey;
        restored.generation = source.generation + 1;
        p.unpackMetadata(restored, p.packMetadata(source));
        p.feedbackEntry = &restored;
        unsigned feedbackChecks = 0;
        for (unsigned i = 0; i < 4; ++i) {
            Prefetcher::FecCorrelation correlation{source.metadataKey.source,
                p.targetAddress(restored, restored.targets[i],
                                source.metadataKey.source)};
            p.updateTargetConfidence(correlation, 1, restored.measurement);
            require(restored.targets[i].confidence == std::min(i + 1, 3u),
                    "restored target confidence update failed");
            ++feedbackChecks;
        }
        auto stale = std::make_shared<Prefetcher::Measurement>(
            *restored.measurement);
        stale->generation = source.generation;
        restored.dirty = false;
        Prefetcher::FecCorrelation correlation{source.metadataKey.source,
            p.targetAddress(restored, restored.targets[0],
                            source.metadataKey.source)};
        p.updateTargetConfidence(correlation, -1, stale);
        require(p.virtualStats.staleFeedback == 1 &&
                restored.targets[0].confidence == 1 && !restored.dirty,
                "old generation modified restored targets");
        ++feedbackChecks;
        p.updateTargetConfidence(correlation, -1, restored.measurement);
        require(restored.targets.size() == 3 &&
                p.stats.targetEncodingConfidenceInvalidations == 1 &&
                p.stats.targetEncodingConfidenceIncrements == 4 &&
                restored.dirty, "valid feedback did not invalidate target");
        ++feedbackChecks;
        std::printf("PASS roundtrips=%u rejected=%u slots=%u crossing=%u "
                    "feedback_checks=%u record_bytes=%u\n", roundtrips,
                    rejected, slotChecks, crossing, feedbackChecks,
                    gem5::PdipMetadataRecordBytes);
    } catch (const std::exception &error) {
        std::fprintf(stderr, "FAIL: %s\n", error.what());
        return 1;
    }
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repo", type=Path,
                        default=Path(__file__).resolve().parents[4])
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    repo, out = args.repo.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    paths = [repo / "src/mem/cache/prefetch/pdip_virtual.cc",
             repo / "src/mem/cache/pdip_metadata.cc",
             repo / "src/mem/cache/pdip_metadata.hh",
             repo / "src/mem/cache/prefetch/pdip.cc"]
    virtual, cache = (path.read_text() for path in paths[:2])
    pdip = paths[3].read_text()
    methods = "\nnamespace gem5::prefetch {\n"
    methods += function(virtual, "PdipMetadataRecord\nPriorityDirectedPrefetcher::packMetadata")
    methods += "\n" + function(virtual, "void\nPriorityDirectedPrefetcher::unpackMetadata")
    for signature in ["Addr\nPriorityDirectedPrefetcher::targetAddress",
                      "uint8_t\nPriorityDirectedPrefetcher::maxTargetConfidence",
                      "void\nPriorityDirectedPrefetcher::updateTargetConfidence"]:
        methods += "\n" + function(pdip, signature)
    methods += "\n}\nnamespace gem5 {\n"
    methods += function(cache, "PdipMetadataRecord\nBaseCache::readPdipMetadataRecord")
    methods += "\n" + function(cache, "void\nBaseCache::writePdipMetadataRecord")
    methods += "\n}\n"
    source = out / "record-fixture.cc"
    source.write_text(PREFIX + methods + MAIN)
    command = [args.cxx, "-std=c++17", "-O1", "-g",
               "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
               "-static-libasan", "-static-libubsan", "-fno-pie", "-no-pie",
               "-Isrc", "-Iinclude", "-Ibuild/X86", "-Iext", str(source),
               "-o", str(out / "record-fixture")]
    compiled = subprocess.run(command, cwd=repo, capture_output=True, text=True)
    (out / "build.log").write_text(compiled.stdout + compiled.stderr)
    result = {"compile_command": command, "compile_exit": compiled.returncode,
              "source_sha256": {str(p.relative_to(repo)):
                                hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in paths}, "passed": False}
    if compiled.returncode == 0:
        run = subprocess.run([str(out / "record-fixture")], cwd=repo,
                             capture_output=True, text=True, timeout=60)
        (out / "test.log").write_text(run.stdout + run.stderr)
        result.update(test_exit=run.returncode, output=run.stdout,
                      passed=run.returncode == 0)
    (out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
