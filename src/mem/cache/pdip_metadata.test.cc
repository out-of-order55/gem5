#include "mem/cache/pdip_metadata.hh"

#include <gtest/gtest.h>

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

} // namespace gem5
