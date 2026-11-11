/* Copyright (c) 2026 */
#include <gtest/gtest.h>
#include "mem/cache/pdip_pgo_stack.hh"

namespace gem5
{
TEST(PdipPgoStack, KeepsFullReferenceCapacityAndFindsTail)
{
    PdipPgoStack s(1024, 16, 64, 19);
    auto set = s.sets.front().physical;
    for (unsigned i = 0; i < 16; ++i)
        EXPECT_EQ(s.access(set + i * 1024, false, 2), 0U);
    EXPECT_EQ(s.access(set, false, 0), 16U);
    EXPECT_EQ(s.sets.front().hits[0][15], 1U);
    EXPECT_EQ(s.access(set, false, 0), 1U);
    s.reset();
    EXPECT_EQ(s.access(set, false, 1), 1U);
    EXPECT_EQ(s.sets.front().hits[0][15], 0U);
    s.invalidate(set, false);
    EXPECT_EQ(s.access(set, false, 0), 0U);
}
TEST(PdipPgoStack, StratificationAndSecurity)
{
    for (unsigned count : {32U, 64U}) {
        PdipPgoStack s(1024, 16, count, 7);
        for (unsigned i = 0; i < count; ++i) {
            EXPECT_EQ(s.sets[i].physical / s.stride, i);
            auto physical = s.sets[i].physical;
            EXPECT_EQ(s.access(physical, true, 0), 0U);
            EXPECT_EQ(s.access(physical, false, 0), 0U);
            EXPECT_EQ(s.access(physical, true, 0), 2U);
            EXPECT_EQ(s.access(i * s.stride +
                (physical % s.stride + 1) % s.stride, false, 0), UINT32_MAX);
        }
    }
}
TEST(PdipPgoStack, CapacityGeometry)
{
    EXPECT_EQ(PdipPgoStack::reservedWays(20*1024, 319, 1024), 1U);
    EXPECT_EQ(PdipPgoStack::reservedWays(20*1024, 320, 1024), 0U);
    EXPECT_EQ(PdipPgoStack::reservedWays(80*1024, 255, 1024), 2U);
    EXPECT_EQ(PdipPgoStack::reservedWays(80*1024, 256, 1024), 1U);
    EXPECT_EQ(PdipPgoStack::reservedWays(320*1024, 1023, 1024), 5U);
}
}
