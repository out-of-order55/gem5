#include "mem/cache/capacity_history.hh"
#include <gtest/gtest.h>

namespace gem5
{
TEST(CapacityHistory, SecurityGenerationAndRemoval)
{
    CapacityHistory h(2);
    EXPECT_FALSE(h.remember({64, false}, 1));
    EXPECT_FALSE(h.remember({64, true}, 2));
    EXPECT_EQ(h.find({64, false}), 1);
    EXPECT_EQ(h.find({64, true}), 2);
    h.erase({64, false}); // fill or invalidation ends this ghost lifetime
    EXPECT_EQ(h.find({64, false}), 0);
    EXPECT_EQ(h.find({64, true}), 2);
    h.remember({64, false}, 3); // a new residency generation
    EXPECT_EQ(h.find({64, false}), 3);
    const auto dropped = h.remember({128, false}, 4);
    ASSERT_TRUE(dropped);
    EXPECT_EQ(dropped->line, 64);
    EXPECT_TRUE(dropped->secure);
    EXPECT_EQ(h.find({64, true}), 0);
    EXPECT_EQ(h.size(), 2);
}
TEST(CapacityHistory, RepeatedEvictionRefreshesBoundedAge)
{
    CapacityHistory h(2);
    h.remember({64, false}, 1);
    h.remember({128, false}, 2);
    h.remember({64, false}, 3);
    const auto dropped = h.remember({192, false}, 4);
    ASSERT_TRUE(dropped);
    EXPECT_EQ(dropped->line, 128);
    EXPECT_EQ(h.find({64, false}), 3);
    EXPECT_EQ(h.size(), 2);
}
}
