/* Copyright (c) 2026 */

#include "mem/cache/replacement_policies/emissary_lru_rp.hh"

#include "mem/cache/cache_blk.hh"
#include "params/EmissaryLRURP.hh"

namespace gem5
{
namespace replacement_policy
{

EmissaryLRU::EmissaryLRU(const Params &p)
    : LRU(p), protectedWays(p.protected_ways)
{}

ReplaceableEntry *
EmissaryLRU::getVictim(const ReplacementCandidates &candidates) const
{
    assert(!candidates.empty());
    unsigned protectedCount = 0;
    for (const auto candidate : candidates) {
        protectedCount += static_cast<const CacheBlk *>(candidate)->isPBit();
    }
    const bool preferUnprotected = protectedCount < protectedWays &&
        protectedCount != candidates.size();
    ReplaceableEntry *victim = nullptr;
    for (const auto candidate : candidates) {
        const auto block = static_cast<const CacheBlk *>(candidate);
        if (preferUnprotected && block->isPBit())
            continue;
        const auto data = std::static_pointer_cast<LRUReplData>(
            candidate->replacementData);
        const auto victimData = victim ?
            std::static_pointer_cast<LRUReplData>(
                victim->replacementData) : nullptr;
        if (!victim || data->lastTouchTick < victimData->lastTouchTick)
            victim = candidate;
    }
    return victim;
}

} // namespace replacement_policy
} // namespace gem5
