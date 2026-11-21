/*
 * Copyright (c) 2026
 * All rights reserved.
 */

#ifndef __MEM_CACHE_PREFETCH_PDIP_HH__
#define __MEM_CACHE_PREFETCH_PDIP_HH__

#include <array>
#include <cstdint>
#include <deque>
#include <functional>
#include <limits>
#include <list>
#include <memory>
#include <map>
#include <mutex>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "arch/generic/mmu.hh"
#include "base/random.hh"
#include "cpu/base.hh"
#include "cpu/o3/dyn_inst_ptr.hh"
#include "cpu/o3/ftq.hh"
#include "cpu/pred/branch_type.hh"
#include "mem/cache/base.hh"
#include "mem/cache/prefetch/base.hh"
#include "mem/cache/prefetch/repeat_trigger_filter.hh"
#include "mem/cache/prefetch/pdip_stats.hh"
#include "mem/cache/prefetch/pdip_request_lifecycle.hh"
#include "mem/cache/prefetch/pdip_buffered_trigger.hh"
#include "mem/cache/prefetch/pdip_overflow_extra_table.hh"
#include "mem/cache/prefetch/phr_stability_monitor.hh"

struct sqlite3;

namespace gem5
{

struct PriorityDirectedPrefetcherParams;
namespace prefetch
{

class FecLineMonitor;
class CallCondMonitor;

/**
 * Priority-directed instruction prefetcher. The table is read from the FTQ
 * insertion path, while its training information is collected from the
 * mispredict, commit, backend-stall, and L1I miss probes.
 */
class PriorityDirectedPrefetcher : public Base
{
  public:
    typedef PriorityDirectedPrefetcherParams Params;
    PriorityDirectedPrefetcher(const Params &p);
    ~PriorityDirectedPrefetcher();

    void regProbeListeners() override;
    void resetStats() override;
    void preDumpStats() override;
    void setCache(BaseCache *_cache) { cache = _cache; }
    void setPdipWindowTracker(PdipWindowTracker *tracker) override
    {
        pdipWindowTracker = tracker;
    }
    /** Register the lower cache that retains FEC lines for EMISSARY. */
    void setFECCache(BaseCache *_cache) { fecCache = _cache; }
    PacketPtr getPacket() override;
    void startup() override;
    // MMIO byte offsets: 0 enable/apply (bits 0/1), 8 pending bytes,
    // 16 active bytes, 24 busy/error (bits 0/1); 32..48 PGO controls.
    // Bit-reverse E2DV: 56/64 pending S/W, 72/80 active S/W, 88 mapping
    // (0 stride, 1 bit-reverse). Write S, W and bytes, then apply once;
    // poll busy until clear. S/W changes in stride mode are rejected.
    uint64_t metadataControlRead(unsigned offset) const;
    void metadataControlWrite(unsigned offset, uint64_t value);
    // Simulator notification at the exact geometry-commit boundary. It adds
    // no lookup/storage behavior to the modeled prefetch table.
    void setMetadataReconfigurationCallback(std::function<void()> callback)
    { metadataReconfigurationCallback = std::move(callback); }
    // ATD receives semantic events: true=accepted training, false=prediction.
    std::function<H2dvAtdFeedbackPtr(Addr, bool)> h2dvAtdAccess;
    std::function<void(const H2dvAtdFeedbackPtr &, bool, ThreadID, Tick)>
        h2dvAtdResolve;
    std::function<void(const H2dvAtdFeedbackPtr &)> h2dvAtdSent, h2dvAtdUseful;
    std::function<void(ThreadID)> h2dvAtdFec;
    Tick nextPrefetchReadyTime() const override;
    void notify(const CacheAccessProbeArg &, const PrefetchInfo &) override {}

  private:
    friend struct PdipStats;
    static constexpr unsigned NoBtbMissDistance =
        std::numeric_limits<unsigned>::max();

    enum class TriggerCause : uint8_t {
        NoControlFlow = 0,
        LastTaken,
        Resteer,
        DirectionMispredict,
        BtbTargetMiss,
        NumCauses
    };

    enum class BtbMissDistanceBucket : uint8_t {
        Direct = 0,
        Ftq1To3,
        Ftq4To7,
        Ftq8To23,
        NumBuckets
    };

    enum class RefillLatencyBucket : uint8_t {
        NoEvidence = 0,
        Cycles0To10,
        Cycles11To20,
        Cycles21To50,
        Cycles51To100,
        Cycles101Plus,
        NumBuckets
    };

    enum class LineHistoryClass : uint8_t {
        First = 0,
        Recurrent,
        NumClasses
    };

    enum class ControlRegion : uint8_t {
        BeforeFirstCall = 0,
        CallToReturn,
        ReturnToNextCall,
        Unknown,
        NumRegions
    };

    struct CallFrame {
        uint64_t id = 0;
        uint64_t parentId = 0;
        uint64_t childInvocationInstructions = 0;
        Addr callPc = MaxAddr;
        Addr callTarget = MaxAddr;
        Addr returnPc = MaxAddr;
        Tick commitTick = MaxTick;
        uint64_t commitInst = 0;
    };

    struct ControlContext {
        ControlRegion region = ControlRegion::BeforeFirstCall;
        unsigned depth = 0;
        uint64_t currentCallFrameId = 0;
        uint64_t completedChildInvocationInstructions = 0;
        Addr currentCallPc = MaxAddr;
        Addr currentCallTarget = MaxAddr;
        Addr currentReturnPc = MaxAddr;
        Addr lastReturnInstPc = MaxAddr;
        Tick lastCallCommitTick = MaxTick;
        Tick lastReturnCommitTick = MaxTick;
        uint64_t lastCallCommitInst = 0;
        uint64_t lastReturnCommitInst = 0;
        bool valid = false;
    };

    struct TriggerMetadata {
        branch_prediction::BranchType branchType =
            branch_prediction::BranchType::NoBranch;
        int predictedTaken = -1;
        int actualTaken = -1;
        int primaryBtbHit = -1;
        int primaryBtbValid = -1;
        int victimBtbHit = -1;
        int victimBtbValid = -1;
    };

    struct Target {
        // Signed displacement between trigger and target virtual lines. The
        // lookup trigger supplies the source line during decode.
        Addr address = 0;
        // Two bits are reserved in the EIP-style destination payload.  PDIP
        // uses this to retain the two most reliable bases at issue time.
        uint8_t confidence = 0;
        // The base line is always prefetched. Bit n denotes the (n + 1)th
        // following line, as in the four-bit mask in the PDIP paper.
        uint64_t mask = 0;
    };
    struct EntryMeasurement {
        PdipMetadataKey metadataKey;
        uint32_t generation = 0;
        uint64_t statsEpoch = 0;
        bool used = false;
        uint64_t demandUsedPrefetches = 0;
        uint64_t timelyUsefulPrefetches = 0;
    };
    using EntryMeasurementPtr = std::shared_ptr<EntryMeasurement>;
    struct Entry {
        // 37-bit identity for a 32-set local table and canonical 48-bit VA.
        // Full source copies below support simulator callbacks/measurement.
        uint64_t localFullTag = 0;
        unsigned pgoWay = UINT32_MAX;
        PdipMetadataKey metadataKey;
        uint32_t generation = 0;
        bool sourceResident = false;
        bool dirty = false;
        bool valid = false;
        Addr trigger = 0;
        Addr tag = 0;
        uint8_t triggerPosition = 0;
        // A one-bit NRU replacement marker, matching the paper's one bit of
        // replacement state per way (rather than a software-sized LRU time).
        bool nru = false;
        unsigned eventCount = 0;
        // Common delta width, or shared anchor width in shared-base mode.
        // Targets remain full sign-extended trigger-relative deltas in memory;
        // shared offsets are formed only at serialization.
        uint8_t targetEncodingBits = 0;
        EntryMeasurementPtr measurement;
        std::vector<Target> targets;
    };
    struct ReplacementVictim {
        uint64_t epoch = 0;
        unsigned eventCount = 0;
        unsigned targetCount = 0;
        bool reused = false;
        bool reinserted = false;
    };
    struct FecCorrelation {
        Addr trigger = 0;
        Addr target = 0;

        bool operator==(const FecCorrelation &other) const
        {
            return trigger == other.trigger && target == other.target;
        }
    };
    struct FecCorrelationHash {
        size_t operator()(const FecCorrelation &correlation) const
        {
            const size_t trigger_hash = std::hash<Addr>{}(correlation.trigger);
            const size_t target_hash = std::hash<Addr>{}(correlation.target);
            return trigger_hash ^ (target_hash + 0x9e3779b9U +
                                   (trigger_hash << 6) + (trigger_hash >> 2));
        }
    };
    struct CoarseEvidence {
        RequestPtr lineRequest;
        const char *cause = "unknown_or_overlap";
        const char *blocking = "l1i_miss";
        const char *l1i = "resident_unknown";
        const char *prefetch = "prefetch_state_unknown";
        const char *itlb = "itlb_state_unknown";
        const char *service = "refill_unobserved";
        const char *confidence = "insufficient_evidence";
        const char *controlMode = "none";
        const char *prefetchSource = "none";
        Tick redirectTick = MaxTick;
        Addr redirectPc = MaxAddr;
        Addr redirectTarget = MaxAddr;
        Tick lineFillTick = MaxTick;
        Tick lineRemovalTick = MaxTick;
        Tick prefetchIssueTick = MaxTick;
        Tick prefetchArrivalTick = MaxTick;
        Tick prefetchUseTick = MaxTick;
        Tick prefetchRemovalTick = MaxTick;
        Tick translationStart = MaxTick;
        Tick translationEnd = MaxTick;
        Tick itlbEvictionTick = MaxTick;
        Tick firstItlbDecodeStallTick = MaxTick;
        uint64_t itlbDecodeStallCycles = 0;
        bool opportunity = false;
    };
    // Retain redirect branch events until their training window closes.
    struct BufferedPdipTrigger {
        PdipMetadataKey metadataKey;
        Addr trigger = MaxAddr;
        Addr triggerPaddr = MaxAddr;
        TriggerCause cause = TriggerCause::NoControlFlow;
        TriggerMetadata triggerMetadata;
        uint8_t cfiType = 0;
        Addr predictedSuccessor = MaxAddr;
        Addr previousCfi1 = MaxAddr;
        Addr previousCfi2 = MaxAddr;
        uint64_t pathHash = 0;
        o3::FTSeqNum ftn = 0;
        ThreadID tid = InvalidThreadID;
        uint64_t branchSeq = 0;
        Tick redirectTick = MaxTick;
        // The event becomes eligible only after the redirecting branch
        // commits. Source FTQ lookup timing is diagnostic and is not an
        // admission requirement for committed resteer training.
        Tick commitTick = MaxTick;
        Tick lookupTick = MaxTick;
        // Source branch key. The associated FTQ query is retained for
        // diagnostics; committed resteer admission does not depend on it.
        Addr tableKey = MaxAddr;
        bool resteerPath = false;
        bool squashed = false;
    };
    struct ResidencyEvidence {
        Tick fill = MaxTick;
        Tick removal = MaxTick;
        bool eviction = false;
        bool firstObservedMiss = false;
        // Most recent *accepted* FDIP or PDIP request, never an opportunity.
        Tick issue = MaxTick;
        Tick arrival = MaxTick;
        Tick use = MaxTick;
        Tick prefetchRemoval = MaxTick;
        const char *source = "none";
    };
    struct RedirectEvidence {
        Tick tick = MaxTick;
        Addr pc = MaxAddr;
        Addr target = MaxAddr;
        const char *mode = "none";
        bool consumed = false;
    };
    std::unordered_map<Addr, ResidencyEvidence> coarseLineHistory;
    std::unique_ptr<FecLineMonitor> lineMonitor;
    std::unique_ptr<CallCondMonitor> callCondMonitor;
    std::unique_ptr<PhrStabilityMonitor> phrStabilityMonitor;
    std::array<RedirectEvidence, o3::MaxThreads> coarseRedirects;
    struct FTQState;
    CoarseEvidence snapshotCoarseEvidence(const RequestPtr &req,
                                          const FTQState *state);
    struct MissState {
        RequestPtr request;
        Tick statsEpoch = 0;
        ThreadID tid = InvalidThreadID;
        Addr pc = MaxAddr;
        Addr address = MaxAddr;
        Tick missTick = MaxTick;
        Tick refillTick = MaxTick;
        // Decode starvation is charged only while this demand miss is the
        // request blocking the O3 fetch stage.
        bool backendStalled = false;
        unsigned decodeStallCycles = 0;
        Tick firstDecodeStallTick = MaxTick;
        Tick lastDecodeStallTick = 0;
        uint64_t stallCommitInst = 0;
        ControlContext demandControl;
        ControlContext stallControl;
        bool hasStallControl = false;
        bool bufferedTriggerValid = false;
        bool bufferedTriggerSelectionDone = false;
        bool bufferedTriggerTimely = false;
        std::shared_ptr<BufferedPdipTrigger> bufferedTrigger;
        bool finalized = false;
        CoarseEvidence coarse;
    };
    struct PassiveFecEvent {
        uint64_t epoch;
        Tick tick;
        Addr physicalLine;
        Addr trigger;
        Addr targetPc;
        unsigned cause;
        bool timelySelected;
        uint64_t stallCycles;
        bool backendStalled;
        bool highCost;
        bool validTrigger;
        bool trainingEligible;
        bool sampled;
        bool trained;
        Tick ftqInsertTick;
        Tick missTick;
        Tick refillTick;
        Addr predictedTarget;
        Addr secondTarget;
        uint8_t cfiType;
        Addr predictedSuccessor;
        Addr previousCfi1;
        Addr previousCfi2;
        uint64_t pathHash;
        uint8_t triggerBranchType;
        int triggerPredictedTaken;
        int triggerActualTaken;
        int triggerPrimaryBtbHit;
        int triggerPrimaryBtbValid;
        int triggerVictimBtbHit;
        int triggerVictimBtbValid;
        int64_t missServiceCycles;
        uint8_t refillLatencyBucket;
        uint8_t lineHistoryClass;
        uint8_t controlRegion;
        uint64_t callFrameId;
        unsigned callDepthAtStall;
        Addr callPcAtStall;
        Addr callTargetAtStall;
        Addr returnPcAtStall;
        Addr returnInstPcAtStall;
        Tick callCommitTick;
        Tick returnCommitTick;
        uint64_t callCommitInst;
        uint64_t stallCommitInst;
        uint64_t finalizeCommitInst;
        Tick stallTick;
        int64_t callToStallInstructions;
        int64_t callToStallExclusiveInstructions;
        int64_t callToStallCycles;
        int64_t callToFinalizeInstructions;
        int64_t callToFinalizeCycles;
        CoarseEvidence coarse;
    };
    struct EventTrigger {
        PdipMetadataKey metadataKey;
        Addr pc = MaxAddr;
        Addr key = MaxAddr;
        Addr paddr = MaxAddr;
        Addr sourceLookupKey = MaxAddr;
        Tick sourceLookupTick = MaxTick;
        Tick eventTick = MaxTick;
        o3::FTSeqNum sourceFtn = 0;
        ThreadID tid = InvalidThreadID;
        uint64_t branchSeq = 0;
        TriggerCause cause = TriggerCause::NoControlFlow;
        TriggerMetadata metadata;
        bool squashed = false;
        bool resteerPath = false;
    };
    struct FTQState {
        PdipMetadataKey metadataKey;
        std::shared_ptr<bool> metadataSquashed;
        bool metadataDirect = false;
        PhrStabilityMonitor::Snapshot phrSnapshot;
        // In debug mode a single-miss snapshot lives on the actual Request.
        // These weak links only invalidate context when its FTQ is squashed.
        bool requestOwned = false;
        std::vector<std::weak_ptr<FTQState>> requestContexts;
        o3::FTSeqNum ftn = 0;
        Addr start = 0;
        Addr end = 0;
        Addr startPc = MaxAddr;
        Addr endPc = MaxAddr;
        bool branchExitLookup = false;
        Addr tableLookupKey = MaxAddr;
        std::shared_ptr<EventTrigger> eventTrigger;
        Addr trigger = MaxAddr;
        Addr triggerPaddr = MaxAddr;
        ThreadID tid = InvalidThreadID;
        bool resteerPath = false;
        TriggerCause cause = TriggerCause::NoControlFlow;
        Tick insertTick = MaxTick;
        Addr predictedTarget = MaxAddr;
        Addr secondTarget = MaxAddr;
        uint8_t cfiType = 0;
        Addr predictedSuccessor = MaxAddr;
        Addr previousCfi1 = MaxAddr;
        Addr previousCfi2 = MaxAddr;
        uint64_t pathHash = 0;
        TriggerMetadata triggerMetadata;
        std::shared_ptr<BufferedPdipTrigger> redirectTrigger;
        RedirectEvidence redirect;
        // FTQ distance from the BTB-miss resteer. NoBtbMissDistance denotes a
        // non-BTB-miss FTQ, so it must not contribute to this breakdown.
        unsigned btbMissDistance = NoBtbMissDistance;
        std::vector<MissState> misses;
    };
    Tick requestStatsEpoch = 0;
    struct PrefetchRequest : public BaseMMU::Translation {
        PrefetchRequest(PriorityDirectedPrefetcher &owner, Addr addr,
                        Addr trigger, Addr originTarget, ThreadID requestTid,
                        o3::FTSeqNum ftn, uint8_t targetOffset,
                        bool btbMissTrigger, uint64_t windowToken,
                        EntryMeasurementPtr entryMeasurement,
                        const FTQState *sourceState,
                        PdipOverflowExtraTable::Token extraToken);
        PriorityDirectedPrefetcher &owner;
        const Addr addr;
        const FecCorrelation correlation;
        const ThreadID tid;
        const o3::FTSeqNum ftn;
        const uint8_t targetOffset;
        const bool btbMissTrigger;
        const bool resteerPath;
        const EntryMeasurementPtr entryMeasurement;
        const PdipOverflowExtraTable::Token extraToken;
        uint64_t windowToken;
        const Addr repeatTriggerLine;
        const uint64_t repeatTriggerEpoch;
        RequestPtr req;
        PacketPtr pkt = nullptr;
        Tick readyTime = MaxTick;
        bool canceled = false;
        void createPkt();
        void startTranslation();
        void finish(const Fault &fault, const RequestPtr &req,
                    ThreadContext *tc, BaseMMU::Mode mode) override;
        void markDelayed() override {}
    };

    void notifyFTQInsert(const o3::FetchTargetPtr &ft);
    bool usesCanonicalFecLifecycle() const;
    std::shared_ptr<EventTrigger> makeEventTrigger(
        const o3::DynInstPtr &inst, TriggerCause cause, bool resteer);
    void debugKeySemantics(const char *action, const FTQState &state,
                           Addr key, Addr target = MaxAddr,
                           bool eligible = false, bool sampled = false,
                           bool trained = false);
    void notifyFTQRemove(const o3::FetchTargetPtr &ft);
    void notifyFTQSquash(const o3::FetchTargetPtr &ft);
    void notifyCacheMiss(const CacheAccessProbeArg &arg);
    void notifyCacheHit(const CacheAccessProbeArg &arg);
    void notifyDemandAccess(const CacheAccessProbeArg &arg, bool miss,
                            bool prefetched) override;
    void notifyFill(const CacheAccessProbeArg &arg) override;
    void notifyEvict(const CacheDataUpdateProbeArg &arg) override;
    void notifyPrefetchDropped(const PacketPtr &pkt) override;
    void notifyPrefetchIssued(const PacketPtr &pkt) override;
    void notifyDecodeIcacheStall(const RequestPtr &req);
    void notifyMispredict(const o3::DynInstPtr &inst);
    void notifyFetchRedirect(
        const std::pair<o3::DynInstPtr, Addr> &redirect);
    void notifyFetchSquash(const std::pair<ThreadID, uint64_t> &squash);
    void notifyFetch(const o3::DynInstPtr &inst);
    void notifyCommit(const o3::DynInstPtr &inst);
    void updateControlContext(const o3::DynInstPtr &inst);
    ControlContext controlContext(ThreadID tid) const;
    void debugCallFrameOpen(ThreadID tid, const CallFrame &frame);
    void debugCallFrameClose(ThreadID tid, const CallFrame &frame,
                              Addr return_inst_pc, Tick return_tick,
                              uint64_t return_commit_inst,
                              uint64_t inclusive_instructions,
                              uint64_t exclusive_instructions);
    static const char *controlRegionName(ControlRegion region);
    void rollFecEpoch();
    void notifyBackendStall(const RequestPtr &req);

    void finalizeFEC(FTQState &state, Addr retiredPC,
                     const RequestPtr &retiredRequest = nullptr);
    TriggerCause classifyMispredict(const o3::DynInstPtr &inst) const;
    void retirePendingMiss(Addr pc);
    void discardPendingMisses(const FTQState &state);
    FTQState *findFTQ(Addr pc, ThreadID tid);
    FTQState *findFTQByNum(o3::FTSeqNum ftn, ThreadID tid);
    void retireOldFTQs();
    bool selectBufferedTrigger(ThreadID tid, const MissState &miss,
                               std::shared_ptr<BufferedPdipTrigger> &selected,
                               bool &timely);
    void resolveBufferedTrigger(MissState &miss);
    void issueTargets(Addr trigger, ThreadID tid, o3::FTSeqNum ftn);
    void issueOverflowExtraTargets(const PdipMetadataKey &key, Addr trigger,
                                   ThreadID tid, o3::FTSeqNum ftn,
                                   const FTQState *sourceState);
    void issueEntryTargets(Entry &entry, Addr trigger, ThreadID tid,
                           o3::FTSeqNum ftn,
                           const FTQState *sourceState = nullptr,
                           const H2dvAtdFeedbackPtr &atd = {});
    bool enqueue(Addr address, Addr trigger, Addr originTarget, ThreadID tid,
                 o3::FTSeqNum ftn, uint8_t targetOffset,
                 uint64_t windowToken,
                 const EntryMeasurementPtr &entryMeasurement,
                 const FTQState *sourceState = nullptr,
                 PdipOverflowExtraTable::Token extraToken = {},
                 unsigned pgoWay = UINT32_MAX,
                 const H2dvAtdFeedbackPtr &atd = {});
    EntryMeasurementPtr createEntryMeasurement();
    void closePdipWindow(uint64_t windowToken);
    void closePdipLineWindows(Addr line);
    bool train(Addr trigger, Addr target, bool *sampled = nullptr,
               Addr targetPhysicalLine = MaxAddr, bool selectedAlready = false);
    void translationComplete(PrefetchRequest *request, bool failed);
    void recordFinalizedFec(const FTQState &state, const MissState &miss,
                            size_t cause, LineHistoryClass lineHistoryClass,
                            const ControlContext &eventControl);
    LineHistoryClass prepareFecObservation(MissState &miss);
    void recordFecEvent(const FTQState &state, const MissState &miss,
                        LineHistoryClass lineHistoryClass, Addr trigger,
                        bool validTrigger, bool trainingEligible,
                        bool sampled, bool trained);
    void recordHighCostFec(const FTQState &state, const MissState &miss);
    void recordBtbTargetMiss(const o3::DynInstPtr &inst);
    void recordObservedRedirect(const std::pair<o3::DynInstPtr, Addr> &redirect);
    void recordPrefetchedBranchCommit(const o3::DynInstPtr &inst);
    void recordTrainingReinsertion(Addr trigger, Addr target, Addr physical);
    void recordTrainingReplacement(const Entry &victim, Addr target,
                                   Addr physical);
    void recordTrainingAllocation(Addr trigger, Addr target, Addr physical,
                                  bool selected);
    void recordTrainingTarget(const Entry &entry, Addr trigger, Addr target,
                              Addr physical, bool inserted);
    void recordLookupReuse(Addr trigger);
    EntryMeasurementPtr recordEntryLookup(Entry &entry, Addr trigger);
    void recordFecLineObservation(Addr target);
    void recordCorrelationObservation(Addr trigger, Addr target);
    void recordActivePhysicalObservation(Addr trigger, Addr targetLine);
    void recordCorrelationOutcome(const FecCorrelation &correlation,
                                  unsigned outcome);
    Addr targetAddress(const Entry &entry, const Target &target,
                       Addr trigger) const;
    Addr lookupKey(const FTQState &state, Addr baselineLookup) const;
    Addr eventTrainingKey(const FTQState &state) const;
    Addr trainingKey(const FTQState &state, Addr baselineTrigger,
                     const BufferedPdipTrigger *buffered = nullptr) const;
    unsigned targetEncodingWidth(Addr source, Addr target) const;
    unsigned targetCapacity(unsigned code_bits) const;
    void recordOverflowExtraTarget(Addr trigger, Addr target,
                                   Addr targetPhysicalLine);
    void recordOverflowExtraFetch(const o3::DynInstPtr &inst);
    void recordTargetAddressOverflow(bool vaPayload, Addr trigger, Addr target,
                                    Addr physicalLine, int selected);
    uint8_t maxTargetConfidence() const;
    void updateTargetConfidence(const FecCorrelation &correlation, int delta,
        const EntryMeasurementPtr &measurement);
    void enforceTargetEncodingCapacity(Entry &entry);
    void recordGlobalTargetState(const Entry &entry);
    void setTargetEncodingWidth(Entry &entry, unsigned code_bits);
    void recomputeTargetEncodingWidth(Entry &entry);
    void clearTargets(Entry &entry);
    MissState *findDecodeStallMiss(const RequestPtr &req);
    Entry *find(Addr trigger);
    size_t setIndex(Addr trigger) const;
    Addr tag(Addr trigger) const;
    uint8_t triggerPosition(Addr trigger) const;
    bool sample(unsigned probability);
    bool promoteFEC();
    void initDebugDb();
    void closeDebugDb();
    void debugTriggerEvent(const char *action, Addr trigger);
    void debugActiveLifecycleEvent(
        const char *action, Addr trigger, Addr target,
        Addr targetPhysicalLine = MaxAddr, bool sampled = false,
        bool trained = false, bool rowAllocated = false,
        bool targetInserted = false, bool targetUpdated = false,
        bool lookupBeforeEviction = false, bool replacement = false,
        bool reuse = false, bool reinsert = false, int useful = -1,
        int late = -1, int unused = -1, int timely = -1,
        Tick firstLookupTick = MaxTick);
    void debugPassiveFecEvent(Addr line, Addr trigger, Addr target_pc,
                              unsigned cause, bool timely_selected,
                              uint64_t stall_cycles, bool backend_stalled,
                              bool high_cost, bool valid_trigger,
                              bool training_eligible, bool sampled,
                              bool trained, Tick ftq_insert_tick,
                              Tick miss_tick, Tick refill_tick,
                              Addr predicted_target, Addr second_target,
                              uint8_t cfi_type, Addr predicted_successor,
                              Addr previous_cfi1, Addr previous_cfi2,
                              uint64_t path_hash,
                              const TriggerMetadata &trigger_metadata,
                              uint8_t line_history_class,
                              const ControlContext &control_context,
                              Tick stall_tick, uint64_t stall_commit_inst,
                              uint64_t finalize_commit_inst,
                              int64_t call_to_stall_instructions,
                              int64_t call_to_stall_exclusive_instructions,
                              int64_t call_to_stall_cycles,
                              int64_t call_to_finalize_instructions,
        int64_t call_to_finalize_cycles,
        const CoarseEvidence &coarse);
    void debugPdipPrefetchBranchEvent(const o3::DynInstPtr &inst,
                                      const char *branch_type,
                                      const char *mispredict_cause,
                                      bool mispredict);
    void flushPassiveFecEvents();
    void recordSampledPair(ThreadID tid, Addr trigger, Addr target);

    std::vector<ProbeListenerPtr<>> listeners;
    BaseCPU *cpu;
    BaseCache *cache;
    BaseCache *fecCache;
    PdipWindowTracker *pdipWindowTracker = nullptr;
    const bool enabled;
    const bool monitorOnly;
    const unsigned tableSets;
    const unsigned tableAssoc;
    // Virtualization keeps baseline PDIP's logical 512-set key/tag domain;
    // tableSets/tableAssoc describe only the resident L1 metadata cache.
    const unsigned keyTableSets;
    const unsigned tagBits;
    const bool useTriggerPosition;
    const std::string pdipKeyMode;
    const bool eventTriggerTraining;
    const unsigned targetAddressBits;
    const unsigned targetsPerEntry;
    const bool bufferedTriggerTraining;
    const unsigned bufferedTriggerEntries;
    const Tick bufferedTriggerQueueMargin;
    const unsigned targetMaskBits;
    // Every target is a VA. Encoding selects fixed34 or variable signed-displacement payload.
    const bool sourceRelativeTargetEncoding;
    const bool sharedBaseTargetEncoding;
    const unsigned targetEncodingPayloadBits;
    const unsigned targetEncodingConfidenceBits;
    const bool targetEncodingUsefulnessFeedback;
    const bool targetEncodingIssueAll;
    const std::string rowReplacement;
    const std::string pdipDebugDb;
    const bool branchEventsOnly;
    const bool sampledPairsOnly;
    const bool callCondMonitorEnabled;
    const unsigned trainingProbability;
    const unsigned minFreeMSHRs;
    const unsigned highCostCycles;
    const unsigned fecPromotionDenominator;
    const bool requireBackendStall;
    const bool ignoreReturns;
    const bool markReqAsPrefetch;
    const bool squashPrefetches;
    const bool repeatTriggerFilterEnabled;
    RepeatTriggerFilter repeatTriggerFilter;
    const bool cacheSnoop;
    const Tick latency;
    const unsigned pfqSize;
    const unsigned tqSize;
    Random::RandomPtr rng;
    std::vector<std::vector<Entry>> table;
    const bool sourceVirtualization;
    const bool pgoEnabled;
    unsigned pgoSamples, pgoSeed;
    std::vector<unsigned> pgoBytes, pgoWays;
    uint64_t pgoReadIndex = 0;
    struct PgoUseEvidence : Extension<Request, PgoUseEvidence> {
        RequestorID owner = Request::invldRequestorId;
        unsigned set = 0, way = 0, service = 2;
        Tick epoch = 0;
        std::shared_ptr<bool> consumed = std::make_shared<bool>(false);
        std::unique_ptr<ExtensionBase> clone() const override
        { return std::make_unique<PgoUseEvidence>(*this); }
    };
    void recordPgoCommit(const o3::DynInstPtr &inst);
    PdipOverflowExtraTable overflowExtraTable;
    unsigned overflowExtraUsefulAtReset = 0;
    // Cache-hit attribution travels with the exact demand byte-source Request.
    // Clone shares consumption state: macro/micro-ops and Request copies cannot
    // reward the same accepted prefetch twice.
    struct ExtraUseEvidence : Extension<Request, ExtraUseEvidence> {
        RequestorID owner = Request::invldRequestorId;
        PdipOverflowExtraTable::Token token;
        std::shared_ptr<bool> consumed = std::make_shared<bool>(false);
        std::unique_ptr<ExtensionBase> clone() const override
        { return std::make_unique<ExtraUseEvidence>(*this); }
    };
    unsigned pendingBackingSize;
    const bool e2dvEnabled;
    unsigned e2dvSets;
    unsigned e2dvWays;
    const bool e2dvSharedTail;
    const bool e2dvBitReverse;
    const bool e2dvLazyClaim;
    unsigned pendingE2dvSets;
    unsigned pendingE2dvWays;
    unsigned activeBackingSize = 0;
    bool metadataEnabled = true;
    bool metadataReconfiguring = false;
    bool metadataConfigError = false;
    bool metadataSizeError = false;
    PdipMetadataKey metadataOperationKey;
    bool metadataReplay = false;
    // A zero-byte bit-reverse backing keeps the existing local table active.
    bool localMetadataOnly() const
    { return e2dvBitReverse && tableSets && !activeBackingSize && !metadataReconfiguring; }
    // Present only while replaying one completed L2 read's updates. This is
    // never searchable by a later FTQ lookup and is not a resident table way.
    std::optional<Entry> metadataUpdateEntry;
    uint32_t metadataGeneration = 0;
    Entry *findMetadata(const PdipMetadataKey &key);
    Entry *allocateMetadata(const PdipMetadataKey &key);
    PdipMetadataKey metadataKey(Addr source, ThreadID tid) const;
    PdipMetadataRecord packMetadata(const Entry &entry) const;
    void unpackMetadata(Entry &entry, const PdipMetadataRecord &record);
    void writebackMetadata(Entry &entry, unsigned local_set);
    void restoreMetadata(const PdipMetadataKey &key,
        std::function<void()> callback = {},
        std::function<void(const Entry *)> lookup = {},
        bool allocate_on_miss = false);
    struct MetadataUpdate {
        PdipMetadataKey key;
        std::function<void()> callback;
        bool allocateOnMiss = false;
    };
    void deferMetadataUpdate(MetadataUpdate update);
    void deliverMetadataUpdate(MetadataUpdate update, bool miss);
    void completeDirectMetadataRead(const PdipMetadataKey &key,
        PdipMetadataResult result, std::vector<MetadataUpdate> callbacks,
        std::vector<std::function<void(const Entry *)>> lookups);
    void invalidateMetadataMiss(const PdipMetadataKey &key);
    void rememberMetadataMiss(const PdipMetadataKey &key, uint64_t epoch);
    void sourceMetadataFill(const RequestPtr &req, Addr physical);
    void serviceMetadata();
    std::function<void()> metadataReconfigurationCallback;
    struct MetadataPending {
        bool submitted = false;
        Tick started = 0;
        uint64_t missEpoch = 0;
        std::vector<MetadataUpdate> callbacks;
        std::vector<std::function<void(const Entry *)>> lookups;
    };
    struct MetadataWriteback {
        PdipMetadataRecord record;
        uint64_t version = 0;
        bool submitted = false;
    };
    std::map<PdipMetadataKey, MetadataPending> metadataPending;
    std::map<std::pair<ThreadID, o3::FTSeqNum>, std::weak_ptr<bool>>
        metadataLookupSquashes;
    std::map<PdipMetadataKey, MetadataWriteback> metadataWritebacks;
    std::map<PdipMetadataKey, Addr> metadataResidencies;
    // Simulator replay storage for selected updates, not an additional
    // metadata-table way or an increase to the 64-key hardware read queue.
    // Retain immutable callbacks until admission/allocation succeeds.
    std::deque<MetadataUpdate> metadataRetries;
    uint64_t metadataRetryStart = 0, metadataRetryAdds = 0, metadataRetryTakes = 0;
    std::map<PdipMetadataKey, uint64_t> metadataMisses;
    uint64_t metadataMissAge = 0, metadataMissEpoch = 0;
    uint64_t metadataWriteVersion = 0;
    EventFunctionWrapper metadataServiceEvent{
        [this] { serviceMetadata(); }, name() + ".metadataService"};
    void scheduleMetadata();
    PdipVirtualStats virtualStats{this};
    sqlite3 *debugDb = nullptr;
    std::mutex passiveEventMutex;
    std::vector<PassiveFecEvent> passiveFecEvents;
    std::unordered_map<Addr, std::unordered_map<Addr, uint64_t>>
        passiveTargetHistory;
    std::unordered_map<Addr, ReplacementVictim> replacementShadow;
    std::unordered_map<Addr, uint64_t> insertionShadow;
    // The following exact maps are observation-only admission oracles. They
    // never affect predictor lookup, training, replacement, or issuance.
    static constexpr size_t AdmissionCountBuckets = 6;
    static constexpr size_t AdmissionGapBuckets = 8;
    static constexpr size_t LifetimeGapBuckets = 6;
    static constexpr size_t AdmissionOutcomeBuckets = 3;
    struct AdmissionHistory {
        uint64_t events = 0;
        uint64_t lastEpoch = 0;
        bool seen = false;
        std::array<uint64_t, AdmissionGapBuckets> gaps{};
        std::array<uint64_t, AdmissionOutcomeBuckets> outcomes{};
    };
    std::unordered_map<Addr, AdmissionHistory> admissionLineHistory;
    std::array<uint64_t, 5> globalTargetCountHistogram{};
    std::array<uint64_t, 20> globalConfidenceByTargetCountHistogram{};
    std::unordered_map<FecCorrelation, AdmissionHistory,
                       FecCorrelationHash> admissionCorrelationHistory;
    std::unordered_map<FecCorrelation, AdmissionHistory,
                       FecCorrelationHash> activePhysicalCorrelationHistory;
    std::unordered_map<Addr, AdmissionHistory> activePhysicalLineHistory;
    std::unordered_map<Addr, std::unordered_set<Addr>> admissionTargetTriggers;
    // Entries remain here only until their first predictor lookup or eviction.
    std::unordered_map<Addr, uint64_t> admissionPendingFirstLookup;
    std::unordered_map<Addr, Tick> activeFirstLookupTick;
    std::array<Addr, o3::MaxThreads> previousCfi1;
    std::array<Addr, o3::MaxThreads> previousCfi2;
    std::array<uint64_t, o3::MaxThreads> contextPathHash;
    std::unordered_map<o3::FTSeqNum, FTQState> ftqs;
    // FTQ entries leave the queue before every instruction in the block
    // retires. Keep their metadata until commit makes the FEC decision.
    std::deque<FTQState> recentFtqs;
    std::unordered_map<o3::FTSeqNum, FTQState *> recentFtqIndex;
    static constexpr size_t RecentFTQWindow = 128;
    BufferedRedirectHistory<BufferedPdipTrigger> bufferedTriggerHistory;
    // Candidates remain speculative until their instruction commits. Keep
    // pending entries separate so squashed redirects/calls never train PDIP.
    std::array<std::unordered_map<uint64_t,
                                 std::shared_ptr<BufferedPdipTrigger>>,
               o3::MaxThreads> pendingBufferedTriggers;
    std::array<std::shared_ptr<BufferedPdipTrigger>, o3::MaxThreads>
        currentRedirectTriggers;
    // Only instructions on these lines can finalize an FEC.  This keeps the
    // commit probe from scanning every live and recently consumed FTQ entry.
    std::unordered_map<Addr, unsigned> pendingMissBlocks;
    bool lastCommitFTQValid = false;
    o3::FTSeqNum lastCommitFTN = 0;
    Addr lastCommitStart = 0;
    Addr lastCommitEnd = 0;
    ThreadID lastCommitTid = InvalidThreadID;
    std::array<Addr, o3::MaxThreads> resteerTriggers;
    std::array<Addr, o3::MaxThreads> resteerTriggerPaddrs;
    std::array<unsigned, o3::MaxThreads> resteerWindows;
    std::array<TriggerCause, o3::MaxThreads> resteerCauses;
    std::array<TriggerMetadata, o3::MaxThreads> resteerMetadata;
    std::array<unsigned, o3::MaxThreads> resteerFtqDistances;
    std::array<Addr, o3::MaxThreads> lastTakenBranches;
    std::array<Addr, o3::MaxThreads> lastTakenBranchPaddrs;
    std::array<TriggerMetadata, o3::MaxThreads> lastTakenMetadata;
    std::array<std::shared_ptr<EventTrigger>, o3::MaxThreads> lastTakenEvents;
    std::array<std::shared_ptr<EventTrigger>, o3::MaxThreads> redirectEvents;
    // Weak entries also invalidate events retained by consumed FTQs/Requests.
    BufferedRedirectHistory<EventTrigger> eventTriggerHistory;
    std::array<uint64_t, o3::MaxThreads> lastMispredictSeq;
    std::array<bool, o3::MaxThreads> haveMispredictSeq;
    std::array<std::vector<CallFrame>, o3::MaxThreads> callStacks;
    std::array<ControlContext, o3::MaxThreads> controlContexts;
    std::array<uint64_t, o3::MaxThreads> committedInsts;
    uint64_t nextCallFrameId = 1;
    // Virtual-to-physical instruction-line translations observed at the L1I.
    std::array<std::unordered_map<Addr, Addr>, o3::MaxThreads>
        fetchPcToPaddr;
    struct PrefetchedLineInfo {
        RequestPtr request;
        ThreadID tid = InvalidThreadID;
        uint64_t residencyId = 0;
        Addr physicalLine = MaxAddr;
        uint8_t targetOffset = 0;
        Tick issueTick = MaxTick;
        Tick fillTick = MaxTick;
        bool btbMissTrigger = false;
        bool btbMissSeen = false;
        bool usefulSeen = false;
        bool lateSeen = false;
        bool countOutcomes = true;
        FecCorrelation correlation;
        EntryMeasurementPtr entryMeasurement;
        PdipOverflowExtraTable::Token extraToken;
    };
    // Resident L1I lines filled by this PDIP instance. Entries are removed
    // on eviction. The trigger bit preserves whether the request was issued
    // from the BtbTargetMiss FEC-resteer path.
    std::unordered_map<Addr, PrefetchedLineInfo> pdipPrefetchedLines;
    std::unordered_map<Addr, PrefetchedLineInfo> pdipIssuedLines;
    uint64_t nextPdipResidencyId = 1;
    using RequestLifecycle = PdipRequestLifecycle<PrefetchedLineInfo>;
    RequestLifecycle requestLifecycle;
    uint64_t tableEntryStatsEpoch = 1;
    void recordRequestOutcomes(const std::vector<RequestLifecycle::Event> &events);
    std::unordered_map<Addr, std::vector<uint64_t>> pdipWindowTokensByLine;
    std::unordered_map<const Request *, std::pair<Addr, uint64_t>>
        pdipWindowIssuedRequests;
    // Resident lines that PDIP selected but did not enqueue because the line
    // was already in L1I. The bool records the first BTB miss per residency.
    std::unordered_map<Addr, bool> pdipIcacheHitLines;
    enum class BtbRecoveryCohort : uint8_t {
        Other,
        PdipIcacheHit,
        PdipPrefetchFill
    };
    struct PendingBtbRecovery {
        Tick start = 0;
        BtbRecoveryCohort cohort = BtbRecoveryCohort::Other;
    };
    std::array<std::vector<PendingBtbRecovery>, o3::MaxThreads>
        pendingBtbRecoveries;
    struct PendingBtbTargetFetch {
        Tick start = 0;
        Addr target = MaxAddr;
        InstSeqNum branchSeq = 0;
        BtbRecoveryCohort cohort = BtbRecoveryCohort::Other;
        bool redirected = false;
    };
    std::array<std::vector<PendingBtbTargetFetch>, o3::MaxThreads>
        pendingBtbTargetFetches;
    static constexpr uint64_t FecEpochCommits = 10000;
    uint64_t fecEpochCommits = 0;
    uint64_t fecEpochIndex = 0;
    std::unordered_set<Addr> fecEpochSeen;
    std::unordered_set<Addr> fecEpochLines;
    std::unordered_set<Addr> prevFecEpochSeen;
    std::unordered_set<Addr> prevFecEpochLines;
    struct FecLineHistory {
        uint64_t fecEvents = 0;
        uint32_t seenEpochs = 0;
        uint32_t fecEpochs = 0;
        uint32_t transitions = 0;
        uint32_t inactiveEpochs = 0;
        bool classified = false;
        uint8_t category = 0;
        bool lastFec = false;
    };
    std::unordered_map<Addr, FecLineHistory> fecLineHistory;
    struct FecLineGapHistory {
        uint64_t lastFecEpoch = 0;
        bool seen = false;
    };
    // Baseline FEC recurrence oracle. This is keyed only by the physical
    // instruction-cache line, independent of a PDIP trigger or training.
    std::unordered_map<Addr, FecLineGapHistory> fecLineGapHistory;
    uint64_t fecLineGapStatsFinalizedFecs = 0;
    std::list<PrefetchRequest> pfq;
    std::list<PrefetchRequest> translationq;
    std::unordered_map<uint64_t, unsigned> pdipWindowPending;

    PdipStats stats;
};

} // namespace prefetch
} // namespace gem5

#endif
