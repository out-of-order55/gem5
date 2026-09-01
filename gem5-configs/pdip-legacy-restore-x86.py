"""Restore the PDIP paper's legacy x86 checkpoints with this gem5 tree.

The supplied checkpoints serialize the legacy ``system.*`` topology and an
8 GiB x86 memory map.  This runner deliberately uses gem5's legacy FS
builders for compatibility while retaining the current checkout's CPU,
cache, memory, and prefetcher implementations.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import m5
from m5.defines import buildEnv
from m5.objects import (
    BranchPredictor,
    DistantJoltPrefetcher,
    EmissaryLRURP,
    EntanglingPrefetcher,
    FetchDirectedPrefetcher,
    IQUnit,
    MultiPrefetcher,
    PriorityDirectedPrefetcher,
    Root,
    SimpleBTB,
    SrcClockDomain,
    TAGE_SC_L_64KB,
    UtilityDirectedFetchTargetQueuePrefetcher,
    VoltageDomain,
)
from m5.util import addToPath, fatal

addToPath(str(Path(__file__).resolve().parents[1] / "configs"))

from common import CacheConfig, MemConfig, ObjectList, Options
from common.Benchmarks import SysConfig
from common.Caches import IOCache
from common.FSConfig import makeLinuxX86System
from common.SysPaths import binary



PAPER_WARMUP_INSTS = 10_000_000
PAPER_MEASUREMENT_INSTS = 100_000_000
PREFETCH_QUEUE_SIZE = 40
EIP_PREFETCH_QUEUE_SIZE = 32


class X86BPU(BranchPredictor):
    """The paper's TAGE-SC predictor and 8-way BTB."""

    btb = SimpleBTB(numEntries=16 * 1024, associativity=8)
    conditionalBranchPred = TAGE_SC_L_64KB()
    requiresBTBHit = True
    takenOnlyHistory = True


def add_paper_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--paper-prefetcher",
        choices=("fdip", "pdip", "eip", "udp-uftq", "d-jolt"),
        required=True,
        help="Instruction-prefetch design selected by the paper figure.",
    )
    parser.add_argument("--measurement-insts", type=int, default=0)
    parser.add_argument("--test-insts", type=int, default=0)
    parser.add_argument("--pdip-table-sets", type=int, default=512)
    parser.add_argument("--pdip-table-assoc", type=int, default=8)
    parser.add_argument("--btb-entries", type=int, default=16 * 1024)
    parser.add_argument("--l2-rp", choices=("lru", "emissary"), default="lru")
    parser.add_argument("--fec-monitor", action="store_true")


def configure_paper_core(cpu, btb_entries: int) -> None:
    cpu.branchPred = X86BPU()
    cpu.branchPred.btb.numEntries = btb_entries
    for width_name in (
        "fetchWidth", "decodeWidth", "renameWidth", "dispatchWidth",
        "issueWidth", "wbWidth", "commitWidth",
    ):
        setattr(cpu, width_name, 12)
    cpu.squashWidth = 100
    cpu.numROBEntries = 512
    cpu.instQueues = IQUnit(numEntries=194)
    cpu.LQEntries = 144
    cpu.SQEntries = 112
    cpu.numPhysIntRegs = 448
    cpu.numPhysFloatRegs = 400
    cpu.numPhysVecRegs = 256
    cpu.numPhysVecPredRegs = 32
    cpu.numPhysCCRegs = 2240
    cpu.fetchBufferSize = 64
    cpu.fetchQueueSize = 128
    cpu.fetchTargetWidth = 64
    cpu.backComSize = 20
    cpu.forwardComSize = 20
    cpu.fetchToDecodeDelay = 4
    cpu.decodeToRenameDelay = 3
    cpu.renameToIEWDelay = 1
    cpu.issueToExecuteDelay = 1
    cpu.iewToCommitDelay = 1
    cpu.numFTQEntries = 24
    cpu.decoupledFrontEnd = True
    cpu.minInstSize = 1


def configure_prefetchers(args, cpu) -> None:
    cache = cpu.icache
    prefetchers = []

    if args.paper_prefetcher in ("fdip", "pdip", "eip", "d-jolt"):
        fdp = FetchDirectedPrefetcher(
            use_virtual_addresses=True, cpu=cpu, pfq_size=PREFETCH_QUEUE_SIZE
        )
        fdp.registerCache(cache)
        prefetchers.append(fdp)
    if args.paper_prefetcher == "pdip":
        pdip = PriorityDirectedPrefetcher(
            use_virtual_addresses=False,
            cpu=cpu,
            table_sets=args.pdip_table_sets,
            table_assoc=args.pdip_table_assoc,
            pfq_size=PREFETCH_QUEUE_SIZE,
        )
        pdip.registerCache(cache)
        prefetchers.append(pdip)
    elif args.paper_prefetcher == "eip":
        table_entries = 8192
        merge_distance = 5
        prefetchers.append(EntanglingPrefetcher(
            cpu=cpu,
            table_entries=table_entries,
            merge_distance=merge_distance,
            prefetch_queue_size=EIP_PREFETCH_QUEUE_SIZE,
        ))
    elif args.paper_prefetcher == "udp-uftq":
        udp_uftq = UtilityDirectedFetchTargetQueuePrefetcher(
            use_virtual_addresses=True, cpu=cpu, pfq_size=PREFETCH_QUEUE_SIZE
        )
        udp_uftq.registerCache(cache)
        prefetchers.append(udp_uftq)
    elif args.paper_prefetcher == "d-jolt":
        prefetchers.append(DistantJoltPrefetcher(
            cpu=cpu, prefetch_queue_size=PREFETCH_QUEUE_SIZE
        ))
    if args.fec_monitor:
        monitor = PriorityDirectedPrefetcher(
            use_virtual_addresses=False, cpu=cpu, monitor_only=True
        )
        monitor.registerCache(cache)
        prefetchers.append(monitor)

    cache.prefetcher = MultiPrefetcher(prefetchers=prefetchers)
    # FDP and PDIP translate virtual FTQ targets.  The legacy cache builder
    # has no knowledge of these prefetchers, so it cannot do this wiring.
    for prefetcher in prefetchers:
        prefetcher.registerMMU(cpu.mmu)


def checkpoint_dir(args) -> Path:
    root = Path(args.checkpoint_dir)
    candidates = sorted(path for path in root.glob("cpt.[0-9]*") if path.is_dir())
    if args.checkpoint_restore != 1 or len(candidates) != 1:
        fatal("expected one numeric checkpoint under %s and -r 1", root)
    return candidates[0]


def main() -> None:
    if not buildEnv["USE_X86_ISA"]:
        fatal("pdip-legacy-restore-x86.py requires an X86 gem5 build")

    parser = argparse.ArgumentParser(description=__doc__)
    Options.addCommonOptions(parser)
    Options.addFSOptions(parser)
    add_paper_options(parser)
    args = parser.parse_args()

    if args.num_cpus != 1:
        fatal("the supplied PDIP checkpoints require -n 1")
    if args.cpu_type != "DerivO3CPU" or args.restore_with_cpu != "DerivO3CPU":
        fatal("use --cpu-type DerivO3CPU --restore-with-cpu DerivO3CPU")
    if not args.checkpoint_dir or not args.checkpoint_restore:
        fatal("--checkpoint-dir and -r 1 are required")
    if args.test_insts and args.measurement_insts:
        fatal("--test-insts and --measurement-insts are mutually exclusive")
    if not args.caches or not args.l2cache:
        fatal("--caches and --l2cache are required")

    memory_mode = "timing"
    benchmark = SysConfig(
        disks=args.disk_image,
        rootdev=args.root_device,
        mem=args.mem_size,
        os_type=args.os_type,
    )
    system = makeLinuxX86System(memory_mode, 1, benchmark, args.ruby)
    system.cache_line_size = args.cacheline_size
    system.voltage_domain = VoltageDomain(voltage=args.sys_voltage)
    system.clk_domain = SrcClockDomain(
        clock=args.sys_clock, voltage_domain=system.voltage_domain
    )
    system.cpu_voltage_domain = VoltageDomain()
    system.cpu_clk_domain = SrcClockDomain(
        clock=args.cpu_clock, voltage_domain=system.cpu_voltage_domain
    )
    system.workload.object_file = binary(args.kernel)
    system.init_param = args.init_param

    cpu_class = ObjectList.cpu_list.get("DerivO3CPU")
    system.cpu = [cpu_class(clk_domain=system.cpu_clk_domain, cpu_id=0)]
    configure_paper_core(system.cpu[0], args.btb_entries)
    system.cpu[0].createThreads()

    system.iocache = IOCache(addr_ranges=system.mem_ranges)
    system.iocache.cpu_side = system.iobus.mem_side_ports
    system.iocache.mem_side = system.membus.cpu_side_ports
    CacheConfig.config_cache(args, system)
    if args.l2_rp == "emissary":
        system.l2.replacement_policy = EmissaryLRURP()
    MemConfig.config_mem(args, system)
    configure_prefetchers(args, system.cpu[0])

    root = Root(full_system=True, system=system)
    root.apply_config(args.param)
    restore_dir = checkpoint_dir(args)
    if args.test_insts:
        system.cpu[0].max_insts_any_thread = args.test_insts
    else:
        system.cpu[0].max_insts_any_thread = args.warmup_insts or PAPER_WARMUP_INSTS
    print(f"Restoring PDIP paper checkpoint: {restore_dir}")
    m5.instantiate(str(restore_dir))

    if args.test_insts:
        print(f"Starting short restore test: {args.test_insts} instructions")
        event = m5.simulate()
        print(f"Exiting @ tick {m5.curTick()} because {event.getCause()}")
        m5.stats.dump()
        print("end of short instruction test")
        return

    warmup = args.warmup_insts or PAPER_WARMUP_INSTS
    measurement = args.measurement_insts or PAPER_MEASUREMENT_INSTS
    print(f"Starting paper warmup: {warmup} instructions")
    warmup_event = m5.simulate()
    print(f"Warmup ended @ tick {m5.curTick()} because {warmup_event.getCause()}")
    m5.stats.reset()
    system.cpu[0].max_insts_any_thread = measurement
    print(f"Starting paper measurement: {measurement} instructions")
    measurement_event = m5.simulate()
    print(
        f"Measurement ended @ tick {m5.curTick()} because "
        f"{measurement_event.getCause()}"
    )
    m5.stats.dump()
    print("end of SimPoint interval")


main()
