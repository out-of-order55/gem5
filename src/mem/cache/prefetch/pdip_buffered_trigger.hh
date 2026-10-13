// SPDX-License-Identifier: BSD-3-Clause
#ifndef __MEM_CACHE_PREFETCH_PDIP_BUFFERED_TRIGGER_HH__
#define __MEM_CACHE_PREFETCH_PDIP_BUFFERED_TRIGGER_HH__

#include <algorithm>
#include <deque>
#include <list>
#include <memory>

#include "base/types.hh"

namespace gem5
{
namespace prefetch
{

// Entries retained by an FTQ/miss remain subject to a later branch squash,
// even after capacity replacement removes them from the six-entry history.
template <class Trigger>
class BufferedRedirectHistory
{
  public:
    using Entry = std::shared_ptr<Trigger>;
    std::deque<Entry> entries;

    bool admit(const Entry &entry, bool &already_admitted, size_t capacity)
    {
        if (already_admitted)
            return false;
        already_admitted = true;
        entries.erase(std::remove_if(entries.begin(), entries.end(),
            [](const auto &entry) { return entry->squashed; }), entries.end());
        live.remove_if([](const auto &entry) { return entry.expired(); });
        entries.push_back(entry);
        live.push_back(entry);
        while (entries.size() > capacity)
            entries.pop_front();
        return true;
    }

    // Keep identity and timing from the same real FTQ query. Later FTQs
    // associated with the redirect must not overwrite either field.
    bool bindLookup(const Entry &entry, Addr table_key, Tick now)
    {
        if (!entry || entry->squashed || entry->lookupTick != MaxTick ||
            table_key == MaxAddr || now == MaxTick)
            return false;
        entry->tableKey = table_key;
        entry->lookupTick = now;
        return true;
    }

    size_t squash(ThreadID tid, uint64_t youngest_kept)
    {
        size_t invalidated = 0;
        for (auto it = live.begin(); it != live.end();) {
            auto entry = it->lock();
            if (!entry) {
                it = live.erase(it);
                continue;
            }
            if (entry->tid == tid && entry->branchSeq > youngest_kept &&
                !entry->squashed) {
                entry->squashed = true;
                ++invalidated;
            }
            ++it;
        }
        return invalidated;
    }

  private:
    std::list<std::weak_ptr<Trigger>> live;
};

template <class Trigger>
struct RefillTriggerSelection
{
    const Trigger *trigger = nullptr;
    bool timely = false;
};

// History is ordered by insertion time. Eligibility supplies the PDIP thread,
// trigger-source, and squash checks; timestamps are compared in ticks.
template <class Trigger, class Eligible, class LookupTick>
RefillTriggerSelection<Trigger>
selectRefillTrigger(const std::deque<Trigger> &history, Tick miss_tick,
                    Tick refill_tick, Tick queue_margin,
                    Eligible eligible, LookupTick lookup_tick)
{
    if (miss_tick == MaxTick || refill_tick == MaxTick ||
        refill_tick < miss_tick)
        return {};

    const Tick service = refill_tick - miss_tick;
    // Overflow must never wrap the deadline into an artificially short lead.
    const bool overflow = queue_margin > MaxTick - service;
    const Tick required_lead = overflow ? MaxTick : service + queue_margin;
    const Trigger *fallback = nullptr;
    for (auto it = history.rbegin(); it != history.rend(); ++it) {
        const Tick lookup = lookup_tick(*it);
        if (!eligible(*it) || lookup == MaxTick || lookup > miss_tick)
            continue;
        // Compare intervals directly: a negative deadline admits no timely
        // trigger, including a trigger inserted at tick zero.
        if (!overflow && miss_tick - lookup >= required_lead)
            return {&*it, true};
        if (!fallback || lookup < lookup_tick(*fallback))
            fallback = &*it;
    }
    return {fallback, false};
}

} // namespace prefetch
} // namespace gem5

#endif // __MEM_CACHE_PREFETCH_PDIP_BUFFERED_TRIGGER_HH__
