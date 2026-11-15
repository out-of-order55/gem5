#!/usr/bin/env python3
"""Exercise production local find/allocation/spill methods with backing off.

This isolates row identity and spill semantics; the real-workload DUCB smoke
separately validates timing, reconfiguration, reservation and counter closure.
"""
import argparse
import json
from pathlib import Path
import subprocess

from validate_pdip_metadata_record import function


PREFIX = r'''
#include <algorithm>
#include <map>
#include <memory>
#include <stdexcept>
#include <vector>
#include "mem/cache/pdip_metadata.hh"
#undef panic_if
#define panic_if(c, ...) do { if (c) throw std::runtime_error("invariant"); } while (0)
namespace gem5::prefetch {
class PriorityDirectedPrefetcher {
  public:
    struct Measurement { PdipMetadataKey metadataKey; unsigned generation; };
    struct Entry {
        bool valid=false, dirty=false, nru=false, sourceResident=false;
        Addr trigger=0, tag=0, localFullTag=0;
        PdipMetadataKey metadataKey;
        unsigned generation=0, payload=0;
        std::shared_ptr<Measurement> measurement;
    };
    struct Write { PdipMetadataRecord record; unsigned version=0; };
    std::vector<std::vector<Entry>> table{1, std::vector<Entry>(8)};
    unsigned tableSets=1, activeBackingSize=32768, metadataGeneration=0;
    unsigned metadataWriteVersion=0, schedules=0;
    bool e2dvBitReverse=true, metadataReconfiguring=false, metadataReplay=false;
    std::optional<Entry> metadataUpdateEntry;
    std::map<PdipMetadataKey, Write> metadataWritebacks;
    std::map<PdipMetadataKey, Addr> metadataResidencies;
    struct { unsigned localReplacements=0, requestFull=0, dirtyEvictions=0; } virtualStats;
    unsigned setIndex(Addr) const { return 0; }
    Addr tag(Addr source) const { return source >> 6; }
    PdipMetadataRecord packMetadata(const Entry &e) const {
        PdipMetadataRecord r; r.putBits(0,32,e.payload); return r;
    }
    void invalidateMetadataMiss(const PdipMetadataKey &) {}
    void scheduleMetadata() { ++schedules; }
    auto createEntryMeasurement() { return std::make_shared<Measurement>(); }
    bool localMetadataOnly() const;
    Entry *findMetadata(const PdipMetadataKey &);
    Entry *allocateMetadata(const PdipMetadataKey &);
    void writebackMetadata(Entry &, unsigned);
};
'''

MAIN = r'''
} // namespace gem5::prefetch
using P = gem5::prefetch::PriorityDirectedPrefetcher;
gem5::PdipMetadataKey key(unsigned n) { return {(uint64_t(n)+1)*4096,0,0,false}; }
void require(bool c) { if (!c) throw std::runtime_error("local-only assertion"); }
int main() {
    P p;
    auto *entry=p.allocateMetadata(key(0));
    entry->payload=123; entry->dirty=true;
    const auto generation=entry->generation;
    p.activeBackingSize=0;
    require(p.localMetadataOnly());
    require(p.findMetadata(key(0)) == entry && entry->payload == 123 &&
            entry->generation == generation && entry->dirty);
    // All eight local ways remain usable; replacement has no spill or queue.
    for (unsigned i=1;i<80;++i) {
        auto *e=p.allocateMetadata(key(i)); require(e);
        e->payload=i; e->dirty=true;
    }
    require(p.metadataWritebacks.empty() && !p.schedules &&
            !p.virtualStats.dirtyEvictions && p.virtualStats.localReplacements==72);
    entry=p.findMetadata(key(79)); require(entry && entry->payload==79);
    const auto lastGeneration=entry->generation;
    p.activeBackingSize=32768;
    require(!p.localMetadataOnly());
    require(p.findMetadata(key(79)) == entry && entry->payload==79 &&
            entry->generation==lastGeneration);
    p.writebackMetadata(*entry,0);
    require(p.metadataWritebacks.size()==1 && p.schedules==1 &&
            p.virtualStats.dirtyEvictions==1 && !entry->dirty &&
            p.metadataWritebacks.at(key(79)).record.getBits(0,32)==79);
    p.activeBackingSize=0; p.metadataReconfiguring=true;
    require(!p.localMetadataOnly()); // No local operations during the drain.
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[4]
    source = (root / 'src/mem/cache/prefetch/pdip_virtual.cc').read_text()
    header = (root / 'src/mem/cache/prefetch/pdip.hh').read_text()
    bodies = 'bool\nPriorityDirectedPrefetcher::' + function(header, 'localMetadataOnly() const')
    for name, result in [('findMetadata', 'PriorityDirectedPrefetcher::Entry *'),
                         ('allocateMetadata', 'PriorityDirectedPrefetcher::Entry *'),
                         ('writebackMetadata', 'void')]:
        bodies += '\n' + result + '\n' + function(source, 'PriorityDirectedPrefetcher::' + name)
    args.out.mkdir(parents=True, exist_ok=False)
    fixture = args.out / 'fixture.cc'
    fixture.write_text(PREFIX + bodies + MAIN)
    binary = args.out / 'fixture'
    subprocess.run(['g++', '-std=c++17', '-O1', '-g', '-fsanitize=address,undefined',
                    '-static-libasan', '-static-libubsan', '-no-pie', '-fno-omit-frame-pointer',
                    '-Isrc', '-Iinclude', '-Ibuild/X86', '-Iext', str(fixture), '-o', str(binary)],
                   cwd=root, check=True)
    subprocess.run([str(binary.resolve())], check=True)
    result = dict(passed=True, checks=['local payload and generation retained',
        'local allocation and replacement with backing absent', 'evictions discarded without spill',
        'dirty local row spills again after reenable', 'local operations paused during reconfiguration'],
        scope='production local methods; backing transport and MMIO timing require real gem5 smoke')
    (args.out / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
