# Experiment record

## Identity and timing

- Experiment ID: `pdip-source-line-smoke-20261013-145928`
- Status: `build passed; unit/smoke validation pending`
- Purpose: 修正buf训练key为redirect源分支行，时间取该动态分支自身源FTQ查询；保留每FTQ自身查表及miss-refill+10cycles。
- Hypothesis or question: FTQInsert保存实际key/tick，Fetch在源FTQ移除前复制到DynInst，redirect只绑定匹配源分支的原始查询；目标FTQ不得覆盖key/time。按源查询时间比较所有最多6个候选。
- Start time (ISO 8601 with timezone): `2026-10-13T14:59:28.614988+08:00` (Asia/Shanghai); tests execution recorded separately.
- End time (ISO 8601 with timezone): pending smoke acceptance.
- Replacement experiment, if rejected: formal `pdip-ftq-lookup-buf-v1-20261013-141022` rejected/stopped/deleted due successor binding; rejection evidence in rejected-formal.json. No replacement formal scheduled.

## Source and binary

- Repository branch: `pdip`
- Source commit: `f4e1fab239d2e6a01c6b74930b589407b7a25725` plus this task patch and preserved unrelated dirty work; pre-edit/ and task.patch retain boundary.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/binary/gem5.fast`; copied from actual built build/X86/gem5.fast after successful build.
- Binary SHA256: d485ba83d7815cc6dc4b5b25f339bb00914c8d59b7426f676effe705e9cc1c30
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py; FDIP+PDIP unified-trigger,512×8,tag10,training25%,BTB8192,buffer6,queue-margin10cycles,ignore_returns=true; block keys,direct encoding,no source-relative/timely/FEC/victim/SQLite.

## Scope and launch

- Workload/SimPoint list: compression functional checkpoint SID0; buffer-on/off tests only,2 tasks.
- Warmup instructions: no separate warmup in short test.
- Measurement instructions: test-insts100000 per arm, one core1 macro instruction interval; not formal measurement.
- Per-workload timeout:120seconds.
- Concurrency:1; sequential two-arm short tests; build-j16.
- Launch command: frozen env+argv in smoke-commands.json; tests only.

```bash
cd /data1/GB/gem5
PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/configuration/svr-simpoint-run-x86.py python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/runner/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile buffered-trigger --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/buffer-on
PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/configuration/svr-simpoint-run-x86.py python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/runner/run_prefetchers.py --checkpoint-kind functional --config pdip --pdip-profile baseline --pdip-buffered-trigger-queue-margin 10 --workload compression --test-insts 100000 --jobs 1 --timeout 120 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/buffer-off
```

## Statistics to validate

Core1 PDIP=`board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; CPU=`board.processor.cores1.core`. One/final short-test stats block. Servicecore0/core2 have no FTQ and source evidence missing when they admit redirects. Source FTQ/DynInst snapshots are dynamic identities,not latest-per-PC guesses.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| pdipLookupKey/Tick -> pdipSourceLookupKey/Tick/FtqId -> tableKey/lookupTick | FTQ/DynInst/buffer | FTQInsert,Fetch,FetchRedirect | exact dynamic source query evidence survives FTQ removal | tableKey=source branch key; query key must match source;queryTick<=redirectTick; successor/different key/future time rejected by productionhelper tests |
| bufferedTriggerLookups | each PDIP | redirect admission,sole stats | CHANGED: source query bound at admission,not successor FTQ | bound>0 core1 buffer-on;all bufferoff zero;source closure below |
| bufferedTriggerSourceLookupMissing | each PDIP | redirect admission | NEW: no sourceFTQ snapshot | servicecore missing=observed,core1 nonnegative; bound+missing+mismatch=observed |
| bufferedTriggerSourceLookupMismatch | each PDIP | redirect admission | NEW: sourceFTQ queried different key or invalid future time | >=0; missing/mismatch remains timing-unavailable and cannot be selected;unit tests cover mismatches |
| bufferedRedirectSeen/Observed/Ignored/Rejected/Duplicate | each PDIP | redirect admission | disposition of applied dynamic redirects | seen=observed+ignored+rejected+duplicate;dedup/squash/return coverage |
| bufferedTriggerSelected/TimelySelected/Fallback/LeadCycles | core1 PDIP | refill selector | latest sourcequery satisfying measuredservice+10;earliest validpre-miss fallback | selected=timely+fallback=samples=sum numericbins;unordered queries/tie/overflow/exact10cycle boundaries tested |
| ftqInsertions/tableLookups/branchBlockLookups/nipLookups | core1 PDIP | FTQInsert/query | sourcekey fix does not gate anyFTQ query | tableLookups=ftqInsertions=branchBlockLookups+nipLookups |
| bufferedTriggerNoSourceLookups/NoSourceTraining/OriginalRedirect; lastTakenTriggers | core1 PDIP | query andtraining gates | no currentredirect still queries;missing source timing excludes training candidate | noSourceLookups>0 smoke;lastTakenTriggers=0 buffer-on;fallback requiresvalid original source evidence |
| prefetchMetricsV2 | core1 FDIP/PDIP/Multi/L1I | final/sole stats | request/cohort stage andoutcome counters | configured instances;candidate/translation/PFQ/dequeue/outcome/shared-demand/requestor lifecycle closure |
| SQL fields | none | SQLoff | noSQL changes | noSQLiteexpected |

### Smoke validation

- Smoke command: launchcommands above; analyze with `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/analysis --redirect-events --queue-margin 10 --ftq-lookup --source-lookup`.
- Expected completion marker: exactly one `end of short instruction test` per arm;exit0,no timeout/cancel/fatal/panic/assert.
- Expected values, bounds, or closure relations: core1 sourcebound>0;observed=bound+missing+mismatch for allPDIPs;bufferoff all dedicatedcounters0;FTQ query1:1;selection/histogram andV2 closure. No assumptionall source branches werequeried: BTBmiss/interior unqueriedsource rows explicitmismatch.
- Smoke result and evidence: pending build/unit/two100Ktests; recordbelow afteracceptance.
- Build: `scons build/X86/gem5.fast build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt -j16`.
- Unit: `build/X86/mem/cache/prefetch/pdip_buffered_trigger.test.opt`;27source/query/order/squash/admission/margin tests expected after codefinalization.

## Formal acceptance gate

- Required completion marker for every workload: `end of short instruction test` forthistest; formalnotauthorized,nolaunch.
- Required nonempty files: gem5.log,stats.txt,config.json,config.ini,command.json,exit-status.json;onefinalblock,core1macroinsts100K.
- Required database integrity checks: noDBbecauseSQLdisabled.
- Required residual-process check: no task-ownedrunner/gem5aftertests;rejectedoldformalgroup noresidual.
- Required completed/total count:2/2testarms;configuredsource/binaryhashunchanged,sourcebinding/FTQquery/selection/V2closurespassed.

## Analysis and outputs

- Completion-check command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-smoke-20261013-145928/analysis --redirect-events --queue-margin 10 --ftq-lookup --source-lookup`.
- Analysis/CSV command: samevalidator,explicitroot/out.
- Figure command: samevalidatorproducesPNG/PDF;reviewselection-smoke.png.
- Expected per-workload tables/figures: analysis/per-workload.csv,validation.json,selection-smoke.png/.pdf;build.log,unit-tests.log,configured-source-sha256.json,binary-sha256.txt,task.patch,residual-processes.json.
- Normalization and GeoMean rule: none;smokecountersverifyimplementationonly,noperformanceclaim.
- Known limitations and unknown_or_overlap cases: sourcequerymissing/mismatchprecludesvalidtiming;doesnotinventtargettick. Source FTQ maynot havequeriednewlydetectedinteriorbranchline. Querytimingmaypredateknownredirect;trainingperformedretrospectivelyatFEC,notinstantaneousprefetchfromcurrentmiss. Same6entryrefillhistory,fixed10margin;noadaptivePQ/candidatefreezing. Onlyunified-triggerblock/directprofiletested;context/source-relativeuntested.

## Final result

- Final status: pendingbuild/tests.
- Completed/total:0/2.
- Failed or retried workloads: noneexecutedyet.
- Evidence links: task.patch,pre-edit/,rejected-formal.json; build/unit/testsaftercompletion.
- Interpretation: source-linefixrequiresbuildandsmokeacceptanceseparatelyfromformalIPC.
- Causal/performance claims and limits: noformalIPCclaims;oldwrongbindingmeasurementinvalidandexcluded.
