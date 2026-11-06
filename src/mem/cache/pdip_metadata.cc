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
               "Cycles deferred for normal requests, MSHRs or writebacks"),
      ADD_STAT(bytes, statistics::units::Byte::get(), "Actual 64B metadata data-array transfer bytes (read and write)"),
      ADD_STAT(dataReadLines, statistics::units::Count::get(), "Metadata data-array 64B reads"),
      ADD_STAT(dataWriteLines, statistics::units::Count::get(), "Metadata data-array 64B writes"),
      ADD_STAT(transactionsStarted, statistics::units::Count::get(), "Started backing transactions"),
      ADD_STAT(transactionsCompleted, statistics::units::Count::get(), "Completed backing transactions"),
      ADD_STAT(reservedBytes, statistics::units::Byte::get(), "Reserved data bytes"),
      ADD_STAT(logicalRecordBits, statistics::units::Bit::get(),
               "Configured logical PDIP row width"),
      ADD_STAT(serializedRecordBytes, statistics::units::Byte::get(),
               "Virtualization envelope bytes per record"),
      ADD_STAT(capacityRecords, statistics::units::Count::get(),
               "Serialized metadata records fitting in reservation"),
      ADD_STAT(resizeWritebacks, statistics::units::Count::get(),
               "Dirty ordinary blocks evicted during resize")
{
    logicalRecordBits = PdipBaselineRecordBits;
    serializedRecordBytes = PdipMetadataRecordBytes;
}

void
BaseCache::configurePdipMetadataRecord(bool raw_targets)
{
    fatal_if(!metadataBlocks.empty() || !pdipMetadataIdle(),
             "PDIP record layout must be configured before reserving backing");
    metadataRaw34Targets = raw_targets;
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
    fatal_if(metadataRaw34Targets && bytes &&
             bytes != prefetch::PdipRaw34TableBytes,
             "Raw VA34 PDIP backing must contain exactly 4096 rows in 44KiB");
    fatal_if(blkSize != 64 || typeid(*tags) != typeid(BaseSetAssoc) || compressor,
             "PDIP metadata requires uncompressed 64B set-associative L2");
    fatal_if(bytes && (bytes < 4096 || bytes > 262144 || bytes % 512 ||
             bytes >= tags->getSize()),
             "Invalid PDIP backing capacity: require 0 or 4KiB..256KiB in 512B increments");
    if (!pdipMetadataIdle() || !mshrQueue.isEmpty() || !writeBuffer.isEmpty())
        return false;
    std::vector<CacheBlk *> blocks;
    tags->forEachBlk([&](CacheBlk &blk) { blocks.push_back(&blk); });
    std::sort(blocks.begin(), blocks.end(), [](CacheBlk *a, CacheBlk *b) {
        return std::make_pair(a->getWay(), a->getSet()) <
               std::make_pair(b->getWay(), b->getSet());
    });
    const unsigned count = bytes / blkSize;
    // Keep at least one ordinary way in every physical set.
    if (count) {
        const unsigned max_way = blocks.back()->getWay();
        fatal_if(blocks[count - 1]->getWay() >= max_way,
                 "PDIP reservation would consume every way of an L2 set");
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
    metadataStats.capacityRecords = slots;
    // Both layouts keep identity and replacement state in data records.
    metadataActiveBytes = bytes;
    tracePdipMetadata("resize");
    return true;
}

bool
BaseCache::pdipMetadataAccess(const PdipMetadataKey &key,
    PdipMetadataResult write, PdipMetadataCallback callback)
{
    if (metadataBlocks.empty() || metadataRequests.size() >= 64)
        return false;
    metadataRequests.push_back({key, write, std::move(callback)});
    if (!metadataEvent.scheduled())
        schedule(metadataEvent, clockEdge(Cycles(1)));
    return true;
}

void
BaseCache::servicePdipMetadata()
{
    if (metadataInflight || (!metadataTransaction && metadataRequests.empty()))
        return;
    // Arbitration runs after ordinary request events at this tick. It shares
    // the L2 tag/data pipeline; ongoing normal traffic always wins admission.
    if (curTick() < metadataNormalUntil || isBlocked()) {
        metadataStats.normalPriorityWaits++;
        schedule(metadataEvent, clockEdge(Cycles(1)));
        return;
    }
    if (!metadataTransaction) {
        metadataTransaction = std::make_unique<MetadataTransaction>();
        auto &tx = *metadataTransaction;
        tx.request = std::move(metadataRequests.front());
        metadataRequests.pop_front();
        const unsigned ways = metadataRaw34Targets ? prefetch::PdipRaw34Ways : metadataAssoc;
        const unsigned first = pdipMetadataSet(tx.request.key.source) * ways;
        const unsigned begin = first * metadataRecordBytes / blkSize;
        const unsigned end = ((first + ways) * metadataRecordBytes - 1) / blkSize;
        for (unsigned line = begin; line <= end; ++line)
            tx.readLines.push_back(line);
        metadataStats.transactionsStarted++;
    }
    auto &tx = *metadataTransaction;
    if (tx.nextRead == tx.readLines.size() && !tx.evaluated) {
        tx.result = evaluatePdipMetadata(tx.request);
        tx.evaluated = true;
    }
    if (tx.evaluated && tx.nextWrite == tx.writeLines.size()) {
        auto request = std::move(tx.request);
        auto result = std::move(tx.result);
        metadataTransaction.reset();
        metadataStats.transactionsCompleted++;
        request.callback(result);
        if (!metadataRequests.empty() && !metadataEvent.scheduled())
            schedule(metadataEvent, clockEdge(Cycles(1)));
        return;
    }
    // Every touched 64B line is a distinct, non-overlapping data-port
    // operation. The transaction buffer is not searchable by later requests.
    if (tx.nextRead < tx.readLines.size()) {
        ++tx.nextRead;
        metadataStats.dataReadLines++;
    } else {
        ++tx.nextWrite;
        metadataStats.dataWriteLines++;
    }
    metadataStats.bytes += blkSize;
    ++metadataInflight;
    const Tick done = clockEdge((sequentialAccess ?
        lookupLatency + dataLatency : std::max(lookupLatency, dataLatency)) +
        responseLatency);
    auto *event = new EventFunctionWrapper([this] {
        --metadataInflight;
        if (!metadataEvent.scheduled())
            schedule(metadataEvent, clockEdge(Cycles(1)));
    }, name() + ".pdipMetadataDataResponse", true);
    schedule(event, std::max(done, clockEdge(Cycles(1))));
}

PdipMetadataResult
BaseCache::evaluatePdipMetadata(const MetadataRequest &request)
{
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
            writePdipMetadataRecord(first + way, stored);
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
    const unsigned first = pdipEncodedSet(request.key.source, sets) * metadataAssoc;
    const unsigned tag = pdipEncodedTag(request.key.source, sets);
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
                        writePdipMetadataRecord(first + i, rows[i]);
                    }
                    way = 0;
                }
            }
            metadataStats.evictions += !hit && rows[way].targetCount() != 0;
            auto incoming = *request.write;
            incoming.putBits(2, 10, tag);
            incoming.putBits(1, 1, 0);
            writePdipMetadataRecord(first + way, incoming);
        }
        metadataStats.writes++;
    } else {
        metadataStats.reads++;
        if (hit) {
            rows[hit_way].putBits(1, 1, 0);
            writePdipMetadataRecord(first + hit_way, rows[hit_way]);
            result = rows[hit_way];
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
    const unsigned bit_base = slot * metadataRecordBytes * 8;
    for (unsigned bit = 0; bit < metadataRecordBytes * 8; ++bit) {
        const unsigned absolute = bit_base + bit;
        const unsigned byte = absolute / 8;
        const unsigned bit_in_byte = absolute % 8;
        const auto *data = metadataBlocks[byte / blkSize]->data;
        if ((data[byte % blkSize] >> bit_in_byte) & 1)
            record.bytes[bit / 8] |= uint8_t(1U << (bit % 8));
    }
    return record;
}

void
BaseCache::writePdipMetadataRecord(unsigned slot,
    const PdipMetadataRecord &record)
{
    panic_if(!metadataTransaction, "Backing write outside a data transaction");
    const auto previous = readPdipMetadataRecord(slot);
    for (unsigned byte = 0; byte < metadataRecordBytes; ++byte) {
        if (previous.bytes[byte] == record.bytes[byte]) continue;
        const unsigned line = (slot * metadataRecordBytes + byte) / blkSize;
        auto &lines = metadataTransaction->writeLines;
        if (std::find(lines.begin(), lines.end(), line) == lines.end())
            lines.push_back(line);
    }
    const unsigned bit_base = slot * metadataRecordBytes * 8;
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
