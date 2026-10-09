#ifndef __MEM_CACHE_PREFETCH_CRFT_CALL_TRACKER_HH__
#define __MEM_CACHE_PREFETCH_CRFT_CALL_TRACKER_HH__

#include <algorithm>
#include <deque>
#include <map>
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
    struct Call {
        uint64_t id = 0;
        TriggerTag tag{};
        uint64_t ftqId = 0;
        Tick readyTick = 0;
        bool valid = true;
        bool committed = false;
    };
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
            Call{nextId++, tag, ftq_id, ready_tick, true, false});
        auto previous = pending.find({ftq_id, tag.callPc});
        if (previous != pending.end())
            previous->second->valid = false;
        pending[{ftq_id, tag.callPc}] = call;
        peakPending = std::max(peakPending, pending.size());
        remember(call);
        return call;
    }

    void commit(uint64_t ftq_id, Addr call_pc, Addr actual_entry, Tick tick)
    {
        auto found = pending.find({ftq_id, call_pc});
        CallPtr call;
        if (found != pending.end()) {
            call = found->second;
            pending.erase(found);
            // A corrected target was never ready under its predicted tag.
            if (call->tag.calleeEntry != actual_entry) {
                call->valid = false;
                call.reset();
            }
        }
        if (!call) {
            call = std::make_shared<Call>(Call{
                nextId++, {call_pc, actual_entry}, ftq_id, tick, true, true});
            remember(call);
        }
        call->committed = true;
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
            if (!(*it)->valid || (*it)->readyTick > miss_tick)
                continue;
            if ((*it)->readyTick <= deadline)
                return *it;
            if (!selected || (*it)->readyTick < selected->readyTick)
                selected = *it;
        }
        return selected;
    }

    size_t squash(uint64_t ftq_id)
    {
        size_t removed = 0;
        auto it = pending.lower_bound({ftq_id, 0});
        while (it != pending.end() && it->first.first == ftq_id) {
            it->second->valid = false;
            it = pending.erase(it);
            ++removed;
        }
        forgetInvalid();
        return removed;
    }

    size_t squashCall(uint64_t ftq_id, Addr call_pc)
    {
        auto found = pending.find({ftq_id, call_pc});
        if (found == pending.end())
            return 0;
        found->second->valid = false;
        pending.erase(found);
        forgetInvalid();
        return 1;
    }

    size_t retireBefore(uint64_t ftq_id)
    {
        // In-order commit cannot later commit an older FTQ's unmatched call.
        // Consumed wrong-path FTQs no longer receive FTQSquash notifications.
        size_t removed = 0;
        auto it = pending.begin();
        while (it != pending.end() && it->first.first < ftq_id) {
            it->second->valid = false;
            it = pending.erase(it);
            ++removed;
        }
        if (removed)
            forgetInvalid();
        return removed;
    }

    size_t pendingCount() const { return pending.size(); }
    size_t pendingPeak() const { return peakPending; }

    void reset()
    {
        for (auto &item : pending)
            item.second->valid = false;
        for (auto &call : recent)
            call->valid = false;
        pending.clear();
        recent.clear();
        stack.clear();
    }

  private:
    uint64_t nextId = 1;
    size_t peakPending = 0;
    std::map<std::pair<uint64_t, Addr>, CallPtr> pending;
    std::deque<CallPtr> recent;
    std::vector<Frame> stack;

    void forgetInvalid()
    {
        recent.erase(std::remove_if(recent.begin(), recent.end(),
            [](const auto &call) { return !call->valid; }), recent.end());
    }

    void remember(const CallPtr &call)
    {
        recent.push_back(call);
        if (recent.size() > 6)
            recent.pop_front();
    }
};

} // namespace gem5::prefetch
#endif
