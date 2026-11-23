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


void
PriorityDirectedPrefetcher::debugCallFrameOpen(ThreadID tid,
                                                const CallFrame &frame)
{
    if (!debugDb || branchEventsOnly || sampledPairsOnly || !monitorOnly)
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
    if (!debugDb || branchEventsOnly || sampledPairsOnly || !monitorOnly)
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
    if (!debugDb || sampledPairsOnly || !inst || !inst->pdipPrefetchAtFetch)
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
    if (sampledPairsOnly) {
        const char *schema =
            "PRAGMA journal_mode=WAL;PRAGMA synchronous=OFF;"
            "CREATE TABLE IF NOT EXISTS sampled_trigger_targets("
            "id INTEGER PRIMARY KEY,tick INTEGER NOT NULL,"
            "tid INTEGER NOT NULL,trigger_addr INTEGER NOT NULL,"
            "target_addr INTEGER NOT NULL);";
        fatal_if(sqlite3_exec(debugDb, schema, nullptr, nullptr, nullptr) !=
                     SQLITE_OK,
                 "Cannot create PDIP sampled-pairs table: %s",
                 sqlite3_errmsg(debugDb));
        return;
    }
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
PriorityDirectedPrefetcher::recordSampledPair(
    ThreadID tid, Addr trigger, Addr target)
{
    panic_if(!sampledPairsOnly || !debugDb,
             "PDIP sampled pair recorded outside its SQL mode");
    char *sql = sqlite3_mprintf(
        "INSERT INTO sampled_trigger_targets(tick,tid,trigger_addr,target_addr) "
        "VALUES(%llu,%d,%lld,%lld);",
        (unsigned long long)curTick(), int(tid),
        (long long)trigger, (long long)target);
    const int rc = sqlite3_exec(debugDb, sql, nullptr, nullptr, nullptr);
    sqlite3_free(sql);
    fatal_if(rc != SQLITE_OK, "PDIP sampled pair insert failed: %s",
             sqlite3_errmsg(debugDb));
}

void
PriorityDirectedPrefetcher::debugTriggerEvent(const char *action, Addr trigger)
{
    if (!debugDb || branchEventsOnly || sampledPairsOnly)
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
    if (!debugDb || branchEventsOnly || sampledPairsOnly)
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
    if (!debugDb || branchEventsOnly || sampledPairsOnly)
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
    overflowExtraUsefulAtReset = overflowExtraTable.usefulSum();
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
    if (debugDb && sampledPairsOnly) {
        fatal_if(sqlite3_exec(debugDb, "DELETE FROM sampled_trigger_targets;",
                     nullptr, nullptr, nullptr) != SQLITE_OK,
                 "PDIP sampled pair reset failed: %s", sqlite3_errmsg(debugDb));
    } else if (debugDb && branchEventsOnly) {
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
    stats.overflowExtraFeedbackVersion = 2;
    stats.overflowExtraReplacementVersion =
        overflowExtraTable.usesUseful2() ? 1 : 2;
    stats.overflowExtraInitialUseful = overflowExtraTable.initialUseful();
    stats.overflowExtraCapacityAtDump = overflowExtraTable.getCapacity();
    stats.overflowExtraEntriesAtDump = overflowExtraTable.size();
    stats.overflowExtraUsefulAtReset = overflowExtraUsefulAtReset;
    stats.overflowExtraUsefulAtDump = overflowExtraTable.usefulSum();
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
                const unsigned capacity = sharedBaseTargetEncoding ?
                    entry.targets.size() : targetCapacity(entry.targetEncodingBits);
                panic_if(sharedBaseTargetEncoding &&
                    !sharedTargetsFit(entry.targets, targetEncodingPayloadBits,
                        targetMaskBits, targetEncodingConfidenceBits),
                    "PDIP live shared-base row exceeds its payload");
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


PriorityDirectedPrefetcher::ControlContext
PriorityDirectedPrefetcher::controlContext(ThreadID tid) const
{
    if (tid == InvalidThreadID || tid >= o3::MaxThreads)
        return ControlContext{};
    return controlContexts[tid];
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
PriorityDirectedPrefetcher::recordFinalizedFec(
    const FTQState &state, const MissState &miss, size_t cause,
    LineHistoryClass line_history_class, const ControlContext &event_control)
{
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
}

void
PriorityDirectedPrefetcher::recordTrainingReinsertion(
    Addr trigger, Addr target, Addr physical)
{
    if (auto it = replacementShadow.find(trigger);
        it != replacementShadow.end() && !it->second.reinserted) {
        it->second.reinserted = true;
        const uint64_t gap = fecEpochIndex - it->second.epoch;
        stats.replacementVictimsReinserted++;
        stats.admissionVictimReinsertGap[lifetimeGapBucket(gap)]++;
        debugActiveLifecycleEvent("reinsert", trigger, target, physical,
                                 false, true, false, false, false, false,
                                 false, false, true);
    }
}

void
PriorityDirectedPrefetcher::recordTrainingReplacement(
    const Entry &victim, Addr target, Addr physical)
{
    stats.tableReplacements++;
    if (victim.valid) {
        debugTriggerEvent("trigger_replace", victim.trigger);
        ReplacementVictim record;
        record.epoch = fecEpochIndex;
        record.eventCount = victim.eventCount;
        record.targetCount = victim.targets.size();
        replacementShadow[victim.trigger] = record;
        stats.replacementVictimsTotal++;
        if (record.eventCount <= 4)
            stats.replacementVictimsOneToFourEvents++;
        else if (record.eventCount <= 16)
            stats.replacementVictimsFiveToSixteenEvents++;
        else
            stats.replacementVictimsSeventeenPlusEvents++;
        debugActiveLifecycleEvent("replacement", victim.trigger, target,
                                 physical, false, false, false, false,
                                 false, false, true);
    }
    if (auto pending = admissionPendingFirstLookup.find(victim.trigger);
        pending != admissionPendingFirstLookup.end()) {
        const uint64_t gap = fecEpochIndex - pending->second;
        stats.admissionEvictedBeforeFirstLookup++;
        stats.admissionInsertionToEvictionGap[lifetimeGapBucket(gap)]++;
        admissionPendingFirstLookup.erase(pending);
        debugActiveLifecycleEvent("evicted_before_lookup", victim.trigger,
                                 target, physical, false, false, false,
                                 false, false, true);
    }
    if (insertionShadow.erase(victim.trigger))
        stats.replacementDeadInsertions++;
}

void
PriorityDirectedPrefetcher::recordTrainingAllocation(
    Addr trigger, Addr target, Addr physical, bool selected)
{
    stats.tableInsertions++;
    insertionShadow[trigger] = fecEpochIndex;
    admissionPendingFirstLookup[trigger] = fecEpochIndex;
    debugActiveLifecycleEvent("row_allocate", trigger, target, physical,
                             selected, true, true);
}

void
PriorityDirectedPrefetcher::recordTrainingTarget(
    const Entry &entry, Addr trigger, Addr target, Addr physical, bool inserted)
{
    recordGlobalTargetState(entry);
    if (inserted) {
        debugActiveLifecycleEvent("target_insert", trigger, target, physical,
                                 true, true, false, true);
    } else {
        debugActiveLifecycleEvent("target_update", trigger, target, physical,
                                 true, true, false, false, true);
    }
    debugActiveLifecycleEvent("train_accept", trigger, target, physical,
                             true, true);
}

void
PriorityDirectedPrefetcher::recordLookupReuse(Addr trigger)
{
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
}

PriorityDirectedPrefetcher::EntryMeasurementPtr
PriorityDirectedPrefetcher::recordEntryLookup(Entry &entry, Addr trigger)
{
    if (!entry.measurement ||
        entry.measurement->statsEpoch != tableEntryStatsEpoch)
        entry.measurement = createEntryMeasurement();
    if (sourceVirtualization) {
        entry.measurement->metadataKey = entry.metadataKey;
        entry.measurement->generation = entry.generation;
    }
    if (!entry.measurement->used) {
        entry.measurement->used = true;
        stats.tableEntryGenerationsUsed++;
    }
    const auto entry_measurement = entry.measurement;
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
        stats.admissionConfirmationToFirstLookupGap[lifetimeGapBucket(gap)]++;
        admissionPendingFirstLookup.erase(pending);
    }
    if (insertionShadow.erase(trigger))
        stats.replacementUsefulInsertions++;
    stats.predictorHits++;
    return entry_measurement;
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
    if (!debugDb || branchEventsOnly || sampledPairsOnly)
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


PriorityDirectedPrefetcher::LineHistoryClass
PriorityDirectedPrefetcher::prepareFecObservation(MissState &miss)
{
    miss.coarse.lineRequest = miss.request;
    const Addr physical_line = blockAddress(miss.address);
    const auto line_history = fecLineHistory.find(physical_line);
    const auto line_history_class = line_history == fecLineHistory.end() ||
        line_history->second.fecEvents == 0 ?
        LineHistoryClass::First : LineHistoryClass::Recurrent;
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
    return line_history_class;
}

void
PriorityDirectedPrefetcher::recordFecEvent(
    const FTQState &state, const MissState &miss,
    LineHistoryClass line_history_class, Addr trigger, bool valid_trigger,
    bool training_eligible, bool sampled, bool trained)
{
    const auto cause = static_cast<size_t>(state.cause);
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
}

void
PriorityDirectedPrefetcher::recordHighCostFec(
    const FTQState &state, const MissState &miss)
{
    const auto cause = static_cast<size_t>(state.cause);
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
}

void
PriorityDirectedPrefetcher::recordBtbTargetMiss(const o3::DynInstPtr &inst)
{
    const ThreadID tid = inst->threadNumber;
    auto &target_fetches = pendingBtbTargetFetches[tid];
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

void
PriorityDirectedPrefetcher::recordObservedRedirect(
    const std::pair<o3::DynInstPtr, Addr> &redirect)
{
    const auto &inst = redirect.first;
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
PriorityDirectedPrefetcher::recordPrefetchedBranchCommit(
    const o3::DynInstPtr &inst)
{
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
}

void
PriorityDirectedPrefetcher::notifyFetch(const o3::DynInstPtr &inst)
{
    if (!enabled || !inst)
        return;
    recordOverflowExtraFetch(inst);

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

PdipStats::PdipStats(statistics::Group *parent)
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
               "Repeated sampled HBE overflow pairs; only original policy refreshes LRU"),
      ADD_STAT(overflowExtraEvicted, statistics::units::Count::get(),
               "L1 HBE extra victims replaced: LRU in original, zero-useful in useful2"),
      ADD_STAT(overflowExtraDeferred, statistics::units::Count::get(),
               "Admissions deferred after one pass found no initially zero-useful victim"),
      ADD_STAT(overflowExtraAged, statistics::units::Count::get(),
               "Positive useful counters decremented while scanning replacement victims"),
      ADD_STAT(overflowExtraSelectedTouches, statistics::units::Count::get(),
               "Resident extra pair generations touched in LRU on cache prefetch acceptance"),
      ADD_STAT(overflowExtraIssuedRequests, statistics::units::Count::get(),
               "Extra prefetch requests accepted by cache into a new MSHR"),
      ADD_STAT(overflowExtraIssuedStale, statistics::units::Count::get(),
               "Accepted extra requests whose original pair generation is no longer resident"),
      ADD_STAT(overflowExtraReplacementVersion, statistics::units::Count::get(),
               "Replacement semantics: 1=useful2 acceptance-only LRU, 2=original training/lookup LRU"),
      ADD_STAT(overflowExtraInitialUseful, statistics::units::Count::get(),
               "Useful counter assigned to newly inserted extra pairs"),
      ADD_STAT(overflowExtraFetchMatches, statistics::units::Count::get(),
               "First Fetch uses attributed to timely extra-issued prefetch requests"),
      ADD_STAT(overflowExtraUsefulIncrements, statistics::units::Count::get(),
               "Attributed timely extra prefetch rewards below two-bit saturation"),
      ADD_STAT(overflowExtraUsefulSaturated, statistics::units::Count::get(),
               "Attributed extra prefetch rewards already at useful saturation three"),
      ADD_STAT(overflowExtraFeedbackVersion, statistics::units::Count::get(),
               "Extra useful feedback semantics: 2=request-attributed timely first Fetch use"),
      ADD_STAT(overflowExtraUsefulStale, statistics::units::Count::get(),
               "Attributed extra prefetch rewards rejected after pair generation changed"),
      ADD_STAT(overflowExtraUsefulAtReset, statistics::units::Count::get(),
               "Sum of extra-table useful counters at interval reset"),
      ADD_STAT(overflowExtraUsefulAtDump, statistics::units::Count::get(),
               "Sum of extra-table useful counters at stats dump"),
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
               "Live encoded rows by delta capacity or shared-base stored target count (1/2/3/4)"),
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
      ADD_STAT(decodeEmptyMatchedCycles, statistics::units::Cycle::get(),
               "L cycles associated with a tracked demand miss before path confirmation"),
      ADD_STAT(decodeEmptyUnmatchedCycles, statistics::units::Cycle::get(),
               "L cycles without a tracked demand miss, including hits/unassociated requests"),
      ADD_STAT(fecDecodeEmptyCycles, statistics::units::Cycle::get(),
               "F: L cycles belonging to correct-path finalized FEC misses; before training filters"),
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
      ADD_STAT(samplePairCandidates, statistics::units::Count::get(),
               "Eligible non-self buffered VA pairs before fixed-probability sampling"),
      ADD_STAT(samplePairSelected, statistics::units::Count::get(),
               "Sampled buffered VA pairs written once to sampled_trigger_targets"),
      ADD_STAT(samplePairRejected, statistics::units::Count::get(),
               "Buffered VA pair candidates rejected by sampling"),
      ADD_STAT(samplePairSelfLines, statistics::units::Count::get(),
               "Eligible buffered pairs excluded because source and target share a line"),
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
    using TriggerCause = PriorityDirectedPrefetcher::TriggerCause;
    using RefillLatencyBucket = PriorityDirectedPrefetcher::RefillLatencyBucket;
    using LineHistoryClass = PriorityDirectedPrefetcher::LineHistoryClass;
    using ControlRegion = PriorityDirectedPrefetcher::ControlRegion;
    using BtbMissDistanceBucket = PriorityDirectedPrefetcher::BtbMissDistanceBucket;
    constexpr auto AdmissionCountBuckets = PriorityDirectedPrefetcher::AdmissionCountBuckets;
    constexpr auto AdmissionGapBuckets = PriorityDirectedPrefetcher::AdmissionGapBuckets;
    constexpr auto LifetimeGapBuckets = PriorityDirectedPrefetcher::LifetimeGapBuckets;
    constexpr auto AdmissionOutcomeBuckets = PriorityDirectedPrefetcher::AdmissionOutcomeBuckets;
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


PdipVirtualStats::PdipVirtualStats(statistics::Group *p)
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


} // namespace prefetch
} // namespace gem5
