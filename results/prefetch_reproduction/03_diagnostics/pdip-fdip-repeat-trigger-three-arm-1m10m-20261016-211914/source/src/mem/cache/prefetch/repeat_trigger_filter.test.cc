// SPDX-License-Identifier: BSD-3-Clause
#include "mem/cache/prefetch/repeat_trigger_filter.hh"
#include <gtest/gtest.h>

namespace gem5::prefetch
{
TEST(RepeatTriggerFilter, OnlyAnEmissionRecordsAndOtherLineReopens)
{
    RepeatTriggerFilter filter;
    EXPECT_FALSE(filter.matches(0, 0x1000));
    // Checking a table hit, failed candidate or a different line is read-only.
    EXPECT_FALSE(filter.matches(0, 0x1000));
    ASSERT_TRUE(filter.issued(0, 0x1000, filter.epoch(0)));
    EXPECT_TRUE(filter.matches(0, 0x1000));
    EXPECT_FALSE(filter.matches(0, 0x2000));
    EXPECT_TRUE(filter.matches(0, 0x1000));
    ASSERT_TRUE(filter.issued(0, 0x2000, filter.epoch(0)));
    EXPECT_FALSE(filter.matches(0, 0x1000));
    EXPECT_TRUE(filter.matches(0, 0x2000));
}
TEST(RepeatTriggerFilter, FlushRejectsOldPacketsAndIsThreadLocal)
{
    RepeatTriggerFilter filter;
    const auto old_epoch = filter.epoch(0);
    ASSERT_TRUE(filter.issued(0, 0x1000, old_epoch));
    ASSERT_TRUE(filter.issued(1, 0x1000, filter.epoch(1)));
    filter.squash(0);
    EXPECT_FALSE(filter.matches(0, 0x1000));
    EXPECT_TRUE(filter.matches(1, 0x1000));
    EXPECT_FALSE(filter.issued(0, 0x1000, old_epoch));
    EXPECT_FALSE(filter.matches(0, 0x1000));
    ASSERT_TRUE(filter.issued(0, 0x1000, filter.epoch(0)));
    EXPECT_TRUE(filter.matches(0, 0x1000));
}
TEST(RepeatTriggerFilter, SameGroupCanEmitAllItsTargets)
{
    RepeatTriggerFilter filter;
    const auto epoch = filter.epoch(0);
    for (int target = 0; target < 4; ++target)
        EXPECT_TRUE(filter.issued(0, 0x1000, epoch));
    EXPECT_TRUE(filter.matches(0, 0x1000));
}
} // namespace gem5::prefetch
