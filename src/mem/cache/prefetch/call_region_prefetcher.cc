/* Copyright (c) 2026 */
#include "mem/cache/prefetch/call_region_prefetcher.hh"

#include <algorithm>
#include <cstring>
#include <memory>
#include <unordered_set>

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
      markReqAsPrefetch(p.mark_req_as_prefetch),
      squashPrefetches(p.squash_prefetches), cacheSnoop(p.cache_snoop),
      physicalRequests(p.physical_requests),
      latency(cyclesToTicks(p.latency)),
      estimatedServiceLatency(cyclesToTicks(p.estimated_service_latency)),
      pfqSize(p.pfq_size), tqSize(p.tq_size),
      dataPrefetchLimit(p.data_prefetch_limit),
      targetPrefetchLimit(p.target_prefetch_limit),
      requestBudgetLimit(p.request_budget), highCostCycles(p.high_cost_cycles),
      table(p.crft_sets, p.crft_assoc)
{
    fatal_if(blkSize != LineBytes || !cpu,
             "CRFT requires a CPU and 64-byte instruction cache lines");
    fatal_if(!dataPrefetchLimit || !targetPrefetchLimit || !requestBudgetLimit ||
             !pfqSize || !tqSize || !estimatedServiceLatency,
             "CRFT queue, request and service-latency limits must be nonzero");
    fatal_if(fecBtbOwner && fecBtbOwner->fecBtbEnabled() && !fecBtbDecoder,
             "CRFT FEC-BTB operation requires an instruction decoder");
    stats.pendingCalls.functor([this]() {
        size_t count = 0;
        for (const auto &tracker : calls)
            count += tracker.pendingCount();
        return count;
    });
    stats.pendingCallsPeak.functor([this]() {
        size_t count = 0;
        for (const auto &tracker : calls)
            count += tracker.pendingPeak();
        return count;
    });
    const auto sum = [this](auto member) {
        uint64_t count = 0;
        for (const auto &tracker : calls)
            count += tracker.counts().*member;
        return count;
    };
    stats.pendingCallsObserved.functor([sum]() {
        return sum(&CrftCallLifecycle::observed);
    });
    stats.pendingCallsCommitted.functor([sum]() {
        return sum(&CrftCallLifecycle::committed);
    });
    stats.pendingCallsPruned.functor([sum]() {
        return sum(&CrftCallLifecycle::discarded);
    });
    stats.pendingCallsSquashed.functor([sum]() {
        return sum(&CrftCallLifecycle::squashed);
    });
    stats.pendingCallsCorrected.functor([sum]() {
        return sum(&CrftCallLifecycle::corrected);
    });
    stats.pendingCallsReset.functor([sum]() {
        return sum(&CrftCallLifecycle::reset);
    });
}

void
CallRegionPrefetcher::ftqInsert(const o3::FetchTargetPtr &ft)
{
    if (!enabled || !ft || ft->getTid() < 0 || ft->getTid() >= o3::MaxThreads)
        return;
    const auto tid = ft->getTid();
    for (auto *history : ft->bpuHistories) {
        if (!history || !history->call || !history->target)
            continue;
        const Table::TriggerTag trigger{history->pc, history->target->instAddr()};
        if (!history->crftCall)
            history->crftCall = calls[tid].observe(ft->ftNum(), trigger, curTick());
        ++stats.lookups;
        const auto result = table.lookup(trigger);
        if (!result) {
            ++stats.misses;
            continue;
        }
        ++stats.hits;

        std::vector<CrftCandidate> candidates;
        unsigned callLines = 0;
        unsigned condLines = 0;
        for (auto index : result->order) {
            const auto &target = result->targets[index];
            const auto &link = target.link;
            if (!link.valid)
                continue;
            const auto append = [&](Addr anchor, uint8_t mask,
                                    uint8_t confidenceIndex, bool call) {
                for (unsigned bit = 0; bit < Table::MaskBits; ++bit) {
                    if (!(mask & (1U << bit)))
                        continue;
                    const Addr address = Table::lineAddress(anchor) + bit * LineBytes;
                    const bool exists = std::any_of(candidates.begin(), candidates.end(),
                        [address](const auto &item) { return item.address == address; });
                    auto &count = call ? callLines : condLines;
                    const auto limit = call ? dataPrefetchLimit : targetPrefetchLimit;
                    if (!exists && count >= limit)
                        continue;
                    if (!exists)
                        ++count;
                    CrftRequestOwner owner{{trigger, link.actualCallTarget,
                        link.generation, link.footprintVersion, confidenceIndex},
                        tid, ft->ftNum(), address};
                    addCrftCandidate(candidates, address, call, owner);
                }
            };
            if (link.callConfidence >= Table::HighConfidence)
                append(link.actualCallTarget, link.callMask,
                       Table::CallConfidenceIndex, true);
            if (!target.function.valid ||
                target.function.version != link.footprintVersion)
                continue;
            for (unsigned cond = 0; cond < Table::ConditionalFootprints; ++cond) {
                const auto &footprint = target.function.cond[cond];
                if (footprint.valid &&
                    link.condConfidence[cond] >= Table::HighConfidence)
                    append(footprint.anchorLine, footprint.mask, cond, false);
            }
        }
        const size_t pressure = pfq.size() + translationq.size();
        const unsigned budget = std::min(requestBudgetLimit,
            pressure < 16 ? 4U : pressure < 32 ? 2U : pressure < 48 ? 1U : 0U);
        unsigned requested = 0;
        for (const auto &candidate : candidates) {
            const auto outcome = enqueueVirtual(candidate, tid, requested < budget);
            if (outcome == EnqueueResult::Rejected && requested >= budget)
                ++stats.budgetDrops;
            if (outcome == EnqueueResult::Started) {
                ++requested;
                if (candidate.call)
                    ++stats.dataPrefetches;
                else
                    ++stats.targetPrefetches;
            }
        }
    }
}

void
CallRegionPrefetcher::ftqSquash(const o3::FetchTargetPtr &ft)
{
    if (!ft || ft->getTid() < 0 || ft->getTid() >= o3::MaxThreads)
        return;
    const auto tid = ft->getTid();
    if (!squashPrefetches)
        return;
    for (auto it = pfq.begin(); it != pfq.end();) {
        removeSquashedOwners(it->req.get(), it->owners, tid, ft->ftNum());
        if (it->owners.empty()) {
            metricsV2StageEnd(it->req);
            removeRequestIndexes(it->req.get(), it->owners);
            delete it->pkt;
            it = pfq.erase(it);
        } else {
            ++it;
        }
    }
    for (auto &request : translationq) {
        removeSquashedOwners(request.req.get(), request.owners, tid,
                             ft->ftNum());
        request.canceled = request.owners.empty();
        if (request.canceled)
            removeRequestIndexes(request.req.get(), request.owners);
    }
    for (auto &item : issued)
        removeSquashedOwners(item.first, item.second.owners, tid,
                             ft->ftNum());
    for (auto it = issued.begin(); it != issued.end();) {
        if (it->second.owners.empty()) {
            removeRequestIndexes(it->first, it->second.owners);
            it = issued.erase(it);
        } else {
            ++it;
        }
    }
    for (auto &item : resident)
        removeSquashedOwners(nullptr, item.second, tid, ft->ftNum());
}

void
CallRegionPrefetcher::commit(const o3::DynInstPtr &inst)
{
    if (!enabled || !inst || inst->threadNumber < 0 ||
        inst->threadNumber >= o3::MaxThreads)
        return;
    const auto tid = inst->threadNumber;
    const Addr pc = inst->pcState().instAddr();
    // A spanning instruction can consume two lines. Match those requests
    // before changing the call stack, so both lines have the same owner.
    bool exactRequest = false;
    for (const auto &request : inst->fecFetchRequests) {
        if (request) {
            exactRequest = true;
            retireMiss(tid, request.get());
        }
    }
    const Addr line = blockAddress(pc);
    auto matches = pendingMissLines[tid].find(line);
    if (!exactRequest && matches != pendingMissLines[tid].end()) {
        const auto requests = matches->second;
        for (auto *request : requests)
            retireMiss(tid, request);
    }
    if (inst->isMicroop() && !inst->isLastMicroop())
        return;
    if (inst->isSyscall()) {
        calls[tid].reset();
        pendingMissLines[tid].clear();
        pendingMisses[tid].clear();
        return;
    }
    if (!inst->isControl())
        return;
    if (inst->isReturn()) {
        calls[tid].returned();
    } else if (inst->isCall() ||
               (inst->isCondCtrl() && inst->pcState().branching())) {
        auto successor = std::unique_ptr<PCStateBase>(inst->pcState().clone());
        inst->staticInst->advancePC(*successor);
        if (inst->isCall())
            calls[tid].commit(inst->crftCall, pc, successor->instAddr(), curTick());
        else
            calls[tid].conditional(successor->instAddr());
    }
}

void
CallRegionPrefetcher::retireMiss(ThreadID tid, const Request *request)
{
    auto found = pendingMisses[tid].find(request);
    if (found == pendingMisses[tid].end())
        return;
    ++stats.commitMatches;
    trainMiss(found->second, tid);
    auto line = pendingMissLines[tid].find(found->second.vline);
    if (line != pendingMissLines[tid].end()) {
        auto &requests = line->second;
        requests.erase(std::remove(requests.begin(), requests.end(), request),
                       requests.end());
        if (requests.empty())
            pendingMissLines[tid].erase(line);
    }
    pendingMisses[tid].erase(found);
}

void
CallRegionPrefetcher::trainMiss(Miss &miss, ThreadID tid)
{
    // Commit establishes the actual owner, including a call which was still
    // speculative at miss time. A returned frame is never searched in FIFO.
    const auto *frame = calls[tid].owner();
    if (!frame) {
        ++stats.contextMisses;
        return;
    }
    miss.ownerCallId = frame->call->id;
    miss.actualCallTarget = frame->calleeEntry;
    miss.condAnchor = frame->condAnchor;
    if (!miss.decodeStallCycles || miss.decodeStallCycles < highCostCycles)
        return;
    ++stats.highCostCandidates;
    if (!miss.trigger || !miss.trigger->valid())
        return;
    const auto train = [&](Addr condAnchor) {
        ++stats.trainEvents;
        if (table.train(miss.trigger->tag, miss.actualCallTarget, miss.vline,
                        condAnchor, miss.timely)) {
            ++stats.trainAccepted;
            if (condAnchor == MaxAddr)
                ++stats.callTrainAccepted;
            else
                ++stats.condTrainAccepted;
        }
    };
    if (Table::lineBit(miss.actualCallTarget, miss.vline))
        train(MaxAddr);
    if (miss.condAnchor != MaxAddr && Table::lineBit(miss.condAnchor, miss.vline))
        train(miss.condAnchor);
}

void
CallRegionPrefetcher::decodeStall(const RequestPtr &request)
{
    if (!request || !request->hasContextId())
        return;
    const auto tid = cpu->contextToThread(request->contextId());
    if (tid < 0 || tid >= o3::MaxThreads)
        return;
    auto found = pendingMisses[tid].find(request.get());
    if (found != pendingMisses[tid].end()) {
        ++found->second.decodeStallCycles;
        ++stats.decodeStallEvents;
    }
}

void
CallRegionPrefetcher::backendStall(const RequestPtr &request)
{
    if (!request || !request->hasContextId())
        return;
    const auto tid = cpu->contextToThread(request->contextId());
    if (tid >= 0 && tid < o3::MaxThreads &&
        pendingMisses[tid].count(request.get()))
        ++stats.backendStallEvents;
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
    const auto tid = cpu->contextToThread(request->contextId());
    if (tid < 0 || tid >= o3::MaxThreads)
        return;
    ++stats.icacheMissesObserved;
    if (pendingMisses[tid].count(request.get()))
        return;
    Miss miss;
    miss.request = request;
    miss.vline = blockAddress(request->hasVaddr() ? request->getVaddr() : request->getPC());
    miss.missTick = curTick();
    const Tick deadline = miss.missTick >= estimatedServiceLatency ?
        miss.missTick - estimatedServiceLatency : 0;
    miss.trigger = calls[tid].select(deadline, miss.missTick);
    miss.timely = miss.missTick >= estimatedServiceLatency && miss.trigger &&
                  miss.trigger->readyTick <= deadline;
    pendingMissLines[tid][miss.vline].push_back(request.get());
    pendingMisses[tid].emplace(request.get(), std::move(miss));
}

void
CallRegionPrefetcher::notifyFill(const CacheAccessProbeArg &arg)
{
    if (!enabled || !arg.pkt)
        return;
    std::vector<const Packet *> packets{arg.pkt};
    if (arg.mshr) {
        const auto targets = arg.mshr->getServiceableTargetPackets(arg.pkt);
        packets.insert(packets.end(), targets.begin(), targets.end());
    }
    std::unordered_set<const Request *> seen;
    for (const auto *packet : packets) {
        if (!packet || !packet->req || !seen.insert(packet->req.get()).second)
            continue;
        const auto &req = packet->req;
        if (req->hasContextId()) {
            const auto tid = cpu->contextToThread(req->contextId());
            if (tid >= 0 && tid < o3::MaxThreads) {
                auto miss = pendingMisses[tid].find(req.get());
                if (miss != pendingMisses[tid].end())
                    miss->second.refill = curTick();
            }
        }
        auto found = issued.find(req.get());
        if (found == issued.end())
            continue;
        const auto info = std::move(found->second);
        removeRequestIndexes(req.get(), info.owners);
        issued.erase(found);
        if (!info.accepted)
            continue;
        const PhysicalLine line{blockAddress(req->getPaddr()), req->isSecure()};
        // A demand already waiting in this MSHR makes the fill useful. Only
        // an unused cache residency is eligible for later negative feedback.
        const bool demand = std::any_of(packets.begin(), packets.end(),
            [](const auto *item) {
                return item && item->req && item->req->isInstFetch() &&
                       !item->req->isPrefetch() && !item->cmd.isHWPrefetch();
            });
        if (!demand)
            mergeCrftOwners(resident[line], info.owners);
        if (packet->hasData() && packet->getSize() >= LineBytes) {
            std::unordered_set<Addr> decoded;
            for (const auto &owner : info.owners) {
                if (table.current(owner.feedback) && decoded.insert(owner.vline).second)
                    predecodeLine(owner.tid, owner.vline,
                                  packet->getConstPtr<uint8_t>(), LineBytes);
            }
        }
    }
}

void
CallRegionPrefetcher::notifyDemandAccess(const CacheAccessProbeArg &arg,
                                        bool, bool)
{
    if (!arg.pkt || !arg.pkt->req || !arg.pkt->req->isInstFetch() ||
        arg.pkt->req->isPrefetch())
        return;
    const auto &req = arg.pkt->req;
    if (enabled && physicalRequests && req->hasContextId() &&
        req->hasVaddr() && req->hasPaddr() && !req->isUncacheable()) {
        const auto tid = cpu->contextToThread(req->contextId());
        if (tid >= 0 && tid < o3::MaxThreads) {
            fetchVaddrToPaddr[tid][blockAddress(req->getVaddr())] =
                {blockAddress(req->getPaddr()), req->isSecure()};
        }
    }
    // Confidence rises on FEC recurrence, not on ordinary demand hits.
    resident.erase({blockAddress(arg.pkt->getAddr()), arg.pkt->isSecure()});
}

void
CallRegionPrefetcher::notifyEvict(const CacheDataUpdateProbeArg &info)
{
    if (!info.newData.empty())
        return;
    auto found = resident.find({blockAddress(info.addr), info.isSecure});
    if (found == resident.end())
        return;
    // Only accepted fills without a waiting demand enter resident, and every
    // demand removes them. Invalidation's hwPrefetched field is not populated
    // by BaseCache, so this owned residency is the unused evidence.
    if (info.requestorID == requestorId) {
        std::vector<Table::Feedback> applied;
        for (const auto &owner : found->second) {
            if (std::find(applied.begin(), applied.end(), owner.feedback) == applied.end()) {
                ++stats.unusefulFeedback;
                if (table.penalize(owner.feedback))
                    ++stats.confidencePenalties;
                else
                    ++stats.staleFeedback;
                applied.push_back(owner.feedback);
            }
        }
    }
    resident.erase(found);
}

CallRegionPrefetcher::PrefetchRequest::PrefetchRequest(
    CallRegionPrefetcher &owner_, Addr address_, ThreadID tid_, Owners owners_,
    Addr paddr, bool secure)
    : owner(owner_), address(address_), tid(tid_), owners(std::move(owners_))
{
    if (paddr == MaxAddr) {
        req = std::make_shared<Request>(address, owner.blkSize,
            Request::INST_FETCH, owner.requestorId, address,
            owner.cpu->getContext(tid)->contextId());
    } else {
        req = std::make_shared<Request>(paddr, owner.blkSize,
            Request::INST_FETCH, owner.requestorId);
        req->setPC(address);
        req->setContext(owner.cpu->getContext(tid)->contextId());
        if (secure)
            req->setFlags(Request::SECURE);
    }
    if (owner.markReqAsPrefetch)
        req->setFlags(Request::PREFETCH);
}

void
CallRegionPrefetcher::PrefetchRequest::createPkt()
{
    panic_if(!req->hasPaddr(),
             "CRFT prefetch packet requires a valid physical address");
    req->taskId(context_switch_task_id::Prefetcher);
    pkt = new Packet(req, MemCmd::HardPFReq);
    pkt->allocate();
}

void
CallRegionPrefetcher::PrefetchRequest::startTranslation()
{
    assert(!owner.physicalRequests && owner.mmu);
    owner.mmu->translateTiming(req, owner.system->threads[req->contextId()],
                               this, BaseMMU::Execute);
}

void
CallRegionPrefetcher::PrefetchRequest::finish(
    const Fault &fault, const RequestPtr &, ThreadContext *, BaseMMU::Mode)
{
    owner.translationComplete(this, fault != NoFault);
}

CallRegionPrefetcher::EnqueueResult
CallRegionPrefetcher::enqueueVirtual(const CrftCandidate &candidate, ThreadID tid,
                                    bool allow_new)
{
    if (!enabled || (!physicalRequests && !mmu) || tid < 0 ||
        tid >= cpu->numContexts() || tid >= o3::MaxThreads) {
        metricsV2Candidate(RequestMetricsV2::Candidate::Filtered);
        return EnqueueResult::Rejected;
    }
    const VirtualLine key{tid, candidate.address};
    auto indexed = virtualIndex.find(key);
    if (indexed != virtualIndex.end()) {
        const auto *request = indexed->second;
        if (auto found = issued.find(request); found != issued.end()) {
            mergeIndexedOwners(request, found->second.owners,
                               candidate.owners);
            metricsV2Candidate(RequestMetricsV2::Candidate::Merged);
            return EnqueueResult::Merged;
        }
        if (auto *queued = findQueuedRequest(request)) {
            if (!queued->canceled) {
                mergeIndexedOwners(request, queued->owners, candidate.owners);
                metricsV2Candidate(RequestMetricsV2::Candidate::Merged);
                return EnqueueResult::Merged;
            }
        }
        virtualIndex.erase(indexed);
    }
    if (physicalRequests) {
        const auto mapping = fetchVaddrToPaddr[tid].find(candidate.address);
        if (mapping == fetchVaddrToPaddr[tid].end()) {
            ++stats.physicalMapMisses;
            metricsV2Candidate(RequestMetricsV2::Candidate::Filtered);
            return EnqueueResult::MapMiss;
        }
        ++stats.physicalMapHits;
        if (!allow_new) {
            metricsV2Candidate(RequestMetricsV2::Candidate::Filtered);
            return EnqueueResult::Rejected;
        }
        PrefetchRequest request(*this, candidate.address, tid, candidate.owners,
                                mapping->second.first, mapping->second.second);
        metricsV2Candidate(RequestMetricsV2::Candidate::Physical);
        metricsV2Begin(request.req, false);
        ++stats.physicalRequests;
        if (!enqueuePhysical(request))
            metricsV2StageEnd(request.req);
        return EnqueueResult::Started;
    }
    if (!allow_new || translationq.size() >= tqSize) {
        metricsV2Candidate(RequestMetricsV2::Candidate::Filtered);
        return EnqueueResult::Rejected;
    }
    translationq.emplace_back(*this, candidate.address, tid, candidate.owners);
    auto *request = &translationq.back();
    metricsV2Candidate(RequestMetricsV2::Candidate::Translation);
    metricsV2Begin(request->req, true);
    queuedRequests[request->req.get()] = request;
    indexOwners(request->req.get(), request->owners);
    ++stats.translationRequests;
    // Translation may finish synchronously and erase this list element.
    request->startTranslation();
    return EnqueueResult::Started;
}

void
CallRegionPrefetcher::translationComplete(PrefetchRequest *request, bool failed)
{
    auto it = std::find_if(translationq.begin(), translationq.end(),
        [request](const auto &item) { return &item == request; });
    if (it == translationq.end())
        return;
    metricsV2Translated(it->req, failed);
    bool retainedInPfq = false;
    if (failed) {
        ++stats.translationFailures;
        removeRequestIndexes(request->req.get(), request->owners);
    } else {
        ++stats.translationSuccess;
        retainedInPfq = enqueuePhysical(*it);
    }
    if (!retainedInPfq) {
        metricsV2StageEnd(it->req);
        removeRequestIndexes(it->req.get(), it->owners);
    }
    translationq.erase(it);
}

bool
CallRegionPrefetcher::enqueuePhysical(PrefetchRequest &request)
{
    if (request.canceled || request.req->isUncacheable())
        return false;
    const PhysicalLine line{blockAddress(request.req->getPaddr()),
                            request.req->isSecure()};
    auto physical = physicalIndex.find(line);
    if (physical != physicalIndex.end()) {
        const auto *destination = physical->second;
        if (auto item = issued.find(destination); item != issued.end()) {
            mergeIndexedOwners(destination, item->second.owners,
                               request.owners);
            return false;
        }
        if (auto *queued = findQueuedRequest(destination)) {
            mergeIndexedOwners(destination, queued->owners, request.owners);
            return false;
        }
        physicalIndex.erase(physical);
    }
    if (pfq.size() >= pfqSize ||
        (cacheSnoop && cache &&
         (cache->inCache(line.first, line.second) ||
          cache->inMissQueue(line.first, line.second))))
        return false;
    request.createPkt();
    request.readyTime = curTick() + latency;
    pfq.push_back(request);
    metricsV2Queued(request.req);
    auto *queued = &pfq.back();
    queuedRequests[queued->req.get()] = queued;
    physicalIndex[line] = queued->req.get();
    indexOwners(queued->req.get(), queued->owners);
    return true;
}

PacketPtr
CallRegionPrefetcher::getPacket()
{
    if (pfq.empty() || pfq.front().readyTime > curTick())
        return nullptr;
    auto &request = pfq.front();
    issued.emplace(request.req.get(), IssuedInfo{request.req, request.owners, false});
    queuedRequests.erase(request.req.get());
    const auto packet = request.pkt;
    pfq.pop_front();
    return packet;
}

Tick
CallRegionPrefetcher::nextPrefetchReadyTime() const
{
    return pfq.empty() ? MaxTick : pfq.front().readyTime;
}

void
CallRegionPrefetcher::notifyPrefetchDropped(const PacketPtr &packet)
{
    if (packet && packet->req) {
        auto found = issued.find(packet->req.get());
        if (found != issued.end())
            removeRequestIndexes(packet->req.get(), found->second.owners);
        issued.erase(packet->req.get());
    }
}

void
CallRegionPrefetcher::indexOwners(const Request *request, const Owners &owners)
{
    for (const auto &owner : owners)
        virtualIndex[{owner.tid, owner.vline}] = request;
}

void
CallRegionPrefetcher::removeIndexedOwners(const Request *request,
                                          const Owners &owners)
{
    if (!request)
        return;
    for (const auto &owner : owners) {
        const VirtualLine key{owner.tid, owner.vline};
        auto found = virtualIndex.find(key);
        if (found != virtualIndex.end() && found->second == request)
            virtualIndex.erase(found);
    }
}

void
CallRegionPrefetcher::mergeIndexedOwners(const Request *request, Owners &destination,
                                         const Owners &source)
{
    mergeCrftOwners(destination, source);
    indexOwners(request, source);
}

void
CallRegionPrefetcher::removeSquashedOwners(const Request *request,
                                           Owners &owners, ThreadID tid,
                                           uint64_t ftqId)
{
    Owners kept;
    kept.reserve(owners.size());
    for (const auto &owner : owners) {
        if (owner.tid == tid && owner.ftqId == ftqId) {
            if (request) {
                const VirtualLine key{owner.tid, owner.vline};
                auto found = virtualIndex.find(key);
                if (found != virtualIndex.end() && found->second == request)
                    virtualIndex.erase(found);
            }
        } else {
            kept.push_back(owner);
        }
    }
    owners.swap(kept);
    if (request)
        indexOwners(request, owners);
}

void
CallRegionPrefetcher::removeRequestIndexes(const Request *request,
                                           const Owners &owners)
{
    if (!request)
        return;
    removeIndexedOwners(request, owners);
    queuedRequests.erase(request);
    if (request->hasPaddr()) {
        const PhysicalLine line{blockAddress(request->getPaddr()),
                                request->isSecure()};
        auto found = physicalIndex.find(line);
        if (found != physicalIndex.end() && found->second == request)
            physicalIndex.erase(found);
    }
}

CallRegionPrefetcher::PrefetchRequest *
CallRegionPrefetcher::findQueuedRequest(const Request *request) const
{
    auto found = queuedRequests.find(request);
    return found == queuedRequests.end() ? nullptr : found->second;
}

void
CallRegionPrefetcher::notifyPrefetchIssued(const PacketPtr &packet)
{
    if (!packet || !packet->req || packet->req->requestorId() != requestorId)
        return;
    auto found = issued.find(packet->req.get());
    if (found == issued.end())
        return;
    found->second.accepted = true;
    ++prefetchStats.pfIssued;
    ++issuedPrefetches;
}

void
CallRegionPrefetcher::predecodeLine(ThreadID tid, Addr vaddr,
                                   const uint8_t *data, size_t size)
{
    if (!fecBtbDecoder || !fecBtbOwner || !fecBtbOwner->fecBtbEnabled() ||
        tid < 0 || tid >= cpu->numContexts())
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
    while (pc->instAddr() < lineEnd) {
        fecBtbDecoder->reset();
        Addr fetch = pc->instAddr() & fecBtbDecoder->pcMask();
        bool decoded = false;
        while (fetch >= vaddr && fetch + chunk <= lineEnd) {
            std::memcpy(fecBtbDecoder->moreBytesPtr(), data + fetch - vaddr, chunk);
            fecBtbDecoder->moreBytes(*pc, fetch);
            if (!fecBtbDecoder->instReady()) {
                fetch += chunk;
                continue;
            }
            const Addr oldPc = pc->instAddr();
            StaticInstPtr inst = fecBtbDecoder->decode(*pc);
            if (!inst)
                break;
            const auto update = [&](const StaticInstPtr &item) {
                if (item->isControl() && fecBtbOwner->predecodeFecBtbBranch(
                        tid, item, *pc, false))
                    ++stats.btbUpdates;
            };
            if (inst->isMacroop()) {
                const auto *macroop = dynamic_cast<const X86ISA::MacroopBase *>(inst.get());
                if (macroop) {
                    for (MicroPC micro = 0; micro < 256; ++micro) {
                        const auto microop = inst->fetchMicroop(micro);
                        if (!microop)
                            break;
                        update(microop);
                        if (microop->isLastMicroop())
                            break;
                    }
                }
                pc->advance();
            } else {
                update(inst);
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
}

void
CallRegionPrefetcher::regProbeListeners()
{
    if (!cacheListeners.empty())
        return;
    fatal_if(!probeManager, "CRFT must be attached to an instruction cache");
    using CacheListener = ProbeListenerArgFunc<CacheAccessProbeArg>;
    cacheListeners.push_back(probeManager->connect<CacheListener>("Miss",
        [this](const auto &arg) { probeNotify(arg, true); }));
    cacheListeners.push_back(probeManager->connect<CacheListener>("Hit",
        [this](const auto &arg) { probeNotify(arg, false); }));
    cacheListeners.push_back(probeManager->connect<CacheListener>("Fill",
        [this](const auto &arg) { notifyFill(arg); }));
    using DataListener = ProbeListenerArgFunc<CacheDataUpdateProbeArg>;
    cacheListeners.push_back(probeManager->connect<DataListener>("Data Update",
        [this](const auto &arg) { notifyEvict(arg); }));
    using FTListener = ProbeListenerArgFunc<o3::FetchTargetPtr>;
    listeners.push_back(cpu->getProbeManager()->connect<FTListener>("FTQInsert",
        [this](const auto &ft) { ftqInsert(ft); }));
    listeners.push_back(cpu->getProbeManager()->connect<FTListener>("FTQSquash",
        [this](const auto &ft) { ftqSquash(ft); }));
    using InstListener = ProbeListenerArgFunc<o3::DynInstPtr>;
    listeners.push_back(cpu->getProbeManager()->connect<InstListener>("Commit",
        [this](const auto &inst) { commit(inst); }));
    using ReqListener = ProbeListenerArgFunc<RequestPtr>;
    listeners.push_back(cpu->getProbeManager()->connect<ReqListener>("DecodeIcacheStall",
        [this](const auto &req) { decodeStall(req); }));
    listeners.push_back(cpu->getProbeManager()->connect<ReqListener>("BackendStall",
        [this](const auto &req) { backendStall(req); }));
}

CallRegionPrefetcher::Stats::Stats(statistics::Group *parent)
    : statistics::Group(parent),
      ADD_STAT(lookups, statistics::units::Count::get(), "CRFT trigger lookups"),
      ADD_STAT(hits, statistics::units::Count::get(), "CRFT context hits"),
      ADD_STAT(misses, statistics::units::Count::get(), "CRFT context misses"),
      ADD_STAT(trainEvents, statistics::units::Count::get(), "CRFT relation training attempts"),
      ADD_STAT(trainAccepted, statistics::units::Count::get(), "Accepted CRFT footprint training"),
      ADD_STAT(callTrainAccepted, statistics::units::Count::get(), "Accepted call-footprint FEC observations"),
      ADD_STAT(condTrainAccepted, statistics::units::Count::get(), "Accepted cond-footprint FEC observations"),
      ADD_STAT(unusefulFeedback, statistics::units::Count::get(), "Distinct relation feedback from unused residency"),
      ADD_STAT(confidencePenalties, statistics::units::Count::get(), "Unused feedback accepted by current generation/version"),
      ADD_STAT(staleFeedback, statistics::units::Count::get(), "Unused feedback rejected by generation/version"),
      ADD_STAT(dataPrefetches, statistics::units::Count::get(), "Call-footprint new requests before physical queue filtering"),
      ADD_STAT(targetPrefetches, statistics::units::Count::get(), "Cond-footprint new requests before physical queue filtering"),
      ADD_STAT(btbUpdates, statistics::units::Count::get(), "CRFT fill FEC-BTB updates"),
      ADD_STAT(budgetDrops, statistics::units::Count::get(), "Candidates outside trigger budget"),
      ADD_STAT(translationRequests, statistics::units::Count::get(), "CRFT new translation requests"),
      ADD_STAT(translationSuccess, statistics::units::Count::get(), "CRFT translations completed successfully"),
      ADD_STAT(translationFailures, statistics::units::Count::get(), "CRFT translation failures"),
      ADD_STAT(physicalMapHits, statistics::units::Count::get(), "Unmerged physical-mode candidates with a demand VA-to-PA line mapping"),
      ADD_STAT(physicalMapMisses, statistics::units::Count::get(), "Physical-mode candidates filtered for missing demand VA-to-PA line mapping"),
      ADD_STAT(physicalRequests, statistics::units::Count::get(), "CRFT new physical requests before physical queue filtering"),
      ADD_STAT(icacheMissesObserved, statistics::units::Count::get(), "Demand instruction misses observed once"),
      ADD_STAT(decodeStallEvents, statistics::units::Count::get(), "Decode stall cycles matched to demand misses"),
      ADD_STAT(backendStallEvents, statistics::units::Count::get(), "Backend stall events matched to demand misses"),
      ADD_STAT(commitMatches, statistics::units::Count::get(), "Demand misses confirmed at commit"),
      ADD_STAT(contextMisses, statistics::units::Count::get(), "Commit matches without an active owner"),
      ADD_STAT(highCostCandidates, statistics::units::Count::get(), "Owned high-cost demand misses"),
      ADD_STAT(pendingCalls, statistics::units::Count::get(), "Current uncommitted predicted calls"),
      ADD_STAT(pendingCallsPeak, statistics::units::Count::get(), "Sum of lifetime per-thread pending-call high-water marks"),
      ADD_STAT(pendingCallsPruned, statistics::units::Count::get(), "Lifetime uncommitted records discarded without commit or explicit cancellation"),
      ADD_STAT(pendingCallsSquashed, statistics::units::Count::get(), "Lifetime predicted calls canceled by BPU history squash"),
      ADD_STAT(pendingCallsObserved, statistics::units::Count::get(), "Lifetime call records attached to BPU history"),
      ADD_STAT(pendingCallsCommitted, statistics::units::Count::get(), "Lifetime predicted call records consumed at precise CPU commit"),
      ADD_STAT(pendingCallsCorrected, statistics::units::Count::get(), "Lifetime predicted calls invalidated by target or direction correction"),
      ADD_STAT(pendingCallsReset, statistics::units::Count::get(), "Lifetime pending calls invalidated by tracker reset")
{}

} // namespace gem5::prefetch
