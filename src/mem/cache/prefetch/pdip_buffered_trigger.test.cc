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
    Tick lookupTick;
    bool eligible = true;
};

auto
select(const std::deque<Trigger> &history, Tick miss_tick, Tick refill_tick,
       Tick queue_margin = 0)
{
    return selectRefillTrigger(history, miss_tick, refill_tick, queue_margin,
        [](const Trigger &entry) { return entry.eligible; },
        [](const Trigger &entry) { return entry.lookupTick; });
}

TEST(PdipBufferedTrigger, EachRefillChoosesItsOwnLatestTimelyTrigger)
{
    const std::deque<Trigger> history{{10}, {50}, {80}, {95}};
    const auto fast = select(history, 100, 120);
    const auto slow = select(history, 100, 160);
    ASSERT_NE(fast.trigger, nullptr);
    ASSERT_NE(slow.trigger, nullptr);
    EXPECT_EQ(fast.trigger->lookupTick, 80);
    EXPECT_EQ(slow.trigger->lookupTick, 10);
    EXPECT_TRUE(fast.timely);
    EXPECT_TRUE(slow.timely);
}

TEST(PdipBufferedTrigger, ExactLeadBoundaryIsTimely)
{
    const std::deque<Trigger> history{{79}, {80}, {81}};
    const auto result = select(history, 100, 120);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->lookupTick, 80);
    EXPECT_TRUE(result.timely);
}

TEST(PdipBufferedTrigger, NoTimelyCandidateUsesEarliestPreMissRecord)
{
    const std::deque<Trigger> history{{85}, {90}, {101}};
    const auto result = select(history, 100, 120);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->lookupTick, 85);
    EXPECT_FALSE(result.timely);
}

TEST(PdipBufferedTrigger, IneligibleRecordsAreExcludedFromBothBranches)
{
    const std::deque<Trigger> history{{0, false}, {85}, {90, false}};
    const auto timely = select(history, 100, 110);
    const auto fallback = select(history, 100, 130);
    ASSERT_NE(timely.trigger, nullptr);
    ASSERT_NE(fallback.trigger, nullptr);
    EXPECT_EQ(timely.trigger->lookupTick, 85);
    EXPECT_EQ(fallback.trigger->lookupTick, 85);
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
    EXPECT_EQ(result.trigger->lookupTick, 0);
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
    EXPECT_EQ(result.trigger->lookupTick, MaxTick - 100);
    EXPECT_TRUE(result.timely);
}

TEST(PdipBufferedTrigger, QueueMarginMovesTheExactBoundary)
{
    const std::deque<Trigger> history{{59}, {60}, {61}, {70}};
    const auto result = select(history, 100, 130, 10);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->lookupTick, 60);
    EXPECT_TRUE(result.timely);
    EXPECT_EQ(select(history, 100, 130, 0).trigger->lookupTick, 70);
}

TEST(PdipBufferedTrigger, QueueMarginCanTurnTimelyIntoFallback)
{
    const std::deque<Trigger> history{{80}, {85}};
    EXPECT_TRUE(select(history, 100, 120).timely);
    const auto result = select(history, 100, 120, 10);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->lookupTick, 80);
    EXPECT_FALSE(result.timely);
}

TEST(PdipBufferedTrigger, CycleMarginIsConvertedToTicks)
{
    constexpr Tick period = 500;
    const std::deque<Trigger> history{{59 * period}, {60 * period}, {61 * period}};
    const auto result = select(history, 100 * period, 130 * period, 10 * period);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->lookupTick, 60 * period);
    EXPECT_TRUE(result.timely);
}

TEST(PdipBufferedTrigger, QueueMarginOverflowCannotProduceTimelySelection)
{
    const auto result = select({{0}}, 10, MaxTick - 1, 20);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_FALSE(result.timely);
}

TEST(PdipBufferedTrigger, ZeroServiceStillRequiresQueueMargin)
{
    const std::deque<Trigger> history{{90}, {100}, {MaxTick}};
    const auto result = select(history, 100, 100, 10);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->lookupTick, 90);
    EXPECT_TRUE(result.timely);
}

TEST(PdipBufferedTrigger, RedirectOrderDoesNotReplaceLatestTimelyQuery)
{
    // An older source query can redirect after a newer source query.
    const std::deque<Trigger> history{{60}, {20}, {95}, {50}};
    const auto result = select(history, 100, 130, 10);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->lookupTick, 60);
    EXPECT_TRUE(result.timely);
}

TEST(PdipBufferedTrigger, UnorderedSourceQueriesKeepEarliestFallback)
{
    const auto result = select({{95}, {85}, {90}}, 100, 130, 10);
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(result.trigger->lookupTick, 85);
    EXPECT_FALSE(result.timely);
}

struct Redirect
{
    ThreadID tid = 0;
    uint64_t branchSeq = 0;
    Addr trigger = 0x1000;
    Tick redirectTick = 50;
    Addr tableKey = MaxAddr;
    Tick lookupTick = MaxTick;
    bool squashed = false;
};

TEST(PdipBufferedRedirect, OneDynamicBranchIsAdmittedOnce)
{
    BufferedRedirectHistory<Redirect> history;
    auto event = std::make_shared<Redirect>();
    bool admitted = false;
    EXPECT_TRUE(history.admit(event, admitted, 6));
    EXPECT_FALSE(history.admit(event, admitted, 6));
    EXPECT_EQ(history.entries.size(), 1);
    EXPECT_TRUE(history.bindSourceLookup(event, 0x1000, 10));
    for (Tick ftq_tick : {20, 30, 40})
        EXPECT_FALSE(history.bindSourceLookup(event, 0x8040, ftq_tick));
    EXPECT_EQ(event->lookupTick, 10);
    EXPECT_EQ(event->tableKey, 0x1000);
    EXPECT_EQ(event->tableKey, event->trigger);
    EXPECT_EQ(history.entries.size(), 1);
}

TEST(PdipBufferedRedirect, SamePcWithNewDynamicBranchUsesAnotherEntry)
{
    BufferedRedirectHistory<Redirect> history;
    auto first = std::make_shared<Redirect>();
    auto second = std::make_shared<Redirect>();
    first->branchSeq = 100;
    second->branchSeq = 200;
    bool admitted_first = false, admitted_second = false;
    EXPECT_TRUE(history.admit(first, admitted_first, 6));
    EXPECT_TRUE(history.admit(second, admitted_second, 6));
    EXPECT_EQ(history.entries.size(), 2);
    EXPECT_EQ(first->trigger, second->trigger);
}

TEST(PdipBufferedRedirect, CapacityReplacementDoesNotEnableReadmission)
{
    BufferedRedirectHistory<Redirect> history;
    auto oldest = std::make_shared<Redirect>();
    bool old_admitted = false;
    history.admit(oldest, old_admitted, 6);
    for (uint64_t seq = 1; seq <= 6; ++seq) {
        auto event = std::make_shared<Redirect>();
        event->branchSeq = seq;
        bool admitted = false;
        history.admit(event, admitted, 6);
    }
    ASSERT_EQ(history.entries.size(), 6);
    EXPECT_EQ(history.entries.front()->branchSeq, 1);
    EXPECT_FALSE(history.admit(oldest, old_admitted, 6));
}

TEST(PdipBufferedRedirect, OlderRecoveryInvalidatesRetainedMissReferences)
{
    BufferedRedirectHistory<Redirect> history;
    auto event = std::make_shared<Redirect>();
    event->branchSeq = 100;
    bool admitted = false;
    history.admit(event, admitted, 1);
    history.bindSourceLookup(event, 0x1000, 10);
    auto next = std::make_shared<Redirect>();
    next->branchSeq = 200;
    bool next_admitted = false;
    history.admit(next, next_admitted, 1);
    EXPECT_EQ(history.squash(1, 0), 0); // another thread
    EXPECT_FALSE(event->squashed);
    EXPECT_EQ(history.squash(0, 100), 1); // keep the recovery branch
    EXPECT_FALSE(event->squashed);
    EXPECT_EQ(history.squash(0, 99), 1); // older recovery kills retained event
    EXPECT_TRUE(event->squashed);
    EXPECT_FALSE(history.bindSourceLookup(event, 0x8040, 20));
    EXPECT_EQ(event->tableKey, 0x1000);
    EXPECT_EQ(history.squash(0, 99), 0);
}

TEST(PdipBufferedRedirect, SelectionExcludesSquashedAndOtherThreadEvents)
{
    BufferedRedirectHistory<Redirect> history;
    for (uint64_t seq : {100, 200, 300}) {
        auto event = std::make_shared<Redirect>();
        event->branchSeq = seq;
        event->tid = seq == 300 ? 1 : 0;
        event->lookupTick = seq / 10;
        bool admitted = false;
        history.admit(event, admitted, 6);
    }
    history.squash(0, 100);
    const auto result = selectRefillTrigger(history.entries, 100, 120, 10,
        [](const auto &event) { return event->tid == 0 && !event->squashed; },
        [](const auto &event) { return event->lookupTick; });
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ((*result.trigger)->branchSeq, 100);
    EXPECT_TRUE(result.timely);
}

TEST(PdipBufferedRedirect, InvalidEntriesDoNotReplaceOlderValidHistory)
{
    BufferedRedirectHistory<Redirect> history;
    auto first = std::make_shared<Redirect>();
    first->branchSeq = 100;
    auto younger = std::make_shared<Redirect>();
    younger->branchSeq = 200;
    bool first_admitted = false, younger_admitted = false;
    history.admit(first, first_admitted, 2);
    history.admit(younger, younger_admitted, 2);
    history.squash(0, 100);
    auto replacement = std::make_shared<Redirect>();
    replacement->branchSeq = 300;
    bool replacement_admitted = false;
    history.admit(replacement, replacement_admitted, 2);
    ASSERT_EQ(history.entries.size(), 2);
    EXPECT_EQ(history.entries.front(), first);
    EXPECT_EQ(history.entries.back(), replacement);
}

TEST(PdipBufferedRedirect, MissingLookupIdentityOrTimeDoesNotBind)
{
    BufferedRedirectHistory<Redirect> history;
    auto event = std::make_shared<Redirect>();
    EXPECT_FALSE(history.bindSourceLookup(event, MaxAddr, 10));
    EXPECT_FALSE(history.bindSourceLookup(event, 0x1000, MaxTick));
    EXPECT_EQ(event->lookupTick, MaxTick);
    EXPECT_EQ(event->tableKey, MaxAddr);
    EXPECT_TRUE(history.bindSourceLookup(event, 0x1000, 10));
    EXPECT_EQ(event->tableKey, 0x1000);
    EXPECT_EQ(event->lookupTick, 10);
}

TEST(PdipBufferedRedirect, SuccessorFtqCannotProvideSourceKeyOrTime)
{
    BufferedRedirectHistory<Redirect> history;
    auto event = std::make_shared<Redirect>();
    EXPECT_FALSE(history.bindSourceLookup(event, 0x8000, 10));
    EXPECT_FALSE(history.bindSourceLookup(event, 0x8040, 20));
    EXPECT_EQ(event->tableKey, MaxAddr);
    EXPECT_EQ(event->lookupTick, MaxTick);
    EXPECT_TRUE(history.bindSourceLookup(event, event->trigger, 5));
    EXPECT_EQ(event->tableKey, 0x1000);
    EXPECT_EQ(event->lookupTick, 5);
}

TEST(PdipBufferedRedirect, SourceQueryMustPrecedeAppliedRedirect)
{
    BufferedRedirectHistory<Redirect> history;
    auto event = std::make_shared<Redirect>();
    EXPECT_FALSE(history.bindSourceLookup(event, event->trigger, 51));
    EXPECT_TRUE(history.bindSourceLookup(event, event->trigger, 50));
}

TEST(PdipBufferedRedirect, MissingSourceBranchCannotBeBound)
{
    BufferedRedirectHistory<Redirect> history;
    EXPECT_FALSE(history.bindSourceLookup(nullptr, 0x1000, 10));
    auto event = std::make_shared<Redirect>();
    event->trigger = MaxAddr;
    EXPECT_FALSE(history.bindSourceLookup(event, MaxAddr, 10));
    EXPECT_EQ(event->lookupTick, MaxTick);
}

TEST(PdipBufferedRedirect, SamePcRecurrencesRetainTheirOwnSourceQueryTime)
{
    BufferedRedirectHistory<Redirect> history;
    auto older = std::make_shared<Redirect>();
    auto newer = std::make_shared<Redirect>();
    older->branchSeq = 100;
    newer->branchSeq = 200;
    older->redirectTick = 60;
    newer->redirectTick = 50;
    bool old_admitted = false, new_admitted = false;
    history.admit(newer, new_admitted, 2);
    history.admit(older, old_admitted, 2);
    EXPECT_TRUE(history.bindSourceLookup(older, older->trigger, 10));
    EXPECT_TRUE(history.bindSourceLookup(newer, newer->trigger, 30));
    const auto result = selectRefillTrigger(history.entries, 100, 160, 10,
        [](const auto &event) { return !event->squashed; },
        [](const auto &event) { return event->lookupTick; });
    ASSERT_NE(result.trigger, nullptr);
    EXPECT_EQ(*result.trigger, newer);
    EXPECT_TRUE(result.timely);
}

} // anonymous namespace
} // namespace prefetch
} // namespace gem5
