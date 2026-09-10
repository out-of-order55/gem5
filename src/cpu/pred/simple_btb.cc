/*
 * Copyright (c) 2022-2023 The University of Edinburgh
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
 * Copyright (c) 2004-2005 The Regents of The University of Michigan
 * All rights reserved.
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

#include "cpu/pred/simple_btb.hh"

#include <algorithm>

#include "base/intmath.hh"
#include "base/trace.hh"
#include "debug/BTB.hh"

namespace gem5::branch_prediction
{

SimpleBTB::SimpleBTB(const SimpleBTBParams &p)
    : BranchTargetBuffer(p),
      btb("simpleBTB", p.numEntries, p.associativity,
          p.btbReplPolicy, p.btbIndexingPolicy,
          BTBEntry(genTagExtractor(p.btbIndexingPolicy))),
      victimBtb(p.victimBtb)
{
    DPRINTF(BTB, "BTB: Creating BTB object.\n");

    fatal_if(p.numEntries == 0 || p.associativity == 0,
             "BTB entries and associativity must be non-zero");
    fatal_if(p.numEntries % p.associativity,
             "BTB entries must be divisible by associativity");
}

void
SimpleBTB::memInvalidate()
{
    btb.clear();
    if (victimBtb)
        victimBtb->memInvalidate();
    fecEntriesByLine.clear();
    fecEntryLines.clear();
}

BTBEntry *
SimpleBTB::findEntry(Addr instPC, ThreadID tid)
{
    return btb.findEntry({instPC, tid});
}

bool
SimpleBTB::valid(ThreadID tid, Addr instPC)
{
    BTBEntry *entry = btb.findEntry({instPC, tid});

    return entry != nullptr;
}

bool
SimpleBTB::victimValid(ThreadID tid, Addr instPC)
{
    return victimBtb && victimBtb->valid(tid, instPC);
}

// @todo Create some sort of return struct that has both whether or not the
// address is valid, and also the address.  For now will just use addr = 0 to
// represent invalid entry.
const PCStateBase *
SimpleBTB::lookup(ThreadID tid, Addr instPC, BranchType type)
{
    stats.lookups[type]++;

    BTBEntry *entry = btb.accessEntry({instPC, tid});

    if (entry) {
        return entry->target.get();
    }

    stats.misses[type]++;
    return nullptr;
}

const StaticInstPtr
SimpleBTB::getInst(ThreadID tid, Addr instPC)
{
    BTBEntry *entry = btb.findEntry({instPC, tid});

    if (entry) {
        return entry->inst;
    }

    return nullptr;
}

const PCStateBase *
SimpleBTB::victimLookup(ThreadID tid, Addr instPC, BranchType type)
{
    return victimBtb ? victimBtb->lookup(tid, instPC, type) : nullptr;
}

const StaticInstPtr
SimpleBTB::victimGetInst(ThreadID tid, Addr instPC)
{
    return victimBtb ? victimBtb->getInst(tid, instPC) : nullptr;
}

void
SimpleBTB::victimInvalidate(ThreadID tid, Addr instPC)
{
    if (victimBtb)
        victimBtb->invalidateEntry(tid, instPC);
}

void
SimpleBTB::setFecBtbMetadata(ThreadID tid, Addr instPC, uint8_t position,
                              uint8_t counter)
{
    BTBEntry *entry = btb.findEntry({instPC, tid});
    fatal_if(!entry, "Cannot initialize metadata for a missing FEC-BTB entry");
    removeFecBtbEntry(entry);
    entry->setFecBtbMetadata(position, counter);
    const Addr line = instPC - position;
    fecEntriesByLine[line].push_back(entry);
    fecEntryLines.emplace(entry, line);
}

bool
SimpleBTB::fecBtbCounterSaturated(ThreadID tid, Addr instPC)
{
    BTBEntry *entry = btb.findEntry({instPC, tid});
    return entry && entry->fecBtbCounterSaturated();
}

void
SimpleBTB::invalidateFecBtbEntry(ThreadID tid, Addr instPC)
{
    invalidateEntry(tid, instPC);
}

void
SimpleBTB::invalidateEntry(ThreadID tid, Addr instPC)
{
    BTBEntry *entry = btb.findEntry({instPC, tid});
    if (entry) {
        removeFecBtbEntry(entry);
        btb.invalidate(entry);
    }
}

void
SimpleBTB::removeFecBtbEntry(BTBEntry *entry)
{
    auto line_it = fecEntryLines.find(entry);
    if (line_it == fecEntryLines.end())
        return;

    auto entries_it = fecEntriesByLine.find(line_it->second);
    assert(entries_it != fecEntriesByLine.end());
    auto &entries = entries_it->second;
    entries.erase(std::remove(entries.begin(), entries.end(), entry),
                  entries.end());
    if (entries.empty())
        fecEntriesByLine.erase(entries_it);
    fecEntryLines.erase(line_it);
}

void
SimpleBTB::insertVictim(BTBEntry *entry)
{
    if (!victimBtb || !entry->isValid())
        return;

    victimBtb->update(entry->getTag().tid, entry->getPC(), *entry->target,
                      BranchType::NoBranch, entry->inst);
}

unsigned
SimpleBTB::updateFecBtbCounters(ThreadID tid, Addr line,
                                uint8_t predecessor_position,
                                uint8_t line_size, bool increment)
{
    unsigned updates = 0;
    auto entries_it = fecEntriesByLine.find(line);
    if (entries_it == fecEntriesByLine.end())
        return updates;

    for (BTBEntry *entry : entries_it->second) {
        if (entry->getTag().tid != tid ||
            entry->fecBtbPos() <= predecessor_position ||
            entry->fecBtbPos() >= line_size) {
            continue;
        }
        entry->updateFecBtbCounter(increment);
        ++updates;
    }
    return updates;
}

void
SimpleBTB::update(ThreadID tid, Addr instPC,
                  const PCStateBase &target,
                  BranchType type, StaticInstPtr inst)
{
    stats.updates[type]++;

    BTBEntry *victim = btb.findVictimNoInvalidate({instPC, tid});
    insertVictim(victim);
    removeFecBtbEntry(victim);
    btb.invalidate(victim);

    // A committed victim hit is promoted by this primary update. Retaining
    // the old sidecar copy would consume victim capacity with a duplicate.
    victimInvalidate(tid, instPC);

    btb.insertEntry({instPC, tid}, victim);
    victim->update(target, inst);
}


} // namespace gem5::branch_prediction
