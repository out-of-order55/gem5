"""Run an X86 server SimPoint checkpoint with an O3 measurement core."""

from pathlib import Path

import m5
from gem5.components.boards.x86_board import X86Board
from gem5.components.memory.single_channel import SingleChannelDDR3_1600
from gem5.components.processors.cpu_types import CPUTypes
from gem5.components.processors.simple_processor import SimpleProcessor
from gem5.isas import ISA
from gem5.resources.resource import (
    DiskImageResource,
    KernelResource,
    SimpointDirectoryResource,
)
from gem5.simulate.exit_event import ExitEvent
from gem5.simulate.simulator import Simulator
from gem5.utils.requires import requires
from m5.objects import BranchPredictor, IQUnit, SimpleBTB, TAGE_SC_L_64KB, X86Decoder

from util.arguments import args
from util.cache_configs import GNRCacheHierarchy
from util.workloads import svr_workloads as workloads


SIMPOINT_INTERVAL = 200_000_000
WARMUP_INTERVAL = 100_000_000
MEASUREMENT_CORE = 1

requires(isa_required=ISA.X86)

if args.phr_stability_db:
    if not (args.pdip or args.pdip_monitor_only or args.fec_monitor):
        raise ValueError("--phr-stability-db requires a PDIP or FEC monitor instance")
    if args.fec_monitor and (args.pdip or args.pdip_monitor_only):
        raise ValueError("PHR collection requires one observer per core; do not combine PDIP and --fec-monitor")
    if not (1 <= args.phr_call_history_length <= 64 and
            1 <= args.phr_cond_history_length <= 256):
        raise ValueError("PHR history bounds: calls 1..64, conditional path 1..256")

if args.workload not in workloads:
    raise ValueError(f"Unknown server workload: {args.workload}")
if args.sid is None:
    raise ValueError("--sid is required")
if args.crft_physical_requests and not args.crft:
    raise ValueError("--crft-physical-requests requires --crft")
if args.pdip_debug_mode == "branch-events" and (
        not args.pdip or not args.pdip_debug_db or args.fec_monitor):
    raise ValueError(
        "--pdip-debug-mode branch-events requires --pdip and --pdip-debug-db "
        "and excludes --fec-monitor"
    )
if args.test_insts and (args.warmup_insts or args.measurement_insts):
    raise ValueError(
        "--test-insts cannot be combined with --warmup-insts or "
        "--measurement-insts"
    )
alternatives = sum((args.pdip, args.pdip_monitor_only,
                    args.crft,
                    args.udp and not args.uftq,
                    args.uftq and not args.udp, args.d_jolt,
                    args.pure_d_jolt,
                    args.eip != "off"))
if alternatives > 1:
    raise ValueError(
        "--pdip, --crft, --udp/--uftq, --d-jolt, --pure-d-jolt, and --eip "
        "select alternatives; "
        "--udp and --uftq are one combined configuration"
    )
if args.fec_btb_entries < 4 or args.fec_btb_entries % 4 or (
        (args.fec_btb_entries // 4) & (args.fec_btb_entries // 4 - 1)):
    raise ValueError("--fec-btb-entries must be four times a power of two")

eip_entries = {"off": 0, "2k": 2048, "4k": 4096, "8k": 8192}
eip_merge_distance = {"off": 6, "2k": 15, "4k": 6, "8k": 5}
fdp_enabled = (
    args.fdp
    or args.crft
    or args.pdip
    or args.pdip_monitor_only
    or args.udp
    or args.uftq
    or args.d_jolt
    or args.pure_d_jolt
    or args.eip != "off"
)
# D-JOLT needs the decoupled frontend's Fetch probe, but pure D-JOLT must
# not create an FDIP request stream in the cache hierarchy.
fdp_prefetcher_enabled = (
    fdp_enabled and not args.pure_d_jolt and (not args.crft or args.fdp)
)

measurement_interval = args.measurement_insts or SIMPOINT_INTERVAL

processor = SimpleProcessor(
    cpu_type=CPUTypes.O3,
    isa=ISA.X86,
    num_cores=3,
)
measurement_core = processor.get_cores()[MEASUREMENT_CORE]
cpu = measurement_core.core
if args.l2_tlb_entries < 0 or args.l2_tlb_latency < 0:
    raise ValueError("L2 TLB entries and latency must be nonnegative")
if args.l2_tlb_entries:
    for processor_core in processor.get_cores():
        processor_core.core.mmu.addL2TLB(
            size=args.l2_tlb_entries, lookup_latency=args.l2_tlb_latency,
        )
if args.ideal_fec_btb and (not args.pdip or args.fec_btb):
    raise ValueError("--ideal-fec-btb requires --pdip and excludes --fec-btb")


class X86BPU(BranchPredictor):
    btb = SimpleBTB(numEntries=args.btb_entries, associativity=8)
    enableFecBtb = args.fec_btb
    fecBtbBranchPolicy = args.fec_btb_branch_policy
    fecBtb = SimpleBTB(numEntries=args.fec_btb_entries, associativity=4)
    conditionalBranchPred = TAGE_SC_L_64KB()
    requiresBTBHit = True
    takenOnlyHistory = True


def configure_paper_core(core, branch_pred=True, num_ftq_entries=24):
    """Apply the Golden-Cove-like core from PDIP Table 1.

    The FS checkpoint still needs three CPUs for service/client workflows,
    so every O3 instance gets the same resource sizes.  Only the selected
    measurement core enables the decoupled front end and its FTQ.
    """
    if branch_pred:
        core.branchPred = X86BPU()

    # 12-wide front end, rename/dispatch/issue/writeback/retire.
    for width_name in (
        "fetchWidth", "decodeWidth", "renameWidth", "dispatchWidth",
        "issueWidth", "wbWidth", "commitWidth",
    ):
        setattr(core, width_name, 12)
    core.squashWidth = 100

    # Golden Cove-like out-of-order window and register files.
    core.numROBEntries = 512
    # This gem5 branch models the issue queue as a vector of IQUnit objects;
    # `numIQEntries` is the name used by the older PDIP artifact.
    core.instQueues = IQUnit(numEntries=194)
    core.LQEntries = 144
    core.SQEntries = 112
    core.numPhysIntRegs = 448
    core.numPhysFloatRegs = 400
    core.numPhysVecRegs = 256
    core.numPhysVecPredRegs = 32
    core.numPhysCCRegs = 2240

    # Match the pipeline timing and queue capacities in the artifact.
    core.fetchBufferSize = 64
    core.fetchQueueSize = 128
    core.fetchTargetWidth = 64
    core.backComSize = 20
    core.forwardComSize = 20
    core.fetchToDecodeDelay = 4
    core.decodeToRenameDelay = 3
    core.renameToIEWDelay = 1
    core.issueToExecuteDelay = 1
    core.iewToCommitDelay = 1

    # UFTQ's default max_depth is 64; its physical FTQ must be at least that
    # large when UDP+UFTQ is selected.
    core.numFTQEntries = num_ftq_entries


for processor_core in processor.get_cores():
    configure_paper_core(
        processor_core.core,
        num_ftq_entries=64 if args.uftq else 24,
    )

cpu.decoupledFrontEnd = fdp_enabled
cpu.minInstSize = 1
if args.ideal_fec_btb:
    cpu.branchPred.enableIdealFecBtb = True
    cpu.branchPred.idealFecBtbSql = not args.ideal_fec_btb_no_sql
    cpu.branchPred.idealFecBtbDecoder = X86Decoder(isa=cpu.isa[0])
if args.ideal_fec_bim:
    if not args.ideal_fec_btb:
        raise ValueError("--ideal-fec-bim requires --ideal-fec-btb")
    cpu.branchPred.enableIdealFecBim = True

simpoint_info = SimpointDirectoryResource(
    local_path=Path(args.simpoint_dir) / args.workload,
    simpoint_file="results.simpts",
    weight_file="results.weights",
    simpoint_interval=SIMPOINT_INTERVAL,
    warmup_interval=WARMUP_INTERVAL,
)
measurement_core._set_simpoint(
    inst_starts=simpoint_info.get_simpoint_start_insts(),
    board_initialized=False,
)

board = X86Board(
    # The original PDIP artifact models the Golden Cove-like core at 2 GHz.
    clk_freq="2GHz",
    processor=processor,
    memory=SingleChannelDDR3_1600(size="3GiB"),
    cache_hierarchy=GNRCacheHierarchy(
        enable_ptw_cache=not args.disable_ptw_cache,
        ptw_cache_size=args.ptw_cache_size,
        # PDIP is defined as an FDIP companion.  Keep FDP enabled whenever
        # PDIP is selected so --pdip evaluates the paper's FDIP+PDIP design.
        # EIP is defined as an extension of FDIP, so always keep the
        # fetch-directed prefetcher in the EIP configuration.
        fdp=fdp_prefetcher_enabled,
        fdip_repeat_trigger_filter=args.fdip_repeat_trigger_filter,
        pdip_repeat_trigger_filter=args.pdip_repeat_trigger_filter,
        crft=args.crft,
        crft_core=MEASUREMENT_CORE,
        crft_physical_requests=args.crft_physical_requests,
        pdip=args.pdip,
        pdip_monitor_only=args.pdip_monitor_only,
        pdip_table_sets=args.pdip_table_sets,
        pdip_table_assoc=args.pdip_table_assoc,
        pdip_trigger_position=args.pdip_trigger_position,
        pdip_key_mode=args.pdip_key_mode,
        pdip_event_trigger_training=args.pdip_event_trigger_training,
        pdip_include_returns=args.pdip_include_returns,
        pdip_targets_per_entry=args.pdip_targets_per_entry,
        pdip_timely_trigger=args.pdip_timely_trigger,
        pdip_timely_trigger_history_entries=(
            args.pdip_timely_trigger_history_entries
        ),
        pdip_buffered_trigger_training=args.pdip_buffered_trigger_training,
        pdip_buffered_trigger_entries=args.pdip_buffered_trigger_entries,
        pdip_buffered_trigger_queue_margin=args.pdip_buffered_trigger_queue_margin,
        pdip_buffered_trigger_service_latency=(
            args.pdip_buffered_trigger_service_latency
        ),
        pdip_v1=args.pdip_v1,
        pdip_target_dictionary_entries=args.pdip_target_dictionary_entries,
        pdip_target_dictionary_assoc=args.pdip_target_dictionary_assoc,
        pdip_target_dictionary_xor_index=args.pdip_target_dictionary_xor_index,
        pdip_virtual_targets=args.pdip_virtual_targets,
        pdip_source_relative_target_encoding=(
            args.pdip_source_relative_target_encoding
        ),
        pdip_target_encoding_payload_bits=(
            args.pdip_target_encoding_payload_bits
        ),
        pdip_target_encoding_confidence_bits=(
            args.pdip_target_encoding_confidence_bits
        ),
        pdip_target_encoding_usefulness_feedback=(
            args.pdip_target_encoding_usefulness_feedback
        ),
        pdip_target_encoding_issue_all=args.pdip_target_encoding_issue_all,
        pdip_row_replacement=args.pdip_row_replacement,
        pdip_debug_db=args.pdip_debug_db,
        pdip_debug_mode=args.pdip_debug_mode,
        pdip_training_probability=args.pdip_training_probability,
        pdip_fec_filter_confirmation=args.pdip_fec_filter_confirmation,
        pdip_fec_filter_entries=args.pdip_fec_filter_entries,
        pdip_fec_bloom_filter=args.pdip_fec_bloom_filter,
        fec_btb=args.fec_btb,
        fec_btb_entries=args.fec_btb_entries,
        fec_btb_branch_policy=args.fec_btb_branch_policy,
        udp=args.udp,
        uftq=args.uftq,
        d_jolt=args.d_jolt or args.pure_d_jolt,
        pure_d_jolt=args.pure_d_jolt,
        eip_entries=eip_entries[args.eip],
        eip_merge_distance=eip_merge_distance[args.eip],
        # Compare FDIP, FDIP+PDIP, and FDIP+EIP without an unrelated
        # tagged-stream prefetcher sharing the L1I request queue.
        use_tagged_prefetcher=False,
    ),
)
board.set_kernel_disk_workload(
    kernel=KernelResource(args.kernel),
    disk_image=DiskImageResource(args.disk),
    readfile_contents=workloads[args.workload]["runscript"](
        workloads[args.workload], 1
    ),
    kernel_args=[
        "isolcpus=1,2",
        "cloud-init=disabled",
        "mitigations=off",
        "console=ttyS0",
        "lpj=7999923",
        "nomce",
        "root=/dev/sda1",
    ],
    checkpoint=Path(args.checkpoint_dir) / args.workload / f"cpt.SimPoint{args.sid}",
)


def max_insts():
    if args.test_insts:
        print("end of short instruction test")
        yield True
        return

    warmed_up = False
    while True:
        if warmed_up:
            print("end of SimPoint interval")
            yield True

        print("end of warmup, starting to simulate SimPoint")
        warmed_up = True
        measurement_core._set_inst_stop_any_thread(measurement_interval, True)
        m5.stats.dump()
        m5.stats.reset()
        yield False


simulator = Simulator(
    board=board,
    on_exit_event={ExitEvent.MAX_INSTS: max_insts()},
)

if args.test_insts:
    print(
        f"Starting SimPoint {args.sid} short test: instructions={args.test_insts}, "
        f"PDIP {'enabled' if args.pdip else 'disabled'}"
    )
    measurement_core._set_inst_stop_any_thread(args.test_insts, False)
else:
    warmup_interval = args.warmup_insts or simpoint_info.get_warmup_list()[args.sid]
    if warmup_interval == 0:
        warmup_interval = 1

    print(
        f"Starting SimPoint {args.sid}: warmup={warmup_interval}, "
        f"measurement={measurement_interval}, FDP "
        f"{'enabled' if fdp_enabled else 'disabled'}, PDIP "
        f"{'enabled' if args.pdip else 'disabled'}, UDP "
        f"{'enabled' if args.udp else 'disabled'}, D-JOLT "
        f"{'enabled' if args.d_jolt else 'disabled'}, UFTQ "
        f"{'enabled' if args.uftq else 'disabled'}, EIP {args.eip}"
    )
    measurement_core._set_inst_stop_any_thread(warmup_interval, False)
simulator.run()
print(f"Ran SimPoint {args.sid} with weight {simpoint_info.get_weight_list()[args.sid]}")
