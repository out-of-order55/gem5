#include "mem/cache/prefetch/call_region_footprint_table.hh"

#include <algorithm>

#include "base/logging.hh"
#include "base/intmath.hh"

namespace gem5::prefetch
{

CallRegionFootprintTable::CallRegionFootprintTable(unsigned sets, unsigned assoc,
                                           unsigned slots,
                                           unsigned cond_positions)
    : numSets(sets), numWays(assoc),
      numSlots(std::min<unsigned>(slots, DataSlots)),
      numConditionalPositions(std::min<unsigned>(cond_positions,
                                                  ConditionalPositions)),
      table(numSets, std::vector<Entry>(numWays))
{
    fatal_if(numSets == 0 || numWays == 0 || numSlots == 0,
             "CRFT dimensions must be non-zero");
    fatal_if((numSets & (numSets - 1)) != 0,
             "CRFT sets must be a power of two");
}

uint64_t
CallRegionFootprintTable::mix(uint64_t value)
{
    value += 0x9e3779b97f4a7c15ULL;
    value = (value ^ (value >> 30)) * 0xbf58476d1ce4e5b9ULL;
    value = (value ^ (value >> 27)) * 0x94d049bb133111ebULL;
    return value ^ (value >> 31);
}

size_t
CallRegionFootprintTable::setIndex(Addr call_pc, Addr region_base,
                                   uint64_t context_hash) const
{
    return mix(static_cast<uint64_t>(call_pc) ^
               (static_cast<uint64_t>(region_base) >> 10) ^
               mix(context_hash)) & (numSets - 1);
}

uint64_t
CallRegionFootprintTable::keyTag(Addr call_pc, Addr region_base,
                                 uint64_t context_hash) const
{
    const unsigned index_bits = floorLog2(numSets);
    return mix(static_cast<uint64_t>(call_pc) ^
               (static_cast<uint64_t>(region_base) >> 10) ^
               mix(context_hash)) >> index_bits;
}

CallRegionFootprintTable::Entry *
CallRegionFootprintTable::find(Addr call_pc, Addr region_base,
                               uint64_t context_hash)
{
    const auto index = setIndex(call_pc, region_base, context_hash);
    const auto tag = keyTag(call_pc, region_base, context_hash);
    for (auto &entry : table[index]) {
        if (entry.valid && entry.keyTag == tag &&
            entry.callPc == call_pc && entry.regionBase == region_base &&
            entry.contextHash == context_hash)
            return &entry;
    }
    return nullptr;
}

const CallRegionFootprintTable::Entry *
CallRegionFootprintTable::find(Addr call_pc, Addr region_base,
                               uint64_t context_hash) const
{
    const auto index = setIndex(call_pc, region_base, context_hash);
    const auto tag = keyTag(call_pc, region_base, context_hash);
    for (const auto &entry : table[index]) {
        if (entry.valid && entry.keyTag == tag &&
            entry.callPc == call_pc && entry.regionBase == region_base &&
            entry.contextHash == context_hash)
            return &entry;
    }
    return nullptr;
}

CallRegionFootprintTable::Entry *
CallRegionFootprintTable::allocate(Addr call_pc, Addr region_base,
                                   uint64_t context_hash)
{
    auto &set = table[setIndex(call_pc, region_base, context_hash)];
    auto victim = std::find_if(set.begin(), set.end(),
        [](const Entry &entry) { return !entry.valid; });
    if (victim == set.end()) {
        victim = std::min_element(set.begin(), set.end(),
            [](const Entry &left, const Entry &right) {
                return left.confidence < right.confidence;
            });
        counters.replacements++;
    } else {
        counters.allocations++;
    }
    *victim = Entry{};
    victim->valid = true;
    victim->callPc = call_pc;
    victim->regionBase = region_base;
    victim->contextHash = context_hash;
    victim->keyTag = keyTag(call_pc, region_base, context_hash);
    return &*victim;
}

std::optional<CallRegionFootprintTable::LookupResult>
CallRegionFootprintTable::lookup(Addr call_pc, Addr predicted_callee,
                                 uint64_t context_hash)
{
    counters.lookups++;
    if (call_pc == MaxAddr || predicted_callee == MaxAddr) {
        counters.misses++;
        return std::nullopt;
    }
    const auto region_base = regionBase(predicted_callee);
    const auto *entry = find(call_pc, region_base, context_hash);
    if (!entry) {
        counters.misses++;
        return std::nullopt;
    }
    counters.hits++;
    LookupResult result;
    result.callPc = call_pc;
    result.regionBase = region_base;
    result.contextHash = context_hash;
    result.slots = entry->slots;
    return result;
}

bool
CallRegionFootprintTable::train(Addr call_pc, Addr callee, Addr data_line,
                            const std::vector<uint8_t> &conditional_positions,
                            uint64_t context_hash)
{
    counters.trainEvents++;
    if (call_pc == MaxAddr || callee == MaxAddr || data_line == MaxAddr)
        return false;

    const auto region_base = regionBase(callee);
    const auto line = regionBase(data_line);
    const uint64_t distance = line >= region_base ? line - region_base : 0;
    if (line < region_base || distance >= RegionBytes * 2) {
        counters.trainOverflow++;
        return false;
    }
    const bool segment = distance >= RegionBytes;
    const unsigned line_pos = (distance % RegionBytes) / LineBytes;
    if (line_pos >= LinesPerRegion) {
        counters.trainOverflow++;
        return false;
    }

    auto *entry = find(call_pc, region_base, context_hash);
    if (!entry)
        entry = allocate(call_pc, region_base, context_hash);

    Slot *slot = nullptr;
    for (auto &candidate : entry->slots) {
        if (candidate.valid && candidate.segment == segment &&
            candidate.dataPos == line_pos) {
            slot = &candidate;
            break;
        }
    }
    if (!slot) {
        slot = std::find_if(entry->slots.begin(), entry->slots.end(),
            [](const Slot &candidate) { return !candidate.valid; });
        if (slot == entry->slots.end()) {
            slot = std::min_element(entry->slots.begin(), entry->slots.end(),
                [](const Slot &left, const Slot &right) {
                    return left.confidence < right.confidence;
                });
        }
        *slot = Slot{};
        slot->valid = true;
        slot->segment = segment;
        slot->dataPos = line_pos;
    }

    for (const auto position : conditional_positions) {
        if (position >= LineBytes)
            continue;
        const auto end = slot->conditionalPos.begin() +
            std::min<unsigned>(slot->conditionalCount,
                               numConditionalPositions);
        if (std::find(slot->conditionalPos.begin(), end, position) != end)
            continue;
        if (slot->conditionalCount < numConditionalPositions) {
            slot->conditionalPos[slot->conditionalCount++] = position;
        } else {
            slot->overflow = true;
        }
    }
    slot->confidence = std::min<uint8_t>(3, slot->confidence + 1);
    entry->confidence = std::min<uint8_t>(3, entry->confidence + 1);
    counters.trainAccepted++;
    return true;
}

void
CallRegionFootprintTable::reset()
{
    for (auto &set : table)
        for (auto &entry : set)
            entry = Entry{};
    counters = Stats{};
}

} // namespace gem5::prefetch
