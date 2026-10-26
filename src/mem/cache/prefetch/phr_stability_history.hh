// SPDX-License-Identifier: BSD-3-Clause
// DJOLT and conditional branch histories used for call-event PDIP signatures.
#ifndef __MEM_CACHE_PREFETCH_PHR_STABILITY_HISTORY_HH__
#define __MEM_CACHE_PREFETCH_PHR_STABILITY_HISTORY_HH__

#include <cstdint>
#include <deque>
#include <stdexcept>
#include <vector>

namespace gem5::prefetch {

class PhrStabilityHistory
{
  public:
    static constexpr unsigned Bits = 23;
    static constexpr uint32_t Mask = (1U << Bits) - 1;
    enum class KeyMode { Djolt, GlobalCond, CallFrozen };
    struct Snapshot {
        uint64_t id = 0, epoch = 0, order = 0, tick = 0, domain = 0;
        uint32_t global = 0, local = 0, call = 0;
        uint32_t callGlobal = 0, callCond = 0;
        uint64_t globalTick = 0, localTick = 0, callTick = 0;
        bool globalValid = false, callValid = false;
    };

  private:
    std::vector<uint32_t> calls;
    std::deque<uint32_t> localPath, fullCondPath;
    unsigned head = 0, condLength;
    uint64_t returns = 0;
    Snapshot state;

    static uint32_t fold(const std::deque<uint32_t> &path)
    {
        uint32_t value = 0;
        for (auto token : path) {
            value = ((value << (Bits - 5)) | (value >> 5)) & Mask;
            value = (value ^ token ^ (token >> 2)) & Mask;
        }
        return value;
    }
    uint32_t signature() const
    {
        // Exact FIFO_RETCNT folding from d_jolt.cc::makeSignature().
        uint32_t value = 0;
        for (unsigned i = 0; i < calls.size(); ++i) {
            const uint32_t pc = calls[(head + i) % calls.size()];
            value = (value << (Bits - 5)) | (value >> 5);
            value = (value ^ pc ^ (pc >> 2)) & Mask;
        }
        return (value ^ uint32_t(returns * 0xabcdULL)) & Mask;
    }
    void append(std::deque<uint32_t> &path, uint32_t token)
    {
        path.push_back(token);
        if (path.size() > condLength) path.pop_front();
    }

  public:
    PhrStabilityHistory(unsigned call_length = 7, unsigned cond_length = 16)
        : calls(call_length), condLength(cond_length)
    {
        if (!call_length || !cond_length)
            throw std::invalid_argument("PHR history lengths must be positive");
    }
    static uint32_t combine(uint32_t global, uint32_t local)
    {
        // Keep the raw pair as well; this projection can collide.
        return (global ^ ((local << 11) | (local >> (Bits - 11)))) & Mask;
    }
    static bool tableAddress(const Snapshot &snapshot, KeyMode mode,
                             uint64_t &address)
    {
        uint32_t signature;
        if (mode == KeyMode::Djolt) {
            if (!snapshot.globalValid)
                return false;
            signature = snapshot.global;
        } else if (mode == KeyMode::GlobalCond) {
            if (!snapshot.globalValid)
                return false;
            signature = combine(snapshot.global, snapshot.local);
        } else {
            if (!snapshot.callValid)
                return false;
            signature = snapshot.call;
        }
        address = uint64_t(signature) << 6;
        return true;
    }
    void branch(uint64_t pc, bool call, bool ret, bool cond,
                bool taken, uint64_t tick)
    {
        if (call || ret) {
            if (ret) {
                ++returns;
            } else {
                returns = 0;
                calls[head] = uint32_t(pc);
                head = (head + 1) % calls.size();
            }
            state.global = signature();
            state.globalTick = tick;
            state.globalValid = true;
            if (!ret) {
                // Call snapshot includes the rolling conditional path before
                // resetting the local region. Returns do not overwrite it.
                state.callGlobal = state.global;
                state.callCond = fold(fullCondPath);
                state.call = combine(state.callGlobal, state.callCond);
                state.callTick = tick;
                state.callValid = true;
            }
            // Local means since the latest call OR return, not a per-PC table.
            localPath.clear();
            state.local = 0;
            state.localTick = tick;
        } else if (cond) {
            const uint32_t token = (uint32_t(pc) << 1) | unsigned(taken);
            append(localPath, token);
            append(fullCondPath, token);
            state.local = fold(localPath);
            state.localTick = tick;
        }
    }
    Snapshot snapshot() const { return state; }
    void discontinuity()
    {
        const auto next_domain = state.domain + 1;
        *this = PhrStabilityHistory(calls.size(), condLength);
        state.domain = next_domain;
    }
};
}
#endif
