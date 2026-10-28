/* Copyright (c) 2026 */

#include "mem/cache/prefetch/pdip.hh"

#include <algorithm>
#include <cstring>
#include <vector>

#include <sqlite3.h>
#include "mem/cache/mshr_trace.hh"

#include "arch/generic/isa.hh"
#include "base/intmath.hh"
#include "base/logging.hh"
#include "base/random.hh"
#include "cpu/o3/dyn_inst.hh"
#include "cpu/pred/bpred_unit.hh"
#include "cpu/pred/branch_type.hh"
#include "cpu/thread_context.hh"
#include "debug/HWPrefetch.hh"
#include "mem/cache/mshr.hh"
#include "mem/fec_translation_evidence.hh"
#include "mem/cache/prefetch/fec_coarse_cause.hh"
#include "mem/cache/prefetch/fec_line_monitor.hh"
#include "mem/cache/prefetch/call_cond_monitor.hh"
#include "mem/cache/prefetch/pdip_buffered_trigger.hh"
#include "mem/cache/prefetch/pdip_target_encoding.hh"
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
    : Base(p), cpu(p.cpu), cache(nullptr),
      fecCache(nullptr), enabled(p.enabled),
      monitorOnly(p.monitor_only),
      tableSets(p.source_virtualization && p.local_assoc ?
                p.local_entries / p.local_assoc : p.table_sets),
      tableAssoc(p.source_virtualization ? p.local_assoc : p.table_assoc),
      keyTableSets(p.table_sets),
      tagBits(p.tag_bits),
      useTriggerPosition(p.use_trigger_position),
      pdipKeyMode(p.pdip_key_mode),
      eventTriggerTraining(p.event_trigger_training),
      targetAddressBits(p.target_address_bits),
      targetsPerEntry(p.targets_per_entry),
      bufferedTriggerTraining(p.buffered_trigger_training),
      bufferedTriggerEntries(p.buffered_trigger_entries),
      bufferedTriggerQueueMargin(cyclesToTicks(p.buffered_trigger_queue_margin)),
      targetMaskBits(p.target_mask_bits),
      sourceRelativeTargetEncoding(p.source_relative_target_encoding),
      targetEncodingPayloadBits(p.target_encoding_payload_bits),
      targetEncodingConfidenceBits(p.target_encoding_confidence_bits),
      // L2-only snapshots have no stable feedback generation yet. Keep
      // outcome feedback disabled for virtualization until that is modeled.
      targetEncodingUsefulnessFeedback(p.target_encoding_usefulness_feedback &&
                                       !p.source_virtualization),
      targetEncodingIssueAll(p.target_encoding_issue_all),
      rowReplacement(p.row_replacement),
      pdipDebugDb(p.pdip_debug_db),
      branchEventsOnly(p.pdip_debug_mode == "branch-events"),
      callCondMonitorEnabled(p.call_cond_monitor),
      trainingProbability(p.training_probability),
      minFreeMSHRs(p.min_free_mshrs),
      highCostCycles(p.high_cost_cycles),
      fecPromotionDenominator(p.fec_promotion_denominator),
      requireBackendStall(p.require_backend_stall),
      ignoreReturns(p.ignore_returns), markReqAsPrefetch(p.mark_req_as_prefetch),
      squashPrefetches(p.squash_prefetches),
      repeatTriggerFilterEnabled(p.repeat_trigger_filter), cacheSnoop(p.cache_snoop),
      latency(cyclesToTicks(p.latency)), pfqSize(p.pfq_size), tqSize(p.tq_size),
      rng(Random::genRandom()), table(tableSets, std::vector<Entry>(tableAssoc)),
      sourceVirtualization(p.source_virtualization),
      overflowExtraTable(p.overflow_extra_entries),
      pendingBackingSize(p.backing_size),
      stats(this)
{
    fatal_if(p.overflow_extra_entries > 64,
             "PDIP overflow extra table is limited to 64 L1 entries");
    fatal_if(p.overflow_extra_entries &&
             (!sourceVirtualization || !sourceRelativeTargetEncoding),
             "PDIP overflow extra table requires source virtualization and HBE");
    fatal_if(sourceVirtualization && (!p.local_assoc ||
        p.local_entries % p.local_assoc),
        "PDIP local entries must be divisible by nonzero associativity");
    fatal_if(sourceVirtualization && (useTriggerPosition ||
        (pdipKeyMode != "baseline" && pdipKeyMode != "unified-trigger")),
        "Source virtualization requires line-key VA targets");
    if (!p.phr_stability_db.empty()) {
        fatal_if(!eventTriggerTraining && !bufferedTriggerTraining,
                 "PHR monitor requires event-trigger or "
                 "buffered-trigger request lifecycle");
        phrStabilityMonitor = std::make_unique<PhrStabilityMonitor>(
            p.phr_stability_db, p.phr_call_history_length,
            p.phr_cond_history_length, clockPeriod());
    }
    fatal_if((tableSets == 0 && !sourceVirtualization) ||
             keyTableSets == 0 || tableAssoc == 0 || targetsPerEntry == 0,
             "PDIP table dimensions must be non-zero");
    fatal_if(bufferedTriggerTraining && bufferedTriggerEntries == 0,
             "PDIP buffered trigger entries must be non-zero");
    fatal_if(eventTriggerTraining && (pdipKeyMode != "unified-trigger" ||
             bufferedTriggerTraining || useTriggerPosition),
             "PDIP event-trigger training requires unified-trigger line keys "
             "without buffered/position training");
    fatal_if(tagBits == 0 || tagBits > 63, "PDIP tag_bits must be in [1, 63]");
    fatal_if(useTriggerPosition && blkSize != 64,
             "PDIP explicit trigger position requires 64-byte cache lines");
    fatal_if(pdipKeyMode != "baseline" && pdipKeyMode != "unified-trigger",
             "PDIP pdip_key_mode must be baseline or unified-trigger");
    fatal_if(targetAddressBits != 34, "PDIP fixed signed line-displacement target codes have a 34-bit width");
    fatal_if(targetMaskBits == 0 || targetMaskBits > 63,
             "PDIP target_mask_bits must be in [1, 63]");
    fatal_if(p.pdip_debug_mode != "full" &&
             p.pdip_debug_mode != "branch-events",
             "PDIP pdip_debug_mode must be full or branch-events");
    fatal_if(branchEventsOnly && callCondMonitorEnabled,
             "PDIP branch-events debug mode cannot enable call-cond tracing");
    fatal_if(targetEncodingPayloadBits == 0 || targetEncodingPayloadBits > 64,
             "PDIP target_encoding_payload_bits must be in [1, 64]");
    fatal_if((targetEncodingConfidenceBits == 0 && sourceRelativeTargetEncoding) ||
             targetEncodingConfidenceBits > 7,
             "PDIP target_encoding_confidence_bits must be in [1, 7]");
    fatal_if(rowReplacement != "max-confidence" &&
             rowReplacement != "max-confidence-coverage" &&
             rowReplacement != "sum-confidence" &&
             rowReplacement != "nru",
             "PDIP row_replacement must be max-confidence, "
             "max-confidence-coverage, sum-confidence, or nru");
    fatal_if(!sourceRelativeTargetEncoding &&
        (targetAddressBits != 34 || targetsPerEntry != 2 ||
         targetMaskBits != 4 || targetEncodingConfidenceBits != 0 ||
         p.target_encoding_usefulness_feedback || rowReplacement != "nru" ||
         p.table_sets != 512 || p.table_assoc != 8 || tagBits != 10 || blkSize != 64 ||
         useTriggerPosition),
        "Fixed delta34 PDIP requires 512x8, two targets, mask4, no confidence "
        "or feedback, NRU and 64B line keys");
    fatal_if(!sourceRelativeTargetEncoding && sourceVirtualization &&
        p.backing_size != 44 * 1024,
        "Fixed delta34 virtualization requires 4096 backing rows in 44KiB");
    fatal_if(sourceRelativeTargetEncoding && targetAddressBits <= lBlkSize,
             "PDIP target_address_bits must exceed the cache-line offset");
    fatal_if((tableSets & (tableSets - 1)) != 0 ||
             (keyTableSets & (keyTableSets - 1)) != 0,
             "PDIP table_sets and logical key sets must be powers of two");
    fatal_if(fecPromotionDenominator == 0,
             "PDIP fec_promotion_denominator must be non-zero");
    initDebugDb();
    resteerTriggers.fill(MaxAddr);
    resteerTriggerPaddrs.fill(MaxAddr);
    resteerWindows.fill(0);
    resteerCauses.fill(TriggerCause::Resteer);
    resteerMetadata.fill(TriggerMetadata{});
    resteerFtqDistances.fill(0);
    lastTakenBranches.fill(MaxAddr);
    lastTakenBranchPaddrs.fill(MaxAddr);
    lastTakenMetadata.fill(TriggerMetadata{});
    lastMispredictSeq.fill(0);
    haveMispredictSeq.fill(false);
    previousCfi1.fill(MaxAddr);
    previousCfi2.fill(MaxAddr);
    contextPathHash.fill(0);
    callStacks.fill({});
    controlContexts.fill(ControlContext{});
    committedInsts.fill(0);
}

PriorityDirectedPrefetcher::~PriorityDirectedPrefetcher()
{
    closeDebugDb();
}

const char *
PriorityDirectedPrefetcher::controlRegionName(ControlRegion region)
{
    static constexpr const char *names[] = {
        "before_first_call", "call_to_return", "return_to_next_call",
        "unknown"
    };
    const auto index = static_cast<size_t>(region);
    return index < static_cast<size_t>(ControlRegion::NumRegions) - 1 ?
        names[index] : names[static_cast<size_t>(ControlRegion::Unknown)];
}

PriorityDirectedPrefetcher::ControlContext
PriorityDirectedPrefetcher::controlContext(ThreadID tid) const
{
    if (tid == InvalidThreadID || tid >= o3::MaxThreads)
        return ControlContext{};
    return controlContexts[tid];
}

bool
PriorityDirectedPrefetcher::usesCanonicalFecLifecycle() const
{
    return lineMonitor || bufferedTriggerTraining ||
        eventTriggerTraining;
}

void
PriorityDirectedPrefetcher::debugCallFrameOpen(ThreadID tid,
                                                const CallFrame &frame)
{
    if (!debugDb || branchEventsOnly || !monitorOnly)
        return;
    char *sql = sqlite3_mprintf(
        "INSERT INTO passive_call_frames(frame_id,thread_id,parent_frame_id,"
        "call_pc,call_target,return_pc,call_commit_tick,"
        "call_commit_inst) VALUES(%llu,%u,%llu,%lld,%lld,%lld,%lld,%llu);",
        (unsigned long long)frame.id, tid,
        (unsigned long long)frame.parentId, (long long)frame.callPc,
        (long long)frame.callTarget, (long long)frame.returnPc,
        (long long)frame.commitTick, (unsigned long long)frame.commitInst);
    sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
    sqlite3_free(sql);
}

void
PriorityDirectedPrefetcher::debugCallFrameClose(
    ThreadID tid, const CallFrame &frame, Addr return_inst_pc,
    Tick return_tick, uint64_t return_commit_inst,
    uint64_t inclusive_instructions, uint64_t exclusive_instructions)
{
    if (!debugDb || branchEventsOnly || !monitorOnly)
        return;
    char *sql = sqlite3_mprintf(
        "UPDATE passive_call_frames SET return_inst_pc=%lld,"
        "return_commit_tick=%lld,return_commit_inst=%llu,"
        "inclusive_instructions=%llu,exclusive_instructions=%llu,matched=1 "
        "WHERE frame_id=%llu AND thread_id=%u;",
        (long long)return_inst_pc, (long long)return_tick,
        (unsigned long long)return_commit_inst,
        (unsigned long long)inclusive_instructions,
        (unsigned long long)exclusive_instructions,
        (unsigned long long)frame.id, tid);
    sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
    sqlite3_free(sql);
}

void
PriorityDirectedPrefetcher::debugPdipPrefetchBranchEvent(
    const o3::DynInstPtr &inst, const char *branch_type,
    const char *mispredict_cause, bool mispredict)
{
    if (!debugDb || !inst || !inst->pdipPrefetchAtFetch)
        return;

    const char *lifecycle = mispredict ?
        "committed_mispredict" : "committed_correct";
    char *sql = sqlite3_mprintf(
        "INSERT INTO pdip_prefetch_branch_events("
        "residency_id,tid,seq_num,branch_pc,physical_line,target_offset,"
        "branch_type,predicted_taken,actual_taken,mispredict,mispredict_cause,"
        "fetch_tick,fill_tick,mispredict_tick,commit_tick,lifecycle) "
        "VALUES(%llu,%u,%llu,%lld,%lld,%u,%Q,%d,%d,%d,%Q,%lld,%lld,%lld,%lld,%Q);",
        (unsigned long long)inst->pdipPrefetchResidencyId,
        static_cast<unsigned>(inst->threadNumber),
        (unsigned long long)inst->seqNum,
        (long long)inst->pcState().instAddr(),
        (long long)inst->pdipPrefetchPhysicalLine,
        static_cast<unsigned>(inst->pdipPrefetchTargetOffset),
        branch_type ? branch_type : "unknown",
        inst->readPredTaken() ? 1 : 0,
        (inst->isUncondCtrl() || inst->pcState().branching()) ? 1 : 0,
        mispredict ? 1 : 0,
        mispredict_cause ? mispredict_cause : "none",
        (long long)inst->fetchTick,
        (long long)inst->pdipPrefetchFillTick,
        (long long)inst->pdipPrefetchMispredictTick,
        (long long)curTick(), lifecycle);
    fatal_if(sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr) !=
                 SQLITE_OK,
             "PDIP branch event insert failed: %s", sqlite3_errmsg(debugDb));
    sqlite3_free(sql);
}

void
PriorityDirectedPrefetcher::updateControlContext(const o3::DynInstPtr &inst)
{
    if (!inst)
        return;
    const ThreadID tid = inst->threadNumber;
    if (tid == InvalidThreadID || tid >= o3::MaxThreads)
        return;

    auto &context = controlContexts[tid];
    auto &stack = callStacks[tid];
    context.valid = true;
    if (inst->isSyscall()) {
        stack.clear();
        context.region = ControlRegion::Unknown;
        context.depth = 0;
        context.currentCallFrameId = 0;
        context.completedChildInvocationInstructions = 0;
        context.currentCallPc = MaxAddr;
        context.currentCallTarget = MaxAddr;
        context.currentReturnPc = MaxAddr;
        context.lastReturnInstPc = inst->pcState().instAddr();
        return;
    }
    if (inst->isCall()) {
        CallFrame frame;
        frame.id = nextCallFrameId++;
        frame.callPc = inst->pcState().instAddr();
        frame.callTarget = inst->readPredTarg().instAddr();
        frame.returnPc = frame.callPc + inst->staticInst->size();
        frame.commitTick = curTick();
        frame.commitInst = committedInsts[tid];
        frame.parentId = stack.empty() ? 0 : stack.back().id;
        stack.push_back(frame);
        debugCallFrameOpen(tid, frame);
        context.region = ControlRegion::CallToReturn;
        context.depth = stack.size();
        context.currentCallFrameId = frame.id;
        context.completedChildInvocationInstructions = 0;
        context.currentCallPc = frame.callPc;
        context.currentCallTarget = frame.callTarget;
        context.currentReturnPc = frame.returnPc;
        context.lastCallCommitTick = frame.commitTick;
        context.lastCallCommitInst = frame.commitInst;
        stats.callEntries++;
        return;
    }

    if (!inst->isReturn())
        return;

    stats.returnEntries++;
    context.lastReturnCommitTick = curTick();
    context.lastReturnInstPc = inst->pcState().instAddr();
    context.lastReturnCommitInst = committedInsts[tid];
    if (stack.empty()) {
        stats.unmatchedReturns++;
        context.region = ControlRegion::Unknown;
        context.depth = 0;
        context.currentCallFrameId = 0;
        context.completedChildInvocationInstructions = 0;
        context.currentCallPc = MaxAddr;
        context.currentCallTarget = MaxAddr;
        context.currentReturnPc = MaxAddr;
        return;
    }

    const CallFrame matchedFrame = stack.back();
    stack.pop_back();
    const uint64_t inclusive_instructions =
        committedInsts[tid] >= matchedFrame.commitInst ?
        committedInsts[tid] - matchedFrame.commitInst : 0;
    const uint64_t exclusive_instructions =
        inclusive_instructions >= matchedFrame.childInvocationInstructions ?
        inclusive_instructions - matchedFrame.childInvocationInstructions : 0;
    debugCallFrameClose(tid, matchedFrame, inst->pcState().instAddr(),
                        context.lastReturnCommitTick,
                        context.lastReturnCommitInst,
                        inclusive_instructions, exclusive_instructions);
    if (!stack.empty()) {
        stack.back().childInvocationInstructions += inclusive_instructions + 1;
    }
    context.depth = stack.size();
    if (stack.empty()) {
        context.region = ControlRegion::ReturnToNextCall;
        context.currentCallFrameId = matchedFrame.id;
        context.completedChildInvocationInstructions =
            matchedFrame.childInvocationInstructions;
        context.currentCallPc = matchedFrame.callPc;
        context.currentCallTarget = matchedFrame.callTarget;
        context.currentReturnPc = matchedFrame.returnPc;
        context.lastCallCommitTick = matchedFrame.commitTick;
        context.lastCallCommitInst = matchedFrame.commitInst;
        context.currentReturnPc = MaxAddr;
    } else {
        context.region = ControlRegion::CallToReturn;
        context.currentCallFrameId = stack.back().id;
        context.completedChildInvocationInstructions =
            stack.back().childInvocationInstructions;
        context.currentCallPc = stack.back().callPc;
        context.currentCallTarget = stack.back().callTarget;
        context.currentReturnPc = stack.back().returnPc;
        context.lastCallCommitTick = stack.back().commitTick;
        context.lastCallCommitInst = stack.back().commitInst;
    }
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
    const char *branch_schema =
        "PRAGMA journal_mode=WAL;"
        "PRAGMA synchronous=OFF;"
        "CREATE TABLE IF NOT EXISTS pdip_prefetch_branch_events("
        "id INTEGER PRIMARY KEY, residency_id INTEGER NOT NULL,"
        "tid INTEGER NOT NULL, seq_num INTEGER NOT NULL,"
        "branch_pc INTEGER NOT NULL, physical_line INTEGER NOT NULL,"
        "target_offset INTEGER NOT NULL, branch_type TEXT NOT NULL,"
        "predicted_taken INTEGER NOT NULL, actual_taken INTEGER NOT NULL,"
        "mispredict INTEGER NOT NULL, mispredict_cause TEXT NOT NULL,"
        "fetch_tick INTEGER NOT NULL, fill_tick INTEGER NOT NULL,"
        "mispredict_tick INTEGER NOT NULL, commit_tick INTEGER NOT NULL,"
        "lifecycle TEXT NOT NULL);";
    char *error = nullptr;
    fatal_if(sqlite3_exec(debugDb, branch_schema, nullptr, nullptr, &error) !=
                 SQLITE_OK,
             "Cannot create PDIP branch-event schema: %s",
             error ? error : "unknown");
    sqlite3_free(error);
    if (branchEventsOnly)
        return;
    const char *schema =
        "PRAGMA journal_mode=WAL;"
        "PRAGMA synchronous=OFF;"
        "CREATE TABLE IF NOT EXISTS pdip_target_overflow_events("
        "id INTEGER PRIMARY KEY, tick INTEGER NOT NULL,"
        "stats_epoch INTEGER NOT NULL, fec_epoch INTEGER NOT NULL,"
        "object TEXT NOT NULL, reason TEXT NOT NULL, target_domain TEXT NOT NULL,"
        "source INTEGER NOT NULL, target INTEGER NOT NULL,"
        "target_physical_line INTEGER NOT NULL, delta_lines INTEGER NOT NULL,"
        "delta_width INTEGER NOT NULL, required_bits INTEGER NOT NULL,"
        "available_bits INTEGER NOT NULL, mask_bits INTEGER NOT NULL,"
        "confidence_bits INTEGER NOT NULL, selected INTEGER NOT NULL,"
        "metadata_replay INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS key_semantics_events("
        "id INTEGER PRIMARY KEY, epoch INTEGER, tick INTEGER, action TEXT,"
        "core INTEGER, tid INTEGER, ftq INTEGER, ftq_start INTEGER,"
        "ftq_end INTEGER, branch_exit INTEGER, table_lookup_key INTEGER, training_key INTEGER,"
        "training_target INTEGER, event_trigger_pc INTEGER,"
        "event_trigger_line INTEGER, trigger_valid INTEGER, trigger_cause INTEGER,"
        "source_branch_seq INTEGER, source_ftq INTEGER, source_lookup_key INTEGER,"
        "source_lookup_tick INTEGER, event_tick INTEGER, source_lookup_matches INTEGER,"
        "training_eligible INTEGER, sampled INTEGER, trained INTEGER);"
        "CREATE TABLE IF NOT EXISTS trigger_events("
        "id INTEGER PRIMARY KEY, epoch INTEGER, tick INTEGER, trigger_addr INTEGER, action TEXT);"
        "CREATE TABLE IF NOT EXISTS passive_fec_events("
        "id INTEGER PRIMARY KEY, epoch INTEGER, tick INTEGER, physical_line INTEGER,"
        "trigger_addr INTEGER, target_pc INTEGER, cause TEXT, timely_selected INTEGER,"
        "stall_cycles INTEGER, backend_stalled INTEGER, high_cost INTEGER,"
        "valid_trigger INTEGER, training_eligible INTEGER, sampled INTEGER,"
        "trained INTEGER, ftq_insert_tick INTEGER, miss_tick INTEGER,"
        "refill_tick INTEGER, predicted_target INTEGER, second_target INTEGER,"
        "cfi_type INTEGER NOT NULL DEFAULT 0,"
        "predicted_successor INTEGER NOT NULL DEFAULT -1,"
        "previous_cfi1 INTEGER NOT NULL DEFAULT -1,"
        "previous_cfi2 INTEGER NOT NULL DEFAULT -1,"
        "path_hash INTEGER NOT NULL DEFAULT 0,"
        "trigger_branch_type INTEGER NOT NULL DEFAULT 0,"
        "trigger_predicted_taken INTEGER NOT NULL DEFAULT -1,"
        "trigger_actual_taken INTEGER NOT NULL DEFAULT -1,"
        "trigger_primary_btb_hit INTEGER NOT NULL DEFAULT -1,"
        "trigger_primary_btb_valid INTEGER NOT NULL DEFAULT -1,"
        "trigger_victim_btb_hit INTEGER NOT NULL DEFAULT -1,"
        "trigger_victim_btb_valid INTEGER NOT NULL DEFAULT -1,"
        "miss_service_cycles INTEGER NOT NULL DEFAULT -1,"
        "refill_latency_bucket INTEGER NOT NULL DEFAULT 0,"
        "line_history_class INTEGER NOT NULL DEFAULT 0,"
        "control_region TEXT NOT NULL DEFAULT 'unknown',"
        "call_depth_at_stall INTEGER NOT NULL DEFAULT 0,"
        "call_frame_id INTEGER NOT NULL DEFAULT 0,"
        "call_pc_at_stall INTEGER NOT NULL DEFAULT -1,"
        "call_target_at_stall INTEGER NOT NULL DEFAULT -1,"
        "return_pc_at_stall INTEGER NOT NULL DEFAULT -1,"
        "return_inst_pc_at_stall INTEGER NOT NULL DEFAULT -1,"
        "call_commit_tick INTEGER NOT NULL DEFAULT -1,"
        "return_commit_tick INTEGER NOT NULL DEFAULT -1,"
        "call_commit_inst INTEGER NOT NULL DEFAULT 0,"
        "stall_commit_inst INTEGER NOT NULL DEFAULT 0,"
        "finalize_commit_inst INTEGER NOT NULL DEFAULT 0,"
        "stall_tick INTEGER NOT NULL DEFAULT -1,"
        "call_to_stall_instructions INTEGER NOT NULL DEFAULT -1,"
        "call_to_stall_exclusive_instructions INTEGER NOT NULL DEFAULT -1,"
        "call_to_stall_cycles INTEGER NOT NULL DEFAULT -1,"
        "call_to_finalize_instructions INTEGER NOT NULL DEFAULT -1,"
        "call_to_finalize_cycles INTEGER NOT NULL DEFAULT -1,"
        "coarse_cause TEXT NOT NULL DEFAULT 'unknown_or_overlap',"
        "blocking_condition TEXT NOT NULL DEFAULT 'l1i_miss',"
        "l1i_state TEXT NOT NULL DEFAULT 'resident_unknown',"
        "prefetch_state TEXT NOT NULL DEFAULT 'prefetch_state_unknown',"
        "itlb_state TEXT NOT NULL DEFAULT 'itlb_state_unknown',"
        "service_path TEXT NOT NULL DEFAULT 'refill_unobserved',"
        "cause_confidence TEXT NOT NULL DEFAULT 'insufficient_evidence',"
        "control_flow_mode TEXT NOT NULL DEFAULT 'none',"
        "prefetch_source TEXT NOT NULL DEFAULT 'none',"
        "redirect_tick INTEGER NOT NULL DEFAULT -1,"
        "redirect_pc INTEGER NOT NULL DEFAULT -1,"
        "redirect_target INTEGER NOT NULL DEFAULT -1,"
        "line_fill_tick INTEGER NOT NULL DEFAULT -1,"
        "line_removal_tick INTEGER NOT NULL DEFAULT -1,"
        "prefetch_issue_tick INTEGER NOT NULL DEFAULT -1,"
        "prefetch_arrival_tick INTEGER NOT NULL DEFAULT -1,"
        "prefetch_use_tick INTEGER NOT NULL DEFAULT -1,"
        "prefetch_removal_tick INTEGER NOT NULL DEFAULT -1,"
        "translation_start_tick INTEGER NOT NULL DEFAULT -1,"
        "translation_end_tick INTEGER NOT NULL DEFAULT -1,"
        "itlb_capacity_eviction_tick INTEGER NOT NULL DEFAULT -1,"
        "prefetch_opportunity INTEGER NOT NULL DEFAULT 0,"
        "first_itlb_decode_stall_tick INTEGER NOT NULL DEFAULT -1,"
        "itlb_decode_stall_cycles INTEGER NOT NULL DEFAULT 0);"
        "CREATE TABLE IF NOT EXISTS passive_call_frames("
        "frame_id INTEGER PRIMARY KEY, thread_id INTEGER NOT NULL,"
        "parent_frame_id INTEGER NOT NULL DEFAULT 0,"
        "call_pc INTEGER NOT NULL, call_target INTEGER NOT NULL,"
        "return_pc INTEGER NOT NULL, call_commit_tick INTEGER NOT NULL,"
        "call_commit_inst INTEGER NOT NULL, return_inst_pc INTEGER NOT NULL DEFAULT -1,"
        "return_commit_tick INTEGER NOT NULL DEFAULT -1,"
        "return_commit_inst INTEGER NOT NULL DEFAULT -1,"
        "inclusive_instructions INTEGER NOT NULL DEFAULT -1,"
        "exclusive_instructions INTEGER NOT NULL DEFAULT -1,"
        "matched INTEGER NOT NULL DEFAULT 0);"
        "CREATE TABLE IF NOT EXISTS active_lifecycle_events("
        "id INTEGER PRIMARY KEY, epoch INTEGER, tick INTEGER, action TEXT,"
        "trigger_addr INTEGER, target_addr INTEGER, target_physical_line INTEGER,"
        "relation_frequency INTEGER, target_line_frequency INTEGER,"
        "sampled INTEGER, trained INTEGER, row_allocated INTEGER,"
        "target_inserted INTEGER, target_updated INTEGER,"
        "first_lookup_tick INTEGER, lookup_before_eviction INTEGER,"
        "replacement INTEGER, reuse INTEGER, reinsert INTEGER,"
        "live_target_count INTEGER, duplicate_target_reference_count INTEGER,"
        "row_occupancy INTEGER, useful INTEGER, late INTEGER, unused INTEGER,"
        "timely INTEGER);";
    error = nullptr;
    fatal_if(sqlite3_exec(debugDb, schema, nullptr, nullptr, &error) != SQLITE_OK,
             "Cannot create PDIP debug schema: %s", error ? error : "unknown");
    sqlite3_free(error);
    const std::array<std::pair<const char *, const char *>, 65> event_columns = {{
        {"training_eligible", "INTEGER NOT NULL DEFAULT 0"},
        {"sampled", "INTEGER NOT NULL DEFAULT 0"},
        {"trained", "INTEGER NOT NULL DEFAULT 0"},
        {"ftq_insert_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"miss_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"refill_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"predicted_target", "INTEGER NOT NULL DEFAULT -1"},
        {"second_target", "INTEGER NOT NULL DEFAULT -1"},
        {"cfi_type", "INTEGER NOT NULL DEFAULT 0"},
        {"predicted_successor", "INTEGER NOT NULL DEFAULT -1"},
        {"previous_cfi1", "INTEGER NOT NULL DEFAULT -1"},
        {"previous_cfi2", "INTEGER NOT NULL DEFAULT -1"},
        {"path_hash", "INTEGER NOT NULL DEFAULT 0"},
        {"trigger_branch_type", "INTEGER NOT NULL DEFAULT 0"},
        {"trigger_predicted_taken", "INTEGER NOT NULL DEFAULT -1"},
        {"trigger_actual_taken", "INTEGER NOT NULL DEFAULT -1"},
        {"trigger_primary_btb_hit", "INTEGER NOT NULL DEFAULT -1"},
        {"trigger_primary_btb_valid", "INTEGER NOT NULL DEFAULT -1"},
        {"trigger_victim_btb_hit", "INTEGER NOT NULL DEFAULT -1"},
        {"trigger_victim_btb_valid", "INTEGER NOT NULL DEFAULT -1"},
        {"miss_service_cycles", "INTEGER NOT NULL DEFAULT -1"},
        {"refill_latency_bucket", "INTEGER NOT NULL DEFAULT 0"},
        {"line_history_class", "INTEGER NOT NULL DEFAULT 0"},
        {"control_region", "TEXT NOT NULL DEFAULT 'unknown'"},
        {"call_depth_at_stall", "INTEGER NOT NULL DEFAULT 0"},
        {"call_frame_id", "INTEGER NOT NULL DEFAULT 0"},
        {"call_pc_at_stall", "INTEGER NOT NULL DEFAULT -1"},
        {"call_target_at_stall", "INTEGER NOT NULL DEFAULT -1"},
        {"return_pc_at_stall", "INTEGER NOT NULL DEFAULT -1"},
        {"return_inst_pc_at_stall", "INTEGER NOT NULL DEFAULT -1"},
        {"call_commit_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"return_commit_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"call_commit_inst", "INTEGER NOT NULL DEFAULT 0"},
        {"stall_commit_inst", "INTEGER NOT NULL DEFAULT 0"},
        {"finalize_commit_inst", "INTEGER NOT NULL DEFAULT 0"},
        {"stall_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"call_to_stall_instructions", "INTEGER NOT NULL DEFAULT -1"},
        {"call_to_stall_exclusive_instructions", "INTEGER NOT NULL DEFAULT -1"},
        {"call_to_stall_cycles", "INTEGER NOT NULL DEFAULT -1"},
        {"call_to_finalize_instructions", "INTEGER NOT NULL DEFAULT -1"},
        {"call_to_finalize_cycles", "INTEGER NOT NULL DEFAULT -1"},
        {"coarse_cause", "TEXT NOT NULL DEFAULT 'unknown_or_overlap'"},
        {"blocking_condition", "TEXT NOT NULL DEFAULT 'l1i_miss'"},
        {"l1i_state", "TEXT NOT NULL DEFAULT 'resident_unknown'"},
        {"prefetch_state", "TEXT NOT NULL DEFAULT 'prefetch_state_unknown'"},
        {"itlb_state", "TEXT NOT NULL DEFAULT 'itlb_state_unknown'"},
        {"service_path", "TEXT NOT NULL DEFAULT 'refill_unobserved'"},
        {"cause_confidence", "TEXT NOT NULL DEFAULT 'insufficient_evidence'"},
        {"control_flow_mode", "TEXT NOT NULL DEFAULT 'none'"},
        {"prefetch_source", "TEXT NOT NULL DEFAULT 'none'"},
        {"redirect_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"redirect_pc", "INTEGER NOT NULL DEFAULT -1"},
        {"redirect_target", "INTEGER NOT NULL DEFAULT -1"},
        {"line_fill_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"line_removal_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"prefetch_issue_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"prefetch_arrival_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"prefetch_use_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"prefetch_removal_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"translation_start_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"translation_end_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"itlb_capacity_eviction_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"prefetch_opportunity", "INTEGER NOT NULL DEFAULT 0"},
        {"first_itlb_decode_stall_tick", "INTEGER NOT NULL DEFAULT -1"},
        {"itlb_decode_stall_cycles", "INTEGER NOT NULL DEFAULT 0"},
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
    const std::array<std::pair<const char *, const char *>, 3> frame_columns = {{
        {"parent_frame_id", "INTEGER NOT NULL DEFAULT 0"},
        {"inclusive_instructions", "INTEGER NOT NULL DEFAULT -1"},
        {"exclusive_instructions", "INTEGER NOT NULL DEFAULT -1"},
    }};
    for (const auto &[name, type] : frame_columns) {
        bool found = false;
        sqlite3_stmt *statement = nullptr;
        if (sqlite3_prepare_v2(debugDb,
                "PRAGMA table_info(passive_call_frames);", -1,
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
                std::string("ALTER TABLE passive_call_frames ADD COLUMN ") +
                name + " " + type + ";";
            fatal_if(sqlite3_exec(debugDb, alter.c_str(), nullptr, nullptr,
                                  &error) != SQLITE_OK,
                     "Cannot extend PDIP call-frame schema: %s",
                     error ? error : "unknown");
            sqlite3_free(error);
            error = nullptr;
        }
    }
    lineMonitor = std::make_unique<FecLineMonitor>(debugDb, blkSize);
    if (callCondMonitorEnabled)
        callCondMonitor = std::make_unique<CallCondMonitor>(debugDb, blkSize, cpu);
}

void
PriorityDirectedPrefetcher::closeDebugDb()
{
    callCondMonitor.reset();
    lineMonitor.reset();
    if (debugDb) {
        sqlite3_exec(debugDb, "PRAGMA wal_checkpoint(TRUNCATE);", nullptr,
                     nullptr, nullptr);
        sqlite3_close(debugDb);
        debugDb = nullptr;
    }
}

void
PriorityDirectedPrefetcher::debugTriggerEvent(const char *action, Addr trigger)
{
    if (!debugDb || branchEventsOnly)
        return;
    char *sql = sqlite3_mprintf(
        "INSERT INTO trigger_events VALUES(NULL,%llu,%llu,%llu,'%q');",
        (unsigned long long)fecEpochIndex, (unsigned long long)curTick(),
        (unsigned long long)trigger, action);
    sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
    sqlite3_free(sql);
}

void
PriorityDirectedPrefetcher::debugActiveLifecycleEvent(
    const char *action, Addr trigger, Addr target, Addr targetPhysicalLine,
    bool sampled, bool trained, bool rowAllocated, bool targetInserted,
    bool targetUpdated, bool lookupBeforeEviction, bool replacement,
    bool reuse, bool reinsert, int useful, int late, int unused, int timely,
    Tick firstLookupTick)
{
    if (!debugDb || branchEventsOnly || monitorOnly)
        return;

    const FecCorrelation correlation{trigger,
        targetPhysicalLine == MaxAddr ? target : targetPhysicalLine};
    const auto &correlationHistory = targetPhysicalLine == MaxAddr ?
        admissionCorrelationHistory : activePhysicalCorrelationHistory;
    const auto &lineHistory = targetPhysicalLine == MaxAddr ?
        admissionLineHistory : activePhysicalLineHistory;
    const auto relation = correlationHistory.find(correlation);
    const auto line = lineHistory.find(correlation.target);
    const uint64_t relationFrequency = relation ==
        correlationHistory.end() ? 0 : relation->second.events;
    const uint64_t targetLineFrequency = line == lineHistory.end() ?
        0 : line->second.events;
    size_t liveTargets = 0;
    size_t duplicateReferences = 0;
    std::unordered_map<Addr, size_t> references;
    for (const auto &set : table) {
        for (const auto &entry : set) {
            if (!entry.valid)
                continue;
            for (const auto &known : entry.targets) {
                const Addr address = targetAddress(entry, known, entry.trigger);
                liveTargets++;
                references[address]++;
            }
        }
    }
    for (const auto &[address, count] : references)
        if (count > 1)
            duplicateReferences += count - 1;

    size_t rowOccupancy = 0;
    if (trigger != MaxAddr && tableSets) {
        for (const auto &entry : table[setIndex(trigger)])
            rowOccupancy += entry.valid ? 1 : 0;
    }
    const auto physical = targetPhysicalLine == MaxAddr ? target :
        targetPhysicalLine;
    const auto firstTick = firstLookupTick == MaxTick ? -1LL :
        static_cast<long long>(firstLookupTick);
    char *sql = sqlite3_mprintf(
        "INSERT INTO active_lifecycle_events("
        "epoch,tick,action,trigger_addr,target_addr,target_physical_line,"
        "relation_frequency,target_line_frequency,sampled,trained,row_allocated,"
        "target_inserted,target_updated,first_lookup_tick,lookup_before_eviction,"
        "replacement,reuse,reinsert,live_target_count,"
        "duplicate_target_reference_count,row_occupancy,useful,late,unused,timely)"
        " VALUES(%llu,%llu,'%q',%lld,%lld,%lld,%llu,%llu,%d,%d,%d,%d,%d,%lld,%d,"
        "%d,%d,%d,%llu,%llu,%llu,%d,%d,%d,%d);",
        (unsigned long long)fecEpochIndex, (unsigned long long)curTick(),
        action, (long long)trigger, (long long)target, (long long)physical,
        (unsigned long long)relationFrequency,
        (unsigned long long)targetLineFrequency, sampled ? 1 : 0,
        trained ? 1 : 0, rowAllocated ? 1 : 0, targetInserted ? 1 : 0,
        targetUpdated ? 1 : 0, firstTick, lookupBeforeEviction ? 1 : 0,
        replacement ? 1 : 0, reuse ? 1 : 0, reinsert ? 1 : 0,
        (unsigned long long)liveTargets,
        (unsigned long long)duplicateReferences,
        (unsigned long long)rowOccupancy, useful, late, unused, timely);
    sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
    sqlite3_free(sql);
}

void
PriorityDirectedPrefetcher::debugPassiveFecEvent(
    Addr line, Addr trigger, Addr target_pc, unsigned cause,
    bool timely_selected, uint64_t stall_cycles, bool backend_stalled,
    bool high_cost, bool valid_trigger, bool training_eligible,
    bool sampled, bool trained, Tick ftq_insert_tick, Tick miss_tick,
    Tick refill_tick, Addr predicted_target, Addr second_target,
    uint8_t cfi_type, Addr predicted_successor, Addr previous_cfi1,
    Addr previous_cfi2, uint64_t path_hash,
    const TriggerMetadata &trigger_metadata, uint8_t line_history_class,
    const ControlContext &control_context, Tick stall_tick,
    uint64_t stall_commit_inst, uint64_t finalize_commit_inst,
    int64_t call_to_stall_instructions,
    int64_t call_to_stall_exclusive_instructions,
    int64_t call_to_stall_cycles,
    int64_t call_to_finalize_instructions, int64_t call_to_finalize_cycles,
    const CoarseEvidence &coarse)
{
    if (!debugDb || branchEventsOnly)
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
            valid_trigger, training_eligible, sampled, trained,
            ftq_insert_tick, miss_tick, refill_tick, predicted_target,
            second_target, cfi_type, predicted_successor, previous_cfi1,
            previous_cfi2, path_hash,
            static_cast<uint8_t>(trigger_metadata.branchType),
            trigger_metadata.predictedTaken, trigger_metadata.actualTaken,
            trigger_metadata.primaryBtbHit, trigger_metadata.primaryBtbValid,
            trigger_metadata.victimBtbHit, trigger_metadata.victimBtbValid,
            (refill_tick != MaxTick && refill_tick >= miss_tick) ?
                static_cast<int64_t>((refill_tick - miss_tick) /
                                     clockPeriod()) : -1,
            static_cast<uint8_t>(
                refill_tick != MaxTick && refill_tick >= miss_tick ?
                    ((refill_tick - miss_tick) / clockPeriod() <= 10 ?
                         RefillLatencyBucket::Cycles0To10 :
                     (refill_tick - miss_tick) / clockPeriod() <= 20 ?
                         RefillLatencyBucket::Cycles11To20 :
                     (refill_tick - miss_tick) / clockPeriod() <= 50 ?
                         RefillLatencyBucket::Cycles21To50 :
                     (refill_tick - miss_tick) / clockPeriod() <= 100 ?
                         RefillLatencyBucket::Cycles51To100 :
                         RefillLatencyBucket::Cycles101Plus) :
                    RefillLatencyBucket::NoEvidence),
            line_history_class, static_cast<uint8_t>(control_context.region),
            control_context.currentCallFrameId,
            control_context.depth, control_context.currentCallPc,
            control_context.currentCallTarget, control_context.currentReturnPc,
            control_context.lastReturnInstPc,
            control_context.lastCallCommitTick,
            control_context.lastReturnCommitTick,
            control_context.lastCallCommitInst, stall_commit_inst,
            finalize_commit_inst, stall_tick, call_to_stall_instructions,
            call_to_stall_exclusive_instructions, call_to_stall_cycles,
            call_to_finalize_instructions,
            call_to_finalize_cycles, coarse});
        should_flush = passiveFecEvents.size() >= 4096;
    }
    if (should_flush)
        flushPassiveFecEvents();
}

void
PriorityDirectedPrefetcher::flushPassiveFecEvents()
{
    if (!debugDb || branchEventsOnly)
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
        "INSERT INTO passive_fec_events("
        "epoch,tick,physical_line,trigger_addr,target_pc,cause,"
        "timely_selected,stall_cycles,backend_stalled,high_cost,"
        "valid_trigger,training_eligible,sampled,trained,ftq_insert_tick,"
        "miss_tick,refill_tick,predicted_target,second_target,cfi_type,"
        "predicted_successor,previous_cfi1,previous_cfi2,path_hash,"
        "trigger_branch_type,trigger_predicted_taken,trigger_actual_taken,"
        "trigger_primary_btb_hit,trigger_primary_btb_valid,"
        "trigger_victim_btb_hit,trigger_victim_btb_valid,miss_service_cycles,"
        "refill_latency_bucket,line_history_class,control_region,"
        "call_frame_id,call_depth_at_stall,call_pc_at_stall,call_target_at_stall,"
        "return_pc_at_stall,return_inst_pc_at_stall,call_commit_tick,"
        "return_commit_tick,call_commit_inst,stall_commit_inst,"
        "finalize_commit_inst,stall_tick,call_to_stall_instructions,"
        "call_to_stall_exclusive_instructions,call_to_stall_cycles,"
        "call_to_finalize_instructions,"
        "call_to_finalize_cycles,"
        "coarse_cause,"
        "blocking_condition,"
        "l1i_state,"
        "prefetch_state,"
        "itlb_state,"
        "service_path,"
        "cause_confidence,"
        "control_flow_mode,"
        "prefetch_source,"
        "redirect_tick,"
        "redirect_pc,"
        "redirect_target,"
        "line_fill_tick,"
        "line_removal_tick,"
        "prefetch_issue_tick,"
        "prefetch_arrival_tick,"
        "prefetch_use_tick,"
        "prefetch_removal_tick,"
        "translation_start_tick,"
        "translation_end_tick,"
        "itlb_capacity_eviction_tick,"
        "prefetch_opportunity,first_itlb_decode_stall_tick,"
        "itlb_decode_stall_cycles) VALUES("
        "%llu,%llu,%lld,%lld,%lld,'%q',%d,%llu,%d,%d,%d,%d,%d,%d,"
        "%lld,%lld,%lld,%lld,%lld,%d,%lld,%lld,%lld,%llu,"
        "%u,%d,%d,%d,%d,%d,%d,%lld,%u,%u,'%q',%llu,%u,%lld,%lld,%lld,%lld,"
        "%lld,%lld,%llu,%llu,%llu,%lld,%lld,%lld,%lld,%lld,%lld,"
        "'%q','%q','%q','%q','%q','%q','%q','%q','%q',%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%lld,%d,%lld,%llu);",
        (unsigned long long)event.epoch, (unsigned long long)event.tick,
        (long long)event.physicalLine,
        (long long)event.trigger,
        (long long)event.targetPc, names[event.cause],
        event.timelySelected ? 1 : 0,
        (unsigned long long)event.stallCycles,
        event.backendStalled ? 1 : 0, event.highCost ? 1 : 0,
        event.validTrigger ? 1 : 0, event.trainingEligible ? 1 : 0,
        event.sampled ? 1 : 0, event.trained ? 1 : 0,
        (long long)event.ftqInsertTick, (long long)event.missTick,
        (long long)event.refillTick, (long long)event.predictedTarget,
        (long long)event.secondTarget, event.cfiType,
        (long long)event.predictedSuccessor, (long long)event.previousCfi1,
        (long long)event.previousCfi2,
        (unsigned long long)event.pathHash,
        event.triggerBranchType, event.triggerPredictedTaken,
        event.triggerActualTaken, event.triggerPrimaryBtbHit,
        event.triggerPrimaryBtbValid, event.triggerVictimBtbHit,
        event.triggerVictimBtbValid, (long long)event.missServiceCycles,
        event.refillLatencyBucket, event.lineHistoryClass,
        controlRegionName(static_cast<ControlRegion>(event.controlRegion)),
        (unsigned long long)event.callFrameId,
        event.callDepthAtStall, (long long)event.callPcAtStall,
        (long long)event.callTargetAtStall,
        (long long)event.returnPcAtStall,
        (long long)event.returnInstPcAtStall,
        (long long)event.callCommitTick,
        (long long)event.returnCommitTick,
        (unsigned long long)event.callCommitInst,
        (unsigned long long)event.stallCommitInst,
        (unsigned long long)event.finalizeCommitInst,
        (long long)event.stallTick,
        (long long)event.callToStallInstructions,
        (long long)event.callToStallExclusiveInstructions,
        (long long)event.callToStallCycles,
        (long long)event.callToFinalizeInstructions,
        (long long)event.callToFinalizeCycles,
        event.coarse.cause,
        event.coarse.blocking,
        event.coarse.l1i,
        event.coarse.prefetch,
        event.coarse.itlb,
        event.coarse.service,
        event.coarse.confidence,
        event.coarse.controlMode,
        event.coarse.prefetchSource,
        (long long)event.coarse.redirectTick,
        (long long)event.coarse.redirectPc,
        (long long)event.coarse.redirectTarget,
        (long long)event.coarse.lineFillTick,
        (long long)event.coarse.lineRemovalTick,
        (long long)event.coarse.prefetchIssueTick,
        (long long)event.coarse.prefetchArrivalTick,
        (long long)event.coarse.prefetchUseTick,
        (long long)event.coarse.prefetchRemovalTick,
        (long long)event.coarse.translationStart,
        (long long)event.coarse.translationEnd,
        (long long)event.coarse.itlbEvictionTick,
        event.coarse.opportunity ? 1 : 0,
        (long long)event.coarse.firstItlbDecodeStallTick,
        (unsigned long long)event.coarse.itlbDecodeStallCycles);
        fatal_if(sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr) !=
                 SQLITE_OK, "FEC event insert failed: %s", sqlite3_errmsg(debugDb));
        if (lineMonitor)
            lineMonitor->fec(sqlite3_last_insert_rowid(debugDb),
                             event.coarse.lineRequest, event.physicalLine);
        sqlite3_free(sql);
    }
    sqlite3_exec(debugDb, "COMMIT;", nullptr, nullptr, nullptr);
    passiveFecEvents.clear();
}

PriorityDirectedPrefetcher::EntryMeasurementPtr
PriorityDirectedPrefetcher::createEntryMeasurement()
{
    auto measurement = std::make_shared<EntryMeasurement>();
    measurement->statsEpoch = tableEntryStatsEpoch;
    return measurement;
}

void
PriorityDirectedPrefetcher::resetStats()
{
    Base::resetStats();
    metadataRetryStart = metadataRetries.size();
    metadataRetryAdds = metadataRetryTakes = 0;
    ++tableEntryStatsEpoch;
    for (auto &set : table) {
        for (auto &entry : set) {
            if (entry.valid)
                entry.measurement = createEntryMeasurement();
        }
    }
    if (phrStabilityMonitor)
        phrStabilityMonitor->reset(curTick());
    requestStatsEpoch = curTick();
    requestLifecycle.reset();
    if (callCondMonitor)
        callCondMonitor->reset();
    if (lineMonitor)
        lineMonitor->reset();
    if (debugDb && branchEventsOnly) {
        sqlite3_exec(debugDb, "DELETE FROM pdip_prefetch_branch_events;",
                     nullptr, nullptr, nullptr);
    } else if (debugDb) {
        sqlite3_exec(debugDb,
                     "DELETE FROM pdip_target_overflow_events;"
                     "DELETE FROM passive_fec_events;"
                     "DELETE FROM key_semantics_events;"
                     "DELETE FROM passive_call_frames;"
                     "DELETE FROM pdip_prefetch_branch_events;",
                     nullptr, nullptr, nullptr);
    }
    if (!monitorOnly && !branchEventsOnly && debugDb)
        sqlite3_exec(debugDb, "DELETE FROM active_lifecycle_events;",
                     nullptr, nullptr, nullptr);
    passiveTargetHistory.clear();
    coarseRedirects.fill(RedirectEvidence{});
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
    activePhysicalCorrelationHistory.clear();
    activePhysicalLineHistory.clear();
    admissionTargetTriggers.clear();
    admissionPendingFirstLookup.clear();
    activeFirstLookupTick.clear();
    // Redirect events are functional history. Preserve warmup entries and
    // the dynamic admission flags; interval counters describe new events.
    for (auto &[ftn, state] : ftqs) {
        for (auto &miss : state.misses) {
            miss.bufferedTriggerValid = false;
            miss.bufferedTriggerSelectionDone = false;
            miss.bufferedTriggerTimely = false;
            miss.bufferedTrigger.reset();
        }
    }
    for (auto &state : recentFtqs) {
        for (auto &miss : state.misses) {
            miss.bufferedTriggerValid = false;
            miss.bufferedTriggerSelectionDone = false;
            miss.bufferedTriggerTimely = false;
            miss.bufferedTrigger.reset();
        }
    }
    // FTQ key history is functional predictor state and survives reset.
    callStacks.fill({});
    controlContexts.fill(ControlContext{});
    committedInsts.fill(0);
    nextCallFrameId = 1;
    fecLineHistory.clear();
    fecLineGapHistory.clear();
    fecLineGapStatsFinalizedFecs = 0;
    fecEpochSeen.clear();
    fecEpochLines.clear();
    prevFecEpochSeen.clear();
    prevFecEpochLines.clear();
    for (auto &recoveries : pendingBtbRecoveries)
        recoveries.clear();
    for (auto &fetches : pendingBtbTargetFetches)
        fetches.clear();

    // Preserve live/in-flight PDIP provenance for notifyFill and request
    // outcomes. Exclude pre-reset requests from outcome
    // attribution instead.
    for (auto &[line, info] : pdipIssuedLines)
        info.countOutcomes = false;
    for (auto &[line, info] : pdipPrefetchedLines)
        info.countOutcomes = false;
    pdipWindowTokensByLine.clear();
    pdipWindowIssuedRequests.clear();
    for (auto &request : pfq)
        request.windowToken = 0;
    for (auto &request : translationq)
        request.windowToken = 0;
}

void
PriorityDirectedPrefetcher::preDumpStats()
{
    Base::preDumpStats();
    stats.overflowExtraCapacityAtDump = overflowExtraTable.getCapacity();
    stats.overflowExtraEntriesAtDump = overflowExtraTable.size();
    if (sourceVirtualization) {
        virtualStats.pendingAtDump = metadataPending.size();
        virtualStats.writebacksAtDump = metadataWritebacks.size();
        virtualStats.retryAtReset = metadataRetryStart;
        virtualStats.retryEnqueued = metadataRetryAdds;
        virtualStats.retryDequeued = metadataRetryTakes;
        virtualStats.retryAtDump = metadataRetries.size();
    }
    if (phrStabilityMonitor)
        phrStabilityMonitor->dump();
    flushPassiveFecEvents();
    if (callCondMonitor)
        callCondMonitor->dump();
    if (lineMonitor)
        lineMonitor->dump();
    uint64_t resident_entries = 0;
    uint64_t resident_used_entries = 0;
    uint64_t resident_demand_used_gt3 = 0;
    uint64_t resident_timely_useful_gt3 = 0;
    for (const auto &set : table) {
        for (const auto &entry : set) {
            if (!entry.valid)
                continue;
            ++resident_entries;
            if (!entry.measurement ||
                entry.measurement->statsEpoch != tableEntryStatsEpoch)
                continue;
            if (entry.measurement->used)
                ++resident_used_entries;
            if (entry.measurement->demandUsedPrefetches > 3)
                ++resident_demand_used_gt3;
            if (entry.measurement->timelyUsefulPrefetches > 3)
                ++resident_timely_useful_gt3;
        }
    }
    stats.tableEntryCapacityAtDump = uint64_t(tableSets) * tableAssoc;
    stats.tableEntriesResidentAtDump = resident_entries;
    stats.tableEntriesUsedAtDump = resident_used_entries;
    stats.tableEntriesDemandUsedGt3AtDump = resident_demand_used_gt3;
    stats.tableEntriesTimelyUsefulGt3AtDump = resident_timely_useful_gt3;
    const auto requests = requestLifecycle.snapshot();
    stats.pdipQueueIssued = requests.issued;
    stats.pdipAccepted = requests.accepted;
    stats.pdipDropped = requests.dropped;
    stats.pdipAcceptedRefills = requests.fills;
    stats.admissionTimelyUsefulPrefetches = requests.timely;
    stats.admissionLatePrefetches = requests.late;
    stats.admissionUnusedPrefetches = requests.unused;
    stats.pdipOutstandingInflight = requests.inflight;
    stats.pdipResidentUnconsumed = requests.resident;
    stats.pdipOtherClosedInvalidated = requests.invalidated;
    stats.pdipOtherClosedNoAllocation = requests.noAllocation;
    stats.pdipWindowsUnclosed = stats.pdipWindowHits.value() -
        stats.pdipWindowsClosed.value();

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
                panic_if(capacity == 0 || entry.targets.size() > capacity,
                         "PDIP live encoded row exceeds its payload");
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
    const unsigned key_sets = sourceVirtualization ? keyTableSets : tableSets;
    const Addr raw = trigger >> (lBlkSize + floorLog2(key_sets));
    return raw & ((Addr(1) << tagBits) - 1);
}

Addr
PriorityDirectedPrefetcher::lookupKey(const FTQState &state,
                                       Addr baselineLookup) const
{
    // Lookup belongs to the inserted FTQ address.
    return baselineLookup;
}

Addr
PriorityDirectedPrefetcher::eventTrainingKey(const FTQState &state) const
{
    const auto &event = state.eventTrigger;
    if (state.trigger == MaxAddr || !event || event->squashed ||
        event->eventTick > state.insertTick)
        return MaxAddr;
    return event->key;
}

Addr
PriorityDirectedPrefetcher::trainingKey(const FTQState &state,
                                         Addr baselineTrigger,
                                         const BufferedPdipTrigger *buffered) const
{
    if (buffered)
        return buffered->tableKey;
    if (bufferedTriggerTraining)
        return baselineTrigger;
    if (eventTriggerTraining)
        return eventTrainingKey(state);
    if (pdipKeyMode == "baseline")
        return baselineTrigger;
    return state.tableLookupKey;
}

uint8_t
PriorityDirectedPrefetcher::triggerPosition(Addr trigger) const
{
    return useTriggerPosition ? static_cast<uint8_t>(trigger & 0x3f) : 0;
}

PriorityDirectedPrefetcher::Entry *
PriorityDirectedPrefetcher::find(Addr trigger)
{
    if (trigger == MaxAddr)
        return nullptr;
    if (sourceVirtualization) {
        auto key = metadataOperationKey;
        key.source = blockAddress(trigger);
        return findMetadata(key);
    }
    for (auto &entry : table[setIndex(trigger)]) {
        if (entry.valid && entry.tag == tag(trigger) &&
            entry.triggerPosition == triggerPosition(trigger)) {
            entry.nru = false;
            return &entry;
        }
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
PriorityDirectedPrefetcher::recordActivePhysicalObservation(
    Addr trigger, Addr targetLine)
{
    if (monitorOnly)
        return;
    const FecCorrelation correlation{trigger, targetLine};
    auto &relation = activePhysicalCorrelationHistory[correlation];
    if (relation.seen) {
        const uint64_t gap = fecEpochIndex - relation.lastEpoch;
        relation.gaps[admissionGapBucket(gap)]++;
    }
    relation.events++;
    relation.lastEpoch = fecEpochIndex;
    relation.seen = true;
    auto &line = activePhysicalLineHistory[targetLine];
    if (line.seen) {
        const uint64_t gap = fecEpochIndex - line.lastEpoch;
        line.gaps[admissionGapBucket(gap)]++;
    }
    line.events++;
    line.lastEpoch = fecEpochIndex;
    line.seen = true;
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
    debugActiveLifecycleEvent(
        "outcome", correlation.trigger, correlation.target, MaxAddr,
        false, false, false, false, false, false, false, false, false,
        outcome == 0 ? 1 : 0, outcome == 1 ? 1 : 0, outcome == 2 ? 1 : 0,
        outcome == 0 ? 1 : 0);
}

Addr
PriorityDirectedPrefetcher::targetAddress(const Entry &entry,
                                          const Target &target,
                                          Addr trigger) const
{
    return displacedTargetAddress(trigger, target.address, lBlkSize);
}

unsigned
PriorityDirectedPrefetcher::targetEncodingWidth(Addr source, Addr target) const
{
    return signedTargetWidth(targetLineDisplacement(source, target, lBlkSize));
}

unsigned
PriorityDirectedPrefetcher::targetCapacity(unsigned code_bits) const
{
    return encodedTargetCapacity(targetEncodingPayloadBits, code_bits,
                                 targetMaskBits, targetEncodingConfidenceBits);
}

void
PriorityDirectedPrefetcher::recordTargetAddressOverflow(
    bool vaPayload, Addr trigger, Addr target, Addr physicalLine, int selected)
{
    // Fixed34 rejects before metadata reads/sampling; variable payload rejection
    // retains its sampled flag. Both reasons are VA-domain failures.
    stats.targetAddressOverflows++;
    const Addr source = blockAddress(trigger);
    const Addr line = blockAddress(target);
    const Addr delta_lines = targetLineDisplacement(source, line, lBlkSize);
    const unsigned width = targetEncodingWidth(source, line);
    const unsigned required = vaPayload ?
        width + targetMaskBits + targetEncodingConfidenceBits :
        width;
    if (vaPayload) {
        stats.targetAddressOverflowsVaPayload++;
        stats.targetAddressOverflowsVaSelected += selected == 1;
        stats.targetAddressOverflowVaWidths[width]++;
        // These labels describe address bit63, not privilege or a syscall.
        const unsigned direction = ((source >> 63) << 1) | (line >> 63);
        stats.targetAddressOverflowVaDirections[direction]++;
    } else {
        stats.targetAddressOverflowsVaWidth++;
        stats.targetAddressOverflowRawVaWidths[width]++;
    }
    if (!debugDb || branchEventsOnly)
        return;
    char *sql = sqlite3_mprintf(
        "INSERT INTO pdip_target_overflow_events VALUES(NULL,"
        "%llu,%llu,%llu,'%q','%q','%q',%lld,%lld,%lld,%lld,"
        "%u,%u,%u,%u,%u,%d,%d);",
        (unsigned long long)curTick(),
        (unsigned long long)tableEntryStatsEpoch,
        (unsigned long long)fecEpochIndex, name().c_str(),
        vaPayload ? "va_delta_payload" : "va_delta34_width", "VA",
        (long long)source, (long long)line, (long long)physicalLine,
        (long long)delta_lines, width, required,
        vaPayload ? targetEncodingPayloadBits : targetAddressBits,
        vaPayload ? targetMaskBits : 0,
        vaPayload ? targetEncodingConfidenceBits : 0,
        selected, int(metadataReplay));
    const int rc = sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
    sqlite3_free(sql);
    fatal_if(rc != SQLITE_OK, "PDIP target overflow insert failed: %s",
             sqlite3_errmsg(debugDb));
    stats.targetAddressOverflowDbRows++;
}

void
PriorityDirectedPrefetcher::recordOverflowExtraTarget(Addr trigger, Addr target)
{
    PdipMetadataKey key = metadataOperationKey;
    key.source = blockAddress(trigger);
    const auto result = overflowExtraTable.insert(
        key, targetLineDisplacement(trigger, target, lBlkSize));
    using Result = PdipOverflowExtraTable::InsertResult;
    if (result == Result::Inserted)
        stats.overflowExtraAccepted++;
    else if (result == Result::Updated)
        stats.overflowExtraUpdated++;
    else if (result == Result::Evicted)
        stats.overflowExtraEvicted++;
}

uint8_t
PriorityDirectedPrefetcher::maxTargetConfidence() const
{
    return (uint8_t(1) << targetEncodingConfidenceBits) - 1;
}

void
PriorityDirectedPrefetcher::updateTargetConfidence(
    const FecCorrelation &correlation, int delta,
    const EntryMeasurementPtr &measurement)
{
    if (!sourceRelativeTargetEncoding || !targetEncodingUsefulnessFeedback)
        return;
    if (sourceVirtualization) {
        if (!metadataEnabled || metadataReconfiguring || !measurement) {
            virtualStats.pausedOperations++;
            return;
        }
        metadataOperationKey = measurement->metadataKey;
        if (!findMetadata(metadataOperationKey) && !metadataReplay) {
            auto key = metadataOperationKey;
            restoreMetadata(key, [this, key, correlation, delta, measurement] {
                metadataOperationKey = key;
                updateTargetConfidence(correlation, delta, measurement);
            });
            return;
        }
    }
    Entry *entry = find(correlation.trigger);
    if (sourceVirtualization && (!entry || !measurement ||
            entry->generation != measurement->generation)) {
        virtualStats.staleFeedback++;
        return;
    }
    if (!entry)
        return;
    const auto target = std::find_if(entry->targets.begin(), entry->targets.end(),
        [this, entry, &correlation](const Target &candidate) {
            return targetAddress(*entry, candidate, correlation.trigger) ==
                correlation.target;
        });
    if (target == entry->targets.end())
        return;
    const auto old_confidence = target->confidence;
    if (delta > 0) {
        target->confidence = std::min<unsigned>(maxTargetConfidence(),
                                                 target->confidence + delta);
        if (sourceVirtualization && target->confidence != old_confidence)
            entry->dirty = true;
        stats.targetEncodingConfidenceIncrements++;
        recordGlobalTargetState(*entry);
    } else if (delta < 0) {
        const unsigned decrement = static_cast<unsigned>(-delta);
        target->confidence = target->confidence > decrement ?
            target->confidence - decrement : 0;
        if (sourceVirtualization &&
            (target->confidence != old_confidence || target->confidence == 0))
            entry->dirty = true;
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
    // In-memory codes are sign-extended; only serialization uses common width.
    // Growing or shrinking that width therefore preserves negative values.
    entry.targetEncodingBits = code_bits;
}

void
PriorityDirectedPrefetcher::recomputeTargetEncodingWidth(Entry &entry)
{
    if (!sourceRelativeTargetEncoding)
        return;
    const unsigned code_bits = encodedTargetWidth(entry.targets);
    setTargetEncodingWidth(entry, code_bits);
}

void
PriorityDirectedPrefetcher::enforceTargetEncodingCapacity(Entry &entry)
{
    if (!sourceRelativeTargetEncoding)
        return;
    stats.targetEncodingVictimEvictions += pruneEncodedTargets(entry.targets,
        targetEncodingPayloadBits, targetMaskBits, targetEncodingConfidenceBits);
    recomputeTargetEncodingWidth(entry);
    panic_if(entry.targets.size() > targetCapacity(entry.targetEncodingBits),
             "PDIP encoded targets exceed the configured payload");
}

void
PriorityDirectedPrefetcher::clearTargets(Entry &entry)
{
    entry.targets.clear();
    entry.targetEncodingBits = 0;
}

bool
PriorityDirectedPrefetcher::train(Addr trigger, Addr target, bool *sampled,
                                  Addr targetPhysicalLine, bool selectedAlready)
{
    if (sourceVirtualization && (!metadataEnabled || metadataReconfiguring ||
                                !activeBackingSize)) {
        virtualStats.pausedOperations++;
        if (sampled) *sampled = false;
        return false;
    }
    if (sampled)
        *sampled = false;
    if (!sourceRelativeTargetEncoding &&
        targetEncodingWidth(trigger, target) > targetAddressBits) {
        recordTargetAddressOverflow(false, trigger, target, targetPhysicalLine, -1);
        return false;
    }
    if (sourceVirtualization && !tableSets && !metadataReplay) {
        // Read the row before sampling so the existing saturated-target
        // refresh rule observes the same confidence as a resident table.
        auto key = metadataOperationKey;
        key.source = blockAddress(trigger);
        restoreMetadata(key, [this, key, trigger, target, targetPhysicalLine,
                              selectedAlready] {
            metadataOperationKey = key;
            train(trigger, target, nullptr, targetPhysicalLine, selectedAlready);
        }, {}, true);
        return false;
    }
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
    const bool selected = selectedAlready || sample(effective_training_probability);
    if (sampled)
        *sampled = selected;
    if (blockAddress(trigger) == target)
        return false;
    if (sourceRelativeTargetEncoding &&
        targetCapacity(targetEncodingWidth(trigger, target)) == 0) {
        recordTargetAddressOverflow(true, trigger, target,
                                    targetPhysicalLine, int(selected));
        if (selected && overflowExtraTable.getCapacity())
            recordOverflowExtraTarget(trigger, target);
        return false;
    }
    recordCorrelationObservation(trigger, target);
    debugActiveLifecycleEvent("train_candidate", trigger, target,
                             targetPhysicalLine, selected, false);
    if (!selected)
        return false;
    Entry *entry = find(trigger);
    if (sourceVirtualization && !entry) {
        auto key = metadataOperationKey;
        key.source = blockAddress(trigger);
        if (!metadataReplay) {
            restoreMetadata(key, [this, key, trigger, target, targetPhysicalLine] {
                metadataOperationKey = key;
                train(trigger, target, nullptr, targetPhysicalLine, true);
            }, {}, true);
            return false;
        }
        entry = allocateMetadata(key);
    }
    if (sourceVirtualization) {
        if (!entry)
            return false;
        entry->dirty = true;
    }
    if (auto it = replacementShadow.find(trigger);
        it != replacementShadow.end() && !it->second.reinserted) {
        it->second.reinserted = true;
        const uint64_t gap = fecEpochIndex - it->second.epoch;
        stats.replacementVictimsReinserted++;
        stats.admissionVictimReinsertGap[lifetimeGapBucket(gap)]++;
        debugActiveLifecycleEvent("reinsert", trigger, target,
                                 targetPhysicalLine, false, true, false,
                                 false, false, false, false, false, true);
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
                debugActiveLifecycleEvent("replacement", victim->trigger,
                                         target, targetPhysicalLine, false,
                                         false, false, false, false, false,
                                         true);
            }
            if (auto pending = admissionPendingFirstLookup.find(
                    victim->trigger);
                pending != admissionPendingFirstLookup.end()) {
                const uint64_t gap = fecEpochIndex - pending->second;
                stats.admissionEvictedBeforeFirstLookup++;
                stats.admissionInsertionToEvictionGap[
                    lifetimeGapBucket(gap)]++;
                admissionPendingFirstLookup.erase(pending);
                debugActiveLifecycleEvent("evicted_before_lookup",
                                         victim->trigger, target,
                                         targetPhysicalLine, false, false,
                                         false, false, false, true);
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
        entry->measurement = createEntryMeasurement();
        clearTargets(*entry);
        stats.tableInsertions++;
        insertionShadow[trigger] = fecEpochIndex;
        admissionPendingFirstLookup[trigger] = fecEpochIndex;
        debugActiveLifecycleEvent("row_allocate", trigger, target,
                                 targetPhysicalLine, selected, true, true);
    }
    entry->nru = false;

    // Check every exact reference before range merging. Otherwise a target
    // matching a later edge could be absorbed into an earlier edge's mask.
    for (auto &known : entry->targets) {
        if (target == targetAddress(*entry, known, trigger)) {
            known.confidence = std::min<unsigned>(maxTargetConfidence(),
                                                   known.confidence + 1);
            entry->eventCount++;
            stats.trainingEvents++;
            recordGlobalTargetState(*entry);
            debugActiveLifecycleEvent("target_update", trigger, target,
                                     targetPhysicalLine, true, true, false,
                                     false, true);
            debugActiveLifecycleEvent("train_accept", trigger, target,
                                     targetPhysicalLine, true, true);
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
            debugActiveLifecycleEvent("target_update", trigger, target,
                                     targetPhysicalLine, true, true, false,
                                     false, true);
            debugActiveLifecycleEvent("train_accept", trigger, target,
                                     targetPhysicalLine, true, true);
            return true;
        }

        // Keep the target address as the lowest line in the compact range.
        // This also lets a later-observed earlier line merge into a target
        // already stored in the table.
        if (target < known_address &&
            known_address - target <= targetMaskBits * blkSize) {
            const unsigned shift = (known_address - target) / blkSize;
            const Addr mask_limit = (Addr(1) << targetMaskBits) - 1;
            known.mask = (known.mask << shift) & mask_limit;
            known.mask |= Addr(1) << (shift - 1);
            if (sourceRelativeTargetEncoding) {
                const unsigned code_bits = std::max<unsigned>(
                    entry->targetEncodingBits,
                    targetEncodingWidth(trigger, target));
                setTargetEncodingWidth(*entry, code_bits);
            }
            known.address = targetLineDisplacement(trigger, target, lBlkSize);
            known.confidence = std::min<unsigned>(maxTargetConfidence(),
                                                   known.confidence + 1);
            entry->eventCount++;
            stats.trainingEvents++;
            enforceTargetEncodingCapacity(*entry);
            recordGlobalTargetState(*entry);
            debugActiveLifecycleEvent("target_update", trigger, target,
                                     targetPhysicalLine, true, true, false,
                                     false, true);
            debugActiveLifecycleEvent("train_accept", trigger, target,
                                     targetPhysicalLine, true, true);
            return true;
        }
    }
    if (sourceRelativeTargetEncoding) {
        const unsigned code_bits = std::max<unsigned>(
            entry->targetEncodingBits,
            targetEncodingWidth(trigger, target));
        setTargetEncodingWidth(*entry, code_bits);
        const unsigned capacity = targetCapacity(code_bits);
        panic_if(capacity == 0, "PDIP cannot encode the selected target");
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
        entry->targets.erase(entry->targets.begin());
    }
    Target new_target;
    new_target.address = targetLineDisplacement(trigger, target, lBlkSize);
    // A target added to an established trigger must be observed once more
    // before it is eligible for issue. The first target of a new trigger is
    // immediately usable so the predictor can bootstrap.
    const bool established_trigger = entry->eventCount != 0 ||
        entry->targets.size() != 0;
    new_target.confidence = !sourceRelativeTargetEncoding ? 0 : established_trigger ? 0 : 1;
    entry->targets.push_back(new_target);
    enforceTargetEncodingCapacity(*entry);
    entry->eventCount++;
    stats.trainingEvents++;
    recordGlobalTargetState(*entry);
    debugActiveLifecycleEvent("target_insert", trigger, target,
                             targetPhysicalLine, true, true, false, true);
    debugActiveLifecycleEvent("train_accept", trigger, target,
                             targetPhysicalLine, true, true);
    return true;
}

bool
PriorityDirectedPrefetcher::enqueue(
    Addr address, Addr trigger, Addr origin_target, ThreadID tid,
    o3::FTSeqNum ftn, uint8_t target_offset, uint64_t window_token,
    const EntryMeasurementPtr &entry_measurement, const FTQState *source_state)
{
    if (std::any_of(translationq.begin(), translationq.end(),
            [address, tid](const auto &request) {
                return request.addr == address && request.tid == tid;
            })) {
        metricsV2Candidate(RequestMetricsV2::Candidate::Merged);
        return false;
    }
    if (translationq.size() >= tqSize) {
        metricsV2Candidate(RequestMetricsV2::Candidate::Filtered);
        stats.targetTranslationQueueFull++;
        return false;
    }
    const auto *state = source_state ? source_state : findFTQByNum(ftn, tid);
    const bool btb_miss_trigger = state &&
        state->cause == TriggerCause::BtbTargetMiss;
    translationq.emplace_back(*this, address, trigger, origin_target,
                              tid, ftn, target_offset, btb_miss_trigger,
                              window_token, entry_measurement, state);
    metricsV2Candidate(RequestMetricsV2::Candidate::Translation);
    metricsV2Begin(translationq.back().req, true);
    stats.targetTranslationRequests++;
    translationq.back().startTranslation();
    return true;
}

void
PriorityDirectedPrefetcher::closePdipWindow(uint64_t window_token)
{
    if (pdipWindowTracker && pdipWindowTracker->close(window_token))
        stats.pdipWindowsClosed++;
}

void
PriorityDirectedPrefetcher::closePdipLineWindows(Addr line)
{
    auto windows = pdipWindowTokensByLine.find(line);
    if (windows == pdipWindowTokensByLine.end())
        return;
    for (const auto token : windows->second)
        closePdipWindow(token);
    pdipWindowTokensByLine.erase(windows);
}

void
PriorityDirectedPrefetcher::issueTargets(Addr trigger, ThreadID tid,
                                         o3::FTSeqNum ftn)
{
    if (trigger == MaxAddr)
        return;
    if (monitorOnly)
        return;
    const auto *state = findFTQByNum(ftn, tid);
    if (!state)
        return;
    if (eventTriggerTraining && debugDb)
        debugKeySemantics("lookup", *state, trigger);
    if (repeatTriggerFilterEnabled) {
        const Addr line = state->branchExitLookup ? state->end : state->start;
        stats.repeatTriggerChecks++;
        if (repeatTriggerFilter.matches(tid, line)) {
            stats.repeatTriggerSuppressed++;
            return;
        }
        stats.repeatTriggerPassed++;
    }
    if (sourceVirtualization) {
        if (metadataReconfiguring || !metadataEnabled) {
            virtualStats.pausedOperations++;
            return;
        }
        metadataOperationKey = state->metadataKey;
        metadataOperationKey.source = blockAddress(trigger);
    }
    issueOverflowExtraTargets(sourceVirtualization ? metadataOperationKey :
                              metadataKey(trigger, tid),
                              trigger, tid, ftn, state);
    if (sourceVirtualization) {
        if (!findMetadata(metadataOperationKey)) {
            if (metadataReplay)
                return;
            virtualStats.fallbacks++;
            const auto key = metadataOperationKey;
            const auto squashed = state->metadataSquashed;
            metadataLookupSquashes[{tid, ftn}] = squashed;
            // Retain only issue/trace identity, not the FTQ's miss history.
            // Normal FTQ retirement cannot invalidate an L2 lookup response.
            const auto context = std::make_shared<FTQState>();
            context->metadataKey = key;
            context->metadataDirect = true;
            context->ftn = ftn;
            context->tid = tid;
            context->start = state->start;
            context->end = state->end;
            context->startPc = state->startPc;
            context->endPc = state->endPc;
            context->branchExitLookup = state->branchExitLookup;
            context->cause = state->cause;
            context->resteerPath = state->resteerPath;
            context->trigger = state->trigger;
            context->insertTick = state->insertTick;
            context->eventTrigger = state->eventTrigger;
            restoreMetadata(key, {},
                [this, key, trigger, tid, ftn, squashed, context](const Entry &response) {
                if (squashPrefetches && squashed && *squashed) {
                    virtualStats.directSquashed++;
                    return;
                }
                if (!(metadataKey(trigger, tid) == key)) {
                    virtualStats.directContextChanged++;
                    return;
                }
                virtualStats.directIssued++;
                if (!findFTQByNum(ftn, tid))
                    virtualStats.directWithoutFtq++;
                Entry decoded = response;
                stats.tableLookups++;
                issueEntryTargets(decoded, trigger, tid, ftn, context.get());
            });
            return;
        }
    }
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
        debugActiveLifecycleEvent("reuse", trigger, MaxAddr, MaxAddr,
                                 false, false, false, false, false, false,
                                 false, true);
    }
    Entry *entry = find(trigger);
    if (!entry) {
        stats.predictorMisses++;
        return;
    }
    issueEntryTargets(*entry, trigger, tid, ftn);
}

void
PriorityDirectedPrefetcher::issueOverflowExtraTargets(
    const PdipMetadataKey &key, Addr trigger, ThreadID tid,
    o3::FTSeqNum ftn, const FTQState *source_state)
{
    if (!overflowExtraTable.getCapacity())
        return;
    stats.overflowExtraLookups++;
    const auto targets = overflowExtraTable.lookup(key);
    if (targets.empty())
        return;
    stats.overflowExtraHits++;
    const uint64_t window_token = pdipWindowTracker ?
        pdipWindowTracker->open() : 0;
    bool window_pending = window_token != 0;
    size_t issued = 0;
    for (const auto &target : targets) {
        if (issued == targetsPerEntry)
            break;
        const Addr address = displacedTargetAddress(
            trigger, target.deltaLines, lBlkSize);
        stats.overflowExtraCandidates++;
        stats.candidates++;
        if (enqueue(address, trigger, address, tid, ftn, 0,
                    window_pending ? window_token : 0, nullptr, source_state))
            window_pending = false;
        ++issued;
    }
    if (window_pending)
        closePdipWindow(window_token);
}

void
PriorityDirectedPrefetcher::issueEntryTargets(Entry &row, Addr trigger,
    ThreadID tid, o3::FTSeqNum ftn, const FTQState *source_state)
{
    Entry *entry = &row;
    if (!entry->measurement ||
        entry->measurement->statsEpoch != tableEntryStatsEpoch)
        entry->measurement = createEntryMeasurement();
    if (sourceVirtualization) {
        entry->measurement->metadataKey = entry->metadataKey;
        entry->measurement->generation = entry->generation;
    }
    if (!entry->measurement->used) {
        entry->measurement->used = true;
        stats.tableEntryGenerationsUsed++;
    }
    const auto entry_measurement = entry->measurement;
    const auto first_lookup = activeFirstLookupTick.find(trigger);
    const bool first_lookup_seen = first_lookup != activeFirstLookupTick.end();
    if (!first_lookup_seen) {
        activeFirstLookupTick[trigger] = curTick();
        debugActiveLifecycleEvent("lookup", trigger, MaxAddr, MaxAddr,
                                 false, false, false, false, false,
                                 false, false, false, false, curTick());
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
    const uint64_t window_token = pdipWindowTracker ?
        pdipWindowTracker->open() : 0;
    if (window_token)
        stats.pdipWindowHits++;
    if (cache && cache->numFreeMSHRs() <= int(minFreeMSHRs)) {
        stats.droppedMSHR++;
        closePdipWindow(window_token);
        return;
    }
    std::vector<const Target *> selected_targets;
    selected_targets.reserve(entry->targets.size());
    for (const auto &target : entry->targets)
        selected_targets.push_back(&target);
    if (sourceRelativeTargetEncoding && !targetEncodingIssueAll) {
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
    bool window_pending = window_token != 0;
    for (const auto *target : selected_targets) {
        const Addr address = targetAddress(*entry, *target, trigger);

        stats.candidates++;
        if (enqueue(address, trigger, address, tid, ftn, 0,
                    window_pending ? window_token : 0, entry_measurement,
                    source_state))
            window_pending = false;
        for (unsigned bit = 0; bit < targetMaskBits; ++bit) {
            if (target->mask & (Addr(1) << bit)) {

                stats.candidates++;
                if (enqueue(address + (bit + 1) * blkSize,
                            trigger, address, tid, ftn,
                            static_cast<uint8_t>(bit + 1),
                            window_pending ? window_token : 0,
                            entry_measurement, source_state))
                    window_pending = false;
            }
        }
    }
    if (window_pending)
        closePdipWindow(window_token);
}

std::shared_ptr<PriorityDirectedPrefetcher::EventTrigger>
PriorityDirectedPrefetcher::makeEventTrigger(
    const o3::DynInstPtr &inst, TriggerCause cause, bool resteer)
{
    auto event = std::make_shared<EventTrigger>();
    event->metadataKey = metadataKey(inst->pcState().instAddr(), inst->threadNumber);
    event->pc = inst->pcState().instAddr();
    event->key = blockAddress(event->pc);
    event->tid = inst->threadNumber;
    event->branchSeq = inst->seqNum;
    event->sourceFtn = inst->pdipSourceFtqId;
    event->sourceLookupKey = inst->pdipSourceLookupKey;
    event->sourceLookupTick = inst->pdipSourceLookupTick;
    event->eventTick = curTick();
    event->cause = cause;
    event->resteerPath = resteer;
    const auto pa = fetchPcToPaddr[event->tid].find(event->key);
    if (pa != fetchPcToPaddr[event->tid].end())
        event->paddr = pa->second;
    auto &metadata = event->metadata;
    metadata.branchType = branch_prediction::getBranchType(inst->staticInst);
    metadata.predictedTaken = inst->readPredTaken() ? 1 : 0;
    metadata.actualTaken = (inst->isUncondCtrl() ||
                            inst->pcState().branching()) ? 1 : 0;
    metadata.primaryBtbValid = inst->readPredPrimaryBtbHitValid() ? 1 : 0;
    metadata.primaryBtbHit = metadata.primaryBtbValid ?
        (inst->readPredPrimaryBtbHit() ? 1 : 0) : -1;
    metadata.victimBtbValid = inst->readPredVictimBtbHitValid() ? 1 : 0;
    metadata.victimBtbHit = metadata.victimBtbValid ?
        (inst->readPredVictimBtbHit() ? 1 : 0) : -1;
    return event;
}

void
PriorityDirectedPrefetcher::debugKeySemantics(
    const char *action, const FTQState &state, Addr key, Addr target,
    bool eligible, bool sampled, bool trained)
{
    if (!debugDb || !lineMonitor)
        return;
    const auto &event = state.eventTrigger;
    const bool valid = event && !event->squashed &&
        state.trigger != MaxAddr && event->eventTick <= state.insertTick;
    const bool lookup = std::strcmp(action, "lookup") == 0;
    panic_if(!lookup && eligible && (!valid || key != event->key),
             "PDIP training key must be the selected live event line");
    char *sql = sqlite3_mprintf(
        "INSERT INTO key_semantics_events VALUES(NULL,"
        "%llu,%llu,'%q',%d,%d,%llu,%lld,%lld,%d,%lld,%lld,%lld,"
        "%lld,%lld,%d,%u,%llu,%llu,%lld,%lld,%lld,%d,%d,%d,%d);",
        (unsigned long long)fecEpochIndex, (unsigned long long)curTick(), action,
        cpu->cpuId(), int(state.tid), (unsigned long long)state.ftn,
        (long long)state.startPc, (long long)state.endPc,
        int(state.branchExitLookup),
        (long long)(lookup ? key : state.tableLookupKey),
        (long long)(lookup ? MaxAddr : key), (long long)target,
        (long long)(event ? event->pc : MaxAddr),
        (long long)(event ? event->key : MaxAddr), int(valid),
        unsigned(event ? event->cause : TriggerCause::NoControlFlow),
        (unsigned long long)(event ? event->branchSeq : 0),
        (unsigned long long)(event ? event->sourceFtn : 0),
        (long long)(event ? event->sourceLookupKey : MaxAddr),
        (long long)(event ? event->sourceLookupTick : MaxTick),
        (long long)(event ? event->eventTick : MaxTick),
        int(event && event->sourceLookupTick != MaxTick &&
            event->sourceLookupTick <= event->eventTick &&
            event->sourceLookupKey == event->key),
        int(eligible), int(sampled), int(trained));
    fatal_if(sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr) != SQLITE_OK,
             "PDIP key event insert failed: %s", sqlite3_errmsg(debugDb));
    sqlite3_free(sql);
}

void
PriorityDirectedPrefetcher::notifyFTQInsert(const o3::FetchTargetPtr &ft)
{
    if (!enabled)
        return;
    if (sourceVirtualization && metadataReconfiguring) {
        virtualStats.pausedOperations++;
        return;
    }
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
    const auto redirect_trigger = currentRedirectTriggers[tid];
    std::shared_ptr<EventTrigger> event_trigger;
    if (eventTriggerTraining) {
        const auto &redirect = redirectEvents[tid];
        if (resteerWindows[tid] && redirect && !redirect->squashed) {
            event_trigger = redirect;
            --resteerWindows[tid];
        } else {
            event_trigger = lastTakenEvents[tid];
        }
        if (event_trigger && !event_trigger->squashed) {
            trigger = event_trigger->key;
            trigger_paddr = event_trigger->paddr;
            resteer_path = event_trigger->resteerPath;
            cause = event_trigger->cause;
        }
    } else if (bufferedTriggerTraining) {
        if (redirect_trigger && !redirect_trigger->squashed &&
            redirect_trigger->tableKey != MaxAddr &&
            redirect_trigger->commitTick != MaxTick) {
            trigger = redirect_trigger->trigger;
            trigger_paddr = redirect_trigger->triggerPaddr;
            resteer_path = true;
            cause = redirect_trigger->cause;
        } else {
            // Use a committed last-taken branch when no committed buffered
            // resteer is available.
            trigger = lastTakenBranches[tid];
            trigger_paddr = lastTakenBranchPaddrs[tid];
            cause = trigger == MaxAddr ? TriggerCause::NoControlFlow :
                                         TriggerCause::LastTaken;
        }
    } else if (resteerWindows[tid] != 0) {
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
    const bool branch_lookup = ft->isExitBranch(ft->endAddress());
    const Addr lookup = useTriggerPosition ? ft->endAddress() :
        blockAddress(branch_lookup ? ft->endAddress() : ft->startAddress());
    FTQState state;
    if (sourceVirtualization)
        state.metadataSquashed = std::make_shared<bool>(false);
    if (phrStabilityMonitor)
        state.phrSnapshot = phrStabilityMonitor->query(tid, curTick());
    state.ftn = ft->ftNum();
    state.start = start;
    state.end = end;
    state.startPc = ft->startAddress();
    state.endPc = ft->endAddress();
    state.branchExitLookup = branch_lookup;
    state.trigger = trigger;
    state.triggerPaddr = trigger_paddr;
    state.tid = tid;
    state.resteerPath = resteer_path;
    state.cause = cause;
    state.triggerMetadata = bufferedTriggerTraining ?
        (resteer_path ? redirect_trigger->triggerMetadata : lastTakenMetadata[tid]) :
        (resteer_path ? resteerMetadata[tid] : lastTakenMetadata[tid]);
    if (bufferedTriggerTraining && resteer_path)
        state.redirectTrigger = redirect_trigger;
    state.cfiType = branch_lookup && ft->bpuHistory ?
        static_cast<uint8_t>(ft->bpuHistory->type) :
        static_cast<uint8_t>(branch_prediction::BranchType::NoBranch);
    state.predictedSuccessor = branch_lookup ?
        blockAddress(ft->readPredTarg().instAddr()) : MaxAddr;
    state.previousCfi1 = previousCfi1[tid];
    state.previousCfi2 = previousCfi2[tid];
    state.pathHash = contextPathHash[tid];
    if (branch_lookup) {
        uint64_t value = contextPathHash[tid] ^
            static_cast<uint64_t>(lookup) ^
            static_cast<uint64_t>(state.predictedSuccessor) ^
            static_cast<uint64_t>(state.cfiType);
        value += 0x9e3779b97f4a7c15ULL;
        value = (value ^ (value >> 30)) * 0xbf58476d1ce4e5b9ULL;
        value = (value ^ (value >> 27)) * 0x94d049bb133111ebULL;
        contextPathHash[tid] = value ^ (value >> 31);
        previousCfi2[tid] = previousCfi1[tid];
        previousCfi1[tid] = lookup;
    }
    const Addr table_lookup_key = lookupKey(state, lookup);
    state.tableLookupKey = table_lookup_key;
    state.metadataKey = metadataKey(table_lookup_key, tid);
    if (sourceVirtualization)
        metadataOperationKey = metadataKey(table_lookup_key, tid);
    state.eventTrigger = event_trigger;
    if (event_trigger)
        state.triggerMetadata = event_trigger->metadata;
    state.insertTick = curTick();
    auto &applied_redirect = coarseRedirects[tid];
    if (!applied_redirect.consumed && applied_redirect.tick != MaxTick &&
        state.insertTick >= applied_redirect.tick) {
        if (start == blockAddress(applied_redirect.target))
            state.redirect = applied_redirect;
        // Evidence belongs only to the first FTQ produced after this redirect.
        applied_redirect.consumed = true;
    }
    if (monitorOnly && debugDb) {
        const auto history = passiveTargetHistory.find(trigger);
        if (history != passiveTargetHistory.end()) {
            uint64_t best_count = 0;
            uint64_t second_count = 0;
            for (const auto &[target, count] : history->second) {
                if (count > best_count ||
                    (count == best_count && target < state.predictedTarget)) {
                    state.secondTarget = state.predictedTarget;
                    second_count = best_count;
                    state.predictedTarget = target;
                    best_count = count;
                } else if (count > second_count ||
                           (count == second_count &&
                            target < state.secondTarget)) {
                    state.secondTarget = target;
                    second_count = count;
                }
            }
        }
    }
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
    if (useTriggerPosition && !branch_lookup) {
        stats.positionUnavailableLookups++;
        return;
    }
    if (bufferedTriggerTraining &&
        trigger == MaxAddr) {
        // A missing redirect prevents candidate admission, never an FTQ
        // query. This includes FTQs following ignored return redirects.
        stats.bufferedTriggerNoSourceLookups++;
    }
    if (branch_lookup)
        stats.branchBlockLookups++;
    else
        stats.nipLookups++;
    ft->pdipLookupKey = table_lookup_key;
    ft->pdipLookupTick = curTick();
    issueTargets(table_lookup_key, tid, ft->ftNum());
}

bool
PriorityDirectedPrefetcher::selectBufferedTrigger(
    ThreadID tid, const MissState &miss,
    std::shared_ptr<BufferedPdipTrigger> &selected, bool &timely)
{
    if (!bufferedTriggerTraining || tid == InvalidThreadID)
        return false;

    if (miss.missTick == MaxTick || miss.refillTick == MaxTick ||
        miss.refillTick < miss.missTick)
        return false;

    // Use this miss's measured miss-to-refill time plus a fixed PQ margin.
    const auto selection = selectRefillTrigger(
        bufferedTriggerHistory.entries, miss.missTick, miss.refillTick,
        bufferedTriggerQueueMargin,
        [tid](const auto &entry) {
            return entry->tid == tid && !entry->squashed &&
                entry->tableKey != MaxAddr &&
                entry->resteerPath &&
                entry->commitTick != MaxTick;
        }, [](const auto &entry) { return entry->commitTick; });
    if (selection.trigger) {
        selected = *selection.trigger;
        timely = selection.timely;
        stats.bufferedTriggerSelected++;
        if (selection.timely)
            stats.bufferedTriggerTimelySelected++;
        else
            stats.bufferedTriggerFallback++;
        stats.bufferedTriggerLeadCycles.sample(
            (miss.missTick - selected->commitTick) / clockPeriod());
        return true;
    }
    stats.bufferedTriggerNoEligibleHistory++;
    return false;
}

void
PriorityDirectedPrefetcher::resolveBufferedTrigger(MissState &miss)
{
    if (!bufferedTriggerTraining || miss.bufferedTriggerSelectionDone)
        return;
    if (miss.tid == InvalidThreadID || miss.missTick == MaxTick ||
        miss.refillTick == MaxTick ||
        miss.refillTick < miss.missTick)
        return;
    miss.bufferedTriggerSelectionDone = true;

    std::shared_ptr<BufferedPdipTrigger> selected;
    if (selectBufferedTrigger(miss.tid, miss, selected,
                              miss.bufferedTriggerTimely)) {
        miss.bufferedTrigger = std::move(selected);
        miss.bufferedTriggerValid = true;
    }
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
PriorityDirectedPrefetcher::finalizeFEC(FTQState &state, Addr retired_pc,
                                      const RequestPtr &retired_request)
{
    const Addr retired_block = blockAddress(retired_pc);
    for (auto &miss : state.misses) {
        // A demand miss becomes an FEC only after an instruction from that
        // exact cache line retires on the correct path.
        if (miss.finalized || (retired_request ?
                miss.request != retired_request : miss.pc != retired_block))
            continue;
        if (lineMonitor && miss.request) {
            auto evidence = miss.request->getExtension<FecLineEvidence>();
            if (!evidence || !evidence->confirmed)
                continue;
        }

        miss.finalized = true;
        if (!state.requestOwned)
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
        if (fecLineGapStatsFinalizedFecs > stats.finalizedFECs.value())
            fecLineGapHistory.clear();
        stats.finalizedFECs++;
        if (phrStabilityMonitor)
            phrStabilityMonitor->fec(state.phrSnapshot, state.tid, state.ftn,
                blockAddress(miss.address), miss.pc, miss.missTick,
                miss.refillTick, curTick(), miss.decodeStallCycles,
                miss.decodeStallCycles > highCostCycles, miss.backendStalled);
        stats.fecDecodeStallCycles += miss.decodeStallCycles;
        miss.coarse.lineRequest = miss.request;
        const auto cause = static_cast<size_t>(state.cause);
        const Addr physical_line = blockAddress(miss.address);
        const auto line_history = fecLineHistory.find(physical_line);
        const auto line_history_class = line_history == fecLineHistory.end() ||
            line_history->second.fecEvents == 0 ?
            LineHistoryClass::First : LineHistoryClass::Recurrent;
        const ControlContext &event_control = miss.hasStallControl ?
            miss.stallControl : miss.demandControl;
        const uint64_t finalize_commit_inst = state.tid < o3::MaxThreads ?
            committedInsts[state.tid] : 0;
        const bool has_call = event_control.valid &&
            event_control.currentCallPc != MaxAddr &&
            event_control.lastCallCommitTick != MaxTick;
        const uint64_t stall_commit_inst = miss.hasStallControl ?
            miss.stallCommitInst : 0;
        const uint64_t call_commit_inst = has_call ?
            event_control.lastCallCommitInst : 0;
        const auto ticks_to_cycles = [this](Tick end, Tick start) -> int64_t {
            if (end == MaxTick || start == MaxTick || end < start)
                return -1;
            return static_cast<int64_t>((end - start) / clockPeriod());
        };
        const int64_t call_to_stall_instructions = has_call &&
            miss.hasStallControl && stall_commit_inst >= call_commit_inst ?
            static_cast<int64_t>(stall_commit_inst - call_commit_inst) : -1;
        const int64_t call_to_stall_exclusive_instructions = has_call &&
            miss.hasStallControl && stall_commit_inst >= call_commit_inst &&
            event_control.completedChildInvocationInstructions <=
                static_cast<uint64_t>(stall_commit_inst - call_commit_inst) ?
            call_to_stall_instructions - static_cast<int64_t>(
                event_control.completedChildInvocationInstructions) : -1;
        const int64_t call_to_finalize_instructions = has_call &&
            finalize_commit_inst >= call_commit_inst ?
            static_cast<int64_t>(finalize_commit_inst - call_commit_inst) : -1;
        const int64_t call_to_stall_cycles = has_call &&
            miss.hasStallControl ?
            ticks_to_cycles(miss.firstDecodeStallTick,
                            event_control.lastCallCommitTick) : -1;
        const int64_t call_to_finalize_cycles = has_call ?
            ticks_to_cycles(curTick(), event_control.lastCallCommitTick) : -1;
        auto &coarse = miss.coarse;
        const bool temporal = miss.missTick != MaxTick &&
            miss.firstDecodeStallTick >= miss.missTick &&
            miss.firstDecodeStallTick != MaxTick &&
            miss.refillTick != MaxTick &&
            miss.refillTick >= miss.firstDecodeStallTick;
        coarse.service = miss.refillTick == MaxTick ? "refill_unobserved" :
            (std::strcmp(coarse.itlb, "page_walk") == 0 ?
                "page_walk_then_l1i_refill" : "l1i_refill");
        const bool redirect = coarse.redirectTick != MaxTick &&
            coarse.redirectTick <= coarse.translationStart &&
            coarse.translationStart <= miss.missTick &&
            blockAddress(coarse.redirectTarget) == miss.pc &&
            std::strcmp(coarse.controlMode, "none") != 0;
        const bool removed = coarse.lineFillTick != MaxTick &&
            coarse.lineRemovalTick != MaxTick &&
            coarse.lineFillTick <= coarse.lineRemovalTick &&
            coarse.lineRemovalTick <= miss.missTick;
        const bool late = !monitorOnly &&
            std::strcmp(coarse.prefetch, "prefetch_late") == 0;
        const bool unused_prefetch_removed = !monitorOnly && removed &&
            std::strcmp(coarse.prefetch, "prefetched_line_evicted") == 0 &&
            coarse.prefetchUseTick == MaxTick;
        const bool itlb_blocked = coarse.itlbEvictionTick != MaxTick &&
            coarse.itlbEvictionTick <= coarse.translationStart &&
            coarse.itlbDecodeStallCycles > 0 &&
            coarse.firstItlbDecodeStallTick >= coarse.translationStart &&
            coarse.firstItlbDecodeStallTick <= coarse.translationEnd;
        coarse.cause = fecCoarseCause(temporal, redirect, removed, late,
                                     unused_prefetch_removed, itlb_blocked);
        const unsigned candidates = unsigned(redirect) +
            unsigned(removed && !unused_prefetch_removed) +
            unsigned(late || unused_prefetch_removed) + unsigned(itlb_blocked);
        coarse.confidence = !temporal || candidates == 0 ?
            "insufficient_evidence" : candidates > 1 ? "overlap" :
            "temporal_chain";
        auto record_fec_event = [&](Addr trigger, bool valid_trigger,
                                    bool training_eligible,
                                    bool sampled = false, bool trained = false) {
            if (eventTriggerTraining) {
                debugKeySemantics("fec", state,
                    training_eligible ? trigger : MaxAddr,
                    blockAddress(miss.pc),
                    training_eligible, sampled, trained);
            }
            debugPassiveFecEvent(blockAddress(miss.address), trigger, miss.pc,
                cause, false, miss.decodeStallCycles, miss.backendStalled,
                miss.decodeStallCycles > highCostCycles, valid_trigger,
                training_eligible, sampled, trained, state.insertTick,
                miss.missTick, miss.refillTick, state.predictedTarget,
                state.secondTarget, state.cfiType, state.predictedSuccessor,
                state.previousCfi1, state.previousCfi2, state.pathHash,
                state.triggerMetadata,
                static_cast<uint8_t>(line_history_class), event_control,
                miss.hasStallControl ? miss.firstDecodeStallTick : MaxTick,
                stall_commit_inst, finalize_commit_inst,
                call_to_stall_instructions,
                call_to_stall_exclusive_instructions, call_to_stall_cycles,
                call_to_finalize_instructions, call_to_finalize_cycles,
                miss.coarse);
        };
        if (monitorOnly) {
            record_fec_event(state.trigger, state.trigger != MaxAddr, false);
            if (debugDb && state.trigger != MaxAddr)
                passiveTargetHistory[state.trigger][miss.pc]++;
        }
        if (monitorOnly && state.trigger != MaxAddr)
            recordCorrelationObservation(state.trigger, miss.address);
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
        const auto branch_type = static_cast<size_t>(
            state.triggerMetadata.branchType);
        stats.fecEventsByTriggerBranchType[branch_type]++;
        stats.decodeStallCyclesByTriggerBranchType[branch_type] +=
            miss.decodeStallCycles;
        stats.decodeStallCyclesByCauseAndBranchType[
            cause * enums::Num_BranchType + branch_type] +=
            miss.decodeStallCycles;
        const auto service_cycles = miss.refillTick != MaxTick &&
            miss.refillTick >= miss.missTick ?
            (miss.refillTick - miss.missTick) / clockPeriod() : 0;
        const auto refill_bucket = miss.refillTick == MaxTick ||
            miss.refillTick < miss.missTick ? RefillLatencyBucket::NoEvidence :
            service_cycles <= 10 ? RefillLatencyBucket::Cycles0To10 :
            service_cycles <= 20 ? RefillLatencyBucket::Cycles11To20 :
            service_cycles <= 50 ? RefillLatencyBucket::Cycles21To50 :
            service_cycles <= 100 ? RefillLatencyBucket::Cycles51To100 :
            RefillLatencyBucket::Cycles101Plus;
        stats.decodeStallCyclesByRefillLatency[
            static_cast<size_t>(refill_bucket)] += miss.decodeStallCycles;
        stats.fecEventsByLineHistory[static_cast<size_t>(line_history_class)]++;
        stats.decodeStallCyclesByLineHistory[
            static_cast<size_t>(line_history_class)] += miss.decodeStallCycles;
        const auto region = static_cast<size_t>(event_control.region);
        if (region < static_cast<size_t>(ControlRegion::NumRegions)) {
            stats.fecEventsByControlRegion[region]++;
            stats.decodeStallCyclesByControlRegion[region] +=
                miss.decodeStallCycles;
        }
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
        const BufferedPdipTrigger *buffered_trigger =
            miss.bufferedTriggerValid && miss.bufferedTrigger &&
            !miss.bufferedTrigger->squashed ? miss.bufferedTrigger.get() : nullptr;
        bool timely_trigger = buffered_trigger && miss.bufferedTriggerTimely;
    if (bufferedTriggerTraining && !buffered_trigger) {
            // The FTQ state already carries either a committed buffered
            // resteer or the committed last-taken fallback. Do not resurrect
            // a speculative redirect here.
            if (state.trigger == MaxAddr)
                stats.bufferedTriggerNoSourceTraining++;
        }
        Addr training_trigger = buffered_trigger ? buffered_trigger->tableKey :
            (bufferedTriggerTraining ? state.trigger :
             eventTriggerTraining ? eventTrainingKey(state) :
             pdipKeyMode == "unified-trigger" ? state.tableLookupKey :
                                                  state.trigger);
        if (training_trigger == MaxAddr) {
            if (!monitorOnly)
                record_fec_event(training_trigger, false, false);
            continue;
        }
        if (monitorOnly) {
            if (!sourceRelativeTargetEncoding &&
                targetEncodingWidth(training_trigger, blockAddress(miss.pc)) >
                    targetAddressBits)
                recordTargetAddressOverflow(false, training_trigger,
                    blockAddress(miss.pc), blockAddress(miss.address), -1);
            continue;
        }
        stats.criticalBlocks++;
        if (!timely_trigger) {
            if (buffered_trigger ? buffered_trigger->resteerPath :
                                   state.resteerPath)
                stats.resteerTriggers++;
            else
                stats.lastTakenTriggers++;
        }
        const Addr table_training_key = trainingKey(
            state, training_trigger, buffered_trigger);
        if (sourceVirtualization) {
            metadataOperationKey = buffered_trigger ? buffered_trigger->metadataKey :
                (state.eventTrigger ? state.eventTrigger->metadataKey :
                 state.metadataKey);
            metadataOperationKey.source = blockAddress(table_training_key);
        }
        recordActivePhysicalObservation(table_training_key,
                                        blockAddress(miss.address));
        // VA targets use the request-PC domain, with fixed or variable-width signed displacement.
        // Raw VA lines retain every address bit and the fixed target count.
        // Both VA layouts translate only when issued to the physical L1I.
        bool sampled = false;
        const Addr training_target = blockAddress(miss.pc);
        const bool trained = train(table_training_key, training_target, &sampled,
                                   blockAddress(miss.address));
        record_fec_event(table_training_key, true, true, sampled, trained);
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
    if (auto pending = metadataLookupSquashes.find({ft->getTid(), ft->ftNum()});
        pending != metadataLookupSquashes.end()) {
        if (auto canceled = pending->second.lock())
            *canceled = true;
        metadataLookupSquashes.erase(pending);
    }
    if (auto *state = findFTQByNum(ft->ftNum(), ft->getTid());
        state && state->metadataSquashed)
        *state->metadataSquashed = true;
    auto state = ftqs.find(ft->ftNum());
    if (state != ftqs.end()) {
        for (const auto &weak : state->second.requestContexts) {
            if (auto context = weak.lock()) {
                context->phrSnapshot.id = 0;
                context->trigger = context->triggerPaddr = MaxAddr;
                context->cause = TriggerCause::NoControlFlow;
                context->btbMissDistance = NoBtbMissDistance;
                for (auto &miss : context->misses) {
                    miss.coarse.redirectTick = MaxTick;
                    miss.coarse.controlMode = "none";
                    miss.coarse.opportunity = false;
                }
            }
        }
        discardPendingMisses(state->second);
        ftqs.erase(state);
        if (lastCommitFTQValid && lastCommitFTN == ft->ftNum())
            lastCommitFTQValid = false;
    }
    if (!squashPrefetches)
        return;
    for (auto it = pfq.begin(); it != pfq.end();) {
        if (it->ftn == ft->ftNum()) {
            metricsV2StageEnd(it->req);
            closePdipWindow(it->windowToken);
            it->windowToken = 0;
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
            closePdipWindow(request.windowToken);
            request.windowToken = 0;
            request.canceled = true;
            stats.squashed++;
        }
    }
}

PriorityDirectedPrefetcher::CoarseEvidence
PriorityDirectedPrefetcher::snapshotCoarseEvidence(
    const RequestPtr &req, const FTQState *state)
{
    CoarseEvidence evidence;
    if (auto translation = req->getExtension<FecTranslationEvidence>()) {
        evidence.translationStart = translation->start;
        evidence.translationEnd = translation->end;
        evidence.itlbEvictionTick = translation->capacityEviction;
        evidence.firstItlbDecodeStallTick = translation->firstDecodeStall;
        evidence.itlbDecodeStallCycles = translation->decodeStallCycles;
        if (translation->pageFault)
            evidence.itlb = "instruction_page_fault";
        else if (translation->observed)
            evidence.itlb = translation->hit ? "itlb_hit" :
                translation->pageWalk ? "page_walk" : "itlb_miss";
        if (translation->observed && !translation->hit)
            evidence.blocking = "l1i_miss+itlb_miss";
    }
    const ThreadID tid = req->hasContextId() ?
        cpu->contextToThread(req->contextId()) : InvalidThreadID;
    if (tid < o3::MaxThreads && state) {
        const auto &redirect = state->redirect;
        if (redirect.tick != MaxTick &&
            blockAddress(redirect.target) == blockAddress(
                req->hasVaddr() ? req->getVaddr() : req->getPC()) &&
            redirect.tick <= evidence.translationStart) {
            evidence.redirectTick = redirect.tick;
            evidence.redirectPc = redirect.pc;
            evidence.redirectTarget = redirect.target;
            evidence.controlMode = redirect.mode;
        }
    }
    evidence.opportunity = monitorOnly && state &&
        (state->predictedTarget == blockAddress(req->getPC()) ||
         state->secondTarget == blockAddress(req->getPC()));
    if (req->isSecure() || !req->hasPaddr())
        return evidence;
    auto &history = coarseLineHistory[blockAddress(req->getPaddr())];
    evidence.lineFillTick = history.fill;
    evidence.lineRemovalTick = history.removal;
    if (history.fill != MaxTick && history.removal != MaxTick &&
        history.fill <= history.removal)
        evidence.l1i = history.eviction ? "evicted" : "invalidated";
    else if (history.fill == MaxTick && history.removal == MaxTick &&
             !history.firstObservedMiss)
        evidence.l1i = "first_fill";
    history.firstObservedMiss = true;
    // Monitor-only predictions are opportunities, never actual PDIP coverage.
    if (monitorOnly)
        return evidence;
    evidence.prefetchIssueTick = history.issue;
    evidence.prefetchArrivalTick = history.arrival;
    evidence.prefetchUseTick = history.use;
    evidence.prefetchRemovalTick = history.prefetchRemoval;
    evidence.prefetchSource = history.source;
    if (history.issue == MaxTick)
        evidence.prefetch = "no_prefetch";
    else if (history.arrival == MaxTick)
        evidence.prefetch = "prefetch_late";
    else if (history.eviction && history.fill == history.arrival &&
             history.removal == history.prefetchRemoval &&
             history.removal != MaxTick)
        evidence.prefetch = "prefetched_line_evicted";
    // A resident prefetch and a demand miss disagree; retain unknown rather
    // than asserting ready coverage. Wrong-target requires a target-use chain
    // and is not inferred from unrelated issues to other lines.
    return evidence;
}

void
PriorityDirectedPrefetcher::notifyPrefetchIssued(const PacketPtr &pkt)
{
    if (!enabled || !pkt || !pkt->req || pkt->isSecure() || monitorOnly)
        return;
    if (pkt->req->requestorId() == requestorId) {
        const auto id = reinterpret_cast<uintptr_t>(pkt->req.get());
        panic_if(!requestLifecycle.accept(id), "PDIP acceptance without queued identity");
        const Addr line = blockAddress(pkt->getAddr());
        auto info = requestLifecycle.entries.at(id).info;
        info.physicalLine = line;
        info.issueTick = curTick();
        pdipIssuedLines[line] = info;
    }
    auto &history = coarseLineHistory[blockAddress(pkt->getAddr())];
    history.issue = curTick();
    history.arrival = MaxTick;
    history.use = MaxTick;
    history.prefetchRemoval = MaxTick;
    history.source = pkt->req->requestorId() == requestorId ? "pdip" : "fdip";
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
    if (lineMonitor)
        lineMonitor->access(req, true);
    if (!req->hasPC())
        return;
    const ThreadID tid = req->hasContextId() ?
        cpu->contextToThread(req->contextId()) : InvalidThreadID;
    const Addr block = blockAddress(req->hasVaddr() ? req->getVaddr() : req->getPC());
    const Addr paddr = req->hasPaddr() ?
        blockAddress(req->getPaddr()) : MaxAddr;
    if (tid != InvalidThreadID && req->hasPaddr())
        fetchPcToPaddr[tid][block] = paddr;
    FTQState *matched_state = nullptr;
    const auto line_evidence = req->getExtension<FecLineEvidence>();
    if (line_evidence && line_evidence->hasFtq)
        matched_state = findFTQByNum(line_evidence->ftqId, tid);
    for (auto &entry : ftqs) {
        if (matched_state || (line_evidence && line_evidence->hasFtq))
            break;
        auto &state = entry.second;
        if ((tid == InvalidThreadID || state.tid == tid) &&
            block >= state.start && block <= state.end) {
            matched_state = &state;
            break;
        }
    }
    // Trigger/key policy does not select the FEC miss lifetime. Event,
    // buffered and line-monitor modes share request-owned association.
    if (usesCanonicalFecLifecycle() && line_evidence) {
        if (line_evidence->canonicalMiss)
            return;
        bool recent = false;
        if (!matched_state && !line_evidence->hasFtq) {
            for (auto it = recentFtqs.rbegin(); it != recentFtqs.rend(); ++it) {
                if ((tid == InvalidThreadID || it->tid == tid) &&
                    block >= it->start && block <= it->end) {
                    matched_state = &*it;
                    recent = true;
                    break;
                }
            }
        }
        auto context = matched_state ? std::make_shared<FTQState>(*matched_state) :
            std::make_shared<FTQState>();
        context->misses.clear();
        context->requestContexts.clear();
        context->requestOwned = true;
        if (!matched_state) {
            context->tid = tid;
            context->start = context->end = block;
        }
        MissState miss;
        miss.statsEpoch = requestStatsEpoch;
        miss.tid = tid;
        miss.pc = block;
        miss.address = paddr;
        miss.missTick = curTick();
        miss.demandControl = controlContext(tid);
        miss.coarse = snapshotCoarseEvidence(req, matched_state);
        context->misses.push_back(miss);
        line_evidence->canonicalMiss = context;
        if (matched_state) {
            matched_state->requestContexts.push_back(context);
            stats.missesMatchedFTQ++;
            if (recent) stats.missesMatchedRecentFTQ++;
        } else {
            stats.missesUnmatchedFTQ++;
        }
        return;
    }
    if (matched_state) {
        const auto known = std::find_if(matched_state->misses.begin(),
            matched_state->misses.end(), [&req](const MissState &miss) {
                return miss.request == req;
        });
        if (known == matched_state->misses.end()) {
            MissState miss;
            miss.tid = tid;
            miss.request = req;
            miss.pc = block;
            miss.address = paddr;
            miss.missTick = curTick();
            miss.demandControl = controlContext(tid);
            miss.coarse = snapshotCoarseEvidence(req, matched_state);
            matched_state->misses.push_back(miss);
            pendingMissBlocks[block]++;
        }
        stats.missesMatchedFTQ++;
        return;
    }

    // The FTQ entry may have been popped before this asynchronous cache miss
    // reaches the probe. Prefer the newest matching consumed entry.
    for (auto state = recentFtqs.rbegin(); state != recentFtqs.rend(); ++state) {
        if (line_evidence && line_evidence->hasFtq)
            break;
        if ((tid == InvalidThreadID || state->tid == tid) &&
            block >= state->start && block <= state->end) {
            const auto known = std::find_if(state->misses.begin(),
                state->misses.end(), [&req](const MissState &miss) {
                    return miss.request == req;
            });
            if (known == state->misses.end()) {
                MissState miss;
                miss.tid = tid;
                miss.request = req;
                miss.pc = block;
                miss.address = paddr;
                miss.missTick = curTick();
                miss.demandControl = controlContext(tid);
                miss.coarse = snapshotCoarseEvidence(req, &*state);
                state->misses.push_back(miss);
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
PriorityDirectedPrefetcher::notifyDemandAccess(
    const CacheAccessProbeArg &arg, bool miss, bool prefetched)
{
    if (!arg.pkt || !arg.pkt->req || !arg.pkt->req->isInstFetch() ||
        arg.pkt->req->isPrefetch() || !arg.pkt->req->hasPaddr())
        return;

    if (arg.pkt->isSecure())
        return;
    const Addr line = blockAddress(arg.pkt->getAddr());
    recordRequestOutcomes(requestLifecycle.demand(line, miss));
    auto close = [this](uint64_t &token) {
        if (token) {
            closePdipWindow(token);
            token = 0;
        }
    };

    // A demand may arrive before the PDIP packet is issued, while it is
    // waiting in either queue. The target has nevertheless reached the
    // demand-use point, so close the associated window here.
    for (auto &request : pfq) {
        if (request.pkt && blockAddress(request.pkt->getAddr()) == line)
            close(request.windowToken);
    }
    for (auto &request : translationq) {
        if (request.req && request.req->hasPaddr() &&
            blockAddress(request.req->getPaddr()) == line)
            close(request.windowToken);
    }

    closePdipLineWindows(line);
}

void
PriorityDirectedPrefetcher::notifyCacheHit(const CacheAccessProbeArg &arg)
{
    if (!enabled || !arg.pkt || !arg.pkt->req ||
        !arg.pkt->req->isInstFetch() || arg.pkt->req->isPrefetch())
        return;

    const auto &req = arg.pkt->req;
    if (lineMonitor)
        lineMonitor->access(req, false);
    if (!req->hasPC() || !req->hasPaddr())
        return;
    const ThreadID tid = req->hasContextId() ?
        cpu->contextToThread(req->contextId()) : InvalidThreadID;
    const Addr line = blockAddress(req->getPaddr());
    if (!arg.pkt->isSecure()) {
        auto &history = coarseLineHistory[line];
        history.removal = MaxTick;
        history.firstObservedMiss = true;
        if (history.arrival != MaxTick && history.prefetchRemoval == MaxTick &&
            history.use == MaxTick)
            history.use = curTick();
    }
    if (auto prefetched = pdipPrefetchedLines.find(line);
        prefetched != pdipPrefetchedLines.end())
        prefetched->second.usefulSeen = true;
    if (tid != InvalidThreadID)
        fetchPcToPaddr[tid][blockAddress(req->getPC())] =
            blockAddress(req->getPaddr());
}

void
PriorityDirectedPrefetcher::notifyFill(const CacheAccessProbeArg &arg)
{
    if (!enabled || !arg.pkt)
        return;
    if (sourceVirtualization && arg.pkt->req && arg.pkt->req->isInstFetch())
        sourceMetadataFill(arg.pkt->req, arg.pkt->getAddr());

    stats.refillProbeFills++;
    const Addr evidence_line = blockAddress(arg.pkt->getAddr());
    if (lineMonitor && !arg.pkt->isSecure())
        lineMonitor->fill(evidence_line);
    if (!arg.pkt->isSecure()) {
        auto &history = coarseLineHistory[evidence_line];
        history.fill = curTick();
        history.removal = MaxTick;
        if (history.issue != MaxTick && history.arrival == MaxTick)
            history.arrival = curTick();
    }
    uintptr_t accepted_id = 0;
    bool demand_serviced = false;
    auto record_refill = [this, &accepted_id, &demand_serviced](PacketPtr target) {
        if (sourceVirtualization && target && target->req &&
            target->req->isInstFetch() && target->req->hasPaddr())
            sourceMetadataFill(target->req, target->req->getPaddr());
        if (target && target->req &&
            target->req->requestorId() == requestorId) {
            const auto id = reinterpret_cast<uintptr_t>(target->req.get());
            const auto found = requestLifecycle.entries.find(id);
            if (found != requestLifecycle.entries.end() &&
                found->second.state == RequestLifecycle::State::Inflight)
                accepted_id = id;
        }
        if (target && target->req && target->req->isInstFetch() &&
            !target->req->isPrefetch() && !target->isSecure())
            demand_serviced = true;
        if (!target || !target->req || !target->req->isInstFetch() ||
            target->req->isPrefetch()) {
            return;
        }
        stats.refillProbeDemandTargets++;
        if (lineMonitor)
            lineMonitor->refill(target->req);
        if (!target->req->hasPC() || !target->req->hasPaddr()) {
            stats.refillProbeMissingMetadata++;
            return;
        }
        // A demand merged into an accepted prefetch consumes the arriving
        // line here; it does not generate a separate cache-hit notification.
        // Preserve that use before a later eviction can be called unused.
        bool prefetch_consumed = false;
        if (!monitorOnly && !target->isSecure()) {
            auto history = coarseLineHistory.find(
                blockAddress(target->req->getPaddr()));
            if (history != coarseLineHistory.end() &&
                history->second.issue != MaxTick &&
                history->second.arrival == curTick()) {
                history->second.use = curTick();
                prefetch_consumed = true;
            }
        }
        if (auto *miss = findDecodeStallMiss(target->req)) {
            miss->refillTick = curTick();
            resolveBufferedTrigger(*miss);
            if (miss->coarse.prefetchIssueTick != MaxTick &&
                miss->coarse.prefetchArrivalTick == MaxTick)
                miss->coarse.prefetchArrivalTick = curTick();
            if (prefetch_consumed && miss->coarse.prefetchIssueTick != MaxTick)
                miss->coarse.prefetchUseTick = curTick();
            stats.refillProbeMatchedMisses++;
        } else {
            stats.refillProbeUnmatchedTargets++;
        }
    };
    if (arg.mshr) {
        for (auto target : arg.mshr->getServiceableTargetPackets(arg.pkt)) {
            record_refill(target);
            if (target && target->req)
                pdipWindowIssuedRequests.erase(target->req.get());
        }
    } else {
        stats.refillProbeFallbackPackets++;
        record_refill(arg.pkt);
        if (arg.pkt->req)
            pdipWindowIssuedRequests.erase(arg.pkt->req.get());
    }

    if (arg.pkt->isSecure())
        return;
    if (!accepted_id && arg.pkt->req &&
        arg.pkt->req->requestorId() == requestorId) {
        const auto id = reinterpret_cast<uintptr_t>(arg.pkt->req.get());
        if (requestLifecycle.entries.count(id))
            accepted_id = id;
    }
    if (!accepted_id)
        return;
    const Addr line = blockAddress(arg.pkt->getAddr());
    recordRequestOutcomes(requestLifecycle.fill(accepted_id, demand_serviced,
                                                arg.cache.inCache(line, false)));
    auto issued = pdipIssuedLines.find(line);
    if (issued == pdipIssuedLines.end())
        return;
    PrefetchedLineInfo info = issued->second;
    info.usefulSeen = demand_serviced;
    info.lateSeen = demand_serviced;
    pdipIssuedLines.erase(issued);
    pdipIcacheHitLines.erase(line);
    info.physicalLine = line;
    info.fillTick = curTick();
    info.residencyId = nextPdipResidencyId++;
    pdipPrefetchedLines[line] = info;
    stats.pdipPrefetchFills++;
    if (auto source = info.request->getExtension<PdipSourceAddress>();
        source && source->directLookup)
        virtualStats.directFills++;
    stats.pdipPrefetchFilledLines++;
    const auto offset = std::min<uint8_t>(info.targetOffset, 4);
    stats.pdipPrefetchFillsByOffset[offset]++;
    if (info.btbMissTrigger)
        stats.btbMissTriggeredPdipFillsByOffset[offset]++;
}

void
PriorityDirectedPrefetcher::recordRequestOutcomes(
    const std::vector<RequestLifecycle::Event> &events)
{
    for (const auto &event : events) {
        if (!event.measured)
            continue;
        using Outcome = RequestLifecycle::Outcome;
        const auto &measurement = event.info.entryMeasurement;
        if (measurement && measurement->statsEpoch == tableEntryStatsEpoch &&
            (event.outcome == Outcome::Timely ||
             event.outcome == Outcome::Late)) {
            if (++measurement->demandUsedPrefetches == 4)
                stats.tableEntryGenerationsDemandUsedGt3++;
            if (event.outcome == Outcome::Timely &&
                ++measurement->timelyUsefulPrefetches == 4)
                stats.tableEntryGenerationsTimelyUsefulGt3++;
        }
        if (event.outcome == Outcome::Timely) {
            recordCorrelationOutcome(event.info.correlation, 0);
            updateTargetConfidence(event.info.correlation, 1,
                                   event.info.entryMeasurement);
        } else if (event.outcome == Outcome::Late) {
            recordCorrelationOutcome(event.info.correlation, 1);
        } else if (event.outcome == Outcome::Unused) {
            recordCorrelationOutcome(event.info.correlation, 2);
            updateTargetConfidence(event.info.correlation, -1,
                                   event.info.entryMeasurement);
        }
    }
}

void
PriorityDirectedPrefetcher::notifyEvict(const CacheDataUpdateProbeArg &arg)
{
    const Addr line = blockAddress(arg.addr);
    // A physical line can be aliased by several address spaces/contexts.
    // Source eviction only ends its instruction-cache residency; retain the
    // local PDIP row and its dirty state until the metadata row is replaced.
    // Fill probes have empty oldData and must not end a new residency.
    if (sourceVirtualization && !arg.isSecure && arg.eviction &&
        !arg.oldData.empty() && arg.newData.empty()) {
        for (auto it = metadataResidencies.begin();
             it != metadataResidencies.end();) {
            if (it->second != line) {
                ++it;
                continue;
            }
            if (auto *entry = findMetadata(it->first))
                entry->sourceResident = false;
            it = metadataResidencies.erase(it);
        }
    }
    if (!arg.isSecure && !arg.oldData.empty()) {
        if (lineMonitor)
            lineMonitor->removal(line, arg.eviction);
        auto &history = coarseLineHistory[line];
        history.removal = curTick();
        history.eviction = arg.eviction;
        if (history.arrival != MaxTick)
            history.prefetchRemoval = curTick();
    }
    // Data-update probes also fire for fills. Only removals end a residency.
    if (arg.isSecure || arg.oldData.empty() || !arg.newData.empty())
        return;
    closePdipLineWindows(line);
    recordRequestOutcomes(requestLifecycle.remove(line, arg.eviction));
    pdipPrefetchedLines.erase(line);
    pdipIcacheHitLines.erase(line);
}

PriorityDirectedPrefetcher::MissState *
PriorityDirectedPrefetcher::findDecodeStallMiss(const RequestPtr &req)
{
    if (!req)
        return nullptr;

    if (auto e = req->getExtension<FecLineEvidence>(); e && e->canonicalMiss) {
        auto context = std::static_pointer_cast<FTQState>(e->canonicalMiss);
        auto &miss = context->misses.front();
        if (miss.finalized)
            return nullptr;
        if (miss.statsEpoch != requestStatsEpoch) {
            miss.statsEpoch = requestStatsEpoch;
            miss.decodeStallCycles = 0;
            miss.firstDecodeStallTick = MaxTick;
            miss.lastDecodeStallTick = 0;
            miss.hasStallControl = false;
            miss.backendStalled = false;
            miss.bufferedTriggerValid = false;
            miss.bufferedTriggerSelectionDone = false;
            miss.bufferedTriggerTimely = false;
            miss.bufferedTrigger.reset();
        }
        return &miss;
    }

    const ThreadID tid = req->hasContextId() ?
        cpu->contextToThread(req->contextId()) : InvalidThreadID;
    const Addr pc = blockAddress(req->getPC());
    const Addr address = blockAddress(req->getPaddr());
    auto match = [&req, pc, address, tid](FTQState &state) -> MissState * {
        if (tid != InvalidThreadID && state.tid != tid)
            return nullptr;
        for (auto &miss : state.misses) {
            if (!miss.finalized && (miss.request ? miss.request == req :
                    miss.pc == pc && miss.address == address))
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

    if (lineMonitor)
        lineMonitor->stall(req);

    if (auto *miss = findDecodeStallMiss(req)) {
        if (!miss->hasStallControl) {
            const ThreadID tid = req->hasContextId() ?
                cpu->contextToThread(req->contextId()) : InvalidThreadID;
            miss->stallControl = controlContext(tid);
            miss->firstDecodeStallTick = curTick();
            miss->stallCommitInst = tid < o3::MaxThreads ?
                committedInsts[tid] : 0;
            miss->hasStallControl = true;
        }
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
    const auto cause = classifyMispredict(inst);
    // Detection can happen before the instruction reaches commit.  Keep the
    // observation on the DynInst and account for it only from notifyCommit,
    // which excludes branches later squashed by an older redirect.
    if (inst->pdipPrefetchAtFetch) {
        inst->pdipPrefetchMispredictObserved = true;
        inst->pdipPrefetchMispredictCause =
            static_cast<uint8_t>(cause);
        inst->pdipPrefetchMispredictTick = curTick();
    }
    if (ignoreReturns && inst->isReturn())
        return;

    TriggerMetadata metadata;
    metadata.branchType = branch_prediction::getBranchType(inst->staticInst);
    metadata.predictedTaken = inst->readPredTaken() ? 1 : 0;
    metadata.actualTaken = (inst->isUncondCtrl() ||
                            inst->pcState().branching()) ? 1 : 0;
    metadata.primaryBtbValid = inst->readPredPrimaryBtbHitValid() ? 1 : 0;
    metadata.primaryBtbHit = metadata.primaryBtbValid ?
        (inst->readPredPrimaryBtbHit() ? 1 : 0) : -1;
    metadata.victimBtbValid = inst->readPredVictimBtbHitValid() ? 1 : 0;
    metadata.victimBtbHit = metadata.victimBtbValid ?
        (inst->readPredVictimBtbHit() ? 1 : 0) : -1;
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
    // Event-context modes observe applied redirects in notifyFetchRedirect().
    // Detection can precede application or itself be squashed.
    if (eventTriggerTraining)
        return;
    resteerTriggers[tid] = useTriggerPosition ?
        inst->pcState().instAddr() : blockAddress(inst->pcState().instAddr());
    const Addr resteer_block = blockAddress(inst->pcState().instAddr());
    const auto resteer_paddr = fetchPcToPaddr[tid].find(resteer_block);
    resteerTriggerPaddrs[tid] = resteer_paddr == fetchPcToPaddr[tid].end() ?
        MaxAddr : resteer_paddr->second;
    resteerCauses[tid] = cause;
    resteerMetadata[tid] = metadata;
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
    if (eventTriggerTraining && inst->isControl() && !inst->isSquashed() &&
        !(ignoreReturns && inst->isReturn())) {
        const ThreadID tid = inst->threadNumber;
        auto event = makeEventTrigger(inst, classifyMispredict(inst), true);
        if (eventTriggerHistory.admit(event,
                inst->pdipEventRedirectAdmitted, 1)) {
            redirectEvents[tid] = event;
            resteerWindows[tid] = 24;
            resteerFtqDistances[tid] = 0;
        }
    }
    if (bufferedTriggerTraining) {
        stats.bufferedRedirectSeen++;
        const ThreadID tid = inst->threadNumber;
        if (!inst->isControl() || inst->isSquashed() || tid >= o3::MaxThreads) {
            stats.bufferedRedirectRejected++;
            if (tid < o3::MaxThreads)
                currentRedirectTriggers[tid].reset();
        } else if (ignoreReturns && inst->isReturn()) {
            stats.bufferedRedirectIgnored++;
            currentRedirectTriggers[tid].reset();
        } else if (inst->pdipRedirectAdmitted ||
                   (tid < o3::MaxThreads &&
                    pendingBufferedTriggers[tid].count(inst->seqNum))) {
            stats.bufferedRedirectDuplicate++;
        } else {
            auto event = std::make_shared<BufferedPdipTrigger>();
            event->metadataKey = metadataKey(inst->pcState().instAddr(), tid);
            event->tid = tid;
            event->branchSeq = inst->seqNum;
            event->redirectTick = curTick();
            event->trigger = useTriggerPosition ? inst->pcState().instAddr() :
                blockAddress(inst->pcState().instAddr());
            event->tableKey = event->trigger;
            event->ftn = inst->pdipSourceFtqId;
            if (bufferedTriggerHistory.bindSourceLookup(
                    event, inst->pdipSourceLookupKey,
                    inst->pdipSourceLookupTick)) {
                stats.bufferedTriggerLookups++;
            } else if (inst->pdipSourceLookupKey == MaxAddr ||
                       inst->pdipSourceLookupTick == MaxTick) {
                stats.bufferedTriggerSourceLookupMissing++;
            } else {
                stats.bufferedTriggerSourceLookupMismatch++;
            }
            const auto pa = fetchPcToPaddr[tid].find(
                blockAddress(inst->pcState().instAddr()));
            event->triggerPaddr = pa == fetchPcToPaddr[tid].end() ? MaxAddr :
                pa->second;
            event->cause = classifyMispredict(inst);
            event->resteerPath = true;
            auto &metadata = event->triggerMetadata;
            metadata.branchType = branch_prediction::getBranchType(inst->staticInst);
            event->cfiType = metadata.branchType;
            metadata.predictedTaken = inst->readPredTaken() ? 1 : 0;
            metadata.actualTaken = (inst->isUncondCtrl() ||
                                    inst->pcState().branching()) ? 1 : 0;
            metadata.primaryBtbValid = inst->readPredPrimaryBtbHitValid() ? 1 : 0;
            metadata.primaryBtbHit = metadata.primaryBtbValid ?
                (inst->readPredPrimaryBtbHit() ? 1 : 0) : -1;
            metadata.victimBtbValid = inst->readPredVictimBtbHitValid() ? 1 : 0;
            metadata.victimBtbHit = metadata.victimBtbValid ?
                (inst->readPredVictimBtbHit() ? 1 : 0) : -1;
            // Keep the candidate speculative until the redirecting branch
            // reaches Commit. Only committed resteers enter training history.
            pendingBufferedTriggers[tid][inst->seqNum] = event;
            stats.bufferedTriggerObserved++;
        }
    }
    auto &evidence = coarseRedirects[inst->threadNumber];
    evidence = RedirectEvidence{};
    evidence.tick = curTick();
    evidence.pc = inst->pcState().instAddr();
    evidence.target = redirect.second;
    const bool actual_taken = inst->isUncondCtrl() || inst->pcState().branching();
    if (inst->isDirectCtrl() && inst->readPredTaken() != actual_taken)
        evidence.mode = "direct_direction_change";
    else if (inst->isIndirectCtrl() && actual_taken &&
             inst->readPredTaken() &&
             inst->readPredTarg().instAddr() != redirect.second)
        evidence.mode = "indirect_target_change";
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
PriorityDirectedPrefetcher::notifyFetchSquash(
    const std::pair<ThreadID, uint64_t> &squash)
{
    if (!enabled)
        return;
    if (repeatTriggerFilterEnabled) {
        repeatTriggerFilter.squash(squash.first);
        stats.repeatTriggerFlushes++;
    }
    if (eventTriggerTraining) {
        eventTriggerHistory.squash(squash.first, squash.second);
        auto &event = redirectEvents[squash.first];
        if (event && event->squashed) {
            event.reset();
            resteerWindows[squash.first] = 0;
        }
    }
    if (!bufferedTriggerTraining)
        return;
    stats.bufferedTriggerSquashed +=
        bufferedTriggerHistory.squash(squash.first, squash.second);
    auto &pending = pendingBufferedTriggers[squash.first];
    for (auto it = pending.begin(); it != pending.end();) {
        if (it->first > squash.second) {
            it = pending.erase(it);
            stats.bufferedTriggerSquashed++;
        } else {
            ++it;
        }
    }
    auto &current = currentRedirectTriggers[squash.first];
    if (current && current->squashed)
        current.reset();
}

void
PriorityDirectedPrefetcher::notifyFetch(const o3::DynInstPtr &inst)
{
    if (!enabled || !inst)
        return;

    // Bind a control instruction to the exact physical line which supplied
    // its bytes.  A macro-op may straddle two fetch lines; matching the
    // branch PC to the request's virtual line selects the correct residency
    // instead of attributing the branch to the first byte source.
    if (inst->isControl()) {
        const ThreadID tid = inst->threadNumber;
        const Addr branch_vline = blockAddress(inst->pcState().instAddr());
        for (const auto &req : inst->fecFetchRequests) {
            if (!req || !req->hasPaddr())
                continue;
            const Addr request_vline = req->hasVaddr() ?
                blockAddress(req->getVaddr()) :
                (req->hasPC() ? blockAddress(req->getPC()) : MaxAddr);
            if (request_vline != branch_vline)
                continue;
            const Addr physical_line = blockAddress(req->getPaddr());
            const auto resident = pdipPrefetchedLines.find(physical_line);
            if (resident == pdipPrefetchedLines.end() ||
                !resident->second.countOutcomes ||
                resident->second.residencyId == 0)
                continue;
            const auto &info = resident->second;
            inst->pdipPrefetchAtFetch = true;
            inst->pdipPrefetchResidencyId = info.residencyId;
            inst->pdipPrefetchPhysicalLine = physical_line;
            inst->pdipPrefetchTargetOffset = info.targetOffset;
            inst->pdipPrefetchIssueTick = info.issueTick;
            inst->pdipPrefetchFillTick = info.fillTick;
            inst->pdipPrefetchTrigger = info.correlation.trigger;
            inst->pdipPrefetchCorrelationTarget = info.correlation.target;
            break;
        }
        // Older fetch paths can omit the Request from a DynInst.  The
        // observed VA-to-PA map is still safe because it is keyed by the
        // branch's actual virtual line and is populated by the L1I probe.
        if (!inst->pdipPrefetchAtFetch && tid < o3::MaxThreads) {
            const auto mapping = fetchPcToPaddr[tid].find(branch_vline);
            if (mapping != fetchPcToPaddr[tid].end()) {
                const auto resident = pdipPrefetchedLines.find(mapping->second);
                if (resident != pdipPrefetchedLines.end() &&
                    resident->second.countOutcomes &&
                    resident->second.residencyId != 0) {
                    const auto &info = resident->second;
                    inst->pdipPrefetchAtFetch = true;
                    inst->pdipPrefetchResidencyId = info.residencyId;
                    inst->pdipPrefetchPhysicalLine = mapping->second;
                    inst->pdipPrefetchTargetOffset = info.targetOffset;
                    inst->pdipPrefetchIssueTick = info.issueTick;
                    inst->pdipPrefetchFillTick = info.fillTick;
                    inst->pdipPrefetchTrigger = info.correlation.trigger;
                    inst->pdipPrefetchCorrelationTarget =
                        info.correlation.target;
                }
            }
        }
    }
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
    if (phrStabilityMonitor)
        phrStabilityMonitor->commit(inst, curTick());
    if (callCondMonitor)
        callCondMonitor->commit(inst);
    if (lineMonitor) {
        lineMonitor->confirm(inst);
    } else if (usesCanonicalFecLifecycle()) {
        // Confirm request evidence for each canonical FEC lifecycle. Enabling
        // an observation DB must not switch the lifetime semantics.
        for (const auto &req : inst->fecFetchRequests) {
            if (!req || !req->hasPaddr() || !req->hasVaddr())
                continue;
            if (auto evidence = req->getExtension<FecLineEvidence>();
                evidence && !evidence->confirmed) {
                evidence->confirmed = true;
                evidence->confirmation = curTick();
            }
        }
    }

    if (inst->pdipPrefetchAtFetch && inst->isControl()) {
        const size_t offset = std::min<uint8_t>(
            inst->pdipPrefetchTargetOffset, 4);
        const size_t branch_type = static_cast<size_t>(
            branch_prediction::getBranchType(inst->staticInst));
        stats.pdipPrefetchBranchCommits++;
        stats.pdipPrefetchBranchCommitsByOffset[offset]++;
        const bool mispredict = inst->pdipPrefetchMispredictObserved;
        const char *mispredict_cause = "none";
        size_t cause = static_cast<size_t>(TriggerCause::Resteer);
        if (mispredict) {
            cause = std::min<size_t>(inst->pdipPrefetchMispredictCause,
                                     static_cast<size_t>(
                                         TriggerCause::NumCauses) - 1);
            switch (static_cast<TriggerCause>(cause)) {
              case TriggerCause::DirectionMispredict:
                mispredict_cause = "DirectionMispredict";
                break;
              case TriggerCause::BtbTargetMiss:
                mispredict_cause = "BtbTargetMiss";
                break;
              case TriggerCause::Resteer:
                mispredict_cause = "Resteer";
                break;
              default:
                mispredict_cause = "Other";
                break;
            }
            stats.pdipPrefetchBranchMispredicts++;
            stats.pdipPrefetchBranchMispredictsByOffset[offset]++;
            if (branch_type < enums::Num_BranchType)
                stats.pdipPrefetchBranchMispredictsByBranchType[branch_type]++;
            stats.pdipPrefetchBranchMispredictsByCause[cause]++;
        } else {
            stats.pdipPrefetchBranchCorrect++;
        }
        const char *branch_name = branch_type < enums::Num_BranchType ?
            enums::BranchTypeStrings[branch_type] : "Unknown";
        debugPdipPrefetchBranchEvent(inst, branch_name, mispredict_cause,
                                      mispredict);
    }

    const ThreadID tid = inst->threadNumber;
    if (bufferedTriggerTraining &&
        tid < o3::MaxThreads &&
        inst->isControl()) {
        auto &pending = pendingBufferedTriggers[tid];
        auto it = pending.find(inst->seqNum);
        if (it != pending.end()) {
            auto event = it->second;
            if (event && !event->squashed) {
                event->commitTick = curTick();
                bool admitted = false;
                bufferedTriggerHistory.admit(
                    event, inst->pdipRedirectAdmitted,
                    bufferedTriggerEntries);
                admitted = inst->pdipRedirectAdmitted;
                if (admitted)
                    currentRedirectTriggers[tid] = event;
            }
            pending.erase(it);
        }
    }
    if (tid < o3::MaxThreads)
        ++committedInsts[tid];
    updateControlContext(inst);
    if (tid < o3::MaxThreads) {
        const auto committed_region = static_cast<size_t>(
            controlContexts[tid].region);
        if (committed_region < static_cast<size_t>(ControlRegion::NumRegions))
            stats.committedInstructionsByControlRegion[committed_region]++;
    }
    if (++fecEpochCommits > FecEpochCommits)
        rollFecEpoch();
    const bool actual_taken = inst->isControl() &&
        (!inst->isCondCtrl() || inst->pcState().branching());
    if (actual_taken && !(ignoreReturns && inst->isReturn())) {
        if (eventTriggerTraining)
            lastTakenEvents[tid] = makeEventTrigger(
                inst, TriggerCause::LastTaken, false);
        lastTakenBranches[tid] = useTriggerPosition ?
            inst->pcState().instAddr() : blockAddress(inst->pcState().instAddr());
        const Addr branch_block = blockAddress(inst->pcState().instAddr());
        const auto branch_paddr = fetchPcToPaddr[tid].find(branch_block);
        lastTakenBranchPaddrs[tid] = branch_paddr == fetchPcToPaddr[tid].end() ?
            MaxAddr : branch_paddr->second;
        TriggerMetadata metadata;
        metadata.branchType = branch_prediction::getBranchType(
            inst->staticInst);
        metadata.predictedTaken = inst->readPredTaken() ? 1 : 0;
        metadata.actualTaken = 1;
        metadata.primaryBtbValid = inst->readPredPrimaryBtbHitValid() ? 1 : 0;
        metadata.primaryBtbHit = metadata.primaryBtbValid ?
            (inst->readPredPrimaryBtbHit() ? 1 : 0) : -1;
        metadata.victimBtbValid = inst->readPredVictimBtbHitValid() ? 1 : 0;
        metadata.victimBtbHit = metadata.victimBtbValid ?
            (inst->readPredVictimBtbHit() ? 1 : 0) : -1;
        lastTakenMetadata[tid] = metadata;
    }
    const Addr committed_block = blockAddress(inst->pcState().instAddr());
    // FEC targets are physical cache lines. Commit PCs are virtual, so use
    // the L1I translation observed for this line when forming the epoch set.
    const auto paddr = fetchPcToPaddr[tid].find(committed_block);
    const Addr committed_fec_line = paddr == fetchPcToPaddr[tid].end() ?
        committed_block : paddr->second;
    fecEpochSeen.insert(committed_fec_line);
    // Canonical modes finalize the confirmed request attached to the retiring
    // instruction, independently of the table key.
    if (usesCanonicalFecLifecycle()) {
        for (const auto &req : inst->fecFetchRequests) {
            auto evidence = req ? req->getExtension<FecLineEvidence>() : nullptr;
            if (!evidence || !evidence->canonicalMiss || !evidence->confirmed)
                continue;
            auto context = std::static_pointer_cast<FTQState>(evidence->canonicalMiss);
            if (auto *miss = findDecodeStallMiss(req)) {
                if (miss->decodeStallCycles)
                    fecEpochLines.insert(blockAddress(req->getPaddr()));
                if (lineMonitor)
                    lineMonitor->retire(req, miss->decodeStallCycles);
                // Hold the Request only while finalizing. Debug event copies
                // retain it until their flush; the owning payload never does.
                miss->request = req;
                finalizeFEC(*context, inst->pcState().instAddr(), req);
                miss->request.reset();
                miss->coarse.lineRequest.reset();
            }
        }
        return;
    }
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
    if (auto source = packet->req->getExtension<PdipSourceAddress>();
        source && source->directLookup)
        virtualStats.directPackets++;
    if (repeatTriggerFilterEnabled) {
        if (repeatTriggerFilter.issued(pfq.front().tid,
                pfq.front().repeatTriggerLine, pfq.front().repeatTriggerEpoch))
            stats.repeatTriggerUpdates++;
        else
            stats.repeatTriggerStaleIssues++;
    }
    const ThreadID tid = pfq.front().tid;
    const uint8_t target_offset = pfq.front().targetOffset;
    const uint64_t window_token = pfq.front().windowToken;
    const bool btb_miss_trigger = pfq.front().btbMissTrigger;
    const FecCorrelation correlation = pfq.front().correlation;
    const auto entry_measurement = pfq.front().entryMeasurement;
    pfq.pop_front();
    PrefetchedLineInfo info;
    info.request = packet->req;
    info.tid = tid;
    info.targetOffset = target_offset;
    info.btbMissTrigger = btb_miss_trigger;
    info.correlation = correlation;
    info.entryMeasurement = entry_measurement;
    if (window_token) {
        const Addr line = blockAddress(packet->getAddr());
        pdipWindowTokensByLine[line].push_back(window_token);
        pdipWindowIssuedRequests.emplace(packet->req.get(),
                                         std::make_pair(line, window_token));
    }
    requestLifecycle.queue(reinterpret_cast<uintptr_t>(packet->req.get()),
                           blockAddress(packet->getAddr()), info);
    stats.issued++;
    prefetchStats.pfIssued++;
    return packet;
}

void
PriorityDirectedPrefetcher::notifyPrefetchDropped(const PacketPtr &pkt)
{
    if (!pkt || !pkt->req || pkt->req->requestorId() != requestorId)
        return;
    panic_if(!requestLifecycle.drop(reinterpret_cast<uintptr_t>(pkt->req.get())),
             "PDIP drop without queued identity");
    if (auto issued = pdipWindowIssuedRequests.find(pkt->req.get());
        issued != pdipWindowIssuedRequests.end()) {
        closePdipWindow(issued->second.second);
        auto windows = pdipWindowTokensByLine.find(issued->second.first);
        if (windows != pdipWindowTokensByLine.end()) {
            auto &tokens = windows->second;
            tokens.erase(std::remove(tokens.begin(), tokens.end(),
                                     issued->second.second), tokens.end());
            if (tokens.empty())
                pdipWindowTokensByLine.erase(windows);
        }
        pdipWindowIssuedRequests.erase(issued);
    }
}

PriorityDirectedPrefetcher::PrefetchRequest::PrefetchRequest(
    PriorityDirectedPrefetcher &_owner, Addr _addr, Addr _trigger,
    Addr _origin_target, ThreadID _tid, o3::FTSeqNum _ftn,
    uint8_t _target_offset, bool _btb_miss_trigger, uint64_t _window_token,
    EntryMeasurementPtr _entry_measurement, const FTQState *source_state)
    : owner(_owner), addr(_addr), correlation{_trigger, _origin_target},
      tid(_tid), ftn(_ftn),
      targetOffset(_target_offset), btbMissTrigger(_btb_miss_trigger),
      resteerPath(source_state && source_state->resteerPath),
      entryMeasurement(_entry_measurement),
      windowToken(_window_token),
      repeatTriggerLine([&_owner, _ftn, _tid, source_state] {
          const auto *state = source_state ? source_state :
              _owner.findFTQByNum(_ftn, _tid);
          return state ? (state->branchExitLookup ? state->end : state->start) :
                         MaxAddr;
      }()),
      repeatTriggerEpoch(_owner.repeatTriggerFilter.epoch(_tid))
{
    req = std::make_shared<Request>(addr, _owner.blkSize,
        Request::INST_FETCH, _owner.requestorId, addr,
        _owner.cpu->getContext(tid)->contextId());
    auto source = std::make_shared<PdipSourceAddress>();
    source->directLookup = source_state && source_state->metadataDirect;
    if (const auto *state = source_state ? source_state :
        _owner.findFTQByNum(ftn, tid))
        source->key = state->metadataKey;
    else
        source->key = _owner.metadataKey(_trigger, tid);
    // The extension identifies the instruction line being filled. Trigger
    // provenance remains in correlation/entryMeasurement; it is not B's VA.
    source->key.source = _owner.blockAddress(addr);
    req->setExtension(source);
    if (_owner.markReqAsPrefetch)
        req->setFlags(Request::PREFETCH);
    if (_owner.cache && _owner.cache->mshrTraceEnabled()) {
        auto i = std::make_shared<MshrRequestTrace>();
        i->origin = "pdip";
        i->core = _owner.cpu->cpuId();
        i->tid = tid;
        i->ftq = ftn;
        i->hasFtq = true;
        i->hasTrigger = true;
        i->trigger = _trigger;
        if (const auto *saved = source_state ? source_state :
            _owner.findFTQByNum(ftn, tid);
            _owner.eventTriggerTraining && saved) {
            const auto &state = *saved;
            const auto &event = state.eventTrigger;
            i->hasPdipKeyContext = true;
            i->ftqStart = state.startPc;
            i->ftqEnd = state.endPc;
            i->eventTriggerValid = _owner.eventTrainingKey(state) != MaxAddr;
            if (event) {
                i->eventTriggerPc = event->pc;
                i->eventTriggerLine = event->key;
                i->triggerCause = unsigned(event->cause);
                i->sourceBranchSeq = event->branchSeq;
                i->sourceFtq = event->sourceFtn;
                i->sourceLookupKey = event->sourceLookupKey;
                i->sourceLookupTick = event->sourceLookupTick;
                i->triggerEventTick = event->eventTick;
            }
        }
        i->triggerDomain = "va";
        i->originTarget = _origin_target;
        i->window = windowToken;
        i->created = curTick();
        req->setExtension(i);
    }
}

void
PriorityDirectedPrefetcher::PrefetchRequest::createPkt()
{
    panic_if(!req->hasPaddr(),
             "PDIP prefetch packet requires a valid physical address");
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

    if (auto i = it->req->getExtension<MshrRequestTrace>())
        i->translated = curTick();
    metricsV2Translated(it->req, failed);
    bool queued = false;
    if (failed) {
        stats.targetTranslationFailures++;
    } else {
        stats.targetTranslationSuccess++;
        if (!it->canceled && !it->req->isUncacheable() &&
            (!cacheSnoop || !cache ||
             !cache->prefetchSnoop(it->req))) {
            if (pfq.size() < pfqSize) {
                it->createPkt();
                it->readyTime = curTick() + latency;
                if (it->resteerPath)
                    stats.issuedResteerTargets++;
                else
                    stats.issuedLastTakenTargets++;
                pfq.push_back(*it);
                metricsV2Queued(it->req);
                queued = true;
            } else {
                stats.droppedQueue++;
            }
        } else if (!it->canceled && cacheSnoop && cache) {
            stats.droppedCacheSnoop++;
        }
    }
    const uint64_t window_token = it->windowToken;
    if (!queued)
        metricsV2StageEnd(it->req);
    if (!queued)
        closePdipWindow(window_token);
    translationq.erase(it);
}

void
PriorityDirectedPrefetcher::regProbeListeners()
{
    // MultiPrefetcher and Python SimObject initialization can both invoke
    // child registration. Duplicate PDIP callbacks mutate predictor state.
    if (!listeners.empty())
        return;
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
    using SquashListener = ProbeListenerArgFunc<std::pair<ThreadID, uint64_t>>;
    if (bufferedTriggerTraining || eventTriggerTraining ||
        repeatTriggerFilterEnabled) {
        listeners.push_back(cpu->getProbeManager()->connect<SquashListener>(
            "FetchSquash", [this](const auto &squash) {
                notifyFetchSquash(squash);
            }));
    }
    using CacheListener = ProbeListenerArgFunc<CacheAccessProbeArg>;
    // The parent cache's probe manager is installed by setParentInfo before
    // MultiPrefetcher invokes child registration.  The Python registerCache
    // callback may run later, so do not make listener installation depend on
    // the derived cache pointer already being populated.
    if (probeManager) {
        listeners.push_back(probeManager->connect<CacheListener>(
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
    if (probeManager) {
        using CacheListener = ProbeListenerArgFunc<CacheAccessProbeArg>;
        listeners.push_back(probeManager->connect<CacheListener>("Miss",
            [this](const auto &arg) { notifyCacheMiss(arg); }));
    }
}

PriorityDirectedPrefetcher::Stats::Stats(statistics::Group *parent)
    : statistics::Group(parent),
      ADD_STAT(ftqInsertions, statistics::units::Count::get(), "FTQ insertions"),
      ADD_STAT(ftqRemovals, statistics::units::Count::get(), "FTQ removals"),
      ADD_STAT(tableLookups, statistics::units::Count::get(), "PDIP table lookups"),
      ADD_STAT(tableEntryGenerationsUsed, statistics::units::Count::get(),
               "Distinct table-entry generations hit during this stats interval"),
      ADD_STAT(tableEntryGenerationsDemandUsedGt3,
               statistics::units::Count::get(),
               "Entry generations with more than three demand-used prefetches, including late uses"),
      ADD_STAT(tableEntryGenerationsTimelyUsefulGt3,
               statistics::units::Count::get(),
               "Entry generations with more than three timely useful prefetches"),
      ADD_STAT(tableEntryCapacityAtDump, statistics::units::Count::get(),
               "Configured PDIP table capacity at stats dump"),
      ADD_STAT(tableEntriesResidentAtDump, statistics::units::Count::get(),
               "Valid PDIP table entries at stats dump"),
      ADD_STAT(tableEntriesUsedAtDump, statistics::units::Count::get(),
               "Resident PDIP entries hit during this stats interval"),
      ADD_STAT(tableEntriesDemandUsedGt3AtDump,
               statistics::units::Count::get(),
               "Resident entries with more than three demand-used prefetches, including late uses"),
      ADD_STAT(tableEntriesTimelyUsefulGt3AtDump,
               statistics::units::Count::get(),
               "Resident entries with more than three timely useful prefetches"),
      ADD_STAT(branchBlockLookups, statistics::units::Count::get(),
               "PDIP lookups keyed by a BTB branch block"),
      ADD_STAT(nipLookups, statistics::units::Count::get(),
               "PDIP lookups keyed by a BTB-miss NIP block"),
      ADD_STAT(tableInsertions, statistics::units::Count::get(), "PDIP table allocations"),
      ADD_STAT(tableReplacements, statistics::units::Count::get(), "PDIP table replacements"),
      ADD_STAT(repeatTriggerChecks, statistics::units::Count::get(),
               "Enabled last-issued line filter checks before candidate generation"),
      ADD_STAT(repeatTriggerSuppressed, statistics::units::Count::get(),
               "Checks suppressed by the same last-issued virtual line"),
      ADD_STAT(repeatTriggerPassed, statistics::units::Count::get(),
               "Checks allowed by the last-issued line filter"),
      ADD_STAT(repeatTriggerUpdates, statistics::units::Count::get(),
               "getPacket emissions updating the current squash epoch record"),
      ADD_STAT(repeatTriggerStaleIssues, statistics::units::Count::get(),
               "getPacket emissions from an older squash epoch, not recorded"),
      ADD_STAT(repeatTriggerFlushes, statistics::units::Count::get(),
               "FetchSquash notifications invalidating the thread record"),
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
      ADD_STAT(overflowExtraAccepted, statistics::units::Count::get(),
               "Sampled HBE overflow targets inserted into the L1 extra table"),
      ADD_STAT(overflowExtraUpdated, statistics::units::Count::get(),
               "Repeated sampled HBE overflow targets refreshed in L1"),
      ADD_STAT(overflowExtraEvicted, statistics::units::Count::get(),
               "L1 HBE overflow extra-table capacity evictions"),
      ADD_STAT(overflowExtraLookups, statistics::units::Count::get(),
               "L1 HBE overflow extra-table lookups"),
      ADD_STAT(overflowExtraHits, statistics::units::Count::get(),
               "L1 HBE overflow extra-table lookups with a source match"),
      ADD_STAT(overflowExtraCandidates, statistics::units::Count::get(),
               "Overflow extra-table target candidates offered for translation"),
      ADD_STAT(overflowExtraCapacityAtDump, statistics::units::Count::get(),
               "Configured L1 HBE overflow extra-table capacity"),
      ADD_STAT(overflowExtraEntriesAtDump, statistics::units::Count::get(),
               "Resident L1 HBE overflow extra-table entries at stats dump"),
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
               "Measured accepted PDIP requests first used by a resident demand hit"),
      ADD_STAT(admissionLatePrefetches, statistics::units::Count::get(),
               "Measured accepted PDIP refills servicing the first demand use"),
      ADD_STAT(admissionUnusedPrefetches, statistics::units::Count::get(),
               "Measured accepted PDIP residencies evicted without any demand use"),
      ADD_STAT(pdipQueueIssued, statistics::units::Count::get(),
               "PDIP packets dequeued in this measurement window"),
      ADD_STAT(pdipAccepted, statistics::units::Count::get(),
               "PDIP requests accepted by this L1I with exact request identity"),
      ADD_STAT(pdipDropped, statistics::units::Count::get(),
               "Dequeued PDIP requests rejected by this L1I"),
      ADD_STAT(pdipAcceptedRefills, statistics::units::Count::get(),
               "Refills for measured accepted PDIP identities"),
      ADD_STAT(pdipOutstandingInflight, statistics::units::Count::get(),
               "Measured accepted identities still awaiting refill"),
      ADD_STAT(pdipResidentUnconsumed, statistics::units::Count::get(),
               "Measured accepted identities resident without first demand use"),
      ADD_STAT(pdipOtherClosedInvalidated, statistics::units::Count::get(),
               "Unconsumed accepted residencies closed by invalidation"),
      ADD_STAT(pdipOtherClosedNoAllocation, statistics::units::Count::get(),
               "Unconsumed accepted requests filled without cache allocation"),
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
      ADD_STAT(fecDecodeStallCycles, statistics::units::Cycle::get(),
               "Decode stall cycles for finalized FEC events"),
      ADD_STAT(filteredNoBackendStall, statistics::units::Count::get(),
               "High-cost misses without a backend-stall observation"),
      ADD_STAT(fecEventsByControlRegion, statistics::units::Count::get(),
               "FEC events by committed call/return control region"),
      ADD_STAT(decodeStallCyclesByControlRegion,
               statistics::units::Cycle::get(),
               "Decode stall cycles by committed call/return control region"),
      ADD_STAT(committedInstructionsByControlRegion,
               statistics::units::Count::get(),
               "Committed instructions by call/return control region"),
      ADD_STAT(callEntries, statistics::units::Count::get(),
               "Committed call instructions entering dynamic call frames"),
      ADD_STAT(returnEntries, statistics::units::Count::get(),
               "Committed return instructions"),
      ADD_STAT(unmatchedReturns, statistics::units::Count::get(),
               "Committed returns without a matching dynamic call frame"),
      ADD_STAT(refillProbeFills, statistics::units::Count::get(),
               "Cache fills observed by the refill timing probe"),
      ADD_STAT(refillProbeDemandTargets, statistics::units::Count::get(),
               "Instruction demand targets examined at cache fills"),
      ADD_STAT(refillProbeMissingMetadata, statistics::units::Count::get(),
               "Demand fill targets without PC or physical address metadata"),
      ADD_STAT(refillProbeMatchedMisses, statistics::units::Count::get(),
               "Demand fill targets matched to pending FEC misses"),
      ADD_STAT(refillProbeUnmatchedTargets, statistics::units::Count::get(),
               "Demand fill targets without a pending FEC miss"),
      ADD_STAT(refillProbeFallbackPackets, statistics::units::Count::get(),
               "Fill probes without MSHR target context"),
      ADD_STAT(bufferedTriggerObserved, statistics::units::Count::get(),
               "Applied branch redirect events admitted to the training buffer"),
      ADD_STAT(bufferedRedirectSeen, statistics::units::Count::get(),
               "Applied redirect notifications considered by the buffered arm"),
      ADD_STAT(bufferedRedirectIgnored, statistics::units::Count::get(),
               "Return redirects excluded by ignore_returns"),
      ADD_STAT(bufferedRedirectRejected, statistics::units::Count::get(),
               "Non-control or squashed redirects rejected by the buffered arm"),
      ADD_STAT(bufferedRedirectDuplicate, statistics::units::Count::get(),
               "Repeated notifications of an already admitted dynamic branch"),
      ADD_STAT(bufferedTriggerLookups, statistics::units::Count::get(),
               "Redirect events bound to the exact source-branch FTQ query"),
      ADD_STAT(bufferedTriggerSourceLookupMissing, statistics::units::Count::get(),
               "Admitted redirects without a source FTQ query snapshot"),
      ADD_STAT(bufferedTriggerSourceLookupMismatch, statistics::units::Count::get(),
               "Admitted redirects whose FTQ did not query the source branch key"),
      ADD_STAT(bufferedTriggerNoSourceLookups, statistics::units::Count::get(),
               "Buffered-arm FTQ queries performed without a current redirect"),
      ADD_STAT(bufferedTriggerOriginalRedirect, statistics::units::Count::get(),
               "FEC training gates using the miss's original valid redirect"),
      ADD_STAT(bufferedTriggerNoSourceTraining, statistics::units::Count::get(),
               "FEC training gates skipped without a valid redirect source"),
      ADD_STAT(bufferedTriggerSelected, statistics::units::Count::get(),
               "FEC misses assigned a trigger from the bounded training buffer"),
      ADD_STAT(bufferedTriggerTimelySelected, statistics::units::Count::get(),
               "Buffered triggers covering miss-to-refill latency plus the PQ margin"),
      ADD_STAT(bufferedTriggerFallback, statistics::units::Count::get(),
               "Buffered trigger selections using the earliest pre-miss fallback"),
      ADD_STAT(bufferedTriggerNoEligibleHistory, statistics::units::Count::get(),
               "FEC misses without an eligible buffered trigger"),
      ADD_STAT(bufferedTriggerSquashed, statistics::units::Count::get(),
               "Branch redirect events invalidated by an older applied recovery"),
      ADD_STAT(bufferedTriggerLeadCycles, statistics::units::Cycle::get(),
               "Miss lead cycles of selected buffered triggers"),
      ADD_STAT(resteerTriggers, statistics::units::Count::get(),
               "FEC blocks trained from a mispredict trigger"),
      ADD_STAT(lastTakenTriggers, statistics::units::Count::get(),
               "FEC blocks trained from a last-taken trigger"),
      ADD_STAT(targetAddressOverflows, statistics::units::Count::get(),
               "FEC targets outside fixed signed line-displacement34 width or variable signed VA displacement payload"),
      ADD_STAT(targetAddressOverflowsVaWidth, statistics::units::Count::get(),
               "Rejected signed source/target line displacements exceeding 34 bits"),
      ADD_STAT(targetAddressOverflowsVaPayload, statistics::units::Count::get(),
               "Rejected signed VA displacements that cannot fit one target in the payload"),
      ADD_STAT(targetAddressOverflowsVaSelected, statistics::units::Count::get(),
               "VA payload rejections with a positive training sample decision"),
      ADD_STAT(targetAddressOverflowDbRows, statistics::units::Count::get(),
               "Successfully inserted overflow rows in the full PDIP debug DB"),
      ADD_STAT(targetAddressOverflowVaWidths, statistics::units::Count::get(),
               "VA payload rejection operations by exact signed line-displacement width"),
      ADD_STAT(targetAddressOverflowRawVaWidths, statistics::units::Count::get(),
               "Fixed delta34 rejection operations by exact signed line-displacement width"),
      ADD_STAT(targetAddressOverflowVaDirections, statistics::units::Count::get(),
               "VA payload rejections by source/target address bit63 (not privilege)"),
      ADD_STAT(criticalBlocks, statistics::units::Count::get(), "Trained FEC blocks"),
      ADD_STAT(trainingEvents, statistics::units::Count::get(), "Predictor updates"),
      ADD_STAT(predictorHits, statistics::units::Count::get(), "Predictor hits"),
      ADD_STAT(predictorMisses, statistics::units::Count::get(), "Predictor misses"),
      ADD_STAT(pdipWindowHits, statistics::units::Count::get(),
               "PDIP predictor hits opening an FDIP observation window"),
      ADD_STAT(pdipWindowsClosed, statistics::units::Count::get(),
               "PDIP observation windows closed by demand use, eviction, "
               "issue failure, or suppression"),
      ADD_STAT(pdipWindowsUnclosed, statistics::units::Count::get(),
               "PDIP observation windows still open at stats dump"),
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
      ADD_STAT(fecEventsByTriggerBranchType, statistics::units::Count::get(),
               "FEC events by static trigger branch type"),
      ADD_STAT(decodeStallCyclesByTriggerBranchType,
               statistics::units::Cycle::get(),
               "Decode stall cycles by static trigger branch type"),
      ADD_STAT(decodeStallCyclesByCauseAndBranchType,
               statistics::units::Cycle::get(),
               "Decode stall cycles by trigger cause and branch type"),
      ADD_STAT(decodeStallCyclesByRefillLatency,
               statistics::units::Cycle::get(),
               "Decode stall cycles by measured demand refill latency"),
      ADD_STAT(fecEventsByLineHistory, statistics::units::Count::get(),
               "FEC events by first or recurrent physical line"),
      ADD_STAT(decodeStallCyclesByLineHistory, statistics::units::Cycle::get(),
               "Decode stall cycles by first or recurrent physical line"),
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
      ADD_STAT(pdipPrefetchBranchCommits, statistics::units::Count::get(),
               "Committed control instructions fetched from PDIP-filled lines"),
      ADD_STAT(pdipPrefetchBranchMispredicts, statistics::units::Count::get(),
               "Committed mispredicted controls fetched from PDIP-filled lines"),
      ADD_STAT(pdipPrefetchBranchCorrect, statistics::units::Count::get(),
               "Committed correctly predicted controls fetched from PDIP-filled lines"),
      ADD_STAT(pdipPrefetchBranchCommitsByOffset,
               statistics::units::Count::get(),
               "Committed PDIP-filled-line controls by target offset"),
      ADD_STAT(pdipPrefetchBranchMispredictsByOffset,
               statistics::units::Count::get(),
               "Mispredicted PDIP-filled-line controls by target offset"),
      ADD_STAT(pdipPrefetchBranchMispredictsByBranchType,
               statistics::units::Count::get(),
               "Mispredicted PDIP-filled-line controls by branch type"),
      ADD_STAT(pdipPrefetchBranchMispredictsByCause,
               statistics::units::Count::get(),
               "Mispredicted PDIP-filled-line controls by cause"),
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
    static const char *refillLatencyNames[] = {
        "NoEvidence", "Cycles0To10", "Cycles11To20", "Cycles21To50",
        "Cycles51To100", "Cycles101Plus"
    };
    static const char *lineHistoryNames[] = {"First", "Recurrent"};
    static const char *controlRegionNames[] = {
        "BeforeFirstCall", "CallToReturn", "ReturnToNextCall", "Unknown"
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
    targetAddressOverflowVaWidths.init(65);
    for (unsigned i = 0; i < 65; ++i)
        targetAddressOverflowVaWidths.subname(i, "Bits" + std::to_string(i));
    targetAddressOverflowVaWidths.flags(statistics::total);
    targetAddressOverflowRawVaWidths.init(65);
    for (unsigned i = 0; i < 65; ++i)
        targetAddressOverflowRawVaWidths.subname(i, "Bits" + std::to_string(i));
    targetAddressOverflowRawVaWidths.flags(statistics::total);
    static const char *overflowDirectionNames[] = {
        "LowToLow", "LowToHigh", "HighToLow", "HighToHigh"
    };
    targetAddressOverflowVaDirections.init(4);
    for (unsigned i = 0; i < 4; ++i)
        targetAddressOverflowVaDirections.subname(i, overflowDirectionNames[i]);
    targetAddressOverflowVaDirections.flags(statistics::total);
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
    bufferedTriggerLeadCycles.init(1);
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
    fecEventsByTriggerBranchType.init(enums::Num_BranchType).flags(total | pdf);
    decodeStallCyclesByTriggerBranchType.init(
        enums::Num_BranchType).flags(total | pdf);
    decodeStallCyclesByCauseAndBranchType.init(
        n * enums::Num_BranchType).flags(total | pdf);
    decodeStallCyclesByRefillLatency.init(
        static_cast<int>(RefillLatencyBucket::NumBuckets)).flags(total | pdf);
    fecEventsByLineHistory.init(
        static_cast<int>(LineHistoryClass::NumClasses)).flags(total | pdf);
    decodeStallCyclesByLineHistory.init(
        static_cast<int>(LineHistoryClass::NumClasses)).flags(total | pdf);
    fecEventsByControlRegion.init(
        static_cast<int>(ControlRegion::NumRegions)).flags(total | pdf);
    decodeStallCyclesByControlRegion.init(
        static_cast<int>(ControlRegion::NumRegions)).flags(total | pdf);
    committedInstructionsByControlRegion.init(
        static_cast<int>(ControlRegion::NumRegions)).flags(total | pdf);
    constexpr int d = static_cast<int>(BtbMissDistanceBucket::NumBuckets);
    btbMissToFecDistance.init(d).flags(total | pdf);
    btbMissToHighCostFecDistance.init(d).flags(total | pdf);
    btbMissToHighCostIqEmptyFecDistance.init(d).flags(total | pdf);
    constexpr int o = 5;
    pdipPrefetchFillsByOffset.init(o).flags(total | pdf);
    pdipPrefetchBranchCommitsByOffset.init(o).flags(total | pdf);
    pdipPrefetchBranchMispredictsByOffset.init(o).flags(total | pdf);
    pdipPrefetchBranchMispredictsByBranchType.init(
        enums::Num_BranchType).flags(total | pdf);
    pdipPrefetchBranchMispredictsByCause.init(n).flags(total | pdf);
    btbMissesOnPrefetchedLineOffset.init(o).flags(total | pdf);
    btbMissTriggeredPdipFillsByOffset.init(o).flags(total | pdf);
    btbMissesOnBtbMissTriggeredPdipLinesByOffset.init(o).flags(total | pdf);
    constexpr int b = enums::Num_BranchType;
    btbMissesOnBtbMissTriggeredPdipLinesByBranchType.init(b).flags(total | pdf);
    for (int i = 0; i < n; ++i) {
        fecLinesByCause.subname(i, causeNames[i]);
        highCostFecsByCause.subname(i, causeNames[i]);
        highCostIqEmptyFecsByCause.subname(i, causeNames[i]);
        decodeStallCyclesByCause.subname(i, causeNames[i]);
    }
    for (int i = 0; i < enums::Num_BranchType; ++i) {
        fecEventsByTriggerBranchType.subname(
            i, enums::BranchTypeStrings[i]);
        decodeStallCyclesByTriggerBranchType.subname(
            i, enums::BranchTypeStrings[i]);
    }
    for (int cause = 0; cause < n; ++cause) {
        for (int branch = 0; branch < enums::Num_BranchType; ++branch) {
            decodeStallCyclesByCauseAndBranchType.subname(
                cause * enums::Num_BranchType + branch,
                std::string(causeNames[cause]) + "_" +
                    enums::BranchTypeStrings[branch]);
        }
    }
    for (int i = 0; i < static_cast<int>(RefillLatencyBucket::NumBuckets);
         ++i) {
        decodeStallCyclesByRefillLatency.subname(i, refillLatencyNames[i]);
    }
    for (int i = 0; i < static_cast<int>(LineHistoryClass::NumClasses); ++i) {
        fecEventsByLineHistory.subname(i, lineHistoryNames[i]);
        decodeStallCyclesByLineHistory.subname(i, lineHistoryNames[i]);
    }
    for (int i = 0; i < static_cast<int>(ControlRegion::NumRegions); ++i) {
        fecEventsByControlRegion.subname(i, controlRegionNames[i]);
        decodeStallCyclesByControlRegion.subname(i, controlRegionNames[i]);
        committedInstructionsByControlRegion.subname(i, controlRegionNames[i]);
    }
    for (int i = 0; i < d; ++i) {
        btbMissToFecDistance.subname(i, distanceNames[i]);
        btbMissToHighCostFecDistance.subname(i, distanceNames[i]);
        btbMissToHighCostIqEmptyFecDistance.subname(i, distanceNames[i]);
    }
    for (int i = 0; i < o; ++i) {
        pdipPrefetchFillsByOffset.subname(i, targetOffsetNames[i]);
        pdipPrefetchBranchCommitsByOffset.subname(i, targetOffsetNames[i]);
        pdipPrefetchBranchMispredictsByOffset.subname(i, targetOffsetNames[i]);
        btbMissesOnPrefetchedLineOffset.subname(i, targetOffsetNames[i]);
        btbMissTriggeredPdipFillsByOffset.subname(i, targetOffsetNames[i]);
        btbMissesOnBtbMissTriggeredPdipLinesByOffset.subname(i,
                                                              targetOffsetNames[i]);
    }
    for (int i = 0; i < b; ++i) {
        btbMissesOnBtbMissTriggeredPdipLinesByBranchType.subname(
            i, enums::BranchTypeStrings[i]);
    }
    for (int i = 0; i < enums::Num_BranchType; ++i)
        pdipPrefetchBranchMispredictsByBranchType.subname(
            i, enums::BranchTypeStrings[i]);
    for (int i = 0; i < n; ++i)
        pdipPrefetchBranchMispredictsByCause.subname(i, causeNames[i]);
}

} // namespace prefetch
} // namespace gem5
