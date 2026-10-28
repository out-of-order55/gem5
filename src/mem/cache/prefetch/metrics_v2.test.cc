// SPDX-License-Identifier: BSD-3-Clause
#include "mem/cache/prefetch/metrics_v2.hh"

#include <gtest/gtest.h>
#include <memory>

namespace gem5
{
namespace prefetch
{
namespace
{
using Tracker = MetricsV2<uint64_t>;
constexpr Tracker::Line Line{0x1000, false};
constexpr uint32_t Fdip = 1, Pdip = 2, Crft = 3;

void admit(Tracker &t, uint64_t id, uint32_t owner = Fdip,
           Tracker::Line line = Line)
{
    t.dequeued(owner);
    t.accepted(id, owner, line, 10);
}
void closure(const Tracker &t, uint32_t owner)
{
    const auto c = t.snapshot(owner);
    EXPECT_EQ(c.dequeued, c.accepted + c.duplicates());
    EXPECT_EQ(c.accepted, c.closed() + c.pending);
    EXPECT_EQ(c.firstDemandSamples, c.timelyUseful + c.late());
    const auto d = t.demandCounts();
    EXPECT_EQ(d.episodes, t.total().timelyEpisodes + d.miss + d.unknown);
}

TEST(MetricsV2, TimelyFeedbackSelectsActualReadyFirstSupply)
{
    Tracker t;
    EXPECT_FALSE(t.timelySource(Line, 30, true, 25)); // No accepted supply.
    admit(t, 1, Pdip);
    EXPECT_FALSE(t.timelySource(Line, 30, true, 25)); // Not filled.
    t.response(1, Line, 20, 40, true, false, false, true);
    EXPECT_FALSE(t.timelySource(Line, 30, true, 40)); // Filled, not ready.
    EXPECT_FALSE(t.timelySource(Line, 40, false, 40)); // Not readable.
    ASSERT_TRUE(t.timelySource(Line, 40, true, 40));
    EXPECT_EQ(*t.timelySource(Line, 40, true, 40), 1U);
    t.demand(Line, 40, true, 40);
    EXPECT_FALSE(t.timelySource(Line, 50, true, 40)); // Never repeat reward.
    t.remove(Line, Tracker::Removal::Eviction);
    EXPECT_FALSE(t.timelySource(Line, 50, true, 40));
    admit(t, 2, Fdip); // Same target, different issuing request/owner.
    t.response(2, Line, 60, 65, true, false, false, true);
    t.reset(); // Carry-in preserves real source identity.
    ASSERT_TRUE(t.timelySource(Line, 70, true, 65));
    EXPECT_EQ(*t.timelySource(Line, 70, true, 65), 2U);
    t.demand(Line, 70, true, 65);
    EXPECT_FALSE(t.timelySource(Line, 80, true, 65));
    EXPECT_EQ(t.snapshot(Fdip).carryInTimely, 1U);
}

TEST(MetricsV2, LateFirstDemandNeverBecomesTimelyFeedback)
{
    Tracker t;
    admit(t, 1, Pdip);
    t.response(1, Line, 20, 40, true, false, false, true);
    EXPECT_FALSE(t.timelySource(Line, 30, true, 40));
    t.demand(Line, 30, true, 40);
    EXPECT_FALSE(t.timelySource(Line, 50, true, 40));
    EXPECT_EQ(t.snapshot(Pdip).lateReady, 1U);
    t.remove(Line, Tracker::Removal::Eviction);
    admit(t, 2, Pdip);
    t.demand(Line, 55, false, 0); // Demand merged into prefetch MSHR.
    t.response(2, Line, 60, 65, true, true, false, true);
    EXPECT_FALSE(t.timelySource(Line, 70, true, 65));
    closure(t, Pdip);
}

TEST(MetricsV2, ReadyUseIsOncePerGeneration)
{
    Tracker t;
    admit(t, 1);
    t.response(1, Line, 20, 25, true, false, false, true);
    t.demand(Line, 30, true, 25);
    t.demand(Line, 40, true, 25);
    t.remove(Line, Tracker::Removal::Eviction);
    EXPECT_EQ(t.snapshot(Fdip).timelyUseful, 1);
    EXPECT_EQ(t.snapshot(Fdip).unused, 0);
    EXPECT_EQ(t.snapshot(Fdip).readyLeadTicks, 5);
    EXPECT_EQ(t.liveRequests(), 0);
    closure(t, Fdip);
}

TEST(MetricsV2, DemandMergesAreOneLateUse)
{
    Tracker t;
    admit(t, 1, Pdip);
    t.demand(Line, 15, false, 0);
    t.demand(Line, 16, false, 0);
    EXPECT_EQ(t.snapshot(Pdip).late(), 0);
    EXPECT_EQ(t.snapshot(Pdip).pending, 1);
    t.response(1, Line, 20, 25, true, true, false, true);
    t.demand(Line, 30, true, 25);
    EXPECT_EQ(t.snapshot(Pdip).lateMshr, 1);
    EXPECT_EQ(t.snapshot(Pdip).timelyUseful, 0);
    EXPECT_EQ(t.snapshot(Pdip).lateWaitTicks, 10);
    EXPECT_EQ(t.demandCounts().miss, 1);
    closure(t, Pdip);
}

TEST(MetricsV2, DemandEpisodeSurvivesLaterPrefetchAdmission)
{
    Tracker t;
    t.demand(Line, 10, false, 0);
    admit(t, 1, Pdip);
    t.response(1, Line, 20, 25, true, true, false, true);
    EXPECT_EQ(t.snapshot(Pdip).unknown, 1);
    EXPECT_EQ(t.snapshot(Pdip).lateMshr, 0);
    EXPECT_EQ(t.demandCounts().episodes, 1);
    EXPECT_EQ(t.demandCounts().miss, 1);
    closure(t, Pdip);
}

TEST(MetricsV2, FillBeforeDemandDoesNotImplyReady)
{
    Tracker t;
    admit(t, 1, Crft);
    t.response(1, Line, 20, 40, true, false, false, true);
    t.demand(Line, 30, true, 40);
    t.demand(Line, 50, true, 40);
    EXPECT_EQ(t.snapshot(Crft).lateReady, 1);
    EXPECT_EQ(t.snapshot(Crft).lateMshr, 0);
    EXPECT_EQ(t.snapshot(Crft).timelyEpisodes, 0);
    closure(t, Crft);
}

TEST(MetricsV2, ExactReadyBoundaryIsTimely)
{
    Tracker t;
    admit(t, 1);
    t.response(1, Line, 20, 25, true, false, false, true);
    t.demand(Line, 25, true, 25);
    EXPECT_EQ(t.snapshot(Fdip).timelyUseful, 1);
    closure(t, Fdip);
}

TEST(MetricsV2, CrossChildDuplicatesGetNoUsefulness)
{
    Tracker t;
    admit(t, 1, Fdip);
    for (auto drop : {Tracker::Drop::Cache, Tracker::Drop::Mshr,
                      Tracker::Drop::WriteBuffer}) {
        t.dequeued(Pdip);
        t.dropped(Pdip, drop);
    }
    t.response(1, Line, 20, 25, true, false, false, true);
    t.demand(Line, 30, true, 25);
    EXPECT_EQ(t.snapshot(Pdip).accepted, 0);
    EXPECT_EQ(t.snapshot(Pdip).duplicates(), 3);
    EXPECT_EQ(t.snapshot(Pdip).timelyEpisodes, 0);
    closure(t, Fdip);
    closure(t, Pdip);
}

TEST(MetricsV2, SecurityDomainIsPartOfSupplyKey)
{
    Tracker t;
    const Tracker::Line secure{Line.address, true};
    admit(t, 1, Fdip);
    admit(t, 2, Crft, secure);
    t.response(1, Line, 20, 25, true, false, false, true);
    t.response(2, secure, 20, 25, true, false, false, true);
    t.demand(secure, 30, true, 25);
    t.remove(Line, Tracker::Removal::Eviction);
    EXPECT_EQ(t.snapshot(Fdip).unused, 1);
    EXPECT_EQ(t.snapshot(Crft).timelyUseful, 1);
    closure(t, Fdip);
    closure(t, Crft);
}

TEST(MetricsV2, UnusedAndInvalidationAreDistinct)
{
    Tracker t;
    admit(t, 1);
    t.response(1, Line, 20, 25, true, false, false, true);
    t.remove(Line, Tracker::Removal::Invalidation);
    t.remove(Line, Tracker::Removal::Eviction);
    EXPECT_EQ(t.snapshot(Fdip).invalidated, 1);
    EXPECT_EQ(t.snapshot(Fdip).unused, 0);
    closure(t, Fdip);
}

TEST(MetricsV2, ErrorDoesNotBecomeLateUseful)
{
    Tracker t;
    admit(t, 1);
    t.demand(Line, 15, false, 0);
    t.response(1, Line, 20, 25, false, true, true, false);
    EXPECT_EQ(t.snapshot(Fdip).error, 1);
    EXPECT_EQ(t.snapshot(Fdip).late(), 0);
    closure(t, Fdip);
}

TEST(MetricsV2, NoAllocationStillCreditsActualSuppliedDemand)
{
    Tracker t;
    admit(t, 1);
    t.demand(Line, 15, false, 0);
    t.response(1, Line, 20, 25, false, true, false, true);
    EXPECT_EQ(t.snapshot(Fdip).lateMshr, 1);
    EXPECT_EQ(t.snapshot(Fdip).noFill, 0);
    EXPECT_EQ(t.liveRequests(), 0);
    closure(t, Fdip);
}

TEST(MetricsV2, NoAllocationWithoutDemandClosesOther)
{
    Tracker t;
    admit(t, 1);
    t.response(1, Line, 20, 25, false, false, false, true);
    EXPECT_EQ(t.snapshot(Fdip).noFill, 1);
    closure(t, Fdip);
}

TEST(MetricsV2, ResetPreservesUnconsumedCarryIn)
{
    Tracker t;
    admit(t, 1, Crft);
    t.response(1, Line, 20, 25, true, false, false, true);
    t.reset();
    t.demand(Line, 30, true, 25);
    EXPECT_EQ(t.snapshot(Crft).accepted, 0);
    EXPECT_EQ(t.snapshot(Crft).timelyUseful, 0);
    EXPECT_EQ(t.snapshot(Crft).carryInTimely, 1);
    EXPECT_EQ(t.snapshot(Crft).timelyEpisodes, 1);
    closure(t, Crft);
}

TEST(MetricsV2, ResetPreservesInflightDemandAndFinishedGeneration)
{
    Tracker t;
    admit(t, 1);
    t.demand(Line, 15, false, 0);
    t.reset();
    t.response(1, Line, 20, 25, true, true, false, true);
    t.demand(Line, 30, true, 25);
    EXPECT_EQ(t.snapshot(Fdip).carryInLate, 1);
    EXPECT_EQ(t.demandCounts().episodes, 0);
    t.reset();
    t.demand(Line, 40, true, 25);
    EXPECT_EQ(t.demandCounts().episodes, 0);
    closure(t, Fdip);
}

TEST(MetricsV2, RefetchCreatesNewEpisode)
{
    Tracker t;
    t.demand(Line, 10, false, 0);
    t.response(99, Line, 20, 25, true, true, false, true);
    t.demand(Line, 30, true, 25);
    t.remove(Line, Tracker::Removal::Eviction);
    admit(t, 1, Pdip);
    t.response(1, Line, 20, 25, true, false, false, true);
    t.demand(Line, 30, true, 25);
    EXPECT_EQ(t.demandCounts().episodes, 2);
    EXPECT_EQ(t.demandCounts().miss, 1);
    EXPECT_EQ(t.snapshot(Pdip).timelyEpisodes, 1);
    closure(t, Pdip);
}

TEST(MetricsV2, MissingProvenanceIsExplicitUnknown)
{
    Tracker t;
    t.demand(Line, 30, true, 25);
    EXPECT_EQ(t.demandCounts().unknown, 1);
    admit(t, 1);
    t.response(1, Line, 20, 25, true, true, false, true);
    EXPECT_EQ(t.snapshot(Fdip).unknown, 1);
    closure(t, Fdip);
}

TEST(MetricsV2, PendingSnapshotIncludesInflightAndResident)
{
    Tracker t;
    admit(t, 1);
    admit(t, 2, Fdip, {0x2000, false});
    t.response(2, {0x2000, false}, 20, 25, true, false, false, true);
    EXPECT_EQ(t.snapshot(Fdip).pending, 2);
    closure(t, Fdip);
}

TEST(MetricsV2, UpstreamTranslationAndQueueClosures)
{
    Tracker t;
    t.candidate(Crft, Tracker::Candidate::Merged);
    t.candidate(Crft, Tracker::Candidate::Filtered);
    t.candidate(Crft, Tracker::Candidate::Translation);
    t.begin(1, Crft, true, 10);
    EXPECT_EQ(t.snapshot(Crft).translationPending, 1);
    t.translated(1, false, 30);
    t.queued(1, 30);
    t.endStage(1, true, 40);
    t.candidate(Crft, Tracker::Candidate::Translation);
    t.begin(2, Crft, true, 10);
    t.translated(2, true, 30);
    t.endStage(2, false, 30);
    t.candidate(Crft, Tracker::Candidate::Physical);
    t.begin(3, Crft, false, 40);
    t.queued(3, 40);
    t.endStage(3, false, 50);
    const auto c = t.snapshot(Crft);
    EXPECT_EQ(c.candidates, c.candidateMerged + c.candidateFiltered +
                           c.translationStarted + c.physicalCandidates);
    EXPECT_EQ(c.translationStarted, c.translationSuccess +
              c.translationFailed + c.translationPending);
    EXPECT_EQ(c.pfqEnqueued, c.pfqDequeued + c.pfqCanceled + c.pfqPending);
    EXPECT_EQ(c.translationTicks, 40);
    EXPECT_EQ(c.pfqWaitTicks, 10);
}

TEST(MetricsV2, RetainedRequestIdentitySurvivesOwnerSquashAndPreventsReuse)
{
    MetricsV2<std::shared_ptr<int>> t;
    auto id = std::make_shared<int>(1);
    std::weak_ptr<int> weak = id;
    t.dequeued(Crft);
    t.accepted(id, Crft, {0x1000, false}, 10);
    t.response(id, {0x1000, false}, 20, 25, true, false, false, true);
    id.reset();
    EXPECT_FALSE(weak.expired());
    t.demand({0x1000, false}, 30, true, 25);
    EXPECT_EQ(t.snapshot(Crft).timelyUseful, 1);
    t.remove({0x1000, false}, decltype(t)::Removal::Eviction);
    EXPECT_TRUE(weak.expired());
}

} // anonymous namespace
} // namespace prefetch
} // namespace gem5
