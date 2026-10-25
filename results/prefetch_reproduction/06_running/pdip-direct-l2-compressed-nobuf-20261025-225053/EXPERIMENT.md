# Direct L2 PDIP, zero local entries, compressed targets, buffer off

## Identity and timing
- Experiment ID: pdip-direct-l2-compressed-nobuf-20261025-225053
- Status: smoke; formal not started; agent launch explicitly authorized by user after readiness gates.
- Purpose: 建立无本地表的直接L2虚拟化起点，再讨论层级表及buf收益。
- Hypothesis or question: 所有lookup经过L2、训练采用L2读改写后，覆盖、及时性与前端停顿如何变化？
- Start time (ISO 8601 with timezone): 2026-10-25T23:15:01.119212+08:00 (preparation; formal launch recorded by wrapper)
- End time (ISO 8601 with timezone): formal not started
- Replacement experiment, if rejected: none; prior hierarchical preparation remains distinct and unchanged.

## Source and binary
- Repository branch: pdip
- Source commit: e5d348706dc5823765e49590d6cafb9f0cfacc10; existing dirty production dependencies preserved; not a clean-HEAD build.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/binary/gem5.fast
- Binary SHA256: 3b202a4ed46e058553905574f3b0e58da1613a7188633eea871d2d07dea58538
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py. FDIP+PDIP; source_virtualization=true,local_entries=0,local_assoc=8; actual table vector has0sets and no resident ways. L2 backing40960B/10B=4096rows=256x16; all3 L2 LRURP1MiB16way. Compressed XOR60bit payload/2bit confidence,event on,buffer/feedback/repeat off,ignore Return; configured25% training and existing saturated-target refresh rule retained by sampling after L2 read. BTB8192,L2TLB1536/8,PTW32KiB unchanged. Raw virtual_targets=false; encoding internally enables VA decoding/translation.

## Scope and launch
- Workload/SimPoint list: verilator:SP0, kafka.final:SP2, benchbase-tpcc2.no_security_features:SP2, tomcat.dacapo-new:SP1, benchbase-ycsb:SP3, benchbase-twitter:SP3, benchbase-voter:SP3, benchbase-smallbank:SP1, benchbase-tatp:SP0, benchbase-sibench:SP0, benchbase-noop:SP0; one direct virtual-pdip arm,11 tasks
- Warmup instructions: 10000000 per formal task
- Measurement instructions: 100000000 per formal task; core1 last complete ROI
- Per-workload timeout: 24000seconds; wrapper28800seconds
- Concurrency: 16 default/cap;11 tasks available
- Launch command: bash /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053 --expected-runs 11 --jobs 16 --wall-timeout 28800 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/runtime/run_pdip_virtual_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053 --jobs 16

## Statistics to validate
| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| tableEntryCapacityAtDump,tableEntriesResidentAtDump | all3 L1I PDIP objects | final stats | actual local row storage | both0;table vector physically empty |
| localReplacements,dirtyEvictions,negativeHits,writebackBypasses | all3 PDIP.virtualMetadata | final stats | forbidden local state/lookup shortcuts | all0 |
| predictorHits,directIssued | all3 PDIP | final stats | successful issue-entry calls | predictorHits=directIssued |
| dequeued,directPackets | all3 PDIP.prefetchMetricsV2 and virtualMetadata | final stats | packets originate at L2 lookup callbacks | dequeued=directPackets |
| logicalRecordBits,serializedRecordBytes,capacityRecords,reservedBytes | all3 L2.pdipMetadata | final stats | real compressed backing |78logical,10B,4096rows,40960B |
| reads,hits,misses,writes,bytes | core1 L2.pdipMetadata | final stats | L2 transactions including training RMW | reads=hits+misses;bytes=10*(reads+writes);writes,hits>0 in smoke |
| directResponses,directHits,directMisses,directSquashed,directContextChanged | core1 PDIP.virtualMetadata | final stats | asynchronous lookup outcomes | responses=hits+misses;hits=issued+squashed+contextChanged |
| retryAtReset,retryEnqueued,retryDequeued,retryAtDump | core1 PDIP.virtualMetadata | final stats | backpressured training callbacks | reset+enqueued=dequeued+dump |
| accepted,timelyUseful,lateUseful,unused,otherClosed,unknown,pending | core1 PDIP and MultiPrefetcher.prefetchMetricsV2 | final stats | cache-owned lifecycle | accepted=sum six outcomes |
| trainingEvents,targetAddressOverflows,targetEncodingVictimEvictions | core1 PDIP | final stats | real updates and compression losses | training>0 in smoke;explicit overflow rejection,never truncate |
| ipc,numCycles,thread_0.numInsts | board.processor.cores1.core | last ROI | target work/performance |100M within100;IPC=insts/cycles |

### Smoke validation
- Smoke command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/runtime/pdip_virtual_only_matrix.py smoke --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053
- Expected completion marker: end of short instruction test
- Expected values, bounds, or closure relations: TPCC2SP2 bounded1M instruction correctness only; all3 zero local geometry and prohibited cache counters0;predictorHits=directIssued;dequeued=directPackets;metadata/direct/retry/prefetch closure;hits,writes,directPackets,trainingEvents>0;buffer/feedback0. Same binary hierarchical512-row1M regression also required.
- Smoke result and evidence: build passed validation/build.log; ASan/UBSan record169roundtrips/160rejects/4096slots/512crossings;direct callback6cases;restore35cases including6direct-L2 read/update/backpressure tests. Direct-L2 and same-binary hierarchical FS smokes both passed.

## Formal acceptance gate
- Required completion marker for every workload: exactly one end of SimPoint interval;exit0,no timeout;11/11
- Required nonempty files: gem5.log,stats.txt,config.json,command.json,exit.json for every manifest run
- Required database integrity checks: DB disabled;unexpected SQLite must pass integrity_check
- Required residual-process check: no wrapper/runner/gem5 process belonging to this experiment
- Required completed/total count:11/11 with frozen inputs,actual config,zero local and lifecycle checks before any aggregate

## Analysis and outputs
- Completion-check command: bash util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053 --follow
- Analysis/CSV command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/runtime/pdip_virtual_only_matrix.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053
- Figure command: same analyzer emits PNG/PDF after full acceptance
- Expected per-workload tables/figures: analysis/performance.csv,metadata.csv,archived-comparison.csv,validation.json,IPC.png/pdf,three-arm-normalized.png/pdf,archived-comparison.png/pdf
- Normalization and GeoMean rule:11/11 only;IPC ratios use11-point GeoMean;raw counts sum;archived comparison descriptive
- Known limitations and unknown_or_overlap cases: compression remains enabled per user earlier requirement;this step isolates local table removal,not a no-encoding capacity study. A single transient training row exists only inside one completed L2 read callback,never searchable by later lookup. Same-key read/update operations merge while in flight;subsequent reads wait for pending write then really access L2. Bounded request/write queues are transport state,not resident caches;immutable retry callbacks are simulator replay storage. Negative cache and writeback lookup bypass disabled in direct mode. L2 internal timing/port model unchanged;not ordinary packet/crossbar traversal. Source/context directory not included in40KiB data budget. Existing debug per-FEC sampled/trained flags describe immediate submission;actual asynchronous updates use trainingEvents;DB remains disabled. Archived binary/PTW/raw-target differences prohibit isolated causal comparison.

## Final result
- Final status: formal not started
- Completed/total:0/11 formal
- Failed or retried workloads:none formal
- Evidence links:validation/,source-evidence/,manifest.json,baseline-reference/
- Interpretation:implementation and correctness readiness only;no performance measurement
- Causal/performance claims and limits:previous off/off had512local rows;cannot relabel it direct-L2 baseline.

Hierarchical regression smoke command: `M5_PATH=/data1/GB/gem5 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/binary/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/validation/hierarchical-smoke /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/configuration/svr-simpoint-run-x86.py --workload benchbase-tpcc --sid 2 --kernel /data2/cpu_workload/gem5/server_workload/kernel/amd64-java/kernel --disk /data2/cpu_workload/gem5/server_workload/disk/amd64-java/disk.img --checkpoint-dir /data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64-java --simpoint-dir /data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64-java --pdip-table-sets 512 --pdip-table-assoc 8 --pdip-training-probability 25 --pdip-buffered-trigger-entries 6 --pdip-target-encoding-payload-bits 60 --pdip-target-encoding-confidence-bits 2 --pdip-key-mode unified-trigger --ptw-cache-size 32KiB --l2-tlb-entries 1536 --l2-tlb-latency 8 --btb-entries 8192 --l2-rp lru --pdip --pdip-source-virtualization --pdip-backing-size 40KiB --pdip-mmio-base 0x100000000000 --no-pdip-target-encoding-usefulness-feedback --pdip-local-entries 512 --pdip-local-assoc 8 --pdip-event-trigger-training --pdip-source-relative-target-encoding --test-insts 1000000 > /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-direct-l2-compressed-nobuf-20261025-225053/validation/hierarchical-smoke/smoke.log 2>&1` (600second timeout).

## Validated preparation and explicit launch authorization
- User authorization: “我目前允许你直接运行10M+100M 你可以测试完成后直接运行”. This explicitly overrides the earlier user-provided requirement that the user start the wrapper. Scope remains the existing11fixed points,direct-L2 only,10M+100M,jobs16,timeout24000/28800.
- Build and ASan/UBSan record/direct/35restore cases passed. Direct-L2 TPCC2SP2 smoke completed1000006instructions; all3local capacities/resident rows0;localReplacements/dirtyEvictions/negativeHits/writebackBypasses0;predictorHits=directIssued;dequeued=directPackets.
- Target core1:reads823471=hits60948+misses762523,writes1126,bytes8245970=10*(reads+writes);directIssued84806,directPackets7789,directFills3448;training1155;retry28enqueued=28dequeued;metadata/direct/retry/prefetch closures passed.
- Same-binary hierarchical512-row TPCC2SP2 smoke passed1000002instructions; restores prior behavior(reads169871,hits1513,writes208,directPackets226,fills125). These are correctness checks,not formal performance comparisons.
- Commit boundary: production source depends on preexisting staged/unstaged virtualization work. Task-only source delta is preserved in source-evidence/task-only.patch and complete dirty source in source-evidence/source-snapshot. Commit only intended task evidence and validation changes; leave unrelated staged source untouched.
