#include "mem/cache/prefetch/call_cond_monitor.hh"

#include <algorithm>
#include <memory>
#include <set>
#include <sqlite3.h>
#include "base/logging.hh"
#include "cpu/pred/conditional.hh"
#include "sim/cur_tick.hh"

namespace gem5::prefetch {
void CallCondMonitor::sql(const std::string &s)
{
    fatal_if(sqlite3_exec(db, s.c_str(), nullptr, nullptr, nullptr) != SQLITE_OK,
             "Call-cond SQL failed: %s", sqlite3_errmsg(db));
}
void CallCondMonitor::row(const char *table, std::initializer_list<int64_t> v)
{
    auto &s = statements[table];
    if (!s) {
        std::string q = std::string("INSERT OR REPLACE INTO ") + table + " VALUES(";
        for (size_t i = 0; i < v.size(); ++i) q += i ? ",?" : "?";
        q += ");";
        fatal_if(sqlite3_prepare_v2(db, q.c_str(), -1, &s, nullptr) != SQLITE_OK,
                 "Call-cond prepare failed: %s", sqlite3_errmsg(db));
    }
    int n = 0;
    for (auto value : v) sqlite3_bind_int64(s, ++n, value);
    fatal_if(sqlite3_step(s) != SQLITE_DONE, "Call-cond insert failed for %s: %s",
             table, sqlite3_errmsg(db));
    sqlite3_reset(s);
    sqlite3_clear_bindings(s);
}
CallCondMonitor::CallCondMonitor(sqlite3 *database, unsigned bs, BaseCPU *owner)
    : db(database), cpu(owner), blockSize(bs)
{
    sql("CREATE TABLE cc_metadata(key TEXT PRIMARY KEY,value TEXT);"
        "INSERT INTO cc_metadata VALUES('schema','1'),"
        "('selection','call_frame_first_actual_taken_conditional'),"
        "('call_trigger','FTQ insert; predecode fallback; no oracle candidate'),"
        "('history','commit_only; preserved_across_ROI; syscall_epoch'),"
        "('nmax','8'),('sampling','none');"
        "CREATE TABLE cc_calls(id INTEGER PRIMARY KEY,tid INTEGER,ftn INTEGER,seq INTEGER,"
        "parent INTEGER,call_pc INTEGER,pred_entry INTEGER,actual_entry INTEGER,"
        "ready_tick INTEGER,commit_tick INTEGER,query_order INTEGER,stage INTEGER,"
        "in_roi INTEGER,outcome INTEGER,first_branch INTEGER,conds INTEGER,taken INTEGER);"
        "CREATE TABLE cc_candidates(call_id INTEGER,key_type INTEGER,tid INTEGER,epoch INTEGER,"
        "callsite INTEGER,entry INTEGER,found INTEGER,cond_pc INTEGER,target INTEGER,"
        "ctr INTEGER,prev_direction INTEGER,prev_confidence INTEGER,lookup_valid INTEGER,"
        "last_order INTEGER,last_tick INTEGER,PRIMARY KEY(call_id,key_type));"
        "CREATE TABLE cc_initial(tid INTEGER,epoch INTEGER,callsite INTEGER,entry INTEGER,"
        "cond_pc INTEGER,target INTEGER,ctr INTEGER,prev_direction INTEGER,prev_confidence INTEGER,"
        "lookup_valid INTEGER,last_order INTEGER,last_tick INTEGER,"
        "PRIMARY KEY(tid,epoch,callsite,entry));"
        "CREATE TABLE cc_train(event_order INTEGER,key_type INTEGER,tid INTEGER,epoch INTEGER,"
        "callsite INTEGER,entry INTEGER,cond_pc INTEGER,target INTEGER,actual_taken INTEGER,"
        "is_first_taken INTEGER,lookup_valid INTEGER,direction INTEGER,confidence INTEGER,tick INTEGER,"
        "PRIMARY KEY(event_order,key_type));"
        "CREATE TABLE cc_branches(id INTEGER PRIMARY KEY,frame INTEGER,tid INTEGER,seq INTEGER,"
        "macro INTEGER,pc INTEGER,target INTEGER,cond_ordinal INTEGER,taken_ordinal INTEGER,"
        "actual_taken INTEGER,lookup_valid INTEGER,direction INTEGER,confidence INTEGER,"
        "early_detected INTEGER,pred_taken INTEGER,pred_target INTEGER,primary_hit INTEGER,"
        "victim_hit INTEGER,fec_hit INTEGER,fetch_tick INTEGER,commit_tick INTEGER,"
        "epoch INTEGER,in_roi INTEGER,window_lines INTEGER DEFAULT 0,close_reason TEXT DEFAULT 'open');"
        "CREATE TABLE cc_visits(id INTEGER PRIMARY KEY,branch INTEGER,frame INTEGER,tid INTEGER,"
        "position INTEGER,macro INTEGER,pc INTEGER,vline INTEGER,pline INTEGER,request_id INTEGER,"
        "observed INTEGER,miss INTEGER,new_request INTEGER,access_in_roi INTEGER,"
        "access_tick INTEGER,refill_tick INTEGER,confirm_tick INTEGER,target_match INTEGER);"
        "CREATE TABLE cc_discontinuities(tid INTEGER,tick INTEGER,reason TEXT);"
        "CREATE INDEX cc_visits_request ON cc_visits(request_id);"
        "CREATE INDEX cc_branch_frame ON cc_branches(frame);");
}
CallCondMonitor::~CallCondMonitor()
{
    for (auto &[name, s] : statements) sqlite3_finalize(s);
}
void CallCondMonitor::writeCall(const Call &c)
{
    row("cc_calls", {int64_t(c.id), c.tid, int64_t(c.ftn), int64_t(c.seq),
        int64_t(c.parent), int64_t(c.pc), int64_t(c.predEntry), int64_t(c.entry),
        int64_t(c.ready), int64_t(c.commit), int64_t(c.queryOrder), c.stage,
        c.inRoi, c.outcome, int64_t(c.first), int64_t(c.conds), int64_t(c.taken)});
    for (unsigned kind = 0; kind < 2; ++kind) {
        const auto &x = c.candidates[kind];
        const auto &[tid, epoch, site, entry] = x.key;
        row("cc_candidates", {int64_t(c.id), kind, tid, int64_t(epoch),
            int64_t(site), int64_t(entry), x.found, int64_t(x.h.pc), int64_t(x.h.target),
            x.h.ctr, x.h.direction, x.h.confidence, x.h.valid,
            int64_t(x.h.updateOrder), int64_t(x.h.tick)});
    }
}
uint64_t CallCondMonitor::open(unsigned tid, uint64_t ftn, uint64_t seq,
                            Addr pc, Addr predicted, Tick ready, unsigned stage)
{
    Call c;
    c.id = ++nextId; c.tid = tid; c.ftn = ftn; c.seq = seq; c.pc = pc;
    c.predEntry = predicted; c.ready = ready; c.stage = stage;
    c.queryOrder = ++order; c.inRoi = curTick() >= roiStart;
    for (unsigned kind = 0; kind < 2; ++kind) {
        auto &x = c.candidates[kind];
        x.key = Key(tid, epochs[tid], kind ? pc : 0, predicted);
        if (stage != 2 && predicted != MaxAddr) {
            const auto it = history.find(x.key);
            if (it != history.end()) { x.h = it->second; x.found = true; }
        }
    }
    const auto id = c.id;
    calls[id] = c; writeCall(c);
    if (ftn && stage == 0) byFt[{tid, ftn}] = id;
    if (seq) bySeq[{tid, seq}] = id;
    return id;
}
void CallCondMonitor::ftqInsert(const o3::FetchTargetPtr &ft)
{
    auto *h = ft->bpuHistory;
    if (!h || !h->call || ft->getTid() >= o3::MaxThreads) return;
    open(ft->getTid(), ft->ftNum(), 0, h->pc,
        h->predTaken && h->target ? h->target->instAddr() : MaxAddr,
        curTick() + cpu->clockPeriod(), 0);
}
void CallCondMonitor::ftqSquash(const o3::FetchTargetPtr &ft)
{
    auto it = byFt.find({ft->getTid(), ft->ftNum()});
    if (it == byFt.end()) return;
    auto c = calls.find(it->second);
    if (c != calls.end()) { c->second.outcome = 3; writeCall(c->second); calls.erase(c); }
    byFt.erase(it);
}
void CallCondMonitor::fetched(const o3::DynInstPtr &inst)
{
    if (!inst->isCall() || (inst->isMicroop() && !inst->isLastMicroop())) return;
    const unsigned tid = inst->threadNumber;
    auto it = byFt.find({tid, inst->callCondFtqId});
    if (it != byFt.end() && calls.at(it->second).pc == inst->pcState().instAddr()) {
        auto &c = calls.at(it->second);
        c.seq = inst->seqNum; bySeq[{tid, c.seq}] = c.id; writeCall(c); byFt.erase(it);
    } else {
        open(tid, inst->callCondFtqId, inst->seqNum, inst->pcState().instAddr(),
            inst->readPredTaken() ? inst->readPredTarg().instAddr() : MaxAddr,
            inst->readPredTaken() ? curTick() + cpu->clockPeriod() : MaxTick, 1);
    }
}
void CallCondMonitor::squashed(const o3::DynInstPtr &inst)
{
    auto it = bySeq.find({inst->threadNumber, inst->seqNum});
    if (it == bySeq.end()) return;
    auto c = calls.find(it->second);
    if (c != calls.end()) { c->second.outcome = 3; writeCall(c->second); calls.erase(c); }
    bySeq.erase(it);
}
void CallCondMonitor::closeWindow(unsigned tid, const char *reason)
{
    auto &w = windows[tid];
    if (w.branch) {
        char *q = sqlite3_mprintf("UPDATE cc_branches SET window_lines=%u,close_reason='%q' WHERE id=%llu;",
            w.pos, reason, (unsigned long long)w.branch);
        sql(q); sqlite3_free(q);
    }
    w = Window{};
}
void CallCondMonitor::discontinuity(unsigned tid, const char *reason)
{
    closeWindow(tid, reason);
    for (auto id : stacks[tid]) {
        auto &c = calls.at(id); c.outcome = 4; writeCall(c); calls.erase(id);
    }
    stacks[tid].clear(); haveExpected[tid] = false;
    char *q = sqlite3_mprintf("INSERT INTO cc_discontinuities VALUES(%u,%llu,'%q');",
        tid, (unsigned long long)curTick(), reason);
    sql(q); sqlite3_free(q);
}
void CallCondMonitor::visit(const o3::DynInstPtr &inst)
{
    const unsigned tid = inst->threadNumber;
    auto &w = windows[tid];
    if (w.branch && w.pending && inst->pcState().instAddr() != w.target) {
        closeWindow(tid, "target_discontinuity");
    }
    std::set<uint64_t> used;
    for (const auto &req : inst->fecFetchRequests) {
        if (!req || !req->hasVaddr() || !req->hasPaddr()) continue;
        auto e = req->getExtension<FecLineEvidence>();
        if (!e || !used.insert(e->requestId).second) continue;
        const bool fresh = !e->confirmed;
        const bool in_roi = e->access != MaxTick && e->access >= roiStart;
        if (fresh && e->observed) {
            if (in_roi) {
                ++confirmedRequests;
                if (e->miss) ++confirmedMisses; else ++confirmedHits;
            } else ++boundaryRequests;
        }
        if (!w.branch) continue;
        const Addr vline = block(req->getVaddr()), pline = block(req->getPaddr());
        const bool first = w.pending;
        if (!first && vline == w.lastV && pline == w.lastP) continue;
        w.pending = false; w.lastV = vline; w.lastP = pline; ++w.pos;
        if (w.pos > 8) continue;
        row("cc_visits", {int64_t(++nextVisit), int64_t(w.branch), int64_t(w.frame),
            tid, w.pos, int64_t(inst->fecFetchMacroId), int64_t(inst->pcState().instAddr()),
            int64_t(vline), int64_t(pline), int64_t(e->requestId), e->observed, e->miss,
            fresh, in_roi, int64_t(e->access), int64_t(e->refill), int64_t(curTick()),
            first ? int64_t(inst->pcState().instAddr() == w.target) : -1});
    }
}
void CallCondMonitor::commit(const o3::DynInstPtr &inst)
{
    const unsigned tid = inst->threadNumber;
    if (tid >= o3::MaxThreads) return;
    const Addr pc = inst->pcState().instAddr();
    if (!inst->fecFetchMacroId || lastMacro[tid] != inst->fecFetchMacroId) {
        if (haveExpected[tid] && expected[tid] != pc) discontinuity(tid, "async_or_fault");
        lastMacro[tid] = inst->fecFetchMacroId;
        visit(inst);
    }
    if (inst->isMicroop() && !inst->isLastMicroop()) {
        if (inst->isControl()) ++internalControls;
        return;
    }
    auto successor = std::unique_ptr<PCStateBase>(inst->pcState().clone());
    inst->staticInst->advancePC(*successor);
    expected[tid] = successor->instAddr(); haveExpected[tid] = true;
    if (inst->isSyscall()) {
        discontinuity(tid, "syscall"); ++epochs[tid];
        for (auto it = history.begin(); it != history.end();) {
            if (std::get<0>(it->first) == tid) it = history.erase(it); else ++it;
        }
        return;
    }
    const bool taken = inst->isControl() && (!inst->isCondCtrl() || inst->pcState().branching());
    if (taken) closeWindow(tid, "next_actual_control");
    if (inst->isCall()) {
        auto found = bySeq.find({tid, inst->seqNum});
        uint64_t id;
        if (found != bySeq.end()) { id = found->second; bySeq.erase(found); }
        else id = open(tid, inst->callCondFtqId, 0, pc, MaxAddr, MaxTick, 2);
        auto &c = calls.at(id);
        c.seq = inst->seqNum; c.entry = successor->instAddr(); c.commit = curTick();
        c.retPc = pc + inst->staticInst->size(); c.outcome = 1;
        c.parent = stacks[tid].empty() ? 0 : stacks[tid].back();
        stacks[tid].push_back(id); writeCall(c); return;
    }
    if (inst->isReturn()) {
        if (stacks[tid].empty()) return;
        const uint64_t id = stacks[tid].back();
        auto &c = calls.at(id);
        c.outcome = c.retPc == successor->instAddr() ? 2 : 4;
        const bool mismatch = c.outcome == 4;
        writeCall(c); stacks[tid].pop_back(); calls.erase(id);
        if (mismatch) discontinuity(tid, "return_mismatch");
        return;
    }
    if (!inst->isCondCtrl() || stacks[tid].empty()) return;
    auto &c = calls.at(stacks[tid].back());
    ++c.conds; if (taken) ++c.taken;
    const bool first = taken && c.taken == 1;
    const uint64_t bid = ++nextBranch;
    if (first) c.first = bid;
    // Use explicit columns because close metadata is updated after insertion.
    char *q = sqlite3_mprintf("INSERT INTO cc_branches(id,frame,tid,seq,macro,pc,target,cond_ordinal,"
        "taken_ordinal,actual_taken,lookup_valid,direction,confidence,early_detected,pred_taken,"
        "pred_target,primary_hit,victim_hit,fec_hit,fetch_tick,commit_tick,epoch,in_roi)"
        " VALUES(%llu,%llu,%u,%llu,%llu,%lld,%lld,%llu,%s,%d,%d,%d,%d,%d,%d,%lld,%d,%d,%d,%llu,%llu,%llu,%d);",
        (unsigned long long)bid, (unsigned long long)c.id, tid, (unsigned long long)inst->seqNum,
        (unsigned long long)inst->fecFetchMacroId, (long long)pc, (long long)successor->instAddr(),
        (unsigned long long)c.conds, taken ? std::to_string(c.taken).c_str() : "NULL", taken,
        inst->callCondLookupValid, inst->callCondDirection, inst->callCondConfidence,
        inst->callCondEarlyDetected, inst->readPredTaken(), (long long)inst->readPredTarg().instAddr(),
        inst->readPredPrimaryBtbHit(), inst->readPredVictimBtbHit(), inst->readPredFecBtbHit(),
        (unsigned long long)inst->fetchTick, (unsigned long long)curTick(),
        (unsigned long long)epochs[tid], c.inRoi);
    sql(q); sqlite3_free(q);
    const auto op = ++order;
    for (unsigned kind = 0; kind < 2; ++kind) {
        Key key(tid, epochs[tid], kind ? c.pc : 0, c.entry);
        auto it = history.find(key);
        if (first && (it == history.end() || it->second.pc != pc)) {
            History h; h.pc = pc; history[key] = h; it = history.find(key);
        }
        if (it != history.end() && it->second.pc == pc) {
            auto &h = it->second;
            h.ctr = std::clamp(h.ctr + (taken ? 1 : -1), 0, 3);
            if (taken) h.target = successor->instAddr();
            h.valid = inst->callCondLookupValid; h.direction = inst->callCondDirection;
            h.confidence = inst->callCondConfidence; h.updateOrder = op; h.tick = curTick();
        }
        row("cc_train", {int64_t(op), kind, tid, int64_t(epochs[tid]),
            int64_t(kind ? c.pc : 0), int64_t(c.entry), int64_t(pc),
            int64_t(successor->instAddr()), taken, first, inst->callCondLookupValid,
            inst->callCondDirection, inst->callCondConfidence, int64_t(curTick())});
    }
    // Persist ordinal counts once per first taken and at frame closure.
    if (first) writeCall(c);
    if (taken && c.taken <= 4) windows[tid] = Window{bid, c.id, successor->instAddr()};
}
void CallCondMonitor::reset()
{
    roiStart = curTick();
    confirmedRequests = confirmedHits = confirmedMisses = boundaryRequests = internalControls = 0;
    sql("DELETE FROM cc_calls;DELETE FROM cc_candidates;DELETE FROM cc_initial;"
        "DELETE FROM cc_train;DELETE FROM cc_branches;DELETE FROM cc_visits;DELETE FROM cc_discontinuities;");
    for (auto &[key, h] : history) {
        const auto &[tid, epoch, site, entry] = key;
        row("cc_initial", {tid, int64_t(epoch), int64_t(site), int64_t(entry), int64_t(h.pc),
            int64_t(h.target), h.ctr, h.direction, h.confidence, h.valid,
            int64_t(h.updateOrder), int64_t(h.tick)});
    }
    for (auto &[id, c] : calls) {
        c.inRoi = false; c.first = 0; writeCall(c);
    }
    for (auto &w : windows) w = Window{};
}
void CallCondMonitor::dump()
{
    for (const auto &[id, c] : calls) writeCall(c);
    for (unsigned tid = 0; tid < o3::MaxThreads; ++tid) {
        auto &w = windows[tid];
        if (w.branch) {
            char *q = sqlite3_mprintf("UPDATE cc_branches SET window_lines=%u,close_reason='ROI_end' WHERE id=%llu;",
                w.pos, (unsigned long long)w.branch);
            sql(q); sqlite3_free(q);
        }
    }
    char *q = sqlite3_mprintf("INSERT OR REPLACE INTO cc_metadata VALUES"
        "('roi_start','%llu'),('cpu_period','%llu'),('confirmed_requests','%llu'),"
        "('confirmed_hits','%llu'),('confirmed_misses','%llu'),('boundary_requests','%llu'),"
        "('internal_controls','%llu'),('dump_tick','%llu');",
        (unsigned long long)roiStart, (unsigned long long)cpu->clockPeriod(),
        (unsigned long long)confirmedRequests, (unsigned long long)confirmedHits,
        (unsigned long long)confirmedMisses, (unsigned long long)boundaryRequests,
        (unsigned long long)internalControls, (unsigned long long)curTick());
    sql(q); sqlite3_free(q);
}
}
