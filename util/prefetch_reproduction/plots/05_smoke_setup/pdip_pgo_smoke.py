"""Bounded synthetic SE validation of the max-table counter PGO path."""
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
p.add_argument('--samples', type=int, choices=(32, 64), default=64)
p.add_argument('--reset-tick', type=int, default=20_000_000)
p.add_argument('--disable-pgo', action='store_true')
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
s.l2 = Cache(size='1MiB', assoc=16, tag_latency=8, data_latency=8,
    response_latency=2, mshrs=16, tgts_per_mshr=20, pdip_metadata_assoc=16)
pdip = PriorityDirectedPrefetcher(cpu=s.cpu, source_virtualization=True,
    local_entries=0, local_assoc=8, backing_size='320KiB',
    source_relative_target_encoding=True, shared_base_target_encoding=True,
    target_encoding_confidence_bits=0, buffered_trigger_training=True,
    event_trigger_training=False, buffered_trigger_entries=6,
    pdip_key_mode='unified-trigger', overflow_extra_entries=0,
    training_probability=25, cache_snoop=True, pgo_enabled=not a.disable_pgo,
    pgo_sample_sets=a.samples)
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


def bank():
    obj = pdip.getCCObject()
    obj.metadataControlWrite(48, 1)
    count = 16 + 21 * 5 + a.samples * 33 + 8
    values = []
    for index in range(count):
        obj.metadataControlWrite(32, index)
        values.append(obj.metadataControlRead(40))
    return values


if a.reset_tick:
    event = m5.simulate(a.reset_tick)
    if event.getCause() != 'simulate() limit reached':
        raise RuntimeError('Workload ended before explicit reset')
    if not a.disable_pgo:
        before = bank()
        (Path(m5.options.outdir)/'bank-warmup.json').write_text(json.dumps(before))
        pdip.getCCObject().metadataControlWrite(48, 0)
    m5.stats.dump()
    m5.stats.reset()
event = m5.simulate(2_000_000_000)
if event.getCode() or event.getCause() != 'exiting with last active thread context':
    raise RuntimeError(f'PGO smoke failed: {event.getCause()}, {event.getCode()}')
if not a.disable_pgo:
    values = bank()
    (Path(m5.options.outdir)/'bank.json').write_text(json.dumps(values))
    # Freeze is a stable snapshot even if simulation advances.
    assert pdip.getCCObject().metadataControlRead(48) == 1
    m5.simulate(100_000)
    assert bank() == values
print('PGO smoke completed; workload exit and frozen counter bank passed')
