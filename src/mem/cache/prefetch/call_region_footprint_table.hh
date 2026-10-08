/* Two-level call-trigger relations and shared function footprints. */
#ifndef __MEM_CACHE_PREFETCH_CALL_REGION_FOOTPRINT_TABLE_HH__
#define __MEM_CACHE_PREFETCH_CALL_REGION_FOOTPRINT_TABLE_HH__

#include <array>
#include <cstdint>
#include <optional>
#include <vector>

#include "base/types.hh"

namespace gem5::prefetch
{

class CallRegionFootprintTable
{
  public:
    static constexpr unsigned LineBytes = 64;
    static constexpr unsigned MaskBits = 5;
    static constexpr unsigned MaxTargets = 2;
    static constexpr unsigned ConditionalFootprints = 3;
    static constexpr uint8_t CallConfidenceIndex = 0xff;
    static constexpr uint8_t HighConfidence = 2;

    struct TriggerTag {
        Addr callPc = MaxAddr;
        Addr calleeEntry = MaxAddr;
        bool operator==(const TriggerTag &other) const
        {
            return callPc == other.callPc && calleeEntry == other.calleeEntry;
        }
        bool valid() const { return callPc != MaxAddr && calleeEntry != MaxAddr; }
    };

    struct CondFootprint {
        bool valid = false;
        Addr anchorLine = MaxAddr;
        uint8_t mask = 0;
    };

    struct FunctionEntry {
        bool valid = false;
        Addr actualCallTarget = MaxAddr;
        uint16_t version = 0;
        std::array<CondFootprint, ConditionalFootprints> cond{};
    };

    struct TargetLink {
        bool valid = false;
        Addr actualCallTarget = MaxAddr;
        uint8_t callMask = 0;
        uint8_t callConfidence = 0;
        std::array<uint8_t, ConditionalFootprints> condConfidence{};
        uint16_t footprintVersion = 0;
        uint8_t replacementAge = 0;
        uint64_t generation = 0;
    };

    struct ContextEntry {
        bool valid = false;
        TriggerTag tag{};
        std::array<TargetLink, MaxTargets> targets{};
        uint8_t nextTarget = 0;
    };

    struct TargetLookup {
        TargetLink link{};
        FunctionEntry function{};
    };

    struct LookupResult {
        TriggerTag tag{};
        std::array<TargetLookup, MaxTargets> targets{};
        std::array<unsigned, MaxTargets> order{};
    };

    struct Feedback {
        TriggerTag trigger{};
        Addr actualCallTarget = MaxAddr;
        uint64_t generation = 0;
        uint16_t footprintVersion = 0;
        uint8_t confidenceIndex = CallConfidenceIndex;
        bool operator==(const Feedback &other) const
        {
            return trigger == other.trigger &&
                actualCallTarget == other.actualCallTarget &&
                generation == other.generation &&
                footprintVersion == other.footprintVersion &&
                confidenceIndex == other.confidenceIndex;
        }
    };

    struct Stats {
        uint64_t lookups = 0;
        uint64_t hits = 0;
        uint64_t misses = 0;
        uint64_t targetReplacements = 0;
        uint64_t trainEvents = 0;
        uint64_t trainAccepted = 0;
    };

    CallRegionFootprintTable(unsigned sets = 512, unsigned assoc = 8);
    std::optional<LookupResult> lookup(const TriggerTag &trigger);
    // cond_anchor is the target of the owner's latest taken conditional.
    // MaxAddr trains a call footprint; otherwise train that cond footprint.
    bool train(const TriggerTag &trigger, Addr actual_target, Addr demand_line,
               Addr cond_anchor = MaxAddr, bool timely = true);
    bool current(const Feedback &feedback) const;
    bool penalize(const Feedback &feedback);
    void reset();

    static Addr lineAddress(Addr address)
    {
        return address & ~(Addr(LineBytes) - 1);
    }
    static uint8_t lineBit(Addr anchor, Addr line);
    static unsigned value(const TargetLink &link);
    const Stats &stats() const { return counters; }

  private:
    struct FunctionStorage {
        FunctionEntry entry{};
        std::array<uint64_t, ConditionalFootprints> lastUse{};
        uint64_t age = 0;
    };
    const unsigned numSets;
    const unsigned numWays;
    std::vector<std::vector<ContextEntry>> contexts;
    std::vector<std::vector<FunctionStorage>> functions;
    Stats counters;
    uint64_t nextGeneration = 1;
    uint64_t clock = 0;

    static uint64_t mix(uint64_t value);
    size_t contextSet(const TriggerTag &tag) const;
    size_t functionSet(Addr target) const;
    ContextEntry *findContext(const TriggerTag &tag);
    const ContextEntry *findContext(const TriggerTag &tag) const;
    FunctionStorage *findFunction(Addr target);
    const FunctionStorage *findFunction(Addr target) const;
    ContextEntry &allocateContext(const TriggerTag &tag);
    FunctionStorage &allocateFunction(Addr target);
    TargetLink &allocateTarget(ContextEntry &context, Addr target,
                               uint16_t version);
    void resetCondConfidence(Addr target, uint16_t version);
};

} // namespace gem5::prefetch
#endif
