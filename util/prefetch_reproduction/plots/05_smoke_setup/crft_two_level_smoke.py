"""Bounded SE integration test for CRFT, not a performance measurement."""

import argparse

import m5
from m5.objects import (
    AddrRange, BranchPredictor, Cache, CallRegionPrefetcher, Process, Root,
    SEWorkload, SimpleBTB, SimpleMemory, SrcClockDomain, System, SystemXBar,
    TAGE_SC_L_64KB, VoltageDomain, X86Decoder, X86O3CPU,
)

parser = argparse.ArgumentParser()
parser.add_argument("--binary", required=True)
parser.add_argument("--fec-btb", action="store_true")
parser.add_argument("--physical-requests", action="store_true")
args = parser.parse_args()

system = System(mem_mode="timing", mem_ranges=[AddrRange("256MiB")],
                cache_line_size=64)
system.clk_domain = SrcClockDomain(clock="1GHz", voltage_domain=VoltageDomain())
system.cpu = X86O3CPU(decoupledFrontEnd=True, fetchTargetWidth=64,
                      fetchBufferSize=32, max_insts_any_thread=1000000)
system.workload = SEWorkload.init_compatible(args.binary)
system.cpu.workload = Process(cmd=[args.binary])
system.cpu.createThreads()
system.cpu.branchPred = BranchPredictor(
    instShiftAmt=0, requiresBTBHit=True, takenOnlyHistory=True,
    btb=SimpleBTB(numEntries=8192, associativity=8),
    conditionalBranchPred=TAGE_SC_L_64KB(), enableFecBtb=args.fec_btb,
)
system.cpu.icache = Cache(size="1KiB", assoc=1, tag_latency=1, data_latency=1,
                          response_latency=1, mshrs=8, tgts_per_mshr=16,
                          is_read_only=True)
system.cpu.dcache = Cache(size="16KiB", assoc=2, tag_latency=1, data_latency=1,
                          response_latency=1, mshrs=8, tgts_per_mshr=16)
crft = CallRegionPrefetcher(
    cpu=system.cpu, fec_btb_owner=system.cpu.branchPred,
    fec_btb_decoder=X86Decoder(isa=system.cpu.isa[0]),
    use_virtual_addresses=True, crft_sets=16, crft_assoc=4,
    high_cost_cycles=10, estimated_service_latency=40,
    physical_requests=args.physical_requests,
)
system.cpu.icache.prefetcher = crft
crft.registerCache(system.cpu.icache)
crft.registerMMU(system.cpu.mmu)
system.cpu.icache.cpu_side = system.cpu.icache_port
system.cpu.dcache.cpu_side = system.cpu.dcache_port
system.membus = SystemXBar()
system.cpu.icache.mem_side = system.membus.cpu_side_ports
system.cpu.dcache.mem_side = system.membus.cpu_side_ports
system.cpu.mmu.connectWalkerPorts(system.membus.cpu_side_ports,
                                 system.membus.cpu_side_ports)
system.cpu.createInterruptController()
system.cpu.interrupts[0].pio = system.membus.mem_side_ports
system.cpu.interrupts[0].int_requestor = system.membus.cpu_side_ports
system.cpu.interrupts[0].int_responder = system.membus.mem_side_ports
system.system_port = system.membus.cpu_side_ports
system.memory = SimpleMemory(range=system.mem_ranges[0], latency="80ns")
system.memory.port = system.membus.mem_side_ports
root = Root(full_system=False, system=system)
m5.instantiate()
event = m5.simulate(2000000000)
print(f"CRFT smoke exit: {event.getCause()} (code {event.getCode()})")
if event.getCause() != "exiting with last active thread context" or event.getCode():
    raise RuntimeError("CRFT smoke did not finish the complete test workload")
