#include <gtest/gtest.h>
#include <array>
#include <random>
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

namespace {
struct SharedTarget {
    uint64_t address = 0;
    uint64_t mask = 0;
    unsigned confidence = 0;
};
// Independent bounded bit envelope, including canary bytes after the 80 bits.
struct SharedRecord {
    std::array<uint8_t, 12> bytes{};
    uint64_t getBits(unsigned offset, unsigned size) const {
        uint64_t value = 0;
        for (unsigned i = 0; i < size; ++i)
            value |= uint64_t((bytes.at((offset+i)/8) >> ((offset+i)%8))&1) << i;
        return value;
    }
    void putBits(unsigned offset, unsigned size, uint64_t value) {
        for (unsigned i = 0; i < size; ++i) {
            auto &byte = bytes.at((offset+i)/8);
            const unsigned bit = (offset+i)%8;
            byte = (byte & ~(1U << bit)) | (((value >> i)&1) << bit);
        }
    }
    unsigned targetCount() const { return (getBits(0,1)<<2)|getBits(78,2); }
    void targetCount(unsigned count) { putBits(0,1,count>>2);putBits(78,2,count); }
};
}

TEST(PdipSharedBase, RandomRoundTripAndBitBudget)
{
    std::mt19937_64 rng(731);
    unsigned accepted = 0;
    for (unsigned trial = 0; trial < 10000; ++trial) {
        std::vector<SharedTarget> targets;
        const uint64_t base = (rng() % (1ULL << 30)) + 1;
        const uint64_t signed_base = trial & 1 ? uint64_t(0)-base : base;
        for (unsigned i = 0; i < trial % 5; ++i)
            targets.push_back({signed_base + 7*i, rng()&15, unsigned(rng()&3)});
        SharedRecord record;
        record.bytes[10] = 0xA5; record.bytes[11] = 0x5A;
        record.putBits(1,1,1); record.putBits(2,10,731);
        const bool fits = sharedTargetsFit(targets,60,4,2);
        ASSERT_EQ(packSharedTargets(targets,record,60,4,2),fits);
        if (!fits) continue;
        ++accepted;
        EXPECT_EQ(record.bytes[10],0xA5); EXPECT_EQ(record.bytes[11],0x5A);
        EXPECT_EQ(record.getBits(1,1),1); EXPECT_EQ(record.getBits(2,10),731);
        std::vector<SharedTarget> restored;
        ASSERT_TRUE(unpackSharedTargets(restored,record,60,4,2));
        ASSERT_EQ(restored.size(),targets.size());
        for (unsigned i=0;i<targets.size();++i) {
            EXPECT_EQ(restored[i].address,targets[i].address);
            EXPECT_EQ(restored[i].mask,targets[i].mask);
            EXPECT_EQ(restored[i].confidence,targets[i].confidence);
        }
    }
    EXPECT_GT(accepted,4000);
}

TEST(PdipSharedBase, ClustersRebaseAndAnchorRemoval)
{
    std::vector<SharedTarget> targets{{1ULL<<22,5,3},{(1ULL<<22)+10,10,2},
                                      {(1ULL<<22)+20,15,1}};
    EXPECT_TRUE(sharedTargetsFit(targets,60,4,2));
    EXPECT_GT(targets.size()*(encodedTargetWidth(targets)+6),60);
    auto layout = sharedTargetLayout(targets,4,2);
    targets.erase(targets.begin()+layout.anchor);
    targets[0].address -= 4; // Existing mask-rebase path changes the slot base.
    SharedRecord record;
    ASSERT_TRUE(packSharedTargets(targets,record,60,4,2));
    std::vector<SharedTarget> restored;
    ASSERT_TRUE(unpackSharedTargets(restored,record,60,4,2));
    ASSERT_EQ(restored.size(),targets.size());
    EXPECT_EQ(restored[0].address,targets[0].address);
    EXPECT_EQ(restored[0].mask,targets[0].mask);
    targets.push_back({1ULL<<50,0,0});
    EXPECT_EQ(pruneSharedTargets(targets,60,4,2),1);
    EXPECT_EQ(targets.size(),2);
}

TEST(PdipSharedBase, RejectCorruptLayoutsWithoutMutation)
{
    SharedRecord record;
    record.targetCount(2); record.putBits(12,6,50);
    record.putBits(18,6,30); record.putBits(24,2,0);
    std::vector<SharedTarget> targets{{1,1,1}};
    EXPECT_FALSE(unpackSharedTargets(targets,record,60,4,2));
    EXPECT_EQ(targets.size(),1);
    record.putBits(12,6,4); record.putBits(18,6,4);record.putBits(24,2,3);
    EXPECT_FALSE(unpackSharedTargets(targets,record,60,4,2));
    targets = {{0,0,0}};
    EXPECT_FALSE(packSharedTargets(targets,record,60,4,2));
    targets = {{1,16,0}};
    EXPECT_FALSE(packSharedTargets(targets,record,60,4,2));
}

TEST(PdipSharedBase, FourSlotsAndPayloadBoundaries)
{
    std::vector<SharedTarget> targets{{1024,1,3},{1030,2,2},
                                      {1036,4,1},{1042,8,0}};
    const auto layout = sharedTargetLayout(targets,4,2);
    EXPECT_LE(layout.bits,60);
    SharedRecord record;
    ASSERT_TRUE(packSharedTargets(targets,record,layout.bits,4,2));
    EXPECT_FALSE(packSharedTargets(targets,record,layout.bits-1,4,2));
    std::vector<SharedTarget> restored;
    ASSERT_TRUE(unpackSharedTargets(restored,record,60,4,2));
    ASSERT_EQ(restored.size(),4);
    for (unsigned i=0;i<4;++i) {
        EXPECT_EQ(restored[i].address,targets[i].address);
        EXPECT_EQ(restored[i].mask,targets[i].mask);
        EXPECT_EQ(restored[i].confidence,targets[i].confidence);
    }
    targets.push_back({1048,0,0});
    EXPECT_FALSE(sharedTargetsFit(targets,60,4,2));
    targets = {{uint64_t(0)-(1ULL<<53),15,3}};
    ASSERT_TRUE(packSharedTargets(targets,record,60,4,2));
    ASSERT_TRUE(unpackSharedTargets(restored,record,60,4,2));
    EXPECT_EQ(restored[0].address,targets[0].address);
    targets[0].address = 1ULL<<54;
    EXPECT_FALSE(packSharedTargets(targets,record,60,4,2));
}

TEST(PdipSharedBase, ConfidenceFreeDerivedWidths)
{
    std::mt19937_64 rng(20261102);
    for (unsigned trial=0; trial<10000; ++trial) {
        std::vector<SharedTarget> targets;
        const uint64_t base = (trial & 1) ? uint64_t(0)-(1ULL<<24) : 1ULL<<24;
        for (unsigned i=0;i<trial%5;++i)
            targets.push_back({base+7*i,rng()&15,0});
        SharedRecord record;
        record.bytes[10]=0xA5;
        const bool fits=sharedTargetsFit(targets,60,4,0);
        ASSERT_EQ(packSharedTargets(targets,record,60,4,0),fits);
        if (!fits) continue;
        EXPECT_EQ(record.bytes[10],0xA5);
        std::vector<SharedTarget> restored;
        ASSERT_TRUE(unpackSharedTargets(restored,record,60,4,0));
        const auto less=[](const SharedTarget &a,const SharedTarget &b) {
            return a.address<b.address;
        };
        std::sort(targets.begin(),targets.end(),less);
        std::sort(restored.begin(),restored.end(),less);
        ASSERT_EQ(targets.size(),restored.size());
        for(unsigned i=0;i<targets.size();++i) {
            EXPECT_EQ(targets[i].address,restored[i].address);
            EXPECT_EQ(targets[i].mask,restored[i].mask);
            EXPECT_EQ(restored[i].confidence,0);
        }
    }
    std::vector<SharedTarget> targets{{1ULL<<24,5,0},{(1ULL<<24)+10,10,0},
                                      {(1ULL<<24)+20,15,0}};
    EXPECT_TRUE(sharedTargetsFit(targets,60,4,0));
    EXPECT_EQ(derivedSharedOffsetWidth(60,3,26,4),11);
    EXPECT_FALSE(sharedTargetsFit(targets,20,4,0));
}
