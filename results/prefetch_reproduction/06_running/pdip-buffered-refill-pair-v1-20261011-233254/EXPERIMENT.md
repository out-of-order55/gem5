# Experiment record

Experiment ID: `pdip-buffered-refill-pair-v1-20261011-233254`
Status: running; user launched T0 at `2026-10-12T09:10:25+08:00`; buffer-on awaits original sequential launcher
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
