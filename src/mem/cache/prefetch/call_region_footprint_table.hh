/*
 * Call-conditioned region footprint table.
 *
 * The table deliberately stores only line positions and the byte positions
 * of taken direct conditional branches.  Addresses are reconstructed from
 * the predicted callee region at lookup time.
 */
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
    static constexpr unsigned RegionBytes = 1024;
    static constexpr unsigned LineBytes = 64;
    static constexpr unsigned LinesPerRegion = RegionBytes / LineBytes;
    static constexpr unsigned DataSlots = 4;
    static constexpr unsigned ConditionalPositions = 2;

    struct Slot
    {
        bool valid = false;
        bool segment = false;
        uint8_t dataPos = 0;
        uint8_t conditionalCount = 0;
        std::array<uint8_t, ConditionalPositions> conditionalPos{};
        bool overflow = false;
        uint8_t confidence = 0;
    };

    struct LookupResult
    {
        Addr callPc = MaxAddr;
        Addr regionBase = MaxAddr;
        uint64_t contextHash = 0;
        std::array<Slot, DataSlots> slots{};
    };

    struct Stats
    {
        uint64_t lookups = 0;
        uint64_t hits = 0;
        uint64_t misses = 0;
        uint64_t allocations = 0;
        uint64_t replacements = 0;
        uint64_t trainEvents = 0;
        uint64_t trainAccepted = 0;
        uint64_t trainOverflow = 0;
    };

    CallRegionFootprintTable(unsigned sets = 512, unsigned assoc = 8,
                         unsigned slots = DataSlots,
                         unsigned cond_positions = ConditionalPositions);

    std::optional<LookupResult> lookup(Addr call_pc, Addr predicted_callee,
                                       uint64_t context_hash = 0);

    bool train(Addr call_pc, Addr callee, Addr data_line,
               const std::vector<uint8_t> &conditional_positions,
               uint64_t context_hash = 0);

    void reset();

    static Addr regionBase(Addr address)
    {
        return address & ~(Addr(RegionBytes) - 1);
    }

    const Stats &stats() const { return counters; }
    unsigned sets() const { return numSets; }
    unsigned associativity() const { return numWays; }

  private:
    struct Entry
    {
        bool valid = false;
        Addr callPc = MaxAddr;
        Addr regionBase = MaxAddr;
        uint64_t contextHash = 0;
        uint64_t keyTag = 0;
        uint8_t confidence = 0;
        std::array<Slot, DataSlots> slots{};
    };

    unsigned numSets;
    unsigned numWays;
    unsigned numSlots;
    unsigned numConditionalPositions;
    std::vector<std::vector<Entry>> table;
    Stats counters;

    static uint64_t mix(uint64_t value);
    size_t setIndex(Addr call_pc, Addr region_base,
                    uint64_t context_hash) const;
    uint64_t keyTag(Addr call_pc, Addr region_base,
                    uint64_t context_hash) const;
    Entry *find(Addr call_pc, Addr region_base, uint64_t context_hash);
    const Entry *find(Addr call_pc, Addr region_base,
                      uint64_t context_hash) const;
    Entry *allocate(Addr call_pc, Addr region_base, uint64_t context_hash);
};

} // namespace gem5::prefetch

#endif // __MEM_CACHE_PREFETCH_CALL_REGION_FOOTPRINT_TABLE_HH__
