// SPDX-License-Identifier: BSD-3-Clause
#include "mem/cache/prefetch/metrics_v2_stats.hh"

namespace gem5
{
namespace prefetch
{

MetricsV2Stats::MetricsV2Stats(statistics::Group *parent)
  : statistics::Group(parent, "prefetchMetricsV2"),
    ADD_STAT(dequeued, statistics::units::Count::get(), "Physical PFQ dequeues"),
    ADD_STAT(accepted, statistics::units::Count::get(), "ROI accepted requests"),
    ADD_STAT(duplicateDropped, statistics::units::Count::get(), "Admission duplicate drops"),
    ADD_STAT(duplicateCache, statistics::units::Count::get(), "Cache duplicate drops"),
    ADD_STAT(duplicateMshr, statistics::units::Count::get(), "MSHR duplicate drops"),
    ADD_STAT(duplicateWB, statistics::units::Count::get(), "Write buffer duplicate drops"),
    ADD_STAT(timelyUseful, statistics::units::Count::get(), "ROI accepted first use with ready readable data"),
    ADD_STAT(lateUseful, statistics::units::Count::get(), "ROI accepted first use before ready data"),
    ADD_STAT(lateMshr, statistics::units::Count::get(), "First demand serviced by prefetch MSHR response"),
    ADD_STAT(lateReady, statistics::units::Count::get(), "First resident demand before whenReady"),
    ADD_STAT(unused, statistics::units::Count::get(), "Unused ROI accepted request evicted"),
    ADD_STAT(otherClosed, statistics::units::Count::get(), "Other non-use terminal outcomes"),
    ADD_STAT(otherInvalidated, statistics::units::Count::get(), "Unused invalidated requests"),
    ADD_STAT(otherNoFill, statistics::units::Count::get(), "Response without retained data"),
    ADD_STAT(otherError, statistics::units::Count::get(), "Error response closures"),
    ADD_STAT(unknown, statistics::units::Count::get(), "Unclassified accepted closures"),
    ADD_STAT(pending, statistics::units::Count::get(), "Unconsumed ROI accepted inflight or resident"),
    ADD_STAT(carryInTimely, statistics::units::Count::get(), "Timely uses of pre-ROI accepted requests"),
    ADD_STAT(carryInLate, statistics::units::Count::get(), "Late uses of pre-ROI accepted requests"),
    ADD_STAT(carryInClosed, statistics::units::Count::get(), "Other pre-ROI closures"),
    ADD_STAT(timelyEpisodes, statistics::units::Count::get(), "ROI demand episodes supplied timely by this owner"),
    ADD_STAT(demandEpisodes, statistics::units::Count::get(), "Shared cache ROI first-demand episodes"),
    ADD_STAT(demandMissEpisodes, statistics::units::Count::get(), "Shared cache first demands without ready data"),
    ADD_STAT(demandUnknownEpisodes, statistics::units::Count::get(), "Shared cache episodes without supply provenance"),
    ADD_STAT(fillSamples, statistics::units::Count::get(), "ROI accepted data fill samples"),
    ADD_STAT(acceptToFillTicks, statistics::units::Tick::get(), "Sum of acceptance to fill ticks"),
    ADD_STAT(firstDemandSamples, statistics::units::Count::get(), "ROI accepted useful first demand samples"),
    ADD_STAT(acceptToDemandTicks, statistics::units::Tick::get(), "Sum of acceptance to first demand ticks"),
    ADD_STAT(readyLeadTicks, statistics::units::Tick::get(), "Sum of timely ready-to-demand lead ticks"),
    ADD_STAT(lateWaitTicks, statistics::units::Tick::get(), "Sum of late demand-to-ready wait ticks"),
    ADD_STAT(candidates, statistics::units::Count::get(), "Virtual or physical target candidates examined"),
    ADD_STAT(candidateMerged, statistics::units::Count::get(), "Candidates merged with an existing predictor request"),
    ADD_STAT(candidateFiltered, statistics::units::Count::get(), "Candidates filtered before request creation"),
    ADD_STAT(translationStarted, statistics::units::Count::get(), "ROI candidate cohort translation requests"),
    ADD_STAT(physicalCandidates, statistics::units::Count::get(), "ROI candidate cohort direct physical requests"),
    ADD_STAT(translationSuccess, statistics::units::Count::get(), "ROI started translations completed successfully"),
    ADD_STAT(translationFailed, statistics::units::Count::get(), "ROI started translations failed"),
    ADD_STAT(translationPending, statistics::units::Count::get(), "ROI started translations still pending"),
    ADD_STAT(translationTicks, statistics::units::Tick::get(), "Sum of ROI cohort translation latency ticks"),
    ADD_STAT(pfqEnqueued, statistics::units::Count::get(), "ROI candidate cohort PFQ insertions"),
    ADD_STAT(pfqDequeued, statistics::units::Count::get(), "ROI candidate cohort PFQ dequeues"),
    ADD_STAT(pfqCanceled, statistics::units::Count::get(), "ROI candidate cohort PFQ cancellations"),
    ADD_STAT(pfqPending, statistics::units::Count::get(), "ROI candidate cohort PFQ entries pending"),
    ADD_STAT(preQueueDropped, statistics::units::Count::get(), "ROI request cohort discarded before PFQ insertion"),
    ADD_STAT(pfqWaitTicks, statistics::units::Tick::get(), "Sum of ROI candidate cohort enqueue-to-dequeue ticks"),
    ADD_STAT(accuracy, statistics::units::Ratio::get(), "(timelyUseful+lateUseful)/accepted; zero denominator is NaN"),
    ADD_STAT(dequeueEffectiveness, statistics::units::Ratio::get(), "Useful/dequeued; zero denominator is NaN"),
    ADD_STAT(timelyRate, statistics::units::Ratio::get(), "Timely/useful; zero denominator is NaN"),
    ADD_STAT(timelyYield, statistics::units::Ratio::get(), "Timely/accepted; zero denominator is NaN"),
    ADD_STAT(duplicateDropRate, statistics::units::Ratio::get(), "Duplicate/dequeued; zero denominator is NaN"),
    ADD_STAT(unresolvedRate, statistics::units::Ratio::get(), "(unknown+pending)/accepted; zero denominator is NaN"),
    ADD_STAT(timelyCoverage, statistics::units::Ratio::get(), "Owner timely episodes/shared demand episodes")
{
    accuracy = (timelyUseful + lateUseful) / accepted;
    dequeueEffectiveness = (timelyUseful + lateUseful) / dequeued;
    timelyRate = timelyUseful / (timelyUseful + lateUseful);
    timelyYield = timelyUseful / accepted;
    duplicateDropRate = duplicateDropped / dequeued;
    unresolvedRate = (unknown + pending) / accepted;
    timelyCoverage = timelyEpisodes / demandEpisodes;
}

void
MetricsV2Stats::sync(const RequestMetricsV2::Counts &c,
                     const RequestMetricsV2::DemandCounts &d)
{
    dequeued = c.dequeued;
    accepted = c.accepted;
    duplicateDropped = c.duplicates();
    duplicateCache = c.duplicateCache;
    duplicateMshr = c.duplicateMshr;
    duplicateWB = c.duplicateWB;
    timelyUseful = c.timelyUseful;
    lateUseful = c.late();
    lateMshr = c.lateMshr;
    lateReady = c.lateReady;
    unused = c.unused;
    otherClosed = c.other();
    otherInvalidated = c.invalidated;
    otherNoFill = c.noFill;
    otherError = c.error;
    unknown = c.unknown;
    pending = c.pending;
    carryInTimely = c.carryInTimely;
    carryInLate = c.carryInLate;
    carryInClosed = c.carryInClosed;
    timelyEpisodes = c.timelyEpisodes;
    demandEpisodes = d.episodes;
    demandMissEpisodes = d.miss;
    demandUnknownEpisodes = d.unknown;
    fillSamples = c.fillSamples;
    acceptToFillTicks = c.acceptToFillTicks;
    firstDemandSamples = c.firstDemandSamples;
    acceptToDemandTicks = c.acceptToDemandTicks;
    readyLeadTicks = c.readyLeadTicks;
    lateWaitTicks = c.lateWaitTicks;
    candidates = c.candidates;
    candidateMerged = c.candidateMerged;
    candidateFiltered = c.candidateFiltered;
    translationStarted = c.translationStarted;
    physicalCandidates = c.physicalCandidates;
    translationSuccess = c.translationSuccess;
    translationFailed = c.translationFailed;
    translationPending = c.translationPending;
    translationTicks = c.translationTicks;
    pfqEnqueued = c.pfqEnqueued;
    pfqDequeued = c.pfqDequeued;
    pfqCanceled = c.pfqCanceled;
    pfqPending = c.pfqPending;
    preQueueDropped = c.preQueueDropped;
    pfqWaitTicks = c.pfqWaitTicks;
}

} // namespace prefetch
} // namespace gem5
