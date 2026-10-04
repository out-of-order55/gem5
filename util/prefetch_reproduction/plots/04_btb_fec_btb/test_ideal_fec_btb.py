"""gem5 SE fixture: exercise the actual C++ oracle, without simulating a workload."""
import sys
import m5
from m5.objects import (AddrRange, BranchPredictor, DDR3_1600_8x8, Process,
                        Root, SEWorkload, SrcClockDomain, System, SystemXBar,
                        TimingSimpleCPU, VoltageDomain, X86Decoder, X86ISA, LocalBP)

binary = sys.argv[1]
system = System()
system.clk_domain = SrcClockDomain(clock="1GHz", voltage_domain=VoltageDomain())
system.mem_mode = "timing"
system.mem_ranges = [AddrRange("128MiB")]
system.membus = SystemXBar()
system.cpu = TimingSimpleCPU()
system.cpu.isa = [X86ISA()]
system.cpu.branchPred = BranchPredictor(
    enableIdealFecBtb=True, idealFecBtbDecoder=X86Decoder(isa=system.cpu.isa[0]),
    conditionalBranchPred=LocalBP())
system.cpu.icache_port = system.membus.cpu_side_ports
system.cpu.dcache_port = system.membus.cpu_side_ports
system.cpu.mmu.connectWalkerPorts(system.membus.cpu_side_ports,
                                  system.membus.cpu_side_ports)
system.mem_ctrl = m5.objects.MemCtrl(dram=DDR3_1600_8x8(range=system.mem_ranges[0]))
system.mem_ctrl.port = system.membus.mem_side_ports
system.system_port = system.membus.cpu_side_ports
system.workload = SEWorkload.init_compatible(binary)
system.cpu.workload = Process(cmd=[binary])
system.cpu.createThreads()
system.cpu.createInterruptController()
system.cpu.interrupts[0].pio = system.membus.mem_side_ports
system.cpu.interrupts[0].int_requestor = system.membus.cpu_side_ports
system.cpu.interrupts[0].int_responder = system.membus.mem_side_ports
root = Root(full_system=False, system=system)
m5.instantiate()
system.cpu.branchPred.getCCObject().idealFecBtbDirectedTest(
    system.cpu.getCCObject(), 0x400000)
m5.stats.dump()
