// SPDX-License-Identifier: BSD-3-Clause
#include "mem/cache/prefetch/phr_stability_history.hh"
#include <gtest/gtest.h>

namespace gem5::prefetch {
TEST(PhrStabilityHistory, DjoltReferenceAndFrozenCall)
{
    PhrStabilityHistory h(4, 3);
    std::vector<uint32_t> fifo(4);
    unsigned head = 0;
    uint64_t retcnt = 0;
    for (unsigned n = 1; n < 10000; ++n) {
        const bool ret = n % 5 == 0;
        const uint64_t pc = 0x123456780ULL + n * 73;
        if (ret) ++retcnt;
        else { retcnt = 0; fifo[head] = pc; head = (head + 1) % fifo.size(); }
        uint32_t reference = 0;
        for (unsigned i = 0; i < fifo.size(); ++i) {
            const auto x = fifo[(head + i) % fifo.size()];
            reference = (reference << 18) | (reference >> 5);
            reference = (reference ^ x ^ (x >> 2)) & PhrStabilityHistory::Mask;
        }
        reference = (reference ^ uint32_t(retcnt * 0xabcdULL)) & PhrStabilityHistory::Mask;
        const auto before = h.snapshot();
        h.branch(pc, !ret, ret, false, true, n * 10);
        auto after = h.snapshot();
        EXPECT_EQ(after.global, reference);
        EXPECT_EQ(after.local, 0);
        if (ret) {
            EXPECT_EQ(after.call, before.call);
            EXPECT_EQ(after.callTick, before.callTick);
        }
        h.branch(pc + 1, false, false, true, n % 2, n * 10 + 1);
        EXPECT_EQ(h.snapshot().call, after.call);
        EXPECT_EQ(h.snapshot().callTick, after.callTick);
    }
}
TEST(PhrStabilityHistory, FiniteCondPathAndDiscontinuity)
{
    PhrStabilityHistory a(4, 3), b(4, 3), c(4, 3);
    for (auto *h : {&a, &b, &c}) h->branch(0x100, true, false, false, true, 1);
    a.branch(0x200, false, false, true, true, 2);
    b.branch(0x200, false, false, true, false, 2);
    EXPECT_NE(a.snapshot().local, b.snapshot().local);
    EXPECT_EQ(a.snapshot().global, b.snapshot().global);
    for (unsigned i = 0; i < 3; ++i) {
        a.branch(0x300 + i, false, false, true, true, 3 + i);
        b.branch(0x300 + i, false, false, true, true, 3 + i);
        c.branch(0x300 + i, false, false, true, true, 3 + i);
    }
    EXPECT_EQ(a.snapshot().local, b.snapshot().local);
    EXPECT_EQ(a.snapshot().local, c.snapshot().local);
    a.branch(0x400, true, false, false, true, 8);
    EXPECT_EQ(a.snapshot().call, PhrStabilityHistory::combine(
        a.snapshot().callGlobal, a.snapshot().callCond));
    EXPECT_EQ(a.snapshot().local, 0);
    a.discontinuity();
    EXPECT_FALSE(a.snapshot().globalValid);
    EXPECT_FALSE(a.snapshot().callValid);
    EXPECT_EQ(a.snapshot().domain, 1);
}

TEST(PhrStabilityHistory, CallSignatureFreezesDjoltAndCondInputs)
{
    PhrStabilityHistory a(4, 8), b(4, 8);
    a.branch(0x100, false, false, true, true, 1);
    b.branch(0x100, false, false, true, false, 1);
    a.branch(0x200, true, false, false, true, 2);
    b.branch(0x200, true, false, false, true, 2);
    const auto sa = a.snapshot();
    const auto sb = b.snapshot();
    EXPECT_EQ(sa.global, sb.global);
    EXPECT_NE(sa.callCond, sb.callCond);
    EXPECT_NE(sa.call, sb.call);
    a.branch(0x300, false, false, true, false, 3);
    EXPECT_EQ(a.snapshot().call, sa.call);
    a.branch(0x400, false, true, false, true, 4);
    EXPECT_EQ(a.snapshot().call, sa.call);
    EXPECT_NE(a.snapshot().global, sa.global);
}

TEST(PhrStabilityHistory, PdipTableAddressProjection)
{
    PhrStabilityHistory::Snapshot s;
    uint64_t address = 0;
    EXPECT_FALSE(PhrStabilityHistory::tableAddress(
        s, PhrStabilityHistory::KeyMode::Djolt, address));
    EXPECT_FALSE(PhrStabilityHistory::tableAddress(
        s, PhrStabilityHistory::KeyMode::CallFrozen, address));

    s.globalValid = true;
    s.global = 0x654321;
    s.local = 0x123456;
    ASSERT_TRUE(PhrStabilityHistory::tableAddress(
        s, PhrStabilityHistory::KeyMode::Djolt, address));
    EXPECT_EQ(address >> 6, s.global);
    EXPECT_EQ((address >> 6) & 511, s.global & 511);
    EXPECT_EQ((address >> 15) & 1023, (s.global >> 9) & 1023);

    ASSERT_TRUE(PhrStabilityHistory::tableAddress(
        s, PhrStabilityHistory::KeyMode::GlobalCond, address));
    const auto combined = PhrStabilityHistory::combine(s.global, s.local);
    EXPECT_EQ(address >> 6, combined);
    EXPECT_EQ((address >> 6) & ((1U << 19) - 1), combined & ((1U << 19) - 1));

    s.callValid = true;
    s.call = 0x345678;
    ASSERT_TRUE(PhrStabilityHistory::tableAddress(
        s, PhrStabilityHistory::KeyMode::CallFrozen, address));
    EXPECT_EQ(address >> 6, s.call);
}
}
