/* Copyright (c) 2026 */

#include <gtest/gtest.h>

#include "mem/cache/prefetch/pdip_overflow_extra_table.hh"
#include "mem/cache/prefetch/pdip_target_encoding.hh"
#include "mem/cache/prefetch/pdip_request_lifecycle.hh"

namespace gem5::prefetch
{

static PdipOverflowExtraTable::Token
token(const PdipOverflowExtraTable &table, const PdipMetadataKey &key,
       uint64_t delta)
{
    for (const auto &target : table.lookup(key))
        if (target.deltaLines == delta)
            return {key, delta, target.generation};
    return {};
}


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
    EXPECT_TRUE(table.touch(token(table, a, 0xfffffffffffffff0ULL)));
    for (unsigned i = 0; i < 2; ++i)
        EXPECT_EQ(table.insert(c, 0x240), PdipOverflowExtraTable::InsertResult::Deferred);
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
    EXPECT_EQ(table.usefulSum(), 8U); // Initial credit only; lookup adds none.
    table.touch(token(table, a, selected[0].deltaLines));
    table.touch(token(table, a, selected[1].deltaLines));
    for (unsigned i = 0; i < 2; ++i)
        EXPECT_EQ(table.insert(c, 1), PdipOverflowExtraTable::InsertResult::Deferred);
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
    for (unsigned i = 0; i < 2; ++i)
        EXPECT_EQ(table.insert(c, 8), PdipOverflowExtraTable::InsertResult::Deferred);
    table.insert(c, 8);
    EXPECT_TRUE(table.lookup(a).empty());
    EXPECT_EQ(table.lookup(b).size(), 1U);
}

TEST(PdipOverflowExtraTableTest, RewardSaturatesAndProtectedVictimOnlyAges)
{
    PdipOverflowExtraTable table(1);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    table.insert(a, uint64_t(-17));
    const auto origin = token(table, a, uint64_t(-17));
    for (unsigned i = 0; i < 5; ++i) {
        EXPECT_EQ(table.reward(origin), i < 1 ?
            PdipOverflowExtraTable::RewardResult::Incremented :
            PdipOverflowExtraTable::RewardResult::Saturated);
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
    EXPECT_EQ(table.usefulSum(), 2U); // New victim replacement starts at two.
}

TEST(PdipOverflowExtraTableTest, AllProtectedMakesExactlyOnePass)
{
    PdipOverflowExtraTable table(2);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    const PdipMetadataKey c{0x3000, 1, 2, false};
    table.insert(a, 8); table.insert(b, 8);
    table.reward(token(table, a, 8)); table.reward(token(table, b, 8));
    for (unsigned i = 0; i < 3; ++i) {
        EXPECT_EQ(table.insert(c, 8), PdipOverflowExtraTable::InsertResult::Deferred);
        EXPECT_EQ(table.lastAged(), 2U);
        EXPECT_EQ(table.usefulSum(), 2 * (2 - i));
    }
    EXPECT_EQ(table.usefulSum(), 0U);
    EXPECT_EQ(table.lookup(a).size(), 1U);
    EXPECT_EQ(table.lookup(b).size(), 1U);
    EXPECT_EQ(table.insert(c, 8), PdipOverflowExtraTable::InsertResult::Evicted);
}

TEST(PdipOverflowExtraTableTest, OnlyOriginalPairGenerationReceivesReward)
{
    using Result = PdipOverflowExtraTable::RewardResult;
    PdipOverflowExtraTable table(8);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x1800, 1, 2, false};
    auto other = a; other.addressSpace = 3;
    auto secure = a; secure.secure = true;
    table.insert(a, 64); table.insert(b, 32); // Same target 0x2000.
    table.insert(other, 64); table.insert(secure, 64);
    const auto original = token(table, a, 64);
    EXPECT_EQ(table.reward(original), Result::Incremented);
    EXPECT_EQ(table.usefulSum(), 9U); // Initial eight plus one original-pair reward.
    auto wrong = original; wrong.key.context = 9;
    EXPECT_EQ(table.reward(wrong), Result::Stale);
    wrong = original; wrong.deltaLines = 63;
    EXPECT_EQ(table.reward(wrong), Result::Stale);
    EXPECT_EQ(table.reward({}), Result::Stale);
}

TEST(PdipOverflowExtraTableTest, ReinsertedIdenticalPairRejectsOldRequest)
{
    using Result = PdipOverflowExtraTable::RewardResult;
    PdipOverflowExtraTable table(1);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x1800, 1, 2, false};
    table.insert(a, 64);
    const auto old = token(table, a, 64);
    for (unsigned i = 0; i < 3; ++i)
        table.insert(b, 32);
    for (unsigned i = 0; i < 3; ++i)
        table.insert(a, 64);
    EXPECT_FALSE(table.touch(old));
    EXPECT_EQ(table.reward(old), Result::Stale);
    EXPECT_EQ(table.usefulSum(), 2U);
    const auto current = token(table, a, 64);
    EXPECT_NE(current.generation, old.generation);
    EXPECT_EQ(table.reward(current), Result::Incremented);
}

TEST(PdipOverflowExtraTableTest, OnlyTimelyExtraRequestCanProduceReward)
{
    struct Info { PdipOverflowExtraTable::Token extraToken; };
    using Lifecycle = PdipRequestLifecycle<Info>;
    using Outcome = Lifecycle::Outcome;
    PdipOverflowExtraTable table(2);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    table.insert(a, 64);
    const auto origin = token(table, a, 64);
    Lifecycle lifecycle;
    lifecycle.queue(1, 0x2000, {origin});
    EXPECT_TRUE(lifecycle.demand(0x2000, false).empty()); // Still queued.
    lifecycle.drop(1);
    EXPECT_TRUE(lifecycle.demand(0x2000, false).empty()); // Dropped.
    lifecycle.queue(2, 0x2000, {origin}); lifecycle.accept(2);
    EXPECT_TRUE(lifecycle.demand(0x2000, true).empty()); // Too late.
    const auto late = lifecycle.fill(2, true, true);
    ASSERT_EQ(late.size(), 1U); EXPECT_EQ(late[0].outcome, Outcome::Late);
    EXPECT_TRUE(lifecycle.demand(0x2000, false).empty());
    lifecycle.remove(0x2000, true);
    lifecycle.queue(3, 0x2000, {}); lifecycle.accept(3);
    lifecycle.fill(3, false, true); // Base PDIP has no extra token.
    const auto base = lifecycle.demand(0x2000, false);
    ASSERT_EQ(base.size(), 1U); EXPECT_FALSE(base[0].info.extraToken);
    lifecycle.remove(0x2000, true);
    lifecycle.queue(4, 0x2000, {origin}); lifecycle.accept(4);
    lifecycle.fill(4, false, true);
    lifecycle.reset(); // Warmup requests retain attribution during ROI.
    const auto timely = lifecycle.demand(0x2000, false);
    ASSERT_EQ(timely.size(), 1U); EXPECT_EQ(timely[0].outcome, Outcome::Timely);
    EXPECT_FALSE(timely[0].measured);
    EXPECT_EQ(table.reward(timely[0].info.extraToken),
              PdipOverflowExtraTable::RewardResult::Incremented);
    EXPECT_TRUE(lifecycle.demand(0x2000, false).empty()); // Only first use.
    lifecycle.remove(0x2000, true);
    lifecycle.queue(5, 0x2000, {origin}); lifecycle.accept(5);
    lifecycle.fill(5, false, true); lifecycle.remove(0x2000, true);
    EXPECT_TRUE(lifecycle.demand(0x2000, false).empty()); // Evicted unused.
    EXPECT_EQ(table.usefulSum(), 3U);
}

TEST(PdipOverflowExtraTableTest, ScanAgesProtectedLruAndUsesNextZeroVictim)
{
    PdipOverflowExtraTable table(3);
    const PdipMetadataKey a{0x1000, 1, 2, false};
    const PdipMetadataKey b{0x2000, 1, 2, false};
    const PdipMetadataKey c{0x3000, 1, 2, false};
    const PdipMetadataKey d{0x4000, 1, 2, false};
    table.insert(a, 8); table.insert(b, 8); table.insert(c, 8);
    table.reward(token(table, a, 8));
    table.touch(token(table, b, 8)); table.touch(token(table, c, 8)); // Protected a is now LRU.
    for (unsigned i = 0; i < 2; ++i)
        EXPECT_EQ(table.insert(d, 8), PdipOverflowExtraTable::InsertResult::Deferred);
    EXPECT_EQ(table.insert(d, 8), PdipOverflowExtraTable::InsertResult::Evicted);
    EXPECT_EQ(table.lastAged(), 1U);
    EXPECT_EQ(table.lookup(a).size(), 1U);
    EXPECT_TRUE(table.lookup(b).empty());
    EXPECT_EQ(table.usefulSum(), 2U);
}

TEST(PdipOverflowExtraTableTest, RetrainingAndUsefulRewardDoNotTouchLru)
{
    PdipOverflowExtraTable table(4);
    const PdipMetadataKey key{0x1000, 1, 2, false};
    table.insert(key, 8); table.insert(key, 16);
    const auto original = token(table, key, 8);
    EXPECT_EQ(table.insert(key, 8), PdipOverflowExtraTable::InsertResult::Updated);
    EXPECT_EQ(table.lookup(key)[0].deltaLines, 16U);
    EXPECT_EQ(table.reward(original), PdipOverflowExtraTable::RewardResult::Incremented);
    EXPECT_EQ(table.lookup(key)[0].deltaLines, 16U);
    EXPECT_TRUE(table.touch(original)); // Caller invokes only on accepted prefetch.
    EXPECT_EQ(table.lookup(key)[0].deltaLines, 8U);
}

}
