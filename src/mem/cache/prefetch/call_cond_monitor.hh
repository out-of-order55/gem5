/* Observation-only call-local first-taken conditional target tracing. */
#ifndef __MEM_CACHE_PREFETCH_CALL_COND_MONITOR_HH__
#define __MEM_CACHE_PREFETCH_CALL_COND_MONITOR_HH__

#include <array>
#include <map>
#include <tuple>
#include <vector>
#include <string>
#include <initializer_list>

#include "cpu/base.hh"
#include "cpu/o3/dyn_inst.hh"
#include "cpu/o3/ftq.hh"
#include "mem/fec_line_evidence.hh"

struct sqlite3;
struct sqlite3_stmt;

namespace gem5::prefetch {
class CallCondMonitor
{
    sqlite3 *db;
    BaseCPU *cpu;
    unsigned blockSize;
    Tick roiStart = 0;
    uint64_t nextId = 0, order = 0, nextBranch = 0, nextVisit = 0;
    using Key = std::tuple<unsigned, uint64_t, Addr, Addr>;
    struct History {
        Addr pc = MaxAddr, target = MaxAddr;
        int ctr = 1, direction = -1, confidence = -1, valid = 0;
        uint64_t updateOrder = 0;
        Tick tick = 0;
    };
    std::map<Key, History> history;
    struct Candidate { Key key; History h; bool found = false; };
    struct Call {
        uint64_t id = 0, ftn = 0, seq = 0, parent = 0;
        unsigned tid = 0, stage = 0;
        Addr pc = 0, predEntry = MaxAddr, entry = MaxAddr, retPc = MaxAddr;
        Tick ready = MaxTick, commit = MaxTick;
        uint64_t queryOrder = 0, first = 0, conds = 0, taken = 0;
        bool inRoi = true;
        int outcome = 0;
        std::array<Candidate, 2> candidates;
    };
    std::map<uint64_t, Call> calls;
    std::map<std::pair<unsigned, uint64_t>, uint64_t> byFt, bySeq;
    std::array<std::vector<uint64_t>, o3::MaxThreads> stacks;
    std::array<uint64_t, o3::MaxThreads> lastMacro{}, epochs{};
    struct Window {
        uint64_t branch = 0, frame = 0;
        Addr target = MaxAddr, lastV = MaxAddr, lastP = MaxAddr;
        unsigned pos = 0;
        bool pending = true;
    };
    std::array<Window, o3::MaxThreads> windows;
    std::array<bool, o3::MaxThreads> haveExpected{};
    std::array<Addr, o3::MaxThreads> expected{};
    uint64_t confirmedRequests = 0, confirmedHits = 0, confirmedMisses = 0;
    uint64_t boundaryRequests = 0, internalControls = 0;
    std::map<std::string, sqlite3_stmt*> statements;
    Addr block(Addr a) const { return a & ~(Addr(blockSize) - 1); }
    void sql(const std::string &s);
    void row(const char *table, std::initializer_list<int64_t> values);
    void writeCall(const Call &c);
    uint64_t open(unsigned tid, uint64_t ftn, uint64_t seq, Addr pc,
                  Addr predicted, Tick ready, unsigned stage);
    void closeWindow(unsigned tid, const char *reason);
    void discontinuity(unsigned tid, const char *reason);
    void visit(const o3::DynInstPtr &inst);
  public:
    CallCondMonitor(sqlite3 *database, unsigned block_size, BaseCPU *owner);
    ~CallCondMonitor();
    void ftqInsert(const o3::FetchTargetPtr &ft);
    void ftqSquash(const o3::FetchTargetPtr &ft);
    void fetched(const o3::DynInstPtr &inst);
    void squashed(const o3::DynInstPtr &inst);
    void commit(const o3::DynInstPtr &inst);
    void reset();
    void dump();
};
}
#endif
