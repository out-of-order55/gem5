// SPDX-License-Identifier: BSD-3-Clause
#ifndef __MEM_CACHE_PREFETCH_PDIP_BUFFERED_TRIGGER_HH__
#define __MEM_CACHE_PREFETCH_PDIP_BUFFERED_TRIGGER_HH__

#include <deque>

#include "base/types.hh"

namespace gem5
{
namespace prefetch
{

template <class Trigger>
struct RefillTriggerSelection
{
    const Trigger *trigger = nullptr;
    bool timely = false;
};

// History is ordered by insertion time. Eligibility supplies the PDIP thread,
// trigger-source, and squash checks; timestamps are compared in ticks.
template <class Trigger, class Eligible>
RefillTriggerSelection<Trigger>
selectRefillTrigger(const std::deque<Trigger> &history, Tick miss_tick,
                    Tick refill_tick, Eligible eligible)
{
    if (miss_tick == MaxTick || refill_tick == MaxTick ||
        refill_tick < miss_tick)
        return {};

    const Tick required_lead = refill_tick - miss_tick;
    const Trigger *fallback = nullptr;
    for (auto it = history.rbegin(); it != history.rend(); ++it) {
        if (!eligible(*it) || it->readyTick > miss_tick)
            continue;
        // Compare intervals directly: a negative deadline admits no timely
        // trigger, including a trigger inserted at tick zero.
        if (miss_tick - it->readyTick >= required_lead)
            return {&*it, true};
        if (!fallback || it->readyTick < fallback->readyTick)
            fallback = &*it;
    }
    return {fallback, false};
}

} // namespace prefetch
} // namespace gem5

#endif // __MEM_CACHE_PREFETCH_PDIP_BUFFERED_TRIGGER_HH__
