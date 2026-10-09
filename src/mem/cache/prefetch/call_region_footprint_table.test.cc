#include "mem/cache/prefetch/call_region_footprint_table.hh"
#include "mem/cache/prefetch/crft_call_tracker.hh"
#include "mem/cache/prefetch/crft_request.hh"

#include "gtest/gtest.h"

namespace gem5::prefetch
{
namespace
{
using Table = CallRegionFootprintTable;
const Table::TriggerTag T{0x1000, 0x2000};
const Table::TriggerTag U{0x1100, 0x2100};
constexpr Addr F = 0x3043;
constexpr Addr G = 0x4000;
constexpr Addr H = 0x5000;

Table::Feedback
feedback(const Table::TargetLink &link, Table::TriggerTag trigger = T,
         uint8_t index = Table::CallConfidenceIndex)
{
    return {trigger, link.actualCallTarget, link.generation,
            link.footprintVersion, index};
}
}

TEST(CrftTable, TwoIndependentTargetsAndThirdTargetReplacement)
{
    Table table(1, 8);
    ASSERT_TRUE(table.train(T, F, 0x3040));
    ASSERT_TRUE(table.train(T, F, 0x3080));
    ASSERT_TRUE(table.train(T, G, G));
    auto prediction = table.lookup(T);
    ASSERT_TRUE(prediction);
    const auto first = prediction->targets[0].link;
    const auto second = prediction->targets[1].link;
    EXPECT_EQ(first.actualCallTarget, F);
    EXPECT_EQ(first.callConfidence, 2);
    EXPECT_EQ(first.callMask, 3);
    EXPECT_EQ(second.actualCallTarget, G);
    EXPECT_EQ(second.callConfidence, 1);
    ASSERT_TRUE(table.train(T, H, H));
    prediction = table.lookup(T);
    ASSERT_TRUE(prediction);
    EXPECT_EQ(prediction->targets[0].link.actualCallTarget, F);
    EXPECT_EQ(prediction->targets[1].link.actualCallTarget, H);
    EXPECT_FALSE(table.penalize(feedback(second)));
    EXPECT_EQ(table.stats().targetReplacements, 1);
}

TEST(CrftTable, IndependentCondAndCallConfidence)
{
    Table table(1, 8);
    ASSERT_TRUE(table.train(T, F, 0x3040));
    ASSERT_TRUE(table.train(T, F, 0x3040));
    ASSERT_TRUE(table.train(T, G, G));
    ASSERT_TRUE(table.train(T, F, 0x9000, 0x9000));
    ASSERT_TRUE(table.train(T, F, 0x9040, 0x9000));
    auto prediction = table.lookup(T);
    ASSERT_TRUE(prediction);
    auto first = prediction->targets[0].link;
    ASSERT_TRUE(table.penalize(feedback(first, T, 0)));
    prediction = table.lookup(T);
    EXPECT_EQ(prediction->targets[0].link.callConfidence, 2);
    EXPECT_EQ(prediction->targets[0].link.condConfidence[0], 1);
    EXPECT_EQ(prediction->targets[1].link.callConfidence, 1);
}

TEST(CrftTable, SharedFunctionFootprintWithIndependentRelations)
{
    Table table(1, 8);
    ASSERT_TRUE(table.train(T, F, 0x9000, 0x9000));
    ASSERT_TRUE(table.train(T, F, 0x9040, 0x9000));
    ASSERT_TRUE(table.train(U, F, 0x9080, 0x9000));
    auto first = table.lookup(T);
    auto second = table.lookup(U);
    ASSERT_TRUE(first);
    ASSERT_TRUE(second);
    EXPECT_EQ(first->targets[0].function.cond[0].mask, 7);
    EXPECT_EQ(second->targets[0].function.cond[0].mask, 7);
    EXPECT_EQ(first->targets[0].link.condConfidence[0], 2);
    EXPECT_EQ(second->targets[0].link.condConfidence[0], 1);
    EXPECT_EQ(first->targets[0].link.callMask, 0);
}

TEST(CrftTable, ReplacingCondAnchorInvalidatesAllCondFeedback)
{
    Table table(1, 8);
    ASSERT_TRUE(table.train(T, F, 0x3040));
    ASSERT_TRUE(table.train(T, F, 0x3040));
    for (Addr anchor : {0x9000, 0xa000, 0xb000}) {
        ASSERT_TRUE(table.train(T, F, anchor, anchor));
        ASSERT_TRUE(table.train(T, F, anchor, anchor));
    }
    ASSERT_TRUE(table.train(U, F, 0xa000, 0xa000));
    auto before = table.lookup(T);
    const auto old = before->targets[0].link;
    ASSERT_TRUE(table.train(T, F, 0xc000, 0xc000));
    const auto after = table.lookup(T);
    const auto other = table.lookup(U);
    EXPECT_NE(after->targets[0].function.version, old.footprintVersion);
    EXPECT_EQ(after->targets[0].link.callConfidence, 2);
    EXPECT_EQ(after->targets[0].link.condConfidence[0], 1);
    EXPECT_EQ(after->targets[0].link.condConfidence[1], 0);
    EXPECT_EQ(after->targets[0].link.condConfidence[2], 0);
    EXPECT_EQ(other->targets[0].link.condConfidence[1], 0);
    EXPECT_FALSE(table.penalize(feedback(old, T, 1)));
}

TEST(CrftTable, MaskExtensionKeepsOtherRelationsConfidenceAndVersion)
{
    Table table(1, 8);
    ASSERT_TRUE(table.train(T, F, 0x9000, 0x9000));
    ASSERT_TRUE(table.train(T, F, 0x9000, 0x9000));
    const auto old = table.lookup(T)->targets[0].link;
    ASSERT_TRUE(table.train(U, F, 0x9100, 0x9000));
    const auto after = table.lookup(T);
    EXPECT_EQ(after->targets[0].link.condConfidence[0], 2);
    EXPECT_EQ(after->targets[0].link.footprintVersion, old.footprintVersion);
    EXPECT_EQ(after->targets[0].link.generation, old.generation);
    EXPECT_EQ(after->targets[0].function.cond[0].mask, 0x11);
}

TEST(CrftTable, FunctionEvictionPreservesCallButInvalidatesCond)
{
    Table table(1, 1);
    ASSERT_TRUE(table.train(T, F, 0x3040));
    ASSERT_TRUE(table.train(T, F, 0x9000, 0x9000));
    const auto old = table.lookup(T)->targets[0].link;
    ASSERT_TRUE(table.train(T, G, G));
    auto result = table.lookup(T);
    EXPECT_TRUE(result->targets[0].link.valid);
    EXPECT_FALSE(result->targets[0].function.valid);
    EXPECT_EQ(result->targets[0].link.callConfidence, 1);
    EXPECT_EQ(result->targets[0].link.condConfidence[0], 0);
    EXPECT_FALSE(table.penalize(feedback(old, T, 0)));
    ASSERT_TRUE(table.train(T, F, 0x9040, 0x9000));
    EXPECT_EQ(table.lookup(T)->targets[0].link.callConfidence, 1);
}

TEST(CrftTable, ExactEntryTagAndFiveBit64ByteMasks)
{
    Table table(1, 8);
    for (unsigned bit = 0; bit < 5; ++bit)
        ASSERT_TRUE(table.train(T, F, 0x3040 + bit * 64));
    EXPECT_FALSE(table.train(T, F, 0x3180));
    EXPECT_FALSE(table.train(T, F, 0x3000));
    const auto result = table.lookup(T);
    EXPECT_EQ(result->targets[0].link.callMask, 0x1f);
    EXPECT_FALSE(table.lookup({T.callPc, T.calleeEntry + 1}));
    EXPECT_EQ(Table::lineBit(F, 0x3040), 1);
    EXPECT_EQ(Table::lineBit(F, 0x3140), 16);
    EXPECT_EQ(Table::lineBit(F, 0x3180), 0);
}

TEST(CrftTable, LateObservationsRemainLowAndSaturating)
{
    Table table(1, 8);
    for (unsigned i = 0; i < 10; ++i)
        ASSERT_TRUE(table.train(T, F, 0x3040, MaxAddr, false));
    EXPECT_EQ(table.lookup(T)->targets[0].link.callConfidence, 1);
    for (unsigned i = 0; i < 10; ++i)
        ASSERT_TRUE(table.train(T, F, 0x3040));
    auto metadata = feedback(table.lookup(T)->targets[0].link);
    EXPECT_EQ(table.lookup(T)->targets[0].link.callConfidence, 3);
    for (unsigned i = 0; i < 10; ++i)
        EXPECT_TRUE(table.penalize(metadata));
    EXPECT_EQ(table.lookup(T)->targets[0].link.callConfidence, 0);
    table.reset();
    ASSERT_TRUE(table.train(T, F, 0x3040));
    EXPECT_FALSE(table.penalize(metadata));
}

TEST(CrftTable, TiesRotateAndReplacementUsesOldest)
{
    Table table(1, 8);
    ASSERT_TRUE(table.train(T, F, 0x3040));
    ASSERT_TRUE(table.train(T, G, G));
    const auto first = table.lookup(T)->order[0];
    EXPECT_NE(table.lookup(T)->order[0], first);
    ASSERT_TRUE(table.train(T, H, H));
    const auto result = table.lookup(T);
    EXPECT_EQ(result->targets[0].link.actualCallTarget, H);
    EXPECT_EQ(result->targets[1].link.actualCallTarget, G);
}

TEST(CrftCalls, OuterTriggerInnerOwnerAndReturnKeepsFifo)
{
    CrftCallTracker calls;
    const auto outer = calls.observe(1, T, 10);
    calls.commit(outer, T.callPc, T.calleeEntry, 12);
    const auto inner = calls.observe(2, U, 90);
    calls.commit(inner, U.callPc, U.calleeEntry, 95);
    EXPECT_EQ(calls.owner()->call->id, inner->id);
    EXPECT_EQ(calls.owner()->parentCallId, outer->id);
    EXPECT_EQ(calls.select(60, 100)->id, outer->id);
    calls.conditional(0x9001);
    calls.returned();
    EXPECT_EQ(calls.owner()->call->id, outer->id);
    EXPECT_EQ(calls.owner()->callCnt, 1);
    calls.conditional(0xa003);
    EXPECT_EQ(calls.owner()->condAnchor, 0xa000);
    EXPECT_EQ(calls.select(96, 100)->id, inner->id);
    calls.returned();
    EXPECT_EQ(calls.owner(), nullptr);
    calls.conditional(0xb000);
    EXPECT_EQ(calls.owner(), nullptr);
}

TEST(CrftCalls, UniqueRecursiveIdentitySquashAndSnapshot)
{
    CrftCallTracker calls;
    const auto first = calls.observe(1, T, 10);
    const auto second = calls.observe(2, T, 20);
    calls.commit(first, T.callPc, T.calleeEntry, 25);
    EXPECT_EQ(calls.owner()->call->id, first->id);
    calls.commit(second, T.callPc, T.calleeEntry, 30);
    EXPECT_EQ(calls.owner()->call->id, second->id);
    EXPECT_NE(first->id, second->id);
    const auto speculative = calls.observe(3, U, 40);
    auto snapshot = calls.select(50, 50);
    speculative->cancel(CrftCallRecord::Cancellation::Squashed);
    EXPECT_FALSE(snapshot->valid());
    EXPECT_FALSE(speculative->valid());
    EXPECT_EQ(calls.select(35, 50)->id, second->id);
}

TEST(CrftCalls, NearestLateTriggerIgnoresFutureCalls)
{
    CrftCallTracker calls;
    const auto first = calls.observe(1, T, 100);
    calls.observe(2, U, 110);
    EXPECT_EQ(calls.select(90, 105)->id, first->id);
    EXPECT_EQ(calls.select(90, 95), nullptr);
    for (unsigned i = 3; i <= 9; ++i)
        calls.observe(i, T, 100 + i * 10);
    EXPECT_NE(calls.select(100, 200)->id, first->id);
}

TEST(CrftCalls, CorrectedCallTargetCannotReusePredictedReadiness)
{
    CrftCallTracker calls;
    const auto wrong = calls.observe(1, T, 10);
    calls.commit(wrong, T.callPc, G, 100);
    EXPECT_FALSE(wrong->valid());
    ASSERT_NE(calls.owner(), nullptr);
    EXPECT_NE(calls.owner()->call->id, wrong->id);
    EXPECT_EQ(calls.owner()->calleeEntry, G);
    EXPECT_EQ(calls.owner()->call->readyTick, 100);
    EXPECT_EQ(calls.select(50, 90), nullptr);
    EXPECT_EQ(calls.select(50, 110)->tag.calleeEntry, G);
}

TEST(CrftCalls, TimelyOuterTriggerTrainsActualOwnerBeforeAndAfterReturn)
{
    Table table(1, 8);
    CrftCallTracker calls;
    const auto outer = calls.observe(1, T, 10);
    calls.commit(outer, T.callPc, T.calleeEntry, 12);
    const auto inner = calls.observe(2, U, 90);
    calls.commit(inner, U.callPc, U.calleeEntry, 95);
    const auto trigger = calls.select(60, 100);
    ASSERT_EQ(trigger->tag, T);
    calls.conditional(0x9000);
    ASSERT_TRUE(table.train(trigger->tag, calls.owner()->calleeEntry,
                            0x9000, calls.owner()->condAnchor));
    calls.returned();
    calls.conditional(0xa000);
    ASSERT_TRUE(table.train(trigger->tag, calls.owner()->calleeEntry,
                            0xa000, calls.owner()->condAnchor));
    const auto result = table.lookup(T);
    EXPECT_EQ(result->targets[0].link.actualCallTarget, U.calleeEntry);
    EXPECT_EQ(result->targets[0].function.cond[0].anchorLine, 0x9000);
    EXPECT_EQ(result->targets[1].link.actualCallTarget, T.calleeEntry);
    EXPECT_EQ(result->targets[1].function.cond[0].anchorLine, 0xa000);
    EXPECT_FALSE(table.lookup(U));
}

TEST(CrftCalls, HistorySquashOnlyCancelsItsSharedRecord)
{
    CrftCallTracker calls;
    const auto older = calls.observe(1, T, 10);
    const auto first = calls.observe(2, T, 20);
    const auto sibling = calls.observe(2, U, 21);
    const auto younger = calls.observe(3, T, 30);
    first->cancel(CrftCallRecord::Cancellation::Squashed);
    sibling->cancel(CrftCallRecord::Cancellation::Squashed);
    EXPECT_EQ(calls.pendingCount(), 2);
    EXPECT_FALSE(first->valid());
    EXPECT_FALSE(sibling->valid());
    EXPECT_TRUE(older->valid());
    EXPECT_TRUE(younger->valid());
    first->cancel(CrftCallRecord::Cancellation::Squashed);
    EXPECT_EQ(calls.counts().squashed, 2);
    EXPECT_EQ(calls.select(25, 40), older);
}

TEST(CrftCalls, ConsumedWrongPathHistorySquashInvalidatesMissSnapshot)
{
    CrftCallTracker calls;
    const auto wrong = calls.observe(1, T, 10);
    const auto correct = calls.observe(2, U, 20);
    auto missTrigger = calls.select(15, 25);
    ASSERT_EQ(missTrigger, wrong);
    wrong->cancel(CrftCallRecord::Cancellation::Squashed);
    EXPECT_FALSE(missTrigger->valid());
    EXPECT_EQ(calls.pendingCount(), 1);
    calls.commit(correct, U.callPc, U.calleeEntry, 30);
    ASSERT_NE(calls.owner(), nullptr);
    EXPECT_EQ(calls.owner()->call, correct);
    EXPECT_EQ(correct->readyTick, 20);
    EXPECT_EQ(calls.pendingCount(), 0);
    calls.returned();
    EXPECT_EQ(calls.select(25, 40), correct);
}

TEST(CrftCalls, SquashedInstructionPreservesSiblingAndCommittedOwner)
{
    CrftCallTracker calls;
    const auto outer = calls.observe(1, T, 10);
    calls.commit(outer, T.callPc, T.calleeEntry, 11);
    const auto wrong = calls.observe(2, T, 20);
    const auto sibling = calls.observe(2, U, 21);
    wrong->cancel(CrftCallRecord::Cancellation::Squashed);
    wrong->cancel(CrftCallRecord::Cancellation::Squashed);
    EXPECT_EQ(calls.counts().squashed, 1);
    EXPECT_FALSE(wrong->valid());
    EXPECT_TRUE(sibling->valid());
    EXPECT_EQ(calls.owner()->call, outer);
    calls.commit(sibling, U.callPc, U.calleeEntry, 25);
    EXPECT_EQ(calls.owner()->call, sibling);
    EXPECT_EQ(calls.owner()->parentCallId, outer->id);
    outer->cancel(CrftCallRecord::Cancellation::Discarded);
    EXPECT_TRUE(outer->valid());
    EXPECT_TRUE(sibling->valid());
}

TEST(CrftCalls, LongHistoryLifecycleDoesNotRetainWrongPathCalls)
{
    CrftCallTracker calls;
    std::weak_ptr<CrftCallTracker::Call> old;
    std::deque<CrftCallTracker::CallPtr> histories;
    for (uint64_t i = 1; i <= 100000; ++i) {
        auto call = calls.observe(i, T, i);
        if (i == 1)
            old = call;
        histories.push_back(call);
        if (histories.size() > 8) {
            histories.front()->cancel(CrftCallRecord::Cancellation::Squashed);
            histories.pop_front();
        }
        EXPECT_LE(calls.pendingCount(), 9);
    }
    EXPECT_TRUE(old.expired());
    EXPECT_EQ(calls.pendingPeak(), 9);
    for (const auto &call : histories)
        call->cancel(CrftCallRecord::Cancellation::Squashed);
    EXPECT_EQ(calls.pendingCount(), 0);
    EXPECT_EQ(calls.select(100001, 100001), nullptr);
}

TEST(CrftCalls, RepeatedStaticCallHasIndependentDynamicIdentity)
{
    CrftCallTracker calls;
    const auto old = calls.observe(1, T, 10);
    const auto replacement = calls.observe(1, T, 20);
    EXPECT_TRUE(old->valid());
    EXPECT_TRUE(replacement->valid());
    EXPECT_NE(old->id, replacement->id);
    EXPECT_EQ(calls.pendingCount(), 2);
    old->cancel(CrftCallRecord::Cancellation::Squashed);
    calls.commit(replacement, T.callPc, T.calleeEntry, 30);
    EXPECT_EQ(calls.owner()->call, replacement);
}

TEST(CrftCalls, FifoEvictionPreservesHistoryIdentityAndReadyTick)
{
    CrftCallTracker calls;
    const auto first = calls.observe(1, T, 10);
    std::vector<CrftCallTracker::CallPtr> histories;
    for (unsigned i = 2; i <= 8; ++i)
        histories.push_back(calls.observe(i, U, 10 * i));
    EXPECT_TRUE(first->valid());
    EXPECT_NE(calls.select(100, 100), first);
    calls.commit(first, T.callPc, T.calleeEntry, 100);
    ASSERT_NE(calls.owner(), nullptr);
    EXPECT_EQ(calls.owner()->call, first);
    EXPECT_EQ(calls.owner()->call->readyTick, 10);
    EXPECT_EQ(calls.pendingCount(), 7);
    EXPECT_EQ(calls.counts().discarded, 0);
}

TEST(CrftCalls, ResetInvalidatesEvictedRecordsWithoutDoubleCounting)
{
    CrftCallTracker calls;
    const auto first = calls.observe(1, T, 10);
    for (unsigned i = 2; i <= 8; ++i)
        calls.observe(i, U, 10 * i);
    const auto pending = calls.pendingCount();
    calls.reset();
    EXPECT_FALSE(first->valid());
    EXPECT_EQ(calls.pendingCount(), 0);
    EXPECT_EQ(calls.counts().reset, pending);
    first->cancel(CrftCallRecord::Cancellation::Squashed);
    EXPECT_EQ(calls.counts().squashed, 0);
    calls.commit(first, T.callPc, T.calleeEntry, 100);
    EXPECT_NE(calls.owner()->call, first);
    EXPECT_EQ(calls.owner()->call->readyTick, 100);
    EXPECT_EQ(calls.pendingCount(), 0);
}

TEST(CrftCalls, CorrectionAndDuplicateNotificationsAreIdempotent)
{
    CrftCallTracker calls;
    const auto wrong = calls.observe(1, T, 10);
    wrong->cancel(CrftCallRecord::Cancellation::Corrected);
    wrong->cancel(CrftCallRecord::Cancellation::Squashed);
    calls.commit(wrong, T.callPc, G, 100);
    const auto owner = calls.owner()->call;
    calls.commit(wrong, T.callPc, G, 101);
    EXPECT_EQ(calls.owner()->call, owner);
    calls.returned();
    EXPECT_EQ(calls.owner(), nullptr);
    EXPECT_EQ(calls.counts().corrected, 1);
    EXPECT_EQ(calls.counts().squashed, 0);
    EXPECT_EQ(calls.pendingCount(), 0);
}

TEST(CrftCalls, UnconsumedHistoryDiscardInvalidatesSurvivingMissReference)
{
    CrftCallTracker calls;
    auto history = calls.observe(1, T, 10);
    const auto miss = calls.select(20, 20);
    history->cancel(CrftCallRecord::Cancellation::Discarded);
    history.reset();
    EXPECT_FALSE(miss->valid());
    EXPECT_EQ(calls.pendingCount(), 0);
    EXPECT_EQ(calls.counts().discarded, 1);
}

TEST(CrftCalls, LifecycleCountsCloseAcrossCommitCancelResetAndRelease)
{
    CrftCallTracker calls;
    const auto committed = calls.observe(1, T, 10);
    calls.commit(committed, T.callPc, T.calleeEntry, 11);
    const auto squashed = calls.observe(2, T, 20);
    squashed->cancel(CrftCallRecord::Cancellation::Squashed);
    const auto corrected = calls.observe(3, T, 30);
    calls.commit(corrected, T.callPc, G, 31);
    calls.observe(4, T, 40);
    calls.reset();
    for (unsigned i = 5; i <= 11; ++i)
        calls.observe(i, U, 10 * i);
    const auto &counts = calls.counts();
    EXPECT_GT(counts.discarded, 0);
    EXPECT_GT(counts.reset, 0);
    EXPECT_EQ(counts.observed, counts.committed + counts.squashed +
              counts.corrected + counts.discarded + counts.reset + counts.pending);
}

TEST(CrftRequests, SameLineRetainsAllIndependentOwners)
{
    CrftRequestOwner first{{T, F, 1, 1, Table::CallConfidenceIndex}, 0, 1, 0x9000};
    CrftRequestOwner second{{T, G, 2, 1, 0}, 0, 1, 0x9000};
    std::vector<CrftCandidate> candidates;
    addCrftCandidate(candidates, 0x9000, true, first);
    addCrftCandidate(candidates, 0x903f, false, second);
    addCrftCandidate(candidates, 0x9000, true, first);
    ASSERT_EQ(candidates.size(), 1);
    EXPECT_EQ(candidates[0].owners.size(), 2);
    EXPECT_EQ(candidates[0].address, 0x9000);
    auto queued = candidates[0].owners;
    mergeCrftOwners(queued, {first, second});
    EXPECT_EQ(queued.size(), 2);
}

TEST(CrftRequests, MergedLineFeedbackUpdatesEveryRelationIndependently)
{
    Table table(1, 8);
    for (unsigned i = 0; i < 3; ++i) {
        ASSERT_TRUE(table.train(T, F, 0x9000, 0x9000));
        ASSERT_TRUE(table.train(T, G, 0x9000, 0x9000));
    }
    const auto result = table.lookup(T);
    std::vector<CrftCandidate> candidates;
    for (const auto &target : result->targets)
        addCrftCandidate(candidates, 0x9000, false,
            {feedback(target.link, T, 0), 0, 1, 0x9000});
    ASSERT_EQ(candidates.size(), 1);
    ASSERT_EQ(candidates[0].owners.size(), 2);
    for (const auto &owner : candidates[0].owners)
        EXPECT_TRUE(table.penalize(owner.feedback));
    const auto after = table.lookup(T);
    EXPECT_EQ(after->targets[0].link.condConfidence[0], 2);
    EXPECT_EQ(after->targets[1].link.condConfidence[0], 2);
}

} // namespace gem5::prefetch
