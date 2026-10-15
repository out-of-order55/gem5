# SPDX-License-Identifier: BSD-3-Clause
from m5.SimObject import SimObject
from m5.params import Param


class X86TLBTester(SimObject):
    """Directed translations against a suspended CPU and real FS page tables."""

    type = "X86TLBTester"
    cxx_class = "gem5::X86TLBTester"
    cxx_header = "cpu/testers/x86_tlb/x86_tlb_tester.hh"
    cpu = Param.BaseCPU("CPU whose MMU is tested; no guest instructions execute")
    system = Param.System("System containing the physical test page tables")
    itb = Param.X86TLB("Instruction TLB under test")
    dtb = Param.X86TLB("Data TLB under test")
    lookup_latency = Param.Cycles(8, "Expected L2 latency")
    restored = Param.Bool(False, "Verify seeded TLB entries after restore")
