// Online, observation-driven FEC metadata oracle. No baseline trace input.
#ifndef __CPU_PRED_IDEAL_FEC_BTB_HH__
#define __CPU_PRED_IDEAL_FEC_BTB_HH__

#include <map>
#include <memory>
#include <set>
#include <tuple>
#include <vector>

#include "base/statistics.hh"
#include "cpu/pred/branch_type.hh"
#include "cpu/pred/conditional.hh"
#include "cpu/static_inst.hh"
#include "cpu/thread_context.hh"

struct sqlite3;
struct sqlite3_stmt;
namespace gem5::branch_prediction
{
class IdealFecBtb
{
  public:
    // Context includes the translation root, PCID and execution mode. Code
    // versions compare the actual bytes, rather than a colliding hash tag.
    using Context = std::tuple<ThreadID, Addr, RegVal, RegVal>;
    using LineKey = std::pair<Context, Addr>;
    using HistoryKey = std::tuple<Context, Addr, uint64_t>;
    struct Metadata {
        StaticInstPtr inst;
        std::unique_ptr<PCStateBase> pc, target;
        unsigned length = 0;
        Tick ready = 0;
        ConditionalPredictor::BimodalState bim;
        bool bimTrained = false;
    };
    struct Line {
        uint64_t version = 0;
        unsigned sources = 0; // bit 0: base, bits 1..4: mask offset
        Tick selected = 0;
        std::vector<uint8_t> bytes;
        std::map<Addr, Metadata> branches;
    };
    struct Branch {
        Addr pc = 0, target = 0;
        BranchType type = BranchType::NoBranch;
        bool miss = false, metadata = false, predicted = false;
        bool bimUsed = false, bimTrained = false;
        int history = -2; // -2: nonconditional; -1: cold; 0/1: committed
        Tick query = 0, ready = 0, decode = 0, commit = 0, squash = 0;
        // -1: no architectural closure yet, -2: squashed before commit.
        int actual = -1;
        ConditionalPredictor::BimodalState bim;
    };
    struct Visit {
        uint64_t id = 0, ftq = 0, epoch = 0, version = 0;
        Context context;
        Addr line = 0;
        unsigned sources = 0;
        Tick query = 0, selected = 0;
        bool branch = false, miss = false, conditional = false, demand = false;
        bool closed = false;
        std::map<Addr, std::pair<bool, bool>> normalQueries;
        std::map<Addr, Branch> branches;
    };
    struct Stats : statistics::Group {
        statistics::Scalar selections, selectionUnmapped, boundaryUnknown;
        statistics::Scalar readFailures, codeVersions, decodedBranches;
        statistics::Scalar fecVisits, branchVisits, btbMissVisits, btbMissEvents;
        statistics::Scalar conditionalMissVisits, coldCond, historyTaken;
        statistics::Scalar historyNotTaken, baseOnly, maskOnly, baseAndMask;
        statistics::Scalar unknownSource, metadataHits, predictedTaken;
        statistics::Scalar predictedNotTaken, takenRecovered;
        statistics::Scalar counterfactualMetadataTaken, uncoveredIndirect;
        statistics::Scalar uncoveredReturn, uncoveredUnknown, demandVisits;
        statistics::Scalar demandEvents, demandUnmatched, metadataMismatch;
        statistics::Scalar predTakenActualTaken, predTakenActualNotTaken;
        statistics::Scalar predNotTakenActualTaken, predNotTakenActualNotTaken;
        statistics::Scalar squashedMetadataHits, unresolvedMetadataHits;
        statistics::Scalar coalescedNotTaken, mainBtbPromotions;
        statistics::Scalar bimSnapshots, bimUnsupported, bimWarmupHits;
        statistics::Scalar bimPredictedTaken, bimPredictedNotTaken;
        statistics::Scalar bimTrainingUpdates;
        statistics::Scalar bimColdHits, bimTrainedHits, bimFinalDisagreements;
        explicit Stats(statistics::Group *parent);
    } stats;

    IdealFecBtb(statistics::Group *parent, InstDecoder *decoder,
                ConditionalPredictor *cPred, bool enableBim, bool enableSql);
    ~IdealFecBtb();
    void setContext(ThreadID tid, ThreadContext *tc) { contexts[tid] = tc; }
    void observe(ThreadContext *tc, const PCStateBase &pc);
    void select(ThreadContext *tc, Addr va, unsigned offset);
    bool query(ThreadContext *tc, uint64_t ftq, Addr pc,
               bool primary, bool victim);
    const Metadata *lookup(ThreadID tid, Addr pc);
    const Metadata *predictionMetadata(ThreadID tid, uint64_t ftq, Addr pc);
    void prediction(ThreadID tid, uint64_t ftq, Addr pc, bool taken,
                     const ConditionalPredictor::BimodalState *bim = nullptr);
    bool predictionBimodal(ThreadID tid, uint64_t ftq, Addr pc,
                            ConditionalPredictor::BimodalState &state) const;
    void decoded(ThreadContext *tc, uint64_t ftq, uint64_t seq,
                 const PCStateBase &pc, const StaticInstPtr &inst);
    void committed(ThreadID tid, uint64_t seq, Addr pc,
                   const StaticInstPtr &inst, bool actual);
    void committed(ThreadID tid, uint64_t seq, const PCStateBase &pc,
                   const StaticInstPtr &inst, bool actual)
    {
        committed(tid, seq, pc.instAddr(), inst, actual);
    }
    void committed(ThreadContext *tc, uint64_t seq, const PCStateBase &pc,
                   const StaticInstPtr &inst, bool actual)
    {
        committed(tc->threadId(), seq, pc.instAddr(), inst, actual);
    }
    void demand(ThreadID tid, uint64_t ftq, Addr va, Addr pa, bool miss);
    void close(ThreadID tid, uint64_t ftq);
    void squash(ThreadID tid, uint64_t ftq);
    void squashed(ThreadID tid, uint64_t seq, Addr pc);
    void promoted() { ++stats.mainBtbPromotions; }
    void noteCoalesced() { ++stats.coalescedNotTaken; }
    void discarded(ThreadID tid, uint64_t seq);
    void selectionUnmapped() { ++stats.selectionUnmapped; }
    void reset();
    void flush();
    void directedTest(ThreadContext *tc, Addr base);
    void directedBimTest(ThreadContext *tc, Addr base);

  private:
    InstDecoder *decoder;
    ConditionalPredictor *cPred;
    const bool enableBim;
    const bool enableSql;
    sqlite3 *db = nullptr;
    std::map<std::string, sqlite3_stmt *> statements;
    std::map<ThreadID, ThreadContext *> contexts;
    std::map<LineKey, Line> lines;
    std::map<LineKey, std::set<Addr>> anchors;
    std::map<HistoryKey, bool> history;
    struct BimHistory {
        ConditionalPredictor::BimodalState state;
        uint64_t updates = 0;
    };
    // Unlimited per-branch state: hardware indices are retained as the
    // destination identity, not used to alias independent FEC source lines.
    std::map<HistoryKey, BimHistory> bimHistory;
    using VisitKey = std::tuple<ThreadID, uint64_t, Addr>;
    std::map<VisitKey, std::shared_ptr<Visit>> visits;
    struct Pending { std::shared_ptr<Visit> visit; Addr pc; };
    std::map<std::pair<ThreadID, uint64_t>, Pending> pending;
    // Keep every metadata hit alive until commit/squash, including after
    // fetch removes the visit from the FTQ. The unresolved stat is a gauge.
    std::map<std::pair<uint64_t, Addr>, std::shared_ptr<Visit>> openHits;
    uint64_t epoch = 0, nextVisit = 0, nextVersion = 0, rows = 0;
    uint64_t nextSelection = 0, nextDemand = 0, nextBimTraining = 0;
    Context context(ThreadContext *tc) const;
    bool refresh(ThreadContext *tc, Addr va, Line &line);
    void decode(ThreadContext *tc, Addr va, Line &line);
    bool captureBim(ThreadContext *tc, Addr pc, uint64_t version,
                    Metadata &metadata);
    void trainBim(ThreadContext *tc, const Context &ctx, Addr pc,
                   uint64_t version, bool actual);
    void writeWarmup(uint64_t selection, ThreadContext *tc, Addr line,
                     uint64_t version, const Metadata &metadata);
    void branch(Visit &v, Addr pc, BranchType type, bool miss);
    void writeVisit(const Visit &v);
    void writeBranch(const Visit &v, const Branch &b);
    void squashBranch(Visit &v, Branch &b);
    void sql(const char *text);
    void row(const char *table, std::initializer_list<int64_t> values);
};
}
#endif
