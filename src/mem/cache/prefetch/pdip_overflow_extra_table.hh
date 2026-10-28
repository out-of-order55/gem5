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

    enum class InsertResult { Disabled, Inserted, Updated, Evicted };

    explicit PdipOverflowExtraTable(unsigned capacity = 0)
      : capacity(std::min(capacity, 64U))
    {}

    unsigned size() const { return entries.size(); }
    unsigned getCapacity() const { return capacity; }

    InsertResult insert(const PdipMetadataKey &key, uint64_t delta_lines)
    {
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
        if (evicted)
            entries.pop_back();
        entries.push_front({key, {delta_lines}});
        return evicted ? InsertResult::Evicted : InsertResult::Inserted;
    }

    std::vector<Target> lookup(const PdipMetadataKey &key)
    {
        std::vector<Target> matches;
        std::vector<std::list<Entry>::iterator> hit_entries;
        for (auto it = entries.begin(); it != entries.end();) {
            if (!(it->key == key)) {
                ++it;
                continue;
            }
            matches.push_back(it->target);
            hit_entries.push_back(it++);
        }
        for (auto it = hit_entries.rbegin(); it != hit_entries.rend(); ++it)
            entries.splice(entries.begin(), entries, *it);
        return matches;
    }

  private:
    struct Entry {
        PdipMetadataKey key;
        Target target;
    };

    const unsigned capacity;
    std::list<Entry> entries;
};

}

#endif
