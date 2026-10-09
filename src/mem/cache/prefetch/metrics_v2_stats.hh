// SPDX-License-Identifier: BSD-3-Clause
#ifndef __MEM_CACHE_PREFETCH_METRICS_V2_STATS_HH__
#define __MEM_CACHE_PREFETCH_METRICS_V2_STATS_HH__

#include "base/statistics.hh"
#include "mem/cache/prefetch/metrics_v2.hh"
#include "mem/request.hh"

namespace gem5
{
namespace prefetch
{

using RequestMetricsV2 = MetricsV2<RequestPtr>;

struct MetricsV2Stats : public statistics::Group
{
    explicit MetricsV2Stats(statistics::Group *parent);
    void sync(const RequestMetricsV2::Counts &c,
              const RequestMetricsV2::DemandCounts &d);

    statistics::Scalar dequeued, accepted, duplicateDropped;
    statistics::Scalar duplicateCache, duplicateMshr, duplicateWB;
    statistics::Scalar timelyUseful, lateUseful, lateMshr, lateReady;
    statistics::Scalar unused, otherClosed, otherInvalidated, otherNoFill;
    statistics::Scalar otherError, unknown, pending;
    statistics::Scalar carryInTimely, carryInLate, carryInClosed;
    statistics::Scalar timelyEpisodes, demandEpisodes, demandMissEpisodes;
    statistics::Scalar demandUnknownEpisodes;
    statistics::Scalar fillSamples, acceptToFillTicks, firstDemandSamples;
    statistics::Scalar acceptToDemandTicks, readyLeadTicks, lateWaitTicks;
    statistics::Scalar candidates, candidateMerged, candidateFiltered;
    statistics::Scalar translationStarted, physicalCandidates;
    statistics::Scalar translationSuccess, translationFailed, translationPending;
    statistics::Scalar translationTicks, pfqEnqueued, pfqDequeued, pfqCanceled;
    statistics::Scalar pfqPending, preQueueDropped, pfqWaitTicks;
    statistics::Formula accuracy, dequeueEffectiveness, timelyRate;
    statistics::Formula timelyYield, duplicateDropRate, unresolvedRate;
    statistics::Formula timelyCoverage;
};

} // namespace prefetch
} // namespace gem5
#endif
