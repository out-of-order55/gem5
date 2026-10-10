/* Instruction prefetching from two-level call-trigger footprints. */
#ifndef __MEM_CACHE_PREFETCH_CALL_REGION_PREFETCHER_HH__
#define __MEM_CACHE_PREFETCH_CALL_REGION_PREFETCHER_HH__

#include <array>
#include <list>
#include <map>
#include <unordered_map>
#include <vector>

#include "arch/generic/decoder.hh"
#include "arch/generic/mmu.hh"
#include "cpu/base.hh"
#include "cpu/o3/dyn_inst.hh"
#include "cpu/o3/ftq.hh"
#include "mem/cache/base.hh"
#include "mem/cache/prefetch/base.hh"
#include "mem/cache/prefetch/crft_call_tracker.hh"
#include "mem/cache/prefetch/crft_request.hh"

namespace gem5
{
struct CallRegionPrefetcherParams;
namespace branch_prediction { class BPredUnit; }

namespace prefetch
{

class CallRegionPrefetcher : public Base
{
  public:
    explicit CallRegionPrefetcher(const CallRegionPrefetcherParams &p);
    void regProbeListeners() override;
    void notify(const CacheAccessProbeArg &, const PrefetchInfo &) override;
    void notifyFill(const CacheAccessProbeArg &) override;
    void notifyDemandAccess(const CacheAccessProbeArg &, bool, bool) override;
    void notifyEvict(const CacheDataUpdateProbeArg &) override;
    void notifyPrefetchDropped(const PacketPtr &) override;
    void notifyPrefetchIssued(const PacketPtr &) override;
    PacketPtr getPacket() override;
    Tick nextPrefetchReadyTime() const override;
    void setCache(BaseCache *value) { cache = value; }

    static constexpr unsigned LineBytes = CallRegionFootprintTable::LineBytes;

  private:
    using Table = CallRegionFootprintTable;
    using Owners = std::vector<CrftRequestOwner>;
    using PhysicalLine = std::pair<Addr, bool>;

    struct VirtualLine
    {
        ThreadID tid;
        Addr line;

        bool operator==(const VirtualLine &other) const
        {
            return tid == other.tid && line == other.line;
        }
    };

    struct VirtualLineHash
    {
        size_t operator()(const VirtualLine &key) const
        {
            const auto tid = static_cast<uint64_t>(key.tid);
            uint64_t value = key.line ^ (tid + 0x9e3779b97f4a7c15ULL +
                                         (key.line << 6) + (key.line >> 2));
            value ^= value >> 30;
            value *= 0xbf58476d1ce4e5b9ULL;
            value ^= value >> 27;
            value *= 0x94d049bb133111ebULL;
            return static_cast<size_t>(value ^ (value >> 31));
        }
    };

    struct PhysicalLineHash
    {
        size_t operator()(const PhysicalLine &key) const
        {
            uint64_t value = key.first ^ (key.second ? 0x9e3779b9ULL : 0);
            value ^= value >> 30;
            value *= 0xbf58476d1ce4e5b9ULL;
            value ^= value >> 27;
            value *= 0x94d049bb133111ebULL;
            return static_cast<size_t>(value ^ (value >> 31));
        }
    };

    struct Miss {
        RequestPtr request;
        Addr vline = MaxAddr;
        Tick missTick = 0;
        Tick refill = MaxTick;
        unsigned decodeStallCycles = 0;
        uint64_t ownerCallId = 0;
        Addr actualCallTarget = MaxAddr;
        Addr condAnchor = MaxAddr;
        CrftCallTracker::CallPtr trigger;
        bool timely = false;
        bool trained = false;
    };

    struct IssuedInfo {
        RequestPtr request;
        Owners owners;
        bool accepted = false;
    };

    struct PrefetchRequest : public BaseMMU::Translation {
        PrefetchRequest(CallRegionPrefetcher &, Addr, ThreadID, Owners,
                        Addr paddr = MaxAddr, bool secure = false);
        CallRegionPrefetcher &owner;
        Addr address;
        ThreadID tid;
        Owners owners;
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
        explicit Stats(statistics::Group *parent);
        statistics::Scalar lookups, hits, misses;
        statistics::Scalar trainEvents, trainAccepted;
        statistics::Scalar callTrainAccepted, condTrainAccepted;
        statistics::Scalar unusefulFeedback, confidencePenalties, staleFeedback;
        statistics::Scalar dataPrefetches, targetPrefetches, btbUpdates;
        statistics::Scalar budgetDrops;
        statistics::Scalar translationRequests, translationSuccess;
        statistics::Scalar translationFailures;
        statistics::Scalar physicalMapHits, physicalMapMisses, physicalRequests;
        statistics::Scalar icacheMissesObserved, decodeStallEvents;
        statistics::Scalar backendStallEvents, commitMatches, contextMisses;
        statistics::Scalar highCostCandidates;
        statistics::Value pendingCalls, pendingCallsPeak;
        statistics::Value pendingCallsPruned, pendingCallsSquashed;
        statistics::Value pendingCallsObserved, pendingCallsCommitted;
        statistics::Value pendingCallsCorrected, pendingCallsReset;
    } stats;

    BaseCPU *cpu;
    BaseCache *cache = nullptr;
    branch_prediction::BPredUnit *fecBtbOwner;
    InstDecoder *fecBtbDecoder;
    const bool enabled, markReqAsPrefetch, squashPrefetches, cacheSnoop;
    const bool physicalRequests;
    const Tick latency;
    const Tick estimatedServiceLatency;
    const unsigned pfqSize, tqSize, dataPrefetchLimit, targetPrefetchLimit;
    const unsigned requestBudgetLimit, highCostCycles;
    Table table;
    std::list<PrefetchRequest> pfq, translationq;
    std::unordered_map<const Request *, IssuedInfo> issued;
    std::map<PhysicalLine, Owners> resident;
    // These indexes avoid rescanning every outstanding request for each
    // candidate and translation completion. Values remain stable while a
    // request is in either list; issued requests are keyed by Request instead.
    std::unordered_map<VirtualLine, const Request *, VirtualLineHash>
        virtualIndex;
    std::unordered_map<const Request *, PrefetchRequest *> queuedRequests;
    std::unordered_map<PhysicalLine, const Request *, PhysicalLineHash>
        physicalIndex;
    std::array<std::unordered_map<Addr, PhysicalLine>, o3::MaxThreads>
        fetchVaddrToPaddr;
    std::array<CrftCallTracker, o3::MaxThreads> calls;
    std::array<std::unordered_map<const Request *, Miss>, o3::MaxThreads>
        pendingMisses;
    std::array<std::unordered_map<Addr, std::vector<const Request *>>,
               o3::MaxThreads> pendingMissLines;
    std::vector<ProbeListenerPtr<>> listeners, cacheListeners;

    void ftqInsert(const o3::FetchTargetPtr &);
    void ftqSquash(const o3::FetchTargetPtr &);
    void commit(const o3::DynInstPtr &);
    void decodeStall(const RequestPtr &);
    void backendStall(const RequestPtr &);
    void trainMiss(Miss &, ThreadID);
    void retireMiss(ThreadID, const Request *);
    void translationComplete(PrefetchRequest *, bool failed);
    bool enqueuePhysical(PrefetchRequest &);
    void indexOwners(const Request *, const Owners &);
    void removeIndexedOwners(const Request *, const Owners &);
    void mergeIndexedOwners(const Request *, Owners &, const Owners &);
    void removeSquashedOwners(const Request *, Owners &, ThreadID, uint64_t);
    void removeRequestIndexes(const Request *, const Owners &);
    PrefetchRequest *findQueuedRequest(const Request *) const;
    enum class EnqueueResult { Started, Merged, Rejected, MapMiss };
    EnqueueResult enqueueVirtual(const CrftCandidate &, ThreadID, bool allow_new);
    void predecodeLine(ThreadID, Addr, const uint8_t *, size_t);
};

} // namespace prefetch
} // namespace gem5
#endif
