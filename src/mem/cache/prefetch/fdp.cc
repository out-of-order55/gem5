/*
 * Copyright (c) 2022-2023 The University of Edinburgh
 * Copyright (c) 2025 Arm Limited
 * All rights reserved
 *
 * The license below extends only to copyright in the software and shall
 * not be construed as granting a license to any other intellectual
 * property including but not limited to intellectual property relating
 * to a hardware implementation of the functionality of the software
 * licensed hereunder.  You may use the software subject to the license
 * terms below provided that you ensure that this notice is replicated
 * unmodified and in its entirety in all distributions of the software,
 * modified or unmodified, in source code or in binary form.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are
 * met: redistributions of source code must retain the above copyright
 * notice, this list of conditions and the following disclaimer;
 * redistributions in binary form must reproduce the above copyright
 * notice, this list of conditions and the following disclaimer in the
 * documentation and/or other materials provided with the distribution;
 * neither the name of the copyright holders nor the names of its
 * contributors may be used to endorse or promote products derived from
 * this software without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
 * "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
 * LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
 * A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
 * OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
 * SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
 * LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
 * DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
 * THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
 * (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
 * OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
 */

#include "mem/cache/prefetch/fdp.hh"

#include <utility>

#include "arch/generic/isa.hh"
#include "mem/cache/pdip_metadata.hh"
#include "debug/HWPrefetch.hh"
#include "mem/cache/base.hh"
#include "params/FetchDirectedPrefetcher.hh"

namespace gem5
{

namespace prefetch
{

FetchDirectedPrefetcher::FetchDirectedPrefetcher(
    const FetchDirectedPrefetcherParams &p)
    : Base(p),
      cpu(p.cpu),
      cache(nullptr),
      markReqAsPrefetch(p.mark_req_as_prefetch),
      squashPrefetches(p.squash_prefetches),
      repeatTriggerFilterEnabled(p.repeat_trigger_filter),
      latency(cyclesToTicks(p.latency)),
      pfqSize(p.pfq_size),
      tqSize(p.tq_size),
      cacheSnoop(p.cache_snoop),
      stats(this, p.pfq_size, p.tq_size)
{}

void
FetchDirectedPrefetcher::notifyFTQInsert(const o3::FetchTargetPtr &ft)
{
    const Addr start_blk_addr = blockAddress(ft->startAddress());
    const Addr end_blk_addr = blockAddress(ft->endAddress());

    if (end_blk_addr < start_blk_addr) {
        DPRINTF(HWPrefetch,
                "Ignoring invalid FetchTarget range: "
                "%#x -> %#x\n",
                start_blk_addr, end_blk_addr);
        return;
    }

    // Fetch targets are speculative and can reach the top of the address
    // space. Bound iteration by a counter so Addr arithmetic cannot wrap to
    // zero and turn this loop into an infinite scan.
    const uint64_t num_blocks = (end_blk_addr - start_blk_addr) / blkSize + 1;
    for (uint64_t block = 0; block < num_blocks; ++block) {
        const Addr blk_addr = start_blk_addr + block * blkSize;
        if (repeatTriggerFilterEnabled) {
            stats.repeatTriggerChecks++;
            if (repeatTriggerFilter.matches(ft->getTid(), blk_addr)) {
                stats.repeatTriggerSuppressed++;
                continue;
            }
            stats.repeatTriggerPassed++;
        }
        auto &seen = candidateHistory[blk_addr];
        if (seen == 0)
            stats.oneShotCandidates++;
        else if (seen == 1)
            stats.balancedCandidates++;
        else
            stats.biasedCandidates++;
        ++seen;

        // Check if the address is already in the prefetch queue
        auto it = std::find(pfq.begin(), pfq.end(), blk_addr);
        if (it != pfq.end()) {
            metricsV2Candidate(RequestMetricsV2::Candidate::Merged);
            DPRINTF(HWPrefetch, "%#x already in prefetch_queue\n", blk_addr);
            stats.pfInPFQ++;
            continue;
        }

        it = std::find(translationq.begin(), translationq.end(), blk_addr);
        if (it != translationq.end()) {
            metricsV2Candidate(RequestMetricsV2::Candidate::Merged);
            DPRINTF(HWPrefetch, "%#x already in translation queue\n",
                    blk_addr);
            stats.pfInTQ++;
            continue;
        }

        observeCandidate(blk_addr, ft->getTid(), ft->ftNum());
        if (!allowPrefetch(blk_addr, ft->getTid(), ft->ftNum())) {
            metricsV2Candidate(RequestMetricsV2::Candidate::Filtered);
            DPRINTF(HWPrefetch, "Derived FDIP policy filters %#x\n", blk_addr);
            continue;
        }

        stats.pfIdentified++;

        if (translationq.size() >= tqSize) {
            metricsV2Candidate(RequestMetricsV2::Candidate::Filtered);
            DPRINTF(HWPrefetch, "Translation queue full, dropping %#x\n",
                    blk_addr);
            stats.tqDrops++;
            continue;
        }
        // TODO add also check for pfq to save unnecessary translations
        // Maybe merge the two queues
        translationq.emplace_back(*this, blk_addr, ft->getTid(), ft->ftNum(),
                                 ft->startAddress());
        metricsV2Candidate(RequestMetricsV2::Candidate::Translation);
        metricsV2Begin(translationq.back().req, true);
        DPRINTF(HWPrefetch, "Start translation for %#x, reqID=%i, ctxID=%i\n",
                blk_addr, translationq.back().req->requestorId(),
                translationq.back().req->contextId());
        translationq.back().startTranslation();
        stats.tqInserts++;
        stats.tqSizeDistAtNotify.sample(translationq.size());
        stats.pfqSizeDistAtNotify.sample(pfq.size());
    }
}

void
FetchDirectedPrefetcher::notifyFTQRemove(const o3::FetchTargetPtr &ft)
{
    if (!squashPrefetches) {
        return;
    }

    // Mark any in-flight translations associated with the fetch
    // target as canceled. This will block them from progressing to
    // the `pfq` when translation is complete. We cannot simply remove
    // them from the `translationq` as the asynchronous
    // `translationComplete` callback assumes the `translationq` still
    // contains the entry.
    for (auto &pr : translationq) {
        if (pr.ftn == ft->ftNum()) {
            pr.markCanceled();
            stats.pfSquashed++;
        }
    }

    // Remove any existing prefetch requests that belong to this fetch
    // target.
    auto it = pfq.begin();
    while (it != pfq.end()) {
        if (it->ftn == ft->ftNum()) {
            metricsV2StageEnd(it->req);
            // Delete packet: created but never sent to the cache.
            if (it->pkt != nullptr) {
                delete it->pkt;
            }
            it = pfq.erase(it);
            stats.pfSquashed++;
        } else {
            ++it;
        }
    }
}

void
FetchDirectedPrefetcher::translationComplete(PrefetchRequest *pfr, bool failed)
{
    auto it = translationq.begin();
    while (it != translationq.end()) {
        if (&(*it) == pfr) {
            break;
        }
        ++it;
    }
    assert(it != translationq.end());
    if (auto i = it->req->getExtension<MshrRequestTrace>())
        i->translated = curTick();
    metricsV2Translated(it->req, failed);
    bool v2_queued = false;
    warn_if_once(cacheSnoop && (cache == nullptr),
                 "Cache is not set. Cache snooping will not work!\n");

    if (failed) {
        DPRINTF(HWPrefetch, "Translation of %#x failed\n", it->addr);
        stats.translationFail++;
    } else {
        DPRINTF(HWPrefetch, "Translation of %#x succeeded\n", it->addr);
        stats.translationSuccess++;

        if (it->isCanceled()) {
            DPRINTF(HWPrefetch,
                    "Drop Packet. Canceled by notifyFTQRemove during "
                    "translation.\n");
        } else if (it->req->isUncacheable()) {
            DPRINTF(HWPrefetch, "Drop uncacheable requests.\n");
        } else if (cacheSnoop && cache &&
                   cache->prefetchSnoop(it->req)) {
            stats.pfInCache++;
            DPRINTF(HWPrefetch, "Drop Packet. In Cache / MSHR\n");
        } else {
            if (pfq.size() < pfqSize) {
                it->createPkt();
                it->readyTime = curTick() + latency;
                stats.pfPacketsCreated++;
                DPRINTF(HWPrefetch,
                        "Addr:%#x Add packet to PFQ. pkt PA:%#x, "
                        "PFQ sz:%i\n",
                        it->addr, it->pkt->getAddr(), pfq.size());

                stats.pfCandidatesAdded++;
                pfq.push_back(*it);
                metricsV2Queued(it->req);
                v2_queued = true;
                stats.pfqInserts++;
            } else {
                DPRINTF(HWPrefetch, "Prefetch queue full, dropping %#x\n",
                        it->addr);
                stats.pfqDrops++;
            }
        }
    }
    if (!v2_queued)
        metricsV2StageEnd(it->req);
    translationq.erase(it);
    stats.tqPops++;
}

PacketPtr
FetchDirectedPrefetcher::getPacket()
{
    if (pfq.size() == 0) {
        return nullptr;
    }
    const Addr candidate_addr = pfq.front().addr;
    if (repeatTriggerFilterEnabled) {
        if (repeatTriggerFilter.issued(pfq.front().tid, candidate_addr,
                                      pfq.front().repeatTriggerEpoch))
            stats.repeatTriggerUpdates++;
        else
            stats.repeatTriggerStaleIssues++;
    }
    PacketPtr pkt = pfq.front().pkt;

    DPRINTF(HWPrefetch, "Issue Prefetch to: pkt:%#x, PC:%#x, PFQ size:%i\n",
            pkt->getAddr(), pfq.front().addr, pfq.size());

    pfq.pop_front();
    stats.pfqPops++;

    notifyPrefetchIssued(candidate_addr, pkt->getAddr());
    const bool in_pdip_window = pdipWindowTracker &&
        pdipWindowTracker->isActive();
    IssuedInfo info;
    info.inPdipWindow = in_pdip_window;
    inFlightLines[blockAddress(pkt->getAddr())].push_back(info);
    if (in_pdip_window)
        stats.pdipWindowIssued++;
    else
        stats.pdipOutsideIssued++;
    prefetchStats.pfIssued++;
    return pkt;
}

void
FetchDirectedPrefetcher::recordDropped(bool in_pdip_window)
{
    if (in_pdip_window)
        stats.pdipWindowDropped++;
    else
        stats.pdipOutsideDropped++;
}

void
FetchDirectedPrefetcher::recordLate(bool in_pdip_window)
{
    if (in_pdip_window)
        stats.pdipWindowLate++;
    else
        stats.pdipOutsideLate++;
}

void
FetchDirectedPrefetcher::notifyFill(const CacheAccessProbeArg &arg)
{
    if (!arg.pkt)
        return;
    const Addr line = blockAddress(arg.pkt->getAddr());
    auto pending = inFlightLines.find(line);
    if (pending == inFlightLines.end() || pending->second.empty())
        return;

    // The response packet's requestor is the request that opened the MSHR,
    // which may be a demand request when FDIP coalesced behind it. Inspect the
    // serviceable MSHR targets so that the FDIP request is still credited with
    // reaching the cache even in that ordering.
    unsigned fdip_targets = 0;
    if (arg.mshr) {
        for (const auto *target : arg.mshr->getServiceableTargetPackets(arg.pkt)) {
            if (target && target->req &&
                target->req->requestorId() == requestorId &&
                target->cmd == MemCmd::HardPFReq) {
                ++fdip_targets;
            }
        }
    } else if (arg.pkt && arg.pkt->req &&
               arg.pkt->req->requestorId() == requestorId) {
        // Keep a defensive fallback for non-MSHR fill probes.
        fdip_targets = 1;
    }

    auto &resident = residentLines[line];
    while (fdip_targets > 0 && !pending->second.empty()) {
        IssuedInfo info = pending->second.front();
        pending->second.pop_front();
        info.filled = true;
        resident.push_back(info);
        --fdip_targets;
    }
    if (pending->second.empty())
        inFlightLines.erase(pending);
    if (resident.empty())
        residentLines.erase(line);
}

void
FetchDirectedPrefetcher::notifyDemandAccess(
    const CacheAccessProbeArg &arg, bool miss, bool prefetched)
{
    if (!arg.pkt || !arg.pkt->req || !arg.pkt->req->isInstFetch() ||
        arg.pkt->req->isPrefetch())
        return;

    const Addr line = blockAddress(arg.pkt->getAddr());
    if (miss) {
        auto pending = inFlightLines.find(line);
        if (pending != inFlightLines.end()) {
            for (auto &info : pending->second) {
                if (info.late)
                    continue;
                info.late = true;
                recordLate(info.inPdipWindow);
            }
        }
        auto resident = residentLines.find(line);
        if (resident != residentLines.end()) {
            for (auto &info : resident->second) {
                if (info.useful || info.late)
                    continue;
                info.late = true;
                recordLate(info.inPdipWindow);
            }
        }
        return;
    }

    if (!prefetched)
        return;
    auto resident = residentLines.find(line);
    if (resident == residentLines.end())
        return;

    auto useful = std::find_if(resident->second.begin(), resident->second.end(),
        [](const IssuedInfo &info) { return !info.useful; });
    if (useful == resident->second.end())
        return;

    useful->useful = true;
    const bool timely = !useful->late;
    if (useful->inPdipWindow) {
        stats.pdipWindowUseful++;
        if (timely)
            stats.pdipWindowTimelyUseful++;
    } else {
        stats.pdipOutsideUseful++;
        if (timely)
            stats.pdipOutsideTimelyUseful++;
    }
}

void
FetchDirectedPrefetcher::notifyEvict(const CacheDataUpdateProbeArg &info)
{
    const Addr line = blockAddress(info.addr);
    auto resident = residentLines.find(line);
    if (resident == residentLines.end())
        return;
    for (const auto &issued : resident->second) {
        if (issued.useful)
            continue;
        if (issued.inPdipWindow)
            stats.pdipWindowUnused++;
        else
            stats.pdipOutsideUnused++;
    }
    residentLines.erase(resident);
}

void
FetchDirectedPrefetcher::notifyPrefetchDropped(const PacketPtr &pkt)
{
    if (!pkt || !pkt->req || pkt->req->requestorId() != requestorId)
        return;
    const Addr line = blockAddress(pkt->getAddr());
    auto pending = inFlightLines.find(line);
    if (pending == inFlightLines.end() || pending->second.empty())
        return;
    recordDropped(pending->second.back().inPdipWindow);
    pending->second.pop_back();
    if (pending->second.empty())
        inFlightLines.erase(pending);
}

void
FetchDirectedPrefetcher::resetStats()
{
    Base::resetStats();
    inFlightLines.clear();
    residentLines.clear();
}

void
FetchDirectedPrefetcher::preDumpStats()
{
    Base::preDumpStats();
    uint64_t window_unresolved = 0;
    uint64_t outside_unresolved = 0;
    auto count_unresolved = [&](const IssuedInfo &info) {
        if (info.useful)
            return;
        if (info.inPdipWindow)
            ++window_unresolved;
        else
            ++outside_unresolved;
    };
    for (const auto &[line, issued] : inFlightLines) {
        for (const auto &info : issued)
            count_unresolved(info);
    }
    for (const auto &[line, issued] : residentLines) {
        for (const auto &info : issued)
            count_unresolved(info);
    }
    stats.pdipWindowUnresolved = window_unresolved;
    stats.pdipOutsideUnresolved = outside_unresolved;
}

FetchDirectedPrefetcher::PrefetchRequest::PrefetchRequest(
    FetchDirectedPrefetcher &_owner, uint64_t _addr, ThreadID tid,
    o3::FTSeqNum _ftn, Addr ftq_start)
    : owner(_owner),
      addr(_addr),
      ftn(_ftn), tid(tid),
      repeatTriggerEpoch(_owner.repeatTriggerFilter.epoch(tid)),
      req(nullptr),
      pkt(nullptr),
      readyTime(MaxTick),
      canceled(false)
{
    req = std::make_shared<Request>(addr, owner.blkSize, Request::INST_FETCH,
                                    owner.requestorId, addr,
                                    owner.cpu->getContext(tid)->contextId());
    auto source = std::make_shared<PdipSourceAddress>();
    source->key.source = owner.blockAddress(addr);
    source->key.addressSpace = owner.cpu->getContext(tid)->getIsaPtr()
        ->getExecutingAddressSpaceId();
    source->key.context = owner.cpu->getContext(tid)->contextId();
    req->setExtension(source);
    if (owner.markReqAsPrefetch) {
        req->setFlags(Request::PREFETCH);
    }
    if (owner.cache && owner.cache->mshrTraceEnabled()) {
        auto i = std::make_shared<MshrRequestTrace>();
        i->origin = "fdip";
        i->created = curTick();
        i->core = owner.cpu->cpuId();
        i->tid = tid;
        i->ftq = _ftn;
        i->hasFtq = true;
        i->hasTrigger = true;
        i->trigger = ftq_start;
        i->triggerDomain = "va_ftq_start";
        i->originTarget = addr;
        req->setExtension(i);
    }
    assert(req);
}

void
FetchDirectedPrefetcher::PrefetchRequest::createPkt()
{
    req->taskId(context_switch_task_id::Prefetcher);
    pkt = new Packet(req, MemCmd::HardPFReq);
    pkt->allocate();
}

void
FetchDirectedPrefetcher::PrefetchRequest::startTranslation()
{
    assert(owner.mmu != nullptr);
    auto tc = owner.system->threads[req->contextId()];
    owner.mmu->translateTiming(req, tc, this, BaseMMU::Execute);
}

void
FetchDirectedPrefetcher::PrefetchRequest::finish(const Fault &fault,
                                                 const RequestPtr &req,
                                                 ThreadContext *tc,
                                                 BaseMMU::Mode mode)
{
    bool failed = (fault != NoFault);
    owner.translationComplete(this, failed);
}

void
FetchDirectedPrefetcher::regProbeListeners()
{
    // MultiPrefetcher and the SimObject descendant walk can both reach a
    // child. Keep the CPU FTQ subscriptions idempotent.
    if (ftqListenersRegistered)
        return;

    Base::regProbeListeners();

    if (cpu == nullptr) {
        warn("FetchDirectedPrefetcher: No CPU to listen from registered\n");
        return;
    }
    typedef ProbeListenerArgFunc<o3::FetchTargetPtr> FetchTargetListener;
    listeners.push_back(cpu->getProbeManager()->connect<FetchTargetListener>(
        "FTQInsert",
        [this](const o3::FetchTargetPtr &ft) { notifyFTQInsert(ft); }));

    listeners.push_back(cpu->getProbeManager()->connect<FetchTargetListener>(
        "FTQRemove",
        [this](const o3::FetchTargetPtr &ft) { notifyFTQRemove(ft); }));

    if (repeatTriggerFilterEnabled) {
        using SquashListener = ProbeListenerArgFunc<
            std::pair<ThreadID, uint64_t>>;
        listeners.push_back(cpu->getProbeManager()->connect<SquashListener>(
            "FetchSquash", [this](const auto &squash) {
                repeatTriggerFilter.squash(squash.first);
                stats.repeatTriggerFlushes++;
            }));
    }
    ftqListenersRegistered = true;
}

FetchDirectedPrefetcher::Stats::Stats(statistics::Group *parent, int pfq_size,
                                      int tq_size)
    : statistics::Group(parent),
      ADD_STAT(repeatTriggerChecks, statistics::units::Count::get(),
               "Enabled last-issued line filter checks before candidate generation"),
      ADD_STAT(repeatTriggerSuppressed, statistics::units::Count::get(),
               "Checks suppressed by the same last-issued virtual line"),
      ADD_STAT(repeatTriggerPassed, statistics::units::Count::get(),
               "Checks allowed by the last-issued line filter"),
      ADD_STAT(repeatTriggerUpdates, statistics::units::Count::get(),
               "getPacket emissions updating the current squash epoch record"),
      ADD_STAT(repeatTriggerStaleIssues, statistics::units::Count::get(),
               "getPacket emissions from an older squash epoch, not recorded"),
      ADD_STAT(repeatTriggerFlushes, statistics::units::Count::get(),
               "FetchSquash notifications invalidating the thread record"),
      ADD_STAT(fdipInsertions, statistics::units::Count::get(),
               "Number of notifications from an insertion in the FTQ"),
      ADD_STAT(pfIdentified, statistics::units::Count::get(),
               "Number of prefetches identified."),
      ADD_STAT(pfSquashed, statistics::units::Count::get(),
               "Number of prefetches squashed."),
      ADD_STAT(pfInPFQ, statistics::units::Count::get(),
               "Number of prefetches hit in the prefetch queue"),
      ADD_STAT(pfInTQ, statistics::units::Count::get(),
               "Number of prefetches hit in the translation queue"),
      ADD_STAT(pfInCache, statistics::units::Count::get(),
               "Number of prefetches hit in in cache"),
      ADD_STAT(pfInCachePrefetched, statistics::units::Count::get(),
               "Number of prefetches hit in cache but prefetched"),
      ADD_STAT(pfPacketsCreated, statistics::units::Count::get(),
               "Number of prefetch packets created"),
      ADD_STAT(pfCandidatesAdded, statistics::units::Count::get(),
               "Number of prefetch candidates added to the prefetch queue"),
      ADD_STAT(oneShotCandidates, statistics::units::Count::get(),
               "FTQ candidate lines observed for the first time"),
      ADD_STAT(balancedCandidates, statistics::units::Count::get(),
               "FTQ candidate lines observed for the second time"),
      ADD_STAT(biasedCandidates, statistics::units::Count::get(),
               "FTQ candidate lines observed at least three times"),
      ADD_STAT(translationFail, statistics::units::Count::get(),
               "Number of prefetches that failed translation"),
      ADD_STAT(translationSuccess, statistics::units::Count::get(),
               "Number of prefetches that succeeded translation"),
      ADD_STAT(pfqSizeDistAtNotify, statistics::units::Count::get(),
               "Distribution of the prefetch queue size at the time of "
               "notification of a new fetch target"),
      ADD_STAT(tqSizeDistAtNotify, statistics::units::Count::get(),
               "Distribution of the translation queue size at the time of "
               "notification of a new fetch target"),
      ADD_STAT(pfqInserts, statistics::units::Count::get(),
               "Number of insertions into the prefetch candidate queue"),
      ADD_STAT(pfqPops, statistics::units::Count::get(),
               "Number of uses into the prefetch candidate queue"),
      ADD_STAT(pfqDrops, statistics::units::Count::get(),
               "Number of drops into the prefetch candidate queue"),
      ADD_STAT(tqInserts, statistics::units::Count::get(),
               "Number of insertions into the prefetch translation queue"),
      ADD_STAT(tqPops, statistics::units::Count::get(),
               "Number of uses into the prefetch translation queue"),
      ADD_STAT(tqDrops, statistics::units::Count::get(),
               "Number of drops into the prefetch translation queue"),
      ADD_STAT(pdipWindowIssued, statistics::units::Count::get(),
               "FDIP requests issued while one or more PDIP hit windows are active"),
      ADD_STAT(pdipWindowUseful, statistics::units::Count::get(),
               "PDIP-window FDIP requests later used from the prefetched line"),
      ADD_STAT(pdipWindowTimelyUseful, statistics::units::Count::get(),
               "PDIP-window FDIP requests used before a demand miss"),
      ADD_STAT(pdipWindowLate, statistics::units::Count::get(),
               "PDIP-window FDIP requests with a demand miss before fill"),
      ADD_STAT(pdipWindowUnused, statistics::units::Count::get(),
               "PDIP-window FDIP lines evicted without a demand use"),
      ADD_STAT(pdipWindowDropped, statistics::units::Count::get(),
               "PDIP-window FDIP packets dropped by the cache"),
      ADD_STAT(pdipWindowUnresolved, statistics::units::Count::get(),
               "PDIP-window FDIP requests without a resolved demand-use or eviction outcome"),
      ADD_STAT(pdipOutsideIssued, statistics::units::Count::get(),
               "FDIP requests issued outside PDIP hit windows"),
      ADD_STAT(pdipOutsideUseful, statistics::units::Count::get(),
               "Outside-window FDIP requests later used from the prefetched line"),
      ADD_STAT(pdipOutsideTimelyUseful, statistics::units::Count::get(),
               "Outside-window FDIP requests used before a demand miss"),
      ADD_STAT(pdipOutsideLate, statistics::units::Count::get(),
               "Outside-window FDIP requests with a demand miss before fill"),
      ADD_STAT(pdipOutsideUnused, statistics::units::Count::get(),
               "Outside-window FDIP lines evicted without a demand use"),
      ADD_STAT(pdipOutsideDropped, statistics::units::Count::get(),
               "Outside-window FDIP packets dropped by the cache"),
      ADD_STAT(pdipOutsideUnresolved, statistics::units::Count::get(),
               "Outside-window FDIP requests without a resolved demand-use or eviction outcome"),
      ADD_STAT(pdipWindowAccuracy, statistics::units::Ratio::get(),
               "PDIP-window FDIP useful requests per issued request"),
      ADD_STAT(pdipWindowTimelyRate, statistics::units::Ratio::get(),
               "PDIP-window FDIP timely useful requests per issued request"),
      ADD_STAT(pdipWindowResolvedAccuracy, statistics::units::Ratio::get(),
               "PDIP-window FDIP useful fraction among resolved outcomes"),
      ADD_STAT(pdipOutsideAccuracy, statistics::units::Ratio::get(),
               "Outside-window FDIP useful requests per issued request"),
      ADD_STAT(pdipOutsideTimelyRate, statistics::units::Ratio::get(),
               "Outside-window FDIP timely useful requests per issued request"),
      ADD_STAT(pdipOutsideResolvedAccuracy, statistics::units::Ratio::get(),
               "Outside-window FDIP useful fraction among resolved outcomes")
{
    pfqSizeDistAtNotify.init(0, pfq_size, 4);
    tqSizeDistAtNotify.init(0, tq_size, 4);
    pdipWindowAccuracy = pdipWindowUseful / pdipWindowIssued;
    pdipWindowTimelyRate = pdipWindowTimelyUseful / pdipWindowIssued;
    pdipWindowResolvedAccuracy = pdipWindowUseful /
        (pdipWindowUseful + pdipWindowUnused + pdipWindowDropped);
    pdipOutsideAccuracy = pdipOutsideUseful / pdipOutsideIssued;
    pdipOutsideTimelyRate = pdipOutsideTimelyUseful / pdipOutsideIssued;
    pdipOutsideResolvedAccuracy = pdipOutsideUseful /
        (pdipOutsideUseful + pdipOutsideUnused + pdipOutsideDropped);
}

} // namespace prefetch
} // namespace gem5
