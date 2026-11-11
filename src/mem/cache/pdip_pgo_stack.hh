/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PDIP_PGO_STACK_HH__
#define __MEM_CACHE_PDIP_PGO_STACK_HH__
#include <algorithm>
#include <array>
#include <cstdint>
#include <vector>
#include "base/logging.hh"
namespace gem5
{
// UCP functional access-stack model: allocates on reference, not on fill.
// Independent of real-cache capacity evictions. Not a timing/coherence oracle.
class PdipPgoStack {
  public:
    struct Key {
        uint64_t line; bool secure;
        bool operator==(const Key &b) const
        { return line == b.line && secure == b.secure; }
    };
    struct Set {
        unsigned physical = 0;
        std::vector<Key> lru;
        std::array<std::array<uint64_t, 16>, 2> hits{};
    };
    unsigned numSets, numWays, sampleCount, stride;
    std::vector<Set> sets;
    PdipPgoStack(unsigned physicalSets, unsigned ways, unsigned samples,
                 uint32_t seed);
    // demandClass: 0 instruction, 1 data, 2 non-demand.
    unsigned access(uint64_t line, bool secure, unsigned demandClass,
                    bool allocate = true);
    void invalidate(uint64_t line, bool secure);
    void reset(); // counters only; retain stack warmup
    static unsigned reservedWays(unsigned bytes, unsigned physicalSet,
                                 unsigned physicalSets)
    {
        const unsigned lines = bytes / 64;
        return lines / physicalSets + (physicalSet < lines % physicalSets);
    }
};

inline PdipPgoStack::PdipPgoStack(unsigned physicalSets, unsigned ways,
    unsigned samples, uint32_t seed)
    : numSets(physicalSets), numWays(ways), sampleCount(samples),
      stride(samples ? physicalSets / samples : 0), sets(samples)
{
    fatal_if(!samples || samples > physicalSets || physicalSets % samples ||
             !ways || ways > 16, "Invalid PDIP PGO sampled stack geometry");
    for (unsigned i = 0; i < samples; ++i) {
        // One reproducible pseudo-random sample per consecutive stratum.
        seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
        sets[i].physical = i * stride + seed % stride;
        sets[i].lru.reserve(ways);
    }
}
inline unsigned
PdipPgoStack::access(uint64_t line, bool secure, unsigned demand, bool allocate)
{
    unsigned physical = line % numSets;
    auto &s = sets[physical / stride];
    if (s.physical != physical) return UINT32_MAX;
    const Key key{line, secure};
    auto it = std::find(s.lru.begin(), s.lru.end(), key);
    unsigned depth = it == s.lru.end() ? 0 : it - s.lru.begin() + 1;
    if (depth && demand < 2) ++s.hits[demand][depth - 1];
    if (it != s.lru.end()) s.lru.erase(it);
    else if (!allocate) return depth;
    s.lru.insert(s.lru.begin(), key);
    if (s.lru.size() > numWays) s.lru.pop_back();
    return depth;
}
inline void PdipPgoStack::invalidate(uint64_t line, bool secure)
{
    unsigned physical = line % numSets;
    auto &s = sets[physical / stride];
    if (s.physical != physical) return;
    auto it = std::find(s.lru.begin(), s.lru.end(), Key{line, secure});
    if (it != s.lru.end()) s.lru.erase(it);
}
inline void PdipPgoStack::reset()
{
    for (auto &s : sets) s.hits = {};
}

}
#endif
