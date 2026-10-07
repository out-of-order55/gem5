/*
 * Independent call-conditioned region footprint instruction prefetcher.
 */
#ifndef __MEM_CACHE_PREFETCH_CALL_REGION_PREFETCHER_HH__
#define __MEM_CACHE_PREFETCH_CALL_REGION_PREFETCHER_HH__

#include <array>
#include <list>
#include <unordered_map>
#include <vector>

#include "arch/generic/mmu.hh"
#include "arch/generic/decoder.hh"
#include "cpu/base.hh"
#include "cpu/o3/dyn_inst.hh"
#include "cpu/o3/ftq.hh"
#include "mem/cache/base.hh"
#include "mem/cache/prefetch/base.hh"
#include "mem/cache/prefetch/call_region_footprint_table.hh"

namespace gem5
{

struct CallRegionPrefetcherParams;

namespace branch_prediction
{
class BPredUnit;
}

namespace prefetch
{

class CallRegionPrefetcher : public Base
{
  public:
    CallRegionPrefetcher(const CallRegionPrefetcherParams &p);

    void regProbeListeners() override;
    void notify(const CacheAccessProbeArg &acc,
                const PrefetchInfo &pfi) override;
    void notifyFill(const CacheAccessProbeArg &acc) override;
    void notifyPrefetchDropped(const PacketPtr &pkt) override;
    void notifyPrefetchIssued(const PacketPtr &pkt) override;
    PacketPtr getPacket() override;
    Tick nextPrefetchReadyTime() const override;

    void setCache(BaseCache *value) { cache = value; }

    static constexpr unsigned RegionBytes =
        CallRegionFootprintTable::RegionBytes;
    static constexpr unsigned LineBytes = CallRegionFootprintTable::LineBytes;

  private:
    struct CallFrame {
        Addr callPc = MaxAddr;
        Addr callee = MaxAddr;
    };

    struct TriggerCall {
        Addr callPc = MaxAddr;
        Addr callee = MaxAddr;
        uint64_t contextHash = 0;
        bool contextValid = false;
        o3::FTSeqNum ftn = 0;
    };

    struct BranchLine {
        std::array<uint8_t, CallRegionFootprintTable::ConditionalPositions>
            positions{};
        unsigned count = 0;
        Addr callPc = MaxAddr;
    };

    struct Miss {
        RequestPtr request;
        Addr vline = MaxAddr;
        Addr pline = MaxAddr;
        Tick refill = MaxTick;
        unsigned decodeStallCycles = 0;
        bool backendStalled = false;
        bool finalized = false;
        bool hasStallContext = false;
        Addr callPc = MaxAddr;
        Addr callee = MaxAddr;
        uint64_t contextHash = 0;
        bool contextValid = false;
    };

    struct Invocation {
        uint64_t id = 0;
        ThreadID tid = InvalidThreadID;
        o3::FTSeqNum ftn = 0;
        Addr callPc = MaxAddr;
        Addr regionBase = MaxAddr;
        uint64_t contextHash = 0;
        std::array<CallRegionFootprintTable::Slot,
                   CallRegionFootprintTable::DataSlots> slots{};
        unsigned dataIssued = 0;
        unsigned targetIssued = 0;
        unsigned totalIssued = 0;
        unsigned pendingRequests = 0;
        unsigned requestBudget = 0;
    };

    struct IssuedInfo {
        ThreadID tid = InvalidThreadID;
        bool crft = false;
        uint64_t invocation = 0;
        Addr vaddr = MaxAddr;
    };

    struct PrefetchRequest : public BaseMMU::Translation {
        PrefetchRequest(CallRegionPrefetcher &owner, Addr address,
                        ThreadID tid, o3::FTSeqNum ftn,
                        uint64_t invocation);
        CallRegionPrefetcher &owner;
        const Addr address;
        const ThreadID tid;
        const o3::FTSeqNum ftn;
        const uint64_t invocation;
        RequestPtr req;
        PacketPtr pkt = nullptr;
        Tick readyTime = MaxTick;
        bool canceled = false;

        void createPkt();
        void startTranslation();
        void finish(const Fault &, const RequestPtr &, ThreadContext *,
                    BaseMMU::Mode) override;
        void markDelayed() override {}
    };

    struct Stats : public statistics::Group {
        Stats(statistics::Group *parent);
        statistics::Scalar lookups;
        statistics::Scalar hits;
        statistics::Scalar misses;
        statistics::Scalar trainEvents;
        statistics::Scalar trainAccepted;
        statistics::Scalar dataPrefetches;
        statistics::Scalar targetPrefetches;
        statistics::Scalar btbUpdates;
        statistics::Scalar budgetDrops;
        statistics::Scalar translationRequests;
        statistics::Scalar translationSuccess;
        statistics::Scalar translationFailures;
        statistics::Scalar icacheMissesObserved;
        statistics::Scalar decodeStallEvents;
        statistics::Scalar backendStallEvents;
        statistics::Scalar commitMatches;
        statistics::Scalar contextMisses;
        statistics::Scalar phrSnapshots;
        statistics::Scalar phrMissing;
        statistics::Scalar phrLookupMisses;
        statistics::Scalar phrTraining;
        statistics::Scalar highCostCandidates;
    } stats;

    BaseCPU *cpu;
    BaseCache *cache = nullptr;
    branch_prediction::BPredUnit *fecBtbOwner;
    InstDecoder *fecBtbDecoder;
    const bool enabled;
    const bool usePhrContext;
    const bool markReqAsPrefetch;
    const bool squashPrefetches;
    const bool cacheSnoop;
    const Tick latency;
    const unsigned pfqSize;
    const unsigned tqSize;
    const unsigned dataPrefetchLimit;
    const unsigned targetPrefetchLimit;
    const unsigned requestBudgetLimit;
    const unsigned highCostCycles;
    std::unique_ptr<CallRegionFootprintTable> table;

    std::list<PrefetchRequest> pfq;
    std::list<PrefetchRequest> translationq;
    std::unordered_map<uint64_t, Invocation> invocations;
    std::unordered_map<const Request *, IssuedInfo> issued;
    std::array<std::vector<CallFrame>, o3::MaxThreads> callStacks;
    std::array<std::vector<TriggerCall>, o3::MaxThreads> triggerCalls;
    std::array<std::unordered_map<Addr, BranchLine>, o3::MaxThreads>
        branchLines;
    std::array<std::unordered_map<const Request *, Miss>, o3::MaxThreads>
        pendingMisses;
    // Fast fallback lookup by committed instruction cacheline.
    std::array<std::unordered_map<Addr, std::vector<const Request *>>,
               o3::MaxThreads> pendingMissLines;
    std::array<std::unordered_map<Addr, Addr>, o3::MaxThreads> paToVa;
    uint64_t nextInvocation = 1;

    std::vector<ProbeListenerPtr<>> listeners;
    std::vector<ProbeListenerPtr<>> cacheListeners;

    void ftqInsert(const o3::FetchTargetPtr &ft);
    void ftqSquash(const o3::FetchTargetPtr &ft);
    void commit(const o3::DynInstPtr &inst);
    void decodeStall(const RequestPtr &request);
    void backendStall(const RequestPtr &request);
    void trainMiss(Miss &miss, ThreadID tid);
    void requestCompleted(uint64_t invocation);
    void translationComplete(PrefetchRequest *request, bool failed);
    bool enqueueVirtual(Addr address, ThreadID tid, o3::FTSeqNum ftn,
                        uint64_t invocation);
    void predecodeLine(ThreadID tid, Addr vaddr, const uint8_t *data,
                       size_t size, uint64_t invocation);
};

} // namespace prefetch
} // namespace gem5

#endif // __MEM_CACHE_PREFETCH_CALL_REGION_PREFETCHER_HH__
