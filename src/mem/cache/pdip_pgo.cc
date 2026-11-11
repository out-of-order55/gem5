/* Copyright (c) 2026 */
#include "mem/cache/pdip_pgo.hh"
#include "base/logging.hh"
#include "sim/cur_tick.hh"

namespace gem5
{

PdipPgo::PdipPgo(statistics::Group *parent, unsigned nsets, unsigned ways,
    unsigned samples, unsigned seed, const std::vector<unsigned> &b,
    const std::vector<unsigned> &a, RequestorID inst, RequestorID data,
    Tick period)
    : statistics::Group(parent, "pdipPgo"), physicalSets(nsets),
      physicalWays(ways), sampleSets(samples), cpuPeriod(period),
      stack(nsets, ways, samples, seed), instRequestor(inst), dataRequestor(data),
#define SCALAR(n, desc) n(this, #n, desc)
      SCALAR(schemaVersion, "Counter ABI version"),
      SCALAR(physicalSetCount, "L2 physical sets"),
      SCALAR(physicalWayCount, "L2 ways"),
      SCALAR(sampleSetCount, "Sampled physical sets"),
      SCALAR(cpuClockPeriod, "CPU ticks per cycle"),
      SCALAR(sampleScale, "Stratum size / sampling expansion"),
      SCALAR(unknownUseful, "Correct-path timely uses without L2 class"),
      SCALAR(unknownFec, "High-cost retired FECs without L2 class"),
      SCALAR(timelyEvidence, "First timely demand hits linked to exact prefetch"),
      SCALAR(retiredUseful, "Once-only correct-path timely uses before mask"),
      SCALAR(sampledReferences, "Functional stack references in sampled sets"),
      SCALAR(sampledColdMisses, "Sampled functional stack misses"),
      SCALAR(candidateBytes, "Candidate reserved bytes"),
      SCALAR(candidateSets, "floor(bytes / (10 * ways))"),
      SCALAR(candidateWays, "Candidate logical ways"),
      SCALAR(usefulHit, "Masked retired timely uses serviced by L2 hit"),
      SCALAR(usefulMiss, "Masked retired timely uses serviced by L2 miss"),
      SCALAR(fecCount, "High-cost retired FEC count by L2 hit/miss"),
      SCALAR(fecStallCycles, "High-cost retired FEC decode cycles by L2 hit/miss"),
      SCALAR(hitCount, "Completed CPU inst/data L2 hit requests"),
      SCALAR(hitTicks, "L2 hit response ticks from cache receipt"),
      SCALAR(missCount, "Completed CPU inst/data L2 miss targets"),
      SCALAR(missTicks, "L2 miss target response ticks from target receipt"),
      SCALAR(samplePhysicalSets, "Selected physical set IDs"),
      SCALAR(depthInst, "Instruction demand stack hits, sample-major depth1..16"),
      SCALAR(depthData, "Data demand stack hits, sample-major depth1..16"),
#undef SCALAR
      bytes(b), assoc(a), useful0(b.size()), useful1(b.size())
{
    fatal_if(bytes.empty() || bytes.size() != assoc.size(), "Invalid PGO candidates");
    for (unsigned i = 0; i < bytes.size(); ++i)
        fatal_if(!assoc[i] || assoc[i] > 16 || bytes[i] < 4096 ||
            bytes[i] % 512 || bytes[i] / (10 * assoc[i]) > 2048 ||
            PdipPgoStack::reservedWays(bytes[i], 0, nsets) >= ways,
            "Invalid PGO candidate %u", i);
    fatal_if(!period, "PGO requires a positive CPU clock period");
    for (auto *v : {&candidateBytes, &candidateSets, &candidateWays,
                   &usefulHit, &usefulMiss}) v->init(bytes.size());
    for (auto *v : {&fecCount, &fecStallCycles, &hitCount, &hitTicks,
                   &missCount, &missTicks}) v->init(2);
    samplePhysicalSets.init(samples);
    depthInst.init(samples * 16); depthData.init(samples * 16);
    sync();
}
unsigned PdipPgo::demandClass(const RequestPtr &req) const
{
    if (req->isPrefetch()) return 2;
    if (req->requestorId() == instRequestor) return 0;
    if (req->requestorId() == dataRequestor) return 1;
    return 2;
}
void PdipPgo::access(PacketPtr pkt, bool hit, Tick latency)
{
    if (frozen || pkt->req->isUncacheable() || pkt->req->isCacheMaintenance()) return;
    const auto klass = pkt->isRead() ? demandClass(pkt->req) : 2;
    if (pkt->isRead() || pkt->isWrite() || pkt->cmd == MemCmd::CleanEvict) {
        auto depth = stack.access(pkt->getAddr() / 64, pkt->isSecure(), klass,
                                 pkt->cmd != MemCmd::CleanEvict);
        if (depth != UINT32_MAX) { ++sampledN; sampledColdN += depth == 0; }
    }
    if (!pkt->isRead() || pkt->isInvalidate()) return;
    auto service = std::make_shared<PdipPgoService>();
    service->service = hit ? 0 : 1;
    service->epoch = epoch;
    pkt->req->setExtension(service);
    if (hit && klass < 2) { ++hitN[klass]; hitTime[klass] += latency; }
}
void PdipPgo::missResponse(const RequestPtr &req, Tick latency)
{
    auto service = req->getExtension<PdipPgoService>();
    if (frozen || !service || service->epoch != epoch || service->service != 1) return;
    unsigned klass = demandClass(req);
    if (klass < 2) { ++missN[klass]; missTime[klass] += latency; }
}
void PdipPgo::fec(const RequestPtr &req, uint64_t cycles)
{
    if (frozen) return;
    auto s = req ? req->getExtension<PdipPgoService>() : nullptr;
    if (!s || s->service > 1) { ++unknownFecN; return; }
    ++fecN[s->service]; fecCycles[s->service] += cycles;
}
void PdipPgo::reward(unsigned set, unsigned way, unsigned service)
{
    if (frozen) return;
    ++usefulN;
    if (service > 1) { ++unknownUsefulN; return; }
    for (unsigned i = 0; i < bytes.size(); ++i)
        if (set < bytes[i] / (10 * assoc[i]) && way < assoc[i])
            ++(service ? useful1 : useful0)[i];
}
void PdipPgo::reset()
{
    epoch = curTick();
    stack.reset();
    std::fill(useful0.begin(), useful0.end(), 0);
    std::fill(useful1.begin(), useful1.end(), 0);
    fecN = {}; fecCycles = {}; hitN = {}; hitTime = {}; missN = {}; missTime = {};
    unknownUsefulN = unknownFecN = usefulN = sampledN = sampledColdN = evidenceN = 0;
}
void PdipPgo::sync()
{
    schemaVersion = 1; physicalSetCount = physicalSets;
    physicalWayCount = physicalWays; sampleSetCount = sampleSets;
    cpuClockPeriod = cpuPeriod; sampleScale = stack.stride;
    unknownUseful = unknownUsefulN; unknownFec = unknownFecN;
    timelyEvidence = evidenceN;
    retiredUseful = usefulN; sampledReferences = sampledN; sampledColdMisses = sampledColdN;
    for (unsigned i = 0; i < bytes.size(); ++i) {
        candidateBytes[i] = bytes[i]; candidateWays[i] = assoc[i];
        candidateSets[i] = bytes[i] / (10 * assoc[i]);
        usefulHit[i] = useful0[i]; usefulMiss[i] = useful1[i];
    }
    for (unsigned i = 0; i < 2; ++i) {
        fecCount[i] = fecN[i]; fecStallCycles[i] = fecCycles[i];
        hitCount[i] = hitN[i]; hitTicks[i] = hitTime[i];
        missCount[i] = missN[i]; missTicks[i] = missTime[i];
    }
    for (unsigned i = 0; i < stack.sets.size(); ++i) {
        samplePhysicalSets[i] = stack.sets[i].physical;
        for (unsigned d = 0; d < 16; ++d) {
            depthInst[i * 16 + d] = stack.sets[i].hits[0][d];
            depthData[i * 16 + d] = stack.sets[i].hits[1][d];
        }
    }
}
uint64_t PdipPgo::readWord(uint64_t index) const
{
    // Header0..15; candidate five-word tuples at16; samples (physical,32 hits).
    switch (index) {
      case 0: return 1;
      case 1: return bytes.size(); case 2: return sampleSets;
      case 3: return physicalSets; case 4: return physicalWays;
      case 5: return cpuPeriod; case 6: return stack.stride;
      case 7: return usefulN; case 8: return unknownUsefulN;
      case 9: return unknownFecN;
      case 10: return fecN[0]; case 11: return fecCycles[0];
      case 12: return fecN[1]; case 13: return fecCycles[1];
      case 14: return evidenceN; case 15: return sampledN;
      default: break;
    }
    if (index >= 16 && index < 16 + bytes.size() * 5) {
        unsigned c = (index - 16) / 5, f = (index - 16) % 5;
        const uint64_t row[] = {bytes[c], bytes[c] / (10 * assoc[c]),
                               assoc[c], useful0[c], useful1[c]};
        return row[f];
    }
    const uint64_t sampleBase = 16 + bytes.size() * 5;
    if (index >= sampleBase && index < sampleBase + sampleSets * 33) {
        unsigned s = (index - sampleBase) / 33, f = (index - sampleBase) % 33;
        return f ? stack.sets[s].hits[(f - 1) / 16][(f - 1) % 16] :
                   stack.sets[s].physical;
    }
    const uint64_t latencyBase = sampleBase + sampleSets * 33;
    if (index >= latencyBase && index < latencyBase + 8) {
        unsigned k = (index - latencyBase) / 4, f = (index - latencyBase) % 4;
        const uint64_t row[] = {hitN[k], hitTime[k], missN[k], missTime[k]};
        return row[f];
    }
    return 0;
}
}
