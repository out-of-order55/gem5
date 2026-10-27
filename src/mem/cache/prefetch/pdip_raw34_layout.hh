/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_PDIP_RAW34_LAYOUT_HH__
#define __MEM_CACHE_PREFETCH_PDIP_RAW34_LAYOUT_HH__

#include <array>
#include <cstdint>

#include "mem/cache/prefetch/pdip_target_encoding.hh"

namespace gem5::prefetch
{

// Fixed-width signed line-displacement budget: 10 tag + 1 NRU + 2 * (34-bit code + 4 mask)
// = 87 bits. Keep an explicit row-valid bit: 88 bits = 11 bytes,
// 4096 rows = 44 KiB. No confidence, full-source or age field is stored.
// Codes subtract source from target 64B line numbers. Zero is unused because
// training never stores a source as its own target; zero code slots therefore
// encode absent targets without spending bits or discarding any code bits.
constexpr unsigned PdipRaw34Sets = 512;
constexpr unsigned PdipRaw34Ways = 8;
constexpr unsigned PdipRaw34RecordBits = 88;
constexpr unsigned PdipRaw34RecordBytes = 11;
constexpr unsigned PdipRaw34TableBytes = 44 * 1024;

struct PdipRaw34Target
{
    uint64_t address = 0;
    uint8_t mask = 0;
};

struct PdipRaw34Row
{
    bool valid = false;
    bool nru = false;
    uint16_t tag = 0;
    unsigned count = 0;
    std::array<PdipRaw34Target, 2> targets{};
};

struct PdipRaw34Record
{
    std::array<uint8_t, PdipRaw34RecordBytes> bytes{};
    uint64_t get(unsigned offset, unsigned width) const
    {
        uint64_t value = 0;
        for (unsigned i = 0; i < width; ++i)
            value |= uint64_t((bytes[(offset + i) / 8] >>
                              ((offset + i) % 8)) & 1) << i;
        return value;
    }
    void put(unsigned offset, unsigned width, uint64_t value)
    {
        for (unsigned i = 0; i < width; ++i) {
            const unsigned bit = offset + i;
            const uint8_t mask = uint8_t(1) << (bit % 8);
            bytes[bit / 8] = (bytes[bit / 8] & ~mask) |
                uint8_t(((value >> i) & 1) << (bit % 8));
        }
    }
    static bool pack(const PdipRaw34Row &row, PdipRaw34Record &record)
    {
        if (row.count > 2 || row.tag >= 1024 || (!row.valid && row.count))
            return false;
        for (unsigned i = 0; i < row.count; ++i) {
            if (!row.targets[i].address ||
                signedTargetWidth(row.targets[i].address) > 34 ||
                row.targets[i].mask > 15)
                return false;
        }
        record = {};
        record.put(0, 1, row.valid);
        record.put(1, 1, row.nru);
        record.put(2, 10, row.tag);
        for (unsigned i = 0; i < row.count; ++i) {
            record.put(12 + i * 38, 34, row.targets[i].address);
            record.put(46 + i * 38, 4, row.targets[i].mask);
        }
        return true;
    }
    bool unpack(PdipRaw34Row &row) const
    {
        row = {};
        row.valid = get(0, 1);
        row.nru = get(1, 1);
        row.tag = get(2, 10);
        bool absent = false;
        for (unsigned i = 0; i < 2; ++i) {
            row.targets[i].address = signExtendTargetCode(get(12 + i * 38, 34), 34);
            row.targets[i].mask = get(46 + i * 38, 4);
            if (!row.targets[i].address) {
                if (row.targets[i].mask)
                    return false;
                absent = true;
                continue;
            }
            if (absent || !row.valid)
                return false;
            ++row.count;
        }
        return true;
    }
};

inline unsigned pdipRaw34Set(uint64_t source) { return (source >> 6) & 511; }
inline unsigned pdipRaw34Tag(uint64_t source) { return (source >> 15) & 1023; }

static_assert(PdipRaw34Sets * PdipRaw34Ways * PdipRaw34RecordBytes ==
              PdipRaw34TableBytes);
static_assert(sizeof(PdipRaw34Record) == PdipRaw34RecordBytes);

} // namespace gem5::prefetch
#endif
