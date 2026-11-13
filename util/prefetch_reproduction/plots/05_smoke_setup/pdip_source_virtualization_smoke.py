"""Short SE smoke for PDIP source-resident metadata backed by a real L2."""
import argparse
import m5
from m5.objects import (AddrRange, Cache, L2XBar, MultiPrefetcher,
    FetchDirectedPrefetcher, PriorityDirectedPrefetcher, Process, Root,
    SEWorkload, SimpleBTB, SimpleMemory, SrcClockDomain, System,
    SystemXBar, TAGE_SC_L_64KB, VoltageDomain, X86O3CPU, BranchPredictor)

p = argparse.ArgumentParser()
p.add_argument('--binary', required=True)
p.add_argument('--pdip-mode', default='virtualized',
               choices=['buffered', 'event', 'encoded', 'virtualized'])
p.add_argument('--table-sets', type=int, default=512)
p.add_argument('--pdip-debug-db', default='')
p.add_argument('--sampled-pairs', action='store_true',
               help='Only sample buffered VA pairs; no table updates or PDIP requests')
p.add_argument('--training-probability', type=int, default=100)
p.add_argument('--max-ticks', type=int, default=2_000_000_000)
p.add_argument('--local-entries', type=int, default=64)
p.add_argument('--local-assoc', type=int, default=8)
p.add_argument('--backing-size', default='40KiB')
p.add_argument('--backing-assoc', type=int, default=16)
p.add_argument('--backing-trace', default='')
p.add_argument('--shared-base', action='store_true')
p.add_argument('--e2dv-sets', type=int, default=0)
p.add_argument('--e2dv-ways', type=int, default=16)
p.add_argument('--e2dv-shared-tail', action='store_true')
p.add_argument('--e2dv-mapping', choices=['stride', 'bit-reverse'], default='stride')
p.add_argument('--e2dv-switch', action='append', default=[], metavar='TICK:SETS:WAYS',
               help='Apply runtime geometry at an absolute tick; bit-reverse only')
p.add_argument('--l2-size', default='128KiB')
p.add_argument('--fixed-delta34', action='store_true',
               help='Fixed 11B delta34 backing, event training, no HBE')
p.add_argument('--reset-tick', type=int, default=0)
p.add_argument('--overflow-extra-entries', type=int, default=0)
p.add_argument('--overflow-extra-policy', choices=['original', 'useful2'], default='original')
p.add_argument('--payload-bits', type=int, default=60)
p.add_argument('--with-fdip', action='store_true',
               help='Exercise shared-cache ownership with FDIP plus PDIP')
p.add_argument('--drain-ticks', type=int, default=0,
               help='Optional post-exit interval for metadata callbacks to settle')
a = p.parse_args()
if a.sampled_pairs and (a.pdip_mode != 'buffered' or not a.pdip_debug_db):
    p.error('--sampled-pairs requires --pdip-mode buffered and --pdip-debug-db')
if a.e2dv_shared_tail and not a.e2dv_sets:
    p.error('--e2dv-shared-tail requires --e2dv-sets')
if (a.e2dv_mapping != 'stride' and not a.e2dv_sets) or (
        a.e2dv_switch and a.e2dv_mapping != 'bit-reverse'):
    p.error('bit-reverse and runtime switches require E2DV bit-reverse mapping')

s = System(mem_mode='timing', mem_ranges=[AddrRange('256MiB')], cache_line_size=64)
s.clk_domain = SrcClockDomain(clock='1GHz', voltage_domain=VoltageDomain())
s.cpu = X86O3CPU(decoupledFrontEnd=True, fetchTargetWidth=64,
                  fetchBufferSize=32, max_insts_any_thread=1_000_000)
s.workload = SEWorkload.init_compatible(a.binary)
s.cpu.workload = Process(cmd=[a.binary]); s.cpu.createThreads()
s.cpu.branchPred = BranchPredictor(instShiftAmt=0, requiresBTBHit=True,
    takenOnlyHistory=True, btb=SimpleBTB(numEntries=8192, associativity=8),
    conditionalBranchPred=TAGE_SC_L_64KB(), enableFecBtb=False)
s.cpu.icache = Cache(size='4KiB', assoc=2, tag_latency=2, data_latency=2,
    response_latency=1, mshrs=8, tgts_per_mshr=16, is_read_only=True)
s.cpu.dcache = Cache(size='16KiB', assoc=2, tag_latency=2, data_latency=2,
    response_latency=1, mshrs=8, tgts_per_mshr=16)
l2 = Cache(size=a.l2_size, assoc=16, tag_latency=8, data_latency=8,
    response_latency=2, mshrs=16, tgts_per_mshr=20,
    pdip_metadata_assoc=a.backing_assoc, pdip_metadata_trace=a.backing_trace)
s.l2 = l2
pdip = PriorityDirectedPrefetcher(cpu=s.cpu, source_virtualization=a.pdip_mode == 'virtualized',
    **(dict(e2dv_enabled=True, e2dv_sets=a.e2dv_sets,
            e2dv_ways=a.e2dv_ways, e2dv_shared_tail=a.e2dv_shared_tail,
            e2dv_mapping=a.e2dv_mapping)
       if a.e2dv_sets else {}),
    monitor_only=a.sampled_pairs,
    pdip_debug_mode='sampled-pairs' if a.sampled_pairs else 'full',
    table_sets=a.table_sets, table_assoc=8,
    local_entries=a.local_entries, local_assoc=a.local_assoc, backing_size=a.backing_size,
    source_relative_target_encoding=not a.fixed_delta34 and a.pdip_mode in ('encoded', 'virtualized'),
    event_trigger_training=a.fixed_delta34 or a.pdip_mode == 'event',
    pdip_debug_db=a.pdip_debug_db, target_encoding_payload_bits=a.payload_bits,
    shared_base_target_encoding=a.shared_base,
    target_encoding_confidence_bits=0 if a.shared_base or a.fixed_delta34 else (2 if a.pdip_mode in ('encoded', 'virtualized') else 0), buffered_trigger_training=not a.fixed_delta34 and a.pdip_mode != 'event',
    overflow_extra_entries=a.overflow_extra_entries,
    overflow_extra_policy=a.overflow_extra_policy,
    buffered_trigger_entries=6, pdip_key_mode='unified-trigger',
    training_probability=a.training_probability, cache_snoop=True)
children = [pdip]
if a.with_fdip:
    children.insert(0, FetchDirectedPrefetcher(cpu=s.cpu, cache_snoop=True))
    s.cpu.icache.prefetcher = MultiPrefetcher(prefetchers=children)
else:
    s.cpu.icache.prefetcher = pdip
pdip.registerCache(s.cpu.icache)
pdip.registerMMU(s.cpu.mmu)
pdip.registerFECCache(l2)
for child in children[:-1]:
    child.registerCache(s.cpu.icache)
    child.registerMMU(s.cpu.mmu)
s.cpu.icache.cpu_side = s.cpu.icache_port
s.cpu.dcache.cpu_side = s.cpu.dcache_port
s.xbar = SystemXBar(); s.l2bus = L2XBar()
s.cpu.icache.mem_side = s.l2bus.cpu_side_ports
s.cpu.dcache.mem_side = s.l2bus.cpu_side_ports
s.l2bus.mem_side_ports = l2.cpu_side
l2.mem_side = s.xbar.cpu_side_ports
s.cpu.mmu.connectWalkerPorts(s.l2bus.cpu_side_ports, s.l2bus.cpu_side_ports)
s.cpu.createInterruptController()
s.cpu.interrupts[0].pio = s.xbar.mem_side_ports
s.cpu.interrupts[0].int_requestor = s.xbar.cpu_side_ports
s.cpu.interrupts[0].int_responder = s.xbar.mem_side_ports
s.system_port = s.xbar.cpu_side_ports
s.memory = SimpleMemory(range=s.mem_ranges[0], latency='80ns'); s.memory.port = s.xbar.mem_side_ports
r = Root(full_system=False, system=s); m5.instantiate()
if a.reset_tick:
    first = m5.simulate(a.reset_tick)
    if first.getCause() != 'simulate() limit reached':
        raise RuntimeError('workload exited before reset')
    m5.stats.dump()
    m5.stats.reset()
for spec in a.e2dv_switch:
    tick, sets, ways = map(int, spec.split(':'))
    if tick <= m5.curTick():
        raise ValueError('switch ticks must be increasing and leave time to drain')
    event = m5.simulate(tick - m5.curTick())
    if event.getCause() != 'simulate() limit reached':
        raise RuntimeError('workload exited before switch')
    lines = (sets * (ways // 6) + (sets * (ways % 6) + 5) // 6
             if a.e2dv_shared_tail else sets * ((ways + 5) // 6))
    pdip.metadataControlWrite(56, sets)
    pdip.metadataControlWrite(64, ways)
    pdip.metadataControlWrite(8, lines * 64)
    pdip.metadataControlWrite(0, 3)
    if pdip.metadataControlRead(24) != 1:
        raise RuntimeError('switch was rejected')
    deadline = m5.curTick() + 100_000_000
    while pdip.metadataControlRead(24) & 1:
        event = m5.simulate(100_000)
        if event.getCause() != 'simulate() limit reached' or m5.curTick() > deadline:
            raise RuntimeError('switch did not drain before deadline/workload exit')
    if (pdip.metadataControlRead(24) != 0 or
            pdip.metadataControlRead(72) != sets or
            pdip.metadataControlRead(80) != ways or
            pdip.metadataControlRead(16) != lines * 64):
        raise RuntimeError('active configuration did not commit atomically')
    print(f'E2DV switch committed: tick={m5.curTick()} S={sets} W={ways} '
          f'bytes={lines * 64}')
e = m5.simulate(a.max_ticks)
print(f'PDIP virtualization smoke exit: {e.getCause()} (code {e.getCode()})')
if e.getCode(): raise RuntimeError('smoke exited with nonzero code')
if a.drain_ticks:
    if e.getCause() != 'exiting with last active thread context':
        raise RuntimeError('post-exit settling requires normal workload exit')
    settled = m5.simulate(a.drain_ticks)
    print(f'PDIP metadata settling exit: {settled.getCause()} '
          f'(code {settled.getCode()})')
    if settled.getCode(): raise RuntimeError('metadata settling failed')
