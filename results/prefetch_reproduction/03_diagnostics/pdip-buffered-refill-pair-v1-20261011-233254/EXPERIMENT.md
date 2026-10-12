# Experiment record

Experiment ID: `pdip-buffered-refill-pair-v1-20261011-233254`
Status: measurements complete22/22; analysis v2 evidence acceptance passed; T0 supervisor orphaned record retained
Preflight: `2026-10-11T23:37:04+08:00`

This parent groups two user-launched wrapper experiments,`t0` and `buffer-on`; each has a completed template in its `EXPERIMENT.md`. Same frozen binary,source snapshot,configuration,runner,selection and recorded external inputs. See `provenance.json`.22runs,10Mwarmup+100Mmeasurement,timeout24000,jobs16cap,armssequential.

```bash
cd /data1/GB/gem5
PDIP_RUN=results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254
for arm in t0 buffer-on; do
  util/prefetch_reproduction/run_experiment.sh run \
    --out "$PDIP_RUN/$arm" --expected-runs 11 --jobs 16 \
    --interval 30 --wall-timeout 604800 -- \
    python3 "$PDIP_RUN/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py" \
    --root "$PDIP_RUN" --arm "$arm" --jobs 16 --timeout 24000 || break
done
```

```bash
python3 results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_buffered_refill_pair.py --root results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254 --out results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/analysis
```

Finalsmoke2/2andunit9/9passed. Formalpairedanalysis is not yet validated on this new matrix. No performance claim.


Launcher correction (2026-10-12): `launch-user.sh --resume` now handles existing status records. A live original launch shell is detected and monitored without scheduling a second arm; otherwise existing arms use wrapper `run --resume`, and only absent arms receive new `run` commands. Concurrent updated launch shells are blocked by flock. Stopped/dead runs are not restarted or overwritten. Eight mocked wrapper scenarios and `sh -n` passed; see `launch-resume-validation.json`. Frozen binary/config/runner/input hashes are unchanged.

```bash
cd /data1/GB/gem5
sh results/prefetch_reproduction/06_running/pdip-buffered-refill-pair-v1-20261011-233254/launch-user.sh --resume
```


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

Archive replay passed22/22; per-workload/raw-counts/buffer-selection CSV SHA256 are identical before/after relocation. Evidence: analysis-v2-20261012-1600/archived-path-validation.json.

Read-only architecture/data diagnosis2026-10-12: diagnosis-20261012-1635/diagnostic-validation.json validates22/22 original rawfilehashes and matched-refill selection partition. py_compile passed,figure checked. Whole-workload diagnostic CSV and copyable analysis/figure command recorded in unified EXPERIMENT_RESULTS.md. No new simulator run,source,binary,instrumentation changes. Source checked against frozencommit+patch. Limit: no final-training cohort or per-request selector-to-outcome causal link.
