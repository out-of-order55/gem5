/*
 * Copyright (c) 2026
 * All rights reserved.
 */

#ifndef __MEM_CACHE_PREFETCH_EIP_HH__
#define __MEM_CACHE_PREFETCH_EIP_HH__

#include <deque>
#include <array>
#include <optional>
#include <unordered_map>
#include <vector>

#include "base/statistics.hh"
#include "base/types.hh"
#include "cpu/base.hh"
#include "cpu/o3/dyn_inst_ptr.hh"
#include "mem/cache/prefetch/base.hh"

namespace gem5
{

struct EntanglingPrefetcherParams;

namespace prefetch
{

/**
 * ISCA'21 Entangling Instruction Prefetcher.
 *
 * The cache timing metadata mirrors the paper's PQ/MSHR/L1I extensions.
 * Keeping it locally avoids changing the generic gem5 MSHR implementation
 * while preserving the paper's fill-time, latency-aware training semantics.
 */
class EntanglingPrefetcher : public Base
{
  public:
    using Params = EntanglingPrefetcherParams;

    EntanglingPrefetcher(const Params &p);
    ~EntanglingPrefetcher() override;

    void regProbeListeners() override;
    void notify(const CacheAccessProbeArg &arg,
                const PrefetchInfo &pfi) override;
    void notifyFill(const CacheAccessProbeArg &arg) override;
    void notifyEvict(const CacheDataUpdateProbeArg &info) override;
    void notifyPrefetchDropped(const PacketPtr &pkt) override;
    PacketPtr getPacket() override;
    Tick nextPrefetchReadyTime() const override;

  private:
    static constexpr int InvalidHistory = -1;
    static constexpr unsigned PhysicalDestinationFormats = 4;
    // A 32 KiB, 64 B-line L1I has 512 cache lines. Keep commit association
    // metadata bounded to that scale; insertion and lookup remain O(1).
    static constexpr size_t MaxPendingAccesses = 512;
    static constexpr size_t MaxPrefetchQueue = 32;
    static constexpr size_t MaxTimingMshr = 10;
    static constexpr size_t MaxTimingCache = 512;

    struct HistoryEntry {
        bool valid = false;
        Addr head = 0;
        unsigned size = 0;
        Tick firstTick = 0;
    };

    struct Destination {
        Addr encoded = 0;
        unsigned confidence = 0;
    };

    struct TableEntry {
        bool valid = false;
        Addr source = 0;
        unsigned size = 0;
        unsigned format = 1;
        std::vector<Destination> destinations;
    };

    struct SourceRef {
        unsigned set = 0;
        unsigned way = 0;
        bool valid = false;
    };

    struct TimingEntry {
        Tick issueTick = 0;
        Tick fillTick = 0;
        int historyPos = InvalidHistory;
        SourceRef source;
        bool accessed = false;
        bool committed = false;
        bool filled = false;
        bool demandMiss = false;
    };

    // After fill, the paper retains only source identity and the access bit
    // in the L1I metadata; timestamps and history positions are discarded.
    struct CacheTimingEntry {
        SourceRef source;
        bool accessed = false;
    };

    struct PendingKey {
        ThreadID tid = 0;
        Addr virtualLine = 0;

        bool operator==(const PendingKey &other) const
        {
            return tid == other.tid && virtualLine == other.virtualLine;
        }
    };

    struct PendingKeyHash {
        size_t operator()(const PendingKey &key) const
        {
            return std::hash<Addr>{}(key.virtualLine) ^
                (std::hash<ThreadID>{}(key.tid) << 1);
        }
    };

    struct PendingAccess {
        Addr physicalLine = 0;
        bool demandMiss = false;
        bool secure = false;
        const CacheAccessor *cache = nullptr;
        size_t slot = 0;
    };

    struct PendingSlot {
        bool valid = false;
        PendingKey key;
    };

    struct QueuedPacket {
        PacketPtr pkt = nullptr;
        Addr address = 0;
        Tick readyTick = MaxTick;
        SourceRef source;
    };

    struct Stats : public statistics::Group {
        Stats(statistics::Group *parent);
        statistics::Scalar basicBlocksObserved;
        statistics::Scalar historyInsertions;
        statistics::Scalar historyMerges;
        statistics::Scalar historyLookupHits;
        statistics::Scalar historyLookupMisses;
        statistics::Scalar tableLookups;
        statistics::Scalar tableHits;
        statistics::Scalar tableInsertions;
        statistics::Scalar tableReplacements;
        statistics::Scalar tableRelocations;
        statistics::Scalar entanglementInsertions;
        statistics::Scalar entanglementEvictions;
        statistics::Scalar prefetchCandidates;
        statistics::Scalar prefetchIssued;
        statistics::Scalar timelyPrefetches;
        statistics::Scalar latePrefetches;
        statistics::Scalar wrongPrefetches;
        statistics::Scalar confidenceIncrements;
        statistics::Scalar confidenceDecrements;
        statistics::Scalar demandInstructionMisses;
        statistics::Scalar fillTrainingEvents;
        statistics::Scalar trainingWithoutHistory;
        statistics::Scalar prefetchDrops;
        statistics::Scalar prefetchDropMetadataRetirements;
        statistics::Scalar queueHighWatermark;
        statistics::Scalar timingMshrHighWatermark;
        statistics::Scalar timingCacheHighWatermark;
        statistics::Scalar pendingAccessEvictions;
        statistics::Scalar committedAccesses;
        statistics::Scalar deferredFillTraining;
        statistics::Scalar logicalStorageBytes;
    } stats;

    const bool enabled;
    const unsigned tableEntries;
    const unsigned tableAssoc;
    const unsigned historyEntries;
    const unsigned maxBasicBlockSize;
    const unsigned destinationsPerEntry;
    const unsigned confidenceBits;
    const unsigned mergeDistance;
    const unsigned queueSize;
    const Cycles latency;
    const bool cacheSnoop;
    BaseCPU *cpu;

    std::vector<TableEntry> table;
    std::vector<unsigned> setVictim;
    std::vector<HistoryEntry> history;
    unsigned historyHead = 0;
    unsigned historyCount = 0;
    std::deque<QueuedPacket> queue;
    // Prefetch metadata is created only after the cache reports that the
    // request missed and allocated an MSHR.  A hit therefore consumes no
    // timing-MSHR record, matching the paper's PQ-to-MSHR transfer.
    std::unordered_map<Addr, SourceRef> issuedPrefetchSources;
    std::unordered_map<Addr, TimingEntry> timingMSHR;
    std::unordered_map<Addr, CacheTimingEntry> timingCache;
    std::vector<ProbeListenerPtr<>> cacheListeners;
    std::vector<ProbeListenerPtr<>> cpuListeners;
    std::unordered_map<PendingKey, PendingAccess, PendingKeyHash> pendingAccesses;
    std::array<PendingSlot, MaxPendingAccesses> pendingSlots{};
    size_t nextPendingSlot = 0;

    Addr currentHead = 0;
    Addr currentLastLine = 0;
    unsigned currentSize = 0;
    unsigned currentMergeOffset = 0;
    bool haveCurrent = false;

    unsigned tableSet(Addr source) const;
    Tick currentCycle() const;
    TableEntry *findEntry(Addr source);
    const TableEntry *findEntry(Addr source) const;
    TableEntry &allocateEntry(Addr source);
    unsigned destinationFormat(Addr source, Addr destination) const;
    Addr compressDestination(Addr destination, unsigned format) const;
    Addr expandDestination(Addr source, Addr encoded, unsigned format) const;
    void setDestinationFormat(TableEntry &entry, unsigned format);
    void recomputeDestinationFormat(TableEntry &entry);
    void updateBasicBlock(Addr head, unsigned size);
    bool canInsertWithoutEviction(Addr source, Addr destination) const;
    void addEntanglement(Addr source, Addr destination);

    int findHistory(Addr head) const;
    int insertHistory(Addr head);
    void updateHistorySize(Addr head, unsigned size);
    unsigned findMergeOffset(Addr head) const;
    int beginBasicBlock(Addr line, bool isMiss);
    int observeBasicBlock(Addr line, bool isMiss);
    void finishCurrentBlock();
    std::optional<Addr> findTimelySource(Addr destination, int historyPos,
                                         Tick missStart, Tick missLatency,
                                         unsigned skip);
    void trainAtFill(Addr destination, const TimingEntry &timing);
    void retireFilledTiming(Addr line);

    void issueFor(Addr line, bool secure, const CacheAccessor &cache);
    void enqueue(Addr address, const SourceRef &source,
                 bool secure, const CacheAccessor &cache);
    void adjustConfidence(const SourceRef &source, Addr destination,
                          bool increment);
    void observeDemandMiss(Addr line, int historyPos);
    void observeDemandHit(Addr line);
    void recordFetchAccess(const CacheAccessProbeArg &arg,
                           const PrefetchInfo &pfi);
    void notifyCommit(const o3::DynInstPtr &inst);
    void commitAccess(const PendingAccess &access);
};

} // namespace prefetch
} // namespace gem5

#endif // __MEM_CACHE_PREFETCH_EIP_HH__
