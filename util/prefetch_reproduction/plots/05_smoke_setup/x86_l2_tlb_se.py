"""Bounded guest execution integration smoke for the optional x86 STLB."""

import argparse

import m5
from m5.objects import (
    AddrRange, BranchPredictor, Cache, FetchDirectedPrefetcher, MultiPrefetcher,
    PriorityDirectedPrefetcher, Process, Root, SEWorkload, SimpleMemory,
    SimpleBTB, SrcClockDomain, System, SystemXBar, TAGE_SC_L_64KB,
    VoltageDomain, X86AtomicSimpleCPU,
    X86O3CPU, X86TimingSimpleCPU,
)

parser = argparse.ArgumentParser()
parser.add_argument("--binary", required=True)
parser.add_argument("--cpu", choices=("timing", "o3", "atomic"), default="timing")
parser.add_argument("--entries", type=int, default=32)
parser.add_argument("--prefetch", choices=("none", "fdip-pdip"), default="none")
args = parser.parse_args()
if args.prefetch != "none" and args.cpu != "o3":
    parser.error("FDIP/PDIP integration uses the O3 decoupled frontend")

system = System(mem_mode="atomic" if args.cpu == "atomic" else "timing",
                mem_ranges=[AddrRange("256MiB")])
system.clk_domain = SrcClockDomain(clock="1GHz", voltage_domain=VoltageDomain())
if args.cpu == "o3":
    system.cpu = X86O3CPU(decoupledFrontEnd=True, fetchTargetWidth=64,
                          fetchBufferSize=32, max_insts_any_thread=1000000)
    system.cpu.branchPred = BranchPredictor(
        instShiftAmt=0, requiresBTBHit=True, takenOnlyHistory=True,
        btb=SimpleBTB(numEntries=8192, associativity=8),
        conditionalBranchPred=TAGE_SC_L_64KB(), enableFecBtb=False,
    )
else:
    cls = X86AtomicSimpleCPU if args.cpu == "atomic" else X86TimingSimpleCPU
    system.cpu = cls(max_insts_any_thread=1000000)
system.workload = SEWorkload.init_compatible(args.binary)
system.cpu.workload = Process(cmd=[args.binary])
system.cpu.createThreads()
system.cpu.mmu.itb.size = 2
system.cpu.mmu.dtb.size = 2
if args.entries:
    system.cpu.mmu.addL2TLB(size=args.entries, lookup_latency=8)
system.cpu.icache = Cache(size="4KiB", assoc=2, tag_latency=1,
                          data_latency=1, response_latency=1,
                          mshrs=8, tgts_per_mshr=16, is_read_only=True)
system.cpu.dcache = Cache(size="16KiB", assoc=2, tag_latency=1,
                          data_latency=1, response_latency=1,
                          mshrs=8, tgts_per_mshr=16)
if args.prefetch == "fdip-pdip":
    fdip = FetchDirectedPrefetcher(cpu=system.cpu)
    pdip = PriorityDirectedPrefetcher(
        cpu=system.cpu, virtual_targets=True, pdip_key_mode="unified-trigger",
        event_trigger_training=True,
        source_relative_target_encoding=False, pdip_debug_db="",
    )
    system.cpu.icache.prefetcher = MultiPrefetcher(prefetchers=[fdip, pdip])
    for child in (fdip, pdip):
        child.registerCache(system.cpu.icache)
        child.registerMMU(system.cpu.mmu)
system.membus = SystemXBar()
system.cpu.icache.cpu_side = system.cpu.icache_port
system.cpu.dcache.cpu_side = system.cpu.dcache_port
system.cpu.icache.mem_side = system.membus.cpu_side_ports
system.cpu.dcache.mem_side = system.membus.cpu_side_ports
system.cpu.mmu.connectWalkerPorts(system.membus.cpu_side_ports,
                                 system.membus.cpu_side_ports)
system.cpu.createInterruptController()
system.cpu.interrupts[0].pio = system.membus.mem_side_ports
system.cpu.interrupts[0].int_requestor = system.membus.cpu_side_ports
system.cpu.interrupts[0].int_responder = system.membus.mem_side_ports
system.system_port = system.membus.cpu_side_ports
system.memory = SimpleMemory(range=system.mem_ranges[0], latency="10ns")
system.memory.port = system.membus.mem_side_ports
root = Root(full_system=False, system=system)
m5.instantiate()
event = m5.simulate(2000000000)
print(f"X86 L2 SE smoke exit: {event.getCause()} (code {event.getCode()})")
if event.getCause() != "exiting with last active thread context" or event.getCode():
    raise RuntimeError("SE workload did not complete")
