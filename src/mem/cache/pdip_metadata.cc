/* Copyright (c) 2026 */
#include "mem/cache/base.hh"

#include <algorithm>
#include <cstring>

#include "mem/cache/tags/base_set_assoc.hh"
#include "mem/cache/prefetch/pdip_raw34_layout.hh"

namespace gem5
{

void
BaseCache::tracePdipMetadata(const char *event, const PdipMetadataKey *key,
    bool write, bool hit, PdipMetadataResult record)
{
    if (!metadataTrace) return;
    auto &out = *metadataTrace;
    out << ++metadataTraceSequence << ',' << event << ',' << curTick() << ',';
    if (key) {
        out << key->source << ',' << key->addressSpace << ',' << key->context
            << ',' << key->secure << ',' << key->hash();
    } else {
        out << "0,0,0,0,0";
    }
    out << ',' << write << ',' << hit << ',';
    if (record) {
        static const char hex[] = "0123456789abcdef";
        for (unsigned i = 0; i < metadataRecordBytes; ++i) {
            const auto byte = record->bytes[i];
            out << hex[byte >> 4] << hex[byte & 15];
        }
    }
    out << ',' << metadataActiveBytes << ',' << metadataAssoc << '\n';
    fatal_if(!out.good(), "Failed writing PDIP metadata trace");
}

BaseCache::MetadataStats::MetadataStats(statistics::Group *parent)
    : statistics::Group(parent, "pdipMetadata"),
      ADD_STAT(reads, statistics::units::Count::get(), "Record reads"),
      ADD_STAT(writes, statistics::units::Count::get(), "Record writes"),
      ADD_STAT(hits, statistics::units::Count::get(), "Read hits"),
      ADD_STAT(misses, statistics::units::Count::get(), "Read misses"),
      ADD_STAT(evictions, statistics::units::Count::get(), "Lost backing records"),
      ADD_STAT(normalPriorityWaits, statistics::units::Count::get(),
               "Metadata issue cycles deferred for a normal access to the same way"),
      ADD_STAT(bytes, statistics::units::Byte::get(), "Actual 64B metadata data-array transfer bytes (read and write)"),
      ADD_STAT(reservedBytes, statistics::units::Byte::get(), "Reserved data bytes"),
      ADD_STAT(dataReadLines, statistics::units::Count::get(), "Metadata data-array 64B reads"),
      ADD_STAT(dataWriteLines, statistics::units::Count::get(), "Metadata data-array 64B writes"),
      ADD_STAT(transactionsStarted, statistics::units::Count::get(), "Started backing transactions"),
      ADD_STAT(transactionsCompleted, statistics::units::Count::get(), "Completed backing transactions"),
      ADD_STAT(logicalRecordBits, statistics::units::Bit::get(),
               "Configured logical PDIP row width"),
      ADD_STAT(serializedRecordBytes, statistics::units::Byte::get(),
               "Virtualization envelope bytes per record"),
      ADD_STAT(capacityRecords, statistics::units::Count::get(),
               "Serialized metadata records fitting in reservation"),
      ADD_STAT(resizeWritebacks, statistics::units::Count::get(),
               "Dirty ordinary blocks evicted during resize"),
      ADD_STAT(claimedBytes, statistics::units::Byte::get(),
               "Backing bytes actually owned by metadata at dump"),
      ADD_STAT(retainedOrdinaryBytes, statistics::units::Byte::get(),
               "Valid ordinary bytes retained inside the target partition at dump"),
      ADD_STAT(typeChecks, statistics::units::Count::get(),
               "Timed backing line ownership tag checks"),
      ADD_STAT(unclaimedLineReads, statistics::units::Count::get(),
               "Ownership checks finding ordinary/unclaimed lines; parallel data reads are discarded"),
      ADD_STAT(lazyClaims, statistics::units::Count::get(),
               "Backing lines claimed by metadata writes"),
      ADD_STAT(lazyClaimWritebacks, statistics::units::Count::get(),
               "Dirty ordinary blocks written back on first metadata write"),
      ADD_STAT(lazyClaimWaits, statistics::units::Count::get(),
               "Metadata claim attempts deferred for ordinary MSHR/readiness or write buffer"),
      ADD_STAT(retainedOrdinaryHits, statistics::units::Count::get(),
               "Satisfied ordinary requests in the unclaimed target partition")
{
    logicalRecordBits = PdipBaselineRecordBits;
    serializedRecordBytes = PdipMetadataRecordBytes;
}

void
BaseCache::configurePdipMetadataRecord(bool raw_targets, bool e2dv,
    unsigned logical_sets, unsigned logical_ways, bool shared_tail,
    bool bit_reverse, bool lazy_claim)
{
    fatal_if(!metadataBlocks.empty() || !pdipMetadataIdle(),
             "PDIP record layout must be configured before reserving backing");
    metadataRaw34Targets = raw_targets;
    metadataE2dv = e2dv;
    metadataSharedTail = shared_tail;
    metadataBitReverse = bit_reverse;
    metadataLazyClaim = lazy_claim;
    fatal_if(lazy_claim && !bit_reverse,
             "Lazy claim requires bit-reverse E2DV");
    if (lazy_claim) {
        tags->pdipAllocationBlocked = [this](const CacheBlk *blk) {
            if (!metadataActiveBytes) return false;
            const unsigned stride = metadataPhysicalSets / metadataLogicalSets;
            const unsigned full = metadataLogicalWays / 6;
            const unsigned tail = pdipE2dvLineCount(metadataLogicalSets,
                metadataLogicalWays, metadataSharedTail) - metadataLogicalSets * full;
            return blk->getSet() % stride == 0 &&
                (blk->getWay() < full || (blk->getWay() == full &&
                 blk->getSet() / stride < tail));
        };
    }
    fatal_if(bit_reverse && !e2dv, "Bit-reverse mapping requires E2DV");
    fatal_if(shared_tail && !e2dv, "Shared tail requires E2DV mapping");
    metadataLogicalSets = logical_sets;
    metadataLogicalWays = logical_ways;
    if (metadataE2dv) {
        fatal_if(metadataRaw34Targets || !metadataLogicalSets ||
                 !metadataLogicalWays || metadataLogicalWays > 24 ||
                 (metadataLogicalSets & (metadataLogicalSets - 1)),
                 "E2DV requires encoded targets and power-of-two S/W geometry");
        metadataAssoc = metadataLogicalWays;
    }
    fatal_if(raw_targets && (metadataTrace || metadataAssoc != 16),
             "Configurable PDIP backing ways/trace require encoded targets");
    metadataRecordBytes = raw_targets ? PdipRawRecordBytes : PdipMetadataRecordBytes;
    metadataLogicalRecordBits = raw_targets ? PdipRawRecordBits : PdipBaselineRecordBits;
    metadataStats.logicalRecordBits = metadataLogicalRecordBits;
    metadataStats.serializedRecordBytes = metadataRecordBytes;
}

bool
BaseCache::resizePdipMetadata(unsigned bytes)
{
    if (metadataBitReverse)
        return reconfigurePdipE2dv(bytes, metadataLogicalSets,
                                  metadataLogicalWays);
    fatal_if(metadataRaw34Targets && bytes &&
             bytes != prefetch::PdipRaw34TableBytes,
             "Raw VA34 PDIP backing must contain exactly 4096 rows in 44KiB");
    fatal_if(blkSize != 64 || typeid(*tags) != typeid(BaseSetAssoc) || compressor,
             "PDIP metadata requires uncompressed 64B set-associative L2");
    const unsigned granularity = metadataSharedTail ? 64 : 512;
    const unsigned minimum = metadataSharedTail ? 64 : 4096;
    fatal_if(bytes && (bytes < minimum || bytes > 327680 || bytes % granularity ||
             bytes >= tags->getSize()),
             "Invalid PDIP backing capacity (shared tail uses 64B granularity)");
    if (!pdipMetadataIdle() || !mshrQueue.isEmpty() || !writeBuffer.isEmpty())
        return false;
    std::vector<CacheBlk *> blocks;
    tags->forEachBlk([&](CacheBlk &blk) { blocks.push_back(&blk); });
    metadataPhysicalSets = 0;
    unsigned physicalWays = 0;
    for (auto *blk : blocks)
        metadataPhysicalSets = std::max(metadataPhysicalSets, blk->getSet() + 1);
    for (auto *blk : blocks)
        physicalWays = std::max(physicalWays, blk->getWay() + 1);
    if (metadataE2dv) {
        fatal_if(metadataPhysicalSets < metadataLogicalSets ||
                 metadataPhysicalSets % metadataLogicalSets,
                 "E2DV S must divide the physical L2 set count");
    }
    std::sort(blocks.begin(), blocks.end(), [](CacheBlk *a, CacheBlk *b) {
        return std::make_pair(a->getWay(), a->getSet()) <
               std::make_pair(b->getWay(), b->getSet());
    });
    const unsigned count = bytes / blkSize;
    if (metadataE2dv) {
        const unsigned stride = metadataPhysicalSets / metadataLogicalSets;
        const unsigned fullWays = metadataLogicalWays / 6;
        const unsigned requiredLines = pdipE2dvLineCount(metadataLogicalSets,
            metadataLogicalWays, metadataSharedTail);
        const unsigned tailLines = requiredLines - metadataLogicalSets * fullWays;
        fatal_if(count && count != requiredLines,
                 "E2DV backing must match the configured Super-Line layout");
        std::vector<CacheBlk *> selected;
        for (auto *blk : blocks) {
            const unsigned logicalSet = blk->getSet() / stride;
            if (blk->getSet() % stride == 0 &&
                (blk->getWay() < fullWays ||
                 (blk->getWay() == fullWays && logicalSet < tailLines)))
                selected.push_back(blk);
        }
        fatal_if(count > selected.size(),
                 "E2DV backing exceeds selected physical L2 sets/ways");
        blocks = std::move(selected);
    }
    // Keep at least one ordinary way in every physical set.
    if (count) {
        const unsigned max_way = physicalWays - 1;
        fatal_if(blocks[count - 1]->getWay() >= max_way,
                 "PDIP reservation would consume every way of an L2 set");
        metadataNormalWayUntil.resize(max_way + 1, 0);
    }
    while (metadataBlocks.size() > count) {
        if (capacityTrace)
            capacityTrace->reservation(metadataBlocks.back()->getSet(),
                metadataBlocks.back()->getWay(), false);
        metadataBlocks.back()->pdipMetadata = false;
        metadataBlocks.pop_back();
    }
    while (metadataBlocks.size() < count) {
        CacheBlk *blk = blocks[metadataBlocks.size()];
        if (blk->isValid()) {
            metadataStats.resizeWritebacks += blk->isSet(CacheBlk::DirtyBit);
            PacketList writebacks;
            evictBlock(blk, writebacks);
            doWritebacks(writebacks, clockEdge(forwardLatency));
        }
        blk->pdipMetadata = true;
        if (capacityTrace)
            capacityTrace->reservation(blk->getSet(), blk->getWay(), true);
        std::memset(blk->data, 0, blkSize);
        metadataBlocks.push_back(blk);
        metadataStats.reservedBytes = metadataBlocks.size() * blkSize;
        if (!writeBuffer.isEmpty())
            return false;
    }
    for (auto *blk : metadataBlocks)
        std::memset(blk->data, 0, blkSize);
    metadataStats.reservedBytes = bytes;
    const unsigned slots = pdipMetadataRecordCapacity(bytes);
    if (metadataE2dv && bytes)
        fatal_if(slots < metadataLogicalSets * metadataLogicalWays,
                 "E2DV backing is smaller than S*W records");
    metadataStats.capacityRecords = slots;
    // Both layouts keep identity and replacement state in data records.
    metadataActiveBytes = bytes;
    tracePdipMetadata("resize");
    return true;
}

bool
BaseCache::validPdipE2dvGeometry(unsigned sets, unsigned ways) const
{
    if (!metadataE2dv || !metadataBitReverse || !sets ||
        (sets & (sets - 1)) || !ways || ways > 24 || blkSize != 64 ||
        typeid(*tags) != typeid(BaseSetAssoc) || compressor)
        return false;
    unsigned physical_sets = 0, physical_ways = 0;
    tags->forEachBlk([&](CacheBlk &blk) {
        physical_sets = std::max(physical_sets, blk.getSet() + 1);
        physical_ways = std::max(physical_ways, blk.getWay() + 1);
    });
    if (!physical_sets || (physical_sets & (physical_sets - 1)) ||
        sets > physical_sets || physical_sets % sets)
        return false;
    const unsigned lines = pdipE2dvLineCount(sets, ways, metadataSharedTail);
    const unsigned highest_way = (ways - 1) / 6;
    const unsigned bytes = lines * 64;
    return highest_way + 1 < physical_ways && bytes < tags->getSize() &&
        bytes <= 327680 && bytes >= (metadataSharedTail ? 64 : 4096) &&
        bytes % (metadataSharedTail ? 64 : 512) == 0;
}

bool
BaseCache::reconfigurePdipE2dv(unsigned bytes, unsigned sets, unsigned ways)
{
    fatal_if(!validPdipE2dvGeometry(sets, ways),
             "Invalid bit-reverse E2DV geometry or cache topology");
    fatal_if(bytes && bytes !=
             pdipE2dvLineCount(sets, ways, metadataSharedTail) * 64,
             "E2DV backing must match the pending S/W layout");
    if (!pdipMetadataIdle() || !mshrQueue.isEmpty() || !writeBuffer.isEmpty())
        return false;

    std::vector<CacheBlk *> selected;
    metadataPhysicalSets = 0;
    unsigned physical_ways = 0;
    tags->forEachBlk([&](CacheBlk &blk) {
        metadataPhysicalSets = std::max(metadataPhysicalSets, blk.getSet() + 1);
        physical_ways = std::max(physical_ways, blk.getWay() + 1);
    });
    const unsigned stride = metadataPhysicalSets / sets;
    const unsigned full = ways / 6;
    const unsigned tail = pdipE2dvLineCount(sets, ways, metadataSharedTail) -
        sets * full;
    auto wanted = [&](const CacheBlk *blk) {
        return bytes && blk->getSet() % stride == 0 &&
            (blk->getWay() < full || (blk->getWay() == full &&
             blk->getSet() / stride < tail));
    };
    tags->forEachBlk([&](CacheBlk &blk) {
        if (wanted(&blk)) selected.push_back(&blk);
    });
    std::sort(selected.begin(), selected.end(), [](CacheBlk *a, CacheBlk *b) {
        return std::make_pair(a->getWay(), a->getSet()) <
               std::make_pair(b->getWay(), b->getSet());
    });
    metadataNormalWayUntil.resize(physical_ways - 1, 0);

    // Reserve new blocks before committing geometry. On writeback retry the
    // existing pdipMetadata flag remembers each reservation; old records and
    // the old pointer ordering remain intact until the operation commits.
    for (auto *blk : selected) {
        if (metadataLazyClaim) break;
        if (blk->pdipMetadata) continue;
        if (blk->isValid()) {
            metadataStats.resizeWritebacks += blk->isSet(CacheBlk::DirtyBit);
            PacketList writebacks;
            evictBlock(blk, writebacks);
            doWritebacks(writebacks, clockEdge(forwardLatency));
        }
        blk->pdipMetadata = true;
        std::memset(blk->data, 0, blkSize);
        if (capacityTrace)
            capacityTrace->reservation(blk->getSet(), blk->getWay(), true);
        if (!writeBuffer.isEmpty()) return false;
    }

    const bool unchanged = metadataActiveBytes &&
        sets == metadataLogicalSets && ways == metadataLogicalWays;
    for (auto *blk : selected) {
        const bool keep = metadataActiveBytes && (unchanged ||
            pdipE2dvKeepFullLine(blk->getSet(), blk->getWay(),
                metadataPhysicalSets, metadataLogicalSets,
                metadataLogicalWays, sets, ways));
        if (!keep && blk->pdipMetadata)
            std::memset(blk->data, 0, blkSize);
    }
    for (auto *blk : metadataBlocks) {
        if (wanted(blk)) continue;
        if (metadataLazyClaim && !blk->pdipMetadata) continue;
        panic_if(blk->isValid(), "Releasing a valid metadata block");
        std::memset(blk->data, 0, blkSize);
        blk->pdipMetadata = false;
        if (capacityTrace)
            capacityTrace->reservation(blk->getSet(), blk->getWay(), false);
    }
    // Only pointers are reordered in the simulator; no record data is copied.
    metadataBlocks = std::move(selected);
    metadataLogicalSets = sets;
    metadataLogicalWays = metadataAssoc = ways;
    metadataActiveBytes = bytes;
    metadataStats.reservedBytes = bytes;
    metadataStats.capacityRecords = bytes ? sets * ways : 0;
    tracePdipMetadata("resize");
    return true;
}

bool
BaseCache::claimPdipMetadataLine(unsigned line)
{
    auto *blk = metadataBlocks.at(line);
    if (blk->pdipMetadata) return true;
    panic_if(!metadataLazyClaim, "Unclaimed line in eager backing");
    if (blk->isValid()) {
        const Addr addr = regenerateBlkAddr(blk);
        if (mshrQueue.findMatch(addr, blk->isSecure()) ||
            !blk->isSet(CacheBlk::ReadableBit) || curTick() < blk->getWhenReady() ||
            writeBuffer.isFull()) {
            metadataStats.lazyClaimWaits++;
            return false;
        }
        metadataStats.lazyClaimWritebacks += blk->isSet(CacheBlk::DirtyBit);
        PacketList writebacks;
        evictBlock(blk, writebacks);
        // evictBlock saves the data into an ordinary coherence packet before
        // invalidation; doWritebacks owns that packet before SRAM is reused.
        doWritebacks(writebacks, clockEdge(forwardLatency));
    }
    blk->pdipMetadata = true;
    std::memset(blk->data, 0, blkSize);
    metadataStats.lazyClaims++;
    tracePdipMetadata("lazy-claim");
    return true;
}

bool
BaseCache::pdipMetadataAccess(const PdipMetadataKey &key,
    PdipMetadataResult write, PdipMetadataCallback callback)
{
    if (metadataBlocks.empty() || metadataRequests.size() >= 64)
        return false;
    if (h2dvAtdMetadataAccess) h2dvAtdMetadataAccess(key.source, bool(write));
    metadataRequests.push_back({key, write, std::move(callback)});
    if (!metadataEvent.scheduled())
        schedule(metadataEvent, clockEdge(Cycles(1)));
    return true;
}

void
BaseCache::servicePdipMetadata()
{
    const unsigned ways = metadataRaw34Targets ?
        prefetch::PdipRaw34Ways : metadataAssoc;

    // Admit an independent set while another transaction is waiting for data.
    for (auto it = metadataRequests.begin(); it != metadataRequests.end(); ++it) {
        const unsigned set = pdipMetadataSet(it->key.source);
        auto tx = std::make_shared<MetadataTransaction>();
        tx->set = set;
        if (metadataE2dv) {
            const unsigned first = pdipMetadataLogicalSet(it->key.source) * ways;
            for (unsigned way = 0; way < ways; ++way) {
                const unsigned line =
                    pdipMetadataRecordOffset(first + way) / blkSize;
                if (std::find(tx->readLines.begin(), tx->readLines.end(), line) ==
                    tx->readLines.end())
                    tx->readLines.push_back(line);
            }
        } else {
            const unsigned first = set * ways;
            const unsigned begin = first * metadataRecordBytes / blkSize;
            const unsigned end = ((first + ways) * metadataRecordBytes - 1) / blkSize;
            for (unsigned line = begin; line <= end; ++line)
                tx->readLines.push_back(line);
        }
        const bool lineBusy = std::any_of(tx->readLines.begin(),
            tx->readLines.end(), [this](unsigned line) {
                return metadataLockedLines.count(line) != 0;
            });
        if (metadataLockedSets.count(set) || lineBusy)
            continue;
        tx->request = std::move(*it);
        metadataRequests.erase(it);
        metadataLockedSets.insert(set);
        metadataLockedLines.insert(tx->readLines.begin(), tx->readLines.end());
        metadataTransactions.push_back(std::move(tx));
        metadataStats.transactionsStarted++;
        break;
    }

    for (const auto &tx : metadataTransactions) {
        if (tx->evaluated || tx->nextRead != tx->readLines.size() ||
            tx->pendingReads != 0)
            continue;
        tx->result = evaluatePdipMetadata(*tx);
        if (tx->retryEvaluation) continue;
        tx->evaluated = true;
        if (!tx->request.write) {
            auto callback = std::move(tx->request.callback);
            tx->callbackSent = true;
            callback(tx->result);
        }
    }

    // The data array accepts one line per cycle; response latency is pipelined.
    std::shared_ptr<MetadataTransaction> selected;
    bool selectedRead = false;
    unsigned selectedLine = 0;
    auto available = [this](unsigned line) {
        if (metadataLazyClaim && curTick() < metadataTagPortUntil)
            return false;
        const unsigned way = metadataBlocks[line]->getWay();
        const bool free = way >= metadataNormalWayUntil.size() ||
            curTick() >= metadataNormalWayUntil[way];
        if (!free)
            metadataStats.normalPriorityWaits++;
        return free;
    };
    auto selectRead = [&] {
        for (const auto &tx : metadataTransactions) {
            if (tx->nextRead < tx->readLines.size() &&
                available(tx->readLines[tx->nextRead])) {
                selected = tx;
                selectedRead = true;
                selectedLine = tx->readLines[tx->nextRead];
                return true;
            }
        }
        return false;
    };
    auto selectWrite = [&] {
        for (const auto &tx : metadataTransactions) {
            if (tx->evaluated && tx->nextWrite < tx->writeLines.size() &&
                available(tx->writeLines[tx->nextWrite])) {
                selected = tx;
                selectedLine = tx->writeLines[tx->nextWrite];
                return true;
            }
        }
        return false;
    };
    if (metadataPreferWrite) {
        if (!selectWrite())
            selectRead();
    } else if (!selectRead()) {
        selectWrite();
    }

    if (selected) {
        const auto tx = selected;
        const bool unclaimed = selectedRead && metadataLazyClaim &&
            !metadataBlocks[selectedLine]->pdipMetadata;
        // With parallel tag/data arrays, type is validated when both return.
        // An ordinary line's speculative data read must still consume the
        // data pipeline and be counted, but must never be decoded as metadata.
        const bool readsData = selectedRead &&
            (!unclaimed || !sequentialAccess);
        if (selectedRead) {
            ++tx->nextRead;
            ++tx->pendingReads;
            if (metadataLazyClaim)
                metadataStats.typeChecks++;
            if (readsData)
                metadataStats.dataReadLines++;
            if (unclaimed)
                metadataStats.unclaimedLineReads++;
            metadataPreferWrite = true;
        } else {
            ++tx->nextWrite;
            ++tx->pendingWrites;
            metadataStats.dataWriteLines++;
            metadataPreferWrite = false;
        }
        if (readsData || !selectedRead) metadataStats.bytes += blkSize;
        ++metadataInflight;
        const Cycles delay = metadataLazyClaim ?
            (selectedRead ? (sequentialAccess ?
                lookupLatency + (unclaimed ? Cycles(0) : dataLatency) :
                std::max(lookupLatency, dataLatency)) : dataLatency) +
                responseLatency : (sequentialAccess ?
            lookupLatency + dataLatency : std::max(lookupLatency, dataLatency)) +
            responseLatency;
        tracePdipMetadata(selectedRead ? "line-read-issue" : "line-write-issue",
                          &tx->request.key, !selectedRead, !unclaimed);
        if (metadataLazyClaim) metadataTagPortUntil = clockEdge(Cycles(1));
        auto *event = new EventFunctionWrapper([this, tx, selectedRead, unclaimed] {
            tracePdipMetadata(selectedRead ? "line-read-done" : "line-write-done",
                              &tx->request.key, !selectedRead, !unclaimed);
            --metadataInflight;
            if (selectedRead) {
                --tx->pendingReads;
                if (!tx->evaluated && tx->nextRead == tx->readLines.size() &&
                    tx->pendingReads == 0) {
                    tx->result = evaluatePdipMetadata(*tx);
                    tx->evaluated = !tx->retryEvaluation;
                    if (tx->evaluated && !tx->request.write) {
                        auto callback = std::move(tx->request.callback);
                        tx->callbackSent = true;
                        callback(tx->result);
                    }
                }
            } else {
                --tx->pendingWrites;
            }
            if (!metadataEvent.scheduled())
                schedule(metadataEvent, clockEdge(Cycles(1)));
        }, name() + ".pdipMetadataDataResponse", true);
        schedule(event, std::max(clockEdge(delay), clockEdge(Cycles(1))));
    }

    for (auto it = metadataTransactions.begin(); it != metadataTransactions.end();) {
        const auto &tx = *it;
        const bool readsDone = tx->evaluated && tx->pendingReads == 0;
        const bool writesDone = tx->nextWrite == tx->writeLines.size() &&
            tx->pendingWrites == 0;
        if (!readsDone || !writesDone) {
            ++it;
            continue;
        }
        if (!tx->callbackSent) {
            auto callback = std::move(tx->request.callback);
            tx->callbackSent = true;
            callback(tx->result);
        }
        metadataLockedSets.erase(tx->set);
        for (const auto line : tx->readLines)
            metadataLockedLines.erase(line);
        metadataStats.transactionsCompleted++;
        it = metadataTransactions.erase(it);
    }

    bool runnable = !metadataRequests.empty();
    for (const auto &tx : metadataTransactions)
        runnable |= tx->nextRead < tx->readLines.size() ||
            (!tx->evaluated && tx->pendingReads == 0) ||
            (tx->evaluated && tx->nextWrite < tx->writeLines.size());
    if (runnable && !metadataEvent.scheduled())
        schedule(metadataEvent, clockEdge(Cycles(1)));
}

PdipMetadataResult
BaseCache::evaluatePdipMetadata(MetadataTransaction &tx)
{
    tx.retryEvaluation = false;
    const auto &request = tx.request;
    const unsigned slots = pdipMetadataRecordCapacity(metadataBlocks.size() * blkSize);
    PdipMetadataResult result;
    if (metadataRaw34Targets) {
        using namespace prefetch;
        panic_if(slots != PdipRaw34Sets * PdipRaw34Ways,
                 "Raw VA34 PDIP backing lost its 4096-row geometry");
        const unsigned first = pdipRaw34Set(request.key.source) * PdipRaw34Ways;
        const unsigned tag = pdipRaw34Tag(request.key.source);
        std::array<PdipRaw34Row, PdipRaw34Ways> rows;
        unsigned hit_way = PdipRaw34Ways;
        unsigned invalid_way = PdipRaw34Ways;
        unsigned nru_way = PdipRaw34Ways;
        for (unsigned way = 0; way < PdipRaw34Ways; ++way) {
            auto stored = readPdipMetadataRecord(first + way);
            PdipRaw34Record packed;
            std::copy_n(stored.bytes.begin(), PdipRaw34RecordBytes,
                        packed.bytes.begin());
            panic_if(!packed.unpack(rows[way]), "Corrupt raw VA34 PDIP backing row");
            if (rows[way].valid && rows[way].tag == tag && hit_way == PdipRaw34Ways)
                hit_way = way;
            if (!rows[way].valid && invalid_way == PdipRaw34Ways)
                invalid_way = way;
            if (rows[way].valid && rows[way].nru && nru_way == PdipRaw34Ways)
                nru_way = way;
        }
        const bool hit = hit_way != PdipRaw34Ways;
        auto store = [&](unsigned way, const PdipRaw34Row &row) {
            PdipRaw34Record packed;
            panic_if(!PdipRaw34Record::pack(row, packed),
                     "Invalid raw VA34 PDIP backing row");
            PdipMetadataRecord stored;
            std::copy(packed.bytes.begin(), packed.bytes.end(), stored.bytes.begin());
            writePdipMetadataRecord(tx, first + way, stored);
            return stored;
        };
        if (request.write) {
            unsigned way = hit ? hit_way : invalid_way;
            if (way == PdipRaw34Ways) {
                way = nru_way;
                if (way == PdipRaw34Ways) {
                    for (unsigned i = 0; i < PdipRaw34Ways; ++i) {
                        rows[i].nru = true;
                        store(i, rows[i]);
                    }
                    way = 0;
                }
            }
            metadataStats.evictions += !hit && rows[way].valid;
            PdipRaw34Record packed;
            std::copy_n(request.write->bytes.begin(), PdipRaw34RecordBytes,
                        packed.bytes.begin());
            PdipRaw34Row incoming;
            panic_if(!packed.unpack(incoming) || !incoming.valid || incoming.tag != tag,
                     "Raw VA34 PDIP write has invalid validity or short tag");
            incoming.nru = false;
            store(way, incoming);
            metadataStats.writes++;
        } else {
            metadataStats.reads++;
            if (hit) {
                rows[hit_way].nru = false;
                result = store(hit_way, rows[hit_way]);
                metadataStats.hits++;
            } else {
                metadataStats.misses++;
            }
        }
    } else {
    const unsigned sets = slots / metadataAssoc;
    panic_if(!sets, "PDIP backing has no metadata sets");
    const unsigned first = pdipMetadataLogicalSet(request.key.source) *
        metadataAssoc;
    const unsigned tag = metadataE2dv ? pdipStableTag(request.key.source) :
        pdipEncodedTag(request.key.source, sets);
    std::vector<PdipMetadataRecord> rows;
    unsigned hit_way = metadataAssoc, invalid_way = metadataAssoc, nru_way = metadataAssoc;
    for (unsigned way = 0; way < metadataAssoc; ++way) {
        rows.push_back(readPdipMetadataRecord(first + way));
        const auto &row = rows.back();
        const bool valid = row.targetCount() != 0;
        panic_if(row.targetCount() > 4, "Invalid encoded backing target count");
        if (valid && row.getBits(2, 10) == tag && hit_way == metadataAssoc)
            hit_way = way;
        if (!valid && invalid_way == metadataAssoc) invalid_way = way;
        if (valid && row.getBits(1, 1) && nru_way == metadataAssoc) nru_way = way;
    }
    const bool hit = hit_way != metadataAssoc;
    if (request.write) {
        // Empty target payload invalidates an existing matching record;
        // it must not evict another source or allocate an empty way.
        if (request.write->targetCount() || hit) {
            unsigned way = hit ? hit_way : invalid_way;
            if (way == metadataAssoc) {
                way = nru_way;
                if (way == metadataAssoc) {
                    for (unsigned i = 0; i < metadataAssoc; ++i) {
                        rows[i].putBits(1, 1, 1);
                        writePdipMetadataRecord(tx, first + i, rows[i]);
                    }
                    way = 0;
                }
            }
            if (metadataLazyClaim && !claimPdipMetadataLine(
                    pdipMetadataRecordOffset(first + way) / blkSize)) {
                tx.retryEvaluation = true;
                return {};
            }
            metadataStats.evictions += !hit && rows[way].targetCount() != 0;
            auto incoming = *request.write;
            incoming.putBits(2, 10, tag);
            incoming.putBits(1, 1, 0);
            writePdipMetadataRecord(tx, first + way, incoming);
        }
        metadataStats.writes++;
    } else {
        metadataStats.reads++;
        if (hit) {
            rows[hit_way].putBits(1, 1, 0);
            writePdipMetadataRecord(tx, first + hit_way, rows[hit_way]);
            result = rows[hit_way];
            if (pdipPgo) result->pgoWay = hit_way;
            metadataStats.hits++;
        } else {
            metadataStats.misses++;
        }
    }
    tracePdipMetadata("access", &request.key, bool(request.write), hit,
                      request.write ? request.write : result);
    }
    return result;
}

PdipMetadataRecord
BaseCache::readPdipMetadataRecord(unsigned slot) const
{
    PdipMetadataRecord record;
    const unsigned bit_base = pdipMetadataRecordOffset(slot) * 8;
    for (unsigned bit = 0; bit < metadataRecordBytes * 8; ++bit) {
        const unsigned absolute = bit_base + bit;
        const unsigned byte = absolute / 8;
        const unsigned bit_in_byte = absolute % 8;
        const auto *blk = metadataBlocks[byte / blkSize];
        if (metadataLazyClaim && !blk->pdipMetadata) continue;
        const auto *data = blk->data;
        if ((data[byte % blkSize] >> bit_in_byte) & 1)
            record.bytes[bit / 8] |= uint8_t(1U << (bit % 8));
    }
    return record;
}

unsigned
BaseCache::pdipMetadataRecordOffset(unsigned slot) const
{
    const unsigned offset = metadataE2dv ?
        pdipE2dvRecordOffset(slot, metadataLogicalSets, metadataLogicalWays,
                            metadataSharedTail, metadataPhysicalSets,
                            metadataBitReverse) :
        slot * metadataRecordBytes;
    panic_if(offset + metadataRecordBytes > metadataBlocks.size() * blkSize,
             "PDIP metadata record is outside reserved backing");
    return offset;
}

unsigned
BaseCache::pdipMetadataLogicalSet(Addr source) const
{
    if (metadataE2dv)
        return pdipEncodedSet(source, metadataLogicalSets);
    return metadataRaw34Targets ? ((source >> 6) % 512) :
        pdipEncodedSet(source,
            pdipMetadataRecordCapacity(metadataActiveBytes) / metadataAssoc);
}

unsigned
BaseCache::pdipMetadataSet(Addr source) const
{
    const unsigned logical = pdipMetadataLogicalSet(source);
    if (!metadataE2dv)
        return logical;
    return pdipE2dvPhysicalSet(logical, metadataLogicalSets,
                              metadataPhysicalSets, metadataBitReverse);
}

void
BaseCache::writePdipMetadataRecord(MetadataTransaction &tx, unsigned slot,
    const PdipMetadataRecord &record)
{
    const auto previous = readPdipMetadataRecord(slot);
    const unsigned offset = pdipMetadataRecordOffset(slot);
    for (unsigned byte = 0; byte < metadataRecordBytes; ++byte) {
        if (previous.bytes[byte] == record.bytes[byte]) continue;
        const unsigned line = (offset + byte) / blkSize;
        panic_if(metadataLazyClaim && !metadataBlocks[line]->pdipMetadata,
                 "Metadata write without owning the physical line");
        panic_if(std::find(tx.readLines.begin(), tx.readLines.end(), line) ==
                     tx.readLines.end() || !metadataLockedLines.count(line),
                 "PDIP write must hold its backing line lock");
        auto &lines = tx.writeLines;
        if (std::find(lines.begin(), lines.end(), line) == lines.end())
            lines.push_back(line);
    }
    const unsigned bit_base = offset * 8;
    for (unsigned bit = 0; bit < metadataRecordBytes * 8; ++bit) {
        const unsigned absolute = bit_base + bit;
        const unsigned byte = absolute / 8;
        const unsigned bit_in_byte = absolute % 8;
        auto *data = metadataBlocks[byte / blkSize]->data;
        const uint8_t mask = uint8_t(1U << bit_in_byte);
        if ((record.bytes[bit / 8] >> (bit % 8)) & 1)
            data[byte % blkSize] |= mask;
        else
            data[byte % blkSize] &= ~mask;
    }
}
} // namespace gem5

namespace gem5
{
void
BaseCache::configurePdipPgo(unsigned samples, unsigned seed,
    const std::vector<unsigned> &bytes, const std::vector<unsigned> &ways,
    RequestorID inst, RequestorID data, Tick period)
{
    fatal_if(pdipPgo || blkSize != 64 || compressor ||
        typeid(*tags) != typeid(BaseSetAssoc),
        "PGO requires one monitor on conventional uncompressed 64B L2");
    unsigned nsets = 0, nways = 0;
    tags->forEachBlk([&](CacheBlk &b) {
        nsets = std::max(nsets, b.getSet() + 1);
        nways = std::max(nways, b.getWay() + 1);
    });
    fatal_if(nways != 16 || (nsets & (nsets - 1)),
             "PGO requires power-of-two sets and 16-way L2");
    pdipPgo = std::make_unique<PdipPgo>(this, nsets, nways, samples, seed,
        bytes, ways, inst, data, period);
}
}
