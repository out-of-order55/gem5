"""SE ownership/type timing test with staged geometry changes and data checks."""
import argparse
import json
from pathlib import Path

import m5
from m5.objects import (AddrRange, BranchPredictor, Cache,
    FetchDirectedPrefetcher, L2XBar, MultiPrefetcher, PdipMetadataControl,
    PriorityDirectedPrefetcher, Process, Root, SEWorkload, SimpleBTB,
    SimpleMemory, SrcClockDomain, System, SystemXBar, TAGE_SC_L_64KB,
    VoltageDomain, X86O3CPU)

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--binary', required=True)
p.add_argument('--lazy', action='store_true')
p.add_argument('--ways', type=int, choices=(4,8,12,16), default=12)
p.add_argument('--reset-tick', type=int, default=0)
p.add_argument('--sequential-access', action='store_true')
p.add_argument('--tag-latency', type=int, default=8)
p.add_argument('--data-latency', type=int, default=8)
p.add_argument('--metadata-line-trace', action='store_true',
               help='Record line issue/completion timestamps for timing validation')

a = p.parse_args()
s = System(mem_mode='timing', mem_ranges=[AddrRange('256MiB')], cache_line_size=64)
s.clk_domain = SrcClockDomain(clock='1GHz', voltage_domain=VoltageDomain())
s.cpu = X86O3CPU(decoupledFrontEnd=True, fetchTargetWidth=64,
                fetchBufferSize=32, max_insts_any_thread=1_000_000)
s.workload = SEWorkload.init_compatible(a.binary)
s.cpu.workload = Process(cmd=[a.binary])
s.cpu.createThreads()
s.cpu.branchPred = BranchPredictor(instShiftAmt=0, requiresBTBHit=True,
    takenOnlyHistory=True, btb=SimpleBTB(numEntries=8192, associativity=8),
    conditionalBranchPred=TAGE_SC_L_64KB(), enableFecBtb=False)
s.cpu.icache = Cache(size='4KiB', assoc=2, tag_latency=2, data_latency=2,
    response_latency=1, mshrs=8, tgts_per_mshr=16, is_read_only=True)
s.cpu.dcache = Cache(size='4KiB', assoc=2, tag_latency=2, data_latency=2,
    response_latency=1, mshrs=8, tgts_per_mshr=16)
s.l2 = Cache(size='1MiB', assoc=16, tag_latency=a.tag_latency,
    data_latency=a.data_latency, sequential_access=a.sequential_access,
    response_latency=2, mshrs=16, tgts_per_mshr=20, pdip_metadata_assoc=16)
if a.metadata_line_trace:
    s.l2.pdip_metadata_trace = str(Path(m5.options.outdir) / 'metadata-lines.csv')
pdip = PriorityDirectedPrefetcher(cpu=s.cpu, source_virtualization=True,
    local_entries=8, local_assoc=8, backing_size='0B',
    source_relative_target_encoding=True, shared_base_target_encoding=True,
    target_encoding_confidence_bits=0, buffered_trigger_training=True,
    event_trigger_training=False, buffered_trigger_entries=6,
    pdip_key_mode='unified-trigger', overflow_extra_entries=0,
    training_probability=100, cache_snoop=True, e2dv_enabled=True,
    e2dv_sets=64,e2dv_ways=a.ways,e2dv_mapping='bit-reverse',
    e2dv_shared_tail=True,e2dv_lazy_claim=a.lazy)

fdip = FetchDirectedPrefetcher(cpu=s.cpu, cache_snoop=True)
s.cpu.icache.prefetcher = MultiPrefetcher(prefetchers=[fdip, pdip])
for pf in (fdip, pdip):
    pf.registerCache(s.cpu.icache)
    pf.registerMMU(s.cpu.mmu)
pdip.registerFECCache(s.l2)
s.cpu.icache.cpu_side = s.cpu.icache_port
s.cpu.dcache.cpu_side = s.cpu.dcache_port
s.l2bus = L2XBar()
s.membus = SystemXBar()
s.cpu.icache.mem_side = s.l2bus.cpu_side_ports
s.cpu.dcache.mem_side = s.l2bus.cpu_side_ports
s.l2bus.mem_side_ports = s.l2.cpu_side
s.l2.mem_side = s.membus.cpu_side_ports
# PTW cache disabled; walkers connect directly to L2.
s.cpu.mmu.connectWalkerPorts(s.l2bus.cpu_side_ports, s.l2bus.cpu_side_ports)
s.cpu.createInterruptController()
s.cpu.interrupts[0].pio = s.membus.mem_side_ports
s.cpu.interrupts[0].int_requestor = s.membus.cpu_side_ports
s.cpu.interrupts[0].int_responder = s.membus.mem_side_ports
s.system_port = s.membus.cpu_side_ports
s.memory = SimpleMemory(range=s.mem_ranges[0], latency='80ns')
s.memory.port = s.membus.mem_side_ports
s.control = PdipMetadataControl(pdip=pdip, pio_addr=0xF0000000)
s.control.pio = s.membus.mem_side_ports
pdip.registerMetadataControl(s.control)
root = Root(full_system=False, system=s)
m5.instantiate()
# The synthetic workload may validate MMIO via this uncacheable mapping.
s.cpu.workload[0].map(0x70000000, 0xF0000000, 4096, False)
s.cpu.workload[0].map(0x60000000, 0x02000000, 2 * 1024 * 1024, True)

from pathlib import Path

def phase():
    event=m5.simulate(2_000_000_000)
    if event.getCode() or event.getCause() not in ('m5_exit instruction encountered', 'exiting with last active thread context'):
        raise RuntimeError(f'Unexpected phase exit: {event.getCause()} / {event.getCode()}')
    return event.getCause()

obj=pdip.getCCObject()
assert phase()=='m5_exit instruction encountered' # dirty ordinary data filled
m5.stats.dump()

def geometry(sets):
    obj.metadataControlWrite(56,sets)
    obj.metadataControlWrite(64,a.ways)
    obj.metadataControlWrite(8,capacity(sets))
    obj.metadataControlWrite(0,3)

def capacity(sets):
    return 64*(sets*(a.ways//6)+(sets*(a.ways%6)+5)//6)

geometry(64)
assert phase()=='m5_exit instruction encountered' # old ordinary reads
assert obj.metadataControlRead(16)==capacity(64)
m5.stats.dump()
geometry(128)
assert phase()=='m5_exit instruction encountered' # newly partitioned old reads
assert obj.metadataControlRead(16)==capacity(128)
m5.stats.dump()
assert phase()=='m5_exit instruction encountered' # training and first claims
m5.stats.dump()
geometry(64)
assert phase()=='exiting with last active thread context' # shrink and validate data
assert obj.metadataControlRead(16)==capacity(64)
# Finish the bounded metadata response tail after the CPU has exited.
m5.simulate(1_000_000)
m5.stats.dump()
print('LAZY_CLAIM_SMOKE_COMPLETE')
