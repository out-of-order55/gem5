/* Copyright (c) 2026 */
#include "mem/cache/prefetch/pdip.hh"

#include <algorithm>

#include "arch/generic/isa.hh"
#include "cpu/thread_context.hh"
#include "mem/cache/prefetch/pdip_raw34_layout.hh"

namespace gem5::prefetch
{

PriorityDirectedPrefetcher::VirtualStats::VirtualStats(statistics::Group *p)
    : statistics::Group(p, "virtualMetadata"),
      ADD_STAT(fillMissingAddress, statistics::units::Count::get(), "Fills without source snapshot"),
      ADD_STAT(fallbacks, statistics::units::Count::get(), "FTQ local misses"),
      ADD_STAT(merged, statistics::units::Count::get(), "Operations merged into pending restore"),
      ADD_STAT(writebackBypasses, statistics::units::Count::get(), "Restores bypassing pending writes"),
      ADD_STAT(restores, statistics::units::Count::get(), "Backing read hits"),
      ADD_STAT(restoreMisses, statistics::units::Count::get(), "Backing read misses"),
      ADD_STAT(writes, statistics::units::Count::get(), "Completed backing writes"),
      ADD_STAT(staleFeedback, statistics::units::Count::get(), "Feedback rejected by generation"),
      ADD_STAT(requestFull, statistics::units::Count::get(), "Operations deferred/dropped at queue limit"),
      ADD_STAT(localReplacements, statistics::units::Count::get(), "Local row replacements"),
      ADD_STAT(dirtyEvictions, statistics::units::Count::get(), "Dirty rows queued to backing"),
      ADD_STAT(restoreTicks, statistics::units::Tick::get(), "Read queue and service ticks"),
      ADD_STAT(reconfigurations, statistics::units::Count::get(), "Completed reconfigurations"),
      ADD_STAT(pausedOperations, statistics::units::Count::get(), "Operations skipped while disabled/busy"),
      ADD_STAT(pendingAtDump, statistics::units::Count::get(), "Pending keys at dump"),
      ADD_STAT(writebacksAtDump, statistics::units::Count::get(), "Writeback keys at dump"),
      ADD_STAT(directResponses, statistics::units::Count::get(), "Completed asynchronous lookup callbacks"),
      ADD_STAT(directHits, statistics::units::Count::get(), "Lookup callbacks with a returned record"),
      ADD_STAT(directMisses, statistics::units::Count::get(), "Lookup callbacks without a returned record"),
      ADD_STAT(directSquashed, statistics::units::Count::get(), "Returned records canceled by FTQ squash"),
      ADD_STAT(directContextChanged, statistics::units::Count::get(), "Returned records canceled by address-space change"),
      ADD_STAT(directIssued, statistics::units::Count::get(), "Returned records decoded directly for L1I prefetch"),
      ADD_STAT(directWithoutFtq, statistics::units::Count::get(), "Direct decodes after original FTQ state retired"),
      ADD_STAT(directPackets, statistics::units::Count::get(), "L2-lookup instruction prefetch packets dequeued to L1I"),
      ADD_STAT(directFills, statistics::units::Count::get(), "L1I fills attributed to L2-lookup instruction prefetch packets"),
      ADD_STAT(negativeHits, statistics::units::Count::get(), "Restores satisfied by a cached metadata absence"),
      ADD_STAT(lookupDropped, statistics::units::Count::get(), "Lookup callbacks rejected at restore queue limits"),
      ADD_STAT(retryAtReset, statistics::units::Count::get(), "Deferred updates at statistics reset"),
      ADD_STAT(retryEnqueued, statistics::units::Count::get(), "Deferred update enqueues, including retries"),
      ADD_STAT(retryDequeued, statistics::units::Count::get(), "Deferred update retry attempts"),
      ADD_STAT(retryAtDump, statistics::units::Count::get(), "Deferred updates at statistics dump")
{}

void
PriorityDirectedPrefetcher::startup()
{
    Base::startup();
    if (!sourceVirtualization)
        return;
    fatal_if(!fecCache, "Source-virtualized PDIP requires registered L2 backing cache");
    fecCache->configurePdipMetadataRecord(!sourceRelativeTargetEncoding);
    metadataReconfiguring = true;
    scheduleMetadata();
}

PdipMetadataKey
PriorityDirectedPrefetcher::metadataKey(Addr source, ThreadID tid) const
{
    auto *tc = cpu->getContext(tid);
    return {blockAddress(source), tc->getIsaPtr()->getExecutingAddressSpaceId(),
            uint16_t(tc->contextId()), false};
}

PriorityDirectedPrefetcher::Entry *
PriorityDirectedPrefetcher::findMetadata(const PdipMetadataKey &key)
{
    if (!tableSets) {
        // An L2 update can reuse the normal training code while its response
        // is being consumed. No FTQ lookup may hit this transient object.
        return metadataReplay && metadataUpdateEntry &&
            metadataUpdateEntry->metadataKey == key ?
                &*metadataUpdateEntry : nullptr;
    }
    for (auto &entry : table[setIndex(key.source)]) {
        if (entry.valid && entry.metadataKey == key) {
            entry.nru = false;
            return &entry;
        }
    }
    return nullptr;
}

PdipMetadataRecord
PriorityDirectedPrefetcher::packMetadata(const Entry &entry) const
{
    if (!sourceRelativeTargetEncoding) {
        PdipRaw34Row row;
        row.valid = entry.valid;
        row.nru = entry.nru;
        row.tag = entry.tag;
        row.count = entry.targets.size();
        panic_if(row.count > 2, "Too many fixed delta34 PDIP targets");
        for (unsigned i = 0; i < row.count; ++i)
            row.targets[i] = {entry.targets[i].address,
                             uint8_t(entry.targets[i].mask)};
        PdipRaw34Record packed;
        panic_if(!PdipRaw34Record::pack(row, packed),
                 "Invalid fixed delta34 PDIP row; refusing truncation");
        PdipMetadataRecord record;
        std::copy(packed.bytes.begin(), packed.bytes.end(), record.bytes.begin());
        return record;
    }
    // The count needs three bits, while the payload must stay within the
    // fixed 60-bit region. Check before any write can run past the record.
    panic_if(entry.targets.size() > 4 || entry.targetEncodingBits > 63 ||
        uint64_t(entry.targets.size()) *
            (uint64_t(entry.targetEncodingBits) + targetMaskBits +
             targetEncodingConfidenceBits) >
                 std::min<unsigned>(targetEncodingPayloadBits, 60),
        "Invalid PDIP metadata target layout");
    panic_if(std::any_of(entry.targets.begin(), entry.targets.end(),
        [&entry](const Target &target) {
            return !target.address ||
                signedTargetWidth(target.address) > entry.targetEncodingBits;
        }), "PDIP signed displacement does not fit its stored width");
    PdipMetadataRecord record;
    record.targetCount(entry.targets.size());
    record.putBits(1, 1, entry.nru);
    record.putBits(2, 10, entry.tag);
    record.putBits(12, 6, entry.targetEncodingBits);
    unsigned bit = 18;
    for (const auto &target : entry.targets) {
        record.putBits(bit, entry.targetEncodingBits, target.address);
        bit += entry.targetEncodingBits;
        record.putBits(bit, targetMaskBits, target.mask);
        bit += targetMaskBits;
        record.putBits(bit, targetEncodingConfidenceBits, target.confidence);
        bit += targetEncodingConfidenceBits;
    }
    return record;
}

void
PriorityDirectedPrefetcher::unpackMetadata(Entry &entry,
    const PdipMetadataRecord &record)
{
    if (!sourceRelativeTargetEncoding) {
        PdipRaw34Record packed;
        std::copy_n(record.bytes.begin(), PdipRaw34RecordBytes,
                    packed.bytes.begin());
        PdipRaw34Row row;
        panic_if(!packed.unpack(row), "Corrupt fixed delta34 PDIP record");
        entry.valid = row.valid;
        entry.nru = row.nru;
        entry.tag = row.tag;
        entry.targetEncodingBits = 0;
        entry.targets.clear();
        for (unsigned i = 0; i < row.count; ++i) {
            Target target;
            target.address = row.targets[i].address;
            target.mask = row.targets[i].mask;
            target.confidence = 0;
            entry.targets.push_back(target);
        }
        entry.measurement = createEntryMeasurement();
        entry.measurement->metadataKey = entry.metadataKey;
        entry.measurement->generation = entry.generation;
        entry.dirty = false;
        return;
    }
    panic_if(!record.targetLayoutValid(targetMaskBits,
        targetEncodingConfidenceBits, targetEncodingPayloadBits),
        "Corrupt PDIP metadata target layout");
    entry.nru = record.getBits(1, 1);
    entry.tag = record.getBits(2, 10);
    entry.targetEncodingBits = record.getBits(12, 6);
    const unsigned target_count = record.targetCount();
    entry.targets.clear();
    unsigned bit = 18;
    for (unsigned i = 0; i < target_count; ++i) {
        Target target;
        target.address = signExtendTargetCode(
            record.getBits(bit, entry.targetEncodingBits), entry.targetEncodingBits);
        panic_if(!target.address, "Corrupt zero-displacement PDIP target");
        bit += entry.targetEncodingBits;
        target.mask = record.getBits(bit, targetMaskBits);
        bit += targetMaskBits;
        target.confidence = record.getBits(bit, targetEncodingConfidenceBits);
        bit += targetEncodingConfidenceBits;
        entry.targets.push_back(target);
    }
    entry.measurement = createEntryMeasurement();
    entry.measurement->metadataKey = entry.metadataKey;
    entry.measurement->generation = entry.generation;
    entry.dirty = false;
}

void
PriorityDirectedPrefetcher::writebackMetadata(Entry &entry)
{
    if (!entry.valid || !entry.dirty)
        return;
    if (!metadataWritebacks.count(entry.metadataKey) &&
        metadataWritebacks.size() >= 64) {
        virtualStats.requestFull++;
        return;
    }
    auto &write = metadataWritebacks[entry.metadataKey];
    invalidateMetadataMiss(entry.metadataKey);
    write.record = packMetadata(entry);
    write.version = ++metadataWriteVersion;
    entry.dirty = false;
    virtualStats.dirtyEvictions++;
    scheduleMetadata();
}

PriorityDirectedPrefetcher::Entry *
PriorityDirectedPrefetcher::allocateMetadata(const PdipMetadataKey &key)
{
    if (!tableSets)
        return findMetadata(key);
    auto &set = table[setIndex(key.source)];
    auto replaceable = [this](const Entry &entry) {
        return !entry.valid || !entry.dirty ||
            metadataWritebacks.count(entry.metadataKey) ||
            metadataWritebacks.size() < 64;
    };
    auto victim = std::min_element(set.begin(), set.end(),
        [&](const Entry &a, const Entry &b) {
            if (replaceable(a) != replaceable(b)) return replaceable(a);
            if (a.valid != b.valid) return !a.valid;
            if (a.sourceResident != b.sourceResident) return !a.sourceResident;
            return a.nru && !b.nru;
        });
    if (!replaceable(*victim)) {
        virtualStats.requestFull++;
        return nullptr;
    }
    if (victim->valid && !victim->nru) {
        // No NRU candidate remains in the preferred residency class. Start
        // its next round only now; resetting on every insertion repeatedly
        // selects the first two ways and strands older rows in the others.
        for (auto &entry : set) {
            if (replaceable(entry) && entry.valid &&
                entry.sourceResident == victim->sourceResident)
                entry.nru = true;
        }
    }
    if (victim->valid) {
        virtualStats.localReplacements++;
        writebackMetadata(*victim);
    }
    invalidateMetadataMiss(key);
    *victim = Entry{};
    victim->valid = true;
    victim->trigger = key.source;
    victim->tag = tag(key.source);
    victim->metadataKey = key;
    panic_if(metadataGeneration == UINT32_MAX, "PDIP generation exhausted");
    victim->generation = ++metadataGeneration;
    victim->sourceResident = metadataResidencies.count(key);
    victim->measurement = createEntryMeasurement();
    victim->measurement->metadataKey = key;
    victim->measurement->generation = victim->generation;
    return &*victim;
}

void
PriorityDirectedPrefetcher::scheduleMetadata()
{
    if (!metadataServiceEvent.scheduled())
        schedule(metadataServiceEvent, clockEdge(Cycles(1)));
}

void
PriorityDirectedPrefetcher::invalidateMetadataMiss(const PdipMetadataKey &key)
{
    metadataMisses.erase(key);
    // A response to an older read must not cache absence after a newer
    // allocation/writeback, even if that write has already completed.
    ++metadataMissEpoch;
}

void
PriorityDirectedPrefetcher::rememberMetadataMiss(const PdipMetadataKey &key,
    uint64_t epoch)
{
    if (!tableSets)
        return;
    if (epoch != metadataMissEpoch || findMetadata(key) ||
        metadataWritebacks.count(key))
        return;
    if (!metadataMisses.count(key) && metadataMisses.size() >= 256) {
        auto oldest = std::min_element(metadataMisses.begin(), metadataMisses.end(),
            [](const auto &a, const auto &b) { return a.second < b.second; });
        metadataMisses.erase(oldest);
    }
    metadataMisses[key] = ++metadataMissAge;
}

void
PriorityDirectedPrefetcher::deferMetadataUpdate(MetadataUpdate update)
{
    metadataRetries.push_back(std::move(update));
    ++metadataRetryAdds;
    if (metadataEnabled && activeBackingSize && !metadataReconfiguring)
        scheduleMetadata();
}

void
PriorityDirectedPrefetcher::deliverMetadataUpdate(MetadataUpdate update, bool miss)
{
    if (!tableSets) {
        if (!metadataEnabled || metadataReconfiguring || !activeBackingSize) {
            deferMetadataUpdate(std::move(update));
            return;
        }
        panic_if(!metadataUpdateEntry ||
            !(metadataUpdateEntry->metadataKey == update.key),
            "Direct L2 update without its completed read");
        const bool replay = metadataReplay;
        metadataReplay = true;
        update.callback();
        metadataReplay = replay;
        return;
    }
    if (!metadataEnabled || metadataReconfiguring || !activeBackingSize ||
        (update.allocateOnMiss && !findMetadata(update.key) &&
         (!miss || !allocateMetadata(update.key)))) {
        deferMetadataUpdate(std::move(update));
        return;
    }
    const bool replay = metadataReplay;
    metadataReplay = true;
    update.callback();
    metadataReplay = replay;
}

void
PriorityDirectedPrefetcher::completeDirectMetadataRead(
    const PdipMetadataKey &key, PdipMetadataResult result,
    std::vector<MetadataUpdate> callbacks,
    std::vector<std::function<void(const Entry &)>> lookups)
{
    // The L2 response is consumed directly. Only callbacks sharing this
    // completed read may touch the temporary row; later operations must read
    // L2 again. A pending write is never used as a lookup bypass.
    Entry decoded;
    decoded.metadataKey = key;
    decoded.trigger = key.source;
    if (result) unpackMetadata(decoded, *result);
    for (auto &lookup : lookups) {
        virtualStats.directResponses++;
        if (result) {
            virtualStats.directHits++;
            lookup(decoded);
        } else {
            virtualStats.directMisses++;
        }
    }
    if (callbacks.empty())
        return;
    panic_if(metadataUpdateEntry, "Nested direct L2 update");
    metadataUpdateEntry = std::move(decoded);
    auto &entry = *metadataUpdateEntry;
    entry.valid = true;
    entry.tag = tag(key.source);
    panic_if(metadataGeneration == UINT32_MAX, "PDIP generation exhausted");
    entry.generation = ++metadataGeneration;
    entry.measurement = createEntryMeasurement();
    entry.measurement->metadataKey = key;
    entry.measurement->generation = entry.generation;
    for (auto &update : callbacks)
        deliverMetadataUpdate(std::move(update), !result);
    if (entry.dirty) {
        panic_if(metadataWritebacks.count(key) ||
            metadataWritebacks.size() >= 64, "Direct L2 write queue overflow");
        auto &write = metadataWritebacks[key];
        write.record = packMetadata(entry);
        write.version = ++metadataWriteVersion;
        invalidateMetadataMiss(key);
        scheduleMetadata();
    }
    metadataUpdateEntry.reset();
}

void
PriorityDirectedPrefetcher::restoreMetadata(const PdipMetadataKey &key,
    std::function<void()> callback,
    std::function<void(const Entry &)> lookup, bool allocate_on_miss)
{
    if (!sourceVirtualization || !metadataEnabled || metadataReconfiguring ||
        !activeBackingSize) {
        if (callback)
            deferMetadataUpdate({key, std::move(callback), allocate_on_miss});
        return;
    }
    if (auto *entry = findMetadata(key)) {
        if (lookup) {
            virtualStats.directResponses++;
            virtualStats.directHits++;
            lookup(*entry);
        }
        if (callback)
            deliverMetadataUpdate({key, std::move(callback), allocate_on_miss}, false);
        return;
    }
    // The newest dirty copy is authoritative even while an older write is
    // in flight. Its completion cannot erase a newer queued version.
    if (auto write = metadataWritebacks.find(key);
        tableSets && write != metadataWritebacks.end()) {
        const auto record = write->second.record;
        Entry decoded;
        decoded.metadataKey = key;
        decoded.trigger = key.source;
        unpackMetadata(decoded, record);
        // A lookup consumes this snapshot directly. Only an update needs
        // a writable local row; lookup hits must not replace local metadata.
        auto *entry = callback ? allocateMetadata(key) : nullptr;
        if (entry) {
            unpackMetadata(*entry, record);
            entry->sourceResident = metadataResidencies.count(key);
            decoded = *entry;
        }
        virtualStats.writebackBypasses++;
        if (lookup) {
            virtualStats.directResponses++;
            virtualStats.directHits++;
            lookup(decoded);
        }
        if (callback)
            deliverMetadataUpdate({key, std::move(callback), allocate_on_miss}, false);
        return;
    }
    if (auto negative = metadataMisses.find(key);
        tableSets && negative != metadataMisses.end()) {
        negative->second = ++metadataMissAge;
        virtualStats.negativeHits++;
        if (lookup) {
            virtualStats.directResponses++;
            virtualStats.directMisses++;
        }
        if (callback)
            deliverMetadataUpdate({key, std::move(callback), allocate_on_miss}, true);
        return;
    }
    // Retries run first in serviceMetadata. Admit lookups into remaining
    // capacity even when an update is waiting for local allocation.
    if (!metadataPending.count(key) &&
        metadataPending.size() + (!tableSets ? metadataWritebacks.size() : 0) >= 64) {
        virtualStats.requestFull++;
        if (lookup) virtualStats.lookupDropped++;
        if (callback)
            deferMetadataUpdate({key, std::move(callback), allocate_on_miss});
        return;
    }
    auto [it, inserted] = metadataPending.try_emplace(key);
    if (inserted) {
        it->second.started = curTick();
        it->second.missEpoch = metadataMissEpoch;
    } else {
        virtualStats.merged++;
    }
    if (callback || lookup) {
        if (it->second.callbacks.size() + it->second.lookups.size() >= 64) {
            virtualStats.requestFull++;
            if (lookup) virtualStats.lookupDropped++;
            if (callback)
                deferMetadataUpdate({key, std::move(callback), allocate_on_miss});
            return;
        }
        if (callback) it->second.callbacks.push_back(
            {key, std::move(callback), allocate_on_miss});
        if (lookup) it->second.lookups.push_back(std::move(lookup));
    }
    scheduleMetadata();
}

void
PriorityDirectedPrefetcher::sourceMetadataFill(const RequestPtr &req,
    Addr physical)
{
    if (!tableSets)
        return;
    if (!sourceVirtualization || !metadataEnabled || metadataReconfiguring ||
        !activeBackingSize || !cache || !cache->inCache(physical, req->isSecure()))
        return;
    auto snapshot = req->getExtension<PdipSourceAddress>();
    if (!snapshot) {
        virtualStats.fillMissingAddress++;
        return;
    }
    auto key = snapshot->key;
    key.source = blockAddress(key.source);
    metadataResidencies.insert_or_assign(key, blockAddress(physical));
    if (auto *entry = findMetadata(key)) {
        entry->sourceResident = true;
        return;
    }
    // Instruction residency does not promote L2 metadata into the local
    // table. Future lookups consume L2 records directly; training installs
    // a writable row when required.
}

void
PriorityDirectedPrefetcher::serviceMetadata()
{
    // Retry updates before admitting another batch of speculative reads.
    // Only visit the initial batch: a blocked retry may enqueue itself again.
    if (metadataEnabled && activeBackingSize && !metadataReconfiguring) {
        const auto count = std::min<size_t>(metadataRetries.size(), 64);
        for (size_t i = 0; i < count; ++i) {
            auto update = std::move(metadataRetries.front());
            metadataRetries.pop_front();
            ++metadataRetryTakes;
            restoreMetadata(update.key, std::move(update.callback), {},
                            update.allocateOnMiss);
        }
    }
    for (auto it = metadataLookupSquashes.begin();
         it != metadataLookupSquashes.end();) {
        if (it->second.expired()) it = metadataLookupSquashes.erase(it);
        else ++it;
    }
    for (auto &[key, write] : metadataWritebacks) {
        if (write.submitted) continue;
        const auto version = write.version;
        if (fecCache->pdipMetadataAccess(key, write.record,
            [this, key, version](PdipMetadataResult) {
                auto it = metadataWritebacks.find(key);
                panic_if(it == metadataWritebacks.end(), "Lost PDIP writeback");
                if (it->second.version == version)
                    metadataWritebacks.erase(it);
                else
                    it->second.submitted = false;
                virtualStats.writes++;
                scheduleMetadata();
            }))
            write.submitted = true;
    }
    for (auto &[key, pending] : metadataPending) {
        if (pending.submitted) continue;
        // Serialize read-modify-write transactions for each key. Waiting
        // lookups still pay an L2 read after the newest write completes.
        if (!tableSets && metadataWritebacks.count(key)) continue;
        if (!sourceRelativeTargetEncoding) {
            // Short tags intentionally alias full source addresses. Serialize
            // each backing set's RMWs, including different full keys, rather
            // than allowing two old snapshots to overwrite one another.
            const unsigned set = pdipRaw34Set(key.source);
            const bool write_busy = std::any_of(metadataWritebacks.begin(),
                metadataWritebacks.end(), [set](const auto &item) {
                    return pdipRaw34Set(item.first.source) == set;
                });
            const bool read_busy = std::any_of(metadataPending.begin(),
                metadataPending.end(), [&key, set](const auto &item) {
                    return !(item.first == key) && item.second.submitted &&
                        pdipRaw34Set(item.first.source) == set;
                });
            if (write_busy || read_busy) continue;
        }
        if (fecCache->pdipMetadataAccess(key, {},
            [this, key](PdipMetadataResult result) {
                auto it = metadataPending.find(key);
                panic_if(it == metadataPending.end(), "Lost PDIP restore");
                auto callbacks = std::move(it->second.callbacks);
                auto lookups = std::move(it->second.lookups);
                const auto miss_epoch = it->second.missEpoch;
                virtualStats.restoreTicks += curTick() - it->second.started;
                metadataPending.erase(it);
                if (!tableSets) {
                    if (result) virtualStats.restores++;
                    else virtualStats.restoreMisses++;
                    completeDirectMetadataRead(key, result,
                        std::move(callbacks), std::move(lookups));
                    scheduleMetadata();
                    return;
                }
                // A writeback bypass may already have installed and modified
                // this row. Never overwrite that newer local generation.
                if (!findMetadata(key)) {
                    if (auto w = metadataWritebacks.find(key);
                        w != metadataWritebacks.end())
                        result = w->second.record;
                    // Lookup-only hits stay in L2. A merged update may
                    // install the record for its existing training path.
                    if (result && !callbacks.empty()) {
                        auto *entry = allocateMetadata(key);
                        if (entry) {
                            entry->metadataKey = key;
                            entry->trigger = key.source;
                            unpackMetadata(*entry, *result);
                            entry->sourceResident = metadataResidencies.count(key);
                        }
                    }
                }
                if (result) virtualStats.restores++;
                else virtualStats.restoreMisses++;
                if (!result) rememberMetadataMiss(key, miss_epoch);
                // Lookup delivery uses the response, even if local allocation
                // failed. It never re-enters the local table lookup path.
                Entry decoded;
                decoded.metadataKey = key;
                decoded.trigger = key.source;
                if (auto *entry = findMetadata(key)) {
                    decoded = *entry;
                } else if (result) {
                    unpackMetadata(decoded, *result);
                }
                for (auto &lookup : lookups) {
                    virtualStats.directResponses++;
                    if (result || decoded.valid) {
                        virtualStats.directHits++;
                        lookup(decoded);
                    } else {
                        virtualStats.directMisses++;
                    }
                }
                for (auto &update : callbacks)
                    deliverMetadataUpdate(std::move(update), !result);
                scheduleMetadata();
            }))
            pending.submitted = true;
    }
    if (metadataReconfiguring && metadataPending.empty() &&
        metadataWritebacks.empty() && fecCache->pdipMetadataIdle() &&
        pfq.empty() && translationq.empty()) {
        if (fecCache->resizePdipMetadata(pendingBackingSize)) {
            for (auto &set : table)
                for (auto &entry : set) entry = Entry{};
            metadataResidencies.clear();
            metadataMisses.clear();
            ++metadataMissEpoch;
            activeBackingSize = pendingBackingSize;
            metadataReconfiguring = false;
            virtualStats.reconfigurations++;
        }
    }
    bool retry = metadataReconfiguring;
    retry |= !metadataRetries.empty() && metadataEnabled && activeBackingSize;
    for (const auto &[key, p] : metadataPending) retry |= !p.submitted;
    for (const auto &[key, w] : metadataWritebacks) retry |= !w.submitted;
    if (retry) scheduleMetadata();
}

uint64_t
PriorityDirectedPrefetcher::metadataControlRead(unsigned offset) const
{
    switch (offset) {
      case 0: return metadataEnabled;
      case 8: return pendingBackingSize;
      case 16: return activeBackingSize;
      case 24: return metadataReconfiguring | (uint64_t(metadataConfigError) << 1);
      default: return 0;
    }
}

void
PriorityDirectedPrefetcher::metadataControlWrite(unsigned offset, uint64_t value)
{
    if (metadataReconfiguring) { metadataConfigError = true; return; }
    if (offset == 8) {
        metadataSizeError = value > UINT32_MAX;
        if (metadataSizeError) { metadataConfigError = true; return; }
        pendingBackingSize = value;
        return;
    }
    if (offset != 0 || !sourceVirtualization || (value & ~3ULL)) {
        metadataConfigError = true;
        return;
    }
    metadataEnabled = value & 1;
    if (!(value & 2)) {
        if (metadataEnabled) scheduleMetadata();
        return;
    }
    const auto size = pendingBackingSize;
    if (metadataSizeError || (!sourceRelativeTargetEncoding && size &&
            size != PdipRaw34TableBytes) || (size &&
            (size < 4096 || size > 262144 || size % 512 ||
             !fecCache || size >= fecCache->pdipCacheSize()))) {
        metadataConfigError = true;
        return;
    }
    metadataConfigError = false;
    metadataReconfiguring = true;
    scheduleMetadata();
}

} // namespace gem5::prefetch
