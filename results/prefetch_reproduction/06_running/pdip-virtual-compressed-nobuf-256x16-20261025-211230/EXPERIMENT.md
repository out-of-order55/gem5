# Compressed event-trigger PDIP, no buffer, 256x16 backing

## Identity and timing
- Experiment ID: pdip-virtual-compressed-nobuf-256x16-20261025-211230
- Status: planned; build, ASan/UBSan and FS smoke passed; formal awaits user launch.
- Purpose: 按用户最新要求使用压缩地址，恢复40KiB backing的256×16真实容量。
- Hypothesis or question: 压缩event-trigger、buffer关闭时，4096项backing的行为和性能如何？
- Start time (ISO 8601 with timezone): 2026-10-25T21:17:18.510222+08:00 (preparation; actual formal launch recorded by wrapper)
- End time (ISO 8601 with timezone): formal not started
- Replacement experiment, if rejected: none; unused rawva-256x16-20261025-210227 preparation abandoned after user selected compression; no simulation was launched there.

## Source and binary
- Repository branch: pdip
- Source commit: 30dc3a78d671c9bde0c2de12426ab5a1f563b189; dirty production dependencies preserved in source-evidence; this is not a clean-HEAD build.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230/binary/gem5.fast
- Binary SHA256: 948d7f09067b53d25b3684315b6121058d9d883980e6f76f195c61de6cc10aeb
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py; FDIP+PDIP; local512/8; backing40960B/10B=4096 records,256sets×16ways; all three L2 LRURP1MiB16way. Encoding on,event on,buffer off,feedback off,repeat filter off,ignore Return; 25% training; BTB8192,L2TLB1536/8,PTW32KiB unchanged. virtual_targets=false is the raw-mode parameter; encoding internally enables virtual address decoding/translation.

## Scope and launch
- Workload/SimPoint list: verilator:SP0, kafka.final:SP2, benchbase-tpcc2.no_security_features:SP2, tomcat.dacapo-new:SP1, benchbase-ycsb:SP3, benchbase-twitter:SP3, benchbase-voter:SP3, benchbase-smallbank:SP1, benchbase-tatp:SP0, benchbase-sibench:SP0, benchbase-noop:SP0; one virtual-pdip arm,11 tasks
- Warmup instructions: 10000000 per formal task
- Measurement instructions: 100000000 per formal task, configured core1 last ROI
- Per-workload timeout: 24000 seconds; wrapper28800 seconds
- Concurrency: 16 default/cap; eleven tasks actually available
- Launch command: bash /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230 --expected-runs 11 --jobs 16 --wall-timeout 28800 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230/runtime/run_pdip_virtual_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230 --jobs 16

## Statistics to validate
| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| ipc,numCycles,thread_0.numInsts | board.processor.cores1.core | final ROI | work and performance | 100M within100; IPC=insts/cycles |
| logicalRecordBits,serializedRecordBytes,capacityRecords,reservedBytes | all3 board.cache_hierarchy.l2cachesN.pdipMetadata | final stats | real compressed geometry | 78logical,10B,4096rows,40960B; fixture exercises all4096 slots |
| reads,hits,misses,writes,bytes | board.cache_hierarchy.l2caches1.pdipMetadata | final stats | record traffic | reads=hits+misses;bytes=10*(reads+writes) |
| directResponses,directHits,directMisses,directIssued,directSquashed,directContextChanged | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.virtualMetadata | final stats | direct lookup without local install | responses=hits+misses;hits=issued+squashed+contextChanged |
| retryAtReset,retryEnqueued,retryDequeued,retryAtDump | same PDIP.virtualMetadata | final stats | deferred updates | reset+enqueued=dequeued+dump |
| accepted,timelyUseful,lateUseful,unused,otherClosed,unknown,pending | target core1 PDIP and MultiPrefetcher.prefetchMetricsV2 | final stats | accepted lifecycle | accepted=sum six outcomes |
| trainingEvents,targetAddressOverflows,targetEncodingVictimEvictions | target core1 PDIP | final stats | training,unrepresentable targets,packing victims | training>0 in smoke; overflow is explicit rejection,never truncation; report counts |
| bufferedTriggerObserved,bufferedTriggerSelected,targetEncodingConfidenceIncrements,Decrements,Invalidations | target core1 PDIP | final stats | disabled paths | zero; actual all3 PDIP config flags verified |

### Smoke validation
- Smoke command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230/runtime/pdip_virtual_only_matrix.py smoke --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230
- Expected completion marker: end of short instruction test
- Expected values, bounds, or closure relations: TPCC2SP2 bounded1M instruction correctness test; all3 PDIP/L2 controls and geometry; metadata/direct/retry/prefetch closures; writes,hits,directPackets,trainingEvents>0; buffer and feedback counters0. Smoke log named smoke.log to exclude wrapper formal scanning.
- Smoke result and evidence: build passed validation/build.log; ASan/UBSan record fixture169roundtrips,160rejects,4096slots,512crossings,6feedback checks passed; includes restored tag/NRU and high-half source VA recovery; FS smoke result will be validation/lru-smoke.json.

## Formal acceptance gate
- Required completion marker for every workload: exactly one end of SimPoint interval; exit0,no timeout,11/11
- Required nonempty files: gem5.log,stats.txt,config.json,command.json,exit.json for all manifest runs
- Required database integrity checks: DB disabled; any unexpected SQLite must pass integrity_check
- Required residual-process check: no wrapper/runner/gem5 process belonging to this experiment
- Required completed/total count: 11/11 with frozen hashes,actual config,closure validation before aggregate

## Analysis and outputs
- Completion-check command: bash util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230 --follow
- Analysis/CSV command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230/runtime/pdip_virtual_only_matrix.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230
- Figure command: same analyzer emits PNG/PDF after full acceptance
- Expected per-workload tables/figures: analysis/performance.csv,metadata.csv,archived-comparison.csv,validation.json,IPC.png/pdf,archived-comparison.png/pdf,three-arm-normalized.png/pdf
- Normalization and GeoMean rule: only after11/11; IPC ratios use11-point GeoMean,raw counts sum; archived comparison descriptive only
- Known limitations and unknown_or_overlap cases: existing XOR encoding D=(sourceVA>>6)^(targetVA>>6),shared width w,capacity=min(4,floor(60/(w+4+2))); differs from raw fixed2 targets. Payload has no full target VA and no truncated address. Logical78bits=valid1+tag10+NRU1+width6+payload60; serialized80bits replace implicit valid with3bit count. Full source/context key and valid are existing directory side arrays,not included in40KiB data reservation; do not claim total hardware storage40KiB. Host record envelope remains20B for legacy raw transport,encoded cache storage and bytes are10B. Archived ordinary PDIP raw VA/PTWoff and binary differ; no isolated causality claim. Lookup-only hits issue directly without local install; training restore remains separate.

## Final result
- Final status: formal not started
- Completed/total: 0/11 formal
- Failed or retried workloads: none formal
- Evidence links: validation/,source-evidence/,manifest.json,baseline-reference/
- Interpretation: correctness and launch readiness only; no new performance result
- Causal/performance claims and limits: old20B/2048row results do not represent this repaired compressed configuration; old results preserved as historical evidence.

## Validated preparation
- Build: /usr/bin/python3 /usr/bin/scons build/X86/gem5.fast -j16 PYTHON_CONFIG=/usr/bin/python3.12-config; passed; validation/build.log.
- Record: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_metadata_record.py --cxx /usr/bin/g++ --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230/validation/record-tests; ASan/UBSan passed169roundtrips/160rejects/4096slots/512crossings/6feedback checks.
- Direct callback: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_direct_lookup.py --cxx /usr/bin/g++ --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230/validation/direct-tests; passed retired FTQ,no local refetch,squash/context cancellation,local hit cases.
- Restore: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_restore_repair.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-compressed-nobuf-256x16-20261025-211230/validation/restore-tests;29cases passed including lookup-only no-install,merged lookup/training,retries and dirty write bypass.
- FS smoke: 1000002instructions,reads169871=hits1513+misses168358,writes208,bytes1700790=10*(reads+writes);10B,4096slots;directPackets226,directFills125,trainingEvents1069;buffer and feedback0. All3 configuration objects,geometry and metadata/direct/retry/prefetch closure checks passed.
- Compression observations: targetAddressOverflows=67 explicit rejections and targetEncodingVictimEvictions=47 packing evictions. These are bounded smoke observations,not formal performance metrics.
- Source change: unpack restores tag and NRU for encoded records; existing compressed data format unchanged. source-evidence/task-only.patch isolates this task from preexisting dirty dependencies.
- Formal completion:0/11; no formal wrapper,runner or gem5 child launched by the agent.

Commit boundary: production pdip_virtual.cc is a preexisting staged-new file absent from HEAD. This task preserves that work uncommitted and records the verified two-line fix in source-evidence/task-only.patch. The task commit includes the patch, profile, validation changes and preparation evidence. Frozen source snapshot is required to reproduce the dirty build.
