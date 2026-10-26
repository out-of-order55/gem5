/* Observation-only request provenance and SQLite MSHR lifetimes. */
#ifndef __MEM_CACHE_MSHR_TRACE_HH__
#define __MEM_CACHE_MSHR_TRACE_HH__

#include <memory>
#include <string>
#include <unordered_set>

#include "mem/request.hh"

struct sqlite3;
struct sqlite3_stmt;

namespace gem5
{
class MSHR;
class System;
class MshrTrace;

struct MshrRequestTrace : Extension<Request, MshrRequestTrace>
{
    std::string origin = "unknown";
    std::string triggerDomain = "unknown";
    uint64_t id = 0, ftq = 0, window = 0;
    bool hasFtq = false, hasTrigger = false;
    Addr trigger = 0, originTarget = 0;
    int core = -1, tid = -1;
    Tick created = MaxTick, translated = MaxTick;
    // Issuing FTQ context, distinct from the table lookup stored in trigger.
    // Historical training provenance is recorded in PDIP key_semantics_events.
    bool hasPdipKeyContext = false, eventTriggerValid = false;
    Addr eventTriggerPc = MaxAddr, eventTriggerLine = MaxAddr;
    Addr ftqStart = MaxAddr, ftqEnd = MaxAddr, sourceLookupKey = MaxAddr;
    uint64_t sourceBranchSeq = 0, sourceFtq = 0;
    Tick sourceLookupTick = MaxTick, triggerEventTick = MaxTick;
    unsigned triggerCause = 0;

    // Clones share recording state; memory is released with the request.
    std::shared_ptr<std::unordered_set<const MshrTrace *>> recorded =
        std::make_shared<std::unordered_set<const MshrTrace *>>();
    MshrRequestTrace();
    std::unique_ptr<ExtensionBase> clone() const override
    { return std::make_unique<MshrRequestTrace>(*this); }
};

class MshrTrace
{
  public:
    MshrTrace(const std::string &path, const std::string &cache, System *sys,
              const std::string &mode = "full");
    ~MshrTrace();
    void allocate(MSHR *mshr, const RequestPtr &req);
    void merge(MSHR *mshr, const RequestPtr &req);
    void hit(const char *stage, const RequestPtr &req, MSHR *mshr);
    void cacheHit(const char *stage, const RequestPtr &req);
    void retire(MSHR *mshr);
    void boundary(const char *kind);
    void close();

  private:
    uint64_t request(const RequestPtr &req);
    void event(const char *kind, const char *stage, uint64_t req,
               uint64_t allocation);
    void sql(const char *sql);
    sqlite3_stmt *prepare(const char *sql);
    void step(sqlite3_stmt *stmt);
    sqlite3 *db = nullptr;
    sqlite3_stmt *requestStmt = nullptr, *allocationStmt = nullptr;
    sqlite3_stmt *eventStmt = nullptr, *retireStmt = nullptr;
    sqlite3_stmt *pdipContextStmt = nullptr;
    uint64_t nextAllocation = 0, epoch = 0, buffered = 0;
    System *system;
    const bool pdipOnly;
};
}
#endif
