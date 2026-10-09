#ifndef __MEM_CACHE_PREFETCH_CRFT_CALL_TRACKER_HH__
#define __MEM_CACHE_PREFETCH_CRFT_CALL_TRACKER_HH__

#include <algorithm>
#include <deque>
#include <memory>
#include <utility>
#include <vector>

#include "mem/cache/prefetch/call_region_footprint_table.hh"

namespace gem5::prefetch
{

class CrftCallTracker
{
  public:
    using TriggerTag = CallRegionFootprintTable::TriggerTag;
    using Call = CrftCallRecord;
    using CallPtr = std::shared_ptr<Call>;
    struct Frame {
        CallPtr call;
        Addr calleeEntry = MaxAddr;
        uint64_t parentCallId = 0;
        uint64_t callCnt = 0;
        Addr condAnchor = MaxAddr;
    };

    CallPtr observe(uint64_t ftq_id, TriggerTag tag, Tick ready_tick)
    {
        auto call = std::make_shared<Call>(
            nextId++, tag, ftq_id, ready_tick, lifecycle);
        remember(call);
        return call;
    }

    void commit(const CallPtr &predicted,
                Addr call_pc, Addr actual_entry, Tick tick)
    {
        if (predicted && predicted->consumed)
            return;
        auto call = predicted;
        if (call)
            call->consumed = true;
        if (!call || !call->valid() ||
            !(call->tag == TriggerTag{call_pc, actual_entry})) {
            if (call)
                call->cancel(Call::Cancellation::Corrected);
            call = std::make_shared<Call>(
                nextId++, TriggerTag{call_pc, actual_entry},
                predicted ? predicted->ftqId : 0, tick, lifecycle, true);
            remember(call);
        } else {
            call->commit();
        }
        const uint64_t parent = stack.empty() ? 0 : stack.back().call->id;
        if (!stack.empty())
            ++stack.back().callCnt;
        stack.push_back({call, actual_entry, parent, 0, MaxAddr});
    }

    void returned()
    {
        if (!stack.empty())
            stack.pop_back();
    }

    const Frame *owner() const { return stack.empty() ? nullptr : &stack.back(); }

    void conditional(Addr target)
    {
        if (!stack.empty())
            stack.back().condAnchor = CallRegionFootprintTable::lineAddress(target);
    }

    CallPtr select(Tick deadline, Tick miss_tick) const
    {
        CallPtr selected;
        for (auto it = recent.rbegin(); it != recent.rend(); ++it) {
            if (!(*it)->valid() || (*it)->readyTick > miss_tick)
                continue;
            if ((*it)->readyTick <= deadline)
                return *it;
            if (!selected || (*it)->readyTick < selected->readyTick)
                selected = *it;
        }
        return selected;
    }

    size_t pendingCount() const { return lifecycle->pending; }
    size_t pendingPeak() const { return lifecycle->peak; }
    const CrftCallLifecycle &counts() const { return *lifecycle; }

    void reset()
    {
        // Records evicted from the FIFO can still be held by BPU/DynInst.
        // Epoch invalidation reaches them without a second registry.
        lifecycle->reset += lifecycle->pending;
        lifecycle->pending = 0;
        ++lifecycle->epoch;
        recent.clear();
        stack.clear();
    }

  private:
    uint64_t nextId = 1;
    std::shared_ptr<CrftCallLifecycle> lifecycle =
        std::make_shared<CrftCallLifecycle>();
    std::deque<CallPtr> recent;
    std::vector<Frame> stack;

    void remember(const CallPtr &call)
    {
        recent.erase(std::remove_if(recent.begin(), recent.end(),
            [](const auto &record) { return !record->valid(); }), recent.end());
        recent.push_back(call);
        if (recent.size() > 6)
            recent.pop_front();
    }
};

} // namespace gem5::prefetch
#endif
