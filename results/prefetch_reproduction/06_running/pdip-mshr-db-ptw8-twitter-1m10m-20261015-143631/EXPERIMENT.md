# Experiment record

## Identity and timing

- Experiment ID: pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631
- Status: complete; 1/1 marker, configuration, all-core DB and statistics/ROI acceptance passed.
- Purpose: 有界PDIP原始VA诊断，记录ICache/MSHR重复及MSHR最初创建者和FTQ来源。
- Hypothesis or question: PDIP请求分别命中demand、FDIP、PDIP创建的MSHR多少；分别处于translation_snoop还是admission阶段？
- Start time (ISO 8601 with timezone): preparation 2026-10-15T14:36:31.075607+08:00; actual execution time will be recorded by wrapper run-status.json.
- End time (ISO 8601 with timezone): execution2026-10-15T14:43:16+08:00; acceptance 2026-10-15T14:54:03.867948+08:00
- Replacement experiment, if rejected: none; fresh diagnostic scope, no prior output reused.

## Source and binary

- Repository branch: pdip; existing unrelated dirty changes preserved.
- Source commit: 26e5b924493a9c6e6f4f42e5d52c0f8ec006b5ac; instrumentation commit8cead78cca59b6ab921e68508eee5632f1be016c; verified binary was built with the preserved dirty worktree, not a clean-HEAD build. Source/build provenance: /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/EXPERIMENT.md and task.patch.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/binary/gem5.fast
- Binary SHA256: 408f9971f674a8a15c00e354471871df23ce8c4de68c24d8103a70edce7ca76e
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/configuration/svr-simpoint-run-x86.py, copied from the validated smoke snapshot. FDIP+PDIP raw VA unified-trigger,512x8,tag10,train25%,BTB8192, physical MMUCache8KiB/4way. Source-relative encode/usefulness feedback/buffered/timely/FEC-BTB/ideal/victim disabled. TLB/walker unchanged. This is an8KiB diagnostic variant; canonical32KiB baseline remains unchanged.
- Runtime/input freezing: frozen.sha256 covers binary, configuration, runner, analyzer and scripts. External kernel/checkpoint/simpoint metadata hash and large disk/pmem size+mtime+resolved path in inputs/external-identity.json; launch verifies them. Large shared inputs are not copied and are not fully content-hashed.

## Scope and launch

- Workload/SimPoint list: benchbase-twitter / SimPoint3 only; 1 requested run, same selected point as prior 11-workload set. inputs/quick-points.csv is explicit selection, not a newly measured speedup claim.
- Warmup instructions: 1000000 on measurement core1 after checkpoint restore.
- Measurement instructions: 10000000 on core1; standard SimPoint path, no --test-insts.
- Per-workload timeout: 7200 seconds; wrapper wall timeout7800 seconds.
- Concurrency: --jobs16 in runner and wrapper; actual concurrency1 because scope contains one job.
- Launch command: /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/launch.sh

Exact outer wrapper and runner (agent execution explicitly authorized by latest user message):
```sh
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/formal --expected-runs 1 --jobs 16 --interval 30 --wall-timeout 7800 -- env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/configuration/svr-simpoint-run-x86.py PDIP_CKPT_ROOT=/data2/cpu_workload/gem5/server_workload python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/runtime/run_prefetchers.py --config pdip --pdip-profile baseline --pdip-key-mode unified-trigger --ptw-cache-size 8KiB --mshr-trace-db --workload benchbase-twitter --quick-points /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/inputs/quick-points.csv --warmup-insts 1000000 --measurement-insts 10000000 --jobs 16 --timeout 7200 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/formal
```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| origin,ftq,trigger,VA,PA | per-core L1I; primary board.cache_hierarchy.l1icaches1 | requests | source and FTQ identity, no tick-nearest join | known prefetch FTQ non-NULL, translation order and address checks |
| owner,slot,generation | same L1I | allocations | immutable initial owner; distinguish reused slot | one allocate each; allocations=retired+pending; no overlapping slot reuse |
| kind,stage,request,allocation | same L1I | events,mshr_hits | cache_hit/mshr_hit; translation_snoop vs admission | hits inside allocation lifetime and target line agrees; owner FK resolves |
| epoch/reset/exit | same L1I | boundaries | ROI separation, carry-in owners retained | select final epoch for stats closure; exit boundary required; pending legal |
| accepted,duplicateMshr,duplicateCache | L1I prefetcher.prefetchers0 FDIP,prefetchers1 PDIP | last stats block prefetchMetricsV2 | admission allocations/MSHR/cache duplicates | DB final epoch counts equal corresponding counters |
| IPC/instructions | board.processor.cores1.core | last stats block | diagnostic context only | no historical-binary speedup comparison or GeoMean |

### Smoke validation

- Smoke command: exact final four bounded commands in /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/final-smoke-commands.json; analysis command below reproduces the existing validation without launching a simulator.
- Expected completion marker: smoke end of short instruction test; new diagnostic uses end of SimPoint interval.
- Expected values, bounds, or closure relations: SQLite integrity/FK/FTQ/lifetime/address/slot/ROI pass; DB on/off simulated counters identical; admission DB counts match V2. Known owner/stage coverage was demonstrated on Twitter, not required nonzero for every future window.
- Smoke result and evidence: final-source4/4 passed; Twitter1098 and SE1068 simulated counters identical on/off; Twitter allocations84195=84193retired+2pending,16slots reused; SE includes allocation spanning reset. Existing validation used PTW32KiB; new8KiB actual config and ROI closure require post-run acceptance, no8KiB dynamic pass claimed yet.
```sh
python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/runtime/validate_mshr_trace.py --db /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-on.core1.sqlite --stats /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-on/stats.txt --prefix board.cache_hierarchy.l1icaches1 --control-stats /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-off/stats.txt --require-all-origins --out /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-validation
```

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval, exactly once; warmup marker exactly once.
- Required nonempty files: gem5.log, stats.txt, config.json, all configured core DBs.
- Required database integrity checks: PRAGMA integrity_check=ok; foreign_key_check empty; schema/owner/FTQ/lifetime/address/reset/stats closure; exit boundary in every DB.
- Required residual-process check: no root-matching wrapper runner or gem5 process; runtime/check_result.py implements this after completion.
- Required completed/total count:1/1; wrapper complete is marker readiness only, analyze.sh must pass for full acceptance.
- Configuration acceptance: actualconfig baseline params with explicit8KiB override, BTB8192 and per-core DB names. No final aggregate before acceptance.

## Analysis and outputs

- Completion-check command: /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/monitor.sh
- Analysis/CSV command: /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analyze.sh
- Figure command: same analyze.sh writes PNG/PDF with CSV and validation JSON.
- Expected per-workload tables/figures: analysis/hits.csv, hits.png,hits.pdf,validation.json for TwitterSP3; raw core1 DB under formal/benchbase-twitter/pdip/simpoint-3/mshr-trace.core1.sqlite.
- Normalization and GeoMean rule: single-workload event attribution only; no normalized IPC/GeoMean. Sum raw counters only within identical stage/epoch definitions.
- Known limitations and unknown_or_overlap cases: validator stats closure uses final epoch but default hits.csv/hit_groups includes all recorded epochs (warmup included); filter SQL to epoch=MAX(boundaries.epoch) for ROI-only attribution. DB records L1I hits but not resident-line fill provenance or upstream TQ/PFQ merges. Owner is initial creator; demand_merged_before_hit is separate. unknown origins and NULL identities remain explicit. DB cost about252MiB/1M Twitter instructions in prior short test; exact new size unknown. Abrupt kill may lose up to4096 uncommitted writes; no exit means invalid acceptance.

ROI-only PDIP MSHR owner query after completion:
```sql
SELECT stage,owner_origin,COUNT(*) FROM mshr_hits
WHERE origin='pdip' AND epoch=(SELECT MAX(epoch) FROM boundaries)
GROUP BY stage,owner_origin ORDER BY stage,owner_origin;
```

## Final result

- Final status: complete; user explicitly authorized direct launch: Twitter1M warmup+10M measurement.
- Completed/total:1/1; failures0, retries0, residual runner/gem5 processes0.
- Failed or retried workloads: none.
- Evidence links: preparation-checks.json and frozen.sha256; future run-status.json and analysis/validation.json.
- Interpretation: accepted ROI shows cache/MSHR duplication; exact source counts below. No IPC impact/pollution causality established.
- Causal/performance claims and limits: event-owner attribution only; no causal/whole-baseline claim.


## Accepted result, final epoch2 only

- Wrapper execution2026-10-15T14:36:46+08:00 to14:43:16+08:00; 1/1 marker, exit0, zero failures/retries. Actualconfig rawVA,PTW8192bytes,buffer/encoding/feedback off. Last stats block10,000,001 committed instructions/13,568,912cycles, IPC0.736978838. Single configuration only; no speedup comparison.
- All3core SQLite integrity/FK/exit pass, core1 owner/FTQ/lifetime/slot/translation/address and DB/V2 closure pass; no residual matching wrapper/runner/gem5. Allocation819521=819520retired+1pending includes warmup; final epoch stats use only ROI.
- PDIP dequeued20610=10470accepted+10026MSHRduplicate+114cacheduplicate+0WB. MSHRduplicate48.6463%ofdequeueds. Accepted10470=8135timely+1639late+696unused+0pending; unused6.6476%ofaccepted. Accepted is L1I allocation, not DRAM traffic.
- Earlier translation_snoop cache_hit228671,MSHR_hit4095. Final admission MSHR ownersdemand5832(58.1688%),FDIP1774(17.6940%),PDIP2420(24.1372%). Earlier snoop ownersdemand1764,FDIP993,PDIP1338. Stages are separate observation points, not one common denominator.
- Of admission demand-owned hits,4962sharecore/tid/FTQ with current prefetch,870differ. FDIP-owned1485same/289different; PDIP-owned2420all different. These are identity/context findings, not correct-path or pollution evidence.
- ROI analyzer independently checked against SQL and admittedcounter closure; Smallbank short validation also checked its final-epoch behavior. Unfiltered basicvalidator hits.csv includes warmup; use analysis/roi/* for reported numbers.
- CSV/plot/summary: analysis/per-workload.csv,summary.json; analysis/roi/pdip-owners-roi.csv,pdip-events-roi.csv,pdip-ftq-relations-roi.csv,pdip-ftq-examples-roi.csv,pdip-owners-roi.png,pdip-owners-roi.pdf,roi-summary.json.
- Reproduce ROI-onlyCSV/PNG/PDF: `python3 /data1/GB/gem5/util/prefetch_reproduction/plots/03_diagnostics/analyze_mshr_provenance_roi.py --job /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/formal/benchbase-twitter/pdip/simpoint-3 --validation /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/validation.json --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/roi`.
- Limits: no FDIP-only or reduced-PDIP control, so duplicate events do not quantify IPC cost or demonstrate pollution. PTW8KiB variant, not replacement for canonical32KiB baseline; 1M+10M not prior10M+100M scope. PrimaryDB2,769,498,112bytes.

## Same-FTQ demand-owned MSHR race analysis

- Scope is final epoch 2 only. Of 10,026 PDIP admission-stage MSHR hits, 5,832 were owned by demand; 4,962/5,832 (85.082%) retained the same core/tid/FTQ as the PDIP request. These are 4,962 distinct FTQs and allocations, not repeated counting of one FTQ in this sample.
- The target-to-lookup line offset is `-1` for 4,793 (96.594%) and `+1` for 169 (3.406%); all 4,962 targets are the demand line. This is adjacency to a 64B lookup line, not a measured dynamic control-flow distance or an FTQ-index distance.
- Timing: PDIP creation is same-tick with demand creation for 3,428 (69.085%) and earlier for 1,534 (30.915%; median lead 0, p90 4, maximum 38 cycles). PDIP translation completes before demand MSHR allocation in 1,977 (39.843%), at the same tick in 2,985 (60.157%), and after it in 0. Demand allocation is at demand translation completion for all 4,962. Therefore the event is not explained by PDIP translation being later than demand.
- The remaining race is after PDIP translation: overall median translation-complete-to-admission-hit delay is 1.002 cycles, p90 27.002, maximum 84.004. For the `+1` subgroup, PDIP creation leads demand by 20 cycles and translation is an observed zero-latency event, yet admission is about 27 cycles later; this points to cache/prefetch scheduling and demand concurrency in addition to spatial adjacency.
- Same-tick timestamps do not encode intra-tick order. The immutable MSHR owner and event order prove that demand owned the MSHR before the later PDIP MSHR-hit event, but they do not prove which same-tick request callback ran first.
- Source interpretation: `pdip.cc:2585-2587` chooses the unified-trigger lookup from FTQ start (or exit-branch end); `pdip.cc:3133-3135` trains raw-VA targets from the demand miss PC; `pdip.cc:4604-4633` carries the FTQ and trigger into the PDIP request. `fetch.cc:575-590` attaches the current FTQ to demand fetch requests. The configured fetch buffer and target width are both 64B.
- Reproduce the timing/distance CSV and figure with:

```sh
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_same_ftq_timing.py --job /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/formal/benchbase-twitter/pdip/simpoint-3 --validation /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/validation.json --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-1m10m-20261015-143631/analysis/same-ftq-timing
```
