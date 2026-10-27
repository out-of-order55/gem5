#include <gtest/gtest.h>
#include "mem/cache/prefetch/pdip_raw34_layout.hh"

using namespace gem5::prefetch;

TEST(PdipRaw34Layout, ExactBudget)
{
    EXPECT_EQ(sizeof(PdipRaw34Record), 11);
    EXPECT_EQ(4096 * sizeof(PdipRaw34Record), 44 * 1024);
    EXPECT_EQ(PdipRaw34RecordBits, 88);
}

TEST(PdipRaw34Layout, RoundTripSignedCodes)
{
    for (unsigned count = 0; count <= 2; ++count) {
        for (unsigned tag = 0; tag < 1024; ++tag) {
            PdipRaw34Row row, decoded;
            row.valid = true;
            row.nru = tag & 1;
            row.tag = tag;
            row.count = count;
            row.targets[0] = {uint64_t(tag + 1), uint8_t(tag & 15)};
            row.targets[1] = {uint64_t(0) - (uint64_t(1) << 33),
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
    for (uint64_t address : {uint64_t(1) << 33, uint64_t(0),
                             uint64_t(0) - (uint64_t(1) << 33) - 1,
                             uint64_t(0x00007f16314a58c0ULL)}) {
        row.targets[0].address = address;
        EXPECT_FALSE(PdipRaw34Record::pack(row, record));
    }
    row.targets[0] = {1, 16};
    EXPECT_FALSE(PdipRaw34Record::pack(row, record));
    row.targets[0] = {1, 0};
    row.count = 3;
    EXPECT_FALSE(PdipRaw34Record::pack(row, record));
    row.count = 1;
    row.tag = 1024;
    EXPECT_FALSE(PdipRaw34Record::pack(row, record));
}

TEST(PdipRaw34Layout, CorruptAbsentSlots)
{
    PdipRaw34Record record;
    PdipRaw34Row row;
    record.put(0, 1, 1);
    record.put(50, 34, 3); // Second populated slot without first.
    EXPECT_FALSE(record.unpack(row));
    record.put(50, 34, 0);
    record.put(46, 4, 1); // Mask without its code.
    EXPECT_FALSE(record.unpack(row));
    record.put(46, 4, 0);
    record.put(12, 34, 1);
    record.put(0, 1, 0); // Invalid row cannot contain a target.
    EXPECT_FALSE(record.unpack(row));
}

TEST(PdipRaw34Layout, HighVaAndWidthBoundary)
{
    for (uint64_t source : {0x00007f16314a58c0ULL, 0xffffffff81a00000ULL}) {
        for (uint64_t target : {source + 64, source - 64, source + 256}) {
            const uint64_t code = targetLineDisplacement(source, target);
            PdipRaw34Row row, decoded;
            row.valid = true;
            row.count = 1;
            row.targets[0] = {code, 15};
            PdipRaw34Record record;
            ASSERT_TRUE(PdipRaw34Record::pack(row, record));
            ASSERT_TRUE(record.unpack(decoded));
            EXPECT_EQ(displacedTargetAddress(source, decoded.targets[0].address), target);
        }
    }
    PdipRaw34Row row;
    row.valid = true;
    row.count = 1;
    PdipRaw34Record record;
    for (unsigned bit = 0; bit <= 34; ++bit) {
        const uint64_t value = uint64_t(1) << bit;
        row.targets[0] = {value, 0};
        EXPECT_EQ(PdipRaw34Record::pack(row, record), bit < 33);
        row.targets[0] = {uint64_t(0) - value, 0};
        EXPECT_EQ(PdipRaw34Record::pack(row, record), bit <= 33);
    }
    // Adjacent lines crossing a 1TiB boundary have displacement +1/-1.
    const uint64_t source = (uint64_t(1) << 40) - 64;
    const uint64_t target = uint64_t(1) << 40;
    for (uint64_t code : {targetLineDisplacement(source, target),
                         targetLineDisplacement(target, source)}) {
        row.targets[0] = {code, 0};
        EXPECT_TRUE(PdipRaw34Record::pack(row, record));
    }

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
