/* Copyright (c) 2026 */

#include <gtest/gtest.h>

#include "mem/cache/prefetch/pdip_overflow_extra_table.hh"
#include "mem/cache/prefetch/pdip_target_encoding.hh"

namespace gem5::prefetch
{

TEST(PdipOverflowExtraTableTest, CapacityAndLru)
{
    PdipOverflowExtraTable table(2);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    const PdipMetadataKey c{0x3000, 1, 2, false};

    EXPECT_EQ(table.insert(a, 0xfffffffffffffff0ULL),
              PdipOverflowExtraTable::InsertResult::Inserted);
    EXPECT_EQ(table.insert(b, 0x120),
              PdipOverflowExtraTable::InsertResult::Inserted);
    EXPECT_EQ(table.lookup(a).size(), 1U);
    EXPECT_EQ(table.insert(c, 0x240),
              PdipOverflowExtraTable::InsertResult::Evicted);
    EXPECT_TRUE(table.lookup(b).empty());
    EXPECT_EQ(table.size(), 2U);
}

TEST(PdipOverflowExtraTableTest, IsolatesAddressSpacesAndContexts)
{
    PdipOverflowExtraTable table(64);
    const PdipMetadataKey first{0x1000, 1, 2, false};
    const PdipMetadataKey other_space{0x1000, 3, 2, false};
    const PdipMetadataKey other_context{0x1000, 1, 4, false};
    table.insert(first, uint64_t(-17));

    EXPECT_TRUE(table.lookup(other_space).empty());
    EXPECT_TRUE(table.lookup(other_context).empty());
    const auto targets = table.lookup(first);
    ASSERT_EQ(targets.size(), 1U);
    EXPECT_EQ(displacedTargetAddress(first.source, targets[0].deltaLines),
              first.source - 17 * 64);
}

TEST(PdipOverflowExtraTableTest, DeduplicatesAndDisabledCapacity)
{
    PdipOverflowExtraTable disabled;
    const PdipMetadataKey key{0x1000, 0, 0, false};
    EXPECT_EQ(disabled.insert(key, 8),
              PdipOverflowExtraTable::InsertResult::Disabled);

    PdipOverflowExtraTable table(64);
    EXPECT_EQ(table.insert(key, 8),
              PdipOverflowExtraTable::InsertResult::Inserted);
    EXPECT_EQ(table.insert(key, 8),
              PdipOverflowExtraTable::InsertResult::Updated);
    EXPECT_EQ(table.size(), 1U);
}

TEST(PdipOverflowExtraTableTest, LookupReturnsMostRecentTargetsFirst)
{
    PdipOverflowExtraTable table(4);
    const PdipMetadataKey key{0x1000, 1, 2, false};
    table.insert(key, 8);
    table.insert(key, 16);

    const auto targets = table.lookup(key);
    ASSERT_EQ(targets.size(), 2U);
    EXPECT_EQ(targets[0].deltaLines, 16U);
    EXPECT_EQ(targets[1].deltaLines, 8U);
    const auto repeated = table.lookup(key);
    ASSERT_EQ(repeated.size(), 2U);
    EXPECT_EQ(repeated[0].deltaLines, 16U);
    EXPECT_EQ(repeated[1].deltaLines, 8U);
}

}
