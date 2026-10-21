// SPDX-License-Identifier: BSD-3-Clause
#include "mem/cache/prefetch/phr_stability_monitor.hh"

#include <filesystem>
#include <sqlite3.h>
#include "base/logging.hh"

namespace gem5::prefetch {
void PhrStabilityMonitor::sql(const std::string &query)
{
    fatal_if(sqlite3_exec(db, query.c_str(), nullptr, nullptr, nullptr) != SQLITE_OK,
             "PHR stability SQL failed: %s", sqlite3_errmsg(db));
}

PhrStabilityMonitor::PhrStabilityMonitor(const std::string &path,
    unsigned call_length, unsigned cond_length, Tick clock_period)
    : period(clock_period)
{
    fatal_if(!call_length || !cond_length, "PHR history lengths must be positive");
    fatal_if(std::filesystem::exists(path), "PHR database already exists: %s", path);
    fatal_if(sqlite3_open(path.c_str(), &db) != SQLITE_OK,
             "Cannot open PHR stability database: %s", path);
    for (auto &history : histories)
        history = PhrStabilityHistory(call_length, cond_length);
    sql("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;"
        "CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);"
        "INSERT INTO metadata VALUES('schema','1'),"
        "('history_stage','commit_only; sampled_before_FTQ_exit_update'),"
        "('global','DJOLT_FIFO_RETCNT_23bit_current_signature_no_distance_queue'),"
        "('local','last_N_cond_PC_direction_tokens_since_call_or_return'),"
        "('call','freeze_combine_global_after_call_and_rolling_cond_path_at_call; no_return_restore'),"
        "('scope','observed_correct_path_FEC_associations; not_prediction_accuracy');"
        "CREATE TABLE epochs(epoch INTEGER PRIMARY KEY,start_tick INTEGER);"
        "CREATE TABLE counters(epoch INTEGER PRIMARY KEY,queries INTEGER,fecs INTEGER,"
        "calls INTEGER,returns INTEGER,conds INTEGER,missing INTEGER,boundary INTEGER);"
        "CREATE TABLE fec(id INTEGER PRIMARY KEY,epoch INTEGER,tid INTEGER,domain INTEGER,"
        "ftn INTEGER,pline INTEGER,vline INTEGER,query_id INTEGER,query_epoch INTEGER,"
        "query_order INTEGER,train_order INTEGER,query_tick INTEGER,miss_tick INTEGER,"
        "refill_tick INTEGER,finalize_tick INTEGER,stall_cycles INTEGER,high_cost INTEGER,"
        "backend_stalled INTEGER,global_sig INTEGER,local_sig INTEGER,call_sig INTEGER,"
        "global_valid INTEGER,call_valid INTEGER,global_tick INTEGER,local_tick INTEGER,"
        "call_tick INTEGER,call_global INTEGER,call_cond INTEGER);"
        "CREATE INDEX fec_epoch_line ON fec(epoch,tid,domain,pline);"
        "INSERT INTO epochs VALUES(0,0);");
    sql("INSERT INTO metadata VALUES('call_length','" + std::to_string(call_length) +
        "'),('cond_length','" + std::to_string(cond_length) +
        "'),('clock_period','" + std::to_string(period) + "');");
    const char *insert = "INSERT INTO fec VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,"
                         "?,?,?,?,?,?,?,?,?,?,?,?,?,?,?);";
    fatal_if(sqlite3_prepare_v2(db, insert, -1, &fecStmt, nullptr) != SQLITE_OK,
             "Cannot prepare PHR FEC row: %s", sqlite3_errmsg(db));
    sql("BEGIN;");
}

PhrStabilityMonitor::~PhrStabilityMonitor()
{
    dump();
    sql("COMMIT;");
    sqlite3_finalize(fecStmt);
    sqlite3_close(db);
}

PhrStabilityMonitor::Snapshot
PhrStabilityMonitor::query(ThreadID tid, Tick now)
{
    fatal_if(tid >= histories.size(), "PHR query invalid thread");
    auto s = histories[tid].snapshot();
    s.id = ++nextQuery; s.epoch = epoch; s.order = ++order; s.tick = now;
    ++queries;
    return s;
}

void PhrStabilityMonitor::commit(const o3::DynInstPtr &inst, Tick now)
{
    if (!inst || inst->threadNumber >= histories.size() ||
        (inst->isMicroop() && !inst->isLastMicroop())) return;
    auto &h = histories[inst->threadNumber];
    if (inst->isSyscall()) { h.discontinuity(); return; }
    if (!inst->isControl()) return;
    const bool ret = inst->isReturn(), call = inst->isCall() && !ret;
    const bool cond = inst->isCondCtrl() && !ret && !call;
    calls += call; returns += ret; conds += cond;
    h.branch(inst->pcState().instAddr(), call, ret, cond,
             inst->isUncondCtrl() || inst->pcState().branching(), now);
}

void PhrStabilityMonitor::fec(const Snapshot &s, ThreadID tid, uint64_t ftn,
    Addr pline, Addr vline, Tick miss, Tick refill, Tick now,
    unsigned stall_cycles, bool high_cost, bool backend)
{
    ++fecs;
    missing += s.id == 0;
    boundary += s.id != 0 && s.epoch != epoch;
    int i = 0;
    for (uint64_t value : {++nextFec, epoch, uint64_t(tid), s.domain, ftn,
            uint64_t(pline), uint64_t(vline), s.id, s.epoch, s.order, ++order,
            s.tick, uint64_t(miss), uint64_t(refill), uint64_t(now),
            uint64_t(stall_cycles), uint64_t(high_cost), uint64_t(backend),
            uint64_t(s.global), uint64_t(s.local), uint64_t(s.call),
            uint64_t(s.globalValid), uint64_t(s.callValid),
            s.globalTick, s.localTick, s.callTick,
            uint64_t(s.callGlobal), uint64_t(s.callCond)})
        sqlite3_bind_int64(fecStmt, ++i, static_cast<int64_t>(value));
    fatal_if(sqlite3_step(fecStmt) != SQLITE_DONE,
             "Cannot write PHR FEC: %s", sqlite3_errmsg(db));
    sqlite3_reset(fecStmt);
    sqlite3_clear_bindings(fecStmt);
    if (fecs % 4096 == 0) { sql("COMMIT; BEGIN;"); }
}

void PhrStabilityMonitor::dump()
{
    sql("INSERT OR REPLACE INTO counters VALUES(" + std::to_string(epoch) + "," +
        std::to_string(queries) + "," + std::to_string(fecs) + "," +
        std::to_string(calls) + "," + std::to_string(returns) + "," +
        std::to_string(conds) + "," + std::to_string(missing) + "," +
        std::to_string(boundary) + "); COMMIT; BEGIN;");
}

void PhrStabilityMonitor::reset(Tick now)
{
    dump();
    ++epoch;
    queries = fecs = calls = returns = conds = missing = boundary = 0;
    sql("INSERT INTO epochs VALUES(" + std::to_string(epoch) + "," +
        std::to_string(now) + ");");
}
}
