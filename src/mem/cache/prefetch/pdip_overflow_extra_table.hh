/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_PDIP_OVERFLOW_EXTRA_TABLE_HH__
#define __MEM_CACHE_PREFETCH_PDIP_OVERFLOW_EXTRA_TABLE_HH__

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <list>
#include <vector>

#include "mem/cache/pdip_metadata.hh"

namespace gem5::prefetch
{

class PdipOverflowExtraTable
{
  public:
    static constexpr unsigned InitialUseful = 2;
    struct Target {
        uint64_t deltaLines = 0;
        uint64_t generation = 0;
    };
    // Capture at candidate creation, before a translation can complete.
    // An old request must not reward a replacement or reinserted generation.
    struct Token {
        PdipMetadataKey key;
        uint64_t deltaLines = 0;
        uint64_t generation = 0;
        explicit operator bool() const { return generation != 0; }
    };

    enum class InsertResult { Disabled, Inserted, Updated, Evicted, Deferred };
    enum class RewardResult { Stale, Incremented, Saturated };

    explicit PdipOverflowExtraTable(unsigned capacity = 0, bool useful2 = false)
      : capacity(std::min(capacity, 64U)), useful2(useful2)
    {}

    unsigned size() const { return entries.size(); }
    unsigned getCapacity() const { return capacity; }
    bool usesUseful2() const { return useful2; }
    unsigned initialUseful() const { return useful2 ? InitialUseful : 0; }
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
            if (!useful2)
                entries.splice(entries.begin(), entries, found);
            // Useful2 ignores training recency; original refreshes it above.
            return InsertResult::Updated;
        }
        const bool evicted = entries.size() == capacity;
        if (evicted && !useful2) {
            entries.pop_back();
        } else if (evicted) {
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
        assert(nextGeneration != UINT64_MAX);
        entries.push_front({key, {delta_lines, ++nextGeneration},
                            uint8_t(initialUseful())});
        return evicted ? InsertResult::Evicted : InsertResult::Inserted;
    }

    std::vector<Target> lookup(const PdipMetadataKey &key)
    {
        std::vector<Target> matches;
        std::vector<std::list<Entry>::iterator> hit_entries;
        for (auto it = entries.begin(); it != entries.end(); ++it) {
            if (it->key == key) {
                matches.push_back(it->target);
                if (!useful2)
                    hit_entries.push_back(it);
            }
        }
        // Original policy touches every matching pair, preserving their order,
        // including targets beyond the caller's issue limit.
        for (auto it = hit_entries.rbegin(); it != hit_entries.rend(); ++it)
            entries.splice(entries.begin(), entries, *it);
        return matches;
    }

    bool touch(const Token &token)
    {
        if (!useful2)
            return false;
        for (auto it = entries.begin(); it != entries.end(); ++it) {
            if (matches(*it, token)) {
                entries.splice(entries.begin(), entries, it);
                return true;
            }
        }
        return false;
    }

    RewardResult reward(const Token &token)
    {
        if (!useful2)
            return RewardResult::Stale;
        for (auto it = entries.begin(); it != entries.end(); ++it) {
            if (!matches(*it, token))
                continue;
            if (it->useful < 3) {
                ++it->useful;
                return RewardResult::Incremented;
            }
            return RewardResult::Saturated;
        }
        return RewardResult::Stale;
    }

  private:
    struct Entry {
        PdipMetadataKey key;
        Target target;
        uint8_t useful = 0;
    };

    static bool matches(const Entry &entry, const Token &token)
    {
        return token && entry.key == token.key &&
            entry.target.deltaLines == token.deltaLines &&
            entry.target.generation == token.generation;
    }

    const unsigned capacity;
    const bool useful2;
    std::list<Entry> entries;
    unsigned agedOnLastInsert = 0;
    uint64_t nextGeneration = 0;
};

}

#endif
