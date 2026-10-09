# Experiment record

## Identity and timing

- Experiment ID: crft-only-11workloads-history-20261009-1128
- Status: planned, prepared for user launch
- Purpose: run the requested CRFT-only 11-workload matrix with BPU-owned call identities.
- Hypothesis or question: direct history lifecycle removes call-map operations and keeps state bounded across full warmup/measurement intervals.
- Start time (ISO 8601 with timezone): 2026-10-09T11:28:00+08:00 (preparation, actual launch recorded by wrapper)
- End time (ISO 8601 with timezone): not started
- Replacement experiment, if rejected: none; new binary version replaces the prepared lifecycle-20261009-1036 directory for future launches.

## Source and binary

- Repository branch: pdip
- Source commit: 84124add6f32b912916614e4c66a11ffe5b3d1e9 plus source-built.patch and source-untracked/; dirty build dependencies preserved.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/binary/gem5.fast
- Binary SHA256: 545509bd56f78b8477c58d996ef717589614ce78a4ef74503b91f23a2b910e7d
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py and configuration/util; core1 X86 O3, 2GHz, width12, ROB512, IQ194, FTQ24, 64B lines, BTB8192, L2 LRU; --fdp --crft, FDIP PFQ40/TQ64; CRFT512x8, two target links, three shared cond footprints, five-bit mask, budget4, PFQ40/TQ40, high-cost10, service40; PDIP/FEC-BTB/ideal/victim disabled.
- Input provenance: input-paths.json and inputs/quick-points.csv freeze workload/SID paths. frozen-manifest.json hashes binary/config/runtime/input selection and all external kernel/disk/checkpoint/SimPoint files. verify_inputs.py rejects changed frozen content or changed external size/mtime before launch and after completion.

## Scope and launch

- Workload/SimPoint list: verilator/0, kafka.final/2, benchbase-tpcc2.no_security_features/2, tomcat.dacapo-new/1, benchbase-ycsb/3, benchbase-twitter/3, benchbase-voter/3, benchbase-smallbank/1, benchbase-tatp/0, benchbase-sibench/0, benchbase-noop/0; CRFT only, 11 runs.
- Warmup instructions: 10000000 committed core1 instructions
- Measurement instructions: 100000000 committed core1 instructions
- Per-workload timeout: 24000s; wrapper wall timeout604800s
- Concurrency: --jobs16 outer and runner, at most11 workload jobs
- Launch command: user executes `sh results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/launch.sh` from /data1/GB/gem5. Exact argv, timeout, expected-runs, configuration, output scope and mandatory outer `util/prefetch_reproduction/run_experiment.sh run` are recorded in launch.sh; user starts wrapper/runner/gem5.

## Statistics to validate

Actual config.json must confirm core1 CRFT instance `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`. Read warmup and final complete statistics blocks; ordinary counters reset at measurement start, call lifecycle Value counters remain lifetime values.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| pendingCalls/Peak | core1 CRFT | CrftCallLifecycle.pending/peak | valid uncommitted history-carried records / lifetime high-water | 0<=current<=peak<=4096 growth guard, not hardware capacity |
| pendingCallsObserved/Committed/Squashed/Corrected/Pruned/Reset | core1 CRFT | CrftCallLifecycle fields | lifetime predicted records, precise commits, BPU squash, target/direction correction, unexplained discard, epoch reset | observed=committed+squashed+corrected+pruned+reset+pending in both blocks; pruned=0 |
| lookups/hits/misses | core1 CRFT | final block | relation lookup | lookups=hits+misses |
| trainAccepted/callTrainAccepted/condTrainAccepted | core1 CRFT | final block | relation training | accepted=call+cond |
| translationRequests/dataPrefetches/targetPrefetches/success/failures | core1 CRFT | warmup and final blocks | translations and completion | requests=data+target; start/end outstanding in[0,TQ40], end=start+measurement requests-success-failures |
| unusefulFeedback/confidencePenalties/staleFeedback | core1 CRFT | final block | relation feedback | feedback=penalties+stale; translation failure never directly penalizes |
| icacheMissesObserved/demandMisses | core1 CRFT/L1-I | final block | observed demand miss | equality |
| pfIssued/HardPFReq.mshrMisses | CRFT/FDIP/L1-I/Multi | final block | accepted requests | CRFT issued=requestor count; requestor sum=total; wrapper issued=accepted+late; late=cache/MSHR/WB drops; omitted zero requestor allowed only when issued0 and total closes |
| thread_0.numInsts/numCycles/ipc | core1 | final block | measurement instructions/cycles/IPC | 100M<=inst<=100M+12; inst/cycles=ipc within1e-6 |
| btbUpdates | core1 CRFT | final block | FEC-BTB updates | zero |
| hostSeconds/time.txt/exit-status.json | root/process | final block/GNU time/runner | host time, wall time, process completion | positive, exit0, no timeout/cancellation |

### Smoke validation

- Smoke command: copyable commands in ../crft-history-smoke-20261009-1121/EXPERIMENT.md, bounded --test-insts 100K/1M and SE FEC-BTB off/on.
- Expected completion marker: end of short instruction test; SE exits last active thread context code0.
- Expected values, bounds, or closure relations: lifetime closure and existing request/training/feedback checks above; C++ tests cover FIFO eviction readiness, recursion, return owner, correction, reset outside FIFO, duplicate notifications, two targets/shared footprints/stale feedback/masks/merged owners.
- Smoke result and evidence: identical binary passed26/26 C++ tests,3/3 FS,2/2 SE,3/3 synthetic cases. pending peaks76/76/76 in FS, unexplained discard0, all closures pass. Same-binary smoke-validation.json retained.

## Formal acceptance gate

- Required completion marker for every workload: exactly one end of SimPoint interval and end of warmup, starting to simulate SimPoint; no fatal/panic/assertion/traceback/timeout.
- Required nonempty files: gem5.log, stats.txt, config.json, config.ini, command.json, process.json, time.txt, exit-status.json; outer wrapper status completed11/11.
- Required database integrity checks: SQLite integrity_check=ok if any database produced; SQL disabled.
- Required residual-process check: verifier after wrapper checks no experiment runner/gem5 remains, preserve unrelated processes.
- Required completed/total count: 11/11 and all configuration/lifecycle/translation/feedback gates; incomplete artifacts excluded from aggregates.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128 --follow`
- Analysis/CSV command: `python3 results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/runtime/analyze_crft_11workloads.py --history --root results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128 --out results/prefetch_reproduction/06_running/crft-only-11workloads-history-20261009-1128/analysis`
- Figure command: same analyzer writes per-workload IPC and L1-I MPKI PNG/PDF.
- Expected per-workload tables/figures: analysis/crft-per-workload.csv, validation.json, crft-summary.png/pdf.
- Normalization and GeoMean rule: CRFT-only raw values; no old FDIP/PDIP binary normalization, speedup or GeoMean.
- Known limitations and unknown_or_overlap cases: smoke validates implementation/lifecycle, not formal110M completion or host hotspot percentage; other cores contribute host cost; external size/mtime check assumes original timestamps are not restored after content mutation.

## Final result

- Final status: prepared, awaiting user launch
- Completed/total: 0/11 formal; agent started no formal process
- Failed or retried workloads: none
- Evidence links: smoke-validation.json, frozen-manifest.json, binary/SHA256SUMS, input-paths.json, source-built.patch, source-status.txt, source-untracked/, launch.sh.
- Interpretation: source/build/smoke ready; user launch and11/11 acceptance pending.
- Preparation validation: wrapper require_preflight passed, launch.sh shell syntax passed, dry-run emitted11 CRFT commands without launching gem5, verifier passed70 external inputs and all frozen file hashes; translation reset-accounting tests3/3 and Python compilation passed. Analyzer has not accepted a formal matrix because none has run.
- Causal/performance claims and limits: no formal performance result; older pendingCallsPruned definition is incompatible with this version.
