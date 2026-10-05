#include "cpu/pred/ideal_fec_btb.hh"

#include <algorithm>
#include <cstring>
#include <sqlite3.h>

#include "arch/generic/decoder.hh"
#include "arch/generic/isa.hh"
#include "base/logging.hh"
#include "base/output.hh"
#include "config/use_x86_isa.hh"
#if USE_X86_ISA
#include "arch/x86/insts/macroop.hh"
#include "arch/x86/regs/misc.hh"
#endif
#include "mem/port_proxy.hh"
#include "mem/translating_port_proxy.hh"
#include "sim/core.hh"
#include "sim/stat_control.hh"

namespace gem5::branch_prediction
{
IdealFecBtb::Stats::Stats(statistics::Group *parent)
    : statistics::Group(parent, "idealFecBtb"),
#define FEC_STAT(x, meaning) ADD_STAT(x, statistics::units::Count::get(), meaning)
      FEC_STAT(selections, "Online selected virtual FEC lines"),
      FEC_STAT(selectionUnmapped, "Selected lines without a virtual identity"),
      FEC_STAT(boundaryUnknown, "Selected lines without a trusted instruction boundary"),
      FEC_STAT(readFailures, "Functional code reads that failed"),
      FEC_STAT(codeVersions, "New byte-verified code versions"),
      FEC_STAT(decodedBranches, "Direct branch metadata decoded online"),
      FEC_STAT(fecVisits, "Dynamic selected source-line visits: thread/FTQ/VA/visit"),
      FEC_STAT(branchVisits, "FEC visits with at least one branch"),
      FEC_STAT(btbMissVisits, "FEC visits with at least one main-and-victim BTB miss"),
      FEC_STAT(btbMissEvents, "Branch BTB miss events within FEC visits"),
      FEC_STAT(conditionalMissVisits, "FEC visits with a conditional BTB miss"),
      FEC_STAT(coldCond, "First conditional miss in visit has no committed direction"),
      FEC_STAT(historyTaken, "First conditional miss in visit last committed taken"),
      FEC_STAT(historyNotTaken, "First conditional miss in visit last committed not taken"),
      FEC_STAT(baseOnly, "Miss visits selected only as base"),
      FEC_STAT(maskOnly, "Miss visits selected only as mask"),
      FEC_STAT(baseAndMask, "Miss visits selected as both base and mask"),
      FEC_STAT(unknownSource, "Miss visits with unknown selection source"),
      FEC_STAT(metadataHits, "Actual predictor fallback metadata hits"),
      FEC_STAT(predictedTaken, "Fallback metadata hits predicted taken by normal direction predictor"),
      FEC_STAT(predictedNotTaken, "Fallback metadata hits predicted not taken"),
      FEC_STAT(takenRecovered, "Early fallback hits committed taken with predicted direct target"),
      FEC_STAT(counterfactualMetadataTaken, "Fallback metadata hits committed taken irrespective of direction prediction"),
      FEC_STAT(uncoveredIndirect, "Indirect miss events without an ideal dynamic target"),
      FEC_STAT(uncoveredReturn, "Return miss events without an ideal dynamic target"),
      FEC_STAT(uncoveredUnknown, "Other branch miss events without ideal metadata"),
      FEC_STAT(demandVisits, "FEC visits associated with real L1-I demand access"),
      FEC_STAT(demandEvents, "Real L1-I demand access events associated with FEC visits"),
      FEC_STAT(demandUnmatched, "Demand accesses lacking a matching FEC visit"),
      FEC_STAT(metadataMismatch, "Metadata disagreement with live instruction predecode"),
      FEC_STAT(predTakenActualTaken, "Metadata hits predicted taken and committed taken"),
      FEC_STAT(predTakenActualNotTaken, "Metadata hits predicted taken and committed not taken"),
      FEC_STAT(predNotTakenActualTaken, "Metadata hits predicted not-taken and committed taken"),
      FEC_STAT(predNotTakenActualNotTaken, "Metadata hits predicted not-taken and committed not taken"),
      FEC_STAT(squashedMetadataHits, "Metadata hits removed by a squash before commit"),
      FEC_STAT(unresolvedMetadataHits, "Metadata hits still awaiting commit or squash at this dump"),
      FEC_STAT(coalescedNotTaken, "Ideal not-taken conditional predictions merged into an FT"),
      FEC_STAT(mainBtbPromotions, "Ideal taken direct branches promoted into the main BTB")
#undef FEC_STAT
{}

void IdealFecBtb::sql(const char *text)
{
    fatal_if(sqlite3_exec(db, text, nullptr, nullptr, nullptr) != SQLITE_OK,
             "Ideal FEC SQL: %s", sqlite3_errmsg(db));
}

void IdealFecBtb::row(const char *table, std::initializer_list<int64_t> values)
{
    auto &stmt = statements[table];
    if (!stmt) {
        std::string q = std::string("INSERT OR REPLACE INTO ") + table + " VALUES(";
        for (size_t i = 0; i < values.size(); ++i) q += i ? ",?" : "?";
        q += ");";
        fatal_if(sqlite3_prepare_v2(db, q.c_str(), -1, &stmt, nullptr) != SQLITE_OK,
                 "Ideal FEC prepare: %s", sqlite3_errmsg(db));
    }
    int n = 0;
    for (auto v : values) sqlite3_bind_int64(stmt, ++n, v);
    fatal_if(sqlite3_step(stmt) != SQLITE_DONE,
             "Ideal FEC insert %s: %s", table, sqlite3_errmsg(db));
    sqlite3_reset(stmt);
    sqlite3_clear_bindings(stmt);
    if (++rows % 10000 == 0) sql("COMMIT; BEGIN;");
}

IdealFecBtb::IdealFecBtb(statistics::Group *parent, InstDecoder *dec)
    : stats(parent), decoder(dec)
{
    fatal_if(!decoder, "Ideal FEC-BTB requires an independent decoder");
    const std::string path = simout.resolve("ideal-fec-btb.sqlite");
    fatal_if(sqlite3_open(path.c_str(), &db) != SQLITE_OK,
             "Cannot open ideal FEC database %s", path);
    sql("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;"
        "CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);"
        "INSERT INTO metadata VALUES('schema','2'),"
        "('identity','thread,CR3 including PCID,execution mode,CS base,VA,exact byte version'),"
        "('visits','speculative BAC source line; first conditional miss class per visit'),"
        "('history','actual committed direction only; retained across ROI reset'),"
        "('boundaries','online fetched instruction seeds; unknown is explicitly uncovered');"
        "CREATE TABLE selections(id INTEGER PRIMARY KEY,tid INTEGER,space INTEGER,mode INTEGER,"
        "cs INTEGER,vline INTEGER,version INTEGER,offset INTEGER,tick INTEGER,epoch INTEGER,"
        "branches INTEGER,boundary_known INTEGER);"
        "CREATE TABLE visits(id INTEGER PRIMARY KEY,tid INTEGER,space INTEGER,mode INTEGER,"
        "cs INTEGER,ftq INTEGER,vline INTEGER,version INTEGER,sources INTEGER,epoch INTEGER,"
        "query_tick INTEGER,selection_tick INTEGER,branch INTEGER,miss INTEGER,"
        "conditional INTEGER,demand INTEGER,closed INTEGER);"
        "CREATE TABLE branches(visit INTEGER,pc INTEGER,type INTEGER,miss INTEGER,metadata INTEGER,"
        "pred_taken INTEGER,history INTEGER,target INTEGER,query_tick INTEGER,ready_tick INTEGER,"
        "decode_tick INTEGER,commit_tick INTEGER,actual_taken INTEGER,squash_tick INTEGER,PRIMARY KEY(visit,pc));"
        "CREATE TABLE demands(id INTEGER PRIMARY KEY,visit INTEGER,vline INTEGER,pline INTEGER,"
        "miss INTEGER,tick INTEGER,epoch INTEGER);"
        "CREATE TABLE epochs(epoch INTEGER PRIMARY KEY,tick INTEGER); BEGIN;");
    row("epochs", {0, int64_t(curTick())});
    statistics::registerResetCallback([this] { reset(); });
    statistics::registerDumpCallback([this] { flush(); });
}

IdealFecBtb::~IdealFecBtb()
{
    flush();
    sql("COMMIT;");
    for (auto &[name, stmt] : statements) sqlite3_finalize(stmt);
    sqlite3_close(db);
}

IdealFecBtb::Context IdealFecBtb::context(ThreadContext *tc) const
{
#if USE_X86_ISA
    return {tc->threadId(), tc->readMiscRegNoEffect(X86ISA::misc_reg::Cr3),
        tc->readMiscRegNoEffect(X86ISA::misc_reg::M5Reg),
        tc->readMiscRegNoEffect(X86ISA::misc_reg::CsBase)};
#else
    panic("Ideal FEC-BTB currently requires X86");
#endif
}

void IdealFecBtb::observe(ThreadContext *tc, const PCStateBase &pc)
{
    setContext(tc->threadId(), tc);
    anchors[{context(tc), pc.instAddr() & ~Addr(63)}].insert(pc.instAddr());
}

bool IdealFecBtb::refresh(ThreadContext *tc, Addr va, Line &line)
{
    std::vector<uint8_t> bytes(80);
    TranslatingPortProxy proxy(tc);
    if (!proxy.tryReadBlob(va, bytes.data(), 64)) {
        ++stats.readFailures;
        line.branches.clear();
        return false;
    }
    // Failure in the next page does not discard valid instructions in this
    // line. The decoder stops only when it really needs unavailable bytes.
    if (!proxy.tryReadBlob(va + 64, bytes.data() + 64, 16))
        bytes.resize(64);
    if (bytes != line.bytes) {
        if (!line.bytes.empty()) {
            anchors.erase({context(tc), va});
            line.sources = 0;
        }
        line.bytes = std::move(bytes);
        line.version = ++nextVersion;
        line.branches.clear();
        ++stats.codeVersions;
    }
    return true;
}

void IdealFecBtb::decode(ThreadContext *tc, Addr va, Line &line)
{
    const auto seed = anchors.find({context(tc), va});
    if (seed == anchors.end() || seed->second.empty()) {
        ++stats.boundaryUnknown;
        return;
    }
    decoder->takeOverFrom(tc->getDecoderPtr());
    const size_t chunk = decoder->moreBytesSize();
    fatal_if(!chunk || chunk > 16, "Unsupported ideal decoder chunk");
    // Multiple genuine entry points can coexist in a line. Never decode
    // operand bytes by assuming that the line start is an instruction start.
    std::set<Addr> work(seed->second), seen;
    while (!work.empty()) {
        Addr addr = *work.begin(); work.erase(work.begin());
        auto pc = std::unique_ptr<PCStateBase>(tc->getIsaPtr()->newPCState(addr));
        while (addr >= va && addr < va + 64 && seen.insert(addr).second) {
            decoder->reset();
            Addr fetch = addr & decoder->pcMask();
            while (fetch >= va && fetch + chunk <= va + line.bytes.size()) {
                std::memcpy(decoder->moreBytesPtr(), line.bytes.data() + fetch - va, chunk);
                decoder->moreBytes(*pc, fetch);
                if (decoder->instReady()) break;
                fetch += chunk;
            }
            if (!decoder->instReady()) break;
            StaticInstPtr inst = decoder->decode(*pc);
            if (!inst) break;
            StaticInstPtr control = inst->isControl() ? inst : nullptr;
#if USE_X86_ISA
            if (inst->isMacroop()) {
                if (!dynamic_cast<const X86ISA::MacroopBase *>(inst.get())) break;
                for (MicroPC u = 0; u < 256; ++u) {
                    auto micro = inst->fetchMicroop(u);
                    if (micro->isControl()) control = micro;
                    if (micro->isLastMicroop()) break;
                }
            }
#endif
            const Addr next = pc->as<GenericISA::PCStateWithNext>().npc();
            if (next <= addr || next - addr > 15) break;
            bool stop = false;
            if (control) {
                const auto type = getBranchType(control);
                const bool direct = type == BranchType::DirectCond ||
                    type == BranchType::DirectUncond || type == BranchType::CallDirect;
                if (direct) {
                    auto target = control->branchTarget(*pc);
                    if (target) {
                        const Addr dest = target->instAddr();
                        anchors[{context(tc), dest & ~Addr(63)}].insert(dest);
                        if (dest >= va && dest < va + 64) work.insert(dest);
                        if (!line.branches.count(addr)) ++stats.decodedBranches;
                        line.branches[addr] = {control,
                            std::unique_ptr<PCStateBase>(pc->clone()),
                            std::move(target), unsigned(next - addr), curTick()};
                    }
                }
                stop = !control->isCondCtrl() && !control->isCall();
            }
            if (stop) break;
            if (next >= va + 64)
                anchors[{context(tc), next & ~Addr(63)}].insert(next);
            pc->set(next);
            addr = next;
        }
    }
}

void IdealFecBtb::select(ThreadContext *tc, Addr va, unsigned offset)
{
    setContext(tc->threadId(), tc);
    va &= ~Addr(63);
    auto &line = lines[{context(tc), va}];
    ++stats.selections;
    bool known = anchors.count({context(tc), va});
    if (refresh(tc, va, line)) decode(tc, va, line);
    line.sources |= 1U << offset;
    line.selected = curTick();
    const auto &[tid, space, mode, cs] = context(tc);
    static_cast<void>(tid);
    row("selections", {int64_t(++nextSelection), tc->threadId(), int64_t(space),
        int64_t(mode), int64_t(cs), int64_t(va), int64_t(line.version), offset,
        int64_t(curTick()), int64_t(epoch), int64_t(line.branches.size()), known});
}

const IdealFecBtb::Metadata *IdealFecBtb::lookup(ThreadID tid, Addr pc)
{
    auto tc = contexts.find(tid);
    if (tc == contexts.end()) return nullptr;
    auto l = lines.find({context(tc->second), pc & ~Addr(63)});
    if (l == lines.end() || !l->second.sources) return nullptr;
    auto b = l->second.branches.find(pc);
    return b == l->second.branches.end() ? nullptr : &b->second;
}

const IdealFecBtb::Metadata *IdealFecBtb::predictionMetadata(
    ThreadID tid, uint64_t ftq, Addr pc)
{
    const auto v = visits.find({tid, ftq, pc & ~Addr(63)});
    if (v == visits.end()) return nullptr;
    const auto q = v->second->normalQueries.find(pc);
    if (q == v->second->normalQueries.end() || q->second.first || q->second.second)
        return nullptr;
    return lookup(tid, pc);
}

bool IdealFecBtb::query(ThreadContext *tc, uint64_t ftq, Addr pc,
                       bool primary, bool victim)
{
    setContext(tc->threadId(), tc);
    const Addr va = pc & ~Addr(63);
    auto l = lines.find({context(tc), va});
    if (l == lines.end() || !l->second.sources) return false;
    auto &v = visits[{tc->threadId(), ftq, va}];
    if (!v) {
        v = std::make_shared<Visit>();
        v->id = ++nextVisit; v->ftq = ftq; v->epoch = epoch;
        v->context = context(tc); v->line = va;
        v->sources = l->second.sources; v->selected = l->second.selected;
        v->query = curTick();
        // Verify current code even when it changes after the last selection.
        if (refresh(tc, va, l->second)) decode(tc, va, l->second);
        v->version = l->second.version;
        v->sources = l->second.sources;
        ++stats.fecVisits;
    }
    v->normalQueries[pc] = {primary, victim};
    auto b = l->second.branches.find(pc);
    if (b != l->second.branches.end())
        branch(*v, pc, getBranchType(b->second.inst), !primary && !victim);
    return !primary && !victim && b != l->second.branches.end();
}

void IdealFecBtb::branch(Visit &v, Addr pc, BranchType type, bool missing)
{
    if (!v.branch) { v.branch = true; if (v.epoch == epoch) ++stats.branchVisits; }
    auto &b = v.branches[pc]; b.pc = pc; b.type = type;
    if (b.query == 0) b.query = curTick();
    if (!missing || b.miss) return;
    b.miss = true;
    const auto h = history.find({v.context, pc, v.version});
    b.history = type == BranchType::DirectCond ?
        (h == history.end() ? -1 : int(h->second)) : -2;
    if (v.epoch != epoch) return;
    ++stats.btbMissEvents;
    if (!v.miss) {
        v.miss = true; ++stats.btbMissVisits;
        const bool base = v.sources & 1, mask = v.sources & 30;
        if (base && mask) ++stats.baseAndMask;
        else if (base) ++stats.baseOnly;
        else if (mask) ++stats.maskOnly;
        else ++stats.unknownSource;
    }
    if (type == BranchType::DirectCond && !v.conditional) {
        v.conditional = true; ++stats.conditionalMissVisits;
        if (b.history < 0) ++stats.coldCond;
        else if (b.history) ++stats.historyTaken;
        else ++stats.historyNotTaken;
    }
    if (type == BranchType::Return) ++stats.uncoveredReturn;
    else if (type == BranchType::IndirectCond || type == BranchType::IndirectUncond ||
             type == BranchType::CallIndirect) ++stats.uncoveredIndirect;
    else if (type == BranchType::NoBranch) ++stats.uncoveredUnknown;
}

void IdealFecBtb::prediction(ThreadID tid, uint64_t ftq, Addr pc, bool taken)
{
    auto i = visits.find({tid, ftq, pc & ~Addr(63)});
    if (i == visits.end()) return; // late predecode is not an early BAC hit
    auto &v = *i->second;
    const auto *meta = lookup(tid, pc);
    if (!meta) return;
    auto &b = v.branches[pc];
    if (b.metadata) return;
    branch(v, pc, getBranchType(meta->inst), true);
    b.metadata = true; b.predicted = taken;
    b.target = meta->target->instAddr(); b.ready = meta->ready;
    openHits[{v.id, pc}] = i->second;
    if (v.epoch == epoch) {
        ++stats.metadataHits;
        ++stats.unresolvedMetadataHits;
        if (taken) ++stats.predictedTaken; else ++stats.predictedNotTaken;
    }
}

void IdealFecBtb::decoded(ThreadContext *tc, uint64_t ftq, uint64_t seq,
                         const PCStateBase &pc, const StaticInstPtr &inst)
{
    const Addr addr = pc.instAddr();
    auto i = visits.find({tc->threadId(), ftq, addr & ~Addr(63)});
    if (i == visits.end()) return;
    auto &v = *i->second;
    auto q = v.normalQueries.find(addr);
    // No query snapshot means that this instruction was beyond BAC's scanned
    // range. Preserve that unknown rather than consulting the current BTB.
    bool missing = q != v.normalQueries.end() && !q->second.first && !q->second.second;
    const auto old = v.branches.find(addr);
    const auto metadataType = old == v.branches.end() ? BranchType::NoBranch : old->second.type;
    branch(v, addr, getBranchType(inst), missing);
    auto &b = v.branches[addr]; b.decode = curTick();
    if (missing && !b.metadata && old == v.branches.end() &&
        (b.type == BranchType::DirectCond || b.type == BranchType::DirectUncond ||
         b.type == BranchType::CallDirect) && v.epoch == epoch)
        ++stats.uncoveredUnknown;
    if (b.metadata) {
        auto target = inst->branchTarget(pc);
        bool mismatch = getBranchType(inst) != metadataType || !target || target->instAddr() != b.target;
        if (mismatch) { ++stats.metadataMismatch; fatal("Ideal metadata disagrees with live predecode at %#x", addr); }
    }
    pending[{tc->threadId(), seq}] = {i->second, addr};
}

void IdealFecBtb::committed(ThreadID tid, uint64_t seq, Addr pc,
                           const StaticInstPtr &inst, bool actual)
{
    auto context_it = contexts.find(tid);
    if (context_it == contexts.end()) return;
    ThreadContext *tc = context_it->second;
    auto i = pending.find({tid, seq});
    if (i != pending.end()) {
        fatal_if(i->second.pc != pc, "Ideal commit sequence/PC association mismatch");
        auto &v = *i->second.visit;
        auto &b = v.branches.at(pc);
        fatal_if(b.metadata && b.actual != -1, "Ideal hit committed after terminal closure");
        b.commit = curTick(); b.actual = actual;
        if (v.epoch == epoch && b.metadata) {
            --stats.unresolvedMetadataHits;
            if (b.predicted && actual) ++stats.predTakenActualTaken;
            else if (b.predicted && !actual) ++stats.predTakenActualNotTaken;
            else if (!b.predicted && actual) ++stats.predNotTakenActualTaken;
            else ++stats.predNotTakenActualNotTaken;
            if (actual) {
                ++stats.counterfactualMetadataTaken;
                if (b.predicted) ++stats.takenRecovered;
            }
        }
        openHits.erase({v.id, pc});
        writeVisit(v); writeBranch(v, b); pending.erase(i);
    }
    if (getBranchType(inst) == BranchType::DirectCond) {
        auto &line = lines[{context(tc), pc & ~Addr(63)}];
        if (refresh(tc, pc & ~Addr(63), line))
            history[{context(tc), pc, line.version}] = actual;
    }
}

void IdealFecBtb::squashed(ThreadID tid, uint64_t seq, Addr pc)
{
    auto i = pending.find({tid, seq});
    if (i == pending.end() || i->second.pc != pc) return;
    auto &v = *i->second.visit;
    auto b = v.branches.find(pc);
    if (b != v.branches.end()) squashBranch(v, b->second);
    pending.erase(i);
}

void IdealFecBtb::discarded(ThreadID tid, uint64_t seq)
{
    auto i = pending.find({tid, seq});
    if (i == pending.end()) return;
    squashed(tid, seq, i->second.pc);
}

void IdealFecBtb::squashBranch(Visit &v, Branch &b)
{
    if (!b.metadata || b.actual != -1) return;
    b.actual = -2;
    b.squash = curTick();
    if (v.epoch == epoch) {
        ++stats.squashedMetadataHits;
        --stats.unresolvedMetadataHits;
    }
    openHits.erase({v.id, b.pc});
    writeBranch(v, b);
}

void IdealFecBtb::demand(ThreadID tid, uint64_t ftq, Addr va, Addr pa, bool miss)
{
    auto i = visits.find({tid, ftq, va & ~Addr(63)});
    if (i == visits.end()) { ++stats.demandUnmatched; return; }
    auto &v = *i->second;
    if (v.epoch == epoch) {
        ++stats.demandEvents;
        if (!v.demand) ++stats.demandVisits;
    }
    v.demand = true;
    row("demands", {int64_t(++nextDemand), int64_t(v.id), int64_t(va & ~Addr(63)),
        int64_t(pa & ~Addr(63)), miss, int64_t(curTick()), int64_t(epoch)});
}

void IdealFecBtb::writeVisit(const Visit &v)
{
    const auto &[tid, space, mode, cs] = v.context;
    row("visits", {int64_t(v.id), tid, int64_t(space), int64_t(mode), int64_t(cs),
        int64_t(v.ftq), int64_t(v.line), int64_t(v.version), v.sources, int64_t(v.epoch),
        int64_t(v.query), int64_t(v.selected), v.branch, v.miss, v.conditional, v.demand, v.closed});
}
void IdealFecBtb::writeBranch(const Visit &v, const Branch &b)
{
    row("branches", {int64_t(v.id), int64_t(b.pc), int64_t(b.type), b.miss, b.metadata,
        b.predicted, b.history, int64_t(b.target), int64_t(b.query), int64_t(b.ready),
        int64_t(b.decode), int64_t(b.commit), b.actual, int64_t(b.squash)});
}
void IdealFecBtb::close(ThreadID tid, uint64_t ftq)
{
    for (auto i = visits.begin(); i != visits.end();) {
        if (std::get<0>(i->first) == tid && std::get<1>(i->first) == ftq) {
            auto &v = *i->second;
            v.closed = true;
            for (const auto &[pc, b] : v.branches) writeBranch(v, b);
            writeVisit(v);
            i = visits.erase(i);
        } else ++i;
    }
}
void IdealFecBtb::squash(ThreadID tid, uint64_t ftq)
{
    // FTQ squash cancels early predictions that have not reached predecode.
    // Decoded instructions have distinct dynamic sequence numbers and close
    // through BPU/CPU squash probes; the redirecting branch can still commit.
    for (const auto &[key, ptr] : visits) {
        if (std::get<0>(key) == tid && std::get<1>(key) == ftq) {
            for (auto &[pc, b] : ptr->branches)
                if (!b.decode) squashBranch(*ptr, b);
        }
    }
    close(tid, ftq);
}
void IdealFecBtb::flush()
{
    for (const auto &[key, ptr] : visits) {
        writeVisit(*ptr);
        for (const auto &[pc, b] : ptr->branches) writeBranch(*ptr, b);
    }
    for (const auto &[key, ptr] : openHits) {
        writeVisit(*ptr);
        writeBranch(*ptr, ptr->branches.at(key.second));
    }
    sql("COMMIT; BEGIN;");
}
void IdealFecBtb::reset()
{
    flush(); ++epoch; row("epochs", {int64_t(epoch), int64_t(curTick())});
    // Warmup metadata and committed direction survive. Pending visits keep
    // their original epoch, so no pre-ROI lookup becomes a measurement hit.
}

void IdealFecBtb::directedTest(ThreadContext *tc, Addr base)
{
    auto seed = [&](Addr addr) {
        auto pc = std::unique_ptr<PCStateBase>(tc->getIsaPtr()->newPCState(addr));
        observe(tc, *pc);
    };
    seed(base); seed(base + 62); seed(base + 80);
    select(tc, base, 0); select(tc, base + 64, 1); select(tc, base + 192, 4);
    auto check = [&](Addr pc, BranchType type, unsigned size, Addr target) {
        const auto *m = lookup(0, pc);
        fatal_if(!m || getBranchType(m->inst) != type || m->length != size ||
                 m->target->instAddr() != target,
                 "Directed decode fixture mismatch at %#x", pc);
    };
    check(base, BranchType::DirectCond, 2, base + 16);
    check(base + 2, BranchType::CallDirect, 5, base + 64);
    check(base + 7, BranchType::DirectUncond, 2, base + 32);
    check(base + 62, BranchType::DirectUncond, 5, base + 128);
    check(base + 80, BranchType::DirectCond, 2, base + 96);
    fatal_if(lookup(0, base + 32) || lookup(0, base + 64) || lookup(0, base + 192),
             "Return, operand bytes or unknown boundary incorrectly covered");
    const auto *m = lookup(0, base);
    for (unsigned n = 0; n < 3; ++n) {
        fatal_if(!query(tc, 100 + n, base, false, false), "Missing cold/history fallback");
        auto v = visits.at({0, 100 + n, base});
        fatal_if(v->branches.at(base).history != (n == 0 ? -1 : int(n == 2)),
                 "Committed-only cold/history classification failed");
        prediction(0, 100 + n, base, n != 0);
        decoded(tc, 100 + n, n + 1, *m->pc, m->inst);
        committed(tc->threadId(), n + 1, m->pc->instAddr(), m->inst,
                  n != 0);
        close(0, 100 + n);
    }
    fatal_if(query(tc, 103, base, true, false) || query(tc, 103, base, false, true),
             "Ideal fallback replaced a main/victim hit");
    close(0, 103);
    select(tc, base, 1); // same source line selected as both base and mask
    query(tc, 104, base, false, false);
    query(tc, 104, base + 16, false, false);
    auto v = visits.at({0, 104, base});
    fatal_if(v->sources != 3 || !v->miss || !v->conditional || v->branches.size() != 2,
             "Repeat miss visit/source union failed");
    demand(0, 104, base, base, false); demand(0, 104, base, base, true);
    close(0, 104);
    const auto unclosed = stats.unresolvedMetadataHits.value();
    const auto canceled = stats.squashedMetadataHits.value();
    // An early wrong-path hit can be squashed without ever being decoded.
    query(tc, 110, base, false, false); prediction(0, 110, base, false);
    squash(0, 110); squash(0, 110);
    fatal_if(stats.squashedMetadataHits.value() != canceled + 1 ||
             stats.unresolvedMetadataHits.value() != unclosed,
             "Undecoded hit squash did not close exactly once");
    // FTQ removal precedes architectural retirement and is not a squash.
    query(tc, 111, base, false, false); prediction(0, 111, base, false);
    decoded(tc, 111, 11, *m->pc, m->inst); close(0, 111);
    fatal_if(stats.unresolvedMetadataHits.value() != unclosed + 1,
             "FTQ removal prematurely closed a hit");
    committed(0, 11, base, m->inst, false);
    fatal_if(stats.unresolvedMetadataHits.value() != unclosed,
             "Post-FTQ commit left an unresolved hit");
    // A decoded hit also closes once if both CPU and BPU report its squash.
    query(tc, 112, base, false, false); prediction(0, 112, base, false);
    decoded(tc, 112, 12, *m->pc, m->inst); close(0, 112);
    discarded(0, 12); squashed(0, 12, base);
    fatal_if(stats.squashedMetadataHits.value() != canceled + 2 ||
             stats.unresolvedMetadataHits.value() != unclosed,
             "Decoded hit squash did not close exactly once");
    // Restore the committed taken history expected at the ROI boundary.
    committed(0, 13, base, m->inst, true);
    query(tc, 105, base, false, false); prediction(0, 105, base, true);
    decoded(tc, 105, 5, *m->pc, m->inst);
    const auto old_epoch = epoch;
    const auto recovered = stats.takenRecovered.value();
    reset();
    fatal_if(epoch != old_epoch + 1 || history.at({context(tc), base, v->version}) != true,
             "ROI reset discarded learned committed direction");
    committed(tc->threadId(), 5, m->pc->instAddr(), m->inst, true);
    close(0, 105);
    fatal_if(stats.takenRecovered.value() != recovered,
             "Pre-ROI lookup incorrectly counted as measurement recovery");
#if USE_X86_ISA
    const RegVal root = tc->readMiscRegNoEffect(X86ISA::misc_reg::Cr3);
    tc->setMiscRegNoEffect(X86ISA::misc_reg::Cr3, root ^ 0x2000);
    fatal_if(lookup(0, base), "Metadata leaked across address spaces");
    tc->setMiscRegNoEffect(X86ISA::misc_reg::Cr3, root);
#endif
    // A changed instruction creates a new version and invalidates old seeds.
    std::vector<uint8_t> original = lines.at({context(tc), base}).bytes;
    uint8_t changed = 0x75;
    TranslatingPortProxy proxy(tc);
    fatal_if(!proxy.tryWriteBlob(base, &changed, 1), "Fixture code change failed");
    query(tc, 106, base, false, false);
    fatal_if(lookup(0, base), "Stale code-version metadata remained visible");
    close(0, 106);
    fatal_if(!proxy.tryWriteBlob(base, original.data(), 1), "Fixture code restore failed");
    select(tc, base, 0); seed(base); select(tc, base, 0);
    fatal_if(!lookup(0, base), "Code re-observation did not restore metadata");
    flush();
}
}
