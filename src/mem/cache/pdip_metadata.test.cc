#include "mem/cache/pdip_metadata.hh"

#include <gtest/gtest.h>
#include <set>
#include <vector>

namespace gem5
{

TEST(PdipMetadata, StableTagIgnoresBackingGeometry)
{
    constexpr uint64_t source = 0x1234567890ULL << 6;
    EXPECT_EQ(pdipStableTag(source), pdipStableTag(source));
    EXPECT_NE(pdipEncodedTag(source, 64), pdipEncodedTag(source, 256));
}

TEST(PdipMetadata, StableTagUsesLineIdentity)
{
    const auto source = uint64_t(0x12345) << 6;
    EXPECT_EQ(pdipStableTag(source), pdipStableTag(source));
    EXPECT_NE(pdipStableTag(source), pdipStableTag(source + 128));
}

TEST(PdipMetadata, E2dvRecordsStayInsideTheirPhysicalSetAndLine)
{
    // Include partial Super-Lines (W=4,8,16) and every supported geometry.
    for (const unsigned sets : {64, 128, 256, 512, 1024}) {
        for (unsigned ways = 1; ways <= 24; ++ways) {
            const unsigned lines = sets * ((ways + 5) / 6);
            std::set<unsigned> occupied;
            for (unsigned slot = 0; slot < sets * ways; ++slot) {
                const unsigned offset = pdipE2dvRecordOffset(slot, sets, ways);
                ASSERT_LT(offset / 64, lines);
                EXPECT_LE(offset % 64 + PdipMetadataRecordBytes, 60);
                // The reserved-block vector is physical-way-major.
                EXPECT_EQ((offset / 64) % sets, slot / ways);
                EXPECT_EQ((offset / 64) / sets, (slot % ways) / 6);
                for (unsigned byte = 0; byte < PdipMetadataRecordBytes; ++byte)
                    ASSERT_TRUE(occupied.insert(offset + byte).second);
            }
            EXPECT_EQ(occupied.size(), sets * ways * PdipMetadataRecordBytes);
        }
    }
}

TEST(PdipMetadata, SharedTailHasNoOverlappingRecordsOrStraddlingEntries)
{
    for (const unsigned sets : {64, 128, 256, 512, 1024}) {
        for (unsigned ways = 1; ways <= 24; ++ways) {
            const unsigned lines = pdipE2dvLineCount(sets, ways, true);
            EXPECT_EQ(lines, (sets * ways + 5) / 6);
            std::set<unsigned> occupied;
            for (unsigned slot = 0; slot < sets * ways; ++slot) {
                const unsigned offset =
                    pdipE2dvRecordOffset(slot, sets, ways, true);
                ASSERT_LT(offset / 64, lines);
                EXPECT_LE(offset % 64 + PdipMetadataRecordBytes, 60);
                if (slot % ways < (ways / 6) * 6) {
                    EXPECT_EQ((offset / 64) % sets, slot / ways);
                    EXPECT_EQ((offset / 64) / sets, (slot % ways) / 6);
                }
                for (unsigned byte = 0; byte < PdipMetadataRecordBytes; ++byte)
                    ASSERT_TRUE(occupied.insert(offset + byte).second);
            }
            EXPECT_EQ(occupied.size(), sets * ways * PdipMetadataRecordBytes);
        }
    }
}

TEST(PdipMetadata, SharedTailFourAndSixteenWayCrossLineBoundaries)
{
    for (const unsigned ways : {4, 16}) {
        const unsigned full = ways / 6;
        const unsigned tail_base = full * 256 * 64;
        // A occupies four slots, B splits across two lines, C uses one line.
        EXPECT_EQ(pdipE2dvRecordOffset(full * 6, 256, ways, true), tail_base);
        EXPECT_EQ(pdipE2dvRecordOffset(ways + full * 6, 256, ways, true),
                  tail_base + 40);
        EXPECT_EQ(pdipE2dvRecordOffset(ways + full * 6 + 2, 256, ways, true),
                  tail_base + 64);
        EXPECT_EQ(pdipE2dvRecordOffset(2 * ways + full * 6, 256, ways, true),
                  tail_base + 84);
    }
    EXPECT_EQ(pdipE2dvLineCount(256, 4, true), 171);
    EXPECT_EQ(pdipE2dvLineCount(256, 8, true), 342);
    EXPECT_EQ(pdipE2dvLineCount(256, 12, true), 512);
    EXPECT_EQ(pdipE2dvLineCount(256, 16, true), 683);
}

TEST(PdipMetadata, BitReverseUsesFixedPhysicalWidth)
{
    EXPECT_EQ(pdipE2dvPhysicalSet(512, 1024, 1024, true), 1);
    EXPECT_EQ(pdipE2dvPhysicalSet(1, 512, 1024, true), 512);
    EXPECT_EQ(pdipE2dvPhysicalSet(257, 512, 1024, true), 514);
    EXPECT_EQ(pdipE2dvPhysicalSet(1, 256, 1024, true), 512);
    // A smaller physical cache must use its own fixed physical width.
    EXPECT_EQ(pdipE2dvPhysicalSet(1, 64, 128, true), 64);
    EXPECT_EQ(pdipE2dvPhysicalSet(1, 512, 1024, false), 2);
}

TEST(PdipMetadata, BitReverseSlotsAreUniqueAndKeepStrideReservation)
{
    for (const unsigned physical : {128, 1024}) {
        for (unsigned sets = 1; sets <= physical; sets *= 2) {
            const unsigned stride = physical / sets;
            std::set<unsigned> physical_sets;
            for (unsigned s = 0; s < sets; ++s) {
                const auto p = pdipE2dvPhysicalSet(s, sets, physical, true);
                ASSERT_LT(p, physical);
                EXPECT_EQ(p % stride, 0);
                ASSERT_TRUE(physical_sets.insert(p).second);
            }
            for (unsigned ways = 1; ways <= 24; ++ways) {
                for (const bool shared : {false, true}) {
                    const unsigned bytes =
                        pdipE2dvLineCount(sets, ways, shared) * 64;
                    std::vector<bool> occupied(bytes, false);
                    for (unsigned slot = 0; slot < sets * ways; ++slot) {
                        const auto offset = pdipE2dvRecordOffset(slot,
                            sets, ways, shared, physical, true);
                        ASSERT_LT(offset + 9, bytes);
                        ASSERT_LE(offset % 64 + 10, 60);
                        if (!shared || slot % ways < (ways / 6) * 6) {
                            EXPECT_EQ((offset / 64 % sets) * stride,
                                pdipE2dvPhysicalSet(slot / ways, sets,
                                                   physical, true));
                        } else {
                            EXPECT_EQ(offset, pdipE2dvRecordOffset(
                                slot, sets, ways, true));
                        }
                        for (unsigned byte = offset; byte < offset + 10; ++byte) {
                            ASSERT_FALSE(occupied[byte]);
                            occupied[byte] = true;
                        }
                    }
                }
            }
        }
    }
}

TEST(PdipMetadata, BitReverseKeepsCommonFullBlocksInBothDirections)
{
    for (unsigned old_sets = 1; old_sets <= 1024; old_sets *= 2) {
        for (unsigned new_sets = 1; new_sets <= 1024; new_sets *= 2) {
            for (unsigned s = 0; s < old_sets; ++s) {
                const auto p = pdipE2dvPhysicalSet(s, old_sets, 1024, true);
                const bool keep = pdipE2dvKeepFullLine(p, 0, 1024,
                    old_sets, 16, new_sets, 8);
                if (new_sets > old_sets) {
                    EXPECT_TRUE(keep);
                    EXPECT_EQ(p, pdipE2dvPhysicalSet(s, new_sets, 1024, true));
                } else {
                    EXPECT_EQ(keep, s < new_sets);
                    if (keep) {
                        EXPECT_EQ(p, pdipE2dvPhysicalSet(s % new_sets,
                            new_sets, 1024, true));
                    }
                }
                // Old full layer 1 becomes shared tail for W8.
                EXPECT_FALSE(pdipE2dvKeepFullLine(p, 1, 1024,
                    old_sets, 16, new_sets, 8));
            }
        }
    }
}

} // namespace gem5
