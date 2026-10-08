#ifndef __MEM_CACHE_PREFETCH_CRFT_REQUEST_HH__
#define __MEM_CACHE_PREFETCH_CRFT_REQUEST_HH__

#include <algorithm>
#include <vector>

#include "mem/cache/prefetch/call_region_footprint_table.hh"

namespace gem5::prefetch
{

struct CrftRequestOwner
{
    CallRegionFootprintTable::Feedback feedback;
    ThreadID tid = InvalidThreadID;
    uint64_t ftqId = 0;
    Addr vline = MaxAddr;
    bool operator==(const CrftRequestOwner &other) const
    {
        return feedback == other.feedback && tid == other.tid &&
               ftqId == other.ftqId && vline == other.vline;
    }
};

inline void
mergeCrftOwners(std::vector<CrftRequestOwner> &destination,
                const std::vector<CrftRequestOwner> &source)
{
    for (const auto &owner : source)
        if (std::find(destination.begin(), destination.end(), owner) ==
            destination.end())
            destination.push_back(owner);
}

struct CrftCandidate
{
    Addr address = MaxAddr;
    bool call = false;
    std::vector<CrftRequestOwner> owners;
};

inline void
addCrftCandidate(std::vector<CrftCandidate> &candidates, Addr address,
                 bool call, const CrftRequestOwner &owner)
{
    address = CallRegionFootprintTable::lineAddress(address);
    for (auto &candidate : candidates) {
        if (candidate.address == address) {
            mergeCrftOwners(candidate.owners, {owner});
            return;
        }
    }
    candidates.push_back({address, call, {owner}});
}

} // namespace gem5::prefetch
#endif
