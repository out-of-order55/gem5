/*
 * Copyright (c) 2026
 * All rights reserved.
 */

#ifndef __MEM_CACHE_PREFETCH_PDIP_V1_HH__
#define __MEM_CACHE_PREFETCH_PDIP_V1_HH__

#include <cstddef>
#include <cstdint>
#include <limits>
#include <vector>

#include "base/types.hh"

namespace gem5
{
namespace prefetch
{

/**
 * Shared target-address dictionary for the PDIP V1 organization.
 *
 * Trigger entries retain the returned physical ID while this object owns the
 * full cache-line address. Referenced entries are pinned; only invalid or
 * unreferenced entries may be allocated on a miss.
 */
class PDIPV1TargetDictionary
{
  public:
    using TargetID = uint32_t;
    static constexpr TargetID InvalidTargetID =
        std::numeric_limits<TargetID>::max();

    struct LookupResult
    {
        TargetID id = InvalidTargetID;
        bool hit = false;
        bool allocated = false;

        explicit operator bool() const { return id != InvalidTargetID; }
    };

    PDIPV1TargetDictionary(unsigned entries, unsigned assoc,
                           unsigned block_size, bool xor_index = false);

    LookupResult findOrAllocate(Addr address);
    Addr address(TargetID id) const;
    void retain(TargetID id);
    void release(TargetID id);

    unsigned references(TargetID id) const;
    unsigned setIndexFor(TargetID id) const { return id / assoc; }
    unsigned wayFor(TargetID id) const { return id % assoc; }
    unsigned setIndexForAddress(Addr address) const { return setIndex(address); }
    struct DebugEntry {
        bool valid;
        bool nru;
        Addr targetLine;
        unsigned refCount;
    };
    DebugEntry debugEntry(unsigned set, unsigned way) const;
    size_t occupancy() const { return activeEntries; }
    size_t validEntries() const { return allocatedEntries; }
    size_t capacity() const { return entries.size(); }
    unsigned numSets() const { return sets; }
    unsigned associativity() const { return assoc; }

  private:
    struct Entry
    {
        bool valid = false;
        bool nru = true;
        Addr targetLine = 0;
        unsigned refCount = 0;
    };

    Addr lineAddress(Addr address) const;
    unsigned setIndex(Addr address) const;
    Entry &entry(TargetID id);
    const Entry &entry(TargetID id) const;

    const unsigned assoc;
    const unsigned sets;
    const unsigned blockSize;
    const bool xorIndex;
    std::vector<Entry> entries;
    size_t allocatedEntries = 0;
    size_t activeEntries = 0;
};

} // namespace prefetch
} // namespace gem5

#endif // __MEM_CACHE_PREFETCH_PDIP_V1_HH__
