// SPDX-License-Identifier: BSD-3-Clause
#ifndef __MEM_CACHE_PREFETCH_PHR_STABILITY_MONITOR_HH__
#define __MEM_CACHE_PREFETCH_PHR_STABILITY_MONITOR_HH__

#include <array>
#include <string>
#include "cpu/o3/dyn_inst.hh"
#include "mem/cache/prefetch/phr_stability_history.hh"

struct sqlite3;
struct sqlite3_stmt;

namespace gem5::prefetch {
class PhrStabilityMonitor
{
    sqlite3 *db = nullptr;
    sqlite3_stmt *fecStmt = nullptr;
    std::array<PhrStabilityHistory, o3::MaxThreads> histories;
    uint64_t epoch = 0, order = 0, queries = 0, fecs = 0;
    uint64_t calls = 0, returns = 0, conds = 0, missing = 0, boundary = 0;
    uint64_t nextQuery = 0, nextFec = 0;
    Tick period;
    void sql(const std::string &query);
  public:
    using Snapshot = PhrStabilityHistory::Snapshot;
    PhrStabilityMonitor(const std::string &path, unsigned call_length,
                        unsigned cond_length, Tick clock_period);
    ~PhrStabilityMonitor();
    Snapshot query(ThreadID tid, Tick now);
    void commit(const o3::DynInstPtr &inst, Tick now);
    void fec(const Snapshot &snapshot, ThreadID tid, uint64_t ftn,
             Addr physical_line, Addr virtual_line, Tick miss, Tick refill,
             Tick now, unsigned stall_cycles, bool high_cost, bool backend);
    void reset(Tick now);
    void dump();
};
}
#endif
