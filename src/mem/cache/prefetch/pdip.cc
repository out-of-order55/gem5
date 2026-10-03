/* Copyright (c) 2026 */

#include "mem/cache/prefetch/pdip.hh"

#include <algorithm>
#include <cstring>
#include <vector>

#include <sqlite3.h>

#include "arch/generic/decoder.hh"
#include "arch/generic/isa.hh"
#include "arch/x86/insts/macroop.hh"
#include "base/intmath.hh"
#include "base/logging.hh"
#include "base/random.hh"
#include "cpu/o3/dyn_inst.hh"
#include "cpu/pred/bpred_unit.hh"
#include "cpu/pred/branch_type.hh"
#include "cpu/thread_context.hh"
#include "debug/HWPrefetch.hh"
#include "mem/cache/prefetch/call_cond_monitor.hh"
#include "params/PriorityDirectedPrefetcher.hh"

namespace gem5
{
namespace prefetch
{

namespace
{

size_t
admissionCountBucket(uint64_t events)
{
    if (events <= 1)
        return 0;
    if (events == 2)
        return 1;
    if (events == 3)
        return 2;
    if (events == 4)
        return 3;
    if (events <= 16)
        return 4;
    return 5;
}

size_t
admissionGapBucket(uint64_t gap)
{
    if (gap == 0)
        return 0;
    if (gap == 1)
        return 1;
    if (gap <= 3)
        return 2;
    if (gap <= 7)
        return 3;
    if (gap <= 15)
        return 4;
    if (gap <= 31)
        return 5;
    if (gap <= 63)
        return 6;
    return 7;
}

size_t
lifetimeGapBucket(uint64_t gap)
{
    if (gap == 0)
        return 0;
    if (gap == 1)
        return 1;
    if (gap <= 3)
        return 2;
    if (gap <= 7)
        return 3;
    if (gap <= 15)
        return 4;
    return 5;
}

size_t
targetFanoutBucket(size_t fanout)
{
    if (fanout <= 1)
        return 0;
    if (fanout == 2)
        return 1;
    if (fanout <= 4)
        return 2;
    if (fanout <= 8)
        return 3;
    return 4;
}

} // anonymous namespace

PriorityDirectedPrefetcher::PriorityDirectedPrefetcher(const Params &p)
    : Base(p), cpu(p.cpu), fecBtbOwner(p.fec_btb_owner),
      fecBtbDecoder(p.fec_btb_decoder), cache(nullptr),
      fecCache(nullptr), enabled(p.enabled),
      monitorOnly(p.monitor_only),
      tableSets(p.table_sets), tableAssoc(p.table_assoc), tagBits(p.tag_bits),
      useTriggerPosition(p.use_trigger_position),
      targetAddressBits(p.target_address_bits),
      targetsPerEntry(p.targets_per_entry),
      timelyTrigger(p.timely_trigger),
      timelyTriggerHistoryEntries(p.timely_trigger_history_entries),
      targetMaskBits(p.target_mask_bits),
      targetDictionaryEnabled(p.target_dictionary),
      targetDictionaryEntries(p.target_dictionary_entries),
      targetDictionaryAssoc(p.target_dictionary_assoc),
      targetDictionaryXorIndex(p.target_dictionary_xor_index),
      sourceRelativeTargetEncoding(p.source_relative_target_encoding),
      targetEncodingPayloadBits(p.target_encoding_payload_bits),
      targetEncodingConfidenceBits(p.target_encoding_confidence_bits),
      targetEncodingUsefulnessFeedback(p.target_encoding_usefulness_feedback),
      rowReplacement(p.row_replacement),
      pdipDebugDb(p.pdip_debug_db),
      callCondMonitorEnabled(p.call_cond_monitor),
      trainingProbability(p.training_probability),
      fecFilterConfirmation(p.fec_filter_confirmation),
      fecFilterEntries(p.fec_filter_entries), fecBloomFilter(p.fec_bloom_filter),
      minFreeMSHRs(p.min_free_mshrs),
      highCostCycles(p.high_cost_cycles),
      fecPromotionDenominator(p.fec_promotion_denominator),
      requireBackendStall(p.require_backend_stall),
      ignoreReturns(p.ignore_returns), markReqAsPrefetch(p.mark_req_as_prefetch),
      squashPrefetches(p.squash_prefetches), cacheSnoop(p.cache_snoop),
      latency(cyclesToTicks(p.latency)), pfqSize(p.pfq_size), tqSize(p.tq_size),
      rng(Random::genRandom()), table(tableSets, std::vector<Entry>(tableAssoc)),
      stats(this)
{
    if (fecBloomFilter) {
        for (size_t bank = 0; bank < FecBloomBankCount; ++bank)
            fecBloomBanks[bank].assign(FecBloomBankBits[bank], 0);
    }
    fatal_if(tableSets == 0 || tableAssoc == 0 || targetsPerEntry == 0 ||
             timelyTriggerHistoryEntries == 0,
             "PDIP table dimensions must be non-zero");
    fatal_if(tagBits == 0 || tagBits > 63, "PDIP tag_bits must be in [1, 63]");
    fatal_if(useTriggerPosition && blkSize != 64,
             "PDIP explicit trigger position requires 64-byte cache lines");
    fatal_if(targetAddressBits == 0 || targetAddressBits > 63,
             "PDIP target_address_bits must be in [1, 63]");
    fatal_if(targetMaskBits == 0 || targetMaskBits > 63,
             "PDIP target_mask_bits must be in [1, 63]");
    fatal_if(targetDictionaryEnabled &&
             (targetDictionaryEntries == 0 || targetDictionaryAssoc == 0),
             "PDIP V1 target dictionary dimensions must be non-zero");
    fatal_if(sourceRelativeTargetEncoding && targetDictionaryEnabled,
             "PDIP source-relative target encoding and V1 dictionary are "
             "alternative target layouts");
    fatal_if(targetEncodingPayloadBits == 0 || targetEncodingPayloadBits > 64,
             "PDIP target_encoding_payload_bits must be in [1, 64]");
    fatal_if(targetEncodingConfidenceBits == 0 ||
             targetEncodingConfidenceBits > 7,
             "PDIP target_encoding_confidence_bits must be in [1, 7]");
    fatal_if(rowReplacement != "max-confidence" &&
             rowReplacement != "max-confidence-coverage" &&
             rowReplacement != "sum-confidence" &&
             rowReplacement != "nru",
             "PDIP row_replacement must be max-confidence, "
             "max-confidence-coverage, sum-confidence, or nru");
    fatal_if(sourceRelativeTargetEncoding && targetAddressBits <= lBlkSize,
             "PDIP target_address_bits must exceed the cache-line offset");
    fatal_if((tableSets & (tableSets - 1)) != 0,
             "PDIP table_sets must be a power of two");
    fatal_if(fecPromotionDenominator == 0,
             "PDIP fec_promotion_denominator must be non-zero");
    fatal_if(fecFilterConfirmation && fecFilterEntries == 0,
             "PDIP fec_filter_entries must be non-zero when confirmation is enabled");
    fatal_if(fecBtbOwner && fecBtbOwner->fecBtbEnabled() && !fecBtbDecoder,
             "FEC-BTB requires an independent instruction decoder");
    if (targetDictionaryEnabled) {
        targetDictionary = std::make_unique<PDIPV1TargetDictionary>(
            targetDictionaryEntries, targetDictionaryAssoc, blkSize,
            targetDictionaryXorIndex);
        targetDictionaryPeakOccupancy = targetDictionary->occupancy();
    }
    initDebugDb();
    resteerTriggers.fill(MaxAddr);
    resteerTriggerPaddrs.fill(MaxAddr);
    resteerWindows.fill(0);
    resteerCauses.fill(TriggerCause::Resteer);
    resteerFtqDistances.fill(0);
    lastTakenBranches.fill(MaxAddr);
    lastTakenBranchPaddrs.fill(MaxAddr);
    lastMispredictSeq.fill(0);
    haveMispredictSeq.fill(false);
}

PriorityDirectedPrefetcher::~PriorityDirectedPrefetcher()
{
    closeDebugDb();
}

void
PriorityDirectedPrefetcher::initDebugDb()
{
    if (pdipDebugDb.empty())
        return;
    const int rc = sqlite3_open_v2(pdipDebugDb.c_str(), &debugDb,
        SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, nullptr);
    fatal_if(rc != SQLITE_OK, "Cannot open PDIP debug database %s: %s",
             pdipDebugDb.c_str(), debugDb ? sqlite3_errmsg(debugDb) : "unknown");
    const char *schema =
        "PRAGMA journal_mode=WAL;"
        "PRAGMA synchronous=OFF;"
        "CREATE TABLE IF NOT EXISTS dictionary_events("
        "id INTEGER PRIMARY KEY, epoch INTEGER, tick INTEGER, address INTEGER,"
        "set_idx INTEGER, event TEXT, hit INTEGER, allocated INTEGER, target_id INTEGER);"
        "CREATE TABLE IF NOT EXISTS dictionary_way_state("
        "event_id INTEGER, set_idx INTEGER, way INTEGER, valid INTEGER,"
        "target_line INTEGER, ref_count INTEGER, nru INTEGER);"
        "CREATE TABLE IF NOT EXISTS target_ref_events("
        "id INTEGER PRIMARY KEY, epoch INTEGER, tick INTEGER, trigger_addr INTEGER,"
        "target_line INTEGER, action TEXT, old_ref_count INTEGER, new_ref_count INTEGER);"
        "CREATE TABLE IF NOT EXISTS trigger_events("
        "id INTEGER PRIMARY KEY, epoch INTEGER, tick INTEGER, trigger_addr INTEGER, action TEXT);"
        "CREATE TABLE IF NOT EXISTS passive_fec_events("
        "id INTEGER PRIMARY KEY, epoch INTEGER, tick INTEGER, physical_line INTEGER,"
        "trigger_addr INTEGER, target_pc INTEGER, cause TEXT, timely_selected INTEGER,"
        "stall_cycles INTEGER, backend_stalled INTEGER, high_cost INTEGER,"
        "valid_trigger INTEGER, training_eligible INTEGER, sampled INTEGER,"
        "trained INTEGER);";
    char *error = nullptr;
    fatal_if(sqlite3_exec(debugDb, schema, nullptr, nullptr, &error) != SQLITE_OK,
             "Cannot create PDIP debug schema: %s", error ? error : "unknown");
    sqlite3_free(error);
    const std::array<std::pair<const char *, const char *>, 3> event_columns = {{
        {"training_eligible", "INTEGER NOT NULL DEFAULT 0"},
        {"sampled", "INTEGER NOT NULL DEFAULT 0"},
        {"trained", "INTEGER NOT NULL DEFAULT 0"},
    }};
    for (const auto &[name, type] : event_columns) {
        bool found = false;
        sqlite3_stmt *statement = nullptr;
        if (sqlite3_prepare_v2(debugDb,
                "PRAGMA table_info(passive_fec_events);", -1,
                &statement, nullptr) == SQLITE_OK) {
            while (sqlite3_step(statement) == SQLITE_ROW) {
                const auto *column = reinterpret_cast<const char *>(
                    sqlite3_column_text(statement, 1));
                if (column && std::string(column) == name) {
                    found = true;
                    break;
                }
            }
        }
        sqlite3_finalize(statement);
        if (!found) {
            const std::string alter =
                std::string("ALTER TABLE passive_fec_events ADD COLUMN ") +
                name + " " + type + ";";
            fatal_if(sqlite3_exec(debugDb, alter.c_str(), nullptr, nullptr,
                                  &error) != SQLITE_OK,
                     "Cannot extend PDIP FEC event schema: %s",
                     error ? error : "unknown");
            sqlite3_free(error);
            error = nullptr;
        }
    }
    if (callCondMonitorEnabled)
        callCondMonitor = std::make_unique<CallCondMonitor>(debugDb, blkSize, cpu);
}

void
PriorityDirectedPrefetcher::closeDebugDb()
{
    callCondMonitor.reset();
    if (debugDb) {
        sqlite3_exec(debugDb, "PRAGMA wal_checkpoint(TRUNCATE);", nullptr,
                     nullptr, nullptr);
        sqlite3_close(debugDb);
        debugDb = nullptr;
    }
}

void
PriorityDirectedPrefetcher::debugDictionaryEvent(
    const char *event, Addr address, unsigned set, int hit, int allocated,
    uint32_t target_id)
{
    if (!debugDb || !targetDictionary)
        return;
    sqlite3_exec(debugDb, "BEGIN;", nullptr, nullptr, nullptr);
    char *sql = sqlite3_mprintf(
        "INSERT INTO dictionary_events VALUES(NULL,%llu,%llu,%llu,%u,'%q',%d,%d,%u);",
        (unsigned long long)fecEpochIndex, (unsigned long long)curTick(),
        (unsigned long long)address, set, event, hit, allocated, target_id);
    sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
    sqlite3_free(sql);
    debugDbEventId = sqlite3_last_insert_rowid(debugDb);
    for (unsigned way = 0; way < targetDictionary->associativity(); ++way) {
        const auto state = targetDictionary->debugEntry(set, way);
        sql = sqlite3_mprintf(
            "INSERT INTO dictionary_way_state VALUES(%llu,%u,%u,%d,%llu,%u,%d);",
            (unsigned long long)debugDbEventId, set, way, state.valid,
            (unsigned long long)state.targetLine, state.refCount, state.nru);
        sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
        sqlite3_free(sql);
    }
    sqlite3_exec(debugDb, "COMMIT;", nullptr, nullptr, nullptr);
}

void
PriorityDirectedPrefetcher::debugRefEvent(const char *action, Addr trigger,
                                           Addr target, unsigned old_refs,
                                           unsigned new_refs)
{
    if (!debugDb)
        return;
    char *sql = sqlite3_mprintf(
        "INSERT INTO target_ref_events VALUES(NULL,%llu,%llu,%llu,%llu,'%q',%u,%u);",
        (unsigned long long)fecEpochIndex, (unsigned long long)curTick(),
        (unsigned long long)trigger, (unsigned long long)target, action,
        old_refs, new_refs);
    sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
    sqlite3_free(sql);
}

void
PriorityDirectedPrefetcher::debugTriggerEvent(const char *action, Addr trigger)
{
    if (!debugDb)
        return;
    char *sql = sqlite3_mprintf(
        "INSERT INTO trigger_events VALUES(NULL,%llu,%llu,%llu,'%q');",
        (unsigned long long)fecEpochIndex, (unsigned long long)curTick(),
        (unsigned long long)trigger, action);
    sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
    sqlite3_free(sql);
}

void
PriorityDirectedPrefetcher::debugPassiveFecEvent(
    Addr line, Addr trigger, Addr target_pc, unsigned cause,
    bool timely_selected, uint64_t stall_cycles, bool backend_stalled,
    bool high_cost, bool valid_trigger, bool training_eligible,
    bool sampled, bool trained)
{
    if (!debugDb)
        return;
    static constexpr std::array<const char *,
        static_cast<size_t>(TriggerCause::NumCauses)> names = {
            "no_control_flow", "last_taken", "resteer",
            "direction_mispredict", "btb_target_miss"
    };
    if (cause >= names.size())
        return;
    bool should_flush = false;
    {
        std::lock_guard<std::mutex> lock(passiveEventMutex);
        passiveFecEvents.push_back({fecEpochIndex, curTick(), line,
            trigger == MaxAddr ? 0 : trigger, target_pc, cause,
            timely_selected, stall_cycles, backend_stalled, high_cost,
            valid_trigger, training_eligible, sampled, trained});
        should_flush = passiveFecEvents.size() >= 4096;
    }
    if (should_flush)
        flushPassiveFecEvents();
}

void
PriorityDirectedPrefetcher::flushPassiveFecEvents()
{
    if (!debugDb)
        return;
    static constexpr std::array<const char *,
        static_cast<size_t>(TriggerCause::NumCauses)> names = {
            "no_control_flow", "last_taken", "resteer",
            "direction_mispredict", "btb_target_miss"
        };
    std::lock_guard<std::mutex> lock(passiveEventMutex);
    sqlite3_exec(debugDb, "BEGIN;", nullptr, nullptr, nullptr);
    for (const auto &event : passiveFecEvents) {
    char *sql = sqlite3_mprintf(
        "INSERT INTO passive_fec_events VALUES(NULL,%llu,%llu,%llu,%llu,%llu,'%q',%d,%llu,%d,%d,%d,%d,%d,%d);",
        (unsigned long long)event.epoch, (unsigned long long)event.tick,
        (unsigned long long)event.physicalLine,
        (unsigned long long)event.trigger,
        (unsigned long long)event.targetPc, names[event.cause],
        event.timelySelected ? 1 : 0,
        (unsigned long long)event.stallCycles,
        event.backendStalled ? 1 : 0, event.highCost ? 1 : 0,
        event.validTrigger ? 1 : 0, event.trainingEligible ? 1 : 0,
        event.sampled ? 1 : 0, event.trained ? 1 : 0);
        sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
        sqlite3_free(sql);
    }
    sqlite3_exec(debugDb, "COMMIT;", nullptr, nullptr, nullptr);
    passiveFecEvents.clear();
}

void
PriorityDirectedPrefetcher::resetStats()
{
    Base::resetStats();
    if (callCondMonitor)
        callCondMonitor->reset();
    if (monitorOnly && debugDb)
        sqlite3_exec(debugDb, "DELETE FROM passive_fec_events;",
                     nullptr, nullptr, nullptr);
    {
        std::lock_guard<std::mutex> lock(passiveEventMutex);
        passiveFecEvents.clear();
    }

    // Predictor state intentionally survives the warmup/measurement boundary,
    // but every structure below is an observation-only oracle. Clear it so the
    // final event-count and gap buckets describe only the reported interval.
    replacementShadow.clear();
    insertionShadow.clear();
    admissionLineHistory.clear();
    globalTargetCountHistogram.fill(0);
    globalConfidenceByTargetCountHistogram.fill(0);
    admissionCorrelationHistory.clear();
    admissionTargetTriggers.clear();
    admissionPendingFirstLookup.clear();
    fecBloomCorrelationHistory.clear();
    fecBloomShadowSeen.clear();
    fecBloomShadowOrder.clear();
    fecBloomShadowVectors.clear();
    bloomStatsFinalizedFecs = 0;
    fecLineHistory.clear();
    fecLineGapHistory.clear();
    fecLineGapStatsFinalizedFecs = 0;
    targetDictionaryPeakOccupancy = targetDictionary ?
        targetDictionary->occupancy() : 0;
    fecEpochSeen.clear();
    fecEpochLines.clear();
    prevFecEpochSeen.clear();
    prevFecEpochLines.clear();
    for (auto &recoveries : pendingBtbRecoveries)
        recoveries.clear();
    for (auto &fetches : pendingBtbTargetFetches)
        fetches.clear();

    // Do not discard live/in-flight PDIP provenance because notifyFill and the
    // FEC-BTB behavior rely on it. Exclude pre-reset requests from outcome
    // attribution instead.
    for (auto &[line, info] : pdipIssuedLines)
        info.countOutcomes = false;
    for (auto &[line, info] : pdipPrefetchedLines)
        info.countOutcomes = false;
}

void
PriorityDirectedPrefetcher::preDumpStats()
{
    Base::preDumpStats();
    flushPassiveFecEvents();
    if (callCondMonitor)
        callCondMonitor->dump();

    stats.btbTargetFetchPendingDetectedAtDump = 0;
    stats.btbTargetFetchPendingRedirectedAtDump = 0;
    for (const auto &fetches : pendingBtbTargetFetches) {
        for (const auto &fetch : fetches) {
            if (fetch.redirected)
                stats.btbTargetFetchPendingRedirectedAtDump++;
            else
                stats.btbTargetFetchPendingDetectedAtDump++;
        }
    }

    stats.admissionUniqueTargets = admissionTargetTriggers.size();
    stats.admissionUniqueCorrelations = admissionCorrelationHistory.size();
    stats.admissionCorrelationsOnMultiTriggerTargets = 0;
    for (size_t i = 0; i < 5; ++i)
        stats.admissionTargetTriggerFanout[i] = 0;
    for (const auto &[target, triggers] : admissionTargetTriggers) {
        stats.admissionTargetTriggerFanout[
            targetFanoutBucket(triggers.size())]++;
    }
    for (const auto &[correlation, history] : admissionCorrelationHistory) {
        const auto target = admissionTargetTriggers.find(correlation.target);
        if (target != admissionTargetTriggers.end() &&
            target->second.size() > 1) {
            stats.admissionCorrelationsOnMultiTriggerTargets++;
        }
    }

    // Reconstruct the four-bit PDIP target encoding from the complete
    // PDIP-eligible FEC stream. This remains independent of table capacity,
    // confirmation filtering, and training sampling, so an FDIP monitor run
    // characterizes the correlations PDIP would consume.
    std::unordered_map<Addr, std::vector<std::pair<Addr, uint64_t>>>
        trigger_targets;
    for (const auto &[correlation, history] : admissionCorrelationHistory) {
        trigger_targets[correlation.trigger].emplace_back(
            correlation.target, history.events);
    }
    stats.fecTargetsPerTrigger.reset();
    stats.fecTargetFrequency.reset();
    for (size_t bit = 0; bit < 4; ++bit)
        stats.fecMaskBitEvents[bit] = 0;
    for (size_t pattern = 0; pattern < 16; ++pattern)
        stats.fecMaskPatterns[pattern] = 0;
    for (auto &trigger_entry : trigger_targets) {
        auto &targets = trigger_entry.second;
        std::sort(targets.begin(), targets.end());
        size_t compact_targets = 0;
        for (size_t base_idx = 0; base_idx < targets.size();) {
            const Addr base = targets[base_idx].first;
            stats.fecTargetFrequency.sample(targets[base_idx].second);
            unsigned mask = 0;
            size_t next_idx = base_idx + 1;
            while (next_idx < targets.size()) {
                const Addr delta = targets[next_idx].first - base;
                if (delta > 4 * blkSize)
                    break;
                if (delta != 0 && delta % blkSize == 0) {
                    const unsigned offset = delta / blkSize;
                    if (offset >= 1 && offset <= 4) {
                        mask |= 1U << (offset - 1);
                        stats.fecMaskBitEvents[offset - 1] +=
                            targets[next_idx].second;
                    }
                }
                ++next_idx;
            }
            stats.fecMaskPatterns[mask]++;
            compact_targets++;
            base_idx = next_idx;
        }
        stats.fecTargetsPerTrigger.sample(compact_targets);
    }

    for (size_t i = 0;
         i < AdmissionCountBuckets * AdmissionGapBuckets; ++i) {
        stats.admissionFecLineCountGap[i] = 0;
        stats.admissionCorrelationCountGap[i] = 0;
    }
    for (size_t i = 0;
         i < AdmissionCountBuckets * AdmissionOutcomeBuckets; ++i) {
        stats.admissionOutcomesByCorrelationCount[i] = 0;
    }
    for (const auto &[target, history] : admissionLineHistory) {
        const size_t count = admissionCountBucket(history.events);
        for (size_t gap = 0; gap < AdmissionGapBuckets; ++gap) {
            stats.admissionFecLineCountGap[
                count * AdmissionGapBuckets + gap] += history.gaps[gap];
        }
    }
    for (const auto &[correlation, history] :
         admissionCorrelationHistory) {
        const size_t count = admissionCountBucket(history.events);
        for (size_t gap = 0; gap < AdmissionGapBuckets; ++gap) {
            stats.admissionCorrelationCountGap[
                count * AdmissionGapBuckets + gap] += history.gaps[gap];
        }
        for (size_t outcome = 0;
             outcome < AdmissionOutcomeBuckets; ++outcome) {
            stats.admissionOutcomesByCorrelationCount[
                count * AdmissionOutcomeBuckets + outcome] +=
                    history.outcomes[outcome];
        }
    }

    std::unordered_map<Addr, std::unordered_set<Addr>> live_target_triggers;
    for (const auto &set : table) {
        for (const auto &entry : set) {
            if (!entry.valid)
                continue;
            for (const auto &target : entry.targets)
                live_target_triggers[targetAddress(entry, target,
                                                    entry.trigger)].insert(entry.trigger);
        }
    }
    uint64_t multi_trigger_targets = 0;
    uint64_t duplicate_references = 0;
    uint64_t max_triggers = 0;
    for (const auto &[target, triggers] : live_target_triggers) {
        max_triggers = std::max<uint64_t>(max_triggers, triggers.size());
        if (triggers.size() > 1) {
            multi_trigger_targets++;
            duplicate_references += triggers.size() - 1;
        }
    }
    stats.admissionUniqueLiveTargets = live_target_triggers.size();
    stats.admissionLiveTargetsWithMultipleTriggers = multi_trigger_targets;
    stats.admissionLiveDuplicateTargetReferences = duplicate_references;
    stats.admissionMaxTriggersPerLiveTarget = max_triggers;
    stats.targetDictionaryLiveEntries = targetDictionary ?
        targetDictionary->occupancy() : 0;
    stats.targetDictionaryValidEntries = targetDictionary ?
        targetDictionary->validEntries() : 0;
    stats.targetDictionaryPeakEntries = targetDictionaryPeakOccupancy;
    for (size_t mode = 0; mode < 4; ++mode)
        stats.targetEncodingModeEntries[mode] = 0;
    for (size_t i = 0; i < 16; ++i)
        stats.targetEncodingConfidenceByTargetCount[i] = 0;
    for (size_t i = 0; i < 5; ++i)
        stats.targetEncodingGlobalTargetCount[i] = globalTargetCountHistogram[i];
    for (size_t i = 0; i < 20; ++i)
        stats.targetEncodingGlobalConfidenceByTargetCount[i] =
            globalConfidenceByTargetCountHistogram[i];
    if (sourceRelativeTargetEncoding) {
        for (const auto &set : table) {
            for (const auto &entry : set) {
                if (!entry.valid || entry.targets.empty())
                    continue;
                const unsigned capacity = targetCapacity(entry.targetEncodingBits);
                stats.targetEncodingModeEntries[capacity - 1]++;
                const size_t count = std::min<size_t>(entry.targets.size(), 4);
                for (const auto &target : entry.targets) {
                    const size_t confidence = std::min<size_t>(target.confidence, 3);
                    stats.targetEncodingConfidenceByTargetCount[
                        (count - 1) * 4 + confidence]++;
                }
            }
        }
    }
}

PriorityDirectedPrefetcher::TriggerCause
PriorityDirectedPrefetcher::classifyMispredict(const o3::DynInstPtr &inst) const
{
    if (!inst || !inst->isControl())
        return TriggerCause::Resteer;
    const bool predicted_taken = inst->readPredTaken();
    const bool actual_taken = inst->isUncondCtrl() ||
        inst->pcState().branching();
    // An actually taken branch with no BTB entry is a BTB-miss resteer even
    // though its effective prediction is fall-through/not-taken.
    const bool primary_btb_miss = inst->readPredPrimaryBtbHitValid() ?
        (!inst->readPredPrimaryBtbHit() &&
         (!inst->readPredVictimBtbHitValid() ||
          !inst->readPredVictimBtbHit())) :
        (inst->readPredBtbHitValid() && !inst->readPredBtbHit());
    if (actual_taken && primary_btb_miss) {
        return TriggerCause::BtbTargetMiss;
    }
    if (predicted_taken != actual_taken)
        return TriggerCause::DirectionMispredict;
    return TriggerCause::Resteer;
}

Tick
PriorityDirectedPrefetcher::nextPrefetchReadyTime() const
{
    return pfq.empty() ? MaxTick : pfq.front().readyTime;
}

size_t
PriorityDirectedPrefetcher::setIndex(Addr trigger) const
{
    return (trigger >> lBlkSize) & (tableSets - 1);
}

Addr
PriorityDirectedPrefetcher::tag(Addr trigger) const
{
    // Index bits and tag bits must not overlap. The previous encoding used
    // the low block-address bits for both, aliasing nearly every large binary.
    const Addr raw = trigger >> (lBlkSize + floorLog2(tableSets));
    return raw & ((Addr(1) << tagBits) - 1);
}

uint8_t
PriorityDirectedPrefetcher::triggerPosition(Addr trigger) const
{
    return useTriggerPosition ? static_cast<uint8_t>(trigger & 0x3f) : 0;
}

PriorityDirectedPrefetcher::Entry *
PriorityDirectedPrefetcher::find(Addr trigger)
{
    for (auto &entry : table[setIndex(trigger)]) {
        if (entry.valid && entry.tag == tag(trigger) &&
            entry.triggerPosition == triggerPosition(trigger)) {
            entry.nru = false;
            return &entry;
        }
    }
    return nullptr;
}

const PriorityDirectedPrefetcher::Entry *
PriorityDirectedPrefetcher::find(Addr trigger) const
{
    for (const auto &entry : table[setIndex(trigger)]) {
        if (entry.valid && entry.tag == tag(trigger) &&
            entry.triggerPosition == triggerPosition(trigger))
            return &entry;
    }
    return nullptr;
}

bool
PriorityDirectedPrefetcher::sample(unsigned probability)
{
    return probability == 100 ||
           (probability != 0 && rng->random<unsigned>(0, 99) < probability);
}

bool
PriorityDirectedPrefetcher::promoteFEC()
{
    return rng->random<unsigned>(0, fecPromotionDenominator - 1) == 0;
}

bool
PriorityDirectedPrefetcher::confirmTraining(Addr trigger, Addr target)
{
    if (!fecFilterConfirmation)
        return true;
    if (fecBloomFilter) {
        const FecCorrelation correlation{trigger, target};
        auto &correlation_history = fecBloomCorrelationHistory[correlation];
        if (correlation_history.events == 1) {
            stats.bloomCorrelationOneEvent--;
            if (correlation_history.firstRejected)
                stats.bloomSuppressedSingletons--;
            if (correlation_history.firstAdmitted)
                stats.bloomAdmittedSingletons--;
        }
        correlation_history.events++;
        if (correlation_history.events == 1)
            stats.bloomCorrelationOneEvent++;
        const auto l0_it = fecBloomL0.find(correlation);
        if (l0_it != fecBloomL0.end()) {
            fecBloomL0.erase(l0_it);
            const auto order_it = std::find(fecBloomL0Order.begin(),
                                            fecBloomL0Order.end(), correlation);
            if (order_it != fecBloomL0Order.end())
                fecBloomL0Order.erase(order_it);
            stats.fecFilterConfirmations++;
            stats.bloomL0Confirmations++;
            return true;
        }

        auto mix = [](uint64_t value) {
            value += 0x9e3779b97f4a7c15ULL;
            value = (value ^ (value >> 30)) * 0xbf58476d1ce4e5b9ULL;
            value = (value ^ (value >> 27)) * 0x94d049bb133111ebULL;
            return value ^ (value >> 31);
        };
        const uint64_t key = trigger ^ mix(target + 0x9e3779b97f4a7c15ULL);
        const FecBloomHashVector vector = [&]() {
            FecBloomHashVector result;
            for (unsigned seed = 0; seed < FecBloomHashes; ++seed)
                result.index[seed] = mix(key ^
                    (0xd6e8feb86659fd93ULL * (seed + 1))) &
                    (FecBloomBankBits[0] - 1);
            return result;
        }();
        const bool shadow_seen = fecBloomShadowSeen.count(correlation) != 0;
        if (!shadow_seen) {
            if (fecBloomShadowSeen.size() == FecBloomShadowEntries) {
                fecBloomShadowSeen.erase(fecBloomShadowOrder.front());
                fecBloomShadowOrder.pop_front();
            }
            fecBloomShadowSeen.insert(correlation);
            fecBloomShadowOrder.push_back(correlation);
        }
        const auto [vector_it, vector_inserted] =
            fecBloomShadowVectors.emplace(vector, 0);
        if (!vector_inserted && !shadow_seen)
            stats.bloomHashVectorCollisions++;
        vector_it->second++;
        for (unsigned seed = 0; seed < FecBloomHashes; ++seed) {
            for (unsigned previous = 0; previous < seed; ++previous) {
                if (vector.index[seed] == vector.index[previous])
                    stats.bloomHashPositionCollisions++;
            }
        }
        auto bankHit = [&](const std::vector<uint8_t> &bank) {
            for (unsigned seed = 0; seed < FecBloomHashes; ++seed) {
                const auto index = mix(key ^
                    (0xd6e8feb86659fd93ULL * (seed + 1))) & (bank.size() - 1);
                if (bank[index] == 0)
                    return false;
            }
            return true;
        };
        stats.bloomVictimQueries++;
        for (const auto &bank : fecBloomBanks) {
            if (bankHit(bank)) {
                stats.fecFilterConfirmations++;
                stats.bloomVictimConfirmations++;
                if (shadow_seen)
                    stats.bloomShadowTruePositives++;
                else
                    stats.bloomShadowFalsePositives++;
                if (correlation_history.events == 1) {
                    stats.bloomAdmittedSingletons++;
                    correlation_history.firstAdmitted = true;
                }
                return true;
            }
        }

        if (fecBloomL0.size() == FecBloomL0Entries) {
            const FecCorrelation victim = fecBloomL0Order.front();
            fecBloomL0Order.pop_front();
            fecBloomL0.erase(victim);
            const uint64_t victim_key = victim.trigger ^
                mix(victim.target + 0x9e3779b97f4a7c15ULL);
            auto &bank = fecBloomBanks[0];
            for (unsigned seed = 0; seed < FecBloomHashes; ++seed) {
                const auto index = mix(victim_key ^
                    (0xd6e8feb86659fd93ULL * (seed + 1))) & (bank.size() - 1);
                bank[index] = std::min<uint8_t>(3, bank[index] + 1);
            }
            stats.bloomVictimPromotions++;
        }
        if (fecBloomL0.insert(correlation).second) {
            fecBloomL0Order.push_back(correlation);
            stats.fecFilterAllocations++;
            stats.fecFilterDrops++;
            if (correlation_history.events == 1) {
                correlation_history.firstRejected = true;
                stats.bloomSuppressedSingletons++;
            }
        }
        return false;
    }
    const FecCorrelation correlation{trigger, target};
    const auto [it, inserted] = fecFilter.emplace(correlation, fecEpochIndex);
    if (inserted) {
        fecFilterOrder.push_back(correlation);
        stats.fecFilterAllocations++;
        stats.fecFilterDrops++;
        if (fecFilter.size() > fecFilterEntries) {
            fecFilter.erase(fecFilterOrder.front());
            fecFilterOrder.pop_front();
        }
        return false;
    }
    const uint64_t epoch_gap = fecEpochIndex - it->second;
    stats.fecConfirmationEpochs += epoch_gap;
    if (epoch_gap == 0)
        stats.fecConfirmSameEpoch++;
    else if (epoch_gap == 1)
        stats.fecConfirmAfter1Epoch++;
    else if (epoch_gap <= 3)
        stats.fecConfirmAfter2To3Epochs++;
    else if (epoch_gap <= 7)
        stats.fecConfirmAfter4To7Epochs++;
    else if (epoch_gap <= 15)
        stats.fecConfirmAfter8To15Epochs++;
    else
        stats.fecConfirmAfter16PlusEpochs++;
    fecFilter.erase(it);
    const auto order_it = std::find(
        fecFilterOrder.begin(), fecFilterOrder.end(), correlation);
    if (order_it != fecFilterOrder.end())
        fecFilterOrder.erase(order_it);
    stats.fecFilterConfirmations++;
    return true;
}

void
PriorityDirectedPrefetcher::recordFecLineObservation(Addr target)
{
    auto &history = admissionLineHistory[target];
    if (history.seen) {
        const uint64_t gap = fecEpochIndex - history.lastEpoch;
        history.gaps[admissionGapBucket(gap)]++;
    }
    history.events++;
    history.lastEpoch = fecEpochIndex;
    history.seen = true;
}

void
PriorityDirectedPrefetcher::recordCorrelationObservation(
    Addr trigger, Addr target)
{
    const FecCorrelation correlation{trigger, target};
    auto &history = admissionCorrelationHistory[correlation];
    if (history.seen) {
        const uint64_t gap = fecEpochIndex - history.lastEpoch;
        history.gaps[admissionGapBucket(gap)]++;
    }
    history.events++;
    history.lastEpoch = fecEpochIndex;
    history.seen = true;
    admissionTargetTriggers[target].insert(trigger);
}

void
PriorityDirectedPrefetcher::recordCorrelationOutcome(
    const FecCorrelation &correlation, unsigned outcome)
{
    assert(outcome < AdmissionOutcomeBuckets);
    auto history = admissionCorrelationHistory.find(correlation);
    if (history == admissionCorrelationHistory.end()) {
        stats.admissionOutcomesWithoutMeasuredCorrelation++;
        return;
    }
    history->second.outcomes[outcome]++;
}

size_t
PriorityDirectedPrefetcher::liveTargetReferenceCount(
    Addr target, const Entry *excluded) const
{
    size_t references = 0;
    for (const auto &set : table) {
        for (const auto &entry : set) {
            if (!entry.valid || &entry == excluded)
                continue;
            references += std::count_if(entry.targets.begin(),
                entry.targets.end(), [this, &entry, target](const Target &known) {
                    return targetAddress(entry, known, entry.trigger) == target;
                });
        }
    }
    return references;
}

Addr
PriorityDirectedPrefetcher::targetAddress(const Entry &entry,
                                          const Target &target,
                                          Addr trigger) const
{
    if (targetDictionaryEnabled)
        return targetDictionary->address(target.dictionaryId);
    if (!sourceRelativeTargetEncoding)
        return target.address;
    const Addr trigger_line = blockAddress(trigger) >> lBlkSize;
    // target.address is the zero-extended XOR delta between this lookup's
    // trigger line and the target line.
    return (trigger_line ^ target.address) << lBlkSize;
}

unsigned
PriorityDirectedPrefetcher::targetEncodingWidth(Addr source, Addr target) const
{
    const Addr difference = (blockAddress(source) >> lBlkSize) ^
                            (blockAddress(target) >> lBlkSize);
    return difference == 0 ? 0 : floorLog2(difference) + 1;
}

unsigned
PriorityDirectedPrefetcher::targetCapacity(unsigned code_bits) const
{
    const unsigned bits_per_target = code_bits + targetMaskBits +
        targetEncodingConfidenceBits;
    return std::clamp(targetEncodingPayloadBits / bits_per_target, 1U, 4U);
}

uint8_t
PriorityDirectedPrefetcher::maxTargetConfidence() const
{
    return (uint8_t(1) << targetEncodingConfidenceBits) - 1;
}

void
PriorityDirectedPrefetcher::updateTargetConfidence(
    const FecCorrelation &correlation, int delta)
{
    if (!sourceRelativeTargetEncoding || !targetEncodingUsefulnessFeedback)
        return;
    Entry *entry = find(correlation.trigger);
    if (!entry)
        return;
    const auto target = std::find_if(entry->targets.begin(), entry->targets.end(),
        [this, entry, &correlation](const Target &candidate) {
            return targetAddress(*entry, candidate, correlation.trigger) ==
                correlation.target;
        });
    if (target == entry->targets.end())
        return;
    if (delta > 0) {
        target->confidence = std::min<unsigned>(maxTargetConfidence(),
                                                 target->confidence + delta);
        stats.targetEncodingConfidenceIncrements++;
        recordGlobalTargetState(*entry);
    } else if (delta < 0) {
        const unsigned decrement = static_cast<unsigned>(-delta);
        target->confidence = target->confidence > decrement ?
            target->confidence - decrement : 0;
        stats.targetEncodingConfidenceDecrements++;
        if (target->confidence == 0) {
            entry->targets.erase(target);
            recomputeTargetEncodingWidth(*entry);
            stats.targetEncodingConfidenceInvalidations++;
        }
    }
    if (delta < 0)
        recordGlobalTargetState(*entry);
}

void
PriorityDirectedPrefetcher::recordGlobalTargetState(const Entry &entry)
{
    const size_t count = std::min<size_t>(entry.targets.size(), 4);
    globalTargetCountHistogram[count]++;
    if (count == 0)
        return;
    for (const auto &target : entry.targets) {
        const size_t confidence = std::min<size_t>(target.confidence, 3);
        globalConfidenceByTargetCountHistogram[(count - 1) * 4 + confidence]++;
        globalConfidenceByTargetCountHistogram[16 + confidence]++;
    }
}

void
PriorityDirectedPrefetcher::setTargetEncodingWidth(Entry &entry,
                                                    unsigned code_bits)
{
    if (!sourceRelativeTargetEncoding || entry.targetEncodingBits == code_bits)
        return;
    // Stored XOR deltas are zero-extended when the common width grows, so
    // no saved source VA is needed to preserve their values.
    entry.targetEncodingBits = code_bits;
}

void
PriorityDirectedPrefetcher::recomputeTargetEncodingWidth(Entry &entry)
{
    if (!sourceRelativeTargetEncoding)
        return;
    unsigned code_bits = 0;
    for (const auto &target : entry.targets) {
        if (!targetDictionaryEnabled && target.address != 0)
            code_bits = std::max<unsigned>(code_bits,
                static_cast<unsigned>(floorLog2(target.address) + 1));
    }
    setTargetEncodingWidth(entry, code_bits);
}

void
PriorityDirectedPrefetcher::releaseTarget(Target &target, Addr trigger)
{
    if (targetDictionaryEnabled &&
        target.dictionaryId != PDIPV1TargetDictionary::InvalidTargetID) {
        const Addr address = targetDictionary->address(target.dictionaryId);
        const unsigned old_refs = targetDictionary->references(target.dictionaryId);
        targetDictionary->release(target.dictionaryId);
        debugRefEvent("release", trigger, address, old_refs, old_refs - 1);
        target.dictionaryId = PDIPV1TargetDictionary::InvalidTargetID;
    }
}

void
PriorityDirectedPrefetcher::clearTargets(Entry &entry)
{
    for (auto &target : entry.targets)
        releaseTarget(target, entry.trigger);
    entry.targets.clear();
    entry.targetEncodingBits = 0;
}

bool
PriorityDirectedPrefetcher::train(Addr trigger, Addr target, bool *sampled)
{
    if (sampled)
        *sampled = false;
    // Stable targets do not need to consume the full training budget on every
    // recurrence. Keep a small refresh probability so usefulness feedback can
    // still recover after a workload phase change.
    unsigned effective_training_probability = trainingProbability;
    if (const Entry *existing = find(trigger); existing &&
        sourceRelativeTargetEncoding) {
        for (const auto &known : existing->targets) {
            if (targetAddress(*existing, known, trigger) == target &&
                known.confidence == maxTargetConfidence()) {
                effective_training_probability = std::max<unsigned>(
                    1, trainingProbability / 4);
                break;
            }
        }
    }
    const bool selected = sample(effective_training_probability);
    if (sampled)
        *sampled = selected;
    if (blockAddress(trigger) == target)
        return false;
    recordCorrelationObservation(trigger, target);
    if (!selected || !confirmTraining(trigger, target))
        return false;
    Entry *entry = find(trigger);
    if (auto it = replacementShadow.find(trigger);
        it != replacementShadow.end() && !it->second.reinserted) {
        it->second.reinserted = true;
        const uint64_t gap = fecEpochIndex - it->second.epoch;
        stats.replacementVictimsReinserted++;
        stats.admissionVictimReinsertGap[lifetimeGapBucket(gap)]++;
    }
    if (entry)
        stats.admissionConfirmedExistingTriggerUpdates++;
    if (!entry) {
        stats.admissionConfirmedNewTriggerAllocations++;
        auto &set = table[setIndex(trigger)];
        auto victim = std::find_if(set.begin(), set.end(),
            [](const Entry &candidate) { return !candidate.valid; });
        const bool allocate_invalid = victim != set.end();
        if (allocate_invalid)
            stats.admissionAllocatedIntoInvalidWay++;
        if (victim == set.end()) {
            stats.admissionAllocationsCausingReplacement++;
            if (rowReplacement == "max-confidence") {
                // Derive row quality from the live target confidences rather
                // than storing a redundant row-level utility counter. NRU
                // breaks equal-score ties.
                victim = std::min_element(set.begin(), set.end(),
                    [](const Entry &left, const Entry &right) {
                        const auto score = [](const Entry &entry) {
                            uint8_t best = 0;
                            for (const auto &target : entry.targets)
                                best = std::max(best, target.confidence);
                            return best;
                        };
                        const uint8_t left_score = score(left);
                        const uint8_t right_score = score(right);
                        if (left_score != right_score)
                            return left_score < right_score;
                        return left.nru && !right.nru;
                    });
            } else if (rowReplacement == "max-confidence-coverage") {
                // Prefer the strongest target first. Among rows with the
                // same strongest confidence, retain more targets at that
                // confidence, then use total confidence as a finer tie-break.
                victim = std::min_element(set.begin(), set.end(),
                    [](const Entry &left, const Entry &right) {
                        struct Score {
                            uint8_t max_confidence = 0;
                            uint8_t max_count = 0;
                            uint8_t confidence_sum = 0;
                        };
                        const auto score = [](const Entry &entry) {
                            Score result;
                            for (const auto &target : entry.targets) {
                                result.confidence_sum += target.confidence;
                                if (target.confidence > result.max_confidence) {
                                    result.max_confidence = target.confidence;
                                    result.max_count = 1;
                                } else if (target.confidence == result.max_confidence) {
                                    result.max_count++;
                                }
                            }
                            return result;
                        };
                        const Score left_score = score(left);
                        const Score right_score = score(right);
                        if (left_score.max_confidence != right_score.max_confidence)
                            return left_score.max_confidence < right_score.max_confidence;
                        if (left_score.max_count != right_score.max_count)
                            return left_score.max_count < right_score.max_count;
                        if (left_score.confidence_sum != right_score.confidence_sum)
                            return left_score.confidence_sum < right_score.confidence_sum;
                        return left.nru && !right.nru;
                    });
            } else if (rowReplacement == "sum-confidence") {
                // Every retained target contributes to row quality. Do not
                // normalize by encoding capacity: a row with more confident
                // targets provides more coverage and must not tie a row with
                // only one target at the same per-target confidence.
                victim = std::min_element(set.begin(), set.end(),
                    [](const Entry &left, const Entry &right) {
                        const auto confidence_sum = [](const Entry &entry) {
                            unsigned sum = 0;
                            for (const auto &target : entry.targets)
                                sum += target.confidence;
                            return sum;
                        };
                        const unsigned left_sum = confidence_sum(left);
                        const unsigned right_sum = confidence_sum(right);
                        if (left_sum != right_sum)
                            return left_sum < right_sum;
                        return left.nru && !right.nru;
                    });
            } else {
                victim = std::find_if(set.begin(), set.end(),
                    [](const Entry &candidate) { return candidate.nru; });
                if (victim == set.end()) {
                    for (auto &candidate : set)
                        candidate.nru = true;
                    victim = set.begin();
                }
            }
            stats.tableReplacements++;
            if (victim->valid) {
                debugTriggerEvent("trigger_replace", victim->trigger);
                ReplacementVictim record;
                record.epoch = fecEpochIndex;
                record.eventCount = victim->eventCount;
                record.targetCount = victim->targets.size();
                replacementShadow[victim->trigger] = record;
                stats.replacementVictimsTotal++;
                if (record.eventCount <= 4)
                    stats.replacementVictimsOneToFourEvents++;
                else if (record.eventCount <= 16)
                    stats.replacementVictimsFiveToSixteenEvents++;
                else
                    stats.replacementVictimsSeventeenPlusEvents++;
            }
            if (auto pending = admissionPendingFirstLookup.find(
                    victim->trigger);
                pending != admissionPendingFirstLookup.end()) {
                const uint64_t gap = fecEpochIndex - pending->second;
                stats.admissionEvictedBeforeFirstLookup++;
                stats.admissionInsertionToEvictionGap[
                    lifetimeGapBucket(gap)]++;
                admissionPendingFirstLookup.erase(pending);
            }
            if (insertionShadow.erase(victim->trigger))
                stats.replacementDeadInsertions++;
        }
        entry = &*victim;
        entry->valid = true;
        entry->trigger = trigger;
        entry->tag = tag(trigger);
        entry->triggerPosition = triggerPosition(trigger);
        entry->nru = false;
        entry->eventCount = 0;
        clearTargets(*entry);
        stats.tableInsertions++;
        insertionShadow[trigger] = fecEpochIndex;
        admissionPendingFirstLookup[trigger] = fecEpochIndex;
    }
    entry->nru = false;

    auto dictionary_lookup = [this](Addr address) {
        stats.targetDictionaryLookups++;
        auto result = targetDictionary->findOrAllocate(address);
        if (result.hit) {
            stats.targetDictionaryHits++;
        } else {
            stats.targetDictionaryMisses++;
            if (result.allocated)
                stats.targetDictionaryAllocations++;
            else
                stats.targetDictionarySetFull++;
        }
        targetDictionaryPeakOccupancy = std::max(
            targetDictionaryPeakOccupancy, targetDictionary->occupancy());
        debugDictionaryEvent(result.hit ? "hit" :
                             (result.allocated ? "allocate" : "set_full"),
                             address, result ? targetDictionary->setIndexFor(result.id) :
                             targetDictionary->setIndexForAddress(address),
                             result.hit, result.allocated, result.id);
        return result;
    };

    // Check every exact reference before range merging. Otherwise a target
    // matching a later edge could be absorbed into an earlier edge's mask.
    for (auto &known : entry->targets) {
        if (target == targetAddress(*entry, known, trigger)) {
            known.confidence = std::min<unsigned>(maxTargetConfidence(),
                                                   known.confidence + 1);
            entry->eventCount++;
            stats.trainingEvents++;
            recordGlobalTargetState(*entry);
            return true;
        }
    }

    for (auto &known : entry->targets) {
        const Addr known_address = targetAddress(*entry, known, trigger);

        if (target > known_address &&
            target <= known_address + targetMaskBits * blkSize) {
            const unsigned offset = (target - known_address) / blkSize;
            known.mask |= Addr(1) << (offset - 1);
            known.confidence = std::min<unsigned>(maxTargetConfidence(),
                                                   known.confidence + 1);
            entry->eventCount++;
            stats.trainingEvents++;
            recordGlobalTargetState(*entry);
            return true;
        }

        // Keep the target address as the lowest line in the compact range.
        // This also lets a later-observed earlier line merge into a target
        // already stored in the table.
        if (target < known_address &&
            known_address - target <= targetMaskBits * blkSize) {
            const unsigned shift = (known_address - target) / blkSize;
            const Addr mask_limit = (Addr(1) << targetMaskBits) - 1;
            if (targetDictionaryEnabled) {
                auto result = dictionary_lookup(target);
                if (!result)
                    return false;
                const auto old_id = known.dictionaryId;
                const Addr old_address = targetDictionary->address(old_id);
                const unsigned old_refs = targetDictionary->references(old_id);
                targetDictionary->release(old_id);
                targetDictionary->retain(result.id);
                debugRefEvent("rebase_release", trigger, old_address,
                              old_refs, old_refs - 1);
                debugRefEvent("rebase_retain", trigger, target,
                              targetDictionary->references(result.id) - 1,
                              targetDictionary->references(result.id));
                known.dictionaryId = result.id;
                known.address = 0;
                known.mask = ((known.mask << shift) |
                              (Addr(1) << (shift - 1))) & mask_limit;
                targetDictionaryPeakOccupancy = std::max(
                    targetDictionaryPeakOccupancy,
                    targetDictionary->occupancy());
                stats.targetDictionaryRebases++;
            } else {
                known.mask = (known.mask << shift) & mask_limit;
                if (sourceRelativeTargetEncoding) {
                    const unsigned code_bits = std::max<unsigned>(
                        entry->targetEncodingBits,
                        targetEncodingWidth(trigger, target));
                    setTargetEncodingWidth(*entry, code_bits);
                    known.address = ((blockAddress(trigger) >> lBlkSize) ^
                        (target >> lBlkSize)) &
                        ((Addr(1) << code_bits) - 1);
                } else {
                    known.address = target;
                }
            }
            known.confidence = std::min<unsigned>(maxTargetConfidence(),
                                                   known.confidence + 1);
            entry->eventCount++;
            stats.trainingEvents++;
            recordGlobalTargetState(*entry);
            return true;
        }
    }
    PDIPV1TargetDictionary::LookupResult dictionary_result;
    if (targetDictionaryEnabled) {
        dictionary_result = dictionary_lookup(target);
        if (!dictionary_result)
            return false;
    }
    if (sourceRelativeTargetEncoding) {
        const unsigned code_bits = std::max<unsigned>(
            entry->targetEncodingBits,
            targetEncodingWidth(trigger, target));
        setTargetEncodingWidth(*entry, code_bits);
        const unsigned capacity = targetCapacity(code_bits);
        while (entry->targets.size() >= capacity) {
            const auto victim = std::min_element(entry->targets.begin(),
                entry->targets.end(), [](const Target &left, const Target &right) {
                    return left.confidence < right.confidence;
                });
            entry->targets.erase(victim);
            stats.targetEncodingVictimEvictions++;
        }
        // EIP recomputes the common mode when a destination is evicted. It
        // can reopen slots if the removed destination needed the widest code.
        recomputeTargetEncodingWidth(*entry);
        setTargetEncodingWidth(*entry, std::max<unsigned>(
            entry->targetEncodingBits,
            targetEncodingWidth(trigger, target)));
    } else if (entry->targets.size() == targetsPerEntry) {
        releaseTarget(entry->targets.front(), entry->trigger);
        entry->targets.erase(entry->targets.begin());
    }
    // V1 already has an exact reverse-reference count in the dictionary.
    // Keep the legacy table scan only for the address-in-entry layout.
    const bool target_already_referenced = targetDictionaryEnabled ?
        targetDictionary->references(dictionary_result.id) != 0 :
        liveTargetReferenceCount(target, entry) != 0;
    if (target_already_referenced)
        stats.admissionTargetInsertionsAlreadyReferenced++;
    Target new_target;
    if (targetDictionaryEnabled) {
        const unsigned old_refs = targetDictionary->references(dictionary_result.id);
        new_target.dictionaryId = dictionary_result.id;
        targetDictionary->retain(dictionary_result.id);
        debugRefEvent(target_already_referenced ? "retain_shared" : "retain",
                      trigger, target, old_refs, old_refs + 1);
        targetDictionaryPeakOccupancy = std::max(
            targetDictionaryPeakOccupancy, targetDictionary->occupancy());
    } else {
        new_target.address = sourceRelativeTargetEncoding ?
            ((blockAddress(trigger) >> lBlkSize) ^ (target >> lBlkSize)) &
                ((Addr(1) << entry->targetEncodingBits) - 1) : target;
    }
    // A target added to an established trigger must be observed once more
    // before it is eligible for issue. The first target of a new trigger is
    // immediately usable so the predictor can bootstrap.
    const bool established_trigger = entry->eventCount != 0 ||
        entry->targets.size() != 0;
    new_target.confidence = established_trigger ? 0 : 1;
    entry->targets.push_back(new_target);
    entry->eventCount++;
    stats.trainingEvents++;
    recordGlobalTargetState(*entry);
    return true;
}

void
PriorityDirectedPrefetcher::enqueue(
    Addr address, Addr trigger, Addr origin_target, ThreadID tid,
    o3::FTSeqNum ftn, uint8_t target_offset)
{
    if (sourceRelativeTargetEncoding) {
        if (std::any_of(translationq.begin(), translationq.end(),
                [address, tid](const auto &request) {
                    return request.addr == address && request.tid == tid;
                }))
            return;
        if (translationq.size() >= tqSize) {
            stats.targetTranslationQueueFull++;
            return;
        }
        auto *state = findFTQByNum(ftn, tid);
        const bool btb_miss_trigger = state &&
            state->cause == TriggerCause::BtbTargetMiss;
        translationq.emplace_back(*this, address, trigger, origin_target,
                                  tid, ftn, target_offset, btb_miss_trigger);
        stats.targetTranslationRequests++;
        translationq.back().startTranslation();
        return;
    }
    if (pfq.size() >= pfqSize) {
        stats.droppedQueue++;
        return;
    }
    if (std::any_of(pfq.begin(), pfq.end(), [address](const auto &r) {
            return r.addr == address;
        }))
        return;
    if (cacheSnoop && cache && cache->inCache(address, false)) {
        stats.droppedCacheSnoop++;
        stats.pdipIcacheHitCandidates++;
        const Addr line = blockAddress(address);
        // A later lookup of a line that PDIP itself filled remains in the
        // prefetch-fill cohort; do not also classify it as pre-existing.
        if (pdipPrefetchedLines.find(line) == pdipPrefetchedLines.end()) {
            const bool inserted =
                pdipIcacheHitLines.emplace(line, false).second;
            if (inserted)
                stats.pdipIcacheHitLines++;
        }
        return;
    }
    if (cacheSnoop && cache && cache->inMissQueue(address, false)) {
        stats.droppedCacheSnoop++;
        return;
    }
    auto *state = findFTQByNum(ftn, tid);
    const bool btb_miss_trigger = state &&
        state->cause == TriggerCause::BtbTargetMiss;
    pfq.emplace_back(*this, address, trigger, origin_target, tid, ftn,
                     target_offset,
                     btb_miss_trigger);
    pfq.back().createPkt();
    pfq.back().readyTime = curTick() + latency;
    if (state) {
        if (state->resteerPath)
            stats.issuedResteerTargets++;
        else
            stats.issuedLastTakenTargets++;
    }
}

void
PriorityDirectedPrefetcher::issueTargets(Addr trigger, ThreadID tid,
                                         o3::FTSeqNum ftn)
{
    if (monitorOnly)
        return;
    stats.tableLookups++;
    if (auto it = replacementShadow.find(trigger);
        it != replacementShadow.end() && !it->second.reused) {
        it->second.reused = true;
        const uint64_t gap = fecEpochIndex - it->second.epoch;
        stats.replacementVictimsReused++;
        stats.admissionVictimReuseGap[lifetimeGapBucket(gap)]++;
        if (gap <= 1)
            stats.replacementVictimsReusedWithin1Epoch++;
        if (gap <= 4)
            stats.replacementVictimsReusedWithin4Epochs++;
    }
    Entry *entry = find(trigger);
    if (!entry) {
        stats.predictorMisses++;
        return;
    }
    if (auto pending = admissionPendingFirstLookup.find(trigger);
        pending != admissionPendingFirstLookup.end()) {
        const uint64_t gap = fecEpochIndex - pending->second;
        stats.admissionConfirmationToFirstLookupGap[
            lifetimeGapBucket(gap)]++;
        admissionPendingFirstLookup.erase(pending);
    }
    if (entry && insertionShadow.erase(trigger))
        stats.replacementUsefulInsertions++;
    stats.predictorHits++;
    if (cache && cache->numFreeMSHRs() <= int(minFreeMSHRs)) {
        stats.droppedMSHR++;
        return;
    }
    std::vector<const Target *> selected_targets;
    selected_targets.reserve(entry->targets.size());
    for (const auto &target : entry->targets)
        selected_targets.push_back(&target);
    if (sourceRelativeTargetEncoding) {
        std::stable_sort(selected_targets.begin(), selected_targets.end(),
            [](const Target *left, const Target *right) {
                return left->confidence > right->confidence;
            });
        // Every target must be confirmed once. Additional compressed targets
        // still require saturated confidence before adding traffic.
        selected_targets.erase(
            std::remove_if(selected_targets.begin(), selected_targets.end(),
                           [](const Target *target) {
                               return target->confidence < 1;
                           }),
            selected_targets.end());
        const size_t default_targets = std::min<size_t>(2,
                                                         selected_targets.size());
        selected_targets.erase(
            std::remove_if(selected_targets.begin() + default_targets,
                           selected_targets.end(),
                           [this](const Target *target) {
                               return target->confidence < maxTargetConfidence();
                           }),
            selected_targets.end());
    }
    for (const auto *target : selected_targets) {
        const Addr address = targetAddress(*entry, *target, trigger);
        stats.candidates++;
        enqueue(address, trigger, address, tid, ftn);
        for (unsigned bit = 0; bit < targetMaskBits; ++bit) {
            if (target->mask & (Addr(1) << bit)) {
                stats.candidates++;
                enqueue(address + (bit + 1) * blkSize,
                        trigger, address, tid, ftn,
                        static_cast<uint8_t>(bit + 1));
            }
        }
    }
}

void
PriorityDirectedPrefetcher::notifyFTQInsert(const o3::FetchTargetPtr &ft)
{
    if (!enabled)
        return;
    if (callCondMonitor)
        callCondMonitor->ftqInsert(ft);
    const Addr start = blockAddress(ft->startAddress());
    const Addr end = blockAddress(ft->endAddress());
    const ThreadID tid = ft->getTid();
    auto &recoveries = pendingBtbRecoveries[tid];
    for (const auto &recovery : recoveries) {
        const uint64_t cycles = (curTick() - recovery.start) / clockPeriod();
        switch (recovery.cohort) {
          case BtbRecoveryCohort::PdipIcacheHit:
            stats.btbRecoverySamplesPdipIcacheHit++;
            stats.btbRecoveryCyclesPdipIcacheHit += cycles;
            break;
          case BtbRecoveryCohort::PdipPrefetchFill:
            stats.btbRecoverySamplesPdipPrefetchFill++;
            stats.btbRecoveryCyclesPdipPrefetchFill += cycles;
            break;
          case BtbRecoveryCohort::Other:
            stats.btbRecoverySamplesOther++;
            stats.btbRecoveryCyclesOther += cycles;
            break;
        }
    }
    recoveries.clear();
    Addr trigger = MaxAddr;
    Addr trigger_paddr = MaxAddr;
    bool resteer_path = false;
    TriggerCause cause = TriggerCause::NoControlFlow;
    if (resteerWindows[tid] != 0) {
        trigger = resteerTriggers[tid];
        trigger_paddr = resteerTriggerPaddrs[tid];
        --resteerWindows[tid];
        resteer_path = true;
        cause = resteerCauses[tid];
    } else {
        trigger = lastTakenBranches[tid];
        trigger_paddr = lastTakenBranchPaddrs[tid];
        cause = trigger == MaxAddr ? TriggerCause::NoControlFlow :
                                     TriggerCause::LastTaken;
    }
    FTQState state;
    state.ftn = ft->ftNum();
    state.start = start;
    state.end = end;
    state.trigger = trigger;
    state.triggerPaddr = trigger_paddr;
    state.tid = tid;
    state.resteerPath = resteer_path;
    state.cause = cause;
    if (cause == TriggerCause::BtbTargetMiss)
        state.btbMissDistance = resteerFtqDistances[tid];
    if (resteer_path)
        ++resteerFtqDistances[tid];

    // Avoid overwriting metadata if a producer reuses an FTQ sequence number.
    auto stale = ftqs.find(ft->ftNum());
    if (stale != ftqs.end()) {
        discardPendingMisses(stale->second);
        ftqs.erase(stale);
    }
    ftqs[ft->ftNum()] = std::move(state);
    stats.ftqInsertions++;
    // The PDIP controller receives the BTB-hit branch block. When no BTB
    // branch ends this fetch target, its NIP is the target's start block.
    const bool branch_lookup = ft->isExitBranch(ft->endAddress());
    if (useTriggerPosition && !branch_lookup) {
        stats.positionUnavailableLookups++;
        return;
    }
    const Addr lookup = useTriggerPosition ? ft->endAddress() :
        blockAddress(branch_lookup ? ft->endAddress() : ft->startAddress());
    if (timelyTrigger) {
        timelyTriggerHistory.push_back({
            ft->ftNum(), tid, lookup, curTick()
        });
        while (timelyTriggerHistory.size() > timelyTriggerHistoryEntries)
            timelyTriggerHistory.pop_front();
    }
    if (branch_lookup)
        stats.branchBlockLookups++;
    else
        stats.nipLookups++;
    issueTargets(lookup, tid, ft->ftNum());
}

bool
PriorityDirectedPrefetcher::selectTimelyTrigger(
    const FTQState &state, const MissState &miss, Addr &trigger)
{
    if (miss.refillTick == MaxTick || miss.refillTick < miss.missTick) {
        stats.timelyTriggerNoRefill++;
        return false;
    }

    // A target prefetch sees approximately the same lower-level latency as
    // this demand miss. Select the latest lookup which precedes the demand by
    // at least that measured refill interval; later lookups cannot hide it.
    const Tick required_lead = miss.refillTick - miss.missTick;
    const Tick deadline = miss.missTick >= required_lead ?
        miss.missTick - required_lead : 0;
    for (auto it = timelyTriggerHistory.rbegin();
         it != timelyTriggerHistory.rend(); ++it) {
        if (it->tid != state.tid || it->squashed ||
            it->lookup == MaxAddr || it->insertTick > deadline)
            continue;
        trigger = it->lookup;
        stats.timelyTriggerFecs++;
        stats.timelyTriggerLeadCycles.sample(
            (miss.missTick - it->insertTick) / clockPeriod());
        return true;
    }
    stats.timelyTriggerNoEligibleHistory++;
    return false;
}

void
PriorityDirectedPrefetcher::notifyFTQRemove(const o3::FetchTargetPtr &ft)
{
    auto it = ftqs.find(ft->ftNum());
    if (it == ftqs.end())
        return;
    recentFtqs.push_back(std::move(it->second));
    ftqs.erase(it);
    recentFtqIndex[ft->ftNum()] = &recentFtqs.back();
    stats.ftqRemovals++;
    retireOldFTQs();
}

void
PriorityDirectedPrefetcher::finalizeFEC(FTQState &state, Addr retired_pc)
{
    const Addr retired_block = blockAddress(retired_pc);
    for (auto &miss : state.misses) {
        // A demand miss becomes an FEC only after an instruction from that
        // exact cache line retires on the correct path.
        if (miss.finalized || miss.pc != retired_block)
            continue;

        miss.finalized = true;
        retirePendingMiss(miss.pc);
        stats.retiredMisses++;
        // The paper defines an FEC as a correct-path retired L1I miss that
        // actually exposed one or more front-end bubbles. High cost and
        // IQ-empty are stricter filters for PDIP-table training, not for the
        // FEC classification itself.
        if (miss.decodeStallCycles == 0) {
            stats.filteredNoDecodeStall++;
            continue;
        }
        // Statistics reset at the warmup/measurement boundary while the
        // prefetcher object persists. Clear observation-only history at the
        // first post-reset FEC so its final buckets match stats.txt.
        if (fecBloomFilter && bloomStatsFinalizedFecs > stats.finalizedFECs.value())
            fecBloomCorrelationHistory.clear();
        if (fecLineGapStatsFinalizedFecs > stats.finalizedFECs.value())
            fecLineGapHistory.clear();
        stats.finalizedFECs++;
        const auto cause = static_cast<size_t>(state.cause);
        auto record_fec_event = [&](Addr trigger, bool valid_trigger,
                                    bool training_eligible,
                                    bool sampled = false, bool trained = false) {
            debugPassiveFecEvent(blockAddress(miss.address), trigger, miss.pc,
                cause, false, miss.decodeStallCycles, miss.backendStalled,
                miss.decodeStallCycles > highCostCycles, valid_trigger,
                training_eligible, sampled, trained);
        };
        if (monitorOnly)
            record_fec_event(state.trigger, state.trigger != MaxAddr, false);
        if (monitorOnly && state.trigger != MaxAddr)
            recordCorrelationObservation(state.trigger, miss.address);
        if (fecBloomFilter)
            bloomStatsFinalizedFecs = stats.finalizedFECs.value();
        fecLineGapStatsFinalizedFecs = stats.finalizedFECs.value();
        recordFecLineObservation(blockAddress(miss.address));
        // Count every confirmed FEC event over the whole simulation. This is
        // intentionally separate from fecEpochs: multiple FECs may occur in
        // one epoch and must not be called one-shot.
        auto &fec_history = fecLineHistory[blockAddress(miss.address)];
        const auto old_events = fec_history.fecEvents;
        if (old_events == 1) stats.fecLinesOneEvent--;
        else if (old_events == 2) stats.fecLinesTwoEvents--;
        else if (old_events >= 3 && old_events <= 4) stats.fecLinesThreeToFourEvents--;
        else if (old_events >= 5 && old_events <= 16) stats.fecLinesFiveToSixteenEvents--;
        else if (old_events >= 17) stats.fecLinesSeventeenPlusEvents--;
        fec_history.fecEvents++;
        const auto new_events = fec_history.fecEvents;
        if (new_events == 1) stats.fecLinesOneEvent++;
        else if (new_events == 2) stats.fecLinesTwoEvents++;
        else if (new_events <= 4) stats.fecLinesThreeToFourEvents++;
        else if (new_events <= 16) stats.fecLinesFiveToSixteenEvents++;
        else stats.fecLinesSeventeenPlusEvents++;
        // Count every adjacent pair of FEC occurrences for the physical line.
        // This remains valid in monitor-only FDIP mode because it is before
        // all PDIP training and predictor-state gates.
        auto &gap_history = fecLineGapHistory[blockAddress(miss.address)];
        if (gap_history.seen) {
            const uint64_t gap = fecEpochIndex - gap_history.lastFecEpoch;
            stats.fecLineRepeatPairs++;
            stats.fecLineRepeatEpochs += gap;
            if (gap == 0)
                stats.fecLineRepeatSameEpoch++;
            else if (gap == 1)
                stats.fecLineRepeatAfter1Epoch++;
            else if (gap <= 3)
                stats.fecLineRepeatAfter2To3Epochs++;
            else if (gap <= 7)
                stats.fecLineRepeatAfter4To7Epochs++;
            else if (gap <= 15)
                stats.fecLineRepeatAfter8To15Epochs++;
            else
                stats.fecLineRepeatAfter16PlusEpochs++;
        }
        gap_history.lastFecEpoch = fecEpochIndex;
        gap_history.seen = true;
        stats.fecLinesByCause[cause]++;
        stats.decodeStallCyclesByCause[cause] += miss.decodeStallCycles;
        if (state.btbMissDistance != NoBtbMissDistance) {
            const auto bucket = state.btbMissDistance == 0 ?
                BtbMissDistanceBucket::Direct :
                state.btbMissDistance <= 3 ? BtbMissDistanceBucket::Ftq1To3 :
                state.btbMissDistance <= 7 ? BtbMissDistanceBucket::Ftq4To7 :
                BtbMissDistanceBucket::Ftq8To23;
            stats.btbMissToFecDistance[static_cast<size_t>(bucket)]++;
            if (bucket == BtbMissDistanceBucket::Direct)
                stats.directBtbMissFecs++;
        }
        if (cache)
            cache->markFEC(miss.address, false);
        // FEC metadata is shared by PDIP and EMISSARY. The line is promoted
        // only after retirement confirms it as an FEC, never merely because
        // PDIP predicted it as a future target.
        if (fecCache)
            fecCache->markFEC(miss.address, false, promoteFEC());

        // PDIP calls an FEC high-cost only when it causes more than ten
        // decode-starvation cycles (not ten or more).
        const bool high_cost = miss.decodeStallCycles > highCostCycles;
        if (!high_cost) {
            stats.filteredLowCost++;
            if (!monitorOnly)
                record_fec_event(state.trigger, state.trigger != MaxAddr, false);
            continue;
        }
        stats.highCostFecsByCause[cause]++;
        if (state.btbMissDistance != NoBtbMissDistance) {
            const auto bucket = state.btbMissDistance == 0 ?
                BtbMissDistanceBucket::Direct :
                state.btbMissDistance <= 3 ? BtbMissDistanceBucket::Ftq1To3 :
                state.btbMissDistance <= 7 ? BtbMissDistanceBucket::Ftq4To7 :
                BtbMissDistanceBucket::Ftq8To23;
            stats.btbMissToHighCostFecDistance[static_cast<size_t>(bucket)]++;
            if (bucket == BtbMissDistanceBucket::Direct)
                stats.directBtbMissHighCostFecs++;
        }
        // This is an observational breakdown counter.  Unlike the training
        // gate below, it must retain its IQ-empty meaning even when a run
        // deliberately disables the backend-stall training filter.
        if (miss.backendStalled)
            stats.highCostIqEmptyFecsByCause[cause]++;
        if (miss.backendStalled && state.btbMissDistance != NoBtbMissDistance) {
            const auto bucket = state.btbMissDistance == 0 ?
                BtbMissDistanceBucket::Direct :
                state.btbMissDistance <= 3 ? BtbMissDistanceBucket::Ftq1To3 :
                state.btbMissDistance <= 7 ? BtbMissDistanceBucket::Ftq4To7 :
                BtbMissDistanceBucket::Ftq8To23;
            stats.btbMissToHighCostIqEmptyFecDistance[static_cast<size_t>(bucket)]++;
            if (bucket == BtbMissDistanceBucket::Direct)
                stats.directBtbMissHighCostIqEmptyFecs++;
        }
        if (requireBackendStall && !miss.backendStalled) {
            stats.filteredNoBackendStall++;
            if (!monitorOnly)
                record_fec_event(state.trigger, state.trigger != MaxAddr, false);
            continue;
        }
        Addr training_trigger = state.trigger;
        const bool timely_trigger = timelyTrigger &&
            selectTimelyTrigger(state, miss, training_trigger);
        if (training_trigger == MaxAddr) {
            if (!monitorOnly)
                record_fec_event(training_trigger, false, false);
            continue;
        }
        if (monitorOnly) {
            // Preserve FDIP behavior while exposing the PDIP-eligible
            // (trigger, target) stream to observation-only diagnostics.  Do
            // not call train(): a passive monitor must never allocate table
            // state, confirm a Bloom entry, or issue a PDIP prefetch.
            if (!sourceRelativeTargetEncoding &&
                miss.address >= (Addr(1) << targetAddressBits)) {
                stats.targetAddressOverflows++;
                continue;
            }
            continue;
        }
        stats.criticalBlocks++;
        if (!timely_trigger) {
            if (state.resteerPath)
                stats.resteerTriggers++;
            else
                stats.lastTakenTriggers++;
        }
        if (!sourceRelativeTargetEncoding &&
            miss.address >= (Addr(1) << targetAddressBits)) {
            stats.targetAddressOverflows++;
            record_fec_event(training_trigger, true, false);
            continue;
        }
        // Relative coding is entirely virtual: both `trigger` and `miss.pc`
        // come from the FTQ/request-PC domain. The resulting VA is translated
        // only when it is issued to the physical L1I.
        bool sampled = false;
        const bool trained = train(training_trigger, miss.pc, &sampled);
        record_fec_event(training_trigger, true, true, sampled, trained);
    }
}

void
PriorityDirectedPrefetcher::retirePendingMiss(Addr pc)
{
    auto pending = pendingMissBlocks.find(pc);
    assert(pending != pendingMissBlocks.end());
    assert(pending->second != 0);
    if (--pending->second == 0)
        pendingMissBlocks.erase(pending);
}

void
PriorityDirectedPrefetcher::discardPendingMisses(const FTQState &state)
{
    for (const auto &miss : state.misses) {
        if (!miss.finalized)
            retirePendingMiss(miss.pc);
    }
}

void
PriorityDirectedPrefetcher::notifyFTQSquash(const o3::FetchTargetPtr &ft)
{
    if (timelyTrigger) {
        for (auto &entry : timelyTriggerHistory) {
            if (entry.ftn == ft->ftNum())
                entry.squashed = true;
        }
    }
    auto state = ftqs.find(ft->ftNum());
    if (state != ftqs.end()) {
        discardPendingMisses(state->second);
        ftqs.erase(state);
        if (lastCommitFTQValid && lastCommitFTN == ft->ftNum())
            lastCommitFTQValid = false;
    }
    if (!squashPrefetches)
        return;
    for (auto it = pfq.begin(); it != pfq.end();) {
        if (it->ftn == ft->ftNum()) {
            if (it->pkt)
                delete it->pkt;
            it = pfq.erase(it);
            stats.squashed++;
        } else {
            ++it;
        }
    }
    // A translation callback owns its queue entry. Retain a squashed request
    // until that callback completes, then drop it before packet creation.
    for (auto &request : translationq) {
        if (request.ftn == ft->ftNum()) {
            request.canceled = true;
            stats.squashed++;
        }
    }
}

void
PriorityDirectedPrefetcher::notifyCacheMiss(const CacheAccessProbeArg &arg)
{
    if (!enabled || !arg.pkt || !arg.pkt->req ||
        !arg.pkt->req->isInstFetch() || arg.pkt->req->isPrefetch())
        return;

    stats.instCacheMisses++;
    // FTQ ranges are virtual instruction PCs. The packet address has already
    // been translated to physical by the time the L1I emits its miss probe,
    // so use the request PC to compare addresses in the same domain.
    const auto &req = arg.pkt->req;
    if (!req->hasPC())
        return;
    const ThreadID tid = req->hasContextId() ?
        cpu->contextToThread(req->contextId()) : InvalidThreadID;
    const Addr block = blockAddress(req->getPC());
    const Addr paddr = req->hasPaddr() ?
        blockAddress(req->getPaddr()) : MaxAddr;
    if (req->hasPaddr()) {
        if (auto issued = pdipIssuedLines.find(paddr);
            issued != pdipIssuedLines.end() &&
            issued->second.countOutcomes && !issued->second.lateSeen) {
            issued->second.lateSeen = true;
            stats.admissionLatePrefetches++;
            recordCorrelationOutcome(issued->second.correlation, 1);
        }
    }
    if (tid != InvalidThreadID && req->hasPaddr())
        fetchPcToPaddr[tid][block] = paddr;
    if (tid != InvalidThreadID && req->hasPaddr())
        fetchPaddrToPc[tid][paddr] = block;
    FTQState *matched_state = nullptr;
    for (auto &entry : ftqs) {
        auto &state = entry.second;
        if ((tid == InvalidThreadID || state.tid == tid) &&
            block >= state.start && block <= state.end) {
            matched_state = &state;
            break;
        }
    }
    if (matched_state) {
        const auto known = std::find_if(matched_state->misses.begin(),
            matched_state->misses.end(), [block](const MissState &miss) {
                return miss.pc == block;
            });
        if (known == matched_state->misses.end()) {
            matched_state->misses.push_back({block, paddr, curTick()});
            pendingMissBlocks[block]++;
        }
        stats.missesMatchedFTQ++;
        return;
    }

    // The FTQ entry may have been popped before this asynchronous cache miss
    // reaches the probe. Prefer the newest matching consumed entry.
    for (auto state = recentFtqs.rbegin(); state != recentFtqs.rend(); ++state) {
        if ((tid == InvalidThreadID || state->tid == tid) &&
            block >= state->start && block <= state->end) {
            const auto known = std::find_if(state->misses.begin(),
                state->misses.end(), [block](const MissState &miss) {
                    return miss.pc == block;
                });
            if (known == state->misses.end()) {
                state->misses.push_back({block, paddr, curTick()});
                pendingMissBlocks[block]++;
            }
            stats.missesMatchedFTQ++;
            stats.missesMatchedRecentFTQ++;
            return;
        }
    }
    stats.missesUnmatchedFTQ++;
}

void
PriorityDirectedPrefetcher::notifyCacheHit(const CacheAccessProbeArg &arg)
{
    if (!enabled || !arg.pkt || !arg.pkt->req ||
        !arg.pkt->req->isInstFetch() || arg.pkt->req->isPrefetch())
        return;

    const auto &req = arg.pkt->req;
    if (!req->hasPC() || !req->hasPaddr())
        return;
    const ThreadID tid = req->hasContextId() ?
        cpu->contextToThread(req->contextId()) : InvalidThreadID;
    const Addr line = blockAddress(req->getPaddr());
    if (auto prefetched = pdipPrefetchedLines.find(line);
        prefetched != pdipPrefetchedLines.end() &&
        prefetched->second.countOutcomes && !prefetched->second.usefulSeen &&
        arg.cache.hasBeenPrefetched(req->getPaddr(), arg.pkt->isSecure(),
                                    requestorId)) {
        prefetched->second.usefulSeen = true;
        stats.admissionTimelyUsefulPrefetches++;
        recordCorrelationOutcome(prefetched->second.correlation, 0);
        updateTargetConfidence(prefetched->second.correlation, 1);
    }
    if (tid != InvalidThreadID)
        fetchPcToPaddr[tid][blockAddress(req->getPC())] =
            blockAddress(req->getPaddr());
    if (tid != InvalidThreadID)
        fetchPaddrToPc[tid][blockAddress(req->getPaddr())] =
            blockAddress(req->getPC());
}

void
PriorityDirectedPrefetcher::notifyFill(const CacheAccessProbeArg &arg)
{
    if (!enabled || !arg.pkt)
        return;

    // The fill packet retains the original demand request. Record its actual
    // miss-to-refill interval before handling PDIP's own prefetch provenance.
    if (arg.pkt->req && arg.pkt->req->isInstFetch() &&
        !arg.pkt->req->isPrefetch() && arg.pkt->req->hasPC() &&
        arg.pkt->req->hasPaddr()) {
        if (auto *miss = findDecodeStallMiss(arg.pkt->req))
            miss->refillTick = curTick();
    }

    const Addr line = blockAddress(arg.pkt->getAddr());
    auto issued = pdipIssuedLines.find(line);
    if (issued == pdipIssuedLines.end())
        return;
    const PrefetchedLineInfo info = issued->second;
    pdipIssuedLines.erase(issued);
    pdipIcacheHitLines.erase(line);
    pdipPrefetchedLines[line] = info;
    stats.pdipPrefetchFills++;
    stats.pdipPrefetchFilledLines++;
    const auto offset = std::min<uint8_t>(info.targetOffset, 4);
    stats.pdipPrefetchFillsByOffset[offset]++;
    if (info.btbMissTrigger)
        stats.btbMissTriggeredPdipFillsByOffset[offset]++;
    if (!fecBtbOwner || !fecBtbOwner->fecBtbEnabled())
        return;

    // Every line issued for a FEC, including mask successors, is a candidate.
    // Successor lines may contain a later BTB-miss branch.
    stats.fecBtbPrefetchFills++;
    stats.fecBtbPrefetchFillsByOffset[offset]++;
    if (info.tid == InvalidThreadID || info.tid >= o3::MaxThreads) {
        stats.fecBtbNoVirtualAddress++;
        stats.fecBtbNoVirtualAddressByOffset[offset]++;
        return;
    }
    const auto mapping = fetchPaddrToPc[info.tid].find(line);
    if (mapping == fetchPaddrToPc[info.tid].end()) {
        stats.fecBtbNoVirtualAddress++;
        stats.fecBtbNoVirtualAddressByOffset[offset]++;
        return;
    }
    if (!arg.pkt->hasData() || arg.pkt->getSize() < blkSize) {
        stats.fecBtbCrossLineStops++;
        stats.fecBtbCrossLineStopsByOffset[offset]++;
        return;
    }
    predecodeFilledFecLine(info.tid, mapping->second,
                            arg.pkt->getConstPtr<uint8_t>(), blkSize, offset);
}

void
PriorityDirectedPrefetcher::predecodeFilledFecLine(
    ThreadID tid, Addr vaddr, const uint8_t *data, size_t size,
    uint8_t targetOffset)
{
    if (!fecBtbDecoder || tid == InvalidThreadID || tid >= cpu->numContexts())
        return;

    ThreadContext *tc = cpu->getContext(tid);
    InstDecoder *live_decoder = tc->getDecoderPtr();
    if (!live_decoder)
        return;

    // Keep all predecode progress private while copying the current ISA mode.
    fecBtbDecoder->takeOverFrom(live_decoder);
    fecBtbDecoder->reset();
    std::unique_ptr<PCStateBase> pc(tc->getIsaPtr()->newPCState(vaddr));
    const Addr line_end = vaddr + size;
    const size_t chunk_size = fecBtbDecoder->moreBytesSize();
    if (!chunk_size)
        return;

    stats.fecBtbDecodedLines++;
    stats.fecBtbDecodedLinesByOffset[targetOffset]++;
    struct DecodedBranch
    {
        StaticInstPtr inst;
        std::unique_ptr<PCStateBase> pc;
    };
    std::vector<DecodedBranch> decoded_branches;
    unsigned line_branch_count = 0;
    bool stopped_at_line_end = false;
    while (pc->instAddr() < line_end) {
        fecBtbDecoder->reset();
        Addr fetch_addr = pc->instAddr() & fecBtbDecoder->pcMask();
        bool decoded = false;
        while (fetch_addr >= vaddr && fetch_addr + chunk_size <= line_end) {
            std::memcpy(fecBtbDecoder->moreBytesPtr(),
                        data + (fetch_addr - vaddr), chunk_size);
            fecBtbDecoder->moreBytes(*pc, fetch_addr);
            if (!fecBtbDecoder->instReady()) {
                fetch_addr += chunk_size;
                continue;
            }

            const Addr old_pc = pc->instAddr();
            StaticInstPtr inst = fecBtbDecoder->decode(*pc);
            if (inst) {
                auto predecode_inst = [this, tid, targetOffset,
                                        &decoded_branches, &line_branch_count](
                    const StaticInstPtr &decoded_inst,
                    const PCStateBase &decoded_pc) {
                    const auto branch_type =
                        branch_prediction::getBranchType(decoded_inst);
                    stats.fecBtbDecodedInstructions++;
                    stats.fecBtbDecodedInstructionsByBranchType[
                        static_cast<size_t>(branch_type)]++;
                    if (branch_type != branch_prediction::BranchType::NoBranch) {
                        ++line_branch_count;
                        decoded_branches.push_back(
                            {decoded_inst,
                             std::unique_ptr<PCStateBase>(decoded_pc.clone())});
                    }
                };

                // x86 puts control-flow flags on the constituent micro-op,
                // normally the final one, rather than on the Macroop returned
                // by Decoder::decode(). Predecode each constituent micro-op,
                // but do not execute its micro-PC control flow: macrocode can
                // contain internal loops which are irrelevant to BTB targets.
                if (inst->isMacroop()) {
                    const auto *macroop =
                        dynamic_cast<const X86ISA::MacroopBase *>(inst.get());
                    if (!macroop) {
                        // ROM-backed macro-ops require execution-time state to
                        // follow their microcode control flow. They cannot be
                        // safely predecoded from an isolated cache line.
                        stats.fecBtbUnsupportedMacroops++;
                        pc->advance();
                        decoded = true;
                        break;
                    }
                    // The generated x86 macro-op array is finite (currently
                    // at most 85 entries); retain a hard bound for malformed
                    // decoder output without following internal micro-PC jumps.
                    constexpr unsigned max_macro_microops = 256;
                    bool macro_complete = false;
                    std::vector<StaticInstPtr> macro_microops;
                    for (MicroPC micro_pc = 0;
                         micro_pc < max_macro_microops; ++micro_pc) {
                        StaticInstPtr microop =
                            inst->fetchMicroop(micro_pc);
                        if (!microop)
                            break;
                        macro_microops.push_back(microop);
                        if (microop->isLastMicroop()) {
                            macro_complete = true;
                            break;
                        }
                    }
                    if (macro_complete) {
                        for (const StaticInstPtr &microop : macro_microops)
                            predecode_inst(microop, *pc);
                    } else {
                        // Some x86 macro-ops transfer into microcode whose
                        // path depends on execution-time state. Do not place
                        // a speculative entry from an incomplete sequence.
                        stats.fecBtbUnsupportedMacroops++;
                    }
                    // decode() set npc using the architectural instruction
                    // size. Move over the macro-op once, without executing it.
                    pc->advance();
                } else {
                    predecode_inst(inst, *pc);
                    inst->advancePC(*pc);
                }
            }
            if (!inst) {
                break;
            }
            if (pc->instAddr() <= old_pc) {
                stopped_at_line_end = true;
                decoded = true;
                break;
            }
            decoded = true;
            break;
        }
        if (!decoded) {
            stopped_at_line_end = true;
            break;
        }
    }
    // A single branch is safe to expose immediately. Multi-branch and
    // partially decoded lines start at zero and must gain commit confidence.
    const bool only_branch = !stopped_at_line_end && line_branch_count == 1;
    for (const auto &branch : decoded_branches) {
        if (fecBtbOwner->predecodeFecBtbBranch(
                tid, branch.inst, *branch.pc, only_branch)) {
            stats.fecBtbBranchesInserted++;
            stats.fecBtbBranchesInsertedByOffset[targetOffset]++;
        }
    }
    if (stopped_at_line_end) {
        stats.fecBtbCrossLineStops++;
        stats.fecBtbCrossLineStopsByOffset[targetOffset]++;
    }
}

void
PriorityDirectedPrefetcher::notifyEvict(const CacheDataUpdateProbeArg &arg)
{
    const Addr line = blockAddress(arg.addr);
    if (auto prefetched = pdipPrefetchedLines.find(line);
        prefetched != pdipPrefetchedLines.end()) {
        if (prefetched->second.countOutcomes &&
            !prefetched->second.usefulSeen) {
            stats.admissionUnusedPrefetches++;
            recordCorrelationOutcome(prefetched->second.correlation, 2);
            updateTargetConfidence(prefetched->second.correlation, -1);
        }
        pdipPrefetchedLines.erase(prefetched);
    }
    pdipIcacheHitLines.erase(line);
}

PriorityDirectedPrefetcher::MissState *
PriorityDirectedPrefetcher::findDecodeStallMiss(const RequestPtr &req)
{
    if (!req)
        return nullptr;

    const ThreadID tid = req->hasContextId() ?
        cpu->contextToThread(req->contextId()) : InvalidThreadID;
    const Addr pc = blockAddress(req->getPC());
    const Addr address = blockAddress(req->getPaddr());
    auto match = [pc, address, tid](FTQState &state) -> MissState * {
        if (tid != InvalidThreadID && state.tid != tid)
            return nullptr;
        for (auto &miss : state.misses) {
            if (!miss.finalized && miss.pc == pc && miss.address == address)
                return &miss;
        }
        return nullptr;
    };

    for (auto &entry : ftqs) {
        if (auto *miss = match(entry.second))
            return miss;
    }
    for (auto it = recentFtqs.rbegin(); it != recentFtqs.rend(); ++it) {
        if (auto *miss = match(*it))
            return miss;
    }
    return nullptr;
}

void
PriorityDirectedPrefetcher::notifyDecodeIcacheStall(const RequestPtr &req)
{
    if (!enabled)
        return;

    if (auto *miss = findDecodeStallMiss(req)) {
        ++miss->decodeStallCycles;
        miss->lastDecodeStallTick = curTick();
        stats.decodeStallEvents++;
    }
}

PriorityDirectedPrefetcher::FTQState *
PriorityDirectedPrefetcher::findFTQ(Addr pc, ThreadID tid)
{
    const Addr block = blockAddress(pc);
    for (auto &entry : ftqs) {
        auto &state = entry.second;
        if (state.tid == tid && block >= state.start && block <= state.end)
            return &state;
    }
    for (auto it = recentFtqs.rbegin(); it != recentFtqs.rend(); ++it) {
        if (it->tid == tid && block >= it->start && block <= it->end)
            return &*it;
    }
    return nullptr;
}

PriorityDirectedPrefetcher::FTQState *
PriorityDirectedPrefetcher::findFTQByNum(o3::FTSeqNum ftn, ThreadID tid)
{
    auto live = ftqs.find(ftn);
    if (live != ftqs.end() && live->second.tid == tid)
        return &live->second;
    auto recent = recentFtqIndex.find(ftn);
    if (recent != recentFtqIndex.end() && recent->second->tid == tid)
        return recent->second;
    return nullptr;
}

void
PriorityDirectedPrefetcher::retireOldFTQs()
{
    while (recentFtqs.size() > RecentFTQWindow) {
        recentFtqIndex.erase(recentFtqs.front().ftn);
        discardPendingMisses(recentFtqs.front());
        recentFtqs.pop_front();
    }
}

void
PriorityDirectedPrefetcher::notifyMispredict(const o3::DynInstPtr &inst)
{
    if (!enabled || !inst)
        return;
    const ThreadID tid = inst->threadNumber;
    if (haveMispredictSeq[tid] && lastMispredictSeq[tid] == inst->seqNum)
        return;
    haveMispredictSeq[tid] = true;
    lastMispredictSeq[tid] = inst->seqNum;

    auto &target_fetches = pendingBtbTargetFetches[tid];
    if (ignoreReturns && inst->isReturn())
        return;

    const auto cause = classifyMispredict(inst);
    if (cause == TriggerCause::BtbTargetMiss) {
        BtbRecoveryCohort recovery_cohort = BtbRecoveryCohort::Other;
        const Addr pcLine = blockAddress(inst->pcState().instAddr());
        auto mapping = fetchPcToPaddr[tid].find(pcLine);
        if (mapping == fetchPcToPaddr[tid].end()) {
            stats.btbMissesOnUnknownLines++;
        } else {
            stats.btbMissesOnKnownLines++;
            auto prefetched = pdipPrefetchedLines.find(mapping->second);
            if (prefetched != pdipPrefetchedLines.end()) {
                recovery_cohort = BtbRecoveryCohort::PdipPrefetchFill;
                stats.btbMissesOnPrefetchedLines++;
                if (!prefetched->second.btbMissSeen) {
                    prefetched->second.btbMissSeen = true;
                    stats.pdipPrefetchFilledLinesWithBtbMiss++;
                }
                stats.btbMissesOnPrefetchedLineOffset[
                    std::min<uint8_t>(prefetched->second.targetOffset, 4)]++;
                if (prefetched->second.btbMissTrigger) {
                    stats.btbMissesOnBtbMissTriggeredPdipLines++;
                    stats.btbMissesOnBtbMissTriggeredPdipLinesByOffset[
                        std::min<uint8_t>(
                            prefetched->second.targetOffset, 4)]++;
                    const auto branch_type =
                        branch_prediction::getBranchType(inst->staticInst);
                    stats.btbMissesOnBtbMissTriggeredPdipLinesByBranchType[
                        static_cast<size_t>(branch_type)]++;
                }
            } else if (auto cache_hit =
                           pdipIcacheHitLines.find(mapping->second);
                       cache_hit != pdipIcacheHitLines.end()) {
                recovery_cohort = BtbRecoveryCohort::PdipIcacheHit;
                stats.btbMissesOnNonPrefetchedLines++;
                stats.btbMissesOnPdipIcacheHitLines++;
                if (!cache_hit->second) {
                    cache_hit->second = true;
                    stats.pdipIcacheHitLinesWithBtbMiss++;
                }
            } else {
                stats.btbMissesOnNonPrefetchedLines++;
            }
        }
        auto &recoveries = pendingBtbRecoveries[tid];
        recoveries.push_back({curTick(), recovery_cohort});
        stats.btbRecoveryMaxPending = std::max<uint64_t>(
            stats.btbRecoveryMaxPending.value(), recoveries.size());

        switch (recovery_cohort) {
          case BtbRecoveryCohort::PdipIcacheHit:
            stats.btbTargetFetchDetectedPdipIcacheHit++;
            break;
          case BtbRecoveryCohort::PdipPrefetchFill:
            stats.btbTargetFetchDetectedPdipPrefetchFill++;
            break;
          case BtbRecoveryCohort::Other:
            stats.btbTargetFetchDetectedOther++;
            break;
        }
        target_fetches.push_back(
            {curTick(), MaxAddr, inst->seqNum, recovery_cohort, false});
        stats.btbTargetFetchMaxPending = std::max<uint64_t>(
            stats.btbTargetFetchMaxPending.value(), target_fetches.size());
    }
    resteerTriggers[tid] = useTriggerPosition ?
        inst->pcState().instAddr() : blockAddress(inst->pcState().instAddr());
    const Addr resteer_block = blockAddress(inst->pcState().instAddr());
    const auto resteer_paddr = fetchPcToPaddr[tid].find(resteer_block);
    resteerTriggerPaddrs[tid] = resteer_paddr == fetchPcToPaddr[tid].end() ?
        MaxAddr : resteer_paddr->second;
    resteerCauses[tid] = cause;
    resteerFtqDistances[tid] = 0;
    // The default O3 FDIP configuration has a 24-entry FTQ. Keep the trigger
    // only over this refill window; later misses use the last-taken fallback.
    resteerWindows[tid] = 24;
}

void
PriorityDirectedPrefetcher::notifyFetchRedirect(
    const std::pair<o3::DynInstPtr, Addr> &redirect)
{
    const auto &inst = redirect.first;
    if (!enabled || !inst)
        return;
    auto &fetches = pendingBtbTargetFetches[inst->threadNumber];
    auto match = std::find_if(fetches.begin(), fetches.end(),
        [&inst](const auto &pending) {
            return pending.branchSeq == inst->seqNum;
        });
    for (auto it = fetches.begin(); it != fetches.end(); ++it) {
        if (it == match)
            continue;
        if (it->redirected)
            stats.btbTargetFetchSuperseded++;
        else
            stats.btbTargetFetchDetectedNotApplied++;
    }
    if (match == fetches.end()) {
        fetches.clear();
        return;
    }

    PendingBtbTargetFetch selected = *match;
    fetches.clear();
    selected.target = redirect.second;
    selected.redirected = true;
    switch (selected.cohort) {
      case BtbRecoveryCohort::PdipIcacheHit:
        stats.btbTargetFetchStartsPdipIcacheHit++;
        break;
      case BtbRecoveryCohort::PdipPrefetchFill:
        stats.btbTargetFetchStartsPdipPrefetchFill++;
        break;
      case BtbRecoveryCohort::Other:
        stats.btbTargetFetchStartsOther++;
        break;
    }
    fetches.push_back(selected);
}

void
PriorityDirectedPrefetcher::notifyFetch(const o3::DynInstPtr &inst)
{
    if (!enabled || !inst)
        return;
    auto &fetches = pendingBtbTargetFetches[inst->threadNumber];
    for (auto it = fetches.begin(); it != fetches.end();) {
        if (!it->redirected || inst->seqNum <= it->branchSeq ||
            inst->pcState().instAddr() != it->target) {
            ++it;
            continue;
        }
        const uint64_t cycles = (curTick() - it->start) / clockPeriod();
        switch (it->cohort) {
          case BtbRecoveryCohort::PdipIcacheHit:
            stats.btbTargetFetchSamplesPdipIcacheHit++;
            stats.btbTargetFetchCyclesPdipIcacheHit += cycles;
            break;
          case BtbRecoveryCohort::PdipPrefetchFill:
            stats.btbTargetFetchSamplesPdipPrefetchFill++;
            stats.btbTargetFetchCyclesPdipPrefetchFill += cycles;
            break;
          case BtbRecoveryCohort::Other:
            stats.btbTargetFetchSamplesOther++;
            stats.btbTargetFetchCyclesOther += cycles;
            break;
        }
        it = fetches.erase(it);
    }
}

void
PriorityDirectedPrefetcher::notifyCommit(const o3::DynInstPtr &inst)
{
    if (!enabled || !inst)
        return;
    if (callCondMonitor)
        callCondMonitor->commit(inst);
    const ThreadID tid = inst->threadNumber;
    if (++fecEpochCommits > FecEpochCommits)
        rollFecEpoch();
    // This callback observes only architecturally committed instructions, so
    // it is the sole update point for FEC-BTB confidence.
    if (fecBtbOwner && fecBtbOwner->fecBtbEnabled() && inst->isControl()) {
        const bool actual_taken = !inst->isCondCtrl() ||
            inst->pcState().branching();
        fecBtbOwner->fecBtbCommitBranch(
            tid, inst->staticInst, inst->pcState().instAddr(), actual_taken);
    }
    const bool actual_taken = inst->isControl() &&
        (!inst->isCondCtrl() || inst->pcState().branching());
    if (actual_taken && !(ignoreReturns && inst->isReturn())) {
        lastTakenBranches[tid] = useTriggerPosition ?
            inst->pcState().instAddr() : blockAddress(inst->pcState().instAddr());
        const Addr branch_block = blockAddress(inst->pcState().instAddr());
        const auto branch_paddr = fetchPcToPaddr[tid].find(branch_block);
        lastTakenBranchPaddrs[tid] = branch_paddr == fetchPcToPaddr[tid].end() ?
            MaxAddr : branch_paddr->second;
    }
    const Addr committed_block = blockAddress(inst->pcState().instAddr());
    // FEC targets are physical cache lines. Commit PCs are virtual, so use
    // the L1I translation observed for this line when forming the epoch set.
    const auto paddr = fetchPcToPaddr[tid].find(committed_block);
    const Addr committed_fec_line = paddr == fetchPcToPaddr[tid].end() ?
        committed_block : paddr->second;
    fecEpochSeen.insert(committed_fec_line);
    if (pendingMissBlocks.find(committed_block) == pendingMissBlocks.end())
        return;
    FTQState *state = nullptr;
    if (lastCommitFTQValid && lastCommitTid == tid &&
        committed_block >= lastCommitStart &&
        committed_block <= lastCommitEnd) {
        state = findFTQByNum(lastCommitFTN, tid);
    }
    if (!state)
        state = findFTQ(committed_block, tid);
    if (state) {
        lastCommitFTQValid = true;
        lastCommitFTN = state->ftn;
        lastCommitStart = state->start;
        lastCommitEnd = state->end;
        lastCommitTid = tid;
        const bool fec = std::any_of(state->misses.begin(), state->misses.end(),
            [committed_block](const MissState &miss) {
                return miss.pc == committed_block && miss.decodeStallCycles;
            });
        if (fec)
            fecEpochLines.insert(committed_fec_line);
        finalizeFEC(*state, inst->pcState().instAddr());
    }
}

void
PriorityDirectedPrefetcher::rollFecEpoch()
{
    ++fecEpochIndex;
    if (fecBloomFilter) {
        // Promote counters to the next, slower bank before clearing the
        // expired bank. This is a bank-level victim operation: individual
        // correlations remain implicit in the Bloom hash positions.
        for (size_t bank = 0; bank < FecBloomBankCount; ++bank) {
            if (fecEpochIndex % FecBloomBankEpochs[bank] != 0)
                continue;
            if (bank + 1 < FecBloomBankCount) {
                auto &src = fecBloomBanks[bank];
                auto &dst = fecBloomBanks[bank + 1];
                for (size_t i = 0; i < src.size(); ++i) {
                    if (!src[i])
                        continue;
                    const size_t dst_index = i & (dst.size() - 1);
                    dst[dst_index] = std::max(dst[dst_index], src[i]);
                }
            }
            std::fill(fecBloomBanks[bank].begin(), fecBloomBanks[bank].end(), 0);
        }
    }
    if (!prevFecEpochSeen.empty()) {
        for (const Addr line : prevFecEpochSeen) {
            const bool old_fec = prevFecEpochLines.count(line);
            if (!fecEpochSeen.count(line))
                continue;
            const bool new_fec = fecEpochLines.count(line);
            if (old_fec && new_fec)
                stats.staticFecLines++;
            else if (old_fec != new_fec) {
                stats.dynamicFecLines++;
                if (old_fec)
                    stats.fecToNonFecLines++;
                else
                    stats.nonFecToFecLines++;
            }
        }
    }
    for (const Addr line : fecEpochSeen) {
        auto &history = fecLineHistory[line];
        const bool is_fec = fecEpochLines.count(line);
        if (history.seenEpochs && history.lastFec != is_fec)
            history.transitions++;
        history.seenEpochs++;
        history.fecEpochs += is_fec;
        history.lastFec = is_fec;
        history.inactiveEpochs = 0;
        if (history.category == 1) stats.staticHistoryFecLines--;
        else if (history.category == 2) stats.oneShotFecLines--;
        else if (history.category == 3) stats.fecBiasedDynamicLines--;
        else if (history.category == 4) stats.balancedDynamicFecLines--;
        else if (history.category == 5) stats.nonFecBiasedDynamicLines--;
        history.category = 0;
        if (history.fecEvents == 1) {
            history.category = 2; stats.oneShotFecLines++;
        } else if (history.fecEvents >= 2 && history.fecEpochs >= 2 &&
                   history.transitions == 0 && history.fecEpochs == history.seenEpochs) {
            history.category = 1; stats.staticHistoryFecLines++;
        } else if (history.transitions && history.fecEpochs * 4 >= history.seenEpochs * 3) {
            history.category = 3; stats.fecBiasedDynamicLines++;
        } else if (history.transitions && history.fecEpochs * 4 <= history.seenEpochs) {
            history.category = 5; stats.nonFecBiasedDynamicLines++;
        } else if (history.transitions) {
            history.category = 4; stats.balancedDynamicFecLines++;
        }
    }
    prevFecEpochSeen.swap(fecEpochSeen);
    fecEpochSeen.clear();
    prevFecEpochLines.swap(fecEpochLines);
    fecEpochLines.clear();
    fecEpochCommits = 0;
}

void
PriorityDirectedPrefetcher::notifyBackendStall(const RequestPtr &req)
{
    if (!enabled || !req)
        return;

    // The IQ-empty notification carries the request currently starving the
    // front end. This avoids assigning a back-end stall to an unrelated,
    // merely recent I-cache miss.
    if (auto *miss = findDecodeStallMiss(req))
        miss->backendStalled = true;
}

PacketPtr
PriorityDirectedPrefetcher::getPacket()
{
    if (pfq.empty())
        return nullptr;
    PacketPtr packet = pfq.front().pkt;
    const ThreadID tid = pfq.front().tid;
    const uint8_t target_offset = pfq.front().targetOffset;
    const bool btb_miss_trigger = pfq.front().btbMissTrigger;
    const FecCorrelation correlation = pfq.front().correlation;
    pfq.pop_front();
    PrefetchedLineInfo info;
    info.tid = tid;
    info.targetOffset = target_offset;
    info.btbMissTrigger = btb_miss_trigger;
    info.correlation = correlation;
    pdipIssuedLines[blockAddress(packet->getAddr())] = info;
    stats.issued++;
    prefetchStats.pfIssued++;
    return packet;
}

void
PriorityDirectedPrefetcher::notifyPrefetchDropped(const PacketPtr &pkt)
{
    if (pkt)
        pdipIssuedLines.erase(blockAddress(pkt->getAddr()));
}

PriorityDirectedPrefetcher::PrefetchRequest::PrefetchRequest(
    PriorityDirectedPrefetcher &_owner, Addr _addr, Addr _trigger,
    Addr _origin_target, ThreadID _tid, o3::FTSeqNum _ftn,
    uint8_t _target_offset, bool _btb_miss_trigger)
    : owner(_owner), addr(_addr), correlation{_trigger, _origin_target},
      tid(_tid), ftn(_ftn),
      targetOffset(_target_offset),
      btbMissTrigger(_btb_miss_trigger)
{
    req = std::make_shared<Request>(addr, _owner.blkSize, Request::INST_FETCH,
        _owner.requestorId, addr, _owner.cpu->getContext(tid)->contextId());
    if (_owner.markReqAsPrefetch)
        req->setFlags(Request::PREFETCH);
}

void
PriorityDirectedPrefetcher::PrefetchRequest::createPkt()
{
    req->taskId(context_switch_task_id::Prefetcher);
    pkt = new Packet(req, MemCmd::HardPFReq);
    pkt->allocate();
}

void
PriorityDirectedPrefetcher::PrefetchRequest::startTranslation()
{
    assert(owner.mmu != nullptr);
    auto tc = owner.system->threads[req->contextId()];
    owner.mmu->translateTiming(req, tc, this, BaseMMU::Execute);
}

void
PriorityDirectedPrefetcher::PrefetchRequest::finish(
    const Fault &fault, const RequestPtr &req, ThreadContext *tc,
    BaseMMU::Mode mode)
{
    owner.translationComplete(this, fault != NoFault);
}

void
PriorityDirectedPrefetcher::translationComplete(PrefetchRequest *request,
                                                bool failed)
{
    auto it = std::find_if(translationq.begin(), translationq.end(),
        [request](const auto &candidate) { return &candidate == request; });
    assert(it != translationq.end());

    if (failed) {
        stats.targetTranslationFailures++;
    } else {
        stats.targetTranslationSuccess++;
        const Addr paddr = blockAddress(it->req->getPaddr());
        if (!it->canceled && !it->req->isUncacheable() &&
            (!cacheSnoop || !cache ||
             (!cache->inCache(paddr, it->req->isSecure()) &&
              !cache->inMissQueue(paddr, it->req->isSecure())))) {
            if (pfq.size() < pfqSize) {
                it->createPkt();
                it->readyTime = curTick() + latency;
                auto *state = findFTQByNum(it->ftn, it->tid);
                if (state) {
                    if (state->resteerPath)
                        stats.issuedResteerTargets++;
                    else
                        stats.issuedLastTakenTargets++;
                }
                pfq.push_back(*it);
            } else {
                stats.droppedQueue++;
            }
        } else if (!it->canceled && cacheSnoop && cache) {
            stats.droppedCacheSnoop++;
        }
    }
    translationq.erase(it);
}

void
PriorityDirectedPrefetcher::regProbeListeners()
{
    Base::regProbeListeners();
    if (!cpu) {
        warn("PriorityDirectedPrefetcher: no CPU was configured\n");
        return;
    }
    using FTListener = ProbeListenerArgFunc<o3::FetchTargetPtr>;
    listeners.push_back(cpu->getProbeManager()->connect<FTListener>("FTQInsert",
        [this](const auto &ft) { notifyFTQInsert(ft); }));
    listeners.push_back(cpu->getProbeManager()->connect<FTListener>("FTQRemove",
        [this](const auto &ft) { notifyFTQRemove(ft); }));
    listeners.push_back(cpu->getProbeManager()->connect<FTListener>("FTQSquash",
        [this](const auto &ft) {
            if (callCondMonitor) callCondMonitor->ftqSquash(ft);
            notifyFTQSquash(ft);
        }));
    using InstListener = ProbeListenerArgFunc<o3::DynInstPtr>;
    if (callCondMonitor) {
        listeners.push_back(cpu->getProbeManager()->connect<InstListener>(
            "CallCondPrediction", [this](const auto &inst) { callCondMonitor->fetched(inst); }));
        listeners.push_back(cpu->getProbeManager()->connect<InstListener>(
            "Squash", [this](const auto &inst) { callCondMonitor->squashed(inst); }));
    }
    listeners.push_back(cpu->getProbeManager()->connect<InstListener>("Mispredict",
        [this](const auto &inst) { notifyMispredict(inst); }));
    listeners.push_back(cpu->getProbeManager()->connect<InstListener>(
        "DecodeMispredict", [this](const auto &inst) {
            notifyMispredict(inst);
        }));
    listeners.push_back(cpu->getProbeManager()->connect<InstListener>("Commit",
        [this](const auto &inst) { notifyCommit(inst); }));
    listeners.push_back(cpu->getProbeManager()->connect<InstListener>("Fetch",
        [this](const auto &inst) { notifyFetch(inst); }));
    using Redirect = std::pair<o3::DynInstPtr, Addr>;
    using RedirectListener = ProbeListenerArgFunc<Redirect>;
    listeners.push_back(cpu->getProbeManager()->connect<RedirectListener>(
        "FetchRedirect", [this](const auto &redirect) {
            notifyFetchRedirect(redirect);
        }));
    using CacheListener = ProbeListenerArgFunc<CacheAccessProbeArg>;
    if (cache) {
        listeners.push_back(cache->getProbeManager()->connect<CacheListener>(
            "Hit", [this](const auto &arg) { notifyCacheHit(arg); }));
    }
    using BackendStallListener = ProbeListenerArgFunc<RequestPtr>;
    listeners.push_back(cpu->getProbeManager()->connect<BackendStallListener>(
        "BackendStall", [this](const auto &req) { notifyBackendStall(req); }));
    using DecodeStallListener = ProbeListenerArgFunc<RequestPtr>;
    listeners.push_back(cpu->getProbeManager()->connect<DecodeStallListener>(
        "DecodeIcacheStall", [this](const auto &req) {
            notifyDecodeIcacheStall(req);
        }));
    if (cache) {
        using CacheListener = ProbeListenerArgFunc<CacheAccessProbeArg>;
        listeners.push_back(cache->getProbeManager()->connect<CacheListener>("Miss",
            [this](const auto &arg) { notifyCacheMiss(arg); }));
    }
}

PriorityDirectedPrefetcher::Stats::Stats(statistics::Group *parent)
    : statistics::Group(parent),
      ADD_STAT(ftqInsertions, statistics::units::Count::get(), "FTQ insertions"),
      ADD_STAT(ftqRemovals, statistics::units::Count::get(), "FTQ removals"),
      ADD_STAT(tableLookups, statistics::units::Count::get(), "PDIP table lookups"),
      ADD_STAT(branchBlockLookups, statistics::units::Count::get(),
               "PDIP lookups keyed by a BTB branch block"),
      ADD_STAT(nipLookups, statistics::units::Count::get(),
               "PDIP lookups keyed by a BTB-miss NIP block"),
      ADD_STAT(tableInsertions, statistics::units::Count::get(), "PDIP table allocations"),
      ADD_STAT(tableReplacements, statistics::units::Count::get(), "PDIP table replacements"),
      ADD_STAT(targetDictionaryLookups, statistics::units::Count::get(),
               "PDIP V1 target dictionary associative lookups"),
      ADD_STAT(targetDictionaryHits, statistics::units::Count::get(),
               "PDIP V1 target dictionary lookup hits"),
      ADD_STAT(targetDictionaryMisses, statistics::units::Count::get(),
               "PDIP V1 target dictionary lookup misses"),
      ADD_STAT(targetDictionaryAllocations, statistics::units::Count::get(),
               "PDIP V1 target dictionary allocations"),
      ADD_STAT(targetDictionarySetFull, statistics::units::Count::get(),
               "PDIP V1 allocations rejected because all set ways are referenced"),
      ADD_STAT(targetDictionaryRebases, statistics::units::Count::get(),
               "PDIP V1 edges moved to a lower base target"),
      ADD_STAT(targetDictionaryLiveEntries, statistics::units::Count::get(),
               "PDIP V1 entries with at least one live Trigger reference"),
      ADD_STAT(targetDictionaryValidEntries, statistics::units::Count::get(),
               "PDIP V1 valid entries, including unreferenced replacement candidates"),
      ADD_STAT(targetDictionaryPeakEntries, statistics::units::Count::get(),
               "Peak PDIP V1 target dictionary occupancy in this stats period"),
      ADD_STAT(targetEncodingMissingTriggerPaddr, statistics::units::Count::get(),
               "Source-relative target encoding operations without a physical trigger"),
      ADD_STAT(targetEncodingVictimEvictions, statistics::units::Count::get(),
               "Compressed destination slots evicted on a full encoded row"),
      ADD_STAT(targetEncodingConfidenceIncrements, statistics::units::Count::get(),
               "Encoded target confidence increments after timely prefetch use"),
      ADD_STAT(targetEncodingConfidenceDecrements, statistics::units::Count::get(),
               "Encoded target confidence decrements after late or unused prefetches"),
      ADD_STAT(targetEncodingConfidenceInvalidations,
               statistics::units::Count::get(),
               "Encoded targets invalidated after confidence reaches zero"),
      ADD_STAT(targetEncodingModeEntries, statistics::units::Count::get(),
               "Live source-relative rows by 1/2/3/4-target encoding mode"),
      ADD_STAT(targetEncodingConfidenceByTargetCount,
               statistics::units::Count::get(),
               "Live encoded target confidence by row target count"),
      ADD_STAT(targetEncodingGlobalTargetCount, statistics::units::Count::get(),
               "Global measurement target-count states"),
      ADD_STAT(targetEncodingGlobalConfidenceByTargetCount,
               statistics::units::Count::get(),
               "Global measurement confidence by target-count state"),
      ADD_STAT(targetTranslationRequests, statistics::units::Count::get(),
               "Virtual encoded targets submitted to the instruction TLB"),
      ADD_STAT(targetTranslationSuccess, statistics::units::Count::get(),
               "Virtual encoded targets successfully translated before issue"),
      ADD_STAT(targetTranslationFailures, statistics::units::Count::get(),
               "Virtual encoded targets dropped after translation failure"),
      ADD_STAT(targetTranslationQueueFull, statistics::units::Count::get(),
               "Virtual encoded targets dropped because the translation queue is full"),
      ADD_STAT(fecFilterAllocations, statistics::units::Count::get(),
               "First-observation FEC correlations stored in the confirmation filter"),
      ADD_STAT(fecFilterConfirmations, statistics::units::Count::get(),
               "FEC correlations admitted after a second observation"),
      ADD_STAT(fecFilterDrops, statistics::units::Count::get(),
               "First-observation FEC correlations deferred from the predictor"),
      ADD_STAT(bloomL0Confirmations, statistics::units::Count::get(),
               "Exact L0 confirmations in Bloom confirmation mode"),
      ADD_STAT(bloomVictimPromotions, statistics::units::Count::get(),
               "L0 candidates promoted into the victim Bloom filter"),
      ADD_STAT(bloomVictimConfirmations, statistics::units::Count::get(),
               "Victim Bloom confirmations"),
      ADD_STAT(bloomVictimQueries, statistics::units::Count::get(),
               "Victim Bloom lookups after an L0 miss"),
      ADD_STAT(bloomShadowTruePositives, statistics::units::Count::get(),
               "Victim Bloom hits also present in bounded exact shadow"),
      ADD_STAT(bloomShadowFalsePositives, statistics::units::Count::get(),
               "Victim Bloom hits absent from bounded exact shadow"),
      ADD_STAT(bloomHashPositionCollisions, statistics::units::Count::get(),
               "Repeated hash positions within an eight-hash vector"),
      ADD_STAT(bloomHashVectorCollisions, statistics::units::Count::get(),
               "Repeated eight-hash vectors across correlations"),
      ADD_STAT(bloomCorrelationOneEvent, statistics::units::Count::get(),
               "Bloom-key FEC correlations seen exactly once over the simulation"),
      ADD_STAT(bloomSuppressedSingletons, statistics::units::Count::get(),
               "Bloom-key singleton FEC correlations rejected on their only observation"),
      ADD_STAT(bloomAdmittedSingletons, statistics::units::Count::get(),
               "Bloom-key singleton FEC correlations admitted by a Bloom victim hit"),
      ADD_STAT(fecConfirmationEpochs, statistics::units::Count::get(),
               "Total FEC epochs between first and confirming observations"),
      ADD_STAT(fecConfirmSameEpoch, statistics::units::Count::get(),
               "FEC correlations confirmed in the first-observation epoch"),
      ADD_STAT(fecConfirmAfter1Epoch, statistics::units::Count::get(),
               "FEC correlations confirmed one epoch after first observation"),
      ADD_STAT(fecConfirmAfter2To3Epochs, statistics::units::Count::get(),
               "FEC correlations confirmed two to three epochs later"),
      ADD_STAT(fecConfirmAfter4To7Epochs, statistics::units::Count::get(),
               "FEC correlations confirmed four to seven epochs later"),
      ADD_STAT(fecConfirmAfter8To15Epochs, statistics::units::Count::get(),
               "FEC correlations confirmed eight to fifteen epochs later"),
      ADD_STAT(fecConfirmAfter16PlusEpochs, statistics::units::Count::get(),
               "FEC correlations confirmed at least sixteen epochs later"),
      ADD_STAT(replacementVictimsTotal, statistics::units::Count::get(),
               "Replacement victims recorded by shadow analysis"),
      ADD_STAT(replacementVictimsOneToFourEvents, statistics::units::Count::get(),
               "Replacement victims with one to four training events"),
      ADD_STAT(replacementVictimsFiveToSixteenEvents, statistics::units::Count::get(),
               "Replacement victims with five to sixteen training events"),
      ADD_STAT(replacementVictimsSeventeenPlusEvents, statistics::units::Count::get(),
               "Replacement victims with at least seventeen training events"),
      ADD_STAT(replacementVictimsReused, statistics::units::Count::get(),
               "Replacement victims reused after eviction"),
      ADD_STAT(replacementVictimsReusedWithin1Epoch, statistics::units::Count::get(),
               "Replacement victims reused within one FEC epoch"),
      ADD_STAT(replacementVictimsReusedWithin4Epochs, statistics::units::Count::get(),
               "Replacement victims reused within four FEC epochs"),
      ADD_STAT(replacementVictimsReinserted, statistics::units::Count::get(),
               "Replacement victims later reinserted"),
      ADD_STAT(replacementDeadInsertions, statistics::units::Count::get(),
               "Inserted entries evicted before a lookup"),
      ADD_STAT(replacementUsefulInsertions, statistics::units::Count::get(),
               "Inserted entries later used by a table lookup"),
      ADD_STAT(admissionUniqueTargets, statistics::units::Count::get(),
               "Unique physical FEC targets in the measured admission oracle"),
      ADD_STAT(admissionUniqueCorrelations, statistics::units::Count::get(),
               "Unique trigger-target correlations in the measured admission oracle"),
      ADD_STAT(admissionCorrelationsOnMultiTriggerTargets,
               statistics::units::Count::get(),
               "Correlations whose physical target has multiple unique triggers"),
      ADD_STAT(admissionTargetTriggerFanout, statistics::units::Count::get(),
               "Unique physical targets by number of unique triggers"),
      ADD_STAT(fecTargetsPerTrigger, statistics::units::Count::get(),
               "Distribution of compact four-bit-mask targets per FEC trigger"),
      ADD_STAT(fecTargetFrequency, statistics::units::Count::get(),
               "Distribution of base-line event frequency per compact FEC target"),
      ADD_STAT(fecMaskBitEvents, statistics::units::Count::get(),
               "Dynamic FEC events represented by each target mask bit"),
      ADD_STAT(fecMaskPatterns, statistics::units::Count::get(),
               "Compact FEC targets by four-bit mask pattern"),
      ADD_STAT(admissionUniqueLiveTargets, statistics::units::Count::get(),
               "Unique physical targets resident in the PDIP table at dump time"),
      ADD_STAT(admissionLiveTargetsWithMultipleTriggers,
               statistics::units::Count::get(),
               "Resident physical targets referenced by multiple trigger entries"),
      ADD_STAT(admissionLiveDuplicateTargetReferences,
               statistics::units::Count::get(),
               "Resident target references beyond one per unique physical target"),
      ADD_STAT(admissionMaxTriggersPerLiveTarget,
               statistics::units::Count::get(),
               "Maximum resident trigger fanout of one physical target"),
      ADD_STAT(admissionTargetInsertionsAlreadyReferenced,
               statistics::units::Count::get(),
               "Target insertions whose physical target was already resident elsewhere"),
      ADD_STAT(admissionFecLineCountGap, statistics::units::Count::get(),
               "Adjacent epoch gaps grouped by final physical FEC-line count"),
      ADD_STAT(admissionCorrelationCountGap, statistics::units::Count::get(),
               "Adjacent epoch gaps grouped by final trigger-target count"),
      ADD_STAT(admissionConfirmedNewTriggerAllocations,
               statistics::units::Count::get(),
               "Confirmed correlations that allocate a new trigger entry"),
      ADD_STAT(admissionConfirmedExistingTriggerUpdates,
               statistics::units::Count::get(),
               "Confirmed correlations that update an existing trigger entry"),
      ADD_STAT(admissionAllocatedIntoInvalidWay,
               statistics::units::Count::get(),
               "New trigger entries allocated into an invalid way"),
      ADD_STAT(admissionAllocationsCausingReplacement,
               statistics::units::Count::get(),
               "New trigger entries requiring a table replacement"),
      ADD_STAT(admissionEvictedBeforeFirstLookup,
               statistics::units::Count::get(),
               "Confirmed new trigger entries evicted before their first lookup"),
      ADD_STAT(admissionConfirmationToFirstLookupGap,
               statistics::units::Count::get(),
               "Epochs from confirmed allocation to the first trigger lookup"),
      ADD_STAT(admissionInsertionToEvictionGap,
               statistics::units::Count::get(),
               "Epochs from confirmed allocation to eviction before first lookup"),
      ADD_STAT(admissionVictimReuseGap, statistics::units::Count::get(),
               "Epochs from victim eviction to its first subsequent trigger lookup"),
      ADD_STAT(admissionVictimReinsertGap, statistics::units::Count::get(),
               "Epochs from victim eviction to its first subsequent reinsertion"),
      ADD_STAT(admissionTimelyUsefulPrefetches,
               statistics::units::Count::get(),
               "PDIP-filled lines subsequently hit by demand before eviction"),
      ADD_STAT(admissionLatePrefetches, statistics::units::Count::get(),
               "Demand misses matching an in-flight PDIP request"),
      ADD_STAT(admissionUnusedPrefetches, statistics::units::Count::get(),
               "PDIP-filled lines evicted without a demand hit"),
      ADD_STAT(admissionOutcomesWithoutMeasuredCorrelation,
               statistics::units::Count::get(),
               "Outcomes originating before the measured correlation window"),
      ADD_STAT(admissionOutcomesByCorrelationCount,
               statistics::units::Count::get(),
               "Prefetch outcomes grouped by final trigger-target count"),
      ADD_STAT(instCacheMisses, statistics::units::Count::get(),
               "Observed demand instruction-cache misses"),
      ADD_STAT(missesMatchedFTQ, statistics::units::Count::get(),
               "Instruction-cache misses matched to an FTQ entry"),
      ADD_STAT(missesMatchedRecentFTQ, statistics::units::Count::get(),
               "Instruction-cache misses matched after FTQ consumption"),
      ADD_STAT(missesUnmatchedFTQ, statistics::units::Count::get(),
               "Instruction-cache misses not matched to a live FTQ entry"),
      ADD_STAT(finalizedFECs, statistics::units::Count::get(),
             "Correct-path retired L1I misses that caused decode starvation"),
      ADD_STAT(staticFecLines, statistics::units::Count::get(),
               "Lines FEC in two consecutive retirement windows"),
      ADD_STAT(dynamicFecLines, statistics::units::Count::get(),
               "Lines changing between FEC and non-FEC across windows"),
      ADD_STAT(fecToNonFecLines, statistics::units::Count::get(),
               "Lines changing from FEC to non-FEC"),
      ADD_STAT(nonFecToFecLines, statistics::units::Count::get(),
               "Lines changing from non-FEC to FEC"),
      ADD_STAT(oneShotFecLines, statistics::units::Count::get(),
               "FEC observations on lines seen for the first time"),
      ADD_STAT(fecBiasedDynamicLines, statistics::units::Count::get(),
               "Dynamic FEC observations with at least 75 percent FEC history"),
      ADD_STAT(nonFecBiasedDynamicLines, statistics::units::Count::get(),
               "Dynamic FEC observations with at most 25 percent FEC history"),
      ADD_STAT(balancedDynamicFecLines, statistics::units::Count::get(),
               "Dynamic FEC observations with balanced FEC history"),
      ADD_STAT(staticHistoryFecLines, statistics::units::Count::get(),
               "Lines classified as static FEC after history finalization"),
      ADD_STAT(fecLinesOneEvent, statistics::units::Count::get(),
               "Lines with exactly one FEC event over the simulation"),
      ADD_STAT(fecLinesTwoEvents, statistics::units::Count::get(),
               "Lines with exactly two FEC events over the simulation"),
      ADD_STAT(fecLinesThreeToFourEvents, statistics::units::Count::get(),
               "Lines with three to four FEC events over the simulation"),
      ADD_STAT(fecLinesFiveToSixteenEvents, statistics::units::Count::get(),
               "Lines with five to sixteen FEC events over the simulation"),
      ADD_STAT(fecLinesSeventeenPlusEvents, statistics::units::Count::get(),
               "Lines with at least seventeen FEC events over the simulation"),
      ADD_STAT(fecLineRepeatPairs, statistics::units::Count::get(),
               "Adjacent repeated FEC pairs for the same physical line"),
      ADD_STAT(fecLineRepeatEpochs, statistics::units::Count::get(),
               "Total FEC epochs between adjacent repeated FEC line events"),
      ADD_STAT(fecLineRepeatSameEpoch, statistics::units::Count::get(),
               "Repeated FEC lines recurring in the same FEC epoch"),
      ADD_STAT(fecLineRepeatAfter1Epoch, statistics::units::Count::get(),
               "Repeated FEC lines recurring one FEC epoch later"),
      ADD_STAT(fecLineRepeatAfter2To3Epochs, statistics::units::Count::get(),
               "Repeated FEC lines recurring two to three FEC epochs later"),
      ADD_STAT(fecLineRepeatAfter4To7Epochs, statistics::units::Count::get(),
               "Repeated FEC lines recurring four to seven FEC epochs later"),
      ADD_STAT(fecLineRepeatAfter8To15Epochs, statistics::units::Count::get(),
               "Repeated FEC lines recurring eight to fifteen FEC epochs later"),
      ADD_STAT(fecLineRepeatAfter16PlusEpochs, statistics::units::Count::get(),
               "Repeated FEC lines recurring at least sixteen FEC epochs later"),
      ADD_STAT(retiredMisses, statistics::units::Count::get(),
               "Instruction-cache misses whose line retired"),
      ADD_STAT(filteredNoDecodeStall, statistics::units::Count::get(),
               "Retired misses that caused no decode starvation"),
      ADD_STAT(filteredLowCost, statistics::units::Count::get(),
               "FECs not exceeding the high-cost decode-stall threshold"),
      ADD_STAT(decodeStallEvents, statistics::units::Count::get(),
               "Decode starvation cycles attributed to demand I-cache misses"),
      ADD_STAT(filteredNoBackendStall, statistics::units::Count::get(),
               "High-cost misses without a backend-stall observation"),
      ADD_STAT(timelyTriggerFecs, statistics::units::Count::get(),
               "FECs trained from a history lookup meeting their refill lead"),
      ADD_STAT(timelyTriggerNoRefill, statistics::units::Count::get(),
               "Timely-trigger FECs lacking a demand refill timestamp"),
      ADD_STAT(timelyTriggerNoEligibleHistory, statistics::units::Count::get(),
               "Timely-trigger FECs without an FTQ lookup early enough"),
      ADD_STAT(timelyTriggerLeadCycles, statistics::units::Cycle::get(),
               "Actual miss lead of selected timely FTQ lookup keys"),
      ADD_STAT(resteerTriggers, statistics::units::Count::get(),
               "FEC blocks trained from a mispredict trigger"),
      ADD_STAT(lastTakenTriggers, statistics::units::Count::get(),
               "FEC blocks trained from a last-taken trigger"),
      ADD_STAT(targetAddressOverflows, statistics::units::Count::get(),
               "FEC targets outside the configured physical-address width"),
      ADD_STAT(criticalBlocks, statistics::units::Count::get(), "Trained FEC blocks"),
      ADD_STAT(trainingEvents, statistics::units::Count::get(), "Predictor updates"),
      ADD_STAT(predictorHits, statistics::units::Count::get(), "Predictor hits"),
      ADD_STAT(predictorMisses, statistics::units::Count::get(), "Predictor misses"),
      ADD_STAT(positionUnavailableLookups, statistics::units::Count::get(),
               "PDIP lookups skipped because no exit-branch position was available"),
      ADD_STAT(candidates, statistics::units::Count::get(), "Candidate lines"),
      ADD_STAT(issued, statistics::units::Count::get(), "Issued PDIP prefetches"),
      ADD_STAT(issuedResteerTargets, statistics::units::Count::get(),
               "Issued targets associated with mispredict triggers"),
      ADD_STAT(issuedLastTakenTargets, statistics::units::Count::get(),
               "Issued targets associated with last-taken triggers"),
      ADD_STAT(squashed, statistics::units::Count::get(), "Canceled PDIP requests"),
      ADD_STAT(droppedCacheSnoop, statistics::units::Count::get(),
               "Candidates already present in the cache or an MSHR"),
      ADD_STAT(pdipIcacheHitCandidates, statistics::units::Count::get(),
               "PDIP candidate events suppressed because the line was in L1I"),
      ADD_STAT(pdipIcacheHitLines, statistics::units::Count::get(),
               "Resident non-PDIP-filled lines first selected by PDIP"),
      ADD_STAT(droppedMSHR, statistics::units::Count::get(), "Candidates held for MSHRs"),
      ADD_STAT(droppedQueue, statistics::units::Count::get(), "Queue drops"),
      ADD_STAT(fecLinesByCause, statistics::units::Count::get(),
               "FEC lines by trigger cause"),
      ADD_STAT(highCostFecsByCause, statistics::units::Count::get(),
               "High-cost FEC lines by trigger cause"),
      ADD_STAT(highCostIqEmptyFecsByCause, statistics::units::Count::get(),
               "High-cost FEC lines with IQ-empty by trigger cause"),
      ADD_STAT(decodeStallCyclesByCause, statistics::units::Cycle::get(),
               "Decode stall cycles by trigger cause"),
      ADD_STAT(directBtbMissFecs, statistics::units::Count::get(),
               "FECs in the first FTQ after a BTB-miss resteer"),
      ADD_STAT(directBtbMissHighCostFecs, statistics::units::Count::get(),
               "High-cost FECs in the first FTQ after a BTB-miss resteer"),
      ADD_STAT(directBtbMissHighCostIqEmptyFecs, statistics::units::Count::get(),
               "High-cost IQ-empty FECs in the first FTQ after a BTB-miss resteer"),
      ADD_STAT(btbMissToFecDistance, statistics::units::Count::get(),
               "All-FEC FTQ distance from a BTB-miss resteer"),
      ADD_STAT(btbMissToHighCostFecDistance, statistics::units::Count::get(),
               "High-cost FEC FTQ distance from a BTB-miss resteer"),
      ADD_STAT(btbMissToHighCostIqEmptyFecDistance, statistics::units::Count::get(),
               "High-cost IQ-empty FEC FTQ distance from a BTB-miss resteer"),
      ADD_STAT(pdipPrefetchFills, statistics::units::Count::get(),
               "L1I fills caused by this PDIP instance"),
      ADD_STAT(pdipPrefetchFilledLines, statistics::units::Count::get(),
               "PDIP-prefetched line residency fills"),
      ADD_STAT(pdipPrefetchFillsByOffset, statistics::units::Count::get(),
               "PDIP L1I fills by base-FEC or mask-successor offset"),
      ADD_STAT(fecBtbPrefetchFills, statistics::units::Count::get(),
               "All PDIP FEC-prefetch fills considered for FEC-BTB predecode"),
      ADD_STAT(fecBtbPrefetchFillsByOffset, statistics::units::Count::get(),
               "FEC-BTB predecode candidates by PDIP target offset"),
      ADD_STAT(fecBtbDecodedLines, statistics::units::Count::get(),
               "PDIP FEC-prefetched lines decoded into the FEC-BTB"),
      ADD_STAT(fecBtbDecodedLinesByOffset, statistics::units::Count::get(),
               "FEC-BTB decoded lines by PDIP target offset"),
      ADD_STAT(fecBtbNoVirtualAddress, statistics::units::Count::get(),
               "PDIP FEC-prefetch fills without a virtual-PC mapping"),
      ADD_STAT(fecBtbNoVirtualAddressByOffset, statistics::units::Count::get(),
               "FEC-BTB fills without a virtual-PC mapping by target offset"),
      ADD_STAT(fecBtbCrossLineStops, statistics::units::Count::get(),
               "FEC-BTB predecode scans stopped at a cache-line boundary"),
      ADD_STAT(fecBtbCrossLineStopsByOffset, statistics::units::Count::get(),
               "FEC-BTB line-boundary stops by PDIP target offset"),
      ADD_STAT(fecBtbDecodedInstructions, statistics::units::Count::get(),
               "Instructions decoded from PDIP FEC-prefetched lines"),
      ADD_STAT(fecBtbDecodedInstructionsByBranchType,
               statistics::units::Count::get(),
               "Decoded FEC-BTB instruction classifications"),
      ADD_STAT(fecBtbUnsupportedMacroops, statistics::units::Count::get(),
               "x86 macro-ops skipped because FEC-BTB cannot statically decode them"),
      ADD_STAT(fecBtbBranchesInserted, statistics::units::Count::get(),
               "Direct branch entries inserted while predecoding FEC lines"),
      ADD_STAT(fecBtbBranchesInsertedByOffset,
               statistics::units::Count::get(),
               "FEC-BTB direct branch insertions by PDIP target offset"),
      ADD_STAT(btbMissesOnKnownLines, statistics::units::Count::get(),
               "Taken BTB misses with a known instruction VA-to-PA line"),
      ADD_STAT(btbMissesOnPrefetchedLines, statistics::units::Count::get(),
               "Taken BTB misses on resident PDIP-prefetched instruction lines"),
      ADD_STAT(pdipPrefetchFilledLinesWithBtbMiss,
               statistics::units::Count::get(),
               "PDIP-filled line residencies with at least one taken BTB miss"),
      ADD_STAT(btbMissesOnPdipIcacheHitLines,
               statistics::units::Count::get(),
               "Taken BTB misses on resident lines selected by PDIP after an L1I hit"),
      ADD_STAT(pdipIcacheHitLinesWithBtbMiss,
               statistics::units::Count::get(),
               "PDIP L1I-hit line residencies with at least one taken BTB miss"),
      ADD_STAT(btbRecoverySamplesOther, statistics::units::Count::get(),
               "Other taken BTB misses with a subsequent FTQ insertion"),
      ADD_STAT(btbRecoveryCyclesOther, statistics::units::Cycle::get(),
               "Cycles from other taken BTB misses to the next FTQ insertion"),
      ADD_STAT(btbRecoverySamplesPdipIcacheHit,
               statistics::units::Count::get(),
               "PDIP L1I-hit BTB misses with a subsequent FTQ insertion"),
      ADD_STAT(btbRecoveryCyclesPdipIcacheHit,
               statistics::units::Cycle::get(),
               "Cycles from PDIP L1I-hit BTB misses to the next FTQ insertion"),
      ADD_STAT(btbRecoverySamplesPdipPrefetchFill,
               statistics::units::Count::get(),
               "PDIP-filled-line BTB misses with a subsequent FTQ insertion"),
      ADD_STAT(btbRecoveryCyclesPdipPrefetchFill,
               statistics::units::Cycle::get(),
               "Cycles from PDIP-filled-line BTB misses to the next FTQ insertion"),
      ADD_STAT(btbRecoveryMaxPending, statistics::units::Count::get(),
               "Maximum unresolved BTB recovery samples before an FTQ insertion"),
      ADD_STAT(btbTargetFetchDetectedOther, statistics::units::Count::get(),
               "Other taken BTB misses detected as redirect candidates"),
      ADD_STAT(btbTargetFetchStartsOther, statistics::units::Count::get(),
               "Other taken BTB misses applied as fetch redirects"),
      ADD_STAT(btbTargetFetchSamplesOther, statistics::units::Count::get(),
               "Other taken BTB misses whose redirect target was fetched"),
      ADD_STAT(btbTargetFetchCyclesOther, statistics::units::Cycle::get(),
               "Cycles from other taken BTB misses to fetching the redirect target"),
      ADD_STAT(btbTargetFetchDetectedPdipIcacheHit,
               statistics::units::Count::get(),
               "PDIP L1I-hit BTB misses detected as redirect candidates"),
      ADD_STAT(btbTargetFetchStartsPdipIcacheHit,
               statistics::units::Count::get(),
               "PDIP L1I-hit BTB misses applied as fetch redirects"),
      ADD_STAT(btbTargetFetchSamplesPdipIcacheHit,
               statistics::units::Count::get(),
               "PDIP L1I-hit BTB misses whose redirect target was fetched"),
      ADD_STAT(btbTargetFetchCyclesPdipIcacheHit,
               statistics::units::Cycle::get(),
               "Cycles from PDIP L1I-hit BTB misses to fetching the redirect target"),
      ADD_STAT(btbTargetFetchDetectedPdipPrefetchFill,
               statistics::units::Count::get(),
               "PDIP-filled-line BTB misses detected as redirect candidates"),
      ADD_STAT(btbTargetFetchStartsPdipPrefetchFill,
               statistics::units::Count::get(),
               "PDIP-filled-line BTB misses applied as fetch redirects"),
      ADD_STAT(btbTargetFetchSamplesPdipPrefetchFill,
               statistics::units::Count::get(),
               "PDIP-filled-line BTB misses whose redirect target was fetched"),
      ADD_STAT(btbTargetFetchCyclesPdipPrefetchFill,
               statistics::units::Cycle::get(),
               "Cycles from PDIP-filled-line BTB misses to fetching the redirect target"),
      ADD_STAT(btbTargetFetchDetectedNotApplied,
               statistics::units::Count::get(),
               "Detected BTB misses not selected as the fetch redirect"),
      ADD_STAT(btbTargetFetchSuperseded, statistics::units::Count::get(),
               "Applied BTB redirects superseded before target fetch"),
      ADD_STAT(btbTargetFetchPendingDetectedAtDump,
               statistics::units::Count::get(),
               "Detected BTB misses awaiting redirect selection at stats dump"),
      ADD_STAT(btbTargetFetchPendingRedirectedAtDump,
               statistics::units::Count::get(),
               "Applied BTB redirects awaiting target fetch at stats dump"),
      ADD_STAT(btbTargetFetchMaxPending, statistics::units::Count::get(),
               "Maximum unresolved BTB target fetches for one thread"),
      ADD_STAT(btbMissesOnPrefetchedLineOffset,
               statistics::units::Count::get(),
               "Taken BTB misses by resident PDIP base-FEC or mask-successor offset"),
      ADD_STAT(btbMissTriggeredPdipFillsByOffset,
               statistics::units::Count::get(),
               "PDIP fills by offset when the issuing FTQ was BTB-miss-triggered"),
      ADD_STAT(btbMissesOnBtbMissTriggeredPdipLines,
               statistics::units::Count::get(),
               "Taken BTB misses on resident PDIP lines issued by a BTB-miss trigger"),
      ADD_STAT(btbMissesOnBtbMissTriggeredPdipLinesByOffset,
               statistics::units::Count::get(),
               "Taken BTB misses by offset on BTB-miss-triggered PDIP lines"),
      ADD_STAT(btbMissesOnBtbMissTriggeredPdipLinesByBranchType,
               statistics::units::Count::get(),
               "Branch types of taken BTB misses on BTB-miss-triggered PDIP lines"),
      ADD_STAT(btbMissesOnNonPrefetchedLines, statistics::units::Count::get(),
               "Taken BTB misses on known non-PDIP-prefetched instruction lines"),
      ADD_STAT(btbMissesOnUnknownLines, statistics::units::Count::get(),
               "Taken BTB misses without a known instruction VA-to-PA line")
{
    using namespace statistics;
    static const char *causeNames[] = {
        "NoControlFlow", "LastTaken", "Resteer", "DirectionMispredict",
        "BtbTargetMiss"
    };
    static const char *distanceNames[] = {
        "Direct", "Ftq1To3", "Ftq4To7", "Ftq8To23"
    };
    static const char *targetOffsetNames[] = {
        "BaseFec", "Successor1", "Successor2", "Successor3",
        "Successor4Plus"
    };
    static const char *countNames[] = {
        "Count1", "Count2", "Count3", "Count4", "Count5To16",
        "Count17Plus"
    };
    static const char *admissionGapNames[] = {
        "Gap0", "Gap1", "Gap2To3", "Gap4To7", "Gap8To15",
        "Gap16To31", "Gap32To63", "Gap64Plus"
    };
    static const char *lifetimeGapNames[] = {
        "Gap0", "Gap1", "Gap2To3", "Gap4To7", "Gap8To15", "Gap16Plus"
    };
    static const char *fanoutNames[] = {
        "Trigger1", "Trigger2", "Trigger3To4", "Trigger5To8",
        "Trigger9Plus"
    };
    static const char *outcomeNames[] = {
        "TimelyUseful", "Late", "Unused"
    };
    static const char *maskBitNames[] = {
        "Bit0_Successor1", "Bit1_Successor2", "Bit2_Successor3",
        "Bit3_Successor4"
    };
    static const char *maskPatternNames[] = {
        "Mask0000", "Mask0001", "Mask0010", "Mask0011",
        "Mask0100", "Mask0101", "Mask0110", "Mask0111",
        "Mask1000", "Mask1001", "Mask1010", "Mask1011",
        "Mask1100", "Mask1101", "Mask1110", "Mask1111"
    };
    static const char *targetEncodingModeNames[] = {
        "Mode1Target", "Mode2Targets", "Mode3Targets", "Mode4Targets"
    };
    targetEncodingModeEntries.init(4);
    for (int i = 0; i < 4; ++i)
        targetEncodingModeEntries.subname(i, targetEncodingModeNames[i]);
    static const char *confidenceNames[] = {
        "Targets1_Confidence0", "Targets1_Confidence1",
        "Targets1_Confidence2", "Targets1_Confidence3",
        "Targets2_Confidence0", "Targets2_Confidence1",
        "Targets2_Confidence2", "Targets2_Confidence3",
        "Targets3_Confidence0", "Targets3_Confidence1",
        "Targets3_Confidence2", "Targets3_Confidence3",
        "Targets4_Confidence0", "Targets4_Confidence1",
        "Targets4_Confidence2", "Targets4_Confidence3"
    };
    targetEncodingConfidenceByTargetCount.init(16);
    for (int i = 0; i < 16; ++i)
        targetEncodingConfidenceByTargetCount.subname(i, confidenceNames[i]);
    static const char *globalCountNames[] = {
        "Count0", "Count1", "Count2", "Count3", "Count4Plus"
    };
    targetEncodingGlobalTargetCount.init(5);
    for (int i = 0; i < 5; ++i)
        targetEncodingGlobalTargetCount.subname(i, globalCountNames[i]);
    static const char *globalConfidenceNames[] = {
        "Count1_Confidence0", "Count1_Confidence1",
        "Count1_Confidence2", "Count1_Confidence3",
        "Count2_Confidence0", "Count2_Confidence1",
        "Count2_Confidence2", "Count2_Confidence3",
        "Count3_Confidence0", "Count3_Confidence1",
        "Count3_Confidence2", "Count3_Confidence3",
        "Count4Plus_Confidence0", "Count4Plus_Confidence1",
        "Count4Plus_Confidence2", "Count4Plus_Confidence3",
        "All_Confidence0", "All_Confidence1",
        "All_Confidence2", "All_Confidence3"
    };
    targetEncodingGlobalConfidenceByTargetCount.init(20);
    for (int i = 0; i < 20; ++i)
        targetEncodingGlobalConfidenceByTargetCount.subname(
            i, globalConfidenceNames[i]);
    fecTargetsPerTrigger.init(1);
    fecTargetFrequency.init(1);
    timelyTriggerLeadCycles.init(1);
    fecMaskBitEvents.init(4).flags(total | pdf);
    fecMaskPatterns.init(16).flags(total | pdf);
    for (size_t bit = 0; bit < 4; ++bit)
        fecMaskBitEvents.subname(bit, maskBitNames[bit]);
    for (size_t pattern = 0; pattern < 16; ++pattern)
        fecMaskPatterns.subname(pattern, maskPatternNames[pattern]);
    admissionTargetTriggerFanout.init(5).flags(total | pdf);
    admissionFecLineCountGap.init(
        AdmissionCountBuckets * AdmissionGapBuckets).flags(total | pdf);
    admissionCorrelationCountGap.init(
        AdmissionCountBuckets * AdmissionGapBuckets).flags(total | pdf);
    admissionConfirmationToFirstLookupGap.init(LifetimeGapBuckets)
        .flags(total | pdf);
    admissionInsertionToEvictionGap.init(LifetimeGapBuckets)
        .flags(total | pdf);
    admissionVictimReuseGap.init(LifetimeGapBuckets).flags(total | pdf);
    admissionVictimReinsertGap.init(LifetimeGapBuckets).flags(total | pdf);
    admissionOutcomesByCorrelationCount.init(
        AdmissionCountBuckets * AdmissionOutcomeBuckets).flags(total | pdf);
    for (size_t i = 0; i < 5; ++i)
        admissionTargetTriggerFanout.subname(i, fanoutNames[i]);
    for (size_t count = 0; count < AdmissionCountBuckets; ++count) {
        for (size_t gap = 0; gap < AdmissionGapBuckets; ++gap) {
            const std::string label = std::string(countNames[count]) + "_" +
                admissionGapNames[gap];
            admissionFecLineCountGap.subname(
                count * AdmissionGapBuckets + gap, label);
            admissionCorrelationCountGap.subname(
                count * AdmissionGapBuckets + gap, label);
        }
        for (size_t outcome = 0; outcome < AdmissionOutcomeBuckets;
             ++outcome) {
            admissionOutcomesByCorrelationCount.subname(
                count * AdmissionOutcomeBuckets + outcome,
                std::string(countNames[count]) + "_" + outcomeNames[outcome]);
        }
    }
    for (size_t gap = 0; gap < LifetimeGapBuckets; ++gap) {
        admissionConfirmationToFirstLookupGap.subname(
            gap, lifetimeGapNames[gap]);
        admissionInsertionToEvictionGap.subname(gap, lifetimeGapNames[gap]);
        admissionVictimReuseGap.subname(gap, lifetimeGapNames[gap]);
        admissionVictimReinsertGap.subname(gap, lifetimeGapNames[gap]);
    }
    constexpr int n = static_cast<int>(TriggerCause::NumCauses);
    fecLinesByCause.init(n).flags(total | pdf);
    highCostFecsByCause.init(n).flags(total | pdf);
    highCostIqEmptyFecsByCause.init(n).flags(total | pdf);
    decodeStallCyclesByCause.init(n).flags(total | pdf);
    constexpr int d = static_cast<int>(BtbMissDistanceBucket::NumBuckets);
    btbMissToFecDistance.init(d).flags(total | pdf);
    btbMissToHighCostFecDistance.init(d).flags(total | pdf);
    btbMissToHighCostIqEmptyFecDistance.init(d).flags(total | pdf);
    constexpr int o = 5;
    pdipPrefetchFillsByOffset.init(o).flags(total | pdf);
    fecBtbPrefetchFillsByOffset.init(o).flags(total | pdf);
    fecBtbDecodedLinesByOffset.init(o).flags(total | pdf);
    fecBtbNoVirtualAddressByOffset.init(o).flags(total | pdf);
    fecBtbCrossLineStopsByOffset.init(o).flags(total | pdf);
    fecBtbBranchesInsertedByOffset.init(o).flags(total | pdf);
    btbMissesOnPrefetchedLineOffset.init(o).flags(total | pdf);
    btbMissTriggeredPdipFillsByOffset.init(o).flags(total | pdf);
    btbMissesOnBtbMissTriggeredPdipLinesByOffset.init(o).flags(total | pdf);
    constexpr int b = enums::Num_BranchType;
    fecBtbDecodedInstructionsByBranchType.init(b).flags(total | pdf);
    btbMissesOnBtbMissTriggeredPdipLinesByBranchType.init(b).flags(total | pdf);
    for (int i = 0; i < n; ++i) {
        fecLinesByCause.subname(i, causeNames[i]);
        highCostFecsByCause.subname(i, causeNames[i]);
        highCostIqEmptyFecsByCause.subname(i, causeNames[i]);
        decodeStallCyclesByCause.subname(i, causeNames[i]);
    }
    for (int i = 0; i < d; ++i) {
        btbMissToFecDistance.subname(i, distanceNames[i]);
        btbMissToHighCostFecDistance.subname(i, distanceNames[i]);
        btbMissToHighCostIqEmptyFecDistance.subname(i, distanceNames[i]);
    }
    for (int i = 0; i < o; ++i) {
        pdipPrefetchFillsByOffset.subname(i, targetOffsetNames[i]);
        fecBtbPrefetchFillsByOffset.subname(i, targetOffsetNames[i]);
        fecBtbDecodedLinesByOffset.subname(i, targetOffsetNames[i]);
        fecBtbNoVirtualAddressByOffset.subname(i, targetOffsetNames[i]);
        fecBtbCrossLineStopsByOffset.subname(i, targetOffsetNames[i]);
        fecBtbBranchesInsertedByOffset.subname(i, targetOffsetNames[i]);
        btbMissesOnPrefetchedLineOffset.subname(i, targetOffsetNames[i]);
        btbMissTriggeredPdipFillsByOffset.subname(i, targetOffsetNames[i]);
        btbMissesOnBtbMissTriggeredPdipLinesByOffset.subname(i,
                                                              targetOffsetNames[i]);
    }
    for (int i = 0; i < b; ++i) {
        fecBtbDecodedInstructionsByBranchType.subname(
            i, enums::BranchTypeStrings[i]);
        btbMissesOnBtbMissTriggeredPdipLinesByBranchType.subname(
            i, enums::BranchTypeStrings[i]);
    }
}

} // namespace prefetch
} // namespace gem5
