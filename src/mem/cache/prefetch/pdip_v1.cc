/* Copyright (c) 2026 */

#include "mem/cache/prefetch/pdip_v1.hh"

#include <algorithm>

#include "base/logging.hh"

namespace gem5
{
namespace prefetch
{

PDIPV1TargetDictionary::PDIPV1TargetDictionary(
    unsigned num_entries, unsigned associativity, unsigned block_size,
    bool xor_index)
    : assoc(associativity),
      sets(associativity ? num_entries / associativity : 0),
      blockSize(block_size), xorIndex(xor_index), entries(num_entries)
{
    fatal_if(num_entries == 0 || assoc == 0 || blockSize == 0,
             "PDIP V1 target dictionary dimensions must be non-zero");
    fatal_if(num_entries % assoc != 0,
             "PDIP V1 target dictionary entries must be divisible by assoc");
    fatal_if((sets & (sets - 1)) != 0,
             "PDIP V1 target dictionary sets must be a power of two");
    fatal_if((assoc & (assoc - 1)) != 0,
             "PDIP V1 target dictionary associativity must be a power of two");
    fatal_if((blockSize & (blockSize - 1)) != 0,
             "PDIP V1 target dictionary block size must be a power of two");
}

Addr
PDIPV1TargetDictionary::lineAddress(Addr address) const
{
    return address & ~(Addr(blockSize) - 1);
}

unsigned
PDIPV1TargetDictionary::setIndex(Addr address) const
{
    const Addr line = lineAddress(address) / blockSize;
    if (!xorIndex)
        return line & (sets - 1);

    // Mix higher line-number bits into the set index while retaining the
    // full line address in the entry. This is reversible only if the tag is
    // also retained; V1 stores the full line, so no reconstruction is needed.
    unsigned setBits = 0;
    for (unsigned n = sets; n > 1; n >>= 1)
        ++setBits;
    return (line ^ (line >> setBits)) & (sets - 1);
}

PDIPV1TargetDictionary::Entry &
PDIPV1TargetDictionary::entry(TargetID id)
{
    fatal_if(id >= entries.size(), "Invalid PDIP V1 TargetID %u", id);
    return entries[id];
}

const PDIPV1TargetDictionary::Entry &
PDIPV1TargetDictionary::entry(TargetID id) const
{
    fatal_if(id >= entries.size(), "Invalid PDIP V1 TargetID %u", id);
    return entries[id];
}

PDIPV1TargetDictionary::LookupResult
PDIPV1TargetDictionary::findOrAllocate(Addr address)
{
    const Addr target_line = lineAddress(address);
    const unsigned set = setIndex(target_line);
    const size_t first = size_t(set) * assoc;

    for (unsigned way = 0; way < assoc; ++way) {
        Entry &candidate = entries[first + way];
        if (candidate.valid && candidate.targetLine == target_line) {
            candidate.nru = false;
            return {static_cast<TargetID>(first + way), true, false};
        }
    }

    auto victim = std::find_if(entries.begin() + first,
        entries.begin() + first + assoc,
        [](const Entry &candidate) { return !candidate.valid; });
    if (victim == entries.begin() + first + assoc) {
        victim = std::find_if(entries.begin() + first,
            entries.begin() + first + assoc,
            [](const Entry &candidate) {
                return candidate.refCount == 0 && candidate.nru;
            });
    }
    if (victim == entries.begin() + first + assoc) {
        for (auto it = entries.begin() + first;
             it != entries.begin() + first + assoc; ++it) {
            if (it->refCount == 0)
                it->nru = true;
        }
        victim = std::find_if(entries.begin() + first,
            entries.begin() + first + assoc,
            [](const Entry &candidate) { return candidate.refCount == 0; });
    }
    if (victim == entries.begin() + first + assoc)
        return {};

    if (!victim->valid)
        ++allocatedEntries;
    victim->valid = true;
    victim->nru = false;
    victim->targetLine = target_line;
    victim->refCount = 0;
    return {static_cast<TargetID>(victim - entries.begin()), false, true};
}

Addr
PDIPV1TargetDictionary::address(TargetID id) const
{
    const Entry &target = entry(id);
    fatal_if(!target.valid, "PDIP V1 TargetID %u is not valid", id);
    return target.targetLine;
}

void
PDIPV1TargetDictionary::retain(TargetID id)
{
    Entry &target = entry(id);
    fatal_if(!target.valid, "Cannot retain invalid PDIP V1 TargetID %u", id);
    if (target.refCount == 0)
        ++activeEntries;
    ++target.refCount;
    target.nru = false;
}

void
PDIPV1TargetDictionary::release(TargetID id)
{
    Entry &target = entry(id);
    fatal_if(!target.valid || target.refCount == 0,
             "Cannot release unreferenced PDIP V1 TargetID %u", id);
    --target.refCount;
    if (target.refCount == 0) {
        fatal_if(activeEntries == 0,
                 "PDIP V1 active target count underflow");
        --activeEntries;
        target.nru = true;
    }
}

unsigned
PDIPV1TargetDictionary::references(TargetID id) const
{
    return entry(id).refCount;
}

PDIPV1TargetDictionary::DebugEntry
PDIPV1TargetDictionary::debugEntry(unsigned set, unsigned way) const
{
    fatal_if(set >= sets || way >= assoc,
             "Invalid PDIP V1 debug entry (%u, %u)", set, way);
    const auto &value = entries[size_t(set) * assoc + way];
    return {value.valid, value.nru, value.targetLine, value.refCount};
}

} // namespace prefetch
} // namespace gem5
