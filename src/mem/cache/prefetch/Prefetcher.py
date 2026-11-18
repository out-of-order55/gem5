# Copyright (c) 2012, 2014, 2019, 2022-2025 Arm Limited
# Copyright (c) 2023 The University of Edinburgh
# All rights reserved.
#
# The license below extends only to copyright in the software and shall
# not be construed as granting a license to any other intellectual
# property including but not limited to intellectual property relating
# to a hardware implementation of the functionality of the software
# licensed hereunder.  You may use the software subject to the license
# terms below provided that you ensure that this notice is replicated
# unmodified and in its entirety in all distributions of the software,
# modified or unmodified, in source code or in binary form.
#
# Copyright (c) 2005 The Regents of The University of Michigan
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are
# met: redistributions of source code must retain the above copyright
# notice, this list of conditions and the following disclaimer;
# redistributions in binary form must reproduce the above copyright
# notice, this list of conditions and the following disclaimer in the
# documentation and/or other materials provided with the distribution;
# neither the name of the copyright holders nor the names of its
# contributors may be used to endorse or promote products derived from
# this software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
# "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
# LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
# A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
# OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
# SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
# LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
# DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
# THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
# (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
# OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

from m5.citations import add_citation
from m5.objects.ClockedObject import ClockedObject
from m5.objects.IndexingPolicies import *
from m5.objects.ReplacementPolicies import *
from m5.objects.Tags import *
from m5.params import *
from m5.proxy import *
from m5.SimObject import *
from m5.objects.Device import BasicPioDevice


class HWPProbeEvent:
    def __init__(self, prefetcher, obj, *listOfNames):
        self.obj = obj
        self.prefetcher = prefetcher
        self.names = listOfNames

    def register(self):
        if self.obj:
            for name in self.names:
                self.prefetcher.getCCObject().addEventProbe(
                    self.obj.getCCObject(), name
                )


class BasePrefetcher(ClockedObject):
    type = "BasePrefetcher"
    abstract = True
    cxx_class = "gem5::prefetch::Base"
    cxx_header = "mem/cache/prefetch/base.hh"
    cxx_exports = [PyBindMethod("addEventProbe"), PyBindMethod("addMMU")]
    sys = Param.System(Parent.any, "System this prefetcher belongs to")

    # Get the block size from the parent (system)
    block_size = Param.Int(Parent.cache_line_size, "Block size in bytes")

    on_miss = Param.Bool(False, "Only notify prefetcher on misses")
    on_read = Param.Bool(True, "Notify prefetcher on reads")
    on_write = Param.Bool(True, "Notify prefetcher on writes")
    on_data = Param.Bool(True, "Notify prefetcher on data accesses")
    on_inst = Param.Bool(True, "Notify prefetcher on instruction accesses")
    prefetch_on_access = Param.Bool(
        False,
        "Notify the hardware prefetcher on every access (not just misses)",
    )
    prefetch_on_pf_hit = Param.Bool(
        True,
        "Notify the hardware prefetcher on hit on prefetched lines",
    )
    use_virtual_addresses = Param.Bool(
        False, "Use virtual addresses for prefetching"
    )
    page_bytes = Param.MemorySize(
        "4KiB", "Size of pages for virtual addresses"
    )

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._events = []
        self._mmus = []

    def addEvent(self, newObject):
        self._events.append(newObject)

    # Override the normal SimObject::regProbeListeners method and
    # register deferred event handlers.
    def regProbeListeners(self):
        for mmu in self._mmus:
            self.getCCObject().addMMU(mmu.getCCObject())
        for event in self._events:
            event.register()
        self.getCCObject().regProbeListeners()

    def listenFromProbe(self, simObj, *probeNames):
        if not isinstance(simObj, SimObject):
            raise TypeError("argument must be of SimObject type")
        if len(probeNames) <= 0:
            raise TypeError("probeNames must have at least one element")
        self.addEvent(HWPProbeEvent(self, simObj, *probeNames))

    def registerMMU(self, simObj):
        if not isinstance(simObj, SimObject):
            raise TypeError("argument must be a SimObject type")
        self._mmus.append(simObj)


class MultiPrefetcher(BasePrefetcher):
    type = "MultiPrefetcher"
    cxx_class = "gem5::prefetch::Multi"
    cxx_header = "mem/cache/prefetch/multi.hh"

    prefetchers = VectorParam.BasePrefetcher([], "Array of prefetchers")


class QueuedPrefetcher(BasePrefetcher):
    type = "QueuedPrefetcher"
    abstract = True
    cxx_class = "gem5::prefetch::Queued"
    cxx_header = "mem/cache/prefetch/queued.hh"
    latency = Param.Int(1, "Latency for generated prefetches")
    queue_size = Param.Int(32, "Maximum number of queued prefetches")
    max_prefetch_requests_with_pending_translation = Param.Int(
        32,
        "Maximum number of queued prefetches that have a missing translation",
    )
    queue_squash = Param.Bool(True, "Squash queued prefetch on demand access")
    queue_filter = Param.Bool(True, "Don't queue redundant prefetches")
    cache_snoop = Param.Bool(
        False, "Snoop cache to eliminate redundant request"
    )

    tag_prefetch = Param.Bool(
        True, "Tag prefetch with PC of generating access"
    )

    # The throttle_control_percentage controls how many of the candidate
    # addresses generated by the prefetcher will be finally turned into
    # prefetch requests
    # - If set to 100, all candidates can be discarded (one request
    #   will always be allowed to be generated)
    # - Setting it to 0 will disable the throttle control, so requests are
    #   created for all candidates
    # - If set to 60, 40% of candidates will generate a request, and the
    #   remaining 60% will be generated depending on the current accuracy
    throttle_control_percentage = Param.Percent(
        0,
        "Percentage of requests \
        that can be throttled depending on the accuracy of the prefetcher.",
    )


class StridePrefetcherHashedSetAssociative(TaggedSetAssociative):
    type = "StridePrefetcherHashedSetAssociative"
    cxx_class = "gem5::prefetch::StridePrefetcherHashedSetAssociative"
    cxx_header = "mem/cache/prefetch/stride.hh"


class StridePrefetcher(QueuedPrefetcher):
    type = "StridePrefetcher"
    cxx_class = "gem5::prefetch::Stride"
    cxx_header = "mem/cache/prefetch/stride.hh"

    # Do not consult stride prefetcher on instruction accesses
    on_inst = False

    confidence_counter_bits = Param.Unsigned(
        3, "Number of bits of the confidence counter"
    )
    initial_confidence = Param.Unsigned(
        4, "Starting confidence of new entries"
    )
    confidence_threshold = Param.Percent(
        50, "Prefetch generation confidence threshold"
    )

    use_requestor_id = Param.Bool(True, "Use requestor id based history")

    use_cache_line_address = Param.Bool(
        True,
        "If this parameter is set to True, then the prefetcher will "
        "operate on cache line addresses, else it would operate on word "
        "addresses",
    )

    degree = Param.Int(4, "Number of prefetches to generate")
    distance = Param.Unsigned(
        0,
        "How far ahead of the demand stream to start prefetching. "
        "Skip this number of strides ahead of the first identified prefetch, "
        "then generate `degree` prefetches at `stride` intervals. "
        "A value of zero indicates no skip.",
    )

    table_assoc = Param.Int(4, "Associativity of the PC table")
    table_entries = Param.MemorySize("64", "Number of entries of the PC table")
    table_indexing_policy = Param.TaggedIndexingPolicy(
        StridePrefetcherHashedSetAssociative(
            entry_size=1, assoc=Parent.table_assoc, size=Parent.table_entries
        ),
        "Indexing policy of the PC table",
    )
    table_replacement_policy = Param.BaseReplacementPolicy(
        RandomRP(), "Replacement policy of the PC table"
    )


class TaggedPrefetcher(QueuedPrefetcher):
    type = "TaggedPrefetcher"
    cxx_class = "gem5::prefetch::Tagged"
    cxx_header = "mem/cache/prefetch/tagged.hh"

    degree = Param.Int(2, "Number of prefetches to generate")


class IndirectMemoryPrefetcher(QueuedPrefetcher):
    type = "IndirectMemoryPrefetcher"
    cxx_class = "gem5::prefetch::IndirectMemory"
    cxx_header = "mem/cache/prefetch/indirect_memory.hh"
    pt_table_entries = Param.MemorySize(
        "16", "Number of entries of the Prefetch Table"
    )
    pt_table_assoc = Param.Unsigned(16, "Associativity of the Prefetch Table")
    pt_table_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.pt_table_assoc,
            size=Parent.pt_table_entries,
        ),
        "Indexing policy of the pattern table",
    )
    pt_table_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the pattern table"
    )
    max_prefetch_distance = Param.Unsigned(16, "Maximum prefetch distance")
    num_indirect_counter_bits = Param.Unsigned(
        3, "Number of bits of the indirect counter"
    )
    ipd_table_entries = Param.MemorySize(
        "4", "Number of entries of the Indirect Pattern Detector"
    )
    ipd_table_assoc = Param.Unsigned(
        4, "Associativity of the Indirect Pattern Detector"
    )
    ipd_table_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.ipd_table_assoc,
            size=Parent.ipd_table_entries,
        ),
        "Indexing policy of the Indirect Pattern Detector",
    )
    ipd_table_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the Indirect Pattern Detector"
    )
    shift_values = VectorParam.Int([2, 3, 4, -3], "Shift values to evaluate")
    addr_array_len = Param.Unsigned(4, "Number of misses tracked")
    prefetch_threshold = Param.Unsigned(
        2, "Counter threshold to start the indirect prefetching"
    )
    stream_counter_threshold = Param.Unsigned(
        4, "Counter threshold to enable the stream prefetcher"
    )
    streaming_distance = Param.Unsigned(
        4, "Number of prefetches to generate when using the stream prefetcher"
    )


class SignaturePathPrefetcher(QueuedPrefetcher):
    type = "SignaturePathPrefetcher"
    cxx_class = "gem5::prefetch::SignaturePath"
    cxx_header = "mem/cache/prefetch/signature_path.hh"

    signature_shift = Param.UInt8(
        3, "Number of bits to shift when calculating a new signature"
    )
    signature_bits = Param.UInt16(12, "Size of the signature, in bits")
    signature_table_entries = Param.MemorySize(
        "1024", "Number of entries of the signature table"
    )
    signature_table_assoc = Param.Unsigned(
        2, "Associativity of the signature table"
    )
    signature_table_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.signature_table_assoc,
            size=Parent.signature_table_entries,
        ),
        "Indexing policy of the signature table",
    )
    signature_table_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the signature table"
    )

    num_counter_bits = Param.UInt8(
        3, "Number of bits of the saturating counters"
    )
    pattern_table_entries = Param.MemorySize(
        "4096", "Number of entries of the pattern table"
    )
    pattern_table_assoc = Param.Unsigned(
        1, "Associativity of the pattern table"
    )
    strides_per_pattern_entry = Param.Unsigned(
        4, "Number of strides stored in each pattern entry"
    )
    pattern_table_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.pattern_table_assoc,
            size=Parent.pattern_table_entries,
        ),
        "Indexing policy of the pattern table",
    )
    pattern_table_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the pattern table"
    )

    prefetch_confidence_threshold = Param.Float(
        0.5, "Minimum confidence to issue prefetches"
    )
    lookahead_confidence_threshold = Param.Float(
        0.75, "Minimum confidence to continue exploring lookahead entries"
    )


class SignaturePathPrefetcherV2(SignaturePathPrefetcher):
    type = "SignaturePathPrefetcherV2"
    cxx_class = "gem5::prefetch::SignaturePathV2"
    cxx_header = "mem/cache/prefetch/signature_path_v2.hh"

    signature_table_entries = "256"
    signature_table_assoc = 1
    pattern_table_entries = "512"
    pattern_table_assoc = 1
    num_counter_bits = 4
    prefetch_confidence_threshold = 0.25
    lookahead_confidence_threshold = 0.25

    global_history_register_entries = Param.MemorySize(
        "8", "Number of entries of global history register"
    )
    global_history_register_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.global_history_register_entries,
            size=Parent.global_history_register_entries,
        ),
        "Indexing policy of the global history register",
    )
    global_history_register_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the global history register"
    )


class AccessMapPatternMatching(ClockedObject):
    type = "AccessMapPatternMatching"
    cxx_class = "gem5::prefetch::AccessMapPatternMatching"
    cxx_header = "mem/cache/prefetch/access_map_pattern_matching.hh"

    block_size = Param.Unsigned(
        Parent.block_size,
        "Cacheline size used by the prefetcher using this object",
    )

    limit_stride = Param.Unsigned(
        0, "Limit the strides checked up to -X/X, if 0, disable the limit"
    )
    start_degree = Param.Unsigned(
        4, "Initial degree (Maximum number of prefetches generated"
    )
    hot_zone_size = Param.MemorySize("2KiB", "Memory covered by a hot zone")
    access_map_table_entries = Param.MemorySize(
        "256", "Number of entries in the access map table"
    )
    access_map_table_assoc = Param.Unsigned(
        8, "Associativity of the access map table"
    )
    access_map_table_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.access_map_table_assoc,
            size=Parent.access_map_table_entries,
        ),
        "Indexing policy of the access map table",
    )
    access_map_table_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the access map table"
    )
    high_coverage_threshold = Param.Float(
        0.25, "A prefetch coverage factor bigger than this is considered high"
    )
    low_coverage_threshold = Param.Float(
        0.125, "A prefetch coverage factor smaller than this is considered low"
    )
    high_accuracy_threshold = Param.Float(
        0.5, "A prefetch accuracy factor bigger than this is considered high"
    )
    low_accuracy_threshold = Param.Float(
        0.25, "A prefetch accuracy factor smaller than this is considered low"
    )
    high_cache_hit_threshold = Param.Float(
        0.875, "A cache hit ratio bigger than this is considered high"
    )
    low_cache_hit_threshold = Param.Float(
        0.75, "A cache hit ratio smaller than this is considered low"
    )
    epoch_cycles = Param.Cycles(256000, "Cycles in an epoch period")
    offchip_memory_latency = Param.Latency(
        "30ns", "Memory latency used to compute the required memory bandwidth"
    )


class AMPMPrefetcher(QueuedPrefetcher):
    type = "AMPMPrefetcher"
    cxx_class = "gem5::prefetch::AMPM"
    cxx_header = "mem/cache/prefetch/access_map_pattern_matching.hh"
    ampm = Param.AccessMapPatternMatching(
        AccessMapPatternMatching(), "Access Map Pattern Matching object"
    )


class DeltaCorrelatingPredictionTables(SimObject):
    type = "DeltaCorrelatingPredictionTables"
    cxx_class = "gem5::prefetch::DeltaCorrelatingPredictionTables"
    cxx_header = "mem/cache/prefetch/delta_correlating_prediction_tables.hh"
    deltas_per_entry = Param.Unsigned(
        20, "Number of deltas stored in each table entry"
    )
    delta_bits = Param.Unsigned(12, "Bits per delta")
    delta_mask_bits = Param.Unsigned(
        8, "Lower bits to mask when comparing deltas"
    )
    table_entries = Param.MemorySize("128", "Number of entries in the table")
    table_assoc = Param.Unsigned(128, "Associativity of the table")
    table_indexing_policy = Param.BaseIndexingPolicy(
        SetAssociative(
            entry_size=1, assoc=Parent.table_assoc, size=Parent.table_entries
        ),
        "Indexing policy of the table",
    )
    table_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the table"
    )


class DCPTPrefetcher(QueuedPrefetcher):
    type = "DCPTPrefetcher"
    cxx_class = "gem5::prefetch::DCPT"
    cxx_header = "mem/cache/prefetch/delta_correlating_prediction_tables.hh"
    dcpt = Param.DeltaCorrelatingPredictionTables(
        DeltaCorrelatingPredictionTables(),
        "Delta Correlating Prediction Tables object",
    )


class IrregularStreamBufferPrefetcher(QueuedPrefetcher):
    type = "IrregularStreamBufferPrefetcher"
    cxx_class = "gem5::prefetch::IrregularStreamBuffer"
    cxx_header = "mem/cache/prefetch/irregular_stream_buffer.hh"

    num_counter_bits = Param.Unsigned(
        2, "Number of bits of the confidence counter"
    )
    chunk_size = Param.Unsigned(
        256, "Maximum number of addresses in a temporal stream"
    )
    degree = Param.Unsigned(4, "Number of prefetches to generate")
    training_unit_assoc = Param.Unsigned(
        128, "Associativity of the training unit"
    )
    training_unit_entries = Param.MemorySize(
        "128", "Number of entries of the training unit"
    )
    training_unit_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.training_unit_assoc,
            size=Parent.training_unit_entries,
        ),
        "Indexing policy of the training unit",
    )
    training_unit_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the training unit"
    )

    prefetch_candidates_per_entry = Param.Unsigned(
        16, "Number of prefetch candidates stored in a SP-AMC entry"
    )
    address_map_cache_assoc = Param.Unsigned(
        128, "Associativity of the PS/SP AMCs"
    )
    address_map_cache_entries = Param.MemorySize(
        "128", "Number of entries of the PS/SP AMCs"
    )
    ps_address_map_cache_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.address_map_cache_assoc,
            size=Parent.address_map_cache_entries,
        ),
        "Indexing policy of the Physical-to-Structural Address Map Cache",
    )
    ps_address_map_cache_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(),
        "Replacement policy of the Physical-to-Structural Address Map Cache",
    )
    sp_address_map_cache_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.address_map_cache_assoc,
            size=Parent.address_map_cache_entries,
        ),
        "Indexing policy of the Structural-to-Physical Address Mao Cache",
    )
    sp_address_map_cache_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(),
        "Replacement policy of the Structural-to-Physical Address Map Cache",
    )


class SlimAccessMapPatternMatching(AccessMapPatternMatching):
    start_degree = 2
    limit_stride = 4


class SlimDeltaCorrelatingPredictionTables(DeltaCorrelatingPredictionTables):
    table_entries = "256"
    table_assoc = 256
    deltas_per_entry = 9


class SlimAMPMPrefetcher(QueuedPrefetcher):
    type = "SlimAMPMPrefetcher"
    cxx_class = "gem5::prefetch::SlimAMPM"
    cxx_header = "mem/cache/prefetch/slim_ampm.hh"

    ampm = Param.AccessMapPatternMatching(
        SlimAccessMapPatternMatching(), "Access Map Pattern Matching object"
    )
    dcpt = Param.DeltaCorrelatingPredictionTables(
        SlimDeltaCorrelatingPredictionTables(),
        "Delta Correlating Prediction Tables object",
    )


class BOPPrefetcher(QueuedPrefetcher):
    type = "BOPPrefetcher"
    cxx_class = "gem5::prefetch::BOP"
    cxx_header = "mem/cache/prefetch/bop.hh"
    score_max = Param.Unsigned(31, "Max. score to update the best offset")
    round_max = Param.Unsigned(100, "Max. round to update the best offset")
    bad_score = Param.Unsigned(10, "Score at which the HWP is disabled")
    rr_size = Param.Unsigned(64, "Number of entries of each RR bank")
    tag_bits = Param.Unsigned(12, "Bits used to store the tag")
    offset_list_size = Param.Unsigned(
        46, "Number of entries in the offsets list"
    )
    negative_offsets_enable = Param.Bool(
        True,
        "Initialize the offsets list also with negative values \
                (i.e. the table will have half of the entries with positive \
                offsets and the other half with negative ones)",
    )
    delay_queue_enable = Param.Bool(True, "Enable the delay queue")
    delay_queue_size = Param.Unsigned(
        15, "Number of entries in the delay queue"
    )
    delay_queue_cycles = Param.Cycles(
        60,
        "Cycles to delay a write in the left RR table from the delay \
                queue",
    )

    # BOP is a degree one prefetcher
    degree = Param.Int(1, "Number of prefetches to generate")

    queue_squash = True
    queue_filter = True
    cache_snoop = True
    prefetch_on_pf_hit = True
    on_miss = True
    on_inst = False


class SmsPrefetcher(QueuedPrefetcher):
    # Paper: https://web.eecs.umich.edu/~twenisch/papers/isca06.pdf
    type = "SmsPrefetcher"
    cxx_class = "gem5::prefetch::Sms"
    cxx_header = "mem/cache/prefetch/sms.hh"
    ft_size = Param.Unsigned(64, "Size of Filter and Active generation table")
    pht_size = Param.Unsigned(16384, "Size of pattern history table")
    region_size = Param.Unsigned(4096, "Spatial region size")

    queue_squash = True
    queue_filter = True
    cache_snoop = True
    prefetch_on_access = True
    on_inst = False


class SBOOEPrefetcher(QueuedPrefetcher):
    type = "SBOOEPrefetcher"
    cxx_class = "gem5::prefetch::SBOOE"
    cxx_header = "mem/cache/prefetch/sbooe.hh"
    latency_buffer_size = Param.Int(32, "Entries in the latency buffer")
    sequential_prefetchers = Param.Int(9, "Number of sequential prefetchers")
    sandbox_entries = Param.Int(1024, "Size of the address buffer")
    score_threshold_pct = Param.Percent(
        25,
        "Min. threshold to issue a \
        prefetch. The value is the percentage of sandbox entries to use",
    )


class STeMSPrefetcher(QueuedPrefetcher):
    type = "STeMSPrefetcher"
    cxx_class = "gem5::prefetch::STeMS"
    cxx_header = "mem/cache/prefetch/spatio_temporal_memory_streaming.hh"

    spatial_region_size = Param.MemorySize(
        "2KiB", "Memory covered by a hot zone"
    )
    active_generation_table_entries = Param.MemorySize(
        "64", "Number of entries in the active generation table"
    )
    active_generation_table_assoc = Param.Unsigned(
        64, "Associativity of the active generation table"
    )
    active_generation_table_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.active_generation_table_assoc,
            size=Parent.active_generation_table_entries,
        ),
        "Indexing policy of the active generation table",
    )
    active_generation_table_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the active generation table"
    )

    pattern_sequence_table_entries = Param.MemorySize(
        "16384", "Number of entries in the pattern sequence table"
    )
    pattern_sequence_table_assoc = Param.Unsigned(
        16384, "Associativity of the pattern sequence table"
    )
    pattern_sequence_table_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1,
            assoc=Parent.pattern_sequence_table_assoc,
            size=Parent.pattern_sequence_table_entries,
        ),
        "Indexing policy of the pattern sequence table",
    )
    pattern_sequence_table_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the pattern sequence table"
    )

    region_miss_order_buffer_entries = Param.Unsigned(
        131072, "Number of entries of the Region Miss Order Buffer"
    )
    add_duplicate_entries_to_rmob = Param.Bool(
        True, "Add duplicate entries to RMOB"
    )
    reconstruction_entries = Param.Unsigned(
        256, "Number of reconstruction entries"
    )


class HWPProbeEventRetiredInsts(HWPProbeEvent):
    def register(self):
        if self.obj:
            for name in self.names:
                self.prefetcher.getCCObject().addEventProbeRetiredInsts(
                    self.obj.getCCObject(), name
                )


class PIFPrefetcher(QueuedPrefetcher):
    type = "PIFPrefetcher"
    cxx_class = "gem5::prefetch::PIF"
    cxx_header = "mem/cache/prefetch/pif.hh"
    cxx_exports = [PyBindMethod("addEventProbeRetiredInsts")]

    prec_spatial_region_bits = Param.Unsigned(
        2, "Number of preceding addresses in the spatial region"
    )
    succ_spatial_region_bits = Param.Unsigned(
        8, "Number of subsequent addresses in the spatial region"
    )
    compactor_entries = Param.Unsigned(2, "Entries in the temp. compactor")
    stream_address_buffer_entries = Param.Unsigned(7, "Entries in the SAB")
    history_buffer_size = Param.Unsigned(16, "Entries in the history buffer")

    index_entries = Param.MemorySize("64", "Number of entries in the index")
    index_assoc = Param.Unsigned(64, "Associativity of the index")
    index_indexing_policy = Param.TaggedIndexingPolicy(
        TaggedSetAssociative(
            entry_size=1, assoc=Parent.index_assoc, size=Parent.index_entries
        ),
        "Indexing policy of the index",
    )
    index_replacement_policy = Param.BaseReplacementPolicy(
        LRURP(), "Replacement policy of the index"
    )

    def listenFromProbeRetiredInstructions(self, simObj):
        if not isinstance(simObj, SimObject):
            raise TypeError("argument must be of SimObject type")
        self.addEvent(
            HWPProbeEventRetiredInsts(self, simObj, "RetiredInstsPC")
        )


class FetchDirectedPrefetcher(BasePrefetcher):
    type = "FetchDirectedPrefetcher"
    cxx_class = "gem5::prefetch::FetchDirectedPrefetcher"
    cxx_header = "mem/cache/prefetch/fdp.hh"
    cxx_exports = [PyBindMethod("setCache")]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._cache = None

    def regProbeListeners(self):
        if self._cache:
            self.getCCObject().setCache(self._cache.getCCObject())
        super().regProbeListeners()

    def registerCache(self, simObj):
        if not isinstance(simObj, SimObject):
            raise TypeError("argument must be a SimObject type")
        self._cache = simObj

    cpu = Param.BaseCPU(Parent.any, "The CPU to train the predictor")

    latency = Param.Cycles(1, "Latency for generated prefetches")
    pfq_size = Param.Unsigned(64, "Maximum number of queued prefetches")
    tq_size = Param.Unsigned(64, "Maximum number of outstanding translations")

    mark_req_as_prefetch = Param.Bool(
        True,
        "Mark memory requests as prefetches. Allows different handlings of "
        "request. E.g. the Arm TLB drops prefetch requests on a miss.",
    )
    repeat_trigger_filter = Param.Bool(
        False, "Suppress repeated virtual line candidates after getPacket; clear on FetchSquash"
    )
    squash_prefetches = Param.Bool(
        True,
        "Squash the prefetch associated with a fetch target in case it gets "
        "removded fron the the FTQ (Fetch consumes it or a pipeline flush).",
    )
    cache_snoop = Param.Bool(
        True,
        "Snoop the icache (if present) and do not enqueue prefetches for "
        "blocks already in the cache.",
    )


class CallRegionPrefetcher(BasePrefetcher):
    """Two targets per exact call trigger; three shared cond footprints per function."""

    type = "CallRegionPrefetcher"
    cxx_class = "gem5::prefetch::CallRegionPrefetcher"
    cxx_header = "mem/cache/prefetch/call_region_prefetcher.hh"
    cxx_exports = [PyBindMethod("setCache")]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._cache = None

    def regProbeListeners(self):
        if self._cache:
            self.getCCObject().setCache(self._cache.getCCObject())
        super().regProbeListeners()

    def registerCache(self, simObj):
        if not isinstance(simObj, SimObject):
            raise TypeError("argument must be a SimObject type")
        self._cache = simObj

    cpu = Param.BaseCPU(Parent.any, "The CPU supplying FTQ and commit probes")
    fec_btb_owner = Param.BranchPredictor(
        NULL, "Branch predictor receiving CRFT FEC-BTB entries"
    )
    fec_btb_decoder = Param.InstDecoder(
        NULL, "Independent decoder used for CRFT-filled lines"
    )
    crft_enable = Param.Bool(True, "Enable CRFT lookup, training and issuance")
    physical_requests = Param.Bool(
        False, "Issue demand-mapped physical lines without MMU translation"
    )
    crft_sets = Param.Unsigned(512, "Sets in each CRFT context/function table")
    crft_assoc = Param.Unsigned(8, "Associativity of each CRFT context/function table")
    data_slots = Param.Unsigned(
        4, "Legacy field; fixed two target links and three cond footprints"
    )
    conditional_positions = Param.Unsigned(
        2, "Legacy field; footprints use fixed five-bit 64-byte line masks"
    )
    data_prefetch_limit = Param.Unsigned(
        2, "Maximum distinct call-footprint lines across both target links"
    )
    target_prefetch_limit = Param.Unsigned(
        2, "Maximum distinct cond-footprint lines across both target links"
    )
    request_budget = Param.Unsigned(
        4, "Maximum total CRFT requests per call invocation"
    )
    high_cost_cycles = Param.Unsigned(
        10, "Minimum decode-stall cycles for CRFT training"
    )
    estimated_service_latency = Param.Cycles(
        40, "Estimated instruction miss service latency for timely trigger selection"
    )
    latency = Param.Cycles(1, "Latency for generated prefetches")
    pfq_size = Param.Unsigned(64, "Maximum queued CRFT prefetches")
    tq_size = Param.Unsigned(64, "Maximum outstanding CRFT translations")
    mark_req_as_prefetch = Param.Bool(True, "Mark generated requests as prefetches")
    squash_prefetches = Param.Bool(True, "Squash requests on FTQ squash")
    cache_snoop = Param.Bool(True, "Avoid cache and MSHR duplicates")
    # Override inherited defaults; redeclaring Params shadows their C++ fields.
    on_miss = True
    on_data = False
    on_inst = True
    prefetch_on_access = False
    use_virtual_addresses = True


class PriorityDirectedPrefetcher(BasePrefetcher):
    type = "PriorityDirectedPrefetcher"
    cxx_class = "gem5::prefetch::PriorityDirectedPrefetcher"
    cxx_header = "mem/cache/prefetch/pdip.hh"
    cxx_exports = [PyBindMethod("setCache"), PyBindMethod("setFECCache"),
                   PyBindMethod("metadataControlRead"),
                   PyBindMethod("metadataControlWrite")]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._cache = None
        self._fec_cache = None
        self._pdip_mmio = None

    def regProbeListeners(self):
        if self._cache:
            self.getCCObject().setCache(self._cache.getCCObject())
        if self._fec_cache:
            self.getCCObject().setFECCache(self._fec_cache.getCCObject())
        super().regProbeListeners()

    def registerCache(self, simObj):
        if not isinstance(simObj, SimObject):
            raise TypeError("argument must be a SimObject type")
        self._cache = simObj

    def registerFECCache(self, simObj):
        if not isinstance(simObj, SimObject):
            raise TypeError("argument must be a SimObject type")
        self._fec_cache = simObj

    def registerMetadataControl(self, simObj):
        if not isinstance(simObj, SimObject):
            raise TypeError("argument must be a SimObject type")
        self._pdip_mmio = simObj

    enabled = Param.Bool(True, "Enable PDIP training and issuance")
    monitor_only = Param.Bool(
        False, "Collect FEC statistics without training or issuing PDIP requests"
    )
    cpu = Param.BaseCPU(Parent.any, "The O3 CPU supplying FTQ probes")
    table_sets = Param.Unsigned(512, "Number of predictor sets")
    table_assoc = Param.Unsigned(8, "Ways per predictor set")
    source_virtualization = Param.Bool(False, "Source-resident metadata in L2")
    e2dv_enabled = Param.Bool(
        False,
        "Use E2DV S/W mapping for source-virtualized shared-base PDIP",
    )
    e2dv_sets = Param.Unsigned(
        256, "E2DV logical PDIP set count; must divide physical L2 sets",
    )
    e2dv_ways = Param.Unsigned(
        16, "E2DV logical PDIP entries per set; six entries per Super-Line",
    )
    e2dv_shared_tail = Param.Bool(
        False, "Share incomplete E2DV Super-Lines across logical sets",
    )
    e2dv_mapping = Param.String(
        "stride", "E2DV physical placement: stride or bit-reverse; "
        "bit-reverse permits runtime S/W switching without moving records",
    )
    e2dv_lazy_claim = Param.Bool(
        False, "Claim bit-reverse backing lines on first write; preserve old ordinary hits",
    )
    local_entries = Param.Unsigned(
        512, "Virtualized local entries; 0 selects direct L2 without a local table"
    )
    local_assoc = Param.Unsigned(8, "Virtualized local associativity")
    backing_size = Param.MemorySize("44KiB", "Initial L2 metadata reservation")
    tag_bits = Param.Unsigned(10, "Stored trigger tag bits")
    use_trigger_position = Param.Bool(
        False,
        "Distinguish branches by their byte position within a 64-byte line",
    )
    pdip_key_mode = Param.String(
        "unified-trigger",
        "PDIP table key: baseline or unified-trigger. Unified-trigger queries "
        "the inserted FTQ key; training uses the FTQ or selected event key.",
    )
    event_trigger_training = Param.Bool(
        False,
        "Train ordinary PDIP on an applied redirect or last committed taken "
        "branch; lookup still uses the current FTQ address. False retains "
        "the historical unified-trigger training semantics.",
    )
    target_address_bits = Param.Unsigned(
        34, "Fixed signed source-to-target cache-line displacement width"
    )
    targets_per_entry = Param.Unsigned(2, "Maximum virtual targets")
    buffered_trigger_training = Param.Bool(
        False,
        "Select committed trigger events by their timestamp relative to each "
        "miss refill; PHR modes buffer signatures generated on calls",
    )
    buffered_trigger_entries = Param.Unsigned(
        6, "Number of committed redirect or call-signature events retained"
    )
    buffered_trigger_queue_margin = Param.Cycles(
        10, "PQ allowance added to each miss's measured miss-to-refill latency"
    )
    target_mask_bits = Param.Unsigned(4, "Contiguous lines per target")
    source_relative_target_encoding = Param.Bool(
        False,
        "Use variable-width signed line-displacement payload packing; default uses fixed signed 34-bit displacement",
    )
    target_encoding_payload_bits = Param.Unsigned(
        60, "Fixed destination payload bits for source-relative virtual PDIP targets"
    )
    shared_base_target_encoding = Param.Bool(
        False,
        "Use a shared target base and signed slot offsets within the existing encoded row, no confidence or extra width/index fields; requires source_relative_target_encoding",
    )
    target_encoding_confidence_bits = Param.Unsigned(
        0, "Encoded-target confidence bits; fixed delta34 has no confidence field"
    )
    target_encoding_usefulness_feedback = Param.Bool(
        False, "Update encoded target confidence from runtime outcomes"
    )
    target_encoding_issue_all = Param.Bool(
        False, "Issue every stored encoded target without confidence gating"
    )
    overflow_extra_entries = Param.Unsigned(
        0, "L1 entries for sampled signed-displacement HBE overflow targets; max 64"
    )
    overflow_extra_policy = Param.String(
        "original", "Extra replacement: original LRU or useful2 acceptance-only LRU"
    )
    row_replacement = Param.String(
        "nru",
        "PDIP row replacement: max-confidence, max-confidence-coverage, sum-confidence, or nru",
    )
    call_cond_monitor = Param.Bool(False, "Observe call first-taken conditional alt-path misses")
    phr_stability_db = Param.String(
        "", "Observation-only three-mode PHR/FEC stability SQLite database"
    )
    phr_call_history_length = Param.Unsigned(7, "DJOLT FIFO_RETCNT call history length")
    phr_cond_history_length = Param.Unsigned(16, "Conditional PC+direction path length")
    pdip_debug_db = Param.String(
        "", "SQLite database for full PDIP lifecycle debug tracing"
    )
    pdip_debug_mode = Param.String(
        "full", "PDIP SQLite schema mode: full, branch-events, or sampled-pairs; "
        "sampled-pairs requires buffered monitor-only and records fixed-probability "
        "VA pairs without predictor updates or PDIP requests"
    )
    pgo_enabled = Param.Bool(False, "Counter-only max-table PGO profiling")
    pgo_sample_sets = Param.Unsigned(64, "Stratified sampled L2 physical sets")
    pgo_sample_seed = Param.Unsigned(1, "Fixed PGO sample selection seed")
    pgo_candidate_bytes = VectorParam.Unsigned(
        [size * 1024 for size in (4, 8, 16, 24, 32, 40, 80) for _ in (4, 8, 16)],
        "Candidate backing reservations in bytes")
    pgo_candidate_ways = VectorParam.Unsigned(
        [way for _ in (4, 8, 16, 24, 32, 40, 80) for way in (4, 8, 16)],
        "Candidate logical associativity, paired with candidate_bytes")
    training_probability = Param.Percent(25, "Probability of learning a target")
    min_free_mshrs = Param.Unsigned(2, "MSHRs reserved for demand fetches")
    high_cost_cycles = Param.Unsigned(
        10, "Decode-starvation cycles exceeded by a high-cost FEC miss"
    )
    fec_promotion_denominator = Param.Unsigned(
        32, "Promote one out of this many retired FEC lines in the FEC cache"
    )
    require_backend_stall = Param.Bool(
        True, "Require an IQ-empty observation to train from a high-cost FEC"
    )
    ignore_returns = Param.Bool(True, "Do not learn return-like triggers")
    latency = Param.Cycles(1, "Latency for generated prefetches")
    pfq_size = Param.Unsigned(64, "Maximum queued prefetches")
    tq_size = Param.Unsigned(64, "Maximum outstanding translations")
    mark_req_as_prefetch = Param.Bool(True, "Mark requests as prefetches")
    repeat_trigger_filter = Param.Bool(
        False, "Suppress repeated FTQ lookup lines after getPacket; clear on FetchSquash"
    )
    squash_prefetches = Param.Bool(True, "Cancel requests from squashed FTQs")
    cache_snoop = Param.Bool(True, "Avoid cache and miss-queue duplicates")


class PdipMetadataControl(BasicPioDevice):
    type = "PdipMetadataControl"
    cxx_class = "gem5::prefetch::PdipMetadataControl"
    cxx_header = "mem/cache/prefetch/pdip_metadata_control.hh"
    pdip = Param.PriorityDirectedPrefetcher(
        "PDIP instance controlled by this MMIO block"
    )
    pio_size = Param.Addr(0x1000, "PDIP control register range")


class UtilityDirectedPrefetcher(FetchDirectedPrefetcher):
    type = "UtilityDirectedPrefetcher"
    cxx_class = "gem5::prefetch::UtilityDirectedPrefetcher"
    cxx_header = "mem/cache/prefetch/udp.hh"

    confidence_threshold = Param.Unsigned(
        15, "UDP enters its useful-set-only mode when the score exceeds this"
    )
    seniority_entries = Param.Unsigned(
        128, "Bounded UDP Seniority-FTQ entries"
    )
    bloom1_bits = Param.Unsigned(16 * 1024, "One-line UDP Bloom filter bits")
    bloom2_bits = Param.Unsigned(1024, "Two-line UDP Bloom filter bits")
    bloom4_bits = Param.Unsigned(1024, "Four-line UDP Bloom filter bits")
    bloom_hashes = Param.Unsigned(6, "UDP Bloom-filter hash functions")
    bloom1_entries = Param.Unsigned(4000, "One-line Bloom filter clear point")
    bloom2_entries = Param.Unsigned(1000, "Two-line Bloom filter clear point")
    bloom4_entries = Param.Unsigned(1000, "Four-line Bloom filter clear point")
    bloom_clear_unuseful_ratio = Param.Float(
        0.75, "Clear a full UDP Bloom filter above this unused ratio"
    )
    bloom_clear_period = Param.Cycles(
        10000, "UDP unused-prefetch accounting period"
    )
    on_data = Param.Bool(False, "UDP only observes L1I accesses")
    on_inst = Param.Bool(True, "UDP observes L1I accesses")
    prefetch_on_access = Param.Bool(True, "Keep L1I cache probe registration")
    use_virtual_addresses = Param.Bool(True, "UDP useful-set keys FDIP virtual lines")


class UtilityFetchTargetQueuePrefetcher(FetchDirectedPrefetcher):
    type = "UtilityFetchTargetQueuePrefetcher"
    cxx_class = "gem5::prefetch::UtilityFetchTargetQueuePrefetcher"
    cxx_header = "mem/cache/prefetch/uftq.hh"

    policy = Param.String(
        "aur_atr", "UFTQ policy: aur, atr, or aur_atr (paper default)"
    )
    initial_depth = Param.Unsigned(32, "Initial effective FTQ depth")
    min_depth = Param.Unsigned(1, "Minimum effective FTQ depth")
    max_depth = Param.Unsigned(
        64, "Maximum effective FTQ depth, bounded by CPU numFTQEntries"
    )
    depth_step = Param.Unsigned(1, "Depth adjustment per feedback window")
    measurement_period = Param.Unsigned(
        1000, "Prefetches per UFTQ AUR/ATR feedback window"
    )
    aur_target = Param.Float(
        0.65, "Target useful/(useful + unused) prefetch ratio"
    )
    atr_target = Param.Float(
        0.75, "Target timely/(timely + late) prefetch ratio"
    )
    on_data = Param.Bool(False, "UFTQ observes only L1I accesses")
    on_inst = Param.Bool(True, "UFTQ observes L1I accesses")
    prefetch_on_access = Param.Bool(True, "UFTQ requires L1I hit feedback")


class UtilityDirectedFetchTargetQueuePrefetcher(UtilityDirectedPrefetcher):
    type = "UtilityDirectedFetchTargetQueuePrefetcher"
    cxx_class = "gem5::prefetch::UtilityDirectedFetchTargetQueuePrefetcher"
    cxx_header = "mem/cache/prefetch/uftq.hh"

    policy = Param.String(
        "aur_atr", "UFTQ policy: aur, atr, or aur_atr (paper default)"
    )
    initial_depth = Param.Unsigned(32, "Initial effective FTQ depth")
    min_depth = Param.Unsigned(1, "Minimum effective FTQ depth")
    max_depth = Param.Unsigned(
        64, "Maximum effective FTQ depth, bounded by CPU numFTQEntries"
    )
    depth_step = Param.Unsigned(1, "Depth adjustment per feedback window")
    measurement_period = Param.Unsigned(
        1000, "Prefetches per UFTQ AUR/ATR feedback window"
    )
    aur_target = Param.Float(
        0.65, "Target useful/(useful + unused) prefetch ratio"
    )
    atr_target = Param.Float(
        0.75, "Target timely/(timely + late) prefetch ratio"
    )


class EntanglingPrefetcher(BasePrefetcher):
    type = "EntanglingPrefetcher"
    cxx_class = "gem5::prefetch::EntanglingPrefetcher"
    cxx_header = "mem/cache/prefetch/eip.hh"

    enabled = Param.Bool(True, "Enable EIP training and issuance")
    cpu = Param.BaseCPU(Parent.any, "The O3 CPU supplying commit probes")
    table_entries = Param.Unsigned(4096, "Number of EIP source entries")
    table_assoc = Param.Unsigned(16, "EIP source table associativity")
    history_entries = Param.Unsigned(40, "History buffer entries")
    max_basic_block_size = Param.Unsigned(
        63, "Maximum cache lines following an EIP basic-block head"
    )
    destinations_per_entry = Param.Unsigned(
        4, "Physical-address compressed destination formats per source"
    )
    confidence_bits = Param.Unsigned(2, "Destination confidence counter bits")
    merge_distance = Param.Unsigned(
        6, "Recent History entries examined for basic-block merging"
    )
    prefetch_queue_size = Param.Unsigned(32, "Maximum EIP prefetch queue size")
    latency = Param.Cycles(1, "Latency for generated prefetches")
    cache_snoop = Param.Bool(True, "Avoid cache and miss-queue duplicates")
    use_virtual_addresses = Param.Bool(False, "EIP uses physical addresses")
    on_inst = Param.Bool(True, "Observe instruction accesses")
    prefetch_on_access = Param.Bool(True, "Observe every instruction access")


class DistantJoltPrefetcher(BasePrefetcher):
    type = "DistantJoltPrefetcher"
    cxx_class = "gem5::prefetch::DistantJoltPrefetcher"
    cxx_header = "mem/cache/prefetch/d_jolt.hh"

    cpu = Param.BaseCPU(Parent.any, "The O3 CPU supplying fetched branches")
    short_history_length = Param.Unsigned(4, "D-JOLT short FIFO_RETCNT history")
    long_history_length = Param.Unsigned(7, "D-JOLT long FIFO_RETCNT history")
    short_distance = Param.Unsigned(4, "D-JOLT short signature distance")
    long_distance = Param.Unsigned(15, "D-JOLT long signature distance")
    short_table_sets = Param.Unsigned(
        1024, "D-JOLT Table I short miss-table sets"
    )
    long_table_sets = Param.Unsigned(
        2048, "D-JOLT Table I long miss-table sets"
    )
    extra_table_sets = Param.Unsigned(256, "D-JOLT shared extra-table sets")
    table_assoc = Param.Unsigned(4, "D-JOLT miss-table associativity")
    prefetch_queue_size = Param.Unsigned(32, "D-JOLT request queue size")
    latency = Param.Cycles(1, "D-JOLT prefetch request latency")
    cache_snoop = Param.Bool(True, "Avoid D-JOLT cache and MSHR duplicates")
    on_data = Param.Bool(False, "D-JOLT only observes instruction accesses")
    on_inst = Param.Bool(True, "D-JOLT observes instruction accesses")
    prefetch_on_access = Param.Bool(True, "D-JOLT observes all L1I accesses")
    use_virtual_addresses = Param.Bool(False, "D-JOLT miss addresses use PA")


add_citation(
    DistantJoltPrefetcher,
    """@inproceedings{nakamura2022djolt,
  author    = {Tomoki Nakamura and Toru Koizumi and Yuya Degawa and
               Hidetsugu Irie and Shuichi Sakai and Ryota Shioya},
  title     = {{D-JOLT}: Distant Jolt Prefetcher},
  booktitle = {IEEE International Symposium on Performance Analysis of Systems
               and Software},
  year      = {2022}
}
""",
)


add_citation(
    FetchDirectedPrefetcher,
    """@inproceedings{10.1145/3613424.3614258,
  author    = {Schall, David and
               Sandberg, Andreas and
               Grot, Boris},
  title     = {Warming Up a Cold Front-End with Ignite},
  year      = {2023},
  publisher = {Association for Computing Machinery},
  address   = {Toronto, ON, Canada},
  doi       = {10.1145/3613424.3614258},
  booktitle = {Proceedings of the 56th Annual IEEE/ACM International Symposium on Microarchitecture (MICRO '23)},
  series    = {MICRO'23}
}
""",
)
