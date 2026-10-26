#include <gtest/gtest.h>
#include "mem/cache/prefetch/pdip_raw34_layout.hh"

using namespace gem5::prefetch;

TEST(PdipRaw34Layout, ExactBudget)
{
    EXPECT_EQ(sizeof(PdipRaw34Record), 11);
    EXPECT_EQ(4096 * sizeof(PdipRaw34Record), 44 * 1024);
    EXPECT_EQ(PdipRaw34RecordBits, 88);
}

TEST(PdipRaw34Layout, RoundTripAndVirtualZero)
{
    for (unsigned count = 0; count <= 2; ++count) {
        for (unsigned tag = 0; tag < 1024; ++tag) {
            PdipRaw34Row row, decoded;
            row.valid = true;
            row.nru = tag & 1;
            row.tag = tag;
            row.count = count;
            row.targets[0] = {0, uint8_t(tag & 15)};
            row.targets[1] = {(uint64_t(1) << 34) - 64,
                              uint8_t((tag + 7) & 15)};
            PdipRaw34Record record;
            ASSERT_TRUE(PdipRaw34Record::pack(row, record));
            ASSERT_TRUE(record.unpack(decoded));
            EXPECT_EQ(decoded.valid, row.valid);
            EXPECT_EQ(decoded.nru, row.nru);
            EXPECT_EQ(decoded.tag, row.tag);
            EXPECT_EQ(decoded.count, row.count);
            for (unsigned i = 0; i < count; ++i) {
                EXPECT_EQ(decoded.targets[i].address, row.targets[i].address);
                EXPECT_EQ(decoded.targets[i].mask, row.targets[i].mask);
            }
        }
    }
}

TEST(PdipRaw34Layout, RejectInsteadOfTruncating)
{
    PdipRaw34Row row;
    row.valid = true;
    row.count = 1;
    PdipRaw34Record record;
    for (uint64_t address : {uint64_t(1) << 34, uint64_t(1),
                             uint64_t(0xffffffff81a00000ULL),
                             uint64_t(0x00007f16314a58c0ULL)}) {
        row.targets[0].address = address;
        EXPECT_FALSE(PdipRaw34Record::pack(row, record));
    }
    row.targets[0] = {0, 16};
    EXPECT_FALSE(PdipRaw34Record::pack(row, record));
    row.targets[0] = {};
    row.count = 3;
    EXPECT_FALSE(PdipRaw34Record::pack(row, record));
    row.count = 1;
    row.tag = 1024;
    EXPECT_FALSE(PdipRaw34Record::pack(row, record));
}

TEST(PdipRaw34Layout, CorruptCountAndAlignment)
{
    PdipRaw34Record record;
    PdipRaw34Row row;
    record.put(0, 1, 1);
    record.put(12, 2, 3);
    EXPECT_FALSE(record.unpack(row));
    record.put(12, 2, 1);
    record.put(14, 1, 1);
    EXPECT_FALSE(record.unpack(row));
}

TEST(PdipRaw34Layout, ImplicitIndexAndTenBitTag)
{
    for (unsigned set = 0; set < 512; ++set) {
        const uint64_t source = (uint64_t(197) << 15) | (set << 6);
        EXPECT_EQ(pdipRaw34Set(source), set);
        EXPECT_EQ(pdipRaw34Tag(source), 197);
        EXPECT_EQ(pdipRaw34Set(source | (uint64_t(1) << 40)), set);
        EXPECT_EQ(pdipRaw34Tag(source | (uint64_t(1) << 40)), 197);
    }
}
