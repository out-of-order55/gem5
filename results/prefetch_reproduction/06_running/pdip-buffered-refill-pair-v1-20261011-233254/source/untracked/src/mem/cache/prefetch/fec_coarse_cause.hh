/* Exclusive, conservative attribution from temporal evidence. */
#ifndef __MEM_CACHE_PREFETCH_FEC_COARSE_CAUSE_HH__
#define __MEM_CACHE_PREFETCH_FEC_COARSE_CAUSE_HH__

namespace gem5::prefetch
{

inline const char *
fecCoarseCause(bool temporal, bool redirect, bool lineRemoval,
               bool prefetchLate, bool unusedPrefetchRemoved,
               bool replacementBlockedTranslation)
{
    if (!temporal)
        return "unknown_or_overlap";
    // An unused prefetched line's removal is one lifecycle chain, not two
    // independent candidates. A late request and prior demand-line removal
    // are independent evidence and remain overlap.
    const bool prefetch = prefetchLate || unusedPrefetchRemoved;
    const bool residency = lineRemoval && !unusedPrefetchRemoved;
    const unsigned candidates = unsigned(redirect) + unsigned(residency) +
        unsigned(prefetch) + unsigned(replacementBlockedTranslation);
    if (candidates != 1)
        return "unknown_or_overlap";
    if (redirect)
        return "control_flow";
    if (residency)
        return "l1i_residency";
    if (prefetch)
        return "prefetch";
    return "itlb_residency";
}

} // namespace gem5::prefetch
#endif
