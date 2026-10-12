# Experiment record

## Identity and timing

- Experiment ID: `pdip-buffered-refill-pair-v1-20261011-233254/t0`
- Status: measurement complete11/11; v2 evidence recovery accepted; original supervisor orphaned/exit unknown
- Purpose: Measure fixed unified-trigger T0 with buffer training disabled in a matched two-arm comparison.
- Hypothesis or question: Per-refill trigger selection changes training timeliness and IPC relative to the fixed T0 on the same binary and inputs.
- Preflight time (ISO 8601 with timezone): `2026-10-11T23:37:04+08:00`
- Start time (ISO 8601 with timezone): `2026-10-12T09:10:25+08:00` (actual user launch; run-status.json.started_at)
- End time (ISO 8601 with timezone): last successful task `2026-10-12T11:40:15+08:00`; wrapper end unrecorded
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `cb16ed33417ddac06c6c26e6a60bbefa27df58fd` plus existing working changes captured in `../source/working-source.patch` and `../source/untracked/`; binary was already validated before the thread-field commit, which only records unchanged compiled source.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/binary/gem5.fast`
- Binary SHA256: `5661bb6e6a688ae10ba9368f809ead32ba8d51d2ee9dce80647fee35c2aec757`
- Configuration file and relevant parameters: `../configuration/svr-simpoint-run-x86.py` and frozen `util/*.py`; FDIP+PDIP unified-trigger,512 sets x8 ways,tag10,training25%,BTB8192,targets2; source-relative,dictionary,timely-trigger,FEC-BTB,ideal-FEC-BTB,ideal-FEC-BIM,victim-BTB disabled. Arm: fixed unified-trigger T0 with buffer training disabled. No SQL.
- Frozen provenance: `../provenance.json` and `../frozen-sha256.txt`. Binary,configuration,runner,analysis and quick-points bytes copied; external checkpoint,disk,kernel,cluster bytes have full SHA256 and stat identity recorded. Large external files are shared rather than copied; launch and final analysis reject identity/size/mtime/ctime changes. Inputs must remain unchanged throughout both arms.

## Scope and launch

- Workload/SimPoint list: verilator/sid0, kafka.final/sid2, benchbase-tpcc2.no_security_features/sid2, tomcat.dacapo-new/sid1, benchbase-ycsb/sid3, benchbase-twitter/sid3, benchbase-voter/sid3, benchbase-smallbank/sid1, benchbase-tatp/sid0, benchbase-sibench/sid0, benchbase-noop/sid0; exact rows in `../inputs/quick-points.csv`,11/11 per arm,22/22 pair.
- Warmup instructions: 10,000,000 per run
- Measurement instructions: 100,000,000 per run
- Per-workload timeout: 24,000 seconds; wrapper wall timeout604800seconds
- Concurrency: 16-job cap; one 11-workload arm at a time, therefore at most11 gem5 instances
- Launch command: execute the wrapper below from `/data1/GB/gem5`; user execution required. The inner frozen runner verifies artifacts,materializes the exact argv in `runner-command.json`,then invokes the frozen `run_prefetchers.py`.

```bash
util/prefetch_reproduction/run_experiment.sh run \
  --out results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/t0 --expected-runs 11 --jobs 16 \
  --interval 30 --wall-timeout 604800 -- \
  python3 results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py \
  --root results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254 --arm t0 --jobs 16 --timeout 24000
```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `bufferedTriggerObserved` | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` | final measurement stats; `notifyFTQInsert()` | original valid FTQ insertion snapshots | buffer-on nonzero; T0 zero; not distinct trigger addresses |
| `bufferedTriggerSelected` | same PDIP instance | `notifyFill()` -> `resolveBufferedTrigger()` -> selector | one selection per refill-observed miss | selected = timely + fallback = lead samples = numeric histogram sum |
| `bufferedTriggerTimelySelected` | same PDIP instance | runtime selector; final stats | latest eligible snapshot covering this miss latency | missTick-readyTick >= refillTick-missTick; no fixed40-cycle histogram inference |
| `bufferedTriggerFallback` | same PDIP instance | runtime fallback; final stats | earliest eligible pre-miss snapshot when no timely candidate | fallback <=selected; exclusions covered by shared-helper tests |
| `bufferedTriggerNoEligibleHistory`,`bufferedTriggerSquashed` | same PDIP instance | selection/squash path; final stats | no candidate and invalidated snapshot events | nonnegative; all buffered fields zero on T0 |
| `bufferedTriggerLeadCycles` | same PDIP instance | final sparse histogram | selected snapshot lead in PDIP cycles | selected = samples = sum numeric bins |
| `trainingEvents`,`criticalBlocks` | same PDIP instance | finalize/train; final stats | FEC training and eligibility | distinct denominator from buffer selection; report independently |
| `pdipQueueIssued`,`pdipAccepted`,`pdipDropped`,`pdipAcceptedRefills`,`pdipOutstandingInflight`,`pdipPrefetchFills` | same PDIP instance | final stats | request lifecycle | issued=accepted+dropped; accepted=refills+inflight; refills=V2.fillSamples; legacy fill carry-in recorded separately |
| `tableLookups`,`predictorHits`,`predictorMisses` | same PDIP instance | final stats | PDIP lookup outcomes | lookups=hits+misses |
| `prefetchMetricsV2.*` | core1 FDIP/PDIP children and Multi wrapper | warmup and final blocks | independent accepted request outcomes and demand episodes | Q=A+D; A=T+L+N+O+X+P; wrapper=sum(children); shared demand denominators and cache requestor agree |
| `commitStats0.numInsts`,`numCycles`,`ipc` | `board.processor.cores1.core` | final measurement block | committed IPC | ipc=instructions/cycles; warmup and measurement thread0 instruction counters within12 of configured limits |

### Smoke validation

- Smoke command: already executed before archival: `python3 util/prefetch_reproduction/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --workload compression --test-insts 10000 --jobs 1 --timeout 120 --out results/prefetch_reproduction/06_running/pdip-buffered-refill-final-smoke-20261011-2256/buffer-on --force`; buffer-off used the same argv with `--pdip-profile baseline` and `--out .../buffer-off`. The archived smoke document retains both exact argv; do not rerun into an existing directory.
- Expected completion marker: `end of short instruction test`,exactly once per arm
- Expected values, bounds, or closure relations: buffer-on observed/selected nonzero; T0 buffered counters zero; timely+fallback=selected=lead histogram samples/bin sum; inactive instances zero.
- Smoke result and evidence: existing verified final smoke `../../../05_smoke_setup/pdip-buffered-refill-final-smoke-20261011-2256/EXPERIMENT.md`,same SHA256,2/2 exit0,no failures/retries/owned residuals. On observed17497,selected14,timely14,fallback0,noEligible4,squashed4086,samples14; off all0.13 timely leads below40. Build passed; shared C++ selector9/9 boundary tests passed including varying refill latency,earliest fallback,missing/reversed timing,negative deadline,tick0/large ticks and eligibility.
- Preparation validation: frozen runner dry-run must emit11 correct commands per arm; static/shell/preflight checks and command comparison recorded in `../preparation-validation.json`. Formal paired analyzer has static validation only until real22/22 results exist.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval`,exactly once plus one warmup marker
- Required nonempty files: every run `gem5.log,stats.txt,config.json,config.ini,command.json,command.sh,exit-status.json,time.txt`; wrapper `run-status.json,launcher.log,progress.log`
- Required database integrity checks: SQL disabled; unexpectedSQLite rejects acceptance; if later enabled use a new experiment ID and integrity validation
- Required residual-process check: no wrapper/runner/gem5 process using either arm remains
- Required completed/total count:11/11 this arm and22/22 pair; all configured scopes,ROI and closures pass before comparing IPC

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/t0`; add `--follow` to monitor. Repeat for both arms.
- Analysis/CSV command: `python3 results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_refill_pair.py --root results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254 --out results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/analysis` after both arms complete. Reads actualconfigs and sharedpdip_baseline.py,accepts22/22 only,verifies frozen artifacts/input identities,scope,command,binary,non-bufferPDIP/FDIP/BTB equality,V2 andbuffer closures,noresiduals; writes no comparison when gates fail.
- Figure command: same paired-analysis command produces `analysis/ipc-speedup.png` and `.pdf`. Optional buffer detail: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_trigger_formal.py --root results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/buffer-on/formal --trigger-latency-mode measured-refill --out results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/buffer-on/analysis`.
- Expected per-workload tables/figures: `../analysis/per-workload.csv`, `../analysis/validation.json`, `../analysis/ipc-speedup.png`, `.pdf`; optional buffer selection/V2 plots
- Normalization and GeoMean rule: IPC_on/IPC_T0 for each of11 matched workloads; GeoMeanonly normalizedIPCratios after22/22pass. Sumrawcounters. No historicalbaseline reuse oronline77-runmatrix/registry claim.
- Known limitations and `unknown_or_overlap` cases: buffer selection is not final FECtraining timeliness; refill callback uses still-retained boundedhistory; snapshots evicted before refill are unavailable; experiment has11 chosen representatives rather than allweightedSimPoints; fallback smoke coverage is unit-test only; external files are identified and guarded rather than copied.

## Final result

- Final status: measurement complete11/11; v2 evidence recovery accepted; original supervisor orphaned/exit unknown
- Completed/total: 11/11 this arm,22/22 pair; full v2 evidence acceptance passed
- Failed or retried workloads: 0 failures,0 retries
- Evidence links: `../provenance.json`, `../preparation-validation.json`, linked finalsmoke; rawresults afteruserlaunch
- Interpretation: preflight prepared; static/dry-run readiness does not imply simulatorcompletion
- Causal/performance claims and limits: no currentperformance result; update onlyafterpairacceptance


Readiness inspection (2026-10-12T12:00+08:00): raw T0 completed11/11,exit0,unique interval/warmup markers,V2 closure/config/ROI checks passed. Last task ended2026-10-12T11:40:15+08:00; wrapper status is orphaned,exit_code/ended_at absent. No owned launcher/runner/gem5 process found. Buffer-on has no run-status.json or gem5.log,0/11. Therefore pair11/22 raw runs,notaccepted; no accuracy/timeliness/IPC difference,pooledaggregate orGeoMean published.

Source-grounded cohort note: Sibench warmup ends with2inflight requests; final pdipAcceptedRefills=2059236 and legacy pdipPrefetchFills=2059238. pdipRequestLifecycle reset excludes pre-reset requests from measured fills while notifyFill continues legacy fill events. V2 accuracy/timely counters close; the old analyzer's cross-cohort fills=refills equality is not a valid gate. Frozen binary/config/input were not changed.

Inspection command:

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/inspect_pdip_buffered_refill_readiness.py --root results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254 --out /tmp/pdip-buffered-refill-readiness-recheck-20261012
```

Existing evidence: analysis-readiness-20261012-1205/readiness.json,available-per-workload.csv,completion-status.png/.pdf. To obtain the missing comparison data,userlaunch onlybuffer-on as below; T0 supervisorbookkeeping needs reconciliation from its per-run evidence before finalpairacceptance. Do not rerun into existingT0 data or reuse historicalfixed40buffer results.

```bash
cd /data1/GB/gem5
PDIP_RUN=results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254
util/prefetch_reproduction/run_experiment.sh run \
  --out "$PDIP_RUN/buffer-on" --expected-runs 11 --jobs 16 \
  --interval 30 --wall-timeout 604800 -- \
  python3 "$PDIP_RUN/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py" \
  --root "$PDIP_RUN" --arm buffer-on --jobs 16 --timeout 24000
```


Analysis v2 final acceptance (2026-10-12, Asia/Shanghai): 22/22 tasks passed exit0, unique markers, exact frozen scope, actual configurations, 10M warmup/100M measurement, V2/requestor/Multi/child closures, PDIP queue/accepted/refill/inflight/lookup and buffer histogram closures. Failures0,retries0,SQL disabled,no owned processes. All frozen SHA256 and 70 external stat identities unchanged. The original frozen analysis and status records remain unchanged.

The v2 analysis ID is `pdip-buffered-refill-pair-analysis-v2-20261012-1600`; new outputs are `analysis-v2-20261012-1600/`. T0 original wrapper remains orphaned with an unobserved supervisor exit/end; completion is reconciled from all11 successful child tasks and their evidence, without inventing supervisor exit0. T0 began2026-10-12T09:10:25+08:00,last task ended11:40:15+08:00. Buffer-on began12:33:31+08:00,wrapper ended15:03:42+08:00(exit0). These times are measurements, not analysis completion time.

The legacy fills=acceptedRefills gate compared different cohorts. V2 now checks acceptedRefills=V2.fillSamples and accepted=V2.accepted; legacy carry-in delta is separately bounded by warmup-end inflight. Sibench T0 hasdelta2,inflight2; all other21runsdelta0. No simulator/statistics definition,binary,input,ROI or workload was changed. This is an analysis-definition correction and evidence recovery, with its own ID/output, not a reusable baseline registration.

IPC ratio GeoMean=0.998446134(change−0.1553866%),6/11 improved. Pooled accuracy=67.193547%→66.947523%(−0.246024pp),timelyRate=79.150886%→78.510484%(−0.640402pp). Full per-workload evidence and limitations are recorded only in the unified EXPERIMENT_RESULTS.md. The experiment is archived under03_diagnostics after these gates pass; raw command/status paths retain their original launch location.

Validation: py_compile passed; full22/22 acceptance passed; 3 negative scenarios (missing task,failed supervisor,incomplete buffer-on) rejected with no aggregate output; figure inspected. Copyable completion/analysis/figure command (new output directory on each replay):

```bash
cd /data1/GB/gem5
PDIP_RUN=results/prefetch_reproduction/03_diagnostics/pdip-buffered-refill-pair-v1-20261011-233254
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_refill_pair_v2.py --root "$PDIP_RUN" --out /tmp/pdip-buffered-refill-pair-analysis-v2-recheck-20261012 --analysis-id pdip-buffered-refill-pair-analysis-v2-recheck-20261012
```

Expected outputs: per-workload.csv(withIPCGeoMean),raw-counts.csv,buffer-selection.csv,validation.json,completion-reconciliation.json,pdip-comparison.png/.pdf,analysis-sha256.json. Archived-path replay verifies reproducibility; historic run commands remain in launch-command.sh and must not overwrite accepted results.

Archive replay passed22/22; per-workload/raw-counts/buffer-selection CSV SHA256 are identical before/after relocation. Evidence: ../analysis-v2-20261012-1600/archived-path-validation.json.
