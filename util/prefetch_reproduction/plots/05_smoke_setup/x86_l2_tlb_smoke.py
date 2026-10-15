"""Bounded x86 translation correctness test; no guest performance measurement."""

import argparse
from pathlib import Path

import m5
from m5.objects import (
    AddrRange, Root, SimpleMemory, SrcClockDomain, System, SystemXBar,
    VoltageDomain, X86BareMetalWorkload, X86TimingSimpleCPU, X86TLBTester,
)

parser = argparse.ArgumentParser()
parser.add_argument("--latency", type=int, default=8)
parser.add_argument("--restore")
parser.add_argument("--checkpoint", action="store_true")
parser.add_argument("--legacy", action="store_true",
                    help="Restore an old-key L1-only checkpoint")
args = parser.parse_args()

system = System(mem_mode="timing", mem_ranges=[AddrRange("64MiB")])
system.clk_domain = SrcClockDomain(clock="1GHz", voltage_domain=VoltageDomain())
system.cpu = X86TimingSimpleCPU()
system.workload = X86BareMetalWorkload()
system.cpu.createThreads()
system.cpu.mmu.itb.size = 2
system.cpu.mmu.dtb.size = 2
system.cpu.mmu.addL2TLB(size=16, lookup_latency=args.latency)
system.membus = SystemXBar()
system.cpu.icache_port = system.membus.cpu_side_ports
system.cpu.dcache_port = system.membus.cpu_side_ports
system.cpu.mmu.connectWalkerPorts(system.membus.cpu_side_ports,
                                 system.membus.cpu_side_ports)
system.cpu.createInterruptController()
system.cpu.interrupts[0].pio = system.membus.mem_side_ports
system.cpu.interrupts[0].int_requestor = system.membus.cpu_side_ports
system.cpu.interrupts[0].int_responder = system.membus.mem_side_ports
system.system_port = system.membus.cpu_side_ports
system.memory = SimpleMemory(range=system.mem_ranges[0], latency="10ns")
system.memory.port = system.membus.mem_side_ports
root = Root(full_system=True, system=system)
system.tester = X86TLBTester(
    cpu=system.cpu, system=system, itb=system.cpu.mmu.itb,
    dtb=system.cpu.mmu.dtb, lookup_latency=args.latency,
    restored=bool(args.restore) and not args.legacy,
)
m5.instantiate(args.restore)
event = m5.simulate(100000000)
if event.getCause() == "X86 L2 TLB lookup pending":
    m5.drain()
    print("X86 L2 pending lookup drained; X86 L2 TLB tests passed")
else:
    if event.getCause() != "X86 L2 TLB tests passed" or event.getCode():
        raise RuntimeError("Directed L2 TLB smoke failed")
print(f"X86 L2 smoke exit: {event.getCause()}")
if args.checkpoint:
    m5.checkpoint(str(Path(m5.options.outdir) / "checkpoint"))
