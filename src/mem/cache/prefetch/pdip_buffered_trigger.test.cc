// SPDX-License-Identifier: BSD-3-Clause
#include "mem/cache/prefetch/pdip_buffered_trigger.hh"

#include <gtest/gtest.h>

namespace gem5
{
namespace prefetch
{
namespace
{

struct Trigger
{
    Tick readyTick;
    bool eligible = true;
};

auto
select(const std::deque<Trigger> &history, Tick miss_tick, Tick refill_tick)
{
    return selectRefillTrigger(history, miss_tick, refill_tick,
        [](const Trigger &entry) { return entry.eligible; });
}

TEST(PdipBufferedTrigger, EachRefillChoosesItsOwnLatestTimelyTrigger)
{
    const std::deque<Trigger> history{{10}, {50}, {80}, {95}};
    const auto fast = select(history, 100, 120);
    const auto slow = select(history, 100, 160);
    ASSERT_NE(fast.trigger, nullptr);
    ASSERT_NE(slow.trigger, nullptr);
    EXPECT_EQ(fast.trigger->readyTick, 80);
    EXPECT_EQ(slow.trigger->readyTick, 10);
    EXPECT_TRUE(fast.timely);
    EXPECT_TRUE(slow.timely);
}

TEST(PdipBufferedTrigger, ExactLeadBoundaryIsTimely)
{
    const std::deque<Trigger> history{{79}, {80}, {81}};
    const auto result = select(history, 100, 120);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->readyTick, 80);
    EXPECT_TRUE(result.timely);
}

TEST(PdipBufferedTrigger, NoTimelyCandidateUsesEarliestPreMissRecord)
{
    const std::deque<Trigger> history{{85}, {90}, {101}};
    const auto result = select(history, 100, 120);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->readyTick, 85);
    EXPECT_FALSE(result.timely);
}

TEST(PdipBufferedTrigger, IneligibleRecordsAreExcludedFromBothBranches)
{
    const std::deque<Trigger> history{{0, false}, {85}, {90, false}};
    const auto timely = select(history, 100, 110);
    const auto fallback = select(history, 100, 130);
    ASSERT_NE(timely.trigger, nullptr);
    ASSERT_NE(fallback.trigger, nullptr);
    EXPECT_EQ(timely.trigger->readyTick, 85);
    EXPECT_EQ(fallback.trigger->readyTick, 85);
    EXPECT_TRUE(timely.timely);
    EXPECT_FALSE(fallback.timely);
}

TEST(PdipBufferedTrigger, EmptyOrEntirelyPostMissHistoryHasNoSelection)
{
    EXPECT_EQ(select({}, 100, 120).trigger, nullptr);
    EXPECT_EQ(select({{101}, {120}}, 100, 120).trigger, nullptr);
    EXPECT_EQ(select({{10, false}}, 100, 120).trigger, nullptr);
}

TEST(PdipBufferedTrigger, MissingOrReversedRefillHasNoSelection)
{
    const std::deque<Trigger> history{{0}, {50}};
    EXPECT_EQ(select(history, 100, MaxTick).trigger, nullptr);
    EXPECT_EQ(select(history, 100, 99).trigger, nullptr);
    EXPECT_EQ(select(history, MaxTick, MaxTick).trigger, nullptr);
}

TEST(PdipBufferedTrigger, NegativeDeadlineDoesNotMakeTickZeroTimely)
{
    const std::deque<Trigger> history{{0}, {5}};
    const auto result = select(history, 10, 30);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->readyTick, 0);
    EXPECT_FALSE(result.timely);
}

TEST(PdipBufferedTrigger, ZeroLatencyAndEqualTicksPreferLatestInsertion)
{
    const std::deque<Trigger> history{{80}, {100}, {100}};
    const auto result = select(history, 100, 100);
    EXPECT_EQ(result.trigger, &history.back());
    EXPECT_TRUE(result.timely);
}

TEST(PdipBufferedTrigger, LargeTickValuesDoNotOverflow)
{
    const std::deque<Trigger> history{{MaxTick - 100}, {MaxTick - 15}};
    const auto result = select(history, MaxTick - 20, MaxTick - 1);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->readyTick, MaxTick - 100);
    EXPECT_TRUE(result.timely);
}

} // anonymous namespace
} // namespace prefetch
} // namespace gem5
