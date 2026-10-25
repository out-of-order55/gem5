# Virtual PDIP raw VA / event trigger; buffer and encoding disabled

## Identity and timing
- Experiment ID: pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034
- Status: planned; ready for user launch; formal not started
- Purpose: Measure virtualization with buffered trigger and source-relative target encoding disabled.
- Hypothesis or question: How do IPC, accuracy and timeliness change under raw-VA event-trigger virtualization at fixed40KiB L2 reservation?
- Start time (ISO 8601 with timezone): 2026-10-25T12:57:11.558458+08:00 (preparation; actual launch recorded by wrapper)
- End time (ISO 8601 with timezone): pending user launch and completion
- Replacement experiment, if rejected: none

## Source and binary
- Repository branch: pdip
- Source commit: bc2eeab7c55993e884519b14cad00a7abdeadd26; existing dirty dependencies preserved in source-evidence/worktree.patch and current-source-hashes.json
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034/binary/gem5.fast
- Binary SHA256: 9e407ce025c39ffdd8c10347353fb7dc408b04abff8ef53b6ccbe87b5e5d9063
- Configuration file and relevant parameters: frozen configuration; LRU1MiB/16way/64B, local512/8, backing40KiB; buffered_trigger_training=false, source_relative_target_encoding=false, event_trigger_training=true, virtual_targets=true; two full64-bit VA targets with4 mask and2 confidence bits; feedback off; BTB8192, L2TLB1536/8cycles, PTW32KiB, training25%, ignore_returns=true. FDIP stays enabled.

## Scope and launch
- Workload/SimPoint list: verilator:SP0, kafka.final:SP2, benchbase-tpcc2.no_security_features:SP2, tomcat.dacapo-new:SP1, benchbase-ycsb:SP3, benchbase-twitter:SP3, benchbase-voter:SP3, benchbase-smallbank:SP1, benchbase-tatp:SP0, benchbase-sibench:SP0, benchbase-noop:SP0; virtual-pdip only,11 tasks
- Warmup instructions: 10000000 per task
- Measurement instructions: 100000000 per task, core1 last complete ROI
- Per-workload timeout: 24000 seconds; wrapper28800 seconds
- Concurrency: 11
- Launch command: bash /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034 --expected-runs 11 --jobs 11 --wall-timeout 28800 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034/runtime/run_pdip_virtual_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034 --jobs 11

## Statistics to validate
| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| ipc,numCycles,thread_0.numInsts | board.processor.cores1.core | last complete ROI | performance and work | 100M within100; IPC=insts/cycles |
| reads,hits,misses,writes,bytes | board.cache_hierarchy.l2caches1.pdipMetadata | last complete ROI | actual record accesses and bytes | reads=hits+misses;bytes=20*(reads+writes) |
| logicalRecordBits,serializedRecordBytes,capacityRecords,reservedBytes | board.cache_hierarchy.l2caches1.pdipMetadata | last complete ROI | configured raw row geometry | 152bits,20B,2048rows,40960B |
| accepted,timelyUseful,lateUseful,unused,otherClosed,unknown,pending | core1 L1I MultiPrefetcher and PDIP prefether owner | last complete ROI | prefetch outcomes | accepted=sum six outcomes; accuracy=(timely+late)/accepted; timely=timely/(timely+late) |
| directResponses,directHits,directMisses,directIssued,directSquashed,directContextChanged | core1 PDIP.virtualMetadata | last complete ROI | backing lookup outcomes | responses=hits+misses;hits=issued+squashed+contextChanged |
| retryAtReset,retryEnqueued,retryDequeued,retryAtDump | core1 PDIP.virtualMetadata | last complete ROI | training retry lifecycle | reset+enqueued=dequeued+dump |
| bufferedTriggerSelected,targetEncodingVictimEvictions | core1 PDIP | last complete ROI | disabled paths | zero; trainingEvents positive in smoke |

### Smoke validation
- Smoke command: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034/binary/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034/validation/raw-smoke /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034/configuration/svr-simpoint-run-x86.py --workload benchbase-tpcc --sid 2 --kernel /data2/cpu_workload/gem5/server_workload/kernel/amd64-java/kernel --disk /data2/cpu_workload/gem5/server_workload/disk/amd64-java/disk.img --checkpoint-dir /data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64-java --simpoint-dir /data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64-java --pdip-table-sets 512 --pdip-table-assoc 8 --pdip-training-probability 25 --pdip-buffered-trigger-entries 6 --pdip-target-encoding-payload-bits 60 --pdip-target-encoding-confidence-bits 2 --pdip-key-mode unified-trigger --ptw-cache-size 32KiB --l2-tlb-entries 1536 --l2-tlb-latency 8 --btb-entries 8192 --l2-rp lru --pdip --pdip-source-virtualization --pdip-backing-size 40KiB --pdip-mmio-base 0x100000000000 --no-pdip-target-encoding-usefulness-feedback --pdip-local-entries 512 --pdip-local-assoc 8 --pdip-event-trigger-training --pdip-virtual-targets --test-insts 1000000 (redirect output to validation/raw-smoke/smoke.log; bounded correctness test only)
- Expected completion marker: end of short instruction test
- Expected values, bounds, or closure relations: 1M instructions,actual raw/event/buffer-off/encoding-off on all3 PDIPs and LRURP on all3 L2s; backing20B/2048rows, record bytes closure,metadata/direct/retry/prefetch closures,training>0 and writes/hits/directPackets>0. Encoded regression should retain10B/4096rows.
- Smoke result and evidence: raw/event1M and encoded1M FS smoke passed; raw reads169770=hits1176+misses168594,writes176,20B/2048slots,bytes3398920=20*(reads+writes),directPackets193/fills130,training1029; disabled paths zero. All3 L2/PDIP configurations and metadata/direct/retry/prefetch closures passed. Encoded10B/4096slots regression counters exactly match previous smoke; ASan/UBSan production-method fixture passed raw2048slots/512crossings/full64-bit VA, corrupt-count rejection, encoded4096slots regression. Build passed; validation/build.log and record-tests/validation.json.

## Formal acceptance gate
- Required completion marker for every workload: exactly one end of SimPoint interval; exit0,no timeout
- Required nonempty files: gem5.log,stats.txt,config.json,command.json,exit.json for all11 manifest entries
- Required database integrity checks: DB disabled; unexpected SQLite must pass integrity_check
- Required residual-process check: no experiment wrapper/runner/gem5 process
- Required completed/total count: 11/11 before any aggregate

## Analysis and outputs
- Completion-check command: bash util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034 --follow
- Analysis/CSV command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034/runtime/pdip_virtual_only_matrix.py analyze --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034
- Figure command: same analyzer emits IPC and archived-comparison PNG/PDF
- Expected per-workload tables/figures: analysis/performance.csv,metadata.csv,archived-comparison.csv,validation.json,IPC and archived-comparison PNG/PDF; subsequent accuracy/timeliness analysis uses raw counters.
- Normalization and GeoMean rule: all11 accepted then IPC ratio GeoMean; accuracy/timeliness sum raw counters before division.
- Known limitations and unknown_or_overlap cases: same40KiB reservation now2048 raw rows versus4096 encoded; target count fixed2 rather than variable encoded capacity; buffer-off uses event-trigger training. New binary required; previous on/on and archived FDIP/PDIP are descriptive references across binaries, no isolated causal claim. No ordinary PDIP or FDIP reruns.

## Final result
- Final status: planned; ready for user launch; formal not started
- Completed/total: 0/11 formal
- Failed or retried workloads: none formal
- Evidence links: manifest.json,validation/,source-evidence/,baseline-reference/
- Interpretation: no performance result until all11 pass
- Causal/performance claims and limits: no partial aggregates; preserve raw previous results

## Validated preparation evidence
Build command: /usr/bin/python3 /usr/bin/scons build/X86/gem5.fast -j16 PYTHON_CONFIG=/usr/bin/python3.12-config; validation/build.log passed. The cached build uses its configured Python3.8 runtime; actual binary is frozen and hashed. No formal simulator has started.
Record test: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_raw_record.py --cxx /usr/bin/g++ --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-virtual-rawva-nobuf-lru-11point-10m100m-20261025-125034/validation/record-tests-final; ASan/UBSan passed raw2048slots,512line crossings,full64-bit VAs,5corrupt count rejections, encoded4096slots/169roundtrips/160invalid layouts,feedback6checks.
Smoke logs are called smoke.log so wrapper cannot mix them into formal gem5.log scope.
All workload/SID and frozen configuration files match the previous accepted 10M+100M experiment. Only two positive flags removed and event-trigger/raw-VA flags added; paths and rebuilt binary changed. L2TLB/walker/PTW and40KiB reservation unchanged.
