# Experiment record

Experiment ID: `pdip-buffered-refill-pair-v1-20261011-233254`
Status: incomplete pair; T0 raw11/11,wrapperorphaned;buffer-on0/11,notlaunched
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
