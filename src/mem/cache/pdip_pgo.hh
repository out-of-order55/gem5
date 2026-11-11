/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PDIP_PGO_HH__
#define __MEM_CACHE_PDIP_PGO_HH__

#include <algorithm>
#include <array>
#include <cstdint>
#include <limits>
#include <memory>
#include <vector>

#include "base/statistics.hh"
#include "mem/packet.hh"
#include "mem/cache/pdip_pgo_stack.hh"

namespace gem5
{

// Transport bits, not a directory: carried by an actual prefetch Request.
struct PdipPgoSource : Extension<Request, PdipPgoSource> {
    unsigned set = UINT32_MAX, way = UINT32_MAX;
    std::unique_ptr<ExtensionBase> clone() const override
    { return std::make_unique<PdipPgoSource>(*this); }
};
struct PdipPgoService : Extension<Request, PdipPgoService> {
    unsigned service = 2; // 0 L2 hit, 1 L2 miss, 2 unknown
    Tick epoch = 0;
    std::unique_ptr<ExtensionBase> clone() const override
    { return std::make_unique<PdipPgoService>(*this); }
};


class PdipPgo : public statistics::Group {
  public:
    PdipPgo(statistics::Group *parent, unsigned physicalSets, unsigned ways,
        unsigned samples, unsigned seed, const std::vector<unsigned> &bytes,
        const std::vector<unsigned> &assoc, RequestorID inst,
        RequestorID data, Tick cpuPeriod);
    void access(PacketPtr pkt, bool hit, Tick hitTicks);
    void missResponse(const RequestPtr &req, Tick latency);
    void fec(const RequestPtr &req, uint64_t cycles);
    void reward(unsigned set, unsigned way, unsigned service);
    void reset();
    void sync();
    // Indexed 64-bit read-only counter bank, accessible through PDIP MMIO.
    uint64_t readWord(uint64_t index) const;
    bool frozen = false;
    Tick epoch = 0;
    const unsigned physicalSets, physicalWays, sampleSets;
    const Tick cpuPeriod;
    PdipPgoStack stack;
  private:
    RequestorID instRequestor, dataRequestor;
    unsigned demandClass(const RequestPtr &req) const;
    statistics::Scalar schemaVersion, physicalSetCount, physicalWayCount;
    statistics::Scalar sampleSetCount, cpuClockPeriod, sampleScale;
    statistics::Scalar unknownUseful, unknownFec, timelyEvidence, retiredUseful;
    statistics::Scalar sampledReferences, sampledColdMisses;
    statistics::Vector candidateBytes, candidateSets, candidateWays;
    statistics::Vector usefulHit, usefulMiss;
    statistics::Vector fecCount, fecStallCycles;
    statistics::Vector hitCount, hitTicks, missCount, missTicks;
    statistics::Vector samplePhysicalSets, depthInst, depthData;
    std::vector<unsigned> bytes, assoc;
    std::vector<uint64_t> useful0, useful1;
    std::array<uint64_t, 2> fecN{}, fecCycles{}, hitN{}, hitTime{}, missN{}, missTime{};
    uint64_t unknownUsefulN = 0, unknownFecN = 0, usefulN = 0;
    uint64_t sampledN = 0, sampledColdN = 0;
  public:
    void evidence() { if (!frozen) ++evidenceN; }
  private:
    uint64_t evidenceN = 0;
};
}
#endif
