/* Copyright (c) 2026 */

#include "mem/cache/prefetch/call_region_prefetcher.hh"

#include <algorithm>
#include <cstring>
#include <memory>
#include <unordered_set>

#include "arch/generic/decoder.hh"
#include "arch/x86/insts/macroop.hh"
#include "base/logging.hh"
#include "cpu/pred/bpred_unit.hh"
#include "cpu/pred/branch_type.hh"
#include "cpu/thread_context.hh"
#include "mem/cache/mshr.hh"
#include "params/CallRegionPrefetcher.hh"
#include "sim/system.hh"

namespace gem5::prefetch
{

CallRegionPrefetcher::CallRegionPrefetcher(const CallRegionPrefetcherParams &p)
    : Base(p), stats(this), cpu(p.cpu), fecBtbOwner(p.fec_btb_owner),
      fecBtbDecoder(p.fec_btb_decoder), enabled(p.crft_enable),
      usePhrContext(p.use_phr_context),
      markReqAsPrefetch(p.mark_req_as_prefetch),
      squashPrefetches(p.squash_prefetches), cacheSnoop(p.cache_snoop),
      latency(cyclesToTicks(p.latency)), pfqSize(p.pfq_size),
      tqSize(p.tq_size), dataPrefetchLimit(p.data_prefetch_limit),
      targetPrefetchLimit(p.target_prefetch_limit),
      requestBudgetLimit(p.request_budget), highCostCycles(p.high_cost_cycles),
      table(std::make_unique<CallRegionFootprintTable>(
          p.crft_sets, p.crft_assoc, p.data_slots, p.conditional_positions))
{
    fatal_if(blkSize != LineBytes,
             "CallRegionPrefetcher requires 64-byte instruction cache lines");
    fatal_if(!cpu, "CallRegionPrefetcher requires a CPU");
    fatal_if(dataPrefetchLimit == 0 || targetPrefetchLimit == 0 ||
             requestBudgetLimit == 0 || pfqSize == 0 || tqSize == 0,
             "CallRegionPrefetcher queue and request limits must be non-zero");
    fatal_if(fecBtbOwner && fecBtbOwner->fecBtbEnabled() && !fecBtbDecoder,
             "CRFT FEC-BTB operation requires an instruction decoder");
}

void
CallRegionPrefetcher::ftqInsert(const o3::FetchTargetPtr &ft)
{
    if (!enabled || !ft)
        return;

    for (const auto *history : ft->bpuHistories) {
        if (!history || !history->call || !history->target)
            continue;

        const Addr call_pc = history->pc;
        const Addr callee = history->target->instAddr();
        const bool context_valid = history->contextPathHashValid;
        const uint64_t context_hash = context_valid ?
            history->contextPathHash : 0;
        if (usePhrContext) {
            if (context_valid)
                ++stats.phrSnapshots;
            else
                ++stats.phrMissing;
        }
        auto &triggers = triggerCalls[ft->getTid()];
        triggers.push_back({call_pc, callee, context_hash, context_valid,
                            ft->ftNum()});
        constexpr size_t maxTriggerCalls = 256;
        if (triggers.size() > maxTriggerCalls)
            triggers.erase(triggers.begin());
        const auto result = table->lookup(call_pc, callee,
                                           usePhrContext ? context_hash : 0);
        stats.lookups++;
        if (!result) {
            stats.misses++;
            if (usePhrContext && context_valid)
                ++stats.phrLookupMisses;
            continue;
        }
        stats.hits++;

        Invocation invocation;
        invocation.id = nextInvocation++;
        invocation.tid = ft->getTid();
        invocation.ftn = ft->ftNum();
        invocation.callPc = call_pc;
        invocation.regionBase = result->regionBase;
        invocation.contextHash = result->contextHash;
        invocation.slots = result->slots;

        const size_t pressure = pfq.size() + translationq.size();
        invocation.requestBudget = pressure < 16 ?
            std::min<unsigned>(4, requestBudgetLimit) : pressure < 32 ?
            std::min<unsigned>(2, requestBudgetLimit) : pressure < 48 ?
            std::min<unsigned>(1, requestBudgetLimit) : 0;
        auto [it, inserted] = invocations.emplace(invocation.id, invocation);
        (void)inserted;
        auto &state = it->second;

        for (const auto &slot : state.slots) {
            if (!slot.valid || state.dataIssued >= dataPrefetchLimit ||
                state.totalIssued >= state.requestBudget)
                continue;
            const Addr address = state.regionBase +
                (slot.segment ? RegionBytes : 0) +
                slot.dataPos * LineBytes;
            if (enqueueVirtual(address, state.tid, state.ftn, state.id)) {
                ++state.dataIssued;
                ++state.totalIssued;
                ++state.pendingRequests;
                stats.dataPrefetches++;
            } else if (state.totalIssued >= state.requestBudget) {
                stats.budgetDrops++;
            }
        }
        if (state.requestBudget == 0 || state.totalIssued == 0)
            invocations.erase(state.id);
    }
}

void
CallRegionPrefetcher::ftqSquash(const o3::FetchTargetPtr &ft)
{
    if (!ft)
        return;

    for (auto it = invocations.begin(); it != invocations.end();) {
        if (it->second.ftn == ft->ftNum())
            it = invocations.erase(it);
        else
            ++it;
    }
    for (auto &triggers : triggerCalls) {
        triggers.erase(std::remove_if(triggers.begin(), triggers.end(),
            [ft](const auto &trigger) { return trigger.ftn == ft->ftNum(); }),
            triggers.end());
    }
    if (!squashPrefetches)
        return;

    for (auto it = pfq.begin(); it != pfq.end();) {
        if (it->ftn == ft->ftNum()) {
            issued.erase(it->req.get());
            delete it->pkt;
            it = pfq.erase(it);
        } else {
            ++it;
        }
    }
    for (auto &request : translationq) {
        if (request.ftn == ft->ftNum())
            request.canceled = true;
    }
}

void
CallRegionPrefetcher::commit(const o3::DynInstPtr &inst)
{
    if (!enabled || !inst)
        return;
    const ThreadID tid = inst->threadNumber;
    if (tid == InvalidThreadID || tid >= o3::MaxThreads)
        return;

    // A committed instruction is the correct-path confirmation for all fetch
    // requests that supplied its bytes. Train before changing the call stack,
    // so the line containing a call/return is attributed to its caller.
    for (const auto &request : inst->fecFetchRequests) {
        if (!request)
            continue;
        auto pending = pendingMisses[tid].find(request.get());
        if (pending == pendingMisses[tid].end())
            continue;
        ++stats.commitMatches;
        if (!pending->second.finalized) {
            pending->second.finalized = true;
            trainMiss(pending->second, tid);
        }
        auto line = pendingMissLines[tid].find(pending->second.vline);
        if (line != pendingMissLines[tid].end()) {
            auto &requests = line->second;
            requests.erase(std::remove(requests.begin(), requests.end(),
                                       request.get()), requests.end());
            if (requests.empty())
                pendingMissLines[tid].erase(line);
        }
        pendingMisses[tid].erase(pending);
    }

    // Ordinary demand I-cache misses do not always carry the FEC request
    // pointer into the committed instruction. Match the committed PC line
    // as a fallback so training does not depend on that metadata.
    const Addr committedLine = blockAddress(inst->pcState().instAddr());
    auto pendingLine = pendingMissLines[tid].find(committedLine);
    if (pendingLine != pendingMissLines[tid].end()) {
        auto requests = std::move(pendingLine->second);
        pendingMissLines[tid].erase(pendingLine);
        for (const auto *request : requests) {
            auto pending = pendingMisses[tid].find(request);
            if (pending == pendingMisses[tid].end())
                continue;
            if (!pending->second.finalized) {
                ++stats.commitMatches;
                pending->second.finalized = true;
                trainMiss(pending->second, tid);
            }
            pendingMisses[tid].erase(pending);
        }
    }

    auto &stack = callStacks[tid];
    const Addr pc = inst->pcState().instAddr();
    if (inst->isSyscall()) {
        stack.clear();
        branchLines[tid].clear();
        return;
    }
    if (inst->isCall()) {
        Addr callee = MaxAddr;
        if (inst->isDirectCtrl()) {
            if (const auto target = inst->staticInst->branchTarget(inst->pcState()))
                callee = target->instAddr();
        } else if (inst->readPredTaken()) {
            callee = inst->readPredTarg().instAddr();
        }
        stack.push_back({pc, callee});
        return;
    }
    if (inst->isReturn()) {
        if (!stack.empty())
            stack.pop_back();
        return;
    }
    if (!inst->isCondCtrl() || !inst->isDirectCtrl() ||
        !inst->pcState().branching() || stack.empty())
        return;

    const auto &frame = stack.back();
    if (frame.callee == MaxAddr)
        return;
    const Addr region = CallRegionFootprintTable::regionBase(frame.callee);
    const Addr line = blockAddress(pc);
    if (line < region || line - region >= RegionBytes * 2)
        return;
    auto &branches = branchLines[tid][line];
    if (branches.callPc != frame.callPc) {
        branches = BranchLine{};
        branches.callPc = frame.callPc;
    }
    const uint8_t position = static_cast<uint8_t>(pc & (LineBytes - 1));
    if (std::find(branches.positions.begin(),
                  branches.positions.begin() + branches.count,
                  position) == branches.positions.begin() + branches.count) {
        if (branches.count < CallRegionFootprintTable::ConditionalPositions)
            branches.positions[branches.count++] = position;
    }
    constexpr size_t maxLineObservations = 2048;
    if (branchLines[tid].size() > maxLineObservations)
        branchLines[tid].erase(branchLines[tid].begin());
}

void
CallRegionPrefetcher::trainMiss(Miss &miss, ThreadID tid)
{
    if (!miss.hasStallContext) {
        ++stats.contextMisses;
        return;
    }
    if (miss.decodeStallCycles <= highCostCycles)
        return;
    ++stats.highCostCandidates;
    if (miss.callPc == MaxAddr || miss.callee == MaxAddr ||
        miss.vline == MaxAddr)
        return;
    if (usePhrContext && !miss.contextValid) {
        ++stats.phrMissing;
        return;
    }

    std::vector<uint8_t> positions;
    auto branch = branchLines[tid].find(miss.vline);
    if (branch != branchLines[tid].end() && branch->second.callPc == miss.callPc)
        positions.assign(branch->second.positions.begin(),
                         branch->second.positions.begin() + branch->second.count);
    stats.trainEvents++;
    if (usePhrContext)
        ++stats.phrTraining;
    if (table->train(miss.callPc, miss.callee, miss.vline, positions,
                     usePhrContext ? miss.contextHash : 0))
        stats.trainAccepted++;
    if (branch != branchLines[tid].end())
        branchLines[tid].erase(branch);
}

void
CallRegionPrefetcher::decodeStall(const RequestPtr &request)
{
    if (!request || !request->hasContextId())
        return;
    const ThreadID tid = cpu->contextToThread(request->contextId());
    if (tid >= o3::MaxThreads)
        return;
    auto it = pendingMisses[tid].find(request.get());
    if (it != pendingMisses[tid].end()) {
        ++it->second.decodeStallCycles;
        ++stats.decodeStallEvents;
    }
}

void
CallRegionPrefetcher::backendStall(const RequestPtr &request)
{
    if (!request || !request->hasContextId())
        return;
    const ThreadID tid = cpu->contextToThread(request->contextId());
    if (tid >= o3::MaxThreads)
        return;
    auto it = pendingMisses[tid].find(request.get());
    if (it != pendingMisses[tid].end()) {
        it->second.backendStalled = true;
        ++stats.backendStallEvents;
    }
}

void
CallRegionPrefetcher::notify(const CacheAccessProbeArg &arg,
                             const PrefetchInfo &pfi)
{
    if (!enabled || !pfi.isCacheMiss() || !arg.pkt || !arg.pkt->req)
        return;
    const auto &request = arg.pkt->req;
    if (!request->isInstFetch() || request->isPrefetch() ||
        !request->hasPC() || !request->hasContextId())
        return;
    const ThreadID tid = cpu->contextToThread(request->contextId());
    if (tid >= o3::MaxThreads)
        return;
    ++stats.icacheMissesObserved;
    Miss miss;
    miss.request = request;
    miss.vline = blockAddress(request->hasVaddr() ? request->getVaddr() :
                              request->getPC());
    miss.pline = request->hasPaddr() ? blockAddress(request->getPaddr()) :
                                      MaxAddr;
    const auto belongsToRegion = [this, &miss](Addr callee) {
        if (callee == MaxAddr)
            return false;
        const Addr region = CallRegionFootprintTable::regionBase(callee);
        return miss.vline >= region &&
            miss.vline - region < RegionBytes * 2;
    };
    // The first miss in a callee can be observed before the call commits.
    // Prefer the speculative FTQ call trigger for that case; fall back to
    // the committed stack for misses observed later in the invocation.
    for (auto it = triggerCalls[tid].rbegin();
         it != triggerCalls[tid].rend(); ++it) {
        if (!belongsToRegion(it->callee))
            continue;
        miss.callPc = it->callPc;
        miss.callee = it->callee;
        miss.contextHash = it->contextHash;
        miss.contextValid = it->contextValid;
        miss.hasStallContext = true;
        break;
    }
    if (!miss.hasStallContext && !callStacks[tid].empty()) {
        const auto &frame = callStacks[tid].back();
        if (belongsToRegion(frame.callee)) {
            miss.callPc = frame.callPc;
            miss.callee = frame.callee;
            miss.hasStallContext = true;
        }
    }
    pendingMisses[tid][request.get()] = std::move(miss);
    pendingMissLines[tid][pendingMisses[tid][request.get()].vline].push_back(
        request.get());
}

void
CallRegionPrefetcher::notifyFill(const CacheAccessProbeArg &arg)
{
    if (!enabled || !arg.pkt)
        return;

    auto markDemand = [this](const Packet *packet) {
        if (!packet || !packet->req || !packet->req->hasContextId())
            return;
        const ThreadID tid = cpu->contextToThread(packet->req->contextId());
        if (tid >= o3::MaxThreads)
            return;
        auto it = pendingMisses[tid].find(packet->req.get());
        if (it != pendingMisses[tid].end())
            it->second.refill = curTick();
    };
    markDemand(arg.pkt);
    if (arg.mshr) {
        for (const auto *target : arg.mshr->getServiceableTargetPackets(arg.pkt))
            markDemand(target);
    }

    std::vector<const Packet *> candidates;
    candidates.push_back(arg.pkt);
    if (arg.mshr) {
        for (const auto *target : arg.mshr->getServiceableTargetPackets(arg.pkt))
            candidates.push_back(target);
    }
    std::unordered_set<const Request *> seen;
    for (const auto &packet : candidates) {
        if (!packet || !packet->req || !seen.insert(packet->req.get()).second)
            continue;
        auto it = issued.find(packet->req.get());
        if (it == issued.end())
            continue;
        const IssuedInfo info = it->second;
        issued.erase(it);
        if (packet->hasData() && packet->getSize() >= LineBytes &&
            info.tid < o3::MaxThreads) {
            const Addr paddr = blockAddress(packet->getAddr());
            auto va = paToVa[info.tid].find(paddr);
            if (va != paToVa[info.tid].end())
                predecodeLine(info.tid, va->second,
                              packet->getConstPtr<uint8_t>(), LineBytes,
                              info.invocation);
        }
        requestCompleted(info.invocation);
    }
}

void
CallRegionPrefetcher::requestCompleted(uint64_t invocation)
{
    if (!invocation)
        return;
    auto it = invocations.find(invocation);
    if (it == invocations.end())
        return;
    if (it->second.pendingRequests)
        --it->second.pendingRequests;
    if (!it->second.pendingRequests)
        invocations.erase(it);
}

CallRegionPrefetcher::PrefetchRequest::PrefetchRequest(
    CallRegionPrefetcher &owner_, Addr address_, ThreadID tid_,
    o3::FTSeqNum ftn_, uint64_t invocation_)
    : owner(owner_), address(address_), tid(tid_), ftn(ftn_),
      invocation(invocation_)
{
    req = std::make_shared<Request>(address, owner.blkSize, Request::INST_FETCH,
                                    owner.requestorId, address,
                                    owner.cpu->getContext(tid)->contextId());
    if (owner.markReqAsPrefetch)
        req->setFlags(Request::PREFETCH);
}

void
CallRegionPrefetcher::PrefetchRequest::createPkt()
{
    req->taskId(context_switch_task_id::Prefetcher);
    pkt = new Packet(req, MemCmd::HardPFReq);
    pkt->allocate();
}

void
CallRegionPrefetcher::PrefetchRequest::startTranslation()
{
    assert(owner.mmu != nullptr);
    auto *tc = owner.system->threads[req->contextId()];
    owner.mmu->translateTiming(req, tc, this, BaseMMU::Execute);
}

void
CallRegionPrefetcher::PrefetchRequest::finish(
    const Fault &fault, const RequestPtr &, ThreadContext *, BaseMMU::Mode)
{
    owner.translationComplete(this, fault != NoFault);
}

bool
CallRegionPrefetcher::enqueueVirtual(Addr address, ThreadID tid,
                                     o3::FTSeqNum ftn, uint64_t invocation)
{
    if (!enabled || !mmu || tid == InvalidThreadID || tid >= cpu->numContexts() ||
        translationq.size() >= tqSize)
        return false;
    const auto duplicate = [address](const auto &request) {
        return request.address == address;
    };
    if (std::find_if(pfq.begin(), pfq.end(), duplicate) != pfq.end() ||
        std::find_if(translationq.begin(), translationq.end(), duplicate) !=
            translationq.end())
        return false;
    translationq.emplace_back(*this, address, tid, ftn, invocation);
    ++stats.translationRequests;
    translationq.back().startTranslation();
    return true;
}

void
CallRegionPrefetcher::translationComplete(PrefetchRequest *request, bool failed)
{
    auto it = std::find_if(translationq.begin(), translationq.end(),
        [request](const auto &candidate) { return &candidate == request; });
    if (it == translationq.end())
        return;
    const uint64_t invocation = it->invocation;
    bool queued = false;
    if (failed) {
        ++stats.translationFailures;
    } else {
        ++stats.translationSuccess;
        const Addr paddr = blockAddress(it->req->getPaddr());
        if (!it->canceled && !it->req->isUncacheable() &&
            (!cacheSnoop || !cache ||
             (!cache->inCache(paddr, it->req->isSecure()) &&
              !cache->inMissQueue(paddr, it->req->isSecure()))) &&
            pfq.size() < pfqSize) {
            paToVa[it->tid][paddr] = blockAddress(it->address);
            it->createPkt();
            it->readyTime = curTick() + latency;
            pfq.push_back(*it);
            queued = true;
        }
    }
    if (!queued)
        requestCompleted(invocation);
    translationq.erase(it);
}

PacketPtr
CallRegionPrefetcher::getPacket()
{
    if (pfq.empty() || pfq.front().readyTime > curTick())
        return nullptr;
    auto request = std::move(pfq.front());
    pfq.pop_front();
    if (request.pkt) {
        issued[request.req.get()] =
            IssuedInfo{request.tid, request.invocation != 0,
                       request.invocation, request.address};
    }
    return request.pkt;
}

Tick
CallRegionPrefetcher::nextPrefetchReadyTime() const
{
    return pfq.empty() ? MaxTick : pfq.front().readyTime;
}

void
CallRegionPrefetcher::notifyPrefetchDropped(const PacketPtr &pkt)
{
    if (!pkt || !pkt->req)
        return;
    auto it = issued.find(pkt->req.get());
    if (it == issued.end())
        return;
    const uint64_t invocation = it->second.invocation;
    issued.erase(it);
    requestCompleted(invocation);
}

void
CallRegionPrefetcher::notifyPrefetchIssued(const PacketPtr &pkt)
{
    if (!pkt || !pkt->req || pkt->req->requestorId() != requestorId)
        return;
    prefetchStats.pfIssued++;
    issuedPrefetches++;
}

void
CallRegionPrefetcher::predecodeLine(ThreadID tid, Addr vaddr,
                                    const uint8_t *data, size_t size,
                                    uint64_t invocationId)
{
    auto invocation = invocations.find(invocationId);
    if (invocation == invocations.end() || !fecBtbDecoder ||
        tid == InvalidThreadID || tid >= cpu->numContexts())
        return;
    ThreadContext *tc = cpu->getContext(tid);
    auto *liveDecoder = tc->getDecoderPtr();
    if (!liveDecoder)
        return;
    fecBtbDecoder->takeOverFrom(liveDecoder);
    fecBtbDecoder->reset();
    std::unique_ptr<PCStateBase> pc(tc->getIsaPtr()->newPCState(vaddr));
    const Addr lineEnd = vaddr + size;
    const size_t chunk = fecBtbDecoder->moreBytesSize();
    if (!chunk)
        return;

    struct DecodedBranch {
        StaticInstPtr inst;
        std::unique_ptr<PCStateBase> pc;
    };
    std::vector<DecodedBranch> branches;
    while (pc->instAddr() < lineEnd) {
        fecBtbDecoder->reset();
        Addr fetch = pc->instAddr() & fecBtbDecoder->pcMask();
        bool decoded = false;
        while (fetch >= vaddr && fetch + chunk <= lineEnd) {
            std::memcpy(fecBtbDecoder->moreBytesPtr(), data + fetch - vaddr,
                        chunk);
            fecBtbDecoder->moreBytes(*pc, fetch);
            if (!fecBtbDecoder->instReady()) {
                fetch += chunk;
                continue;
            }
            const Addr oldPc = pc->instAddr();
            StaticInstPtr inst = fecBtbDecoder->decode(*pc);
            if (!inst)
                break;
            const auto collect = [&branches, &inst, &pc](const StaticInstPtr &item) {
                if (branch_prediction::getBranchType(item) !=
                    branch_prediction::BranchType::NoBranch)
                    branches.push_back({item,
                        std::unique_ptr<PCStateBase>(pc->clone())});
            };
            if (inst->isMacroop()) {
                const auto *macroop =
                    dynamic_cast<const X86ISA::MacroopBase *>(inst.get());
                if (macroop) {
                    constexpr unsigned maxMicroops = 256;
                    for (MicroPC micro = 0; micro < maxMicroops; ++micro) {
                        StaticInstPtr microop = inst->fetchMicroop(micro);
                        if (!microop)
                            break;
                        collect(microop);
                        if (microop->isLastMicroop())
                            break;
                    }
                }
                pc->advance();
            } else {
                collect(inst);
                inst->advancePC(*pc);
            }
            decoded = true;
            if (pc->instAddr() <= oldPc)
                return;
            break;
        }
        if (!decoded)
            break;
    }

    const Addr line = blockAddress(vaddr);
    const Addr region = invocation->second.regionBase;
    if (line < region || line - region >= RegionBytes * 2)
        return;
    const bool segment = line >= region + RegionBytes;
    const Addr distance = segment ? line - region - RegionBytes : line - region;
    const unsigned linePos = distance / LineBytes;
    const CallRegionFootprintTable::Slot *slot = nullptr;
    for (const auto &candidate : invocation->second.slots) {
        if (candidate.valid && candidate.segment == segment &&
            candidate.dataPos == linePos) {
            slot = &candidate;
            break;
        }
    }
    if (!slot)
        return;

    bool conditionalSeen = false;
    for (const auto &branch : branches) {
        const auto type = branch_prediction::getBranchType(branch.inst);
        const Addr branchPc = branch.pc->instAddr();
        const uint8_t position = static_cast<uint8_t>(branchPc & (LineBytes - 1));
        if (type == branch_prediction::BranchType::Return ||
            type == branch_prediction::BranchType::IndirectCond ||
            type == branch_prediction::BranchType::IndirectUncond ||
            type == branch_prediction::BranchType::CallIndirect)
            break;
        if (type == branch_prediction::BranchType::DirectUncond ||
            type == branch_prediction::BranchType::CallDirect) {
            const bool laterConditional = std::any_of(
                slot->conditionalPos.begin(),
                slot->conditionalPos.begin() + slot->conditionalCount,
                [position](uint8_t recorded) { return recorded > position; });
            if (!conditionalSeen && laterConditional && fecBtbOwner &&
                fecBtbOwner->predecodeFecBtbBranch(tid, branch.inst,
                                                   *branch.pc, false))
                ++stats.btbUpdates;
            break;
        }
        if (type != branch_prediction::BranchType::DirectCond)
            continue;
        const bool recorded = std::find(
            slot->conditionalPos.begin(),
            slot->conditionalPos.begin() + slot->conditionalCount,
            position) != slot->conditionalPos.begin() + slot->conditionalCount;
        if (!recorded)
            continue;
        conditionalSeen = true;
        if (fecBtbOwner && fecBtbOwner->predecodeFecBtbBranch(
                tid, branch.inst, *branch.pc, false))
            ++stats.btbUpdates;
        auto &state = invocation->second;
        if (state.targetIssued >= targetPrefetchLimit ||
            state.totalIssued >= state.requestBudget)
            continue;
        const auto target = branch.inst->branchTarget(*branch.pc);
        if (target && target->instAddr() != MaxAddr &&
            enqueueVirtual(target->instAddr(), state.tid, state.ftn, state.id)) {
            ++state.targetIssued;
            ++state.totalIssued;
            ++state.pendingRequests;
            ++stats.targetPrefetches;
        } else if (state.totalIssued >= state.requestBudget) {
            ++stats.budgetDrops;
        }
    }
}

void
CallRegionPrefetcher::regProbeListeners()
{
    // Multi and SimObject initialization can both register a child.
    if (!cacheListeners.empty())
        return;
    fatal_if(!probeManager,
             "CallRegionPrefetcher must be attached to an instruction cache");
    using CacheListener = ProbeListenerArgFunc<CacheAccessProbeArg>;
    cacheListeners.push_back(probeManager->connect<CacheListener>("Miss",
        [this](const auto &arg) {
            if (!arg.pkt || !arg.pkt->req ||
                arg.pkt->req->isPrefetch() ||
                !arg.pkt->req->isInstFetch() ||
                !arg.pkt->req->hasPaddr())
                return;
            const Addr address = useVirtualAddresses &&
                arg.pkt->req->hasVaddr() ? arg.pkt->req->getVaddr() :
                arg.pkt->req->getPaddr();
            PrefetchInfo pfi(arg.pkt, address, true);
            notify(arg, pfi);
        }));
    cacheListeners.push_back(probeManager->connect<CacheListener>("Fill",
        [this](const auto &arg) { notifyFill(arg); }));
    cacheListeners.push_back(probeManager->connect<CacheListener>("Hit",
        [this](const auto &arg) { probeNotify(arg, false); }));
    if (!cpu)
        return;
    using FTListener = ProbeListenerArgFunc<o3::FetchTargetPtr>;
    listeners.push_back(cpu->getProbeManager()->connect<FTListener>(
        "FTQInsert", [this](const auto &ft) { ftqInsert(ft); }));
    listeners.push_back(cpu->getProbeManager()->connect<FTListener>(
        "FTQSquash", [this](const auto &ft) { ftqSquash(ft); }));
    using InstListener = ProbeListenerArgFunc<o3::DynInstPtr>;
    listeners.push_back(cpu->getProbeManager()->connect<InstListener>(
        "Commit", [this](const auto &inst) { commit(inst); }));
    using RequestListener = ProbeListenerArgFunc<RequestPtr>;
    listeners.push_back(cpu->getProbeManager()->connect<RequestListener>(
        "DecodeIcacheStall", [this](const auto &request) {
            decodeStall(request);
        }));
    listeners.push_back(cpu->getProbeManager()->connect<RequestListener>(
        "BackendStall", [this](const auto &request) {
            backendStall(request);
        }));
}

CallRegionPrefetcher::Stats::Stats(statistics::Group *parent)
    : statistics::Group(parent),
      ADD_STAT(lookups, statistics::units::Count::get(), "CRFT lookups"),
      ADD_STAT(hits, statistics::units::Count::get(), "CRFT lookup hits"),
      ADD_STAT(misses, statistics::units::Count::get(), "CRFT lookup misses"),
      ADD_STAT(trainEvents, statistics::units::Count::get(),
               "High-cost CRFT training events"),
      ADD_STAT(trainAccepted, statistics::units::Count::get(),
               "Accepted CRFT training events"),
      ADD_STAT(dataPrefetches, statistics::units::Count::get(),
               "CRFT data-line prefetches"),
      ADD_STAT(targetPrefetches, statistics::units::Count::get(),
               "CRFT conditional-target prefetches"),
      ADD_STAT(btbUpdates, statistics::units::Count::get(),
               "CRFT FEC-BTB updates"),
      ADD_STAT(budgetDrops, statistics::units::Count::get(),
               "CRFT request-budget drops"),
      ADD_STAT(translationRequests, statistics::units::Count::get(),
               "CRFT translation requests"),
      ADD_STAT(translationSuccess, statistics::units::Count::get(),
               "CRFT successful translations"),
      ADD_STAT(translationFailures, statistics::units::Count::get(),
               "CRFT failed translations"),
      ADD_STAT(icacheMissesObserved, statistics::units::Count::get(),
               "Instruction cache misses observed by CRFT"),
      ADD_STAT(decodeStallEvents, statistics::units::Count::get(),
               "Decode stall notifications matched to CRFT misses"),
      ADD_STAT(backendStallEvents, statistics::units::Count::get(),
               "Backend stall notifications matched to CRFT misses"),
      ADD_STAT(commitMatches, statistics::units::Count::get(),
               "CRFT misses matched while committing"),
      ADD_STAT(contextMisses, statistics::units::Count::get(),
               "CRFT commit matches without a call context"),
      ADD_STAT(phrSnapshots, statistics::units::Count::get(),
               "CRFT calls with a valid PHR snapshot"),
      ADD_STAT(phrMissing, statistics::units::Count::get(),
               "CRFT calls or trainings without a PHR snapshot"),
      ADD_STAT(phrLookupMisses, statistics::units::Count::get(),
               "CRFT lookup misses with a valid PHR snapshot"),
      ADD_STAT(phrTraining, statistics::units::Count::get(),
               "CRFT trainings keyed by a PHR snapshot"),
      ADD_STAT(highCostCandidates, statistics::units::Count::get(),
               "CRFT misses exceeding the high-cost decode threshold")
{}

} // namespace gem5::prefetch
