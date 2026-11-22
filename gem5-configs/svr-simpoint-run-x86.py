"""Run an X86 server SimPoint checkpoint with an O3 measurement core."""

from pathlib import Path
import json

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

hierarchical_h2dv = args.h2dv_ducb_selection_mode == 'hierarchical'
online_h2dv = bool(args.h2dv_ducb_reference) or hierarchical_h2dv or bool(args.h2dv_atd_weight)
if (not 0 <= args.h2dv_atd_switch_margin <= 0xffffffff or
        (args.h2dv_atd_switch_margin and not args.h2dv_atd_weight)):
    raise ValueError('ATD switch margin must be uint32 and requires ATD')
if (not 0 <= args.h2dv_atd_fec_probability <= 100 or
        not 0 <= args.h2dv_atd_fec_cycles <= 65535 or
        not 0 <= args.h2dv_atd_fec_weight <= 255 or
        not 1 <= args.h2dv_atd_feedback_slots <= 256 or
        (args.h2dv_atd_fec_cycles and not args.h2dv_atd_weight)):
    raise ValueError('Invalid deferred ATD settings')
if args.h2dv_atd_arms is not None and (not args.h2dv_atd_weight or
        len(set(args.h2dv_atd_arms)) != len(args.h2dv_atd_arms) or 9 not in args.h2dv_atd_arms):
    raise ValueError('Restricted ATD arms require ATD, unique IDs and S512W6 arm9')
if args.h2dv_atd_weight and (
        args.h2dv_ducb_reference or hierarchical_h2dv or
        args.h2dv_ducb_reward_mode != 'mpki' or
        not args.pdip_measurement_core_only or not args.pdip_e2dv_lazy_claim or
        (args.pdip_e2dv_sets, args.pdip_e2dv_ways) != (512, 6) or
        not 1 <= args.h2dv_atd_seed <= 0xffffffff):
    raise ValueError('ATD requires core1-only lazy S512W6 warmup, no reward reference and a positive uint32 seed')
if args.h2dv_ducb_initial_order != 'ascending' and (
        not online_h2dv or args.h2dv_ducb_selection_mode != 'legacy' or
        args.h2dv_ducb_include_l1_only):
    raise ValueError('Restricted initialization requires online legacy DUCB without L1-only')
if args.h2dv_ducb_hierarchical_continuous and not hierarchical_h2dv:
    raise ValueError('Continuous search requires hierarchical H2DV')
if (args.h2dv_ducb_soft_reset_epochs < 0 or args.h2dv_ducb_soft_reset_epochs > 0xffffffff or
        (args.h2dv_ducb_soft_reset_epochs and
         (not hierarchical_h2dv or args.h2dv_ducb_hierarchical_continuous))):
    raise ValueError('Soft reset requires non-continuous hierarchical H2DV and a positive uint32 epoch interval')
if hierarchical_h2dv:
    if (args.h2dv_ducb_reference or args.h2dv_ducb_include_l1_only or
            args.h2dv_ducb_reward_mode != 'ipc'):
        raise ValueError("Hierarchical H2DV requires IPC reward, no offline reference and no L1-only action")
    if (not args.pdip_measurement_core_only or
            (args.pdip_e2dv_sets, args.pdip_e2dv_ways) != (256, 12)):
        raise ValueError("Hierarchical H2DV requires core1-only PDIP and S256W12 during global warmup")
    if (args.h2dv_ducb_calibration_epochs < 1 or args.h2dv_ducb_sets_epochs < 5 or
            args.h2dv_ducb_ways_epochs < 3):
        raise ValueError("Hierarchical H2DV requires calibration>=1, sets>=5, ways>=3 epochs")

if args.pdip_measurement_core_only and not args.pdip:
    raise ValueError("--pdip-measurement-core-only requires --pdip")
if args.pdip_e2dv_lazy_claim and not (args.pdip and args.pdip_source_virtualization and
        args.pdip_e2dv and args.pdip_e2dv_mapping == 'bit-reverse'):
    raise ValueError("Lazy claim requires virtualized bit-reverse H2DV")

if args.h2dv_ducb_only_db:
    if not online_h2dv:
        raise ValueError("--h2dv-ducb-only-db requires a DUCB reference")
    if (args.pdip_debug_db or args.mshr_trace_db or args.phr_stability_db or
            args.capacity_trace_db or args.call_cond_monitor or
            (args.ideal_fec_btb and not args.ideal_fec_btb_no_sql)):
        raise ValueError("H2DV-only DB mode forbids other event databases/monitors")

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
if args.pdip_debug_mode == "sampled-pairs" and (
        not args.pdip_monitor_only or not args.pdip_debug_db or
        not args.pdip_buffered_trigger_training or args.fec_monitor or
        args.pdip_source_virtualization or args.mshr_trace_db or
        args.phr_stability_db or args.capacity_trace_db or args.call_cond_monitor):
    raise ValueError(
        "sampled-pairs requires buffered --pdip-monitor-only and --pdip-debug-db, "
        "without virtualization or other database monitors"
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
if args.stats_window_insts < 0:
    raise ValueError("--stats-window-insts must be nonnegative")
if args.stats_window_insts and measurement_interval <= 0:
    raise ValueError("windowed stats require a positive measurement interval")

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
if args.ideal_fec_btb or (args.pdip and args.fec_btb):
    raise ValueError("PDIP FEC-BTB and ideal FEC-BTB support have been removed")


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

h2dv_bandit = None


def attach_h2dv_bandit(board):
    global h2dv_bandit
    from m5.objects import H2dvBandit
    # The stdlib creates Root after cache incorporation. Strip the temporary
    # orphan-board prefix; the Simulator attaches this board as Root.board.
    def stats_path(obj):
        return "board" + obj.path()[len(board.path()):]
    if not (args.pdip and args.pdip_e2dv and args.pdip_e2dv_shared_tail and
            args.pdip_e2dv_mapping == "bit-reverse"):
        raise ValueError("H2DV DUCB requires bit-reverse shared-tail E2DV PDIP")
    if args.stats_window_insts:
        raise ValueError("H2DV DUCB uses snapshots; external window resets are unsupported")
    reference = (dict(metrics=[0, 0, 0, 0], mpki_scale=[1, 1], raw=dict(ipc=0))
                 if hierarchical_h2dv or args.h2dv_atd_weight else json.loads(Path(args.h2dv_ducb_reference).read_text()))
    if args.h2dv_ducb_reward_mode == "ipc" and args.h2dv_ducb_no_bandwidth_penalty:
        raise ValueError("IPC mode uses --h2dv-ducb-ipc-bandwidth-penalty 0 to disable deduction")
    policy_options = {}
    if 'selection_mode' in H2dvBandit._params:
        policy_options = dict(selection_mode=args.h2dv_ducb_selection_mode,
                              retest_interval=args.h2dv_ducb_retest_interval)
    elif args.h2dv_ducb_selection_mode != 'legacy':
        raise ValueError("This binary needs rebuilding for H2DV policy modes")
    if 'initial_order' in H2dvBandit._params:
        policy_options['initial_order'] = args.h2dv_ducb_initial_order
    elif args.h2dv_ducb_initial_order != 'ascending':
        raise ValueError("This binary needs rebuilding for restricted H2DV initialization")
    if hierarchical_h2dv:
        if 'hierarchical_continuous' not in H2dvBandit._params:
            raise ValueError("This binary needs rebuilding for hierarchical H2DV")
        policy_options.update(hierarchical_continuous=args.h2dv_ducb_hierarchical_continuous,
            calibration_epochs=args.h2dv_ducb_calibration_epochs,
            sets_epochs=args.h2dv_ducb_sets_epochs, ways_epochs=args.h2dv_ducb_ways_epochs)
        if args.h2dv_ducb_soft_reset_epochs:
            if 'hierarchical_soft_reset_epochs' not in H2dvBandit._params:
                raise ValueError('This binary needs rebuilding for H2DV soft reset')
            policy_options['hierarchical_soft_reset_epochs'] = args.h2dv_ducb_soft_reset_epochs
    if 'atd_weight' in H2dvBandit._params:
        policy_options.update(atd_weight=args.h2dv_atd_weight, atd_seed=args.h2dv_atd_seed)
        if args.h2dv_atd_weight:
            if 'atd_switch_margin' in H2dvBandit._params:
                policy_options['atd_switch_margin'] = args.h2dv_atd_switch_margin
            elif args.h2dv_atd_switch_margin:
                raise ValueError('Rebuild binary for ATD switch margin')
            if args.h2dv_atd_fec_cycles:
                if 'atd_fec_cycles' not in H2dvBandit._params:
                    raise ValueError('Rebuild binary for deferred ATD scoring')
                if 'atd_fec_probability' in H2dvBandit._params:
                    policy_options['atd_fec_probability'] = args.h2dv_atd_fec_probability
                elif args.h2dv_atd_fec_probability != 100:
                    raise ValueError('Rebuild binary for probabilistic ATD FEC scoring')
                policy_options.update(atd_fec_cycles=args.h2dv_atd_fec_cycles,
                    atd_fec_weight=args.h2dv_atd_fec_weight,
                    atd_feedback_slots=args.h2dv_atd_feedback_slots)
            if args.h2dv_atd_arms is not None:
                if 'atd_arms' not in H2dvBandit._params:
                    raise ValueError('Rebuild binary for restricted ATD candidates')
                policy_options['atd_arms'] = args.h2dv_atd_arms
            if 'atd_l1s' not in H2dvBandit._params:
                raise ValueError('Rebuild binary for training/prediction ATD streams')
            policy_options['atd_l1s'] = [board.cache_hierarchy.l1icaches[MEASUREMENT_CORE],
                                        board.cache_hierarchy.l1dcaches[MEASUREMENT_CORE]]
    elif args.h2dv_atd_weight:
        raise ValueError('This binary needs rebuilding for shared H2DV ATD')
    h2dv_bandit = H2dvBandit(
        pdip=board.cache_hierarchy.l1icaches[MEASUREMENT_CORE].prefetcher.prefetchers[1],
        l2=board.cache_hierarchy.l2caches[MEASUREMENT_CORE],
        cpu_path=stats_path(cpu), bus_path=stats_path(board.cache_hierarchy.l3bus),
        l3_path=stats_path(board.cache_hierarchy.l3cache),
        dram_paths=[stats_path(ctrl.dram) for ctrl in board.memory.get_memory_controllers()],
        reference=reference["metrics"], mpki_scale=reference["mpki_scale"],
        gamma=args.h2dv_ducb_gamma, exploration=args.h2dv_ducb_c,
        reward_weights=args.h2dv_ducb_weights,
        step_accesses=args.h2dv_ducb_step,
        switch_warmup_accesses=args.h2dv_ducb_switch_warmup,
        bandwidth_penalty=args.h2dv_ducb_reward_mode == "mpki" and not args.h2dv_ducb_no_bandwidth_penalty,
        reward_mode=args.h2dv_ducb_reward_mode,
        reference_ipc=reference["raw"]["ipc"] if args.h2dv_ducb_reward_mode == "ipc" else 0,
        ipc_bandwidth_penalty=args.h2dv_ducb_ipc_bandwidth_penalty,
        include_l1_only=args.h2dv_ducb_include_l1_only,
        auto_start=bool(args.test_insts),
        **policy_options,
    )
    board.h2dv_bandit = h2dv_bandit


class OnlineGNRCacheHierarchy(GNRCacheHierarchy):
    def incorporate_cache(self, board):
        super().incorporate_cache(board)
        if args.pdip_e2dv_lazy_claim:
            self.l1icaches[MEASUREMENT_CORE].prefetcher.prefetchers[1].e2dv_lazy_claim = True
        if args.h2dv_fixed_l1_only:
            if (args.h2dv_fixed_sets is not None or args.h2dv_fixed_ways is not None or
                    online_h2dv or not args.pdip or
                    not args.pdip_source_virtualization or not args.pdip_local_entries or
                    not args.pdip_e2dv or not args.pdip_e2dv_shared_tail or
                    args.pdip_e2dv_mapping != "bit-reverse"):
                raise ValueError("Fixed L1-only requires local bit-reverse H2DV without DUCB or fixed S/W")
            self.l1icaches[MEASUREMENT_CORE].prefetcher.prefetchers[1].backing_size = "0B"
        if args.h2dv_fixed_sets is not None or args.h2dv_fixed_ways is not None:
            if (args.h2dv_fixed_sets not in (64, 128, 256, 512, 1024) or
                    args.h2dv_fixed_ways not in (4, 6, 8, 12, 16, 18) or
                    online_h2dv or not args.pdip_e2dv or
                    not args.pdip_e2dv_shared_tail or
                    args.pdip_e2dv_mapping != "bit-reverse"):
                raise ValueError("Invalid fixed measurement-core H2DV geometry")
            pf = self.l1icaches[MEASUREMENT_CORE].prefetcher.prefetchers[1]
            ns, nw = args.h2dv_fixed_sets, args.h2dv_fixed_ways
            pf.e2dv_sets = ns
            pf.e2dv_ways = nw
            backing = 64 * (ns * (nw // 6) + (ns * (nw % 6) + 5) // 6)
            pf.backing_size = f"{backing}B"
        if online_h2dv:
            attach_h2dv_bandit(board)


board = X86Board(
    # The original PDIP artifact models the Golden Cove-like core at 2 GHz.
    clk_freq="2GHz",
    processor=processor,
    memory=SingleChannelDDR3_1600(size="3GiB"),
    cache_hierarchy=OnlineGNRCacheHierarchy(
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
        pdip_core=MEASUREMENT_CORE if args.pdip_measurement_core_only else None,
        pdip_monitor_only=args.pdip_monitor_only,
        pdip_table_sets=args.pdip_table_sets,
        pdip_table_assoc=args.pdip_table_assoc,
        pdip_source_virtualization=getattr(args, "pdip_source_virtualization", False),
        pdip_e2dv=getattr(args, "pdip_e2dv", False),
        pdip_e2dv_sets=getattr(args, "pdip_e2dv_sets", 256),
        pdip_e2dv_ways=getattr(args, "pdip_e2dv_ways", 16),
        pdip_e2dv_shared_tail=getattr(args, "pdip_e2dv_shared_tail", False),
        pdip_e2dv_mapping=getattr(args, "pdip_e2dv_mapping", "stride"),
        pdip_local_entries=getattr(args, "pdip_local_entries", 512),
        pdip_local_assoc=getattr(args, "pdip_local_assoc", 8),
        pdip_backing_size=getattr(args, "pdip_backing_size", "44KiB"),
        pdip_mmio_base=getattr(args, "pdip_mmio_base", None),
        pdip_trigger_position=args.pdip_trigger_position,
        pdip_key_mode=args.pdip_key_mode,
        pdip_event_trigger_training=args.pdip_event_trigger_training,
        pdip_include_returns=args.pdip_include_returns,
        pdip_targets_per_entry=args.pdip_targets_per_entry,
        pdip_buffered_trigger_training=args.pdip_buffered_trigger_training,
        pdip_buffered_trigger_entries=args.pdip_buffered_trigger_entries,
        pdip_buffered_trigger_queue_margin=args.pdip_buffered_trigger_queue_margin,
        pdip_source_relative_target_encoding=(
            args.pdip_source_relative_target_encoding
        ),
        pdip_shared_base_target_encoding=args.pdip_shared_base_target_encoding,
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
        pdip_overflow_extra_entries=args.pdip_overflow_extra_entries,
        pdip_overflow_extra_policy=args.pdip_overflow_extra_policy,
        pdip_row_replacement=args.pdip_row_replacement,
        pdip_debug_db=args.pdip_debug_db,
        pdip_debug_mode=args.pdip_debug_mode,
        pdip_training_probability=args.pdip_training_probability,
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
        if h2dv_bandit:
            h2dv_bandit.finish()
        if args.stats_window_insts:
            remaining = args.test_insts
            pending_window = min(args.stats_window_insts, remaining)
            window_id = 0
            while True:
                m5.stats.dump(roots=[
                    cpu,
                    board.cache_hierarchy.l2caches[MEASUREMENT_CORE],
                    board.cache_hierarchy.l1icaches[MEASUREMENT_CORE].prefetcher.prefetchers[0],
                    board.cache_hierarchy.l1icaches[MEASUREMENT_CORE].prefetcher.prefetchers[1],
                    board.memory,
                ], message=f"ROI_WINDOW index={window_id} expected_insts={pending_window}")
                print(f"ROI_WINDOW index={window_id} expected_insts={pending_window}")
                remaining -= pending_window
                if remaining <= 0:
                    print("end of short instruction test")
                    yield True
                    return
                m5.stats.reset()
                window_id += 1
                pending_window = min(args.stats_window_insts, remaining)
                measurement_core._set_inst_stop_any_thread(pending_window, True)
                yield False
        print("end of short instruction test")
        yield True
        return

    warmed_up = False
    window_remaining = measurement_interval
    pending_window = 0
    window_id = 0
    while True:
        if warmed_up:
            if args.stats_window_insts:
                m5.stats.dump(roots=[
                    cpu,
                    board.cache_hierarchy.l2caches[MEASUREMENT_CORE],
                    board.cache_hierarchy.l1icaches[MEASUREMENT_CORE].prefetcher.prefetchers[0],
                    board.cache_hierarchy.l1icaches[MEASUREMENT_CORE].prefetcher.prefetchers[1],
                    board.memory,
                ], message=f"ROI_WINDOW index={window_id} expected_insts={pending_window}")
                print(f"ROI_WINDOW index={window_id} expected_insts={pending_window}")
                window_remaining -= pending_window
                if window_remaining <= 0:
                    print("end of SimPoint interval")
                    yield True
                    return
                m5.stats.reset()
                window_id += 1
                pending_window = min(args.stats_window_insts, window_remaining)
                measurement_core._set_inst_stop_any_thread(pending_window, True)
                yield False
                continue
            else:
                if h2dv_bandit:
                    h2dv_bandit.finish()
                print("end of SimPoint interval")
                yield True
                return

        print("end of warmup, starting to simulate SimPoint")
        warmed_up = True
        m5.stats.dump()
        m5.stats.reset()
        if h2dv_bandit:
            h2dv_bandit.start()
        if args.stats_window_insts:
            pending_window = min(args.stats_window_insts, window_remaining)
            measurement_core._set_inst_stop_any_thread(pending_window, True)
        else:
            measurement_core._set_inst_stop_any_thread(measurement_interval, True)
        yield False


simulator = Simulator(
    board=board,
    on_exit_event={ExitEvent.MAX_INSTS: max_insts()},
)

if args.test_insts:
    if args.stats_window_insts:
        measurement_core._set_inst_stop_any_thread(
            min(args.stats_window_insts, args.test_insts), False
        )
    else:
        measurement_core._set_inst_stop_any_thread(args.test_insts, False)
    print(
        f"Starting SimPoint {args.sid} short test: instructions={args.test_insts}, "
        f"PDIP {'enabled' if args.pdip else 'disabled'}"
    )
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
