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
    // Rebase to a large negative displacement that widens the signed mode.
    std::vector<TestTarget> targets{{1, 2}, {10, 3}};
    EXPECT_EQ(encodedTargetWidth(targets), 5);
    targets[0].address = uint64_t(0) - (uint64_t(1) << 25);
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

TEST(PdipTargetEncoding, SignedWidthsAndResizeRoundTrip)
{
    for (unsigned width = 2; width <= 59; ++width) {
        const uint64_t bound = uint64_t(1) << (width - 1);
        for (uint64_t code : {bound - 1, uint64_t(0) - bound}) {
            EXPECT_EQ(signedTargetWidth(code), width);
            for (unsigned stored = width; stored <= 63; ++stored) {
                const uint64_t low = code & ((uint64_t(1) << stored) - 1);
                EXPECT_EQ(signExtendTargetCode(low, stored), code);
            }
        }
        EXPECT_EQ(signedTargetWidth(bound), width + 1);
        EXPECT_EQ(signedTargetWidth(uint64_t(0) - bound - 1), width + 1);
    }
    EXPECT_EQ(signedTargetWidth(0), 1);
    EXPECT_EQ(signedTargetWidth(~uint64_t(0)), 1);
    EXPECT_EQ(signedTargetWidth(uint64_t(1) << 63), 64);
}
TEST(PdipTargetEncoding, ArithmeticDistanceAndCanonicalAddresses)
{
    for (uint64_t source : {uint64_t(1) << 40, uint64_t(0x7f16314a58c0ULL),
                             uint64_t(0xffffffff81a00180ULL)}) {
        for (uint64_t code : {uint64_t(1), ~uint64_t(0)}) {
            const uint64_t target = displacedTargetAddress(source, code);
            EXPECT_EQ(targetLineDisplacement(source, target), code);
        }
    }
    const auto cross = targetLineDisplacement(0xffffffff81a00180ULL, 0x7f16314a58c0ULL);
    EXPECT_GT(signedTargetWidth(cross), 34);
    EXPECT_EQ(encodedTargetCapacity(60, signedTargetWidth(cross), 4, 2), 0);
}
TEST(PdipTargetEncoding, RebaseAcrossSourceStaysCompact)
{
    std::vector<TestTarget> targets{{1, 2}, {10, 3}};
    targets[0].address = ~uint64_t(0); // -1
    EXPECT_EQ(encodedTargetWidth(targets), 5);
    EXPECT_EQ(pruneEncodedTargets(targets, 60, 4, 2), 0);
    EXPECT_EQ(targets.size(), 2);
}
