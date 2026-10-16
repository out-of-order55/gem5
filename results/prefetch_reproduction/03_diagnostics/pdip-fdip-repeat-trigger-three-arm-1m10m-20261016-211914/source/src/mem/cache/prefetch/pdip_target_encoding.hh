#ifndef __MEM_CACHE_PREFETCH_PDIP_TARGET_ENCODING_HH__
#define __MEM_CACHE_PREFETCH_PDIP_TARGET_ENCODING_HH__
#include <algorithm>
#include <cstdint>
#include <vector>
namespace gem5::prefetch
{
inline unsigned encodedTargetCapacity(unsigned payload, unsigned width,
                                      unsigned mask, unsigned confidence)
{
    const unsigned per_target = width + mask + confidence;
    return per_target ? std::min(4U, payload / per_target) : 0;
}
template<class Target>
unsigned encodedTargetWidth(const std::vector<Target> &targets)
{
    unsigned width = 0;
    for (const auto &target : targets) {
        uint64_t delta = target.address;
        unsigned bits = 0;
        while (delta) { ++bits; delta >>= 1; }
        width = std::max(width, bits);
    }
    return width;
}
// Rebase can widen a common XOR code without adding a target. Apply the
// same payload invariant after every mutation, not only new insertions.
template<class Target>
unsigned pruneEncodedTargets(std::vector<Target> &targets, unsigned payload,
                             unsigned mask, unsigned confidence)
{
    unsigned removed = 0;
    while (targets.size() > encodedTargetCapacity(
            payload, encodedTargetWidth(targets), mask, confidence)) {
        auto victim = std::min_element(targets.begin(), targets.end(),
            [](const Target &left, const Target &right) {
                return left.confidence < right.confidence;
            });
        targets.erase(victim);
        ++removed;
    }
    return removed;
}
}
#endif
