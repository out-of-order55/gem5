/* Observation-only eviction -> read MSHR -> demand fetch evidence.
 * One explicitly configured cache per simulation; disabled by default.
 */
#ifndef __MEM_CACHE_CAPACITY_TRACE_HH__
#define __MEM_CACHE_CAPACITY_TRACE_HH__

#include <map>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>

#include "base/statistics.hh"
#include "mem/cache/capacity_history.hh"
#include "mem/request.hh"

struct sqlite3;
struct sqlite3_stmt;

namespace gem5
{
class CacheBlk;
class Packet;
class MSHR;
class System;

// Shared across Request clones and upstream MSHR merges. A link follows actual
// merges; neither physical-address coincidence nor tick proximity is a join.
struct CapacityDemand;
struct CapacityFlow {
    std::shared_ptr<CapacityFlow> parent;
    uint64_t allocation = 0;
    bool ambiguous = false;
    uint64_t ownerRequest = 0;
    std::vector<std::weak_ptr<CapacityDemand>> demands;
};
struct CapacityDemand {
    struct Segment {
        uint64_t fetch = 0, decode = 0;
        Tick first = MaxTick, last = MaxTick;
    };
    uint64_t id;
    Addr line;
    bool secure;
    RequestorID requestor;
    Tick created, end = MaxTick, retired = MaxTick;
    std::string status = "pending";
    std::shared_ptr<CapacityFlow> flow;
    std::map<uint64_t, Segment> segments;
    Tick lastFetch = MaxTick, lastDecode = MaxTick;
};
struct CapacityRequest : Extension<Request, CapacityRequest> {
    uint64_t id = 0;
    std::shared_ptr<CapacityFlow> flow = std::make_shared<CapacityFlow>();
    std::shared_ptr<CapacityDemand> demand;
    std::unique_ptr<ExtensionBase> clone() const override
    { return std::make_unique<CapacityRequest>(*this); }
};

class CapacityTrace
{
  public:
    CapacityTrace(statistics::Group *parent, const std::string &path,
        const std::string &cache, System *system, unsigned blockSize,
        unsigned sets, unsigned ways, unsigned historyEntries);
    ~CapacityTrace();
    void lookup(Packet *pkt, bool hit, bool mshrHit);
    void allocate(MSHR *mshr, Packet *pkt, bool tagPresent);
    void sent(MSHR *mshr);
    void response(MSHR *mshr);
    void deallocate(MSHR *mshr);
    void evict(CacheBlk *blk, Addr line, bool secure, bool eviction);
    void invalidate(Addr line, bool secure);
    void fill(Packet *pkt, unsigned set, unsigned way);
    void reservation(unsigned set, unsigned way, bool enabled);
    void boundary(const char *kind);
    void close();

    static std::shared_ptr<CapacityFlow> prepare(const RequestPtr &req);
    static void merge(const RequestPtr &req,
        const std::shared_ptr<CapacityFlow> &owner, const std::string &stage);
    static void wait(const RequestPtr &req, bool decodeZeroOutput = false);
    static void finish(const RequestPtr &req, bool squash);
    static void retire(const RequestPtr &req);

  private:
    struct Stats : statistics::Group {
        explicit Stats(statistics::Group *parent);
        statistics::Scalar lookupHits, lookupMisses, lookupMerges;
        statistics::Scalar evictions, invalidations, ghostDrops;
        statistics::Scalar readAllocations, tagAbsentAllocations;
        statistics::Scalar refetchAllocations, reservedSetRefetchAllocations;
        statistics::Scalar linkedDemands, responseDemands, squashDemands;
        statistics::Scalar pendingDemands, retiredDemands;
        statistics::Scalar fetchWaitCycles, decodeZeroOutputCycles;
        statistics::Scalar refetchFetchWaitCycles, refetchDecodeZeroOutputCycles;
        statistics::Scalar reservedRefetchFetchWaitCycles;
    } stats;
    using Key = CapacityHistory::Key;
    uint64_t event(const char *kind, Addr line, bool secure, int set, int way,
        int requestor, const std::string &cmd, int hit, int merged,
        uint64_t prior, uint64_t priorFill = 0, uint64_t request = 0);
    static std::shared_ptr<CapacityRequest> ensure(const RequestPtr &req);
    static std::shared_ptr<CapacityFlow> root(std::shared_ptr<CapacityFlow> flow);
    void record(const std::shared_ptr<CapacityDemand> &demand);
    void snapshot();
    void sql(const char *query);
    sqlite3_stmt *prepareSql(const char *query);
    void step(sqlite3_stmt *stmt);
    uint64_t scalar(const std::string &query);
    static CapacityTrace *active;
    sqlite3 *db = nullptr;
    sqlite3_stmt *insert = nullptr, *demandInsert = nullptr;
    System *system;
    const unsigned blockSize, numSets, numWays;
    uint64_t epoch = 0, buffered = 0;
    CapacityHistory ghosts;
    std::map<std::pair<Addr, bool>, uint64_t> residents;
    std::unordered_map<uint64_t, std::shared_ptr<CapacityDemand>> live;
    std::vector<unsigned> reserved;
};
}
#endif
