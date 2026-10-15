// SPDX-License-Identifier: BSD-3-Clause
#ifndef __CPU_TESTERS_X86_TLB_TESTER_HH__
#define __CPU_TESTERS_X86_TLB_TESTER_HH__

#include <functional>

#include "arch/generic/mmu.hh"
#include "arch/x86/tlb.hh"
#include "params/X86TLBTester.hh"
#include "sim/sim_object.hh"

namespace gem5
{

class X86TLBTester : public SimObject, public BaseMMU::Translation
{
  private:
    BaseCPU *cpu;
    System *system;
    ThreadContext *tc = nullptr;
    X86ISA::TLB *itb = nullptr;
    X86ISA::TLB *dtb = nullptr;
    X86ISA::TLB *l2 = nullptr;
    unsigned step = 0;
    Tick started = 0;
    Tick latency = 0;
    Cycles lookupLatency;
    Addr expected = 0;
    bool expectFault = false;
    bool expectLatency = false;
    bool delayed = false;
    bool squash = false;
    bool restored;
    unsigned completed = 0;
    EventFunctionWrapper event;

    void run();
    void next();
    void translate(Addr va, Addr pa, BaseMMU::Mode mode,
                   bool fault = false, bool timed = true, bool prefetch = false);
    void seed(X86ISA::TLB *tlb, Addr va, Addr pa, unsigned bits = 12,
              unsigned pcid = 0, bool nx = false, bool ro = false,
              bool global = false);
    void pcid(unsigned id);

  public:
    X86TLBTester(const X86TLBTesterParams &p);
    void startup() override;
    void markDelayed() override { delayed = true; }
    bool squashed() const override { return squash; }
    void finish(const Fault &fault, const RequestPtr &req, ThreadContext *tc,
                BaseMMU::Mode mode) override;
};

} // namespace gem5
#endif
