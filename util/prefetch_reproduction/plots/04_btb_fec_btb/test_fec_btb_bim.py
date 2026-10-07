"""gem5 SE fixture: exercise the actual C++ oracle, without simulating a workload."""
import argparse
import sys
import m5
from m5.objects import (AddrRange, BranchPredictor, DDR3_1600_8x8, Process,
                        Root, SEWorkload, SrcClockDomain, System, SystemXBar,
                        TimingSimpleCPU, VoltageDomain, X86Decoder, X86ISA, LocalBP, TAGE, TAGE_SC_L_64KB)

parser = argparse.ArgumentParser()
parser.add_argument("binary")
parser.add_argument("--predictor", choices=("tage", "scl", "unsupported"), default="scl")
parser.add_argument("--prime-main", action="store_true",
                    help="Also check warmed BIM exclusion on a real main BTB hit")
parser.add_argument("--no-sql", action="store_true")
args = parser.parse_args()
binary = args.binary
predictor = {"tage": TAGE, "scl": TAGE_SC_L_64KB, "unsupported": LocalBP}[args.predictor]()
system = System()
system.clk_domain = SrcClockDomain(clock="1GHz", voltage_domain=VoltageDomain())
system.mem_mode = "timing"
system.mem_ranges = [AddrRange("128MiB")]
system.membus = SystemXBar()
system.cpu = TimingSimpleCPU()
system.cpu.isa = [X86ISA()]
system.cpu.branchPred = BranchPredictor(
    enableIdealFecBtb=True, enableIdealFecBim=True, idealFecBtbDecoder=X86Decoder(isa=system.cpu.isa[0]),
    idealFecBtbSql=not args.no_sql,
    conditionalBranchPred=predictor)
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
# A dump at tick zero is suppressed by gem5. Advance one tick so the actual
# object's counters are emitted; this does not execute an application ROI.
m5.simulate(1)
bp = system.cpu.branchPred.getCCObject()
if args.prime_main:
    # Populate an actual main BTB entry with the metadata regression helper.
    # The BIM helper then exercises its normal-hit assertion through predict().
    bp.idealFecBtbDirectedTest(system.cpu.getCCObject(), 0x400000)
    m5.stats.reset()
# First exercise real BPU fallback and commit-only BIM training, then reset the
# ROI and repeat. Learned state survives; measurement counters start at zero.
bp.fecBimWarmupDirectedTest(system.cpu.getCCObject(), 0x400000)
m5.stats.reset()
bp.fecBimWarmupDirectedTest(system.cpu.getCCObject(), 0x400000)
bp.fecBimWarmupDirectedTest(system.cpu.getCCObject(), 0x400050)
m5.stats.dump()
