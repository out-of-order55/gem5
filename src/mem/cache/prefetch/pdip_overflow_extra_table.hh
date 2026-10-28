/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_PDIP_OVERFLOW_EXTRA_TABLE_HH__
#define __MEM_CACHE_PREFETCH_PDIP_OVERFLOW_EXTRA_TABLE_HH__

#include <algorithm>
#include <cstdint>
#include <list>
#include <vector>

#include "mem/cache/pdip_metadata.hh"

namespace gem5::prefetch
{

class PdipOverflowExtraTable
{
  public:
    struct Target {
        uint64_t deltaLines = 0;
    };

    enum class InsertResult { Disabled, Inserted, Updated, Evicted, Deferred };

    explicit PdipOverflowExtraTable(unsigned capacity = 0)
      : capacity(std::min(capacity, 64U))
    {}

    unsigned size() const { return entries.size(); }
    unsigned getCapacity() const { return capacity; }
    unsigned lastAged() const { return agedOnLastInsert; }
    unsigned usefulSum() const
    {
        unsigned sum = 0;
        for (const auto &entry : entries)
            sum += entry.useful;
        return sum;
    }

    InsertResult insert(const PdipMetadataKey &key, uint64_t delta_lines)
    {
        agedOnLastInsert = 0;
        if (!capacity)
            return InsertResult::Disabled;
        auto found = std::find_if(entries.begin(), entries.end(),
            [&key, delta_lines](const Entry &entry) {
                return entry.key == key && entry.target.deltaLines == delta_lines;
            });
        if (found != entries.end()) {
            entries.splice(entries.begin(), entries, found);
            return InsertResult::Updated;
        }
        const bool evicted = entries.size() == capacity;
        if (evicted) {
            // One bounded LRU-to-MRU pass per admission. A protected entry
            // gets one decrement, never an immediate decrement-and-evict.
            auto victim = entries.end();
            for (auto it = entries.end(); it != entries.begin();) {
                --it;
                if (!it->useful) {
                    victim = it;
                    break;
                }
                --it->useful;
                ++agedOnLastInsert;
            }
            if (victim == entries.end())
                return InsertResult::Deferred;
            entries.erase(victim);
        }
        entries.push_front({key, {delta_lines}, 0});
        return evicted ? InsertResult::Evicted : InsertResult::Inserted;
    }

    std::vector<Target> lookup(const PdipMetadataKey &key) const
    {
        std::vector<Target> matches;
        for (const auto &entry : entries)
            if (entry.key == key)
                matches.push_back(entry.target);
        return matches;
    }

    bool touch(const PdipMetadataKey &key, uint64_t delta_lines)
    {
        for (auto it = entries.begin(); it != entries.end(); ++it) {
            if (it->key == key && it->target.deltaLines == delta_lines) {
                entries.splice(entries.begin(), entries, it);
                return true;
            }
        }
        return false;
    }

    struct FetchResult {
        unsigned matched = 0;
        unsigned incremented = 0;
    };

    FetchResult fetched(const PdipMetadataKey &fetch_key,
                        unsigned line_bits = 6)
    {
        FetchResult result;
        std::vector<std::list<Entry>::iterator> used;
        // A demand fetch rewards all resident correlations for this target
        // in this address space, irrespective of which prefetcher supplied it.
        // Preserve the relative order of entries rewarded by the same fetch.
        for (auto it = entries.end(); it != entries.begin();) {
            --it;
            const uint64_t target = ((it->key.source >> line_bits) +
                                    it->target.deltaLines) << line_bits;
            if (it->key.addressSpace != fetch_key.addressSpace ||
                it->key.context != fetch_key.context ||
                it->key.secure != fetch_key.secure ||
                target != fetch_key.source)
                continue;
            ++result.matched;
            if (it->useful < 3) {
                ++it->useful;
                ++result.incremented;
            }
            used.push_back(it);
        }
        for (auto it : used)
            entries.splice(entries.begin(), entries, it);
        return result;
    }

  private:
    struct Entry {
        PdipMetadataKey key;
        Target target;
        uint8_t useful = 0;
    };

    const unsigned capacity;
    std::list<Entry> entries;
    unsigned agedOnLastInsert = 0;
};

}

#endif
