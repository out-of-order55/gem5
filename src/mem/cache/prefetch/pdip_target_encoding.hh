#ifndef __MEM_CACHE_PREFETCH_PDIP_TARGET_ENCODING_HH__
#define __MEM_CACHE_PREFETCH_PDIP_TARGET_ENCODING_HH__
#include <algorithm>
#include <cstdint>
#include <utility>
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

// Same 80-bit encoded backing row: the existing six-bit header stores the
// anchor width. Confidence-free rows derive offset width from the budget and
// serialize the anchor first. Legacy confidence rows retain their old header.
struct SharedTargetLayout
{
    unsigned anchor = 0;
    unsigned baseWidth = 0;
    unsigned offsetWidth = 0;
    unsigned bits = 0;
};

template<class Target>
SharedTargetLayout sharedTargetLayout(const std::vector<Target> &targets,
                                     unsigned mask, unsigned confidence)
{
    SharedTargetLayout best;
    if (targets.empty())
        return best;
    best.bits = ~0U;
    for (unsigned anchor = 0; anchor < targets.size(); ++anchor) {
        SharedTargetLayout candidate;
        candidate.anchor = anchor;
        candidate.baseWidth = signedTargetWidth(targets[anchor].address);
        for (unsigned i = 0; i < targets.size(); ++i) {
            if (i != anchor)
                candidate.offsetWidth = std::max(candidate.offsetWidth,
                    signedTargetWidth(targets[i].address -
                                      targets[anchor].address));
        }
        candidate.bits = candidate.baseWidth +
            (targets.size() - 1) * candidate.offsetWidth +
            targets.size() * (mask + confidence) +
            (targets.size() > 1 ? 8 : 0);
        if (candidate.bits < best.bits)
            best = candidate;
    }
    return best;
}

// Confidence-free format: anchor is serialized first; no anchor index or
// offset-width field. Width is determined by payload, count and base width.
inline unsigned derivedSharedOffsetWidth(unsigned payload, unsigned count,
                                         unsigned base, unsigned mask)
{
    const unsigned budget = std::min(payload, 60U);
    if (count <= 1 || base + count * mask >= budget)
        return 0;
    return (budget - base - count * mask) / (count - 1);
}

template<class Target>
SharedTargetLayout compactSharedLayout(const std::vector<Target> &targets,
                                       unsigned payload, unsigned mask)
{
    SharedTargetLayout best;
    if (targets.empty()) return best;
    best.bits = ~0U;
    for (unsigned a = 0; a < targets.size(); ++a) {
        const unsigned b = signedTargetWidth(targets[a].address);
        const unsigned o = derivedSharedOffsetWidth(payload, targets.size(), b, mask);
        bool fits = b <= 63 && b + targets.size()*mask <= std::min(payload,60U);
        for (unsigned i = 0; i < targets.size(); ++i)
            if (i != a && signedTargetWidth(targets[i].address-targets[a].address) > o)
                fits = false;
        const unsigned bits = b + targets.size()*mask + (targets.size()-1)*o;
        // Prefer a smaller anchor width, then its unsigned displacement,
        // making the choice independent of vector order and pack/unpack.
        if (fits && (best.bits == ~0U || b < best.baseWidth ||
            (b == best.baseWidth && targets[a].address < targets[best.anchor].address)))
            best = {a,b,o,bits};
    }
    return best;
}

template<class Target>
bool sharedTargetsFit(const std::vector<Target> &targets, unsigned payload,
                      unsigned mask, unsigned confidence)
{
    const auto layout = confidence ? sharedTargetLayout(targets, mask, confidence) :
        compactSharedLayout(targets, payload, mask);
    return targets.size() <= 4 && layout.baseWidth <= 63 &&
        layout.offsetWidth <= 63 && layout.bits <= std::min(payload, 60U);
}

template<class Target>
unsigned pruneSharedTargets(std::vector<Target> &targets, unsigned payload,
                            unsigned mask, unsigned confidence)
{
    unsigned removed = 0;
    while (!sharedTargetsFit(targets, payload, mask, confidence)) {
        const auto victim = std::min_element(targets.begin(), targets.end(),
            [](const Target &a, const Target &b) {
                return a.confidence != b.confidence ? a.confidence < b.confidence :
                    a.address < b.address;
            });
        targets.erase(victim);
        ++removed;
    }
    return removed;
}

template<class Target, class Record>
bool packSharedTargets(const std::vector<Target> &targets, Record &record,
                       unsigned payload, unsigned mask, unsigned confidence)
{
    if (!sharedTargetsFit(targets, payload, mask, confidence))
        return false;
    const auto layout = confidence ? sharedTargetLayout(targets, mask, confidence) :
        compactSharedLayout(targets, payload, mask);
    for (const auto &target : targets) {
        if (!target.address || (target.mask >> mask) ||
            (uint64_t(target.confidence) >> confidence))
            return false;
    }
    record.targetCount(targets.size());
    record.putBits(12, 6, layout.baseWidth);
    if (targets.empty())
        return true;
    unsigned bit = 18;
    if (confidence && targets.size() > 1) {
        record.putBits(bit, 6, layout.offsetWidth); bit += 6;
        record.putBits(bit, 2, layout.anchor); bit += 2;
    }
    const uint64_t base = targets[layout.anchor].address;
    record.putBits(bit, layout.baseWidth, base); bit += layout.baseWidth;
    for (unsigned slot = 0; slot < targets.size(); ++slot) {
        const unsigned i = confidence ? slot :
            (slot == 0 ? layout.anchor : (slot <= layout.anchor ? slot-1 : slot));
        if (i != layout.anchor) {
            record.putBits(bit, layout.offsetWidth, targets[i].address - base);
            bit += layout.offsetWidth;
        }
        record.putBits(bit, mask, targets[i].mask); bit += mask;
        record.putBits(bit, confidence, targets[i].confidence); bit += confidence;
    }
    return true;
}

template<class Target, class Record>
bool unpackSharedTargets(std::vector<Target> &targets, const Record &record,
                         unsigned payload, unsigned mask, unsigned confidence)
{
    const unsigned count = record.targetCount();
    const unsigned base_width = record.getBits(12, 6);
    if (count > 4 || (!count && base_width) || (count && !base_width))
        return false;
    unsigned bit = 18, offset_width = 0, anchor = 0;
    if (!confidence && count > 1)
        offset_width = derivedSharedOffsetWidth(payload, count, base_width, mask);
    if (confidence && count > 1) {
        offset_width = record.getBits(bit, 6); bit += 6;
        anchor = record.getBits(bit, 2); bit += 2;
        if (!offset_width || anchor >= count)
            return false;
    }
    const uint64_t bits = (count ? base_width : 0) +
        (count ? count - 1 : 0) * uint64_t(offset_width) +
        uint64_t(count) * (mask + confidence) + (confidence && count > 1 ? 8 : 0);
    if (bits > std::min(payload, 60U))
        return false;
    std::vector<Target> decoded(count);
    const uint64_t base = signExtendTargetCode(
        record.getBits(bit, base_width), base_width);
    bit += base_width;
    for (unsigned i = 0; i < count; ++i) {
        decoded[i].address = base;
        if (i != anchor) {
            decoded[i].address += signExtendTargetCode(
                record.getBits(bit, offset_width), offset_width);
            bit += offset_width;
        }
        if (!decoded[i].address)
            return false;
        decoded[i].mask = record.getBits(bit, mask); bit += mask;
        decoded[i].confidence = record.getBits(bit, confidence); bit += confidence;
    }
    targets = std::move(decoded);
    return true;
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
