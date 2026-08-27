/* Copyright (c) 2026 */

#include <gtest/gtest.h>

#include "mem/cache/replacement_policies/emissary_lru_rp.hh"
#include "mem/cache/cache_blk.hh"
#include "params/EmissaryLRURP.hh"

namespace
{

class EmissaryLRUTest : public ::testing::Test
{
  protected:
    gem5::EventQueue eventQueue{"EmissaryLRUTest Queue"};
    gem5::EmissaryLRURPParams params;
    std::shared_ptr<gem5::replacement_policy::EmissaryLRU> policy;

    void SetUp() override
    {
        params.eventq_index = 0;
        params.protected_ways = 1;
        policy = std::make_shared<gem5::replacement_policy::EmissaryLRU>(
            params);
        gem5::curEventQueue(&eventQueue);
    }
};

TEST_F(EmissaryLRUTest, SingleCandidateIsAlwaysVictim)
{
    gem5::CacheBlk entry;
    entry.replacementData = policy->instantiateEntry();
    gem5::ReplacementCandidates candidates{&entry};
    EXPECT_EQ(policy->getVictim(candidates), &entry);
}

TEST_F(EmissaryLRUTest, ProtectsFecLineWhileQuotaIsAvailable)
{
    gem5::CacheBlk protectedEntry;
    gem5::CacheBlk unprotectedEntry;
    protectedEntry.replacementData = policy->instantiateEntry();
    unprotectedEntry.replacementData = policy->instantiateEntry();
    gem5::ReplacementCandidates candidates{&protectedEntry, &unprotectedEntry};

    policy->reset(unprotectedEntry.replacementData);
    eventQueue.setCurTick(gem5::curTick() + 1);
    policy->reset(protectedEntry.replacementData);
    protectedEntry.setPBit();

    EXPECT_EQ(policy->getVictim(candidates), &unprotectedEntry);
}

TEST_F(EmissaryLRUTest, FallsBackToLruWhenProtectionQuotaIsFull)
{
    gem5::CacheBlk oldProtected;
    gem5::CacheBlk newUnprotected;
    gem5::CacheBlk secondProtected;
    oldProtected.replacementData = policy->instantiateEntry();
    newUnprotected.replacementData = policy->instantiateEntry();
    secondProtected.replacementData = policy->instantiateEntry();
    gem5::ReplacementCandidates candidates{
        &oldProtected, &newUnprotected, &secondProtected};

    policy->reset(oldProtected.replacementData);
    oldProtected.setPBit();
    eventQueue.setCurTick(gem5::curTick() + 1);
    policy->reset(newUnprotected.replacementData);
    eventQueue.setCurTick(gem5::curTick() + 1);
    policy->reset(secondProtected.replacementData);
    secondProtected.setPBit();

    // Two protected lines exceed the one-line quota, so ordinary LRU applies.
    EXPECT_EQ(policy->getVictim(candidates), &oldProtected);
}

TEST_F(EmissaryLRUTest, InvalidateReleasesProtection)
{
    gem5::CacheBlk protectedEntry;
    gem5::CacheBlk unprotectedEntry;
    protectedEntry.replacementData = policy->instantiateEntry();
    unprotectedEntry.replacementData = policy->instantiateEntry();
    gem5::ReplacementCandidates candidates{&protectedEntry, &unprotectedEntry};

    policy->reset(protectedEntry.replacementData);
    protectedEntry.setPBit();
    eventQueue.setCurTick(gem5::curTick() + 1);
    policy->reset(unprotectedEntry.replacementData);
    policy->invalidate(protectedEntry.replacementData);
    protectedEntry.invalidate();

    EXPECT_EQ(policy->getVictim(candidates), &protectedEntry);
}

} // anonymous namespace
