#include "mem/cache/prefetch/fec_line_monitor.hh"

#include <sqlite3.h>

#include "base/logging.hh"
#include "sim/cur_tick.hh"

namespace gem5::prefetch
{
namespace {
void bind(sqlite3_stmt *s, int i, uint64_t v)
{
    sqlite3_bind_int64(s, i, static_cast<sqlite3_int64>(v));
}
void bindPosition(sqlite3_stmt *s, int offset, const FecWindowPosition &p)
{
    bind(s, offset++, p.visit);
    bind(s, offset++, p.globalId);
    bind(s, offset++, p.localId);
    bind(s, offset++, p.globalPosition);
    bind(s, offset++, p.localPosition);
    bind(s, offset++, p.globalKind);
    bind(s, offset++, p.globalPrediction);
    bind(s, offset, p.localPrediction);
}
} // anonymous namespace

void FecLineMonitor::execute(const char *sql)
{
    fatal_if(sqlite3_exec(db, sql, nullptr, nullptr, nullptr) != SQLITE_OK,
             "Line-window SQL failed: %s", sqlite3_errmsg(db));
}
void FecLineMonitor::step(sqlite3_stmt *s)
{
    fatal_if(sqlite3_step(s) != SQLITE_DONE,
             "Line-window statement failed: %s", sqlite3_errmsg(db));
    sqlite3_reset(s);
    sqlite3_clear_bindings(s);
}

FecLineMonitor::FecLineMonitor(sqlite3 *database, unsigned block_size)
    : db(database), blockSize(block_size)
{
    execute(
        "CREATE TABLE IF NOT EXISTS line_window_metadata(key TEXT PRIMARY KEY,value TEXT);"
        "INSERT OR REPLACE INTO line_window_metadata VALUES('schema_version','4'),"
        "('nmax','32'),('distance','dynamic_correct_path_byte_line_segments'),"
        "('miss_lifetime','request_owned_independent_of_FTQ'),"
        "('continuity','actual_next_macro_PC; discontinuity unknown until explicit control'),"
        "('target_source','executed_successor_checked_against_next_correct_path_macro'),"
        "('reuse_distance','distinct_physical_lines_in_all_actual_L1I_demand_requests');"
        "CREATE TABLE IF NOT EXISTS line_window_controls("
        "id INTEGER PRIMARY KEY,thread_id INTEGER,seq_num INTEGER,kind INTEGER,"
        "prediction INTEGER,pc INTEGER,target INTEGER,fetch_tick INTEGER,"
        "confirm_tick INTEGER,lines INTEGER DEFAULT 0,close_reason TEXT DEFAULT 'open',"
        "observed_target INTEGER DEFAULT -1,observed_target_line INTEGER DEFAULT -1,"
        "observed_physical_line INTEGER DEFAULT -1,target_observed_tick INTEGER DEFAULT -1,"
        "target_matched INTEGER DEFAULT -1,path_epoch INTEGER);"
        "CREATE TABLE IF NOT EXISTS line_window_discontinuities("
        "thread_id INTEGER,path_epoch INTEGER,tick INTEGER,reason TEXT,"
        "expected_pc INTEGER,observed_pc INTEGER);"
        "CREATE TABLE IF NOT EXISTS line_window_cross_line_sources("
        "thread_id INTEGER,macro_id INTEGER,macro_pc INTEGER,confirm_tick INTEGER,"
        "first_request_id INTEGER,second_request_id INTEGER,"
        "first_virtual_line INTEGER,second_virtual_line INTEGER,"
        "first_physical_line INTEGER,second_physical_line INTEGER,"
        "PRIMARY KEY(thread_id,macro_id));"
        "CREATE TABLE IF NOT EXISTS line_window_counts("
        "global_kind INTEGER,global_prediction INTEGER,local_prediction INTEGER,"
        "global_pos INTEGER,local_pos INTEGER,visits INTEGER,requests INTEGER,"
        "hits INTEGER,misses INTEGER,buffer_reuse INTEGER,unknown INTEGER,boundary INTEGER,association_known INTEGER);"
        "CREATE TABLE IF NOT EXISTS line_window_lines(physical_line INTEGER PRIMARY KEY,"
        "visits INTEGER,requests INTEGER,hits INTEGER,misses INTEGER,fills INTEGER,"
        "evictions INTEGER,invalidations INTEGER);"
        "CREATE TABLE IF NOT EXISTS line_window_requests(request_id INTEGER PRIMARY KEY,"
        "physical_line INTEGER,virtual_line INTEGER,access_tick INTEGER,"
        "previous_demand_tick INTEGER,resident_uses_before_access INTEGER,reuse_distance INTEGER,residency_state INTEGER,"
        "refill_tick INTEGER DEFAULT -1,fill_id INTEGER DEFAULT 0,"
        "confirm_tick INTEGER DEFAULT -1,line_visit_id INTEGER DEFAULT 0,"
        "global_id INTEGER DEFAULT 0,local_id INTEGER DEFAULT 0,"
        "global_pos INTEGER DEFAULT 0,local_pos INTEGER DEFAULT 0,"
        "global_kind INTEGER DEFAULT 0,global_prediction INTEGER DEFAULT 0,"
        "local_prediction INTEGER DEFAULT 0,access_in_roi INTEGER DEFAULT 1,"
        "retire_tick INTEGER DEFAULT -1,observed_stall_cycles INTEGER DEFAULT 0,"
        "first_observed_stall_tick INTEGER DEFAULT -1,last_observed_stall_tick INTEGER DEFAULT -1,"
        "canonical_stall_cycles INTEGER DEFAULT -1,association_known INTEGER DEFAULT 1);"
        "CREATE TABLE IF NOT EXISTS line_window_fec_events(fec_event_id INTEGER PRIMARY KEY,"
        "request_id INTEGER,line_visit_id INTEGER,global_id INTEGER,local_id INTEGER,"
        "global_pos INTEGER,local_pos INTEGER,global_kind INTEGER,global_prediction INTEGER,"
        "local_prediction INTEGER,association_known INTEGER,physical_line INTEGER,"
        "previous_demand_tick INTEGER,resident_uses_before_access INTEGER,reuse_distance INTEGER,"
        "request_access_tick INTEGER,request_refill_tick INTEGER,response_tick INTEGER,fill_id INTEGER);"
    );
    char *sql = sqlite3_mprintf("INSERT OR REPLACE INTO line_window_metadata VALUES('block_size','%u');", blockSize);
    execute(sql);
    sqlite3_free(sql);
    auto prepare = [this](const char *sql, sqlite3_stmt **s) {
        fatal_if(sqlite3_prepare_v2(db, sql, -1, s, nullptr) != SQLITE_OK,
                 "Cannot prepare line-window SQL: %s", sqlite3_errmsg(db));
    };
    prepare("INSERT INTO line_window_requests(request_id,physical_line,virtual_line,"
            "access_tick,previous_demand_tick,resident_uses_before_access,reuse_distance,residency_state)"
            " VALUES(?,?,?,?,?,?,?,?)", &insertMiss);
    prepare("UPDATE line_window_requests SET confirm_tick=?,line_visit_id=?,global_id=?,local_id=?,"
            "global_pos=?,local_pos=?,global_kind=?,global_prediction=?,local_prediction=?,association_known=?"
            " WHERE request_id=?", &confirmMiss);
    prepare("UPDATE line_window_requests SET refill_tick=?,fill_id=? WHERE request_id=?", &refillMiss);
    prepare("INSERT INTO line_window_fec_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", &insertFec);
    prepare("UPDATE line_window_requests SET retire_tick=?,observed_stall_cycles=?,"
            "first_observed_stall_tick=?,last_observed_stall_tick=?,canonical_stall_cycles=?"
            " WHERE request_id=?", &retireMiss);
}

FecLineMonitor::~FecLineMonitor()
{
    for (auto *s : {insertMiss, confirmMiss, refillMiss, insertFec, retireMiss})
        sqlite3_finalize(s);
}

void FecLineMonitor::access(const RequestPtr &req, bool miss)
{
    auto e = req->getExtension<FecLineEvidence>();
    if (!e || e->observed || !req->hasPaddr() || !req->hasVaddr())
        return;
    e->observed = true;
    e->miss = miss;
    e->access = curTick();
    const Addr line = block(req->getPaddr());
    auto &h = lines[line];
    e->previousDemand = h.lastDemand;
    e->usesBeforeAccess = h.residentUses;
    e->reuseDistance = reuse.access(line);
    e->residencyState = h.lastFill == MaxTick ? 1 :
        h.lastRemoval != MaxTick && h.lastRemoval >= h.lastFill ?
            (h.wasEviction ? 2 : 3) : 0;
    h.lastDemand = curTick();
    ++h.requests;
    if (miss) {
        ++h.misses;
        bind(insertMiss, 1, e->requestId);
        bind(insertMiss, 2, line);
        bind(insertMiss, 3, block(req->getVaddr()));
        bind(insertMiss, 4, e->access);
        bind(insertMiss, 5, e->previousDemand);
        bind(insertMiss, 6, e->usesBeforeAccess);
        bind(insertMiss, 7, e->reuseDistance);
        bind(insertMiss, 8, e->residencyState);
        step(insertMiss);
    } else {
        ++h.hits;
        ++h.residentUses;
    }
}

void FecLineMonitor::fill(Addr line)
{
    auto &h = lines[block(line)];
    ++h.fills;
    h.residentUses = 0;
    h.lastFill = curTick();
    ++nextFill;
}

void FecLineMonitor::refill(const RequestPtr &req)
{
    auto e = req->getExtension<FecLineEvidence>();
    if (!e || !e->observed || !e->miss || e->refill != MaxTick)
        return;
    e->refill = curTick();
    e->fillId = nextFill;
    ++lines[block(req->getPaddr())].residentUses;
    bind(refillMiss, 1, e->refill);
    bind(refillMiss, 2, e->fillId);
    bind(refillMiss, 3, e->requestId);
    step(refillMiss);
}

void FecLineMonitor::removal(Addr line, bool eviction)
{
    auto &h = lines[block(line)];
    h.lastRemoval = curTick();
    h.wasEviction = eviction;
    if (eviction) ++h.evictions;
    else ++h.invalidations;
}

void FecLineMonitor::stall(const RequestPtr &req)
{
    auto e = req ? req->getExtension<FecLineEvidence>() : nullptr;
    if (!e || !e->observed || !e->miss) return;
    if (e->stallEpoch != roiStart) {
        e->stallEpoch = roiStart;
        e->observedDecodeStallCycles = 0;
        e->firstObservedStall = e->lastObservedStall = MaxTick;
    }
    if (!e->observedDecodeStallCycles) e->firstObservedStall = curTick();
    ++e->observedDecodeStallCycles;
    e->lastObservedStall = curTick();
}

void FecLineMonitor::retire(const RequestPtr &req, uint64_t canonical_cycles)
{
    auto e = req->getExtension<FecLineEvidence>();
    fatal_if(!e || !e->confirmed || !e->miss || e->retirementRecorded,
             "Invalid/duplicate request-owned miss retirement");
    const uint64_t observed = e->stallEpoch == roiStart ?
        e->observedDecodeStallCycles : 0;
    fatal_if(observed != canonical_cycles,
             "Independent request stall counter disagrees with canonical miss");
    e->retirementRecorded = true;
    // Requests spanning warmup/ROI remain visible, but do not enter the ROI
    // access denominator. Their stall counters were reset independently.
    if (e->access < roiStart) {
        bind(insertMiss, 1, e->requestId);
        bind(insertMiss, 2, block(req->getPaddr()));
        bind(insertMiss, 3, block(req->getVaddr()));
        bind(insertMiss, 4, e->access);
        bind(insertMiss, 5, e->previousDemand);
        bind(insertMiss, 6, e->usesBeforeAccess);
        bind(insertMiss, 7, e->reuseDistance);
        bind(insertMiss, 8, e->residencyState);
        step(insertMiss);
        char *sql = sqlite3_mprintf("UPDATE line_window_requests SET access_in_roi=0,"
            "refill_tick=%lld,fill_id=%llu WHERE request_id=%llu;",
            (long long)e->refill, (unsigned long long)e->fillId,
            (unsigned long long)e->requestId);
        execute(sql);
        sqlite3_free(sql);
        bind(confirmMiss, 1, e->confirmation);
        bindPosition(confirmMiss, 2, e->position);
        bind(confirmMiss, 10, e->position.associationKnown);
        bind(confirmMiss, 11, e->requestId);
        step(confirmMiss);
    }
    bind(retireMiss, 1, curTick());
    bind(retireMiss, 2, observed);
    bind(retireMiss, 3, observed ? e->firstObservedStall : MaxTick);
    bind(retireMiss, 4, observed ? e->lastObservedStall : MaxTick);
    bind(retireMiss, 5, canonical_cycles);
    bind(retireMiss, 6, e->requestId);
    step(retireMiss);
}

void FecLineMonitor::closeAnchor(const FecControlWindow::Anchor &a, const char *reason)
{
    if (!a.id) return;
    char *sql = sqlite3_mprintf("UPDATE line_window_controls SET lines=%u,close_reason='%q' WHERE id=%llu;",
        a.lines, reason, (unsigned long long)a.id);
    execute(sql);
    sqlite3_free(sql);
}

void FecLineMonitor::discontinuity(ThreadID tid, const char *reason,
                                 Addr expected, Addr observed)
{
    auto &w = windows[tid];
    closeAnchor(w.global, reason);
    closeAnchor(w.local, reason);
    w.discontinuity();
    ++pathEpoch[tid];
    char *sql = sqlite3_mprintf("INSERT INTO line_window_discontinuities VALUES("
        "%u,%llu,%llu,'%q',%lld,%lld);", tid,
        (unsigned long long)pathEpoch[tid], (unsigned long long)curTick(), reason,
        (long long)expected, (long long)observed);
    execute(sql);
    sqlite3_free(sql);
}

void FecLineMonitor::confirm(const o3::DynInstPtr &inst)
{
    const ThreadID tid = inst->threadNumber;
    if (tid >= o3::MaxThreads) return;
    auto &w = windows[tid];
    // All micro-ops share the fetched macro-instruction's byte requests.
    if (inst->fecFetchMacroId != lastMacro[tid] || !inst->fecFetchMacroId) {
        const Addr macro_pc = inst->pcState().instAddr();
        const bool continuous = w.contiguous(macro_pc);
        // An interrupt/fault can redirect execution without a committed CFI.
        // Compare actual macro PCs, before associating any fetched byte line.
        if (!continuous)
            discontinuity(tid, "async_or_fault_discontinuity", w.expectedPC,
                          macro_pc);
        if (pendingTarget[tid]) {
            const auto &source = inst->fecFetchRequests[0];
            const bool source_known = source && source->hasVaddr() &&
                source->hasPaddr() && block(source->getVaddr()) == block(macro_pc);
            char *sql = sqlite3_mprintf("UPDATE line_window_controls SET "
                "observed_target=%lld,observed_target_line=%lld,observed_physical_line=%lld,"
                "target_observed_tick=%llu,target_matched=%d WHERE id=%llu;",
                (long long)macro_pc, (long long)(source_known ? block(source->getVaddr()) : MaxAddr),
                (long long)(source_known ? block(source->getPaddr()) : MaxAddr),
                (unsigned long long)curTick(), continuous ? 1 : 0,
                (unsigned long long)pendingTarget[tid]);
            execute(sql);
            sqlite3_free(sql);
            pendingTarget[tid] = 0;
        }
        lastMacro[tid] = inst->fecFetchMacroId;
        for (const auto &req : inst->fecFetchRequests) {
            if (!req || !req->hasPaddr() || !req->hasVaddr()) continue;
            auto e = req->getExtension<FecLineEvidence>();
            if (!e) continue;
            FecWindowPosition p;
            bool fresh = w.visit(block(req->getVaddr()), block(req->getPaddr()), p);
            const bool boundary = firstAfterReset[tid];
            firstAfterReset[tid] = false;
            auto &c = counts[{p.globalKind, p.globalPrediction, p.localPrediction,
                              p.globalPosition, p.localPosition, p.associationKnown}];
            if (fresh || boundary) {
                ++c.visits;
                ++lines[block(req->getPaddr())].visits;
                if (boundary) ++c.boundary;
                if (e->confirmed) ++c.bufferReuse;
                if (!e->observed || !p.associationKnown) ++c.unknown;
            }
            if (!e->confirmed) {
                e->confirmed = true;
                e->confirmation = curTick();
                e->position = p;
                // Warmup requests reused after reset are not new ROI accesses.
                if (e->observed && e->access >= roiStart) {
                    ++c.requests;
                    if (e->miss) ++c.misses; else ++c.hits;
                }
                if (e->observed && e->miss) {
                    bind(confirmMiss, 1, curTick());
                    bindPosition(confirmMiss, 2, p);
                    bind(confirmMiss, 10, p.associationKnown);
                    bind(confirmMiss, 11, e->requestId);
                    step(confirmMiss);
                }
            }
        }
        const auto &a = inst->fecFetchRequests[0];
        const auto &b = inst->fecFetchRequests[1];
        if (a && b && a->hasPaddr() && b->hasPaddr() &&
            a->hasVaddr() && b->hasVaddr()) {
            auto ea = a->getExtension<FecLineEvidence>();
            auto eb = b->getExtension<FecLineEvidence>();
            fatal_if(!ea || !eb || !ea->confirmed || !eb->confirmed,
                     "Missing correct-path cross-line byte source evidence");
            char *sql = sqlite3_mprintf("INSERT INTO line_window_cross_line_sources VALUES("
                "%u,%llu,%lld,%llu,%llu,%llu,%lld,%lld,%lld,%lld);", tid,
                (unsigned long long)inst->fecFetchMacroId, (long long)macro_pc,
                (unsigned long long)curTick(), (unsigned long long)ea->requestId,
                (unsigned long long)eb->requestId, (long long)block(a->getVaddr()),
                (long long)block(b->getVaddr()), (long long)block(a->getPaddr()),
                (long long)block(b->getPaddr()));
            execute(sql);
            sqlite3_free(sql);
        }
    }
    if (inst->isSyscall()) {
        pendingTarget[tid] = 0;
        discontinuity(tid, "syscall", MaxAddr, MaxAddr);
        return;
    }
    if (inst->isMicroop() && !inst->isLastMicroop()) return;
    const bool taken = inst->isControl() &&
        (!inst->isCondCtrl() || inst->pcState().branching());
    auto target = std::unique_ptr<PCStateBase>(inst->pcState().clone());
    // Execution already updated the next PC (including indirect targets).
    // branchTarget() computes a target before execution and would reapply a
    // relative displacement here. Use the same advance operation as Commit.
    inst->staticInst->advancePC(*target);
    w.expect(target->instAddr());
    // A correctly predicted not-taken branch is ordinary fall-through.
    if (!inst->isControl() ||
        (!taken && !inst->readPredTaken())) return;
    const unsigned kind = inst->isCall() ? 1 : inst->isReturn() ? 2 :
        inst->isIndirectCtrl() ? 4 : 3;
    const unsigned prediction = inst->readPredTaken() != taken ? 2 :
        inst->readPredTarg().instAddr() != target->instAddr() ? 3 : 1;
    if (kind <= 2) closeAnchor(w.global, "next_global_control");
    closeAnchor(w.local, kind <= 2 ? "next_global_control" : "next_local_control");
    const uint64_t id = ++nextControl;
    char *sql = sqlite3_mprintf("INSERT INTO line_window_controls(id,thread_id,seq_num,kind,"
        "prediction,pc,target,fetch_tick,confirm_tick,path_epoch) VALUES(%llu,%u,%llu,%u,%u,%lld,%lld,%llu,%llu,%llu);",
        (unsigned long long)id, tid, (unsigned long long)inst->seqNum, kind, prediction,
        (long long)inst->pcState().instAddr(), (long long)target->instAddr(),
        (unsigned long long)inst->fetchTick, (unsigned long long)curTick(),
        (unsigned long long)pathEpoch[tid]);
    execute(sql);
    sqlite3_free(sql);
    w.control(id, kind, prediction);
    pendingTarget[tid] = id;
}

void FecLineMonitor::fec(uint64_t eventId, const RequestPtr &req, Addr physicalLine)
{
    auto e = req ? req->getExtension<FecLineEvidence>() : nullptr;
    const bool request_known = e && e->observed && e->miss && e->confirmed &&
        req->hasPaddr() && block(req->getPaddr()) == physicalLine;
    const bool known = request_known && e->position.associationKnown;
    bind(insertFec, 1, eventId);
    bind(insertFec, 2, e ? e->requestId : 0);
    bindPosition(insertFec, 3, request_known ? e->position : FecWindowPosition{});
    bind(insertFec, 11, known);
    bind(insertFec, 12, physicalLine);
    bind(insertFec, 13, e ? e->previousDemand : MaxTick);
    bind(insertFec, 14, e ? e->usesBeforeAccess : 0);
    bind(insertFec, 15, e ? e->reuseDistance : -1);
    bind(insertFec, 16, e ? e->access : MaxTick);
    bind(insertFec, 17, e ? e->refill : MaxTick);
    bind(insertFec, 18, e ? e->response : MaxTick);
    bind(insertFec, 19, e ? e->fillId : 0);
    step(insertFec);
}

void FecLineMonitor::reset()
{
    roiStart = curTick();
    counts.clear();
    for (auto &[address, h] : lines) {
        h.visits = h.requests = h.hits = h.misses = h.fills =
            h.evictions = h.invalidations = 0;
    }
    firstAfterReset.fill(true);
    execute("DELETE FROM line_window_fec_events;DELETE FROM line_window_requests;"
            "DELETE FROM line_window_counts;DELETE FROM line_window_lines;"
            "DELETE FROM line_window_cross_line_sources;DELETE FROM line_window_discontinuities;");
    // Preserve warmup control anchors and residency/reuse history. Their
    // fetch/confirm ticks identify them as warmup context in the final DB.
    char *sql = sqlite3_mprintf("INSERT OR REPLACE INTO line_window_metadata VALUES('roi_start_tick','%llu');",
        (unsigned long long)roiStart);
    execute(sql);
    sqlite3_free(sql);
}

void FecLineMonitor::dump()
{
    execute("BEGIN;DELETE FROM line_window_counts;DELETE FROM line_window_lines;");
    for (const auto &[k, c] : counts) {
        const auto &[kind, gp, lp, g, l, known] = k;
        char *sql = sqlite3_mprintf("INSERT INTO line_window_counts VALUES(%u,%u,%u,%u,%u,%llu,%llu,%llu,%llu,%llu,%llu,%llu,%u);",
            kind, gp, lp, g, l, (unsigned long long)c.visits,
            (unsigned long long)c.requests, (unsigned long long)c.hits,
            (unsigned long long)c.misses, (unsigned long long)c.bufferReuse,
            (unsigned long long)c.unknown, (unsigned long long)c.boundary, unsigned(known));
        execute(sql);
        sqlite3_free(sql);
    }
    for (const auto &[line, h] : lines) {
        char *sql = sqlite3_mprintf("INSERT INTO line_window_lines VALUES(%lld,%llu,%llu,%llu,%llu,%llu,%llu,%llu);",
            (long long)line, (unsigned long long)h.visits, (unsigned long long)h.requests,
            (unsigned long long)h.hits, (unsigned long long)h.misses,
            (unsigned long long)h.fills, (unsigned long long)h.evictions,
            (unsigned long long)h.invalidations);
        execute(sql);
        sqlite3_free(sql);
    }
    for (auto &w : windows) {
        closeAnchor(w.global, "measurement_boundary");
        closeAnchor(w.local, "measurement_boundary");
    }
    execute("COMMIT;");
}
} // namespace gem5::prefetch
