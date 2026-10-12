/* Observation-only instruction translation metadata. */
#ifndef __MEM_FEC_TRANSLATION_EVIDENCE_HH__
#define __MEM_FEC_TRANSLATION_EVIDENCE_HH__

#include "mem/request.hh"

namespace gem5
{

struct FecTranslationEvidence : Extension<Request, FecTranslationEvidence>
{
    Tick start = MaxTick;
    Tick end = MaxTick;
    Tick capacityEviction = MaxTick;
    Tick firstDecodeStall = MaxTick;
    uint64_t decodeStallCycles = 0;
    bool observed = false;
    bool hit = false;
    bool pageWalk = false;
    bool pageFault = false;

    std::unique_ptr<ExtensionBase> clone() const override
    {
        return std::make_unique<FecTranslationEvidence>(*this);
    }
};

} // namespace gem5
#endif
