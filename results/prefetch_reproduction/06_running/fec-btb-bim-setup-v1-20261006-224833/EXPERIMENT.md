# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: fec-btb-bim-setup-v1-20261006-224833
- Status: `complete` (validated setup only; no formal matrix)
- Purpose: 设置在线 FEC 行 BTB+BIM 侧缓冲，并验证真实 TAGE/SC/loop 集成。
- Hypothesis or question: FEC 行提供 metadata + per-branch 2-bit BIM 输入，不能直接覆盖最终方向。
- Start time (ISO 8601 with timezone): 2026-10-06T22:54:00+08:00
- End time (ISO 8601 with timezone): 2026-10-06T23:19:10+08:00
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: pdip
- Source commit: c2ee5503a24e8c7c8a62c118b5d58c46dd38ffdc + source-built.patch (preexisting dirty work preserved)
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/source/build/X86/gem5.fast
- Binary SHA256: 05593d3e681fa7b0560ac85998c212254e989ce900e70a77503969caebc753a9
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/configuration/gem5-configs/svr-simpoint-run-x86.py; --ideal-fec-btb --ideal-fec-bim. FDIP+PDIP unified-trigger 512x8/tag10/train25%, BTB8192, targets2/mask4; TAGE_SC_L_64KB. Both added flags false by default.

## Scope and launch

- Workload/SimPoint list: SE synthetic fixture (TAGE and TAGE_SC_L_64KB); FS benchbase-noop SID0 only. No formal 11-workload launch in this setup.
- Warmup instructions: FS 100000; SE two phases separated by m5.stats.reset()
- Measurement instructions: FS 500000; SE assertions without simulated application cycles
- Per-workload timeout: SE120s; FS3600s
- Concurrency: 1 gem5 at a time; build32 jobs in a frozen independent source tree
- Launch command: see commands.json and commands below; build command uses source/ as cwd

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| bimSnapshots | core.branchPred.idealFecBtb (SE system.cpu, FS board.processor.cores1.core) | warmup_branches JOIN selections | FEC conditional branches with a captured BIM state | exact row count in measurement epoch |
| bimUnsupported | core.branchPred.idealFecBtb (SE system.cpu, FS board.processor.cores1.core) | warmup_branches JOIN selections | FEC conditional branches without a BIM interface | exact row count in measurement epoch |
| bimWarmupHits | core.branchPred.idealFecBtb (SE system.cpu, FS board.processor.cores1.core) | branches JOIN visits | FEC metadata hits using a side BIM state | exact row count in measurement epoch |
| bimPredictedTaken | core.branchPred.idealFecBtb (SE system.cpu, FS board.processor.cores1.core) | branches JOIN visits | Consumed side BIM input has a taken prediction bit | exact row count in measurement epoch |
| bimPredictedNotTaken | core.branchPred.idealFecBtb (SE system.cpu, FS board.processor.cores1.core) | branches JOIN visits | Consumed side BIM input has a not-taken prediction bit | exact row count in measurement epoch |
| bimTrainingUpdates | core.branchPred.idealFecBtb (SE system.cpu, FS board.processor.cores1.core) | bim_training | Committed conditional outcomes trained in online BIM history | exact row count in measurement epoch |
| bimColdHits | core.branchPred.idealFecBtb (SE system.cpu, FS board.processor.cores1.core) | branches JOIN visits | Consumed BIM states have no committed per-branch training | exact row count in measurement epoch |
| bimTrainedHits | core.branchPred.idealFecBtb (SE system.cpu, FS board.processor.cores1.core) | branches JOIN visits | Consumed BIM states have committed per-branch training | exact row count in measurement epoch |
| bimFinalDisagreements | core.branchPred.idealFecBtb (SE system.cpu, FS board.processor.cores1.core) | branches JOIN visits | Final direction differs from consumed BIM input | exact row count in measurement epoch |

### Smoke validation

- Smoke command: see copyable commands below
- Expected completion marker: SE: FEC BTB+BIM directed tests passed; metadata regression: Ideal FEC-BTB directed tests passed. FS: end of SimPoint interval.
- Expected values, bounds, or closure relations: all old visit/metadata lifecycle closures + BIM snapshots/training/hit closures defined below
- Smoke result and evidence: PASS; smoke/validation.json and smoke/benchbase-noop/pdip/simpoint-0/bim-validation.json; schema3/actual configured instance/final epoch checks all passed

## Formal acceptance gate

- Required completion marker for every workload: FS end of SimPoint interval; SE assertions pass exit0
- Required nonempty files: build.log; SE config.ini/json, stats.txt, SQLite; FS command, gem5.log, config.ini/json, stats.txt, SQLite
- Required database integrity checks: PRAGMA integrity_check = ok; schema3; counter/row closures; all 2-bit transitions consistent with committed actual outcomes
- Required residual-process check: no processes whose argv includes this experiment output directory
- Required completed/total count: 2/2 supported BIM SE, 1/1 real main BTB precedence, 1/1 metadata regression, 1/1 expected rejection (LocalBP), 1/1 short FS

## Analysis and outputs

- Completion-check command: see checker commands below
- Analysis/CSV command: validate_fec_btb_bim.py --out <run> --output <validation.json>; no performance normalization
- Figure command: python3 util/prefetch_reproduction/plots/04_btb_fec_btb/plot_fec_btb_bim_validation.py --summary /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/validation-summary.json --csv /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/validation-status.csv --figure /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/validation-status
- Expected per-workload tables/figures: validation JSON; exported warmup branch rows; setup status CSV/PNG/PDF; no speedup figure
- Normalization and GeoMean rule: not applicable; historical baseline only supplies frozen command inputs, never directions or comparable performance
- Known limitations and `unknown_or_overlap` cases: online trusted x86 instruction boundaries only; unknown boundaries remain uncovered; no indirect/return dynamic targets; ideal per-branch BIM removes aliasing in side state while preserving true destination indices; final TAGE/SC/loop may override BIM

## Final result

- Final status: validated setup complete; no formal performance result
- Completed/total: 6/6 simulator validation tasks; 19/19 evidence acceptance tests
- Failed or retried workloads: original shared-build attempt hit gem5py_m5 Permission denied during simultaneous external build; isolated source build selected
- Evidence links: commands.json; source-built.patch; source-files-sha256.json; preexisting-status.txt
- Interpretation: settings and instrumentation acceptance only
- Causal/performance claims and limits: none; requires a fresh authorized performance experiment

## Structure and training semantics

- Identity: thread + CR3/PCID + mode + CS base + source VA line + byte-verified code version. Each direct branch has PC/offset/type/length/target and optional BIM index/shared-hysteresis index/prediction/hysteresis bits.
- Initial unseen branch: seed BIM from the real running predictor, mark untrained/cold. Online committed outcomes update a per-branch saturating 2-bit counter. Prediction or squash never trains it. This is an ideal alias-free side model, not a copy of full TAGE state or baseline replay.
- PDIP base/mask selection captures the latest online state into the FEC line. Repeated selection preserves learned state. An existing selected entry is kept current at commit. Warmup state survives stats reset; code-version changes prevent stale reuse.
- BAC main BTB -> victim -> FEC metadata. With enableIdealFecBim, only the FEC fallback supplies BIM to full TAGE/alternate/SC/loop prediction. Normal BTB hits continue normal prediction. No write/import into the normal BIM table and no extra update to speculative GHR/PHR/RAS or normal predictor tables.
- DB schema3 keeps selections/visits/branches/demands/epochs and adds warmup_branches and bim_training. Missing fields never mean zero.
- Closure: bimPredictedTaken+bimPredictedNotTaken=bimWarmupHits; bimColdHits+bimTrainedHits=bimWarmupHits; bimWarmupHits<=metadataHits; bimFinalDisagreements<=bimWarmupHits. Snapshots+unsupported = selected direct-cond rows; training count equals current-epoch bim_training rows. Each before/after counter is in [0,3] and follows saturating +/-1. All old FEC visit, source, direction, hit lifecycle, coverage, timestamp and demand relations remain required for the short FS.
- Formal acceptance requires a separately authorized complete 11-workload run and matching-binary baseline for any normalized performance claim. No formal matrix is launched here.

## Copyable commands (run from /data1/GB/gem5)

```sh
scons -C /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/source build/X86/gem5.fast -j32 PYTHON_CONFIG=python3.12-config
gcc -nostdlib -no-pie -Wl,-Ttext=0x400000 -o /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/fixture.elf /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/ideal_fec_btb_fixture.S
timeout 120 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/source/build/X86/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/directed-scl /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/test_fec_btb_bim.py /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/fixture.elf --predictor scl
timeout 120 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/source/build/X86/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/directed-tage /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/test_fec_btb_bim.py /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/fixture.elf --predictor tage
timeout 120 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/source/build/X86/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/directed-metadata /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/test_ideal_fec_btb.py /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/fixture.elf
timeout 120 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/source/build/X86/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/directed-unsupported /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/test_fec_btb_bim.py /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/fixture.elf --predictor unsupported
```

- Build retry 1: independent snapshot lacked util/cpt_upgrader.py used by checkpoint tag generation; included util/ and rebuilt before any gem5 launch.

- Build accepted: isolated source/build/X86/gem5.fast, Python3.12, 32 jobs; build.log ends with scons: done building targets.

- Directed fixture retry: first C++ assertions passed at tick0 but gem5 suppresses statistics dump at tick0. The v2 fixture advances exactly one tick before assertions. Only directed-*-v2 passes are statistic acceptance evidence; tick0 outputs are functional diagnostics only.

## Short FS validation launch (no formal matrix)

- Prepared at 2026-10-06T23:07:36+08:00; manifest verifies exactly benchbase-noop SID0, 100K warmup/500K measurement, 3600s timeout, one job, both ideal flags.
- Accepted binary SHA256: 05593d3e681fa7b0560ac85998c212254e989ce900e70a77503969caebc753a9.
- Frozen baseline inputs are configuration references only. Different binary prohibits normalized performance comparisons.

```sh
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke > /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke-runner.log 2>&1
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/run_ideal_fec_btb.py validate --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/validate_fec_btb_bim.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke/benchbase-noop/pdip/simpoint-0 --output /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke/benchbase-noop/pdip/simpoint-0/bim-validation.json
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/export_fec_btb_bim.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/smoke/benchbase-noop/pdip/simpoint-0 --csv /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/fec-btb-bim-bundles.csv --latest
FEC_BIM_VALIDATION_REFERENCE=/data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/directed-scl-v2 python3 -m unittest discover -s util/prefetch_reproduction/plots/04_btb_fec_btb -p test_fec_btb_bim_validation.py -v
python3 -m unittest discover -s util/prefetch_reproduction/plots/04_btb_fec_btb -p test_ideal_fec_validation.py -v
```

## Accepted validation evidence

- Isolated build passed; C++ and frozen configuration SHA checks found no mismatches after smoke. The running binary was not the shared build/X86/gem5.fast.
- TAGE and TAGE-SC-L v2 directed runs passed real emitted-counter/schema3 SQL validation, including stats reset with learned state retained. The separate real main BTB path passed in directed-main-v3 using --prime-main.
- Metadata regression and expected LocalBP rejection passed. The original tick0 runs remain functional diagnostics only.
- 9/9 BIM evidence gates and 10/10 existing metadata acceptance gates passed. First evidence-test copy omitted the SQLite WAL; changed only the test harness to use SQLite backup. This did not change instrumentation or invalidate simulator evidence.
- FS benchbase-noop SID0 completed with end of SimPoint interval at 500002 committed instructions (500K +/-12 gate), exact generated target board.processor.cores1.core, exact PDIP unified-trigger configuration and expected TAGE_SC_L_64KB.
- All old metadata visit/event/demand/direction/lifecycle/time closures and new BIM snapshot/consumption/training/index closures passed. metadataMismatch=0, readFailures=0, bimUnsupported=0, unresolvedMetadataHits=0; SQLite integrity=ok.
- No owned gem5 or runner processes remain. Simulator checks 6/6; formal 11-workload matrix not started.
- Export: 1474 latest-selection branch bundles, including 844 DirectCond bundles; base and mask sources both present. Nonconditional BIM fields are empty. Export is a selection snapshot, not the state after every later commit; consumed state lives in branches and update history in bim_training.
- Export query retry: the original correlated max query was stopped before completion; a grouped max plus primary-key join completed in under one second. Raw simulator evidence was unchanged.
- Frozen runnable scripts: runtime/util/prefetch_reproduction/plots/04_btb_fec_btb, plus runtime/util/prefetch_reproduction/pdip_baseline.py; tool-files-sha256.json. Set IDEAL_FEC_BTB_ROOT=/data1/GB/gem5 when running archived tools.
- Retain setup at the recorded path so the immutable binary/config and original launch argv remain resolvable. This setup is not a registered reusable performance baseline.

| Workload | BIM snapshots | BIM consumption | Cold | Trained | BIM taken | BIM not taken | Commit training | Final/BIM disagreements |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| benchbase-noop SID0 (100K/500K smoke) | 275746 | 21346 | 2800 | 18546 | 1076 | 20270 | 209384 | 1460 |

```sh
timeout 120 /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/source/build/X86/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/directed-main-v3 util/prefetch_reproduction/plots/04_btb_fec_btb/test_fec_btb_bim.py /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/fixture.elf --predictor scl --prime-main
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/validate_fec_btb_bim.py --out /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/directed-main-v3 --directed --output /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/directed-main-v3/validation.json
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/plot_fec_btb_bim_validation.py --summary /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/validation-summary.json --csv /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/validation-status.csv --figure /data1/GB/gem5/results/prefetch_reproduction/06_running/fec-btb-bim-setup-v1-20261006-224833/validation-status
```

- Status table/figure: [CSV](validation-status.csv), [PNG](validation-status.png), [PDF](validation-status.pdf). Bundle evidence: [CSV](fec-btb-bim-bundles.csv). The figure is acceptance status only; speedup and IPC-growth are not established by this short run.
