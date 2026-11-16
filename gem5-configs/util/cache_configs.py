# Copyright (c) 2025 Technical University of Munich
# All rights reserved.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""
This file contains utilities to create a chache hierarchy
"""


from gem5.isas import ISA
from util.arguments import args
from util.l2_replacement import make_drrip

from m5.objects import (
    MultiPrefetcher,
    FetchDirectedPrefetcher,
    CallRegionPrefetcher,
    EntanglingPrefetcher,
    PriorityDirectedPrefetcher,
    UtilityDirectedPrefetcher,
    UtilityFetchTargetQueuePrefetcher,
    UtilityDirectedFetchTargetQueuePrefetcher,
    DistantJoltPrefetcher,
    TaggedPrefetcher,
    StridePrefetcher,
    L2XBar,
    Cache,
)
from m5.objects import *
from gem5.components.boards.abstract_board import AbstractBoard
# from gem5.components.cachehierarchies.classic.caches.l1icache import L1ICache
from gem5.components.cachehierarchies.classic.caches.mmu_cache import MMUCache
# from gem5.components.cachehierarchies.classic.private_l1_private_l2_walk_cache_hierarchy import PrivateL1PrivateL2WalkCacheHierarchy
from gem5.components.cachehierarchies.classic.private_l1_private_l2_cache_hierarchy import PrivateL1PrivateL2CacheHierarchy
from gem5.components.cachehierarchies.classic.private_l1_cache_hierarchy import PrivateL1CacheHierarchy

PREFETCH_QUEUE_SIZE = 40
EIP_PREFETCH_QUEUE_SIZE = 32


class L1ICache(Cache):
    size = "32KiB"
    assoc = 8
    tag_latency = 2
    data_latency = 2
    response_latency = 0
    mshrs = 16
    tgts_per_mshr = 20
    writeback_clean = True


class L1DCache(Cache):
    size = "64KiB"
    assoc = 16
    tag_latency = 2
    data_latency = 2
    response_latency = 0
    mshrs = 16
    tgts_per_mshr = 20
    writeback_clean = False

class L15DCache(Cache):
    size = "192KiB"
    # size = "64KiB"
    assoc = 12
    # assoc = 8
    tag_latency = 9
    data_latency = 9
    response_latency = 9
    mshrs = 16
    tgts_per_mshr = 20
    writeback_clean = False
    prefetcher = StridePrefetcher(use_virtual_addresses=True)


class L2Cache(Cache):
    size = "1MiB"
    assoc = 16
    tag_latency = 10
    data_latency = 10
    response_latency = 0
    mshrs = 32
    tgts_per_mshr = 20
    write_buffers = 8

class L3Cache(Cache):
    size = "2MiB"
    assoc = 16
    clusivity = "mostly_excl"
    tag_latency = 20
    data_latency = 20
    response_latency = 0
    mshrs = 64
    tgts_per_mshr = 20
    write_buffers = 64



class GNRCacheHierarchy(PrivateL1PrivateL2CacheHierarchy):
    """
    A three level cache hierarchy matching the PDIP paper's
    Golden-Cove-like evaluation core:
    - L1I: 32KiB, 8-way, private, 2 cycles
    - L1D: 64KiB, 16-way, private, 2 cycles
    - L2: 1MiB, 16-way, private, 10 cycles
    - L3: 2MiB, 16-way, shared, 20 cycles

    Setting `useL15D` adds another 195KiB LD cache between L1 and L2 hence L1.5D
    Setting `fdp`, `pdip`, `udp`, `uftq`, `d_jolt`, or `eip_entries` adds the selected
    instruction prefetcher to the L1I cache. `d_jolt` keeps the historical
    FDIP+D-JOLT combination; `pure_d_jolt` adds only D-JOLT.
    When both `udp` and `uftq` are set, they are instantiated as one combined
    FDIP stream so UDP filters candidates before UFTQ measures their feedback.
    """
    def __init__(
        self,
        fdp=False,
        fdip_repeat_trigger_filter=False,
        pdip_repeat_trigger_filter=False,
        crft=False,
        pdip=False,
        pdip_core=None,
        pdip_monitor_only=False,
        pdip_table_sets=512,
        pdip_table_assoc=8,
        pdip_trigger_position=False,
        pdip_key_mode="unified-trigger",
        pdip_event_trigger_training=False,
        pdip_include_returns=False,
        pdip_targets_per_entry=2,
        pdip_buffered_trigger_training=False,
        pdip_buffered_trigger_entries=6,
        pdip_buffered_trigger_queue_margin=10,
        pdip_source_relative_target_encoding=False,
        pdip_shared_base_target_encoding=False,
        pdip_target_encoding_payload_bits=60,
        pdip_target_encoding_confidence_bits=2,
        pdip_target_encoding_usefulness_feedback=False,
        pdip_target_encoding_issue_all=False,
        pdip_overflow_extra_entries=0,
        pdip_overflow_extra_policy="original",
        pdip_source_virtualization=False,
        pdip_e2dv=False,
        pdip_e2dv_sets=256,
        pdip_e2dv_ways=16,
        pdip_e2dv_shared_tail=False,
        pdip_e2dv_mapping="stride",
        # The logical baseline remains 512x8; virtualization keeps only this
        # small source-resident L1 copy and backs records in the L2.
        pdip_local_entries=512,
        pdip_local_assoc=8,
        pdip_backing_size="44KiB",
        pdip_mmio_base=None,
        pdip_row_replacement="nru",
        pdip_debug_db="",
        pdip_debug_mode="full",
        pdip_training_probability=25,
        fec_btb=False,
        fec_btb_entries=512,
        fec_btb_branch_policy="all-direct",
        udp=False,
        uftq=False,
        d_jolt=False,
        pure_d_jolt=False,
        eip_entries=0,
        eip_merge_distance=6,
        use_tagged_prefetcher=True,
        crft_core=None,
        useL15D=False,
        crft_physical_requests=False,
        ptw_cache_size="8KiB",
        enable_ptw_cache=True,
    ):
        super().__init__("", "", "")
        self._ptw_cache_size = ptw_cache_size
        self._enable_ptw_cache = enable_ptw_cache
        self._fdp = fdp
        self._crft = crft
        self._crft_physical_requests = crft_physical_requests
        self._pdip = pdip
        self._pdip_core = pdip_core
        self._pdip_monitor_only = pdip_monitor_only
        self._pdip_table_sets = pdip_table_sets
        self._pdip_table_assoc = pdip_table_assoc
        self._pdip_trigger_position = pdip_trigger_position
        if pdip and fec_btb:
            raise ValueError("PDIP FEC-BTB support has been removed")
        self._pdip_key_mode = pdip_key_mode
        self._pdip_event_trigger_training = pdip_event_trigger_training
        self._pdip_include_returns = pdip_include_returns
        self._fdip_repeat_trigger_filter = fdip_repeat_trigger_filter
        self._pdip_repeat_trigger_filter = pdip_repeat_trigger_filter
        self._pdip_targets_per_entry = pdip_targets_per_entry
        self._pdip_buffered_trigger_training = pdip_buffered_trigger_training
        self._pdip_buffered_trigger_entries = pdip_buffered_trigger_entries
        self._pdip_buffered_trigger_queue_margin = pdip_buffered_trigger_queue_margin
        self._pdip_source_relative_target_encoding = (
            pdip_source_relative_target_encoding
        )
        self._pdip_target_encoding_payload_bits = pdip_target_encoding_payload_bits
        self._pdip_shared_base_target_encoding = pdip_shared_base_target_encoding
        self._pdip_target_encoding_confidence_bits = (
            pdip_target_encoding_confidence_bits if pdip_source_relative_target_encoding and not pdip_shared_base_target_encoding else 0
        )
        self._pdip_target_encoding_usefulness_feedback = (
            pdip_target_encoding_usefulness_feedback
        )
        self._pdip_source_virtualization = pdip_source_virtualization
        self._pdip_e2dv = pdip_e2dv
        self._pdip_e2dv_sets = pdip_e2dv_sets
        self._pdip_e2dv_ways = pdip_e2dv_ways
        self._pdip_e2dv_shared_tail = pdip_e2dv_shared_tail
        self._pdip_e2dv_mapping = pdip_e2dv_mapping
        self._pdip_local_entries = pdip_local_entries
        self._pdip_local_assoc = pdip_local_assoc
        self._pdip_backing_size = pdip_backing_size
        self._pdip_mmio_base = pdip_mmio_base
        self._pdip_target_encoding_issue_all = pdip_target_encoding_issue_all
        self._pdip_overflow_extra_entries = pdip_overflow_extra_entries
        self._pdip_overflow_extra_policy = pdip_overflow_extra_policy
        self._pdip_row_replacement = pdip_row_replacement
        self._pdip_debug_db = pdip_debug_db
        self._pdip_debug_mode = pdip_debug_mode
        self._pdip_training_probability = pdip_training_probability
        self._fec_btb = fec_btb
        self._fec_btb_entries = fec_btb_entries
        self._fec_btb_branch_policy = fec_btb_branch_policy
        self._udp = udp
        self._uftq = uftq
        self._d_jolt = d_jolt
        self._pure_d_jolt = pure_d_jolt
        self._eip_entries = eip_entries
        self._eip_merge_distance = eip_merge_distance
        self._use_tagged_prefetcher = use_tagged_prefetcher
        self._crft_core = crft_core
        self._useL15D = useL15D


    def incorporate_cache(self, board: AbstractBoard) -> None:
        board.connect_system_port(self.membus.cpu_side_ports)

        for _, port in board.get_memory().get_mem_ports():
            self.membus.mem_side_ports = port


        ## L1I cache with prefetchers
        self.l1icaches = [
            L1ICache()
            for i in range(board.get_processor().get_num_cores())
        ]
        if args.mshr_trace_db:
            for i, cache in enumerate(self.l1icaches):
                cache.mshr_trace_db = f"{args.mshr_trace_db}.core{i}.sqlite"
                cache.mshr_trace_mode = args.mshr_trace_mode
        if self._eip_entries:
            # EIP's paper configuration has ten real L1I MSHRs.  Its timing
            # metadata follows those MSHRs; it is not an extra pre-issue gate.
            for cache in self.l1icaches:
                cache.mshrs = 10
        fec_monitors = []
        for i, cpu in enumerate(board.get_processor().cores):

            if self._crft and (
                self._crft_core is None or i == self._crft_core
            ):
                # CRFT runs alone unless an FDIP stream is requested.
                cpu.core.branchPred.enableFecBtb = self._fec_btb
                cpu.core.branchPred.fecBtbBranchPolicy = self._fec_btb_branch_policy
                cpu.core.branchPred.fecBtb.numEntries = self._fec_btb_entries
                crft = CallRegionPrefetcher(
                    use_virtual_addresses=True,
                    physical_requests=self._crft_physical_requests,
                    cpu=cpu.core,
                    fec_btb_owner=cpu.core.branchPred,
                    fec_btb_decoder=(
                        X86Decoder(isa=cpu.core.isa[0]) if self._fec_btb else NULL
                    ),
                    crft_sets=512,
                    crft_assoc=8,
                    data_slots=4,
                    conditional_positions=2,
                    data_prefetch_limit=2,
                    target_prefetch_limit=2,
                    request_budget=4,
                    high_cost_cycles=10,
                    pfq_size=PREFETCH_QUEUE_SIZE,
                    tq_size=PREFETCH_QUEUE_SIZE,
                )
                crft.registerCache(self.l1icaches[i])
                if self._fdp:
                    fdp = FetchDirectedPrefetcher(
                        repeat_trigger_filter=self._fdip_repeat_trigger_filter,
                        use_virtual_addresses=True,
                        cpu=cpu.core,
                        pfq_size=PREFETCH_QUEUE_SIZE,
                    )
                    fdp.registerCache(self.l1icaches[i])
                    self.l1icaches[i].prefetcher = MultiPrefetcher(
                        prefetchers=[fdp, crft]
                    )
                else:
                    self.l1icaches[i].prefetcher = crft
            else:
                self.l1icaches[i].prefetcher = MultiPrefetcher()
            if self._crft and self._fdp and not (
                self._crft_core is None or i == self._crft_core
            ):
                fdp = FetchDirectedPrefetcher(
                    repeat_trigger_filter=self._fdip_repeat_trigger_filter,
                    use_virtual_addresses=True,
                    cpu=cpu.core,
                    pfq_size=PREFETCH_QUEUE_SIZE,
                )
                fdp.registerCache(self.l1icaches[i])
                self.l1icaches[i].prefetcher.prefetchers.append(fdp)
            elif self._crft:
                pass
            elif self._eip_entries:
                # EIP is an entangling extension of the fetch-directed
                # instruction prefetch path.  Keep FDIP first in the shared
                # L1I prefetch queue so EIP augments, rather than replaces,
                # fetch-directed requests.
                fdp = FetchDirectedPrefetcher(
                    repeat_trigger_filter=self._fdip_repeat_trigger_filter,
                    use_virtual_addresses=True,
                    cpu=cpu.core,
                    pfq_size=PREFETCH_QUEUE_SIZE,
                )
                fdp.registerCache(self.l1icaches[i])
                self.l1icaches[i].prefetcher.prefetchers.append(fdp)
                self.l1icaches[i].prefetcher.prefetchers.append(
                    EntanglingPrefetcher(
                        cpu=cpu.core,
                        table_entries=self._eip_entries,
                        merge_distance=self._eip_merge_distance,
                        # The PDIP paper's EIP(46) model uses a 40-entry
                        # history buffer for all EIP configurations.
                        history_entries=40,
                        prefetch_queue_size=EIP_PREFETCH_QUEUE_SIZE,
                    )
                )
            else:
                if self._fdp:
                    fdp_class = (
                        UtilityDirectedFetchTargetQueuePrefetcher
                        if self._udp and self._uftq
                        else UtilityFetchTargetQueuePrefetcher
                        if self._uftq
                        else UtilityDirectedPrefetcher
                        if self._udp
                        else FetchDirectedPrefetcher
                    )
                    fdp = fdp_class(
                        repeat_trigger_filter=self._fdip_repeat_trigger_filter,
                        use_virtual_addresses=True,
                        cpu=cpu.core,
                        pfq_size=PREFETCH_QUEUE_SIZE,
                    )
                    fdp.registerCache(self.l1icaches[i])
                    self.l1icaches[i].prefetcher.prefetchers.append(fdp)
                if self._pdip and (self._pdip_core is None or i == self._pdip_core):
                    pdip = PriorityDirectedPrefetcher(
                        phr_stability_db=(
                            f"{args.phr_stability_db}.core{i}.sqlite"
                            if getattr(args, "phr_stability_db", "") else ""
                        ),
                        phr_call_history_length=getattr(args, "phr_call_history_length", 7),
                        phr_cond_history_length=getattr(args, "phr_cond_history_length", 16),
                        repeat_trigger_filter=self._pdip_repeat_trigger_filter,
                        # Legacy targets are physical; raw VA and encoded VA
                        # layouts translate asynchronously before packet creation.
                        use_virtual_addresses=False,
                        cpu=cpu.core,
                        table_sets=self._pdip_table_sets,
                        table_assoc=self._pdip_table_assoc,
                        use_trigger_position=self._pdip_trigger_position,
                        pdip_key_mode=self._pdip_key_mode,
                        event_trigger_training=self._pdip_event_trigger_training,
                        ignore_returns=not self._pdip_include_returns,
                        targets_per_entry=self._pdip_targets_per_entry,
                        buffered_trigger_training=(
                            self._pdip_buffered_trigger_training
                        ),
                        buffered_trigger_entries=(
                            self._pdip_buffered_trigger_entries
                        ),
                        buffered_trigger_queue_margin=(
                            self._pdip_buffered_trigger_queue_margin
                        ),
                        source_relative_target_encoding=(
                            self._pdip_source_relative_target_encoding
                        ),
                        shared_base_target_encoding=self._pdip_shared_base_target_encoding,
                        target_encoding_payload_bits=(
                            self._pdip_target_encoding_payload_bits
                        ),
                        target_encoding_confidence_bits=(
                            self._pdip_target_encoding_confidence_bits
                        ),
                        target_encoding_usefulness_feedback=(
                            self._pdip_target_encoding_usefulness_feedback
                            and not self._pdip_source_virtualization
                        ),
                        source_virtualization=self._pdip_source_virtualization,
                        e2dv_enabled=self._pdip_e2dv,
                        e2dv_sets=self._pdip_e2dv_sets,
                        e2dv_ways=self._pdip_e2dv_ways,
                        **({"e2dv_mapping": self._pdip_e2dv_mapping}
                           if self._pdip_e2dv_mapping != "stride" else {}),
                        **({"e2dv_shared_tail": True}
                           if self._pdip_e2dv_shared_tail else {}),
                        local_entries=self._pdip_local_entries,
                        local_assoc=self._pdip_local_assoc,
                        backing_size=self._pdip_backing_size,
                        target_encoding_issue_all=self._pdip_target_encoding_issue_all,
                        pgo_enabled=args.pdip_pgo,
                        pgo_sample_sets=args.pdip_pgo_sample_sets,
                        pgo_sample_seed=args.pdip_pgo_sample_seed,
                        overflow_extra_entries=self._pdip_overflow_extra_entries,
                        overflow_extra_policy=self._pdip_overflow_extra_policy,
                        row_replacement=("nru" if self._pdip_shared_base_target_encoding else self._pdip_row_replacement),
                        pdip_debug_db=(
                            f"{self._pdip_debug_db}.core{i}"
                            if self._pdip_debug_db else ""
                        ),
                        pdip_debug_mode=self._pdip_debug_mode,
                        training_probability=self._pdip_training_probability,
                        pfq_size=PREFETCH_QUEUE_SIZE,
                    )
                    pdip.registerCache(self.l1icaches[i])
                    self.l1icaches[i].prefetcher.prefetchers.append(pdip)
                if self._pdip_monitor_only:
                    monitor = PriorityDirectedPrefetcher(
                        use_virtual_addresses=False,
                        cpu=cpu.core,
                        monitor_only=True,
                        buffered_trigger_training=self._pdip_buffered_trigger_training,
                        buffered_trigger_entries=self._pdip_buffered_trigger_entries,
                        buffered_trigger_queue_margin=self._pdip_buffered_trigger_queue_margin,
                        training_probability=self._pdip_training_probability,
                        ignore_returns=not self._pdip_include_returns,
                        source_virtualization=self._pdip_source_virtualization,
                        e2dv_enabled=self._pdip_e2dv,
                        e2dv_sets=self._pdip_e2dv_sets,
                        e2dv_ways=self._pdip_e2dv_ways,
                        **({"e2dv_mapping": self._pdip_e2dv_mapping}
                           if self._pdip_e2dv_mapping != "stride" else {}),
                        **({"e2dv_shared_tail": True}
                           if self._pdip_e2dv_shared_tail else {}),
                        local_entries=self._pdip_local_entries,
                        local_assoc=self._pdip_local_assoc,
                        backing_size=self._pdip_backing_size,
                        source_relative_target_encoding=(
                            self._pdip_source_relative_target_encoding
                        ),
                        shared_base_target_encoding=self._pdip_shared_base_target_encoding,
                        target_encoding_payload_bits=self._pdip_target_encoding_payload_bits,
                        target_encoding_confidence_bits=self._pdip_target_encoding_confidence_bits,
                        target_encoding_usefulness_feedback=False,
                        call_cond_monitor=getattr(args, "call_cond_monitor", False),
                        row_replacement=("nru" if self._pdip_shared_base_target_encoding else self._pdip_row_replacement),
                        event_trigger_training=self._pdip_event_trigger_training,
                        pdip_key_mode=self._pdip_key_mode,
                        phr_stability_db=(
                            f"{args.phr_stability_db}.core{i}.sqlite"
                            if getattr(args, "phr_stability_db", "") else ""
                        ),
                        phr_call_history_length=getattr(args, "phr_call_history_length", 7),
                        phr_cond_history_length=getattr(args, "phr_cond_history_length", 16),
                        pdip_debug_db=(
                            f"{args.pdip_debug_db}.core{i}"
                            if args.pdip_debug_db else ""
                        ),
                        pdip_debug_mode=self._pdip_debug_mode,
                    )
                    monitor.registerCache(self.l1icaches[i])
                    if self._pdip_source_virtualization:
                        fec_monitors.append((i, monitor))
                    self.l1icaches[i].prefetcher.prefetchers.append(monitor)
                if self._d_jolt or self._pure_d_jolt:
                    self.l1icaches[i].prefetcher.prefetchers.append(
                        DistantJoltPrefetcher(
                            cpu=cpu.core,
                            prefetch_queue_size=PREFETCH_QUEUE_SIZE,
                        )
                    )
                if self._use_tagged_prefetcher:
                    self.l1icaches[i].prefetcher.prefetchers.append(
                        TaggedPrefetcher(
                            use_virtual_addresses=True,
                            queue_size=PREFETCH_QUEUE_SIZE,
                        )
                    )
            if args.fec_monitor and not self._pdip_monitor_only and not self._crft:
                monitor = PriorityDirectedPrefetcher(
                    use_virtual_addresses=False,
                    cpu=cpu.core,
                    monitor_only=True,
                    event_trigger_training=bool(getattr(args, "phr_stability_db", "")),
                    pdip_key_mode="unified-trigger",
                    phr_stability_db=(
                        f"{args.phr_stability_db}.core{i}.sqlite"
                        if getattr(args, "phr_stability_db", "") else ""
                    ),
                    phr_call_history_length=getattr(args, "phr_call_history_length", 7),
                    phr_cond_history_length=getattr(args, "phr_cond_history_length", 16),
                    pdip_debug_db=(
                        f"{args.pdip_debug_db}.core{i}"
                        if args.pdip_debug_db else ""
                    ),
                )
                monitor.registerCache(self.l1icaches[i])
                self.l1icaches[i].prefetcher.prefetchers.append(monitor)
                fec_monitors.append((i, monitor))

            active_prefetchers = (
                self.l1icaches[i].prefetcher.prefetchers
                if isinstance(self.l1icaches[i].prefetcher, MultiPrefetcher)
                else [self.l1icaches[i].prefetcher]
            )
            for pf in active_prefetchers:
                pf.registerMMU(cpu.core.mmu)


        self.l1dcaches = [
            L1DCache()
            for i in range(board.get_processor().get_num_cores())
        ]

        if self._useL15D:
            self.l15dcaches = [
                L15DCache()
                for i in range(board.get_processor().get_num_cores())
            ]
            self.l15buses = [
                L2XBar() for i in range(board.get_processor().get_num_cores())
            ]

        self.l2buses = [
            L2XBar(width=32)
            for i in range(board.get_processor().get_num_cores())
        ]
        self.l2caches = [
            L2Cache()
            for i in range(board.get_processor().get_num_cores())
        ]
        if args.capacity_trace_db:
            if not 0 <= args.capacity_trace_core < len(self.l2caches):
                raise ValueError("--capacity-trace-core is outside configured L2 cores")
            if args.capacity_trace_history_entries <= 0:
                raise ValueError("--capacity-trace-history-entries must be positive")
            traced = self.l2caches[args.capacity_trace_core]
            traced.capacity_trace_db = args.capacity_trace_db
            traced.capacity_trace_history_entries = args.capacity_trace_history_entries
        for core_id, l2 in enumerate(self.l2caches):
            l2.pdip_metadata_assoc = args.pdip_backing_assoc
            if args.pdip_backing_trace:
                import m5
                from pathlib import Path
                l2.pdip_metadata_trace = str(Path(m5.options.outdir) /
                                              f"pdip-l2-core{core_id}.csv")
            if args.l2_rp == "drrip":
                l2.replacement_policy = make_drrip(l2)
            if args.l2_rp == "emissary":
                l2.replacement_policy = EmissaryLRURP(
                    protected_ways=args.emissary_protected_ways
                )
            if self._pdip:
                active = (self.l1icaches[core_id].prefetcher.prefetchers
                          if isinstance(self.l1icaches[core_id].prefetcher,
                                        MultiPrefetcher)
                          else [self.l1icaches[core_id].prefetcher])
                for pf in active:
                    if isinstance(pf, PriorityDirectedPrefetcher):
                        pf.registerFECCache(l2)
        if self._pdip_source_virtualization:
            if self._pdip_mmio_base is None:
                raise ValueError("--pdip-mmio-base is required with PDIP source virtualization")
            base = int(self._pdip_mmio_base)
            count = board.get_processor().get_num_cores()
            if base & 0xfff or base < 0 or base + count * 0x1000 > (1 << 64):
                raise ValueError("PDIP MMIO base must be 4KiB aligned and non-overflowing")
            for memory_range in board.get_mem_ranges():
                memory_start = int(memory_range.start)
                memory_end = int(memory_range.end)
                if base < memory_end and memory_start < base + count * 0x1000:
                    raise ValueError("PDIP MMIO range overlaps board memory")
            controls = []
            for core_id, l2 in enumerate(self.l2caches):
                prefetcher = self.l1icaches[core_id].prefetcher
                if isinstance(prefetcher, MultiPrefetcher):
                    # Parent appended children before the MMIO parameter can adopt PDIP.
                    prefetcher.prefetchers = list(prefetcher.prefetchers)
                    active = prefetcher.prefetchers
                else:
                    active = [prefetcher]
                for pf in active:
                    if isinstance(pf, PriorityDirectedPrefetcher):
                        control = PdipMetadataControl(
                            pdip=pf, pio_addr=base + core_id * 0x1000)
                        control.pio = self.membus.mem_side_ports
                        controls.append(control)
            if controls:
                self.pdip_metadata_controls = controls
        if self._enable_ptw_cache:
            self.mmucaches = [
                MMUCache(size=self._ptw_cache_size)
                for _ in range(board.get_processor().get_num_cores())
            ]
        for core_id, monitor in fec_monitors:
            monitor.registerFECCache(self.l2caches[core_id])

        if self._enable_ptw_cache:
            self.mmubuses = [
                L2XBar(width=64)
                for _ in range(board.get_processor().get_num_cores())
            ]

        self.l3cache = L3Cache()
        self.l3bus = L2XBar(width=32)
        self.membus.cpu_side_ports = self.l3cache.mem_side
        self.l3bus.mem_side_ports = self.l3cache.cpu_side


        if board.has_coherent_io():
            self._setup_io_cache(board)

        for i, cpu in enumerate(board.get_processor().get_cores()):

            cpu.connect_icache(self.l1icaches[i].cpu_side)
            self.l1icaches[i].mem_side = self.l2buses[i].cpu_side_ports

            cpu.connect_dcache(self.l1dcaches[i].cpu_side)
            if self._useL15D:
                self.l1dcaches[i].mem_side = self.l15buses[i].cpu_side_ports
                self.l15dcaches[i].cpu_side = self.l15buses[i].mem_side_ports
                self.l15dcaches[i].mem_side = self.l2buses[i].cpu_side_ports
            else:
                self.l1dcaches[i].mem_side = self.l2buses[i].cpu_side_ports

            if self._enable_ptw_cache:
                self.mmucaches[i].mem_side = self.l2buses[i].cpu_side_ports
                self.mmubuses[i].mem_side_ports = self.mmucaches[i].cpu_side
            self.l2buses[i].mem_side_ports = self.l2caches[i].cpu_side

            self.l3bus.cpu_side_ports = self.l2caches[i].mem_side

            walker_port = (self.mmubuses[i].cpu_side_ports
                           if self._enable_ptw_cache
                           else self.l2buses[i].cpu_side_ports)
            cpu.connect_walker_ports(walker_port, walker_port)

            if board.get_processor().get_isa() == ISA.X86:
                int_req_port = self.membus.mem_side_ports
                int_resp_port = self.membus.cpu_side_ports
                cpu.connect_interrupt(int_req_port, int_resp_port)
            else:
                cpu.connect_interrupt()






##############################################################
# Giant Cache Hierarchy
##############################################################

class L1ICacheGiant(Cache):
    size = "32MiB"
    assoc = 8
    tag_latency = 1
    data_latency = 1
    response_latency = 1
    mshrs = 32
    tgts_per_mshr = 20
    writeback_clean = True


class L1DCacheGiant(Cache):
    size = "32MiB"
    assoc = 8
    tag_latency = 1
    data_latency = 1
    response_latency = 1
    mshrs = 32
    tgts_per_mshr = 20
    writeback_clean = True


class CacheHierarchyGiant(PrivateL1CacheHierarchy):
    def __init__(self):
        super().__init__(l1d_size="", l1i_size="")

    def incorporate_cache(self, board: AbstractBoard) -> None:
        board.connect_system_port(self.membus.cpu_side_ports)

        for _, port in board.get_mem_ports():
            self.membus.mem_side_ports = port

        self.l1icaches = [
            L1ICacheGiant()
            for i in range(board.get_processor().get_num_cores())
        ]

        self.l1dcaches = [
            L1DCacheGiant()
            for i in range(board.get_processor().get_num_cores())
        ]
        # ITLB Page walk caches
        self.iptw_caches = [
            MMUCache(size="8MiB")
            for _ in range(board.get_processor().get_num_cores())
        ]
        # DTLB Page walk caches
        self.dptw_caches = [
            MMUCache(size="8MiB")
            for _ in range(board.get_processor().get_num_cores())
        ]

        if board.has_coherent_io():
            self._setup_io_cache(board)

        for i, cpu in enumerate(board.get_processor().get_cores()):
            cpu.connect_icache(self.l1icaches[i].cpu_side)
            cpu.connect_dcache(self.l1dcaches[i].cpu_side)

            self.l1icaches[i].mem_side = self.membus.cpu_side_ports
            self.l1dcaches[i].mem_side = self.membus.cpu_side_ports

            self.iptw_caches[i].mem_side = self.membus.cpu_side_ports
            self.dptw_caches[i].mem_side = self.membus.cpu_side_ports

            cpu.connect_walker_ports(
                self.iptw_caches[i].cpu_side, self.dptw_caches[i].cpu_side
            )

            if board.get_processor().get_isa() == ISA.X86:
                int_req_port = self.membus.mem_side_ports
                int_resp_port = self.membus.cpu_side_ports
                cpu.connect_interrupt(int_req_port, int_resp_port)
            else:
                cpu.connect_interrupt()
