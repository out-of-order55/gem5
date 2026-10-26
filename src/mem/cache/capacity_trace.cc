#include "mem/cache/capacity_trace.hh"

#include <cstring>
#include <filesystem>
#include <sqlite3.h>

#include "base/logging.hh"
#include "mem/cache/cache_blk.hh"
#include "mem/cache/mshr.hh"
#include "mem/packet.hh"
#include "sim/cur_tick.hh"
#include "sim/system.hh"

namespace gem5
{
CapacityTrace *CapacityTrace::active = nullptr;

CapacityTrace::Stats::Stats(statistics::Group *parent)
    : statistics::Group(parent, "capacityEvidence"),
      ADD_STAT(lookupHits, statistics::units::Count::get(), "Cacheable read lookup hits"),
      ADD_STAT(lookupMisses, statistics::units::Count::get(), "Cacheable read lookup misses without existing MSHR"),
      ADD_STAT(lookupMerges, statistics::units::Count::get(), "Cacheable read lookup misses with existing MSHR; not new fetches"),
      ADD_STAT(evictions, statistics::units::Count::get(), "Observed valid line replacement removals"),
      ADD_STAT(invalidations, statistics::units::Count::get(), "Invalidation observations, including snoops without resident data"),
      ADD_STAT(ghostDrops, statistics::units::Count::get(), "Bounded eviction history records discarded"),
      ADD_STAT(readAllocations, statistics::units::Count::get(), "New cacheable read MSHR allocations"),
      ADD_STAT(tagAbsentAllocations, statistics::units::Count::get(), "Read MSHR allocations without a resident tag"),
      ADD_STAT(refetchAllocations, statistics::units::Count::get(), "Tag-absent read MSHRs linked to a retained eviction"),
      ADD_STAT(reservedSetRefetchAllocations, statistics::units::Count::get(), "Refetch MSHRs in a set with actual reserved ways"),
      ADD_STAT(linkedDemands, statistics::units::Count::get(), "Demand requests with waiting cycles in this epoch and unambiguous read MSHR links"),
      ADD_STAT(responseDemands, statistics::units::Count::get(), "Linked requests whose current fetch received its response"),
      ADD_STAT(squashDemands, statistics::units::Count::get(), "Linked requests cancelled by fetch squash"),
      ADD_STAT(pendingDemands, statistics::units::Count::get(), "Linked requests still waiting at this dump"),
      ADD_STAT(retiredDemands, statistics::units::Count::get(), "Linked request rows with at least one committed instruction by dump time"),
      ADD_STAT(fetchWaitCycles, statistics::units::Cycle::get(), "Observed fetch-wait cycles of linked requests; not recoverable core cycles"),
      ADD_STAT(decodeZeroOutputCycles, statistics::units::Cycle::get(), "Linked per-thread decode cycles with zero output, empty input and fetch wait"),
      ADD_STAT(refetchFetchWaitCycles, statistics::units::Cycle::get(), "Fetch wait on linked refetch requests, including upstream latency"),
      ADD_STAT(refetchDecodeZeroOutputCycles, statistics::units::Cycle::get(), "Strict decode zero-output cycles on linked refetch requests"),
      ADD_STAT(reservedRefetchFetchWaitCycles, statistics::units::Cycle::get(), "Fetch wait on refetch requests in reserved sets; not causal IPC attribution")
{}

void CapacityTrace::sql(const char *query)
{
    char *err = nullptr;
    const int rc = sqlite3_exec(db, query, nullptr, nullptr, &err);
    fatal_if(rc != SQLITE_OK, "Capacity trace SQL failed: %s", err ? err : "unknown");
    sqlite3_free(err);
}

sqlite3_stmt *CapacityTrace::prepareSql(const char *query)
{
    sqlite3_stmt *stmt = nullptr;
    fatal_if(sqlite3_prepare_v2(db, query, -1, &stmt, nullptr) != SQLITE_OK,
        "Capacity trace prepare failed: %s", sqlite3_errmsg(db));
    return stmt;
}

void CapacityTrace::step(sqlite3_stmt *stmt)
{
    fatal_if(sqlite3_step(stmt) != SQLITE_DONE, "Capacity trace write failed: %s",
        sqlite3_errmsg(db));
    sqlite3_reset(stmt);
    sqlite3_clear_bindings(stmt);
    if (++buffered >= 4096) {
        sql("COMMIT; BEGIN IMMEDIATE;");
        buffered = 0;
    }
}

CapacityTrace::CapacityTrace(statistics::Group *parent, const std::string &path,
    const std::string &cache, System *sys, unsigned size, unsigned sets,
    unsigned ways, unsigned historyEntries)
    : stats(parent), system(sys), blockSize(size), numSets(sets), numWays(ways),
      ghosts(historyEntries), reserved(sets, 0)
{
    fatal_if(active, "Configure capacity_trace_db on exactly one cache per simulation");
    fatal_if(!historyEntries || !sets || !ways || (sets & (sets - 1)),
        "Capacity trace requires positive history and power-of-two conventional sets");
    fatal_if(std::filesystem::exists(path),
        "Capacity trace refuses to overwrite database %s", path);
    fatal_if(sqlite3_open(path.c_str(), &db) != SQLITE_OK,
        "Cannot open capacity trace %s", path);
    sql("PRAGMA foreign_keys=ON; PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;"
        "CREATE TABLE metadata(schema_version INTEGER,cache TEXT,block_size INTEGER,"
        "sets INTEGER,ways INTEGER,history_entries INTEGER,semantics TEXT);"
        "CREATE TABLE events(id INTEGER PRIMARY KEY,tick INTEGER,epoch INTEGER,kind TEXT,"
        "line INTEGER,secure INTEGER,set_id INTEGER,way INTEGER,requestor INTEGER,"
        "requestor_name TEXT,command TEXT,hit INTEGER,mshr_merge INTEGER,"
        "prior_eviction INTEGER REFERENCES events(id),prior_fill INTEGER REFERENCES events(id),"
        "reserved_ways INTEGER,request_id INTEGER);"
        "CREATE INDEX events_kind_epoch ON events(epoch,kind);"
        "CREATE INDEX events_line ON events(line,secure,id);"
        "CREATE TABLE allocations(id INTEGER PRIMARY KEY REFERENCES events(id),"
        "epoch INTEGER,slot INTEGER,generation INTEGER,tag_absent INTEGER,"
        "refetch INTEGER,reserved_set INTEGER,sent_tick INTEGER,response_tick INTEGER,"
        "retired_tick INTEGER,sends INTEGER DEFAULT 0,responses INTEGER DEFAULT 0,"
        "UNIQUE(slot,generation));"
        "CREATE TABLE merges(id INTEGER PRIMARY KEY,tick INTEGER,epoch INTEGER,"
        "stage TEXT,request_id INTEGER,owner_request_id INTEGER);"
        "CREATE TABLE demand_epochs(request_id INTEGER,epoch INTEGER,line INTEGER,"
        "secure INTEGER,requestor INTEGER,requestor_name TEXT,created INTEGER,"
        "status TEXT,end_tick INTEGER,retired_tick INTEGER,"
        "allocation INTEGER REFERENCES allocations(id),ambiguous INTEGER,"
        "fetch_wait_cycles INTEGER,decode_zero_output_cycles INTEGER,"
        "first_wait_tick INTEGER,last_wait_tick INTEGER,PRIMARY KEY(request_id,epoch));"
        "CREATE INDEX demand_allocation ON demand_epochs(allocation);"
        "CREATE TABLE boundaries(id INTEGER PRIMARY KEY,tick INTEGER,epoch INTEGER,kind TEXT);"
        "BEGIN IMMEDIATE;");
    auto *meta = prepareSql("INSERT INTO metadata VALUES(2,?,?,?,?,?,?)");
    sqlite3_bind_text(meta, 1, cache.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int(meta, 2, blockSize);
    sqlite3_bind_int(meta, 3, numSets);
    sqlite3_bind_int(meta, 4, numWays);
    sqlite3_bind_int(meta, 5, historyEntries);
    sqlite3_bind_text(meta, 6,
        "Observed cacheable timing-read lookup; actual residency removals/fills; "
        "exact non-deferred MSHR links; per-request per-epoch waits; "
        "no counterfactual or recoverable-IPC claim", -1, SQLITE_STATIC);
    step(meta); sqlite3_finalize(meta);
    insert = prepareSql("INSERT INTO events(tick,epoch,kind,line,secure,set_id,way,"
        "requestor,requestor_name,command,hit,mshr_merge,prior_eviction,prior_fill,"
        "reserved_ways,request_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)");
    demandInsert = prepareSql("INSERT OR REPLACE INTO demand_epochs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)");
    active = this;
}

CapacityTrace::~CapacityTrace() { close(); }

std::shared_ptr<CapacityRequest> CapacityTrace::ensure(const RequestPtr &req)
{
    if (!active || !req) return {};
    auto e = req->getExtension<CapacityRequest>();
    if (!e) {
        static uint64_t next = 0;
        e = std::make_shared<CapacityRequest>();
        e->id = ++next;
        e->flow->ownerRequest = e->id;
        req->setExtension(e);
    }
    return e;
}

std::shared_ptr<CapacityFlow> CapacityTrace::root(std::shared_ptr<CapacityFlow> f)
{
    while (f && f->parent) {
        if (f->ambiguous) f->parent->ambiguous = true;
        f = f->parent;
    }
    return f;
}

std::shared_ptr<CapacityFlow> CapacityTrace::prepare(const RequestPtr &req)
{
    auto e = ensure(req);
    return e ? e->flow : nullptr;
}

void CapacityTrace::merge(const RequestPtr &req,
    const std::shared_ptr<CapacityFlow> &owner, const std::string &stage)
{
    if (!active || !owner) return;
    auto e = ensure(req);
    if (!e) return;
    auto a = root(e->flow), b = root(owner);
    if (a == b) return;
    // Exclude repeated/reissued downstream allocations from causal links.
    if (a->allocation || a->ambiguous) b->ambiguous = true;
    a->parent = b;
    b->demands.insert(b->demands.end(), a->demands.begin(), a->demands.end());
    a->demands.clear();
    for (const auto &weak : b->demands)
        if (auto d = weak.lock()) active->record(d);
    auto *stmt = active->prepareSql("INSERT INTO merges(tick,epoch,stage,request_id,owner_request_id) VALUES(?,?,?,?,?)");
    sqlite3_bind_int64(stmt, 1, curTick());
    sqlite3_bind_int64(stmt, 2, active->epoch);
    sqlite3_bind_text(stmt, 3, stage.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int64(stmt, 4, e->id);
    sqlite3_bind_int64(stmt, 5, owner->ownerRequest);
    active->step(stmt); sqlite3_finalize(stmt);
}

uint64_t CapacityTrace::event(const char *kind, Addr line, bool secure, int set,
    int way, int requestor, const std::string &cmd, int hit, int merged,
    uint64_t prior, uint64_t priorFill, uint64_t request)
{
    sqlite3_bind_int64(insert, 1, curTick());
    sqlite3_bind_int64(insert, 2, epoch);
    sqlite3_bind_text(insert, 3, kind, -1, SQLITE_TRANSIENT);
    sqlite3_bind_int64(insert, 4, line);
    sqlite3_bind_int(insert, 5, secure);
    sqlite3_bind_int(insert, 6, set);
    sqlite3_bind_int(insert, 7, way);
    sqlite3_bind_int(insert, 8, requestor);
    const auto name = requestor < 0 ? "" : system->getRequestorName(requestor);
    sqlite3_bind_text(insert, 9, name.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_text(insert, 10, cmd.c_str(), -1, SQLITE_TRANSIENT);
    sqlite3_bind_int(insert, 11, hit);
    sqlite3_bind_int(insert, 12, merged);
    if (prior) sqlite3_bind_int64(insert, 13, prior);
    if (priorFill) sqlite3_bind_int64(insert, 14, priorFill);
    sqlite3_bind_int(insert, 15, set >= 0 ? reserved.at(set) : 0);
    if (request) sqlite3_bind_int64(insert, 16, request);
    step(insert);
    return sqlite3_last_insert_rowid(db);
}

void CapacityTrace::lookup(Packet *pkt, bool hit, bool mshrHit)
{
    if (!pkt->isRead() || pkt->req->isUncacheable()) return;
    const Key key{pkt->getBlockAddr(blockSize), pkt->isSecure()};
    auto e = ensure(pkt->req);
    event(hit ? "lookup_hit" : (mshrHit ? "lookup_mshr_merge" : "lookup_miss"),
        key.line, key.secure, (key.line / blockSize) % numSets, -1,
        pkt->req->requestorId(), pkt->cmd.toString(), hit, mshrHit,
        ghosts.find(key), 0, e->id);
}

void CapacityTrace::allocate(MSHR *mshr, Packet *pkt, bool tagPresent)
{
    if (!pkt->isRead() || pkt->req->isUncacheable()) return;
    const Key key{pkt->getBlockAddr(blockSize), pkt->isSecure()};
    const auto prior = tagPresent ? 0 : ghosts.find(key);
    const auto set = (key.line / blockSize) % numSets;
    auto e = ensure(pkt->req);
    const auto id = event("read_allocate", key.line, key.secure, set, -1,
        pkt->req->requestorId(), pkt->cmd.toString(), 0, 0, prior, 0, e->id);
    auto *stmt = prepareSql("INSERT INTO allocations(id,epoch,slot,generation,tag_absent,refetch,reserved_set) VALUES(?,?,?,?,?,?,?)");
    sqlite3_bind_int64(stmt, 1, id);
    sqlite3_bind_int64(stmt, 2, epoch);
    sqlite3_bind_int64(stmt, 3, reinterpret_cast<uintptr_t>(mshr));
    sqlite3_bind_int64(stmt, 4, ++mshr->capacityGeneration);
    sqlite3_bind_int(stmt, 5, !tagPresent);
    sqlite3_bind_int(stmt, 6, prior != 0);
    sqlite3_bind_int(stmt, 7, reserved[set] != 0);
    step(stmt); sqlite3_finalize(stmt);
    auto f = root(e->flow);
    if (f->allocation) f->ambiguous = true;
    f->allocation = id;
    mshr->capacityObserver = this;
    mshr->capacityAllocation = id;
    // A squashed upstream demand may acquire its downstream owner after its
    // terminal event. Refresh it through the shared flow, rather than losing
    // that late-arriving association or guessing from an address.
    for (const auto &weak : f->demands)
        if (auto d = weak.lock()) record(d);
}

void CapacityTrace::sent(MSHR *mshr)
{
    if (!mshr->capacityAllocation) return;
    auto *stmt = prepareSql("UPDATE allocations SET sent_tick=COALESCE(sent_tick,?),sends=sends+1 WHERE id=?");
    sqlite3_bind_int64(stmt, 1, curTick());
    sqlite3_bind_int64(stmt, 2, mshr->capacityAllocation);
    step(stmt); sqlite3_finalize(stmt);
}

void CapacityTrace::response(MSHR *mshr)
{
    if (!mshr->capacityAllocation) return;
    auto *stmt = prepareSql("UPDATE allocations SET response_tick=COALESCE(response_tick,?),responses=responses+1 WHERE id=?");
    sqlite3_bind_int64(stmt, 1, curTick());
    sqlite3_bind_int64(stmt, 2, mshr->capacityAllocation);
    step(stmt); sqlite3_finalize(stmt);
}

void CapacityTrace::deallocate(MSHR *mshr)
{
    auto *stmt = prepareSql("UPDATE allocations SET retired_tick=? WHERE id=?");
    sqlite3_bind_int64(stmt, 1, curTick());
    sqlite3_bind_int64(stmt, 2, mshr->capacityAllocation);
    step(stmt); sqlite3_finalize(stmt);
    mshr->capacityObserver = nullptr;
    mshr->capacityAllocation = 0;
}

void CapacityTrace::evict(CacheBlk *blk, Addr line, bool secure, bool eviction)
{
    const auto resident = residents.find({line, secure});
    const auto fillId = resident == residents.end() ? 0 : resident->second;
    const auto id = event(eviction ? "evict" : "invalidate", line, secure,
        blk->getSet(), blk->getWay(), blk->getSrcRequestorId(), "", 0, 0,
        0, fillId);
    residents.erase({line, secure});
    if (eviction) {
        auto dropped = ghosts.remember({line, secure}, id);
        if (dropped)
            event("ghost_drop", dropped->line, dropped->secure, -1, -1,
                -1, "", 0, 0, 0);
    } else {
        ghosts.erase({line, secure});
    }
}

void CapacityTrace::invalidate(Addr line, bool secure)
{
    // Called for invalidating snoops even when the actual tag is absent.
    ghosts.erase({line, secure});
    event("invalidate_snoop", line, secure, (line / blockSize) % numSets,
        -1, -1, "", 0, 0, 0);
}

void CapacityTrace::fill(Packet *pkt, unsigned set, unsigned way)
{
    const Key key{pkt->getBlockAddr(blockSize), pkt->isSecure()};
    const auto id = event("fill", key.line, key.secure, set, way,
        pkt->req->requestorId(), pkt->cmd.toString(), 0, 0, 0);
    residents[{key.line, key.secure}] = id;
    ghosts.erase(key);
}

void CapacityTrace::reservation(unsigned set, unsigned way, bool enabled)
{
    if (enabled) ++reserved.at(set);
    else { assert(reserved.at(set)); --reserved.at(set); }
    event(enabled ? "reserve" : "release", 0, false, set, way, -1, "", 0, 0, 0);
}

void CapacityTrace::wait(const RequestPtr &req, bool decodeZeroOutput)
{
    auto e = ensure(req);
    if (!e || !req->hasPaddr()) return;
    if (!e->demand) {
        e->demand = std::make_shared<CapacityDemand>();
        auto &d = *e->demand;
        d.id = e->id; d.line = req->getPaddr() & ~Addr(active->blockSize - 1);
        d.secure = req->isSecure(); d.requestor = req->requestorId();
        d.created = curTick(); d.flow = e->flow;
        active->live[d.id] = e->demand;
        root(e->flow)->demands.push_back(e->demand);
    }
    auto &d = *e->demand;
    if (d.status != "pending") return;
    auto &last = decodeZeroOutput ? d.lastDecode : d.lastFetch;
    if (last == curTick()) return; // multiple probes in one cycle are one event
    last = curTick();
    auto &s = d.segments[active->epoch];
    if (decodeZeroOutput) ++s.decode;
    else ++s.fetch;
    s.first = std::min(s.first, curTick()); s.last = curTick();
}

void CapacityTrace::record(const std::shared_ptr<CapacityDemand> &d)
{
    auto f = root(d->flow);
    for (const auto &[ep, s] : d->segments) {
        sqlite3_bind_int64(demandInsert, 1, d->id);
        sqlite3_bind_int64(demandInsert, 2, ep);
        sqlite3_bind_int64(demandInsert, 3, d->line);
        sqlite3_bind_int(demandInsert, 4, d->secure);
        sqlite3_bind_int(demandInsert, 5, d->requestor);
        const auto name = system->getRequestorName(d->requestor);
        sqlite3_bind_text(demandInsert, 6, name.c_str(), -1, SQLITE_TRANSIENT);
        sqlite3_bind_int64(demandInsert, 7, d->created);
        sqlite3_bind_text(demandInsert, 8, d->status.c_str(), -1, SQLITE_TRANSIENT);
        if (d->end != MaxTick) sqlite3_bind_int64(demandInsert, 9, d->end);
        if (d->retired != MaxTick) sqlite3_bind_int64(demandInsert, 10, d->retired);
        if (f && f->allocation && !f->ambiguous)
            sqlite3_bind_int64(demandInsert, 11, f->allocation);
        sqlite3_bind_int(demandInsert, 12, f && f->ambiguous);
        sqlite3_bind_int64(demandInsert, 13, s.fetch);
        sqlite3_bind_int64(demandInsert, 14, s.decode);
        sqlite3_bind_int64(demandInsert, 15, s.first);
        sqlite3_bind_int64(demandInsert, 16, s.last);
        step(demandInsert);
    }
}

void CapacityTrace::finish(const RequestPtr &req, bool squash)
{
    if (!active || !req) return;
    auto e = req->getExtension<CapacityRequest>();
    if (!e || !e->demand || e->demand->status != "pending") return;
    auto d = e->demand;
    d->end = curTick(); d->status = squash ? "squash" : "response";
    active->record(d);
    active->live.erase(d->id);
}

void CapacityTrace::retire(const RequestPtr &req)
{
    if (!active || !req) return;
    auto e = req->getExtension<CapacityRequest>();
    if (!e || !e->demand || e->demand->retired != MaxTick) return;
    e->demand->retired = curTick();
    active->record(e->demand);
}

uint64_t CapacityTrace::scalar(const std::string &query)
{
    auto *stmt = prepareSql(query.c_str());
    fatal_if(sqlite3_step(stmt) != SQLITE_ROW, "Capacity trace aggregate failed");
    const uint64_t result = sqlite3_column_int64(stmt, 0);
    sqlite3_finalize(stmt);
    return result;
}

void CapacityTrace::snapshot()
{
    for (const auto &[id, d] : live) record(d);
    const auto ep = std::to_string(epoch);
    const auto count = [&](const std::string &kind) {
        return scalar("SELECT COUNT(*) FROM events WHERE epoch=" + ep +
            " AND kind='" + kind + "'");
    };
    stats.lookupHits = count("lookup_hit");
    stats.lookupMisses = count("lookup_miss");
    stats.lookupMerges = count("lookup_mshr_merge");
    stats.evictions = count("evict");
    stats.invalidations = count("invalidate") + count("invalidate_snoop");
    stats.ghostDrops = count("ghost_drop");
    const auto alloc = [&](const std::string &where) {
        return scalar("SELECT COUNT(*) FROM allocations WHERE epoch=" + ep + where);
    };
    stats.readAllocations = alloc("");
    stats.tagAbsentAllocations = alloc(" AND tag_absent=1");
    stats.refetchAllocations = alloc(" AND refetch=1");
    stats.reservedSetRefetchAllocations = alloc(" AND refetch=1 AND reserved_set=1");
    const auto demand = [&](const std::string &expr, const std::string &where) {
        return scalar("SELECT COALESCE(" + expr + ",0) FROM demand_epochs d "
            "JOIN allocations a ON a.id=d.allocation WHERE d.epoch=" + ep + where);
    };
    stats.linkedDemands = demand("COUNT(*)", "");
    stats.responseDemands = demand("COUNT(*)", " AND status='response'");
    stats.squashDemands = demand("COUNT(*)", " AND status='squash'");
    stats.pendingDemands = demand("COUNT(*)", " AND status='pending'");
    stats.retiredDemands = demand("COUNT(*)", " AND d.retired_tick IS NOT NULL");
    stats.fetchWaitCycles = demand("SUM(fetch_wait_cycles)", "");
    stats.decodeZeroOutputCycles = demand("SUM(decode_zero_output_cycles)", "");
    stats.refetchFetchWaitCycles = demand("SUM(fetch_wait_cycles)", " AND a.refetch=1");
    stats.refetchDecodeZeroOutputCycles = demand("SUM(decode_zero_output_cycles)", " AND a.refetch=1");
    stats.reservedRefetchFetchWaitCycles = demand("SUM(fetch_wait_cycles)",
        " AND a.refetch=1 AND a.reserved_set=1");
}

void CapacityTrace::boundary(const char *kind)
{
    if (!db) return;
    if (!std::strcmp(kind, "reset")) ++epoch;
    if (!std::strcmp(kind, "dump")) snapshot();
    auto *stmt = prepareSql("INSERT INTO boundaries(tick,epoch,kind) VALUES(?,?,?)");
    sqlite3_bind_int64(stmt, 1, curTick());
    sqlite3_bind_int64(stmt, 2, epoch);
    sqlite3_bind_text(stmt, 3, kind, -1, SQLITE_TRANSIENT);
    step(stmt); sqlite3_finalize(stmt);
    sql("COMMIT; BEGIN IMMEDIATE;"); buffered = 0;
}

void CapacityTrace::close()
{
    if (!db) return;
    boundary("dump");
    sql("COMMIT;");
    sqlite3_finalize(insert); insert = nullptr;
    sqlite3_finalize(demandInsert); demandInsert = nullptr;
    sqlite3_close(db); db = nullptr;
    if (active == this) active = nullptr;
}
}
