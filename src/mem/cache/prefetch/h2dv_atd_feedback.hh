#ifndef __MEM_CACHE_PREFETCH_H2DV_ATD_FEEDBACK_HH__
#define __MEM_CACHE_PREFETCH_H2DV_ATD_FEEDBACK_HH__

#include <cstdint>
#include <memory>

namespace gem5::prefetch
{

// Host representation of a bounded lookup tracking slot. Prefetches from
// the same lookup share the token so the first useful target consumes it.
struct H2dvAtdFeedback
{
    uint16_t mask;
    uint64_t epoch;
    bool resolved = false;
    bool credited = false;
};

using H2dvAtdFeedbackPtr = std::shared_ptr<H2dvAtdFeedback>;

} // namespace gem5::prefetch

#endif
