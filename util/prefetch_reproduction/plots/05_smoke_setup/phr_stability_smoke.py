"""Bounded SE instrumentation test; three passive PHR modes on the same FECs."""
import argparse
from pathlib import Path

import m5
from m5.objects import (
    AddrRange, BranchPredictor, Cache, FetchDirectedPrefetcher,
    MultiPrefetcher, PriorityDirectedPrefetcher, Process, Root, SEWorkload,
    SimpleBTB, SimpleMemory, SrcClockDomain, System, SystemXBar,
    TAGE_SC_L_64KB, VoltageDomain, X86O3CPU,
)

p = argparse.ArgumentParser()
p.add_argument("--binary", required=True)
p.add_argument("--observe", action="store_true")
p.add_argument("--reset-tick", type=int, default=0)
p.add_argument("--call-length", type=int, default=7)
p.add_argument("--cond-length", type=int, default=16)
a = p.parse_args()
system = System(mem_mode="timing", mem_ranges=[AddrRange("256MiB")], cache_line_size=64)
system.clk_domain = SrcClockDomain(clock="1GHz", voltage_domain=VoltageDomain())
system.cpu = X86O3CPU(decoupledFrontEnd=True, fetchTargetWidth=64,
    fetchBufferSize=32, max_insts_any_thread=1000000)
system.workload = SEWorkload.init_compatible(a.binary)
system.cpu.workload = Process(cmd=[a.binary])
system.cpu.createThreads()
system.cpu.branchPred = BranchPredictor(instShiftAmt=0, requiresBTBHit=True,
    takenOnlyHistory=True, btb=SimpleBTB(numEntries=8192, associativity=8),
    conditionalBranchPred=TAGE_SC_L_64KB(), enableFecBtb=False)
system.cpu.icache = Cache(size="1KiB", assoc=1, tag_latency=1, data_latency=1,
    response_latency=1, mshrs=8, tgts_per_mshr=16, is_read_only=True)
system.cpu.dcache = Cache(size="16KiB", assoc=2, tag_latency=1, data_latency=1,
    response_latency=1, mshrs=8, tgts_per_mshr=16)
children = [FetchDirectedPrefetcher(cpu=system.cpu), PriorityDirectedPrefetcher(
    cpu=system.cpu, pdip_key_mode="unified-trigger", event_trigger_training=True,
    virtual_targets=True, table_sets=512, table_assoc=8, tag_bits=10,
    training_probability=25, high_cost_cycles=10, pdip_debug_db="",
    phr_stability_db=str(Path(m5.options.outdir).resolve() / "phr.sqlite") if a.observe else "",
    phr_call_history_length=a.call_length, phr_cond_history_length=a.cond_length)]
system.cpu.icache.prefetcher = MultiPrefetcher(prefetchers=children)
for child in children:
    child.registerCache(system.cpu.icache)
    child.registerMMU(system.cpu.mmu)
system.cpu.icache.cpu_side = system.cpu.icache_port
system.cpu.dcache.cpu_side = system.cpu.dcache_port
system.membus = SystemXBar()
system.cpu.icache.mem_side = system.membus.cpu_side_ports
system.cpu.dcache.mem_side = system.membus.cpu_side_ports
system.cpu.mmu.connectWalkerPorts(system.membus.cpu_side_ports, system.membus.cpu_side_ports)
system.cpu.createInterruptController()
system.cpu.interrupts[0].pio = system.membus.mem_side_ports
system.cpu.interrupts[0].int_requestor = system.membus.cpu_side_ports
system.cpu.interrupts[0].int_responder = system.membus.mem_side_ports
system.system_port = system.membus.cpu_side_ports
system.memory = SimpleMemory(range=system.mem_ranges[0], latency="80ns")
system.memory.port = system.membus.mem_side_ports
root = Root(full_system=False, system=system)
m5.instantiate()
if a.reset_tick:
    event = m5.simulate(a.reset_tick)
    assert event.getCause() == "simulate() limit reached", event.getCause()
    m5.stats.dump()
    m5.stats.reset()
event = m5.simulate(2000000000)
print(f"PHR stability smoke exit: {event.getCause()} (code {event.getCode()})")
assert event.getCause() == "exiting with last active thread context" and not event.getCode()
