#include "mem/cache/mshr_trace.hh"

#include <atomic>
#include <filesystem>
#include <sqlite3.h>

#include "base/logging.hh"
#include "cpu/thread_context.hh"
#include "mem/cache/mshr.hh"
#include "mem/fec_line_evidence.hh"
#include "mem/fec_translation_evidence.hh"
#include "sim/cur_tick.hh"
#include "sim/system.hh"

namespace gem5
{

MshrRequestTrace::MshrRequestTrace()
{
    static std::atomic<uint64_t> next{0};
    id = ++next;
}

void MshrTrace::sql(const char *query)
{
    char *err = nullptr;
    const int rc = sqlite3_exec(db, query, nullptr, nullptr, &err);
    fatal_if(rc != SQLITE_OK, "MSHR trace SQL failed: %s", err ? err : "unknown");
    sqlite3_free(err);
}

sqlite3_stmt *MshrTrace::prepare(const char *query)
{
    sqlite3_stmt *stmt = nullptr;
    fatal_if(sqlite3_prepare_v2(db, query, -1, &stmt, nullptr) != SQLITE_OK,
             "MSHR trace prepare failed: %s", sqlite3_errmsg(db));
    return stmt;
}

void MshrTrace::step(sqlite3_stmt *stmt)
{
    fatal_if(sqlite3_step(stmt) != SQLITE_DONE,
             "MSHR trace write failed: %s", sqlite3_errmsg(db));
    sqlite3_reset(stmt);
    sqlite3_clear_bindings(stmt);
    if (++buffered >= 4096) {
        sql("COMMIT; BEGIN IMMEDIATE;");
        buffered = 0;
    }
}

MshrTrace::MshrTrace(const std::string &path, const std::string &cache,
                     System *sys, const std::string &mode)
    : system(sys), pdipOnly(mode == "pdip-mshr")
{
    fatal_if(mode != "full" && mode != "pdip-mshr",
             "Unknown MSHR trace mode %s", mode);
    fatal_if(std::filesystem::exists(path),
             "MSHR trace refuses to overwrite existing database %s", path);
    fatal_if(sqlite3_open(path.c_str(), &db) != SQLITE_OK,
             "Cannot open MSHR trace %s", path);
    sql("PRAGMA foreign_keys=ON; PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;"
        "CREATE TABLE metadata(schema_version INTEGER, cache TEXT);"
        "CREATE TABLE requests(id INTEGER PRIMARY KEY, origin TEXT NOT NULL,"
        "requestor INTEGER, context INTEGER, core INTEGER, tid INTEGER, ftq INTEGER,"
        "trigger INTEGER, trigger_domain TEXT, origin_target INTEGER, window INTEGER,"
        "target_va INTEGER, target_pa INTEGER, secure INTEGER, created INTEGER,"
        "translated INTEGER);"
        "CREATE TABLE pdip_key_context("
        "request INTEGER PRIMARY KEY REFERENCES requests(id),"
        "table_lookup_key INTEGER, event_trigger_pc INTEGER,"
        "event_trigger_line INTEGER, trigger_valid INTEGER, trigger_cause INTEGER,"
        "ftq_start INTEGER, ftq_end INTEGER, source_branch_seq INTEGER,"
        "source_ftq INTEGER, source_lookup_key INTEGER, source_lookup_tick INTEGER,"
        "event_tick INTEGER);"
        "CREATE TABLE allocations(id INTEGER PRIMARY KEY, slot INTEGER NOT NULL,"
        "generation INTEGER NOT NULL, owner INTEGER NOT NULL REFERENCES requests(id),"
        "line INTEGER, secure INTEGER, allocated INTEGER, retired INTEGER,"
        "UNIQUE(slot,generation));"
        "CREATE TABLE events(id INTEGER PRIMARY KEY, tick INTEGER, epoch INTEGER,"
        "kind TEXT, stage TEXT, request INTEGER REFERENCES requests(id),"
        "allocation INTEGER REFERENCES allocations(id));"
        "CREATE TABLE boundaries(id INTEGER PRIMARY KEY, tick INTEGER, epoch INTEGER, kind TEXT);"
        "CREATE INDEX event_kind_stage ON events(kind,stage);"
        "CREATE INDEX event_allocation ON events(allocation);"
        "CREATE VIEW mshr_hits AS SELECT e.id AS event_id,e.tick,e.epoch,e.stage,"
        "e.allocation,a.slot,a.generation,a.line,a.allocated,a.retired,"
        "r.id AS request_id,r.origin,r.ftq,r.core,r.tid,r.trigger,r.trigger_domain,"
        "r.target_va,r.target_pa,r.created,r.translated,"
        "o.id AS owner_request_id,o.origin AS owner_origin,o.ftq AS owner_ftq,"
        "o.core AS owner_core,o.tid AS owner_tid,o.trigger AS owner_trigger,"
        "o.target_va AS owner_target_va,o.target_pa AS owner_target_pa,"
        "EXISTS(SELECT 1 FROM events m JOIN requests d ON d.id=m.request "
        "WHERE m.allocation=e.allocation AND m.kind='merge' AND m.id<e.id "
        "AND d.origin='demand') AS demand_merged_before_hit "
        "FROM events e JOIN allocations a ON a.id=e.allocation "
        "JOIN requests r ON r.id=e.request JOIN requests o ON o.id=a.owner "
        "WHERE e.kind='mshr_hit';"
        "BEGIN IMMEDIATE;");
    // Keep the historical full schema unchanged. Compact traces explicitly
    // declare omitted observations so absence is never interpreted as zero.
    if (pdipOnly)
        sql("ALTER TABLE metadata ADD COLUMN trace_mode TEXT;");
    auto *meta = prepare(pdipOnly ?
        "INSERT INTO metadata VALUES(3,?,'pdip-mshr');" :
        "INSERT INTO metadata VALUES(2,?);");
    sqlite3_bind_text(meta, 1, cache.c_str(), -1, SQLITE_TRANSIENT);
    step(meta);
    sqlite3_finalize(meta);
    requestStmt = prepare("INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?);");
    pdipContextStmt = prepare(
        "INSERT INTO pdip_key_context VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?);");
    allocationStmt = prepare("INSERT INTO allocations VALUES(?,?,?,?,?,?,?,NULL);");
    eventStmt = prepare("INSERT INTO events VALUES(NULL,?,?,?,?,?,?);");
    retireStmt = prepare("UPDATE allocations SET retired=? WHERE id=? AND retired IS NULL;");
    boundary("open");
}

uint64_t MshrTrace::request(const RequestPtr &req)
{
    auto i = req->getExtension<MshrRequestTrace>();
    if (!i) {
        i = std::make_shared<MshrRequestTrace>();
        // A prefetch with absent metadata is unknown, never inferred as FDIP.
        if (auto f = req->getExtension<FecLineEvidence>()) {
            i->origin = "demand";
            i->hasFtq = f->hasFtq;
            i->ftq = f->ftqId;
            i->created = f->created;
        }
        if (auto t = req->getExtension<FecTranslationEvidence>())
            i->translated = t->end;
        req->setExtension(i);
    }
    if (!i->recorded->insert(this).second) return i->id;
    if (req->hasContextId()) {
        auto *tc = system->threads[req->contextId()];
        if (i->core < 0) i->core = tc->cpuId();
        if (i->tid < 0) i->tid = tc->threadId();
    }
    auto *s = requestStmt;
    auto integer = [s](int n, uint64_t v) { sqlite3_bind_int64(s,n,v); };
    integer(1,i->id);
    sqlite3_bind_text(s,2,i->origin.c_str(),-1,SQLITE_TRANSIENT);
    integer(3,req->requestorId());
    if (req->hasContextId()) integer(4,req->contextId());
    if (i->core >= 0) integer(5,i->core);
    if (i->tid >= 0) integer(6,i->tid);
    if (i->hasFtq) integer(7,i->ftq);
    if (i->hasTrigger) integer(8,i->trigger);
    sqlite3_bind_text(s,9,i->triggerDomain.c_str(),-1,SQLITE_TRANSIENT);
    if (i->hasTrigger) integer(10,i->originTarget);
    integer(11,i->window);
    if (req->hasVaddr()) integer(12,req->getVaddr());
    if (req->hasPaddr()) integer(13,req->getPaddr());
    integer(14,req->isSecure());
    if (i->created != MaxTick) integer(15,i->created);
    if (i->translated != MaxTick) integer(16,i->translated);
    step(s);
    if (i->hasPdipKeyContext) {
        const uint64_t values[] = {i->id, i->trigger, i->eventTriggerPc,
            i->eventTriggerLine, uint64_t(i->eventTriggerValid), i->triggerCause,
            i->ftqStart, i->ftqEnd, i->sourceBranchSeq, i->sourceFtq,
            i->sourceLookupKey, i->sourceLookupTick, i->triggerEventTick};
        for (unsigned n = 0; n < 13; ++n)
            sqlite3_bind_int64(pdipContextStmt, n + 1, values[n]);
        step(pdipContextStmt);
    }
    return i->id;
}

void MshrTrace::event(const char *kind, const char *stage, uint64_t req,
                      uint64_t allocation)
{
    sqlite3_bind_int64(eventStmt,1,curTick());
    sqlite3_bind_int64(eventStmt,2,epoch);
    sqlite3_bind_text(eventStmt,3,kind,-1,SQLITE_TRANSIENT);
    sqlite3_bind_text(eventStmt,4,stage,-1,SQLITE_TRANSIENT);
    if (req) sqlite3_bind_int64(eventStmt,5,req);
    if (allocation) sqlite3_bind_int64(eventStmt,6,allocation);
    step(eventStmt);
}

void MshrTrace::allocate(MSHR *m, const RequestPtr &req)
{
    m->traceAllocation = ++nextAllocation;
    m->trace = this;
    ++m->traceGeneration;
    auto *s = allocationStmt;
    sqlite3_bind_int64(s,1,m->traceAllocation);
    sqlite3_bind_int64(s,2,reinterpret_cast<uintptr_t>(m));
    sqlite3_bind_int64(s,3,m->traceGeneration);
    const uint64_t id = request(req);
    sqlite3_bind_int64(s,4,id);
    sqlite3_bind_int64(s,5,m->blkAddr);
    sqlite3_bind_int64(s,6,m->isSecure);
    sqlite3_bind_int64(s,7,curTick());
    step(s);
    event("allocate","",id,m->traceAllocation);
}

void MshrTrace::merge(MSHR *m, const RequestPtr &req)
{ event("merge","",request(req),m->traceAllocation); }

void MshrTrace::hit(const char *stage, const RequestPtr &req, MSHR *m)
{
    fatal_if(m->trace != this || !m->traceAllocation,
             "MSHR hit has no allocation identity");
    if (pdipOnly) {
        const auto info = req->getExtension<MshrRequestTrace>();
        if (!info || info->origin != "pdip")
            return;
    }
    event("mshr_hit",stage,request(req),m->traceAllocation);
}

void MshrTrace::cacheHit(const char *stage, const RequestPtr &req)
{
    // Filter before request(): ordinary cache hits must not materialize
    // request/key-context rows in the compact diagnostic.
    if (!pdipOnly)
        event("cache_hit",stage,request(req),0);
}

void MshrTrace::retire(MSHR *m)
{
    sqlite3_bind_int64(retireStmt,1,curTick());
    sqlite3_bind_int64(retireStmt,2,m->traceAllocation);
    step(retireStmt);
    fatal_if(sqlite3_changes(db) != 1, "MSHR allocation retired twice");
    event("retire","",0,m->traceAllocation);
    m->trace = nullptr;
    m->traceAllocation = 0;
}

void MshrTrace::boundary(const char *kind)
{
    if (!db) return;
    if (std::string(kind) == "reset") ++epoch;
    auto *s = prepare("INSERT INTO boundaries VALUES(NULL,?,?,?);");
    sqlite3_bind_int64(s,1,curTick());
    sqlite3_bind_int64(s,2,epoch);
    sqlite3_bind_text(s,3,kind,-1,SQLITE_TRANSIENT);
    step(s);
    sqlite3_finalize(s);
    sql("COMMIT; BEGIN IMMEDIATE;");
    buffered = 0;
}

void MshrTrace::close()
{
    if (!db) return;
    boundary("exit");
    sql("COMMIT;");
    for (auto *s : {requestStmt,allocationStmt,eventStmt,retireStmt,
                   pdipContextStmt})
        sqlite3_finalize(s);
    fatal_if(sqlite3_close(db) != SQLITE_OK, "MSHR trace close failed");
    db = nullptr;
}

MshrTrace::~MshrTrace() { close(); }
}
