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

    // Require the source branch's exact FTQ query. A successor query, even
    // from the same thread or PC recurrence, cannot supply its timestamp.
    bool bindSourceLookup(const Entry &entry, Addr query_key, Tick query_tick)
    {
        if (!entry || entry->squashed || entry->lookupTick != MaxTick ||
            entry->trigger == MaxAddr || query_key != entry->trigger ||
            query_tick == MaxTick || query_tick > entry->redirectTick)
            return false;
        entry->tableKey = entry->trigger;
        entry->lookupTick = query_tick;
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

// Redirect insertion order need not match source FTQ query order. Compare all
// eligible timestamps to select the latest timely or earliest fallback query.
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
    const Trigger *timely = nullptr;
    for (auto it = history.rbegin(); it != history.rend(); ++it) {
        const Tick lookup = lookup_tick(*it);
        if (!eligible(*it) || lookup == MaxTick || lookup > miss_tick)
            continue;
        // Compare intervals directly: a negative deadline admits no timely
        // trigger, including a trigger inserted at tick zero.
        if (!overflow && miss_tick - lookup >= required_lead &&
            (!timely || lookup > lookup_tick(*timely)))
            timely = &*it;
        if (!fallback || lookup < lookup_tick(*fallback))
            fallback = &*it;
    }
    return timely ? RefillTriggerSelection<Trigger>{timely, true} :
                    RefillTriggerSelection<Trigger>{fallback, false};
}

} // namespace prefetch
} // namespace gem5

#endif // __MEM_CACHE_PREFETCH_PDIP_BUFFERED_TRIGGER_HH__
