// SPDX-License-Identifier: BSD-3-Clause
#include "cpu/testers/x86_tlb/x86_tlb_tester.hh"

#include "arch/x86/mmu.hh"
#include "arch/x86/regs/misc.hh"
#include "arch/x86/types.hh"
#include "sim/byteswap.hh"
#include "base/logging.hh"
#include "cpu/base.hh"
#include "cpu/thread_context.hh"
#include "sim/sim_exit.hh"
#include "sim/system.hh"

namespace gem5
{

using namespace X86ISA;

X86TLBTester::X86TLBTester(const X86TLBTesterParams &p)
    : SimObject(p), cpu(p.cpu), system(p.system),
      itb(p.itb), dtb(p.dtb), lookupLatency(p.lookup_latency),
      restored(p.restored),
      event([this] { run(); }, name() + ".start")
{}

void
X86TLBTester::startup()
{
    tc = cpu->getContext(0);
    tc->suspend();
    schedule(event, cpu->clockEdge(Cycles(1)));
}

void
X86TLBTester::seed(TLB *tlb, Addr va, Addr pa, unsigned bits,
                   unsigned id, bool nx, bool ro, bool global)
{
    TlbEntry entry(0, va, pa, false, ro);
    entry.logBytes = bits;
    entry.noExec = nx;
    entry.global = global;
    tlb->insert(va, entry, id);
}

void
X86TLBTester::pcid(unsigned id)
{
    tc->setMiscRegNoEffect(misc_reg::Cr3, 0x1000 | id);
}

void
X86TLBTester::run()
{
    auto *mmu = static_cast<MMU *>(tc->getMMUPtr());
    l2 = dynamic_cast<TLB *>(itb->nextLevel());
    panic_if(!l2 || l2 != dtb->nextLevel(), "Tester requires shared X86 L2");
    latency = cpu->cyclesToTicks(lookupLatency);
    if (restored) {
        auto key = l2->concAddrPcid(0xb000, 2);
        panic_if(!l2->lookup(key, false) || !dtb->lookup(key, false),
                 "Checkpoint lost a PCID-tagged translation");
        panic_if(l2->lookup(key, false)->paddr != 0x2b000,
                 "Checkpoint changed physical address");
    } else if (auto *entry = dtb->lookup(dtb->concAddrPcid(0xb000, 2), false)) {
        panic_if(entry->paddr != 0x2b000 ||
                 l2->lookup(l2->concAddrPcid(0xb000, 2), false),
                 "Legacy checkpoint conversion / empty L2 failed");
        inform("X86 L2 legacy checkpoint converted; new L2 is empty");
    }
    mmu->flushAll();

    HandyM5Reg handy = 0;
    handy.prot = 1;
    handy.paging = 1;
    handy.mode = LongMode;
    handy.submode = SixtyFourBitMode;
    tc->setMiscRegNoEffect(misc_reg::M5Reg, handy);
    CR0 cr0 = 0;
    cr0.pe = 1;
    cr0.pg = 1;
    cr0.wp = 1;
    tc->setMiscRegNoEffect(misc_reg::Cr0, cr0);
    CR4 cr4 = 0;
    cr4.pae = 1;
    cr4.pcide = 1;
    tc->setMiscRegNoEffect(misc_reg::Cr4, cr4);
    Efer efer = 0;
    efer.lma = 1;
    efer.lme = 1;
    efer.nxe = 1;
    tc->setMiscRegNoEffect(misc_reg::Efer, efer);
    pcid(0);

    // 4-level tables: first 2MiB uses 4KiB leaves, next region is a 2MiB leaf.
    auto put = [this](Addr addr, uint64_t value) {
        value = htole(value);
        system->physProxy.writeBlob(addr, &value, sizeof(value));
    };
    put(0x1000, 0x2007);
    put(0x2000, 0x3007);
    put(0x3000, 0x4007);
    put(0x3008, 0x200087);
    put(0x4040, 0x18007);
    put(0x4050, 0x1a007);
    next();
}

void
X86TLBTester::translate(Addr va, Addr pa, BaseMMU::Mode mode,
                        bool fault, bool timed, bool prefetch)
{
    auto req = std::make_shared<Request>(va, 8,
        mode == BaseMMU::Execute ? Request::INST_FETCH : Request::Flags(0),
        Request::funcRequestorId, 0, tc->contextId());
    if (prefetch)
        req->setFlags(Request::PREFETCH);
    expected = pa;
    expectFault = fault;
    expectLatency = timed;
    started = curTick();
    delayed = false;
    tc->getMMUPtr()->translateTiming(req, tc, this, mode);
}

void
X86TLBTester::finish(const Fault &fault, const RequestPtr &req,
                     ThreadContext *, BaseMMU::Mode)
{
    panic_if((fault != NoFault) != expectFault,
             "TLB test step %u returned unexpected fault", step);
    panic_if(fault == NoFault && req->getPaddr() != expected,
             "TLB step %u: got %#x expected %#x", step,
             req->getPaddr(), expected);
    if (expectLatency)
        panic_if(curTick() - started != latency || (latency && !delayed),
                 "TLB step %u: wrong L2 latency", step);
    if (step == 3 || step == 12)
        panic_if(curTick() != started, "L1 hit incurred L2 latency");
    squash = false;
    ++completed;
    next();
}

void
X86TLBTester::next()
{
    // L1 sizes are two entries, L2 has sixteen in the test configuration.
    switch (step++) {
      case 0:
        translate(0x8123, 0x18123, BaseMMU::Read, false, false);
        return;
      case 1:
        panic_if(!l2->lookup(0x8000, false), "Walk did not fill L2");
        seed(dtb, 0x1000000, 0x1000000);
        seed(dtb, 0x1200000, 0x1200000);
        translate(0x8123, 0x18123, BaseMMU::Read);
        return;
      case 2:
        translate(0x8123, 0x18123, BaseMMU::Read, false, false);
        return;
      case 3:
        translate(0x8123, 0x18123, BaseMMU::Execute);
        return;
      case 4:
        seed(dtb, 0x9000, 0x19000, 12, 0, true);
        translate(0x9000, 0, BaseMMU::Execute, true);
        return;
      case 5:
        seed(dtb, 0xc000, 0x1c000, 12, 0, false, true);
        itb->flushAll();
        dtb->flushAll();
        translate(0xc000, 0, BaseMMU::Write, true);
        return;
      case 6:
        translate(0xa000, 0x1a000, BaseMMU::Execute, false, false, true);
        return;
      case 7:
        translate(0x201234, 0x201234, BaseMMU::Read, false, false);
        return;
      case 8:
        dtb->flushAll();
        translate(0x202345, 0x202345, BaseMMU::Read);
        return;
      case 9:
        seed(l2, 0xb000, 0x1b000, 12, 1);
        seed(l2, 0xb000, 0x2b000, 12, 2);
        pcid(1);
        translate(0xb123, 0x1b123, BaseMMU::Read);
        return;
      case 10:
        pcid(2);
        translate(0xb123, 0x2b123, BaseMMU::Read);
        return;
      case 11:
        pcid(1);
        translate(0xb123, 0x1b123, BaseMMU::Read, false, false);
        return;
      case 12:
        seed(l2, 0x400000, 0x800000, 21, 1);
        seed(l2, 0x400000, 0xa00000, 21, 2);
        translate(0x401234, 0x801234, BaseMMU::Read);
        return;
      case 13:
        pcid(2);
        translate(0x401234, 0xa01234, BaseMMU::Read);
        return;
      case 14:
        if (latency) {
            squash = true;
            translate(0x7000, 0, BaseMMU::Read, true);
            return;
        }
        [[fallthrough]];
      case 15:
        if (latency) {
            pcid(0);
            seed(dtb, 0x7000, 0x17000);
            dtb->flushAll();
            translate(0x7000, 0x17000, BaseMMU::Read);
            // Return to Python with a pending L2 event; m5.drain must wait
            // for its callback and the remaining synchronous assertions.
            exitSimLoop("X86 L2 TLB lookup pending");
            return;
        }
        [[fallthrough]];
      case 16: {
        auto *mmu = static_cast<MMU *>(tc->getMMUPtr());
        mmu->demapPage(0x401234, 0);
        for (auto *tlb : {itb, dtb, l2}) {
            for (unsigned id : {1, 2})
                panic_if(tlb->lookup(tlb->concAddrPcid(0x401000, id), false),
                         "INVLPG failed to remove large-page/PCID entry");
        }
        pcid(0);
        seed(dtb, 0xe000, 0x1e000, 12, 0, false, false, true);
        seed(itb, 0xf000, 0x1f000);
        mmu->flushNonGlobal();
        panic_if(!dtb->lookup(0xe000, false) || !l2->lookup(0xe000, false) ||
                 itb->lookup(0xf000, false) || l2->lookup(0xf000, false),
                 "flushNonGlobal failed across the hierarchy");
        panic_if(!l2->lookup(l2->concAddrPcid(0xe000, 2), false),
                 "Global translation was not shared across PCIDs");
        mmu->flushAll();
        panic_if(dtb->lookup(0xe000, false) || l2->lookup(0xe000, false),
                 "flushAll failed to remove global mappings");
        for (unsigned i = 0; i < 16; ++i)
            seed(l2, 0x100000 + i * 0x1000, 0x100000 + i * 0x1000);
        l2->lookup(0x100000); // Refresh oldest: the second entry must go next.
        seed(l2, 0x110000, 0x110000);
        panic_if(l2->lookup(0x101000, false) ||
                 !l2->lookup(0x100000, false) ||
                 !l2->lookup(0x110000, false), "L2 capacity/LRU failed");
        seed(l2, 0xffff800040000000, 0x40000000, 30, 7);
        auto *large = l2->lookup(l2->concAddrPcid(0xffff800041234000, 7));
        panic_if(!large || large->paddr != 0x40000000 ||
                 l2->lookup(l2->concAddrPcid(0xffff800041234000, 6)),
                 "Canonical high VA / 1GiB / PCID lookup failed");
        // Leave nonzero-PCID state for checkpoint round-trip validation.
        seed(dtb, 0xb000, 0x2b000, 12, 2);
        inform("X86 L2 TLB PASS: %u translations; PCID, NX, RO, large pages, "
               "LRU, shared refill, invalidation and timing", completed);
        exitSimLoop("X86 L2 TLB tests passed");
        return;
      }
      default:
        panic("Unexpected TLB test step");
    }
}

} // namespace gem5
