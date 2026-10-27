#ifndef __MEM_CACHE_PREFETCH_PDIP_TARGET_ENCODING_HH__
#define __MEM_CACHE_PREFETCH_PDIP_TARGET_ENCODING_HH__
#include <algorithm>
#include <cstdint>
#include <vector>
namespace gem5::prefetch
{
// Keep signed displacements sign-extended in uint64_t, so storage/arithmetic
// uses defined unsigned operations even for negative values. VA line numbers
// are at most 58 bits; their mathematical difference fits signed 59 bits.
inline uint64_t targetLineDisplacement(uint64_t source, uint64_t target,
                                       unsigned line_bits = 6)
{
    return (target >> line_bits) - (source >> line_bits);
}
inline unsigned signedTargetWidth(uint64_t code)
{
    uint64_t magnitude = (code >> 63) ? ~code : code;
    unsigned width = 1; // Include the sign bit, also for zero and -1.
    while (magnitude) { ++width; magnitude >>= 1; }
    return width;
}
inline uint64_t signExtendTargetCode(uint64_t code, unsigned width)
{
    if (!width) return 0;
    if (width >= 64) return code;
    const uint64_t mask = (uint64_t(1) << width) - 1;
    code &= mask;
    return (code & (uint64_t(1) << (width - 1))) ? code | ~mask : code;
}
inline uint64_t displacedTargetAddress(uint64_t source, uint64_t code,
                                       unsigned line_bits = 6)
{
    return ((source >> line_bits) + code) << line_bits;
}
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
        width = std::max(width, signedTargetWidth(target.address));
    }
    return width;
}
// Rebase can widen a common signed code without adding a target. Apply the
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
