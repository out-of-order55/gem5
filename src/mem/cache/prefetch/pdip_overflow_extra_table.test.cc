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
    EXPECT_TRUE(table.touch(a, 0xfffffffffffffff0ULL));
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

TEST(PdipOverflowExtraTableTest, LookupIsReadOnlyAndOnlySelectedTargetsTouch)
{
    PdipOverflowExtraTable table(4);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    const PdipMetadataKey c{0x3000, 1, 2, false};
    table.insert(a, 3); table.insert(a, 2); table.insert(a, 1);
    table.insert(b, 1);
    const auto selected = table.lookup(a);
    ASSERT_EQ(selected.size(), 3U);
    EXPECT_EQ(table.usefulSum(), 0U); // Lookup is not demand use.
    table.touch(a, selected[0].deltaLines);
    table.touch(a, selected[1].deltaLines);
    EXPECT_EQ(table.insert(c, 1), PdipOverflowExtraTable::InsertResult::Evicted);
    EXPECT_EQ(table.lookup(b).size(), 1U);
    const auto remaining = table.lookup(a);
    ASSERT_EQ(remaining.size(), 2U);
    for (const auto &target : remaining)
        EXPECT_NE(target.deltaLines, 3U);
}

TEST(PdipOverflowExtraTableTest, ReadOnlyLookupCannotSaveItsTarget)
{
    PdipOverflowExtraTable table(2);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    const PdipMetadataKey c{0x3000, 1, 2, false};
    table.insert(a, 8); table.insert(b, 8);
    table.lookup(a);
    table.insert(c, 8);
    EXPECT_TRUE(table.lookup(a).empty());
    EXPECT_EQ(table.lookup(b).size(), 1U);
}

TEST(PdipOverflowExtraTableTest, FetchSaturatesAndProtectedVictimOnlyAges)
{
    PdipOverflowExtraTable table(1);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    table.insert(a, uint64_t(-17));
    auto fetch = a;
    fetch.source -= 17 * 64;
    for (unsigned i = 0; i < 5; ++i) {
        const auto result = table.fetched(fetch);
        EXPECT_EQ(result.matched, 1U);
        EXPECT_EQ(result.incremented, i < 3 ? 1U : 0U);
    }
    EXPECT_EQ(table.usefulSum(), 3U);
    EXPECT_EQ(table.insert(a, uint64_t(-17)),
              PdipOverflowExtraTable::InsertResult::Updated);
    EXPECT_EQ(table.usefulSum(), 3U); // Retraining neither resets nor rewards.
    for (unsigned remaining = 3; remaining; --remaining) {
        EXPECT_EQ(table.insert(b, 8), PdipOverflowExtraTable::InsertResult::Deferred);
        EXPECT_EQ(table.lastAged(), 1U);
        EXPECT_EQ(table.usefulSum(), remaining - 1);
        EXPECT_EQ(table.lookup(a).size(), 1U);
    }
    EXPECT_EQ(table.insert(b, 8), PdipOverflowExtraTable::InsertResult::Evicted);
    EXPECT_EQ(table.lastAged(), 0U);
    EXPECT_TRUE(table.lookup(a).empty());
    EXPECT_EQ(table.usefulSum(), 0U);
}

TEST(PdipOverflowExtraTableTest, AllProtectedMakesExactlyOnePass)
{
    PdipOverflowExtraTable table(2);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    const PdipMetadataKey c{0x3000, 1, 2, false};
    table.insert(a, 8); table.insert(b, 8);
    auto fa = a; fa.source += 8 * 64;
    auto fb = b; fb.source += 8 * 64;
    table.fetched(fa); table.fetched(fb);
    EXPECT_EQ(table.insert(c, 8), PdipOverflowExtraTable::InsertResult::Deferred);
    EXPECT_EQ(table.lastAged(), 2U);
    EXPECT_EQ(table.usefulSum(), 0U);
    EXPECT_EQ(table.lookup(a).size(), 1U);
    EXPECT_EQ(table.lookup(b).size(), 1U);
    EXPECT_EQ(table.insert(c, 8), PdipOverflowExtraTable::InsertResult::Evicted);
}

TEST(PdipOverflowExtraTableTest, FetchMatchesTargetAndFullAddressSpace)
{
    PdipOverflowExtraTable table(8);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    auto other = a; other.addressSpace = 3;
    auto secure = a; secure.secure = true;
    table.insert(a, 64); // Both a and b target VA 0x2000.
    table.insert(b, 0);
    table.insert(other, 64);
    table.insert(secure, 64);
    auto fetch = a; fetch.source = 0x2000;
    const auto result = table.fetched(fetch);
    EXPECT_EQ(result.matched, 2U);
    EXPECT_EQ(result.incremented, 2U);
    EXPECT_EQ(table.usefulSum(), 2U);
    fetch.context = 9;
    EXPECT_EQ(table.fetched(fetch).matched, 0U);
}

TEST(PdipOverflowExtraTableTest, ScanAgesProtectedLruAndUsesNextZeroVictim)
{
    PdipOverflowExtraTable table(3);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    const PdipMetadataKey c{0x3000, 1, 2, false};
    const PdipMetadataKey d{0x4000, 1, 2, false};
    table.insert(a, 8); table.insert(b, 8); table.insert(c, 8);
    auto fetch = a; fetch.source += 8 * 64;
    table.fetched(fetch);
    table.touch(b, 8); table.touch(c, 8); // Protected a is now LRU.
    EXPECT_EQ(table.insert(d, 8), PdipOverflowExtraTable::InsertResult::Evicted);
    EXPECT_EQ(table.lastAged(), 1U);
    EXPECT_EQ(table.lookup(a).size(), 1U);
    EXPECT_TRUE(table.lookup(b).empty());
    EXPECT_EQ(table.usefulSum(), 0U);
}

}
