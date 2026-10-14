# Experiment record

## Identity and timing

- Experiment ID: `pdip-raw-va-ptw-baseline-v2-20261014-183655`.
- Status: `smoke`; isolated build and helper tests 48/48 passed, three bounded tests passed; formal not launched.
- Purpose: Prepare the future FDIP+PDIP baseline with full VA targets, source-relative encoding disabled and the existing 32KiB physical PTW data cache.
- Hypothesis or question: VA target training/translation must work independently of XOR encoding, encoded target capacity and encoded usefulness feedback.
- Start time (ISO 8601 with timezone): 2026-10-14T18:43:49.903728+08:00 (preparation; smoke/formal times recorded after execution).
- End time (ISO 8601 with timezone): not run; record after each acceptance stage.
- Replacement experiment, if rejected: none; replaces the unlaunched encoded-VA baseline preparation `pdip-va-ptw-baseline-v1-20261014-165338`.

## Source and binary

- Repository branch: `pdip`.
- Source commit: `18fe9362adc5d026b22c62ff38cdd470e24575ff` plus the preserved dirty checkout and this task; built source hashes and tar archive are authoritative.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/binary/gem5.fast` (copied from isolated `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/build/X86/gem5.fast`).
- Binary SHA256: b888b7747ddd63ce2faabb01b0d23bf9a234378db76fa6a39b678aedc7284e32
- Configuration file and relevant parameters: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/configuration/svr-simpoint-run-x86.py`; `baseline` profile uses full VA lines (`virtual_targets=true`, inherited `use_virtual_addresses=false` is not the PDIP target-domain switch), source_relative_target_encoding=false, target_encoding_usefulness_feedback=false, unified-trigger, 512x8/tag10/train25%, two base targets plus unchanged contiguous-line masks, max-confidence replacement, BTB8192. Existing MMUCache per core 32768 bytes/4-way/64B/1-1-1/20MSHR. Buffer/timely/context-position/dictionary/XOR-dictionary/FEC confirmation/Bloom/FEC-BTB/ideal FEC-BTB/ideal FEC-BIM/victim-BTB/monitor-only/CRFT/UDP/UFTQ/D-JOLT/EIP/Tagged/SQLite disabled in normal smoke/formal. No TLB or walker changes. Existing basic PDIP backend-stall gate, return exclusion and cache snoop remain.

## Scope and launch

- Workload/SimPoint list: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/inputs/quick-points.csv`; 11 fixed workload points: verilator:0, kafka.final:2, benchbase-tpcc2.no_security_features:2, tomcat.dacapo-new:1, benchbase-ycsb:3, benchbase-twitter:3, benchbase-voter:3, benchbase-smallbank:1, benchbase-tatp:0, benchbase-sibench:0, benchbase-noop:0. External checkpoint/kernel/disk/SimPoint files match the previous frozen input hashes and identities.
- Warmup instructions: formal 10000000; reset smoke 100000.
- Measurement instructions: formal 100000000; reset smoke 100000; short test 1000000; address-only diagnostic test 100000.
- Per-workload timeout: formal 24000 seconds; smoke 600 seconds.
- Concurrency: formal 16 maximum, 11 jobs total; smoke 1.
- Launch command: user executes only after smoke validation passes:

```bash
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/formal --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 86400 -- env PDIP_REPO_ROOT=/data1/GB/gem5 python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/runtime/util/prefetch_reproduction/plots/01_baseline/prepare_pdip_raw_va.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --action formal
```

## Statistics to validate

No new counters are added. Existing VA-translation counters now cover full VA and encoded VA; their event/lifecycle meaning is unchanged. Nonzero targetEncodingGlobalTargetCount/globalConfidence histograms can be emitted by legacy target training and are not evidence that source-relative encoding ran.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| virtual_targets/source_relative_target_encoding and feature switches | every L1I PDIP child | actual config.json | raw VA baseline definition | RAW_VA_BASELINE_PARAMS exact match; only FDIP and PDIP children |
| targetTranslationRequests/Success/Failures and V2 translation fields | core1 PDIP (check all cores) | final stats block | VA translation before physical packet | requests=V2 started=success+failed+pending; physicalCandidates=0; successes and failures exercised |
| encoded victim/confidence counters | PDIP | every stats block | encoded path disabled | victim evictions and confidence increment/decrement/invalidation=0 |
| buffered redirect/selection counters | PDIP | every stats block | buffered training disabled | redirect observed/selected/lookups/original fallback=0 |
| active_lifecycle_events.target_addr/target_physical_line | core1 PDIP, diagnostic smoke only | SQLite | full VA retained in target training | integrity_check=ok; aligned target VA above 39-bit physical range differs from PA below 39 bits; no DB in formal |
| pdipQueueIssued/Accepted/Dropped/AcceptedRefills/OutstandingInflight | PDIP | every stats block | physical request cohort | issued=accepted+dropped; accepted=refills+inflight; accepted=HardPFReq requestor MSHR admissions; refills=V2 fillSamples |
| prefetchMetricsV2 | FDIP, PDIP and Multi | every stats block | candidate, translation, PFQ and outcome accounting | candidate/translation/prequeue/PFQ/accepted closures; Multi=sum(children) except shared demand counters |
| overallAccesses/Hits/Misses | every mmucaches object | every stats block | physical PDE/PTE cache accesses | accesses=hits+misses; core1 hits and misses nonzero |
| commitStats0.numInsts/numCycles/ipc | core1 | final stats block | ROI IPC | ipc=committed insts/cycles; measurement instruction bounds |
| end of SimPoint interval | formal logs | gem5.log | completed ROI | exactly one marker per run and exit0 |

### Smoke validation

- Build command: `scons /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/build/X86/gem5.fast /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/build/X86/mem/cache/prefetch/metrics_v2.test.opt /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/build/X86/mem/cache/prefetch/pdip_target_encoding.test.opt -j16`.
- Freeze/helper checks: `python3 util/prefetch_reproduction/plots/01_baseline/prepare_pdip_raw_va.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --action freeze`.
- Smoke command: run the three bounded tests and their validator below.

```bash
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/runtime/util/prefetch_reproduction/plots/01_baseline/prepare_pdip_raw_va.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --action smoke
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/runtime/util/prefetch_reproduction/plots/01_baseline/prepare_pdip_raw_va.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --action smoke-reset
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/runtime/util/prefetch_reproduction/plots/01_baseline/prepare_pdip_raw_va.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --action smoke-address
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis-runtime-v2/util/prefetch_reproduction/plots/01_baseline/analyze_pdip_raw_va.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --mode smoke --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/smoke-validation
```

- Expected completion marker: short/address tests exactly one `end of short instruction test`; reset smoke one warmup marker plus one `end of SimPoint interval`.
- Expected values, bounds, or closure relations: all table above; SQLite used only by separate address diagnostic, never by baseline formal.
- Smoke result and evidence: build passed; helper tests 18+27+3=48 passed; three Twitter tests exit0. `smoke-validation/validation.json` ready=true; full VA distinct from PA verified in all diagnostic DB integrity checks. 1M smoke translations 14953=14887 success+66 failures; accepted677, dequeued1398; reset final translations1218, accepted48. Both tests all config/V2/PDIP/MMU closures pass, bufferSelected=0, encoding confidence/victim counters=0. Original parser incorrectly included WAL/SHM files; corrected parser is frozen separately under analysis-runtime-v2; no source/binary/statistic or metric-definition change.

## Formal acceptance gate

- Required completion marker for every workload: exactly one `end of SimPoint interval` and one warmup marker; no fatal/panic/assert/timeout.
- Required nonempty files: each gem5.log, stats.txt, config.json, command.json, exit-status.json; wrapper run-status.json/launcher.log/progress.log/launch-command.sh.
- Required database integrity checks: no formal SQLite allowed; diagnostic DB integrity and VA/PA distinction must pass smoke.
- Required residual-process check: no runner/gem5 owned by this root; unrelated processes excluded.
- Required completed/total count: 11/11, exit0, no failures/retries, all actual config/ROI/V2/MMU/PDIP invariants pass; wrapper state complete.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/formal --follow`.
- Analysis/CSV command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis-runtime-v2/util/prefetch_reproduction/plots/01_baseline/analyze_pdip_raw_va.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655 --mode formal --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-raw-va-ptw-baseline-v2-20261014-183655/analysis`.
- Figure command: the same analyzer emits metrics.png and metrics.pdf after all gates pass.
- Expected per-workload tables/figures: per-workload.csv, validation.json, metrics.png, metrics.pdf; all 11 IPC/accuracy/timelyRate/translation/accepted/issued/MMU values.
- Normalization and GeoMean rule: baseline single arm only, no normalized speedup/GeoMean. Any future comparison requires matching binary/config/input/ROI and independently complete arms. Previous encoded+buffer treatment used a different binary, so it cannot isolate buffered trigger against this arm.
- Known limitations and unknown_or_overlap cases: full VA targets use fixed two-target capacity, source-relative VA uses variable encoded capacity; disabling encoding changes capacity/feedback as requested. Translation starts are not page-walk counts; MMUCache is page-table data, not completed translations. One selected point per workload is not SimPoint-weighted performance; pending stays explicit. Old baseline registry is historical until a new fully accepted measurement version is registered.

## Final result

- Final status: build and smoke validated; awaiting user formal launch.
- Completed/total: formal 0/11 (not started); smoke 3/3 accepted (1M, 100K/100K reset, 100K address diagnostic).
- Failed or retried workloads: simulation failures0/retries0; parser sidecar enumeration corrected without rerunning simulations.
- Evidence links: source/task.patch, source/build-input-sha256.json, build/build.log; remaining evidence pending.
- Interpretation: no performance claim.
- Causal/performance claims and limits: a future reusable baseline definition is prepared; performance measurements require the user-launched complete matrix.
