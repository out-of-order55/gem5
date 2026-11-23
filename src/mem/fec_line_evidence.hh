/* Immutable request identity and observation-only L1-I lifecycle metadata. */
#ifndef __MEM_FEC_LINE_EVIDENCE_HH__
#define __MEM_FEC_LINE_EVIDENCE_HH__

#include <memory>

#include "mem/request.hh"
#include "mem/cache/prefetch/fec_control_window.hh"

namespace gem5
{
struct FecLineEvidence : Extension<Request, FecLineEvidence>
{
    uint64_t requestId = 0;
    uint64_t ftqId = 0;
    bool hasFtq = false;
    Tick created = MaxTick, access = MaxTick, refill = MaxTick;
    Tick response = MaxTick, previousDemand = MaxTick;
    uint64_t fillId = 0, usesBeforeAccess = 0;
    int64_t reuseDistance = -1;
    unsigned residencyState = 0; // 0 unknown, 1 first observed, 2 evicted, 3 invalidated
    bool observed = false, miss = false, confirmed = false;
    // Observation only, set by the demand-miss probe even without a SQL
    // monitor or canonical PDIP lifecycle. Never controls cache behavior.
    bool decoderDemandMiss = false;
    Tick confirmation = MaxTick;
    // Owned by PDIP; the payload must not retain this Request or extension.
    // Clones share the same miss lifetime rather than duplicating an event.
    std::shared_ptr<void> canonicalMiss;
    Tick stallEpoch = MaxTick;
    uint64_t observedDecodeStallCycles = 0;
    Tick firstObservedStall = MaxTick, lastObservedStall = MaxTick;
    bool retirementRecorded = false;
    prefetch::FecWindowPosition position;
    std::unique_ptr<ExtensionBase> clone() const override
    {
        return std::make_unique<FecLineEvidence>(*this);
    }
};
} // namespace gem5
#endif
