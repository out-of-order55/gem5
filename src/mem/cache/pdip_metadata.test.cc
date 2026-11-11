#include "mem/cache/pdip_metadata.hh"

#include <gtest/gtest.h>
#include <set>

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

} // namespace gem5
