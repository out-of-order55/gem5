# Experiment record

## Identity and timing

- Experiment ID: pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915
- Status: complete; bounded instrumentation validation only, no formal performance measurement.
- Purpose: Validate MSHR owner and FTQ SQLite statistics on the previously highest PDIP duplicateMshr-count workload, SmallbankSP1.
- Hypothesis or question: Does the short sample expose PDIP MSHR hits and preserve DB/stat closure and DB on/off execution equivalence?
- Start time (ISO 8601 with timezone): 2026-10-15T14:29:15.882199+08:00
- End time (ISO 8601 with timezone): execution2026-10-15T14:32:26+08:00; acceptance2026-10-15T14:54:03.867948+08:00

## Source and binary

- Repository branch: pdip; unrelated dirty changes preserved.
- Source commit: 26e5b924493a9c6e6f4f42e5d52c0f8ec006b5ac; binary provenance from8cead78 plus preserved dirty prerequisites, see mshr-provenance-db-20261014-232238/EXPERIMENT.md.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-twitter-20261015-140459/binary/gem5.fast
- Binary SHA256: 408f9971f674a8a15c00e354471871df23ce8c4de68c24d8103a70edce7ca76e
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/configuration/svr-simpoint-run-x86.py; rawVA FDIP+PDIP unified-trigger512x8/tag10/train25%,BTB8192,PTW8KiB,buf/encoding/feedback/timely/FEC/ideal/victim disabled, TLB/walker unchanged. DB on/off otherwise identical.

## Scope and launch

- Workload/SimPoint list: benchbase-smallbank / SimPoint1, DB-on and DB-off bounded tests.
- Warmup instructions: no separate warmup; --test-insts smoke path starts at checkpoint restore.
- Measurement instructions: no formal ROI; short instruction test1000000 each, not comparable to prior100M ROI.
- Per-workload timeout: 600 seconds.
- Concurrency:2 bounded tests, below16 cap; paired on/off validation, one workload.
- Launch command: exact argv in commands.json; each executed by timeout --foreground600s. Tests exempt from user-executed formal-wrapper rule.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| origin/ftq/trigger/VA/PA | per-core L1I, primary l1icaches1 | requests | current and initial source FTQ | non-NULL known prefetch FTQ, translation order, physical-line match |
| owner,slot,generation | same | allocations | immutable initial owner despite merges/reuse | allocations=retired+pending; exactly one allocation event; lifetime and reuse checks |
| kind,stage,epoch | same | events,mshr_hits,boundaries | admission vs translation_snoop, cache/MSHR duplicates | final epoch admission allocate/MSHR/cache counts equal V2 child counters; exit required |
| accepted/duplicateMshr/duplicateCache | core1 L1I prefetchers0 FDIP,prefetchers1 PDIP | final stats block prefetchMetricsV2 | requestor-owned counters | DB count equality; DB-on/off simulated counters identical |

### Smoke validation

- Smoke command: commands.json on/off exact argv, timeout600seconds each.
- Expected completion marker: end of short instruction test; both exit0.
- Expected values, bounds, or closure relations: integrity_check ok; foreign_key_check empty; FTQ/lifetime/address/owner joins pass; final stats closure and on/off counters identical. Dynamic origin/stage coverage reported rather than assumed.
- Smoke result and evidence: pending; previous SE/Twitter4/4 DB code validation already passed atPTW32KiB. This verifies selected workload at8KiB.

## Formal acceptance gate

- Required completion marker for every workload: test-only end of short instruction test; formal end of SimPoint interval not applicable.
- Required nonempty files: on/off gem5.log,stats.txt,config.json; every DB-on configured L1I SQLite.
- Required database integrity checks: all-core integrity/FK/exit and core1 full validator; DB-off noSQLite and empty mshr_trace_db.
- Required residual-process check: no test binary process with this output root.
- Required completed/total count:2/2 bounded tests, not formal run completion.

## Analysis and outputs

- Completion-check command: inspect db-on/gem5.log and db-off/gem5.log for marker and run-summary.json for exit0.
- Analysis/CSV command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/runtime/validate_mshr_trace.py --db /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/db-on/mshr-trace.core1.sqlite --stats /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/db-on/stats.txt --prefix board.cache_hierarchy.l1icaches1 --control-stats /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/db-off/stats.txt --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-db-ptw8-smallbank-smoke-20261015-142915/analysis
- Figure command: same validator generates analysis/hits.png and hits.pdf alongside hits.csv and validation.json.
- Expected per-workload tables/figures: Smallbank owner/stage counts, on/off equality; both tests use same workload, noGeoMean.
- Normalization and GeoMean rule: raw event counts only. Short sample cannot replace prior100M baseline.
- Known limitations and unknown_or_overlap cases: no separate warmup/ROI reset in this test. translation_snoop and admission are different stages; report separately. Initial owner differs from later demand merge; unknown/NULL explicit. Cache hits lack resident-line fill provenance. Cannot establish pollution or causal IPC cost.

## Final result

- Final status: complete
- Completed/total:2/2
- Failed or retried workloads: none yet
- Evidence links: commands.json, inputs.json; future run-summary.json and analysis/validation.json.
- Interpretation: pending
- Causal/performance claims and limits: instrumentation short validation only.

Validation:2/2 exit0 and short-test markers; all3DB integrity/FK/exit pass, PTW8KiB actualconfig pass, core1lifecycle/V2 closure pass and1107DB-on/off simulated counters identical. Allocations220285=220282retired+3pending. PDIP admission2969 ownersdemand1217/FDIP625/PDIP1127; translation_snoop2564 ownersdemand1008/FDIP447/PDIP1109. No separate warmup; not comparable to100MROI. No residual gem5 processes. Artifacts:acceptance.json,analysis/validation.json,analysis/roi/*.csv,png,pdf.
