#include <gtest/gtest.h>
#include "mem/cache/prefetch/pdip_target_encoding.hh"
using namespace gem5::prefetch;
struct TestTarget { uint64_t address; unsigned confidence; };
TEST(PdipTargetEncoding, RejectUnrepresentable)
{
    EXPECT_EQ(encodedTargetCapacity(60, 58, 4, 2), 0);
    EXPECT_EQ(encodedTargetCapacity(60, 54, 4, 2), 1);
    EXPECT_EQ(encodedTargetCapacity(60, 24, 4, 2), 2);
    EXPECT_EQ(encodedTargetCapacity(60, 4, 4, 2), 4);
}
TEST(PdipTargetEncoding, RebaseWideningPreservesPayload)
{
    // source line 0x2000000, old base source+1, second base source+10;
    // rebase first target to source-1 crosses a high XOR bit boundary.
    std::vector<TestTarget> targets{{1, 2}, {10, 3}};
    EXPECT_EQ(encodedTargetWidth(targets), 4);
    targets[0].address = uint64_t(0x2000000) ^ uint64_t(0x1ffffff);
    EXPECT_EQ(encodedTargetWidth(targets), 26);
    EXPECT_EQ(pruneEncodedTargets(targets, 60, 4, 2), 1);
    ASSERT_EQ(targets.size(), 1);
    EXPECT_EQ(targets[0].address, 10);
    EXPECT_LE(targets.size() * (encodedTargetWidth(targets) + 6), 60);
}
TEST(PdipTargetEncoding, WideHighConfidenceTargetRetained)
{
    std::vector<TestTarget> targets{{(uint64_t(1) << 25), 3}, {10, 1}};
    EXPECT_EQ(pruneEncodedTargets(targets, 60, 4, 2), 1);
    EXPECT_EQ(targets[0].confidence, 3);
    EXPECT_EQ(encodedTargetCapacity(60, encodedTargetWidth(targets), 4, 2), 1);
}
