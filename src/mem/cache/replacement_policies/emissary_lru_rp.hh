/* Copyright (c) 2026 */

#ifndef __MEM_CACHE_REPLACEMENT_POLICIES_EMISSARY_LRU_RP_HH__
#define __MEM_CACHE_REPLACEMENT_POLICIES_EMISSARY_LRU_RP_HH__

#include "mem/cache/replacement_policies/lru_rp.hh"

namespace gem5
{
struct EmissaryLRURPParams;
namespace replacement_policy
{

class EmissaryLRU : public LRU
{
  public:
    typedef EmissaryLRURPParams Params;
    EmissaryLRU(const Params &p);
    ReplaceableEntry *getVictim(const ReplacementCandidates &candidates) const override;

  private:
    const unsigned protectedWays;
};

} // namespace replacement_policy
} // namespace gem5

#endif
