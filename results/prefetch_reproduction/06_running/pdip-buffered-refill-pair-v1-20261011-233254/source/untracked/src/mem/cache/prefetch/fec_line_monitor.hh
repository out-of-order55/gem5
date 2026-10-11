/* FEC control-flow windows: observation only, enabled by the PDIP debug DB. */
#ifndef __MEM_CACHE_PREFETCH_FEC_LINE_MONITOR_HH__
#define __MEM_CACHE_PREFETCH_FEC_LINE_MONITOR_HH__

#include <array>
#include <map>
#include <tuple>
#include <unordered_map>

#include "cpu/o3/dyn_inst.hh"
#include "mem/fec_line_evidence.hh"

struct sqlite3;
struct sqlite3_stmt;

namespace gem5::prefetch
{
class FecLineMonitor
{
    sqlite3 *db;
    unsigned blockSize;
    Tick roiStart = 0;
    uint64_t nextControl = 0, nextFill = 0;
    std::array<FecControlWindow, o3::MaxThreads> windows;
    std::array<uint64_t, o3::MaxThreads> lastMacro{};
    std::array<bool, o3::MaxThreads> firstAfterReset{};
    std::array<uint64_t, o3::MaxThreads> pendingTarget{}, pathEpoch{};
    FecReuseDistance reuse;
    struct Line {
        Tick lastDemand = MaxTick;
        Tick lastFill = MaxTick, lastRemoval = MaxTick;
        bool wasEviction = false;
        uint64_t residentUses = 0;
        uint64_t visits = 0, requests = 0, hits = 0, misses = 0;
        uint64_t fills = 0, evictions = 0, invalidations = 0;
    };
    std::unordered_map<Addr, Line> lines;
    // kind/prediction and joint positions allow any N<=32 in postprocessing.
    using Key = std::tuple<unsigned, unsigned, unsigned, unsigned, unsigned, bool>;
    struct Count {
        uint64_t visits = 0, requests = 0, hits = 0, misses = 0;
        uint64_t bufferReuse = 0, unknown = 0, boundary = 0;
    };
    std::map<Key, Count> counts;
    sqlite3_stmt *insertMiss = nullptr, *confirmMiss = nullptr;
    sqlite3_stmt *refillMiss = nullptr, *insertFec = nullptr;
    sqlite3_stmt *retireMiss = nullptr;
    Addr block(Addr a) const { return a & ~(Addr(blockSize) - 1); }
    void execute(const char *sql);
    void step(sqlite3_stmt *statement);
    void closeAnchor(const FecControlWindow::Anchor &anchor,
                     const char *reason);
    void discontinuity(ThreadID tid, const char *reason, Addr expected,
                       Addr observed);
  public:
    FecLineMonitor(sqlite3 *database, unsigned block_size);
    ~FecLineMonitor();
    void access(const RequestPtr &req, bool miss);
    void fill(Addr line);
    void refill(const RequestPtr &req);
    void stall(const RequestPtr &req);
    void retire(const RequestPtr &req, uint64_t canonical_stall_cycles);
    void removal(Addr line, bool eviction);
    void confirm(const o3::DynInstPtr &inst);
    void fec(uint64_t event_id, const RequestPtr &req, Addr physical_line);
    void reset();
    void dump();
};
} // namespace gem5::prefetch
#endif
