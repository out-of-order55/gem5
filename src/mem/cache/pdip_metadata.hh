/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PDIP_METADATA_HH__
#define __MEM_CACHE_PDIP_METADATA_HH__

#include <array>
#include <cstdint>
#include <cstring>
#include <functional>
#include <optional>
#include <tuple>

#include "mem/request.hh"

namespace gem5
{

// The resident PDIP row is the same logical row used by the baseline table:
// valid/tag/NRU (12 bits), a six-bit common signed-displacement width, and the 60-bit
// target payload (two-bit confidence is included per target).  Set index is
// implicit in the SRAM array, so it is not part of this number.
constexpr unsigned PdipBaselineRecordBits = 78;

// The packed data record is 80 bits (10 bytes): the 77 baseline bits other
// than valid, plus a three-bit target count (0..4). Zero count means invalid;
// short tag and NRU are stored in the record, with no full-key directory.
// Generation is assigned anew when a row is restored into the L1 table.
// This layout is not compatible with the old, truncated two-bit count format.
constexpr unsigned PdipMetadataRecordBytes = 10;

// Reserved blocks are ordered by physical way, then physical set. Each
// Super-Line holds six whole records; its last four bytes remain unused.
inline unsigned
pdipE2dvLineCount(unsigned sets, unsigned ways, bool shared_tail = false)
{
    return shared_tail ? sets * (ways / 6) + (sets * (ways % 6) + 5) / 6 :
        sets * ((ways + 5) / 6);
}

inline unsigned
pdipE2dvPhysicalSet(unsigned set, unsigned sets, unsigned physical_sets,
                    bool bit_reverse)
{
    if (!bit_reverse)
        return set * (physical_sets / sets);
    // Fixed physical-index width, independent of the active logical geometry.
    unsigned reversed = 0;
    for (unsigned width = physical_sets; width > 1; width >>= 1) {
        reversed = (reversed << 1) | (set & 1);
        set >>= 1;
    }
    return reversed;
}

inline bool
pdipE2dvKeepFullLine(unsigned physical_set, unsigned physical_way,
                    unsigned physical_sets, unsigned old_sets,
                    unsigned old_ways, unsigned new_sets, unsigned new_ways)
{
    // Keep common full physical lines in either resize direction. On set
    // expansion some records remain in an old bucket instead of the newly
    // split bucket; accept that warm state until normal training/replacement
    // repairs it. There is no record migration or additional source metadata.
    return physical_set % (physical_sets / old_sets) == 0 &&
        physical_set % (physical_sets / new_sets) == 0 &&
        physical_way < old_ways / 6 && physical_way < new_ways / 6;
}

inline unsigned
pdipE2dvRecordOffset(unsigned slot, unsigned sets, unsigned ways,
                     bool shared_tail = false, unsigned physical_sets = 0,
                     bool bit_reverse = false)
{
    const unsigned set = slot / ways;
    const unsigned way = slot % ways;
    if (shared_tail && way >= (ways / 6) * 6) {
        const unsigned tail_slot = set * (ways % 6) + way % 6;
        return (sets * (ways / 6) + tail_slot / 6) * 64 +
            (tail_slot % 6) * PdipMetadataRecordBytes;
    }
    const unsigned position = bit_reverse ?
        pdipE2dvPhysicalSet(set, sets, physical_sets, true) /
            (physical_sets / sets) : set;
    return ((way / 6) * sets + position) * 64 +
        (way % 6) * PdipMetadataRecordBytes;
}
// Raw targets are bounded 34-bit VAs, with two mask4 targets and no
// confidence. Explicit valid/tag10/NRU plus payload = 88 bits = 11 bytes.
// Occupancy uses guaranteed-zero address alignment bits, not extra storage.
constexpr unsigned PdipRawRecordBits = 88;
constexpr unsigned PdipRawRecordBytes = 11;

struct PdipMetadataKey
{
    uint64_t source = 0;
    uint64_t addressSpace = 0;
    uint16_t context = 0;
    bool secure = false;

    bool operator==(const PdipMetadataKey &b) const
    {
        return source == b.source && addressSpace == b.addressSpace &&
            context == b.context && secure == b.secure;
    }
    bool operator<(const PdipMetadataKey &b) const
    {
        return std::tie(source, addressSpace, context, secure) <
            std::tie(b.source, b.addressSpace, b.context, b.secure);
    }
    uint64_t hash() const
    {
        uint64_t x = (source >> 6) ^ addressSpace ^
            (uint64_t(context) << 32) ^ (uint64_t(secure) << 63);
        x ^= x >> 30; x *= 0xbf58476d1ce4e5b9ULL;
        x ^= x >> 27; x *= 0x94d049bb133111ebULL;
        return x ^ (x >> 31);
    }
};

// Explicit bit layout; no host padding or endianness enters cache data:
// bit 0 target-count[2], bit 1 NRU, bits 2..11 tag, bits 12..17 code width,
// bits 18..77 target payload, bits 78..79 target-count[1:0].
// Shared-base mode reuses bits 12..17 for anchor width; for count > 1 the
// legacy confidence payload begins with offset-width6 and anchor-index2.
// Confidence-free shared rows start directly with the anchor delta, then its
// mask and remaining offset/mask pairs. Offset width follows from count, anchor
// width and payload budget. Record size is unchanged.
struct PdipMetadataRecord
{
    // Observation-only read-response coordinate; never serialized in backing.
    unsigned pgoWay = UINT32_MAX;
    // Transport envelope only; encoded backing still occupies exactly 10B.
    std::array<uint8_t, PdipRawRecordBytes> bytes{};
    uint64_t getBits(unsigned offset, unsigned size) const
    {
        uint64_t v = 0;
        for (unsigned i = 0; i < size; ++i)
            v |= uint64_t((bytes[(offset + i) / 8] >>
                ((offset + i) % 8)) & 1) << i;
        return v;
    }
    void putBits(unsigned offset, unsigned size, uint64_t v)
    {
        for (unsigned i = 0; i < size; ++i) {
            const unsigned byte = (offset + i) / 8;
            const unsigned bit = (offset + i) % 8;
            bytes[byte] = (bytes[byte] & ~(uint8_t(1) << bit)) |
                (uint8_t(((v >> i) & 1) << bit));
        }
    }
    unsigned targetCount() const
    {
        return (getBits(0, 1) << 2) | getBits(78, 2);
    }
    void targetCount(unsigned count)
    {
        putBits(0, 1, count >> 2);
        putBits(78, 2, count);
    }
    bool targetLayoutValid(unsigned mask_bits, unsigned confidence_bits,
                           unsigned payload_bits) const
    {
        return targetCount() <= 4 &&
            uint64_t(targetCount()) *
                (getBits(12, 6) + uint64_t(mask_bits) + confidence_bits) <=
                    (payload_bits < 60 ? payload_bits : 60);
    }
};

// A backing row identifies a source by its current backing set and short tag.
// Context/security are intentionally not part of this single-context model.
inline bool pdipCanonical48(uint64_t source)
{
    // FTQ predictions may temporarily contain non-canonical wrong-path PCs.
    // A 37-bit local tag cannot represent them without aliasing valid VAs.
    const auto high = source >> 47;
    return high == 0 || high == 0x1ffff;
}

inline unsigned pdipEncodedSet(uint64_t source, unsigned sets)
{
    return (source >> 6) % sets;
}

inline unsigned pdipEncodedTag(uint64_t source, unsigned sets)
{
    return ((source >> 6) / sets) & 0x3ff;
}

// Keep the serialized 10-bit tag stable when the active backing geometry
// changes. The existing base/delta target payload remains untouched.
inline unsigned pdipStableTag(uint64_t source)
{
    uint64_t x = source >> 6;
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27;
    x *= 0x94d049bb133111ebULL;
    x ^= x >> 31;
    return x & 0x3ff;
}

inline uint64_t pdipLocalFullTag(uint64_t source, unsigned sets)
{
    return ((source & ((uint64_t(1) << 48) - 1)) >> 6) / sets;
}

inline uint64_t pdipLocalSource(uint64_t tag, unsigned set, unsigned sets)
{
    uint64_t source = (tag * sets + set) << 6;
    if (source & (uint64_t(1) << 47)) source |= 0xffff000000000000ULL;
    return source;
}

// Snapshotted before translation, and retained through MSHR coalescing.
struct PdipSourceAddress : public Extension<Request, PdipSourceAddress>
{
    PdipMetadataKey key;
    bool directLookup = false;
    std::unique_ptr<ExtensionBase> clone() const override
    {
        return std::make_unique<PdipSourceAddress>(*this);
    }
};

using PdipMetadataResult = std::optional<PdipMetadataRecord>;
using PdipMetadataCallback = std::function<void(PdipMetadataResult)>;

} // namespace gem5
#endif
