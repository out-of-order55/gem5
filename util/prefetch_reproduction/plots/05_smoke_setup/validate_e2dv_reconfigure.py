#!/usr/bin/env python3
"""Exercise production E2DV reconfiguration with bounded cache/writeback stubs.

Checks byte preservation, physical ownership, dirty-writeback retry, expansion,
shared-tail role changes and invalid geometry. This is a control/data regression,
not a replacement for a real gem5 timing smoke.
"""
import argparse
from pathlib import Path
import subprocess

from validate_pdip_metadata_record import function


PREFIX = r'''
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <functional>
#include <iostream>
#include <map>
#include <stdexcept>
#include <vector>
#include "mem/cache/pdip_metadata.hh"
#include "mem/cache/prefetch/pdip_raw34_layout.hh"
#undef panic_if
#undef fatal_if
#define panic_if(c, ...) do { if (c) throw std::runtime_error("panic"); } while (0)
#define fatal_if(c, ...) do { if (c) throw std::runtime_error("fatal"); } while (0)
namespace gem5 {
struct CacheBlk {
    enum { DirtyBit = 1 };
    unsigned set, way;
    bool pdipMetadata = false, valid = false, dirty = false;
    uint8_t data[64] = {};
    unsigned getSet() const { return set; }
    unsigned getWay() const { return way; }
    bool isValid() const { return valid; }
    bool isSet(unsigned) const { return dirty; }
};
struct BaseTags {
    virtual ~BaseTags() = default;
    virtual void forEachBlk(std::function<void(CacheBlk &)>) = 0;
    virtual unsigned getSize() const = 0;
};
struct BaseSetAssoc : BaseTags {
    std::vector<CacheBlk> blocks;
    BaseSetAssoc(unsigned sets, unsigned ways) {
        for (unsigned w = 0; w < ways; ++w)
            for (unsigned s = 0; s < sets; ++s)
                blocks.push_back({s, w});
    }
    void forEachBlk(std::function<void(CacheBlk &)> fn) override {
        for (auto &blk : blocks) fn(blk);
    }
    unsigned getSize() const override { return blocks.size() * 64; }
};
struct Trace { void reservation(unsigned, unsigned, bool) {} };
using PacketList = std::vector<unsigned>;
class BaseCache {
  public:
    BaseSetAssoc storage{1024, 16};
    BaseTags *tags = &storage;
    bool metadataE2dv = true, metadataBitReverse = true;
    bool metadataSharedTail = true, compressor = false;
    unsigned blkSize = 64, metadataPhysicalSets = 0;
    unsigned metadataLogicalSets = 1024, metadataLogicalWays = 16;
    unsigned metadataAssoc = 16, metadataActiveBytes = 0;
    unsigned metadataRecordBytes = 10;
    std::vector<CacheBlk *> metadataBlocks;
    std::vector<uint64_t> metadataNormalWayUntil;
    Trace *capacityTrace = nullptr;
    struct Queue { bool empty = true; bool isEmpty() { return empty; } };
    Queue mshrQueue, writeBuffer;
    bool idle = true;
    struct {
        unsigned resizeWritebacks = 0, reservedBytes = 0, capacityRecords = 0;
    } metadataStats;
    unsigned forwardLatency = 1;
    bool pdipMetadataIdle() const { return idle; }
    unsigned clockEdge(unsigned x) { return x; }
    void evictBlock(CacheBlk *blk, PacketList &writes) {
        if (blk->dirty) writes.push_back(1);
        blk->valid = blk->dirty = false;
    }
    void doWritebacks(const PacketList &writes, unsigned) {
        if (!writes.empty()) writeBuffer.empty = false;
    }
    void tracePdipMetadata(const char *) {}
    bool validPdipE2dvGeometry(unsigned, unsigned) const;
    bool reconfigurePdipE2dv(unsigned, unsigned, unsigned);
    bool resizePdipMetadata(unsigned) { return true; }
    unsigned pdipMetadataRecordOffset(unsigned) const;
    unsigned pdipMetadataLogicalSet(Addr) const;
    unsigned pdipMetadataSet(Addr) const;
    PdipMetadataRecord readPdipMetadataRecord(unsigned) const;
    bool metadataRaw34Targets = false;
    unsigned pdipMetadataRecordCapacity(unsigned bytes) const { return bytes/10; }
    struct Monitor { bool frozen = false; uint64_t readWord(unsigned) { return 0; } };
    Monitor monitor;
    Monitor *pdipPgoMonitor() { return &monitor; }
    unsigned pdipCacheSize() const { return tags->getSize(); }
};
namespace prefetch {
class PriorityDirectedPrefetcher {
  public:
    BaseCache *fecCache = nullptr;
    bool pgoEnabled = false, e2dvEnabled = true, e2dvBitReverse = true;
    bool e2dvSharedTail = true, sourceVirtualization = true;
    bool sourceRelativeTargetEncoding = true, metadataEnabled = true;
    bool metadataReconfiguring = false, metadataConfigError = false;
    bool metadataSizeError = false;
    unsigned pgoReadIndex = 0, pendingBackingSize = 0, activeBackingSize = 0;
    unsigned e2dvSets = 1024, e2dvWays = 16;
    unsigned pendingE2dvSets = 1024, pendingE2dvWays = 16;
    struct Entry {
        bool valid = false, dirty = false, sourceResident = false, nru = false;
        uint64_t source = 0, target = 0, generation = 0;
    };
    std::array<std::array<Entry, 2>, 2> table;
    std::map<unsigned, unsigned> metadataResidencies, metadataMisses;
    unsigned metadataMissEpoch = 0;
    struct Pending { bool submitted = true; };
    std::map<unsigned, Pending> metadataPending, metadataWritebacks;
    std::vector<unsigned> pfq, translationq, metadataRetries;
    struct { unsigned reconfigurations = 0; } virtualStats;
    std::function<void()> metadataReconfigurationCallback;
    void serviceMetadata();
    void scheduleMetadata() {}
    uint64_t metadataControlRead(unsigned) const;
    void metadataControlWrite(unsigned, uint64_t);
};
}
'''

MAIN = r'''
} // namespace gem5
using namespace gem5;
void require(bool value, const char *what) {
    if (!value) throw std::runtime_error(what);
}
unsigned bytes(unsigned s, unsigned w, bool shared = true) {
    return pdipE2dvLineCount(s, w, shared) * 64;
}
void mark(BaseCache &c) {
    for (auto *blk : c.metadataBlocks)
        for (unsigned i = 0; i < 64; ++i)
            blk->data[i] = 1 + (blk->set * 7 + blk->way * 11 + i) % 254;
}
void owned(BaseCache &c, unsigned count) {
    unsigned n = 0;
    for (const auto &blk : c.storage.blocks) {
        n += blk.pdipMetadata;
        if (blk.pdipMetadata) require(!blk.valid, "metadata is a normal valid line");
    }
    require(n == count && c.metadataBlocks.size() == count, "reservation leak");
    require(c.metadataStats.reservedBytes == count * 64, "reserved byte count");
}
void check(BaseCache &c, bool preserve_full) {
    for (auto *blk : c.metadataBlocks) {
        const bool kept = preserve_full && blk->way < c.metadataLogicalWays / 6;
        for (unsigned i = 0; i < 64; ++i)
            require(blk->data[i] == (kept ?
                1 + (blk->set * 7 + blk->way * 11 + i) % 254 : 0),
                "record moved, retained incorrectly, or not invalidated");
    }
}
int main() {
    BaseCache c;
    prefetch::PriorityDirectedPrefetcher ctl;
    ctl.fecCache = &c;
    require(ctl.metadataControlRead(88) == 1, "mapping register wrong");
    ctl.metadataControlWrite(64,25);
    require(ctl.metadataConfigError && ctl.pendingE2dvWays == 16,
            "invalid W changed pending geometry");
    ctl.metadataControlWrite(56,2048);
    ctl.metadataControlWrite(0,2);
    require(!ctl.metadataReconfiguring && ctl.metadataConfigError &&
            ctl.metadataEnabled, "invalid apply changed active enable/state");
    ctl.metadataControlWrite(56,512);
    ctl.metadataControlWrite(64,8);
    ctl.metadataControlWrite(8,1);
    ctl.metadataControlWrite(0,3);
    require(!ctl.metadataReconfiguring && ctl.metadataConfigError,
            "mismatched size accepted");
    ctl.metadataControlWrite(8,bytes(512,8));
    ctl.metadataControlWrite(0,3);
    require(ctl.metadataControlRead(24) == 1 &&
            ctl.metadataControlRead(72) == 1024 &&
            ctl.metadataControlRead(80) == 16 &&
            ctl.metadataControlRead(56) == 512,
            "pending geometry published before drain");
    ctl.metadataControlWrite(56,256);
    require(ctl.metadataControlRead(24) == 3 && ctl.pendingE2dvSets == 512,
            "busy write mutated pending geometry");
    ctl.metadataReconfiguring = false;
    ctl.e2dvBitReverse = false;
    ctl.metadataControlWrite(56,256);
    require(ctl.metadataConfigError && ctl.pendingE2dvSets == 512,
            "legacy stride accepted dynamic geometry");
    require(!c.validPdipE2dvGeometry(3, 8), "non power-of-two S accepted");
    require(!c.validPdipE2dvGeometry(2048, 8), "oversized S accepted");
    require(!c.validPdipE2dvGeometry(512, 0), "zero W accepted");
    require(!c.validPdipE2dvGeometry(512, 25), "oversized W accepted");
    c.idle = false;
    require(!c.reconfigurePdipE2dv(bytes(1024,16),1024,16), "busy admitted");
    require(c.metadataBlocks.empty(), "busy changed backing");
    c.idle = true;
    require(c.reconfigurePdipE2dv(bytes(1024,16),1024,16), "initial reservation");
    owned(c, bytes(1024,16)/64);
    // Seed two complete records and exercise production record read addressing.
    for (auto *blk : c.metadataBlocks) std::memset(blk->data, 0, 64);
    const unsigned source_set = 1, source_way = 7;
    const unsigned old_offset = c.pdipMetadataRecordOffset(source_set*16+source_way);
    auto *record_block = c.metadataBlocks[old_offset/64];
    record_block->data[old_offset%64] = 0xa5;
    require(record_block->set == 512 && record_block->way == 1,
            "production lookup not bit-reversed");
    require(c.reconfigurePdipE2dv(bytes(512,16),512,16), "first shrink");
    const unsigned new_offset = c.pdipMetadataRecordOffset(source_set*16+source_way);
    require(c.metadataBlocks[new_offset/64] == record_block, "record pointer moved");
    require(c.readPdipMetadataRecord(source_set*16+source_way).bytes[0] == 0xa5,
            "retained record cannot be queried");
    require(c.pdipMetadataSet(Addr(513)<<6) == 512, "folded query wrong");
    require(c.pdipMetadataSet(Addr(1)<<6) == 512, "retained query wrong");
    owned(c, bytes(512,16)/64);
    mark(c);
    require(c.reconfigurePdipE2dv(bytes(256,8),256,8), "S/W shrink");
    owned(c, bytes(256,8)/64);
    check(c, true);
    // No-op apply preserves the tail too.
    mark(c);
    require(c.reconfigurePdipE2dv(bytes(256,8),256,8), "no-op apply");
    for (auto *blk : c.metadataBlocks)
        require(blk->data[0] == 1 + (blk->set*7+blk->way*11)%254,
                "no-op lost a tail record");
    // Force an ordinary dirty victim in the newly requested area.
    auto &victim = c.storage.blocks[1024 + 2];
    require(!victim.pdipMetadata, "test victim already reserved");
    victim.valid = victim.dirty = true;
    const auto *old_first = c.metadataBlocks.front();
    require(!c.reconfigurePdipE2dv(bytes(512,12),512,12), "did not retry writeback");
    require(c.metadataLogicalSets == 256 && c.metadataLogicalWays == 8 &&
            c.metadataBlocks.front() == old_first && old_first->data[0] == 1,
            "geometry/data changed before writeback drained");
    require(c.metadataStats.resizeWritebacks == 1, "dirty writeback not counted");
    c.writeBuffer.empty = true;
    require(c.reconfigurePdipE2dv(bytes(512,12),512,12), "writeback retry failed");
    require(c.metadataStats.resizeWritebacks == 1, "writeback duplicated");
    owned(c, bytes(512,12)/64);
    // Existing full layer survives expansion. Old W8 tail and new lines do
    // not survive: both can occupy the new full physical layer 1.
    for (auto *blk : c.metadataBlocks) {
        const bool kept = blk->way == 0 && blk->set % 4 == 0;
        for (unsigned i = 0; i < 64; ++i)
            require(blk->data[i] == (kept ?
                1 + (blk->set * 7 + blk->way * 11 + i) % 254 : 0),
                "expansion did not preserve only common old full lines");
    }
    require(c.reconfigurePdipE2dv(0,512,12), "disable failed");
    owned(c, 0);
    require(c.reconfigurePdipE2dv(bytes(512,12),512,12), "reenable failed");
    owned(c, bytes(512,12)/64);
    check(c, false);
    require(c.reconfigurePdipE2dv(0,512,12), "second disable failed");
    c.metadataSharedTail = false;
    require(c.reconfigurePdipE2dv(bytes(512,8,false),512,8), "nonshared setup");
    mark(c);
    require(c.reconfigurePdipE2dv(bytes(256,8,false),256,8), "nonshared shrink");
    owned(c, bytes(256,8,false)/64);
    check(c, true); // partial nonshared layer invalidated, full layer retained
    // Exhaustively exercise all 225 ordered geometry pairs (including no-op)
    // in the new 15-arm action space, using production reconfiguration code.
    for (unsigned os : {64,128,256,512,1024})
      for (unsigned ow : {6,12,18})
       for (unsigned ns : {64,128,256,512,1024})
        for (unsigned nw : {6,12,18}) {
            BaseCache pair;
            require(pair.reconfigurePdipE2dv(bytes(os,ow),os,ow), "pair setup");
            mark(pair);
            require(pair.reconfigurePdipE2dv(bytes(ns,nw),ns,nw), "pair resize");
            owned(pair, ns * (nw/6));
            for (auto *blk : pair.metadataBlocks) {
                const bool kept = blk->set % (1024/os) == 0 && blk->way < ow/6;
                for (unsigned i = 0; i < 64; ++i)
                    require(blk->data[i] == (kept ?
                        1 + (blk->set*7 + blk->way*11 + i)%254 : 0),
                        "15-arm pair lost a retained byte or kept a new byte");
            }
        }
    // Set expansion preserves the physical row without inventing a migration:
    // a source newly assigned to group 64 misses there until retrained, while
    // an old group-0 source can still read the retained group-0 bytes.
    BaseCache split;
    require(split.reconfigurePdipE2dv(bytes(64,12),64,12), "split setup");
    split.metadataBlocks[0]->data[0] = 0xa5;
    require(split.reconfigurePdipE2dv(bytes(128,12),128,12), "split expand");
    require(split.readPdipMetadataRecord(0).bytes[0] == 0xa5,
            "old group-0 record lost");
    require(split.pdipMetadataSet(Addr(64)<<6) == 8 &&
            split.readPdipMetadataRecord(64*12).bytes[0] == 0,
            "expansion unexpectedly migrated or duplicated a record");
    // Execute the production drained-commit tail with local clean/dirty rows.
    prefetch::PriorityDirectedPrefetcher local;
    BaseCache backing;
    local.fecCache = &backing;
    require(backing.reconfigurePdipE2dv(bytes(64,6),64,6), "local backing setup");
    local.activeBackingSize = bytes(64,6);
    local.pendingBackingSize = bytes(128,18);
    local.pendingE2dvSets = 128; local.pendingE2dvWays = 18;
    local.table[0][0] = {true,true,true,false,64,128,17};
    local.table[1][1] = {true,false,false,true,192,256,29};
    local.metadataResidencies[64] = 1024;
    local.metadataMisses[192] = 1;
    local.metadataReconfiguring = true;
    unsigned notified = 0;
    local.metadataReconfigurationCallback = [&] {
        require(!local.metadataReconfiguring && local.e2dvSets == 128 &&
                local.e2dvWays == 18 && local.metadataMisses.empty(),
                "completion notification preceded geometry publication");
        ++notified;
    };
    backing.idle = false;
    local.serviceMetadata();
    require(local.metadataReconfiguring && local.virtualStats.reconfigurations == 0 && !notified,
            "local geometry committed before drain");
    backing.idle = true;
    local.serviceMetadata();
    require(!local.metadataReconfiguring && local.virtualStats.reconfigurations == 1 &&
            local.e2dvSets == 128 && local.e2dvWays == 18 && notified == 1,
            "local commit failed");
    const auto &dirty = local.table[0][0]; const auto &clean = local.table[1][1];
    require(dirty.valid && dirty.dirty && dirty.sourceResident && !dirty.nru &&
            dirty.source == 64 && dirty.target == 128 && dirty.generation == 17,
            "local dirty row or replacement/generation state changed");
    require(clean.valid && !clean.dirty && !clean.sourceResident && clean.nru &&
            clean.source == 192 && clean.target == 256 && clean.generation == 29,
            "local clean row changed");
    require(local.metadataResidencies.at(64) == 1024 && local.metadataMisses.empty() &&
            local.metadataMissEpoch == 1, "residency or negative-cache state wrong");
    local.e2dvBitReverse = false;
    local.metadataReconfigurationCallback = {};
    local.metadataReconfiguring = true;
    local.serviceMetadata();
    require(!local.table[0][0].valid && !local.table[1][1].valid &&
            local.metadataResidencies.empty(), "legacy resize stopped clearing local rows");
    std::cout << "PASS: production addressing, in-place shrink, tail roles, "
        "expansion, dirty writeback retry, disable/reenable, invalid geometry, "
        "pending/active registers, rejected busy/invalid controls, 225 geometry "
        "pairs, clean/dirty local retention and negative-cache invalidation\n";
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[4]
    source = (root / 'src/mem/cache/pdip_metadata.cc').read_text()
    virtual = (root / 'src/mem/cache/prefetch/pdip_virtual.cc').read_text()
    methods = ['bool\nBaseCache::validPdipE2dvGeometry(',
               'bool\nBaseCache::reconfigurePdipE2dv(',
               'unsigned\nBaseCache::pdipMetadataRecordOffset(',
               'unsigned\nBaseCache::pdipMetadataLogicalSet(',
               'unsigned\nBaseCache::pdipMetadataSet(',
               'PdipMetadataRecord\nBaseCache::readPdipMetadataRecord(']
    args.out.mkdir(parents=True, exist_ok=False)
    fixture = args.out / 'fixture.cc'
    controls = '\nnamespace prefetch {\n' + '\n'.join(
        function(virtual, sig + '\nPriorityDirectedPrefetcher::' + method)
        for sig, method in [('uint64_t', 'metadataControlRead('),
                            ('void', 'metadataControlWrite(')]) + '\n}\n'
    service = function(virtual, 'void\nPriorityDirectedPrefetcher::serviceMetadata(')
    commit_start = service.index('    if (metadataReconfiguring && metadataPending.empty()')
    commit = ('\nnamespace prefetch {\nvoid\n'
              'PriorityDirectedPrefetcher::serviceMetadata()\n{\n' +
              service[commit_start:] + '\n}\n')
    fixture.write_text(PREFIX + '\n'.join(function(source, m) for m in methods) +
                       controls + commit + MAIN)
    binary = args.out / 'fixture'
    subprocess.run(['g++', '-std=c++17', '-O1', '-g', '-fsanitize=address,undefined',
                    '-static-libasan', '-static-libubsan', '-no-pie',
                    '-fno-omit-frame-pointer', '-Isrc', '-Ibuild/X86',
                    str(fixture), '-o', str(binary)], cwd=root, check=True)
    subprocess.run([str(binary.resolve())], cwd=root, check=True)


if __name__ == '__main__':
    main()
