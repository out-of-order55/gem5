# UDP and D-JOLT Reproduction

This directory documents the gem5 implementation and the Tomcat SimPoint
experiment. The implementations are based on the public Scarab v2.0 source at
commit `ada6624503f286721dfe1d651d122e8efd4375af`.

| Mechanism | Paper/open-source design | gem5 implementation |
| --- | --- | --- |
| FDIP | FTQ candidates, virtual-address translation, squashable PFQ | `src/mem/cache/prefetch/fdp.*` |
| UFTQ | Runtime FTQ-depth controller using AUR, ATR, or their combined model | `src/mem/cache/prefetch/uftq.*` |
| UDP | Confidence-gated FDIP with 1/2/4-line Bloom useful-set and Seniority-FTQ | `src/mem/cache/prefetch/udp.*` |
| D-JOLT | FIFO_RETCNT; short `(histlen=4,distance=4)` and long `(7,15)` predictors; shared extra miss table; cache-line based fallback stream prefetcher | `src/mem/cache/prefetch/d_jolt.*` |

`UtilityDirectedPrefetcher` is a subclass of
`FetchDirectedPrefetcher`. It observes and filters the exact FDIP FTQ
candidates; the FDIP implementation records each issued request's virtual
candidate and physical cache-line address so L1I useful/unused feedback is
attributed to the correct utility-cache entry.
UDP follows the paper's 8 KiB Bloom useful-set design. High-confidence FDIP
candidates issue normally; confidence-identified off-path candidates issue
only after a useful-set hit.

`DistantJoltPrefetcher` listens to the O3 `Fetch` probe, which includes
wrong-path fetched control instructions, and to L1I hit/miss probes. It is
always configured beside FDIP, not in place of it.

## Design correspondence

### UFTQ

`UtilityFetchTargetQueuePrefetcher` retains FDIP's prefetch stream and
controls only the O3 FTQ's effective capacity. The configured
`numFTQEntries` remains the physical per-thread capacity; UFTQ can reduce the
runtime capacity without dropping resident targets, so the BAC stalls until
the queue naturally drains below the new limit. The paper's 1,000-prefetch
feedback interval, initial depth 32, and AUR+ATR polynomial are defaults.

The controller measures useful/(useful+unused) L1I prefetches as AUR. It
counts a prefetched L1I demand hit as timely and a demand that finds its FDIP
request still in the miss queue as late. The standalone `aur` and `atr`
policies tune their respective targets directly. The default `aur_atr` policy
first finds `QD_AUR`, then `QD_ATR`, and applies the paper's regression:

```
FTQ = -0.34 QD_AUR + 0.64 QD_ATR + 0.008 QD_AUR^2
      + 0.01 QD_ATR^2 - 0.008 QD_AUR QD_ATR
```

`max_depth` must not exceed the O3 CPU's physical `numFTQEntries`; configure
that value to at least 64 for the default UFTQ settings.

### UDP

The paper's primary UDP configuration and the Scarab v2.0 artifact use a
confidence-gated Bloom useful-set. The gem5 implementation applies that policy
at the equivalent FDIP candidate point:

| Scarab/UDP behavior | gem5 counterpart |
| --- | --- |
| FDIP produces a candidate cache line from its fetch-target queue. | FetchDirectedPrefetcher::notifyFTQInsert() calls the derived allowPrefetch() hook. |
| Low/medium/high branch confidences add 2/1/0 to a score; an above-threshold score identifies the off path (Scarab threshold 15). | TAGE-SC-L confidence is propagated through BPredUnit and consumed per FTQ target. Taken predictions that miss the BTB also force the following target off path. |
| On-path candidates issue unconditionally; off-path candidates require a useful-set hit. | allowPrefetch() queries the useful-set only for confidence-off-path FTQ targets. |
| Three Bloom filters store 1-line (16K bits), 2-line (1K bits), and 4-line (1K bits) regions using six hashes. | BloomFilter plus the recent eight-candidate stream compressor. |
| Learn a useful candidate only when a correct-path instruction retires from a matching Seniority-FTQ block; remove on a pipeline flush. | Commit and FTQSquash probes maintain the bounded Seniority-FTQ. |
| Clear a full filter when unused-prefetch ratio exceeds the paper threshold. | Per-filter insertion counters and bloom_clear_unuseful_ratio=0.75. |

The useful-set and Seniority-FTQ use the cache-line index used by FDIP's
candidate stream. L1I eviction feedback is used only for the Bloom-filter unused-ratio
clearing policy; it does not train individual candidates.

### D-JOLT

The D-JOLT implementation follows Scarab's public 8 KiB comparison setup:

| Scarab/D-JOLT behavior | gem5 counterpart |
| --- | --- |
| Update FIFO_RETCNT on conditional, indirect, repeat, and return controls at fetch time. | O3 Fetch probe in onFetch() filters isCondCtrl(), isIndirectCtrl(), and isReturn(). |
| Short (history=4, distance=4) and long (7,15) rolling signatures. | SignatureGenerator plus SignatureQueue instances. |
| 32-set/4-way short table, 64-set/4-way long table, shared 256-set/4-way extra table; two 8-line vectors per entry. | MissTable instances and MissInfo. |
| Fixed 31-entry upper-bit compression table. | UpperBitTable. |
| Capture only L1I demand misses with their delayed signatures; write the tables only when the associated fetch instruction commits, and discard entries on a squash. | L1I, Fetch, Commit, and squash probes maintain the pending-miss queue. |
| 16-entry training and 16-entry monitoring stream fallback, with 2-line window/distance and degree 2. | StreamPrefetcher, using cache-line addresses exactly as Scarab does. |

`--d-jolt` keeps the historical FDIP+D-JOLT configuration. For an isolated
D-JOLT run, use `--config pure-d-jolt`; this passes `--pure-d-jolt` and creates
only `DistantJoltPrefetcher` in the L1I `MultiPrefetcher` while retaining the
decoupled frontend needed by its Fetch probe.

Run the full experiment with:

```bash
bash /data1/GB/gem5-svr-bench/scripts/run-tomcat-prefetchers.sh
```

The script restores
`results/amd64-java/simpoint-checkpoints/dacapo-tomcat/cpt.SimPoint0`, warms
100M instructions, measures 100M instructions, and runs FDIP, PDIP, EIP,
UDP, and FDIP+D-JOLT. It writes per-run logs and `stats.txt` files under
`results/amd64-java/prefetch-reproduction/dacapo-tomcat-simpoint0`, followed
by `results.csv`, `results.json`, `ipc.png`, and `speedup.png`.
It also writes `validation.json`, after checking that every log reached the
normal interval-complete marker without a fatal/panic, every run has warmup
and measurement statistic blocks, the final block has exactly 100M
instructions, and the recorded L1I prefetcher components match the requested
configuration.
The structured results record the exact measured instruction count, cycles,
IPC, aggregate L1I prefetch requests/useful requests, prefetch accuracy,
coverage, prefetches per kilo-instruction, estimated 64-byte-line traffic,
request hits in cache/MSHR/write-buffer (late prefetches), and L1I demand
hit/miss counts. The
`MultiPrefetcher` aggregate is used for request traffic, while useful/unused
feedback is summed only across its immediate children; this avoids both the
missing top-level feedback in gem5 and double-counting an FDIP+D-JOLT run.

## Launch and monitor a formal experiment

Use `run_experiment.sh` as the outer launcher for a formal matrix. It checks
that the timestamped `06_running/<experiment>` directory contains a filled
`EXPERIMENT.md`, records the exact inner runner command, and supervises its
process group. It periodically counts `gem5.log` files that contain the
configured completion marker and have a nonempty `stats.txt`.

From `/data1/GB/gem5`, a foreground launch is:

```bash
./util/prefetch_reproduction/run_experiment.sh run \
  --out results/prefetch_reproduction/06_running/example-20261007-210000 \
  --expected-runs 77 --jobs 16 --interval 30 \
  -- python3 util/prefetch_reproduction/run_prefetchers.py \
  --config fdip --config pdip --jobs 16 \
  --out results/prefetch_reproduction/06_running/example-20261007-210000
```

The outer launcher writes `run-status.json`, `launch-command.sh`,
`launcher.log`, and `progress.log` in the output directory. To inspect a run
started from another terminal, use:

```bash
./util/prefetch_reproduction/run_experiment.sh status \
  --out results/prefetch_reproduction/06_running/example-20261007-210000 \
  --follow --interval 30
```

The progress line reports `complete/expected`, discovered logs, incomplete
jobs, failed jobs, and pending jobs. The wrapper exits successfully only when
the runner exits with code zero and every expected job has the completion
marker and a nonempty `stats.txt`; the final experiment acceptance checks in
`AGENTS.md` still apply.

## PDIP figure experiments

The four entry points below are self-contained wrappers located in the gem5
tree. They launch the current checkout's `build/X86/gem5.fast` with
`gem5-configs/svr-simpoint-run-x86.py`. Kernel, disk image, SimPoint metadata,
and checkpoints are provided read-only by
`/data2/cpu_workload/gem5/server_workload`; this checkout runs the PDIP scripts. Results
and generated graphs are written below
`/data1/GB/gem5/results/prefetch_reproduction/`.
The scripts use the paper's 10M-instruction warmup and 100M-instruction
measurement. Every gem5 job runs in its own process group; Ctrl-C or SIGTERM
terminates all active groups, including their child processes.

```bash
cd /data1/GB/gem5

# Figure 12: FEC-stall reduction for PDIP(44) and EIP(46) vs FDIP
./util/prefetch_reproduction/run_fig12.sh

# Figure 12 on the selected quick SimPoint for each workload
./util/prefetch_reproduction/run_fig12.sh \
  --quick-points /data1/GB/gem5/results/quick-max-speedup-warm10m-measure100m/quick-points.csv \
  --out /data1/GB/gem5/results/fig12-quick-fec \
  --jobs 8

# Figure 13: PDIP table-associativity sensitivity (512 sets, 2/4/8/16 ways)
./util/prefetch_reproduction/run_fig13.sh

# Figure 14: IPC speedup at six BTB sizes (4K through 128K entries)
./util/prefetch_reproduction/run_fig14.sh

# Figure 16: issued prefetch-trigger distribution
./util/prefetch_reproduction/run_fig16.sh
```

All four figure runners accept `--checkpoint-kind simpoint|functional`.
SimPoint is the default and reads `results/<family>/simpoint-checkpoints`.
`run_fig12.sh` also accepts `--quick-points` to select the `sid` listed for
each workload (or the highest-speedup row from a per-SimPoint speedup CSV),
and `--out` to keep the resulting matrix separate from the default `fig12`
directory. FEC monitoring is enabled automatically for every Figure 12 run.
The Figure 12 runner fixes the baseline BTB at 8K entries and configures
EIP(46) as a 4K-entry, 16-way physical-address table with a 40-entry history
buffer. These are the settings stated for the PDIP comparison; do not compare
the old 16K-BTB/EIP-8K results against the paper figure.

The EIP model records an L1I access at fetch, but changes its history/table
state and issues prefetches only when the matching instruction commits. A
miss that fills before retirement retains its timestamp and trains only after
that commit. The fetch-to-commit association is a fixed 512-slot ring (one
32 KiB L1I's worth of 64-byte lines), so these probes add bounded O(1) work
without an instruction-sized event queue. `pendingAccessEvictions`,
`committedAccesses`, and `deferredFillTraining` in `stats.txt` expose that
bridge. Run this revised model into a new directory, for example:

The EIP lifetime structures follow the paper's practical limits: PQ=32,
in-flight timing-MSHR metadata=10, and filled-L1I feedback metadata=512.
When the ten timing-MSHR records are occupied, the next prefetch remains in
the PQ until a fill or drop releases a record. The filled-L1I record keeps
only the source reference and access bit; issue timestamps and history
positions are discarded after training.

```bash
./util/prefetch_reproduction/run_fig12.sh \
  --quick-points /data1/GB/gem5/results/fig12-quick-fec-stall/quick-points.csv \
  --out /data1/GB/gem5/results/fig12-quick-fec-stall-commit-eip --jobs 8
```

The existing `fig12-quick-fec-stall` matrix predates this commit-gated EIP
path and remains useful only as the previous implementation's measurement.
Functional mode reads `wkdir/<family>/checkpoints`, stages the flat
`m5.cpt`/COW/PMEM checkpoint into the runner's expected
`<workload>/cpt.SimPoint0` layout, and writes results under
`results/prefetch_reproduction/fig{12,13,14,16}-functional` so the two
matrices cannot be mixed. For example:

```bash
python3 util/prefetch_reproduction/run_fig16.py \
  --checkpoint-kind functional --workload tomcat.dacapo-new --jobs 1
```

The same option is available in `check_workloads.py`; use it with
`--instructions 1000` for a short restore check before a full run.
`plots/03_diagnostics/plot_all.py --checkpoint-kind functional` regenerates plots from the
functional result directories without starting gem5.

The supported non-paper functional set excludes `nodeapp` and
`nodeapp-nginx`, which require their dedicated direct-services flow:

```bash
./util/prefetch_reproduction/run_prefetchers.sh \
  --non-paper --checkpoint-kind functional --jobs 4
```

This runs `compression`, `hashing`, `libc`, `mediawiki`, `mediawiki-nginx`,
`proto`, `stl`, `swissmap`, and `tcmalloc` with all five prefetcher
configurations. Use `check_workloads.py --non-paper --checkpoint-kind
functional` for short restore checks.

Set the warmup and measured instruction counts independently with
`--warmup-insts` and `--measurement-insts`:

```bash
./util/prefetch_reproduction/run_prefetchers.sh \
  --non-paper --checkpoint-kind functional --jobs 4 \
  --warmup-insts 10000000 --measurement-insts 100000000
```

When changing either interval, use a new `--out` directory or add `--force`;
otherwise an existing nonempty `stats.txt` is treated as a completed job.

To run all five implemented prefetchers in one matrix, use:

```bash
./util/prefetch_reproduction/run_prefetchers.sh \
  --checkpoint-kind simpoint --jobs 4
```

This runs `fdip`, `pdip`, `d-jolt`, `eip`, and pure `udp`. Add
`--config pure-d-jolt` for isolated D-JOLT, `--config udp-uftq` for the
combined UDP+UFTQ variant, or repeat
`--config` to select a subset. Functional checkpoints use the same command
with `--checkpoint-kind functional` and write to a separate result directory.

To run one representative high-gain SimPoint per workload, pass the existing
per-SimPoint speedup CSV. The runner selects the highest complete
`speedup_over_fdip_pct` row for each workload, writes the selected points to
`quick-points.csv`, and uses the selected `sid` for every requested
configuration:

```bash
./util/prefetch_reproduction/run_prefetchers.sh \
  --quick-points /data1/GB/gem5-svr-bench/results/prefetch-reproduction/pdip-workloads-udp-uftq-warm100m-measure100m/summary/per-simpoint/per-simpoint-speedup.csv \
  --out /data1/GB/gem5-svr-bench/results/prefetch-reproduction/quick-max-speedup-warm10m-measure100m \
  --config fdip --config pdip --config udp-uftq \
  --config eip --config d-jolt \
  --warmup-insts 10000000 --measurement-insts 100000000 --jobs 8
```

Use `--dry-run` first to print the selected `--sid` values without launching
gem5. Incomplete FDIP/candidate pairs are absent from the source CSV and are
not selected.

For a direct paper-workload run, `run_paper_parallel.py` accepts both
SimPoint and functional checkpoints. SimPoint checkpoints remain the default;
select a `wkdir` functional checkpoint and run PDIP alone with:

```bash
python3 run_paper_parallel.py \
  --checkpoint-kind functional --config pdip --jobs 4
```

Functional runs default to `results/paper-functional`; SimPoint runs keep the
`results/paper-parallel` default. Use `--workload` repeatedly to select a
subset, or `--out` to choose another result directory. Warmup and measurement
instructions can be controlled independently:

```bash
python3 run_paper_parallel.py \
  --checkpoint-kind functional --config pdip \
  --warmup-insts 1000000 --measurement-insts 5000000
```

The short `--test-insts` mode remains available for restore checks and cannot
be combined with custom warmup or measurement intervals.

Each script also accepts `--dry-run` to print all gem5 commands without
running simulations, `--force` to rerun existing jobs, and
`--skip-run` to regenerate CSV/PDF/PNG files from completed results. The
optional `--workload NAME` (repeatable), `--max-weight-only`, and `--jobs N`
options are useful for a quick subset or highest-weight SimPoint check before
launching the full matrix. `--timeout SECONDS` controls the per-SimPoint
limit (default: 7200; `0` disables it). The runner rejects concurrent use of
the same output directory so an active run cannot be overwritten.

Incomplete job directories are automatically retried; completed jobs with a
valid `stats.txt` are reused. Checkpoints and SimPoint data default to
`/data2/cpu_workload/gem5/server_workload`: checkpoints are under
`checkpoints/{simpoint,functional}/{amd64,amd64-java}/<workload>` and cluster
files under `simpoints/clusters/{amd64,amd64-java}/<workload>`.
Kernel/disk images are under `kernel/<family>/kernel` and
`disk/<family>/disk.img` in the same data root. Historical results remain
under `/data1/GB/gem5-svr-bench`. Set `SERVER_WORKLOAD_ROOT` or
`PDIP_CKPT_ROOT` (higher priority) to override the input root,
`PDIP_BENCH_ROOT` to override the historical checkout and legacy image fallback,
and `PDIP_GEM5_BIN` or `PDIP_GEM5_CONFIG` to override the simulator or
configuration. Legacy checkout and direct paper-bundle checkpoint layouts
remain supported. Historical frozen launch records retain their original
paths; prepare a new experiment directory for migrated inputs.

### Prefetch Metrics V2

FDIP, PDIP and CRFT emit a named `prefetchMetricsV2` group at each configured
child path. The MultiPrefetcher group sums additive child counts; its demand
denominator is shared with every child and must not be summed across them.
Find paths and types in the actual `config.json`, rather than assuming
`prefetchers0/1` ordering. The observer measures actual timing instruction-read
requests, including speculative fetches; it does not claim committed-use
accuracy. Predictor feedback and legacy statistics remain separate.

| Layer | Counters | Meaning and closure |
| --- | --- | --- |
| Candidate cohort | candidates, candidateMerged, candidateFiltered, translationStarted, physicalCandidates | C=merged+filtered+translationStarted+physicalCandidates; candidates are examined target lines, not all predictor lookups |
| Translation/PFQ | translationSuccess/Failed/Pending, translationTicks; pfqEnqueued/Dequeued/Canceled/Pending, pfqWaitTicks, preQueueDropped | Cohort begins with request creation inside ROI; started=success+failed+pending; enqueued=dequeued+canceled+pending; physical+success+failed=enqueued+preQueueDropped |
| Cache admission | dequeued Q, accepted A, duplicateDropped D and cache/MSHR/WB bins | Q=A+D; duplicate admission drops are not late uses |
| Accepted outcomes | timelyUseful T, lateUseful L, unused N, otherClosed O, unknown X, pending P | A=T+L+N+O+X+P; outcomes are mutually exclusive per dynamic accepted request |
| Late reasons | lateMshr, lateReady | L=lateMshr+lateReady; demand before MSHR service or before resident whenReady respectively |
| Other reasons | otherInvalidated, otherNoFill, otherError | O=sum(reason bins); no-allocation response that actually serves demand can still be late useful |
| Carry-in | carryInTimely, carryInLate, carryInClosed | Live pre-reset requests retain identity but are excluded from ROI accepted outcomes |
| Demand episodes | timelyEpisodes H_i; shared demandEpisodes E, demandMissEpisodes M, demandUnknownEpisodes Xd | First demand per supply/residency generation; coalesced and repeated requests share one episode; E=sum(H_i)+M+Xd |

Ratios use their matching denominators:

- `accuracy=(T+L)/A`, `dequeueEffectiveness=(T+L)/Q`.
- `timelyRate=T/(T+L)`, `timelyYield=T/A`.
- `duplicateDropRate=D/Q`, `unresolvedRate=(X+P)/A`.
- `timelyCoverage=H_i/E`, an observed contribution rather than incremental coverage.

Zero denominators emit NaN and must be shown as N/A. Pending outcomes make
ROI acceptance accuracy an observed, censored fraction, not eventual request
accuracy. Carry-in can contribute to ROI demand coverage without entering the
ROI acceptance cohort. A generation consumed before reset is not a new ROI
episode. Accepted identity belongs to the actual supplying request, not every
predictor or CRFT relation owner that proposed that line; owner squash does
not erase accepted-request accounting.

`acceptToFillTicks/fillSamples`, `acceptToDemandTicks/firstDemandSamples`,
`readyLeadTicks/timelyUseful` and `lateWaitTicks/lateUseful` diagnose service
latency, first demand lead and late wait. These sums are in gem5 ticks; convert
using the configured cache clock before calling them cycles. Fill notification
does not imply data readiness: timely supply also requires a readable line
whose `whenReady` is no later than demand arrival. PDIP T0 builds physical
requests and legitimately has zero translationStarted/translationTicks.

Use `plots/05_smoke_setup/validate_prefetch_metrics_v2.py --run-dir <case>
--out <analysis>` (repeat `--run-dir`) to validate configured instances, final
complete blocks, cache requestor allocation, formulas and all closures. A
same-binary FDIP / FDIP+PDIP T0 / FDIP+CRFT formal comparison is required for
performance or incremental coverage; historical stats cannot provide V2.

### Check checkpoint restore before a figure run

Use the short restore test to determine whether a paper workload can run with
the current gem5 binary and configuration.  It restores the paper checkpoint,
runs a small instruction budget, and uses the same process-group cleanup as
the figure runners.  It does not run the 10M/100M paper experiment.

```bash
cd /data1/GB/gem5

# Start with one workload.  Use one job while other large gem5 experiments run.
python3 util/prefetch_reproduction/check_workloads.py \
  --workload xalan-final --config pdip \
  --jobs 1 --timeout 1800 --instructions 1000

# Check every paper workload after the single-workload test succeeds.
python3 util/prefetch_reproduction/check_workloads.py \
  --config pdip --jobs 4 --timeout 1800 --instructions 1000
```

A passing invocation ends with `checked=N passed=N failed=0`.  The associated
`results/prefetch_reproduction/workload-check/<workload>/pdip/simpoint-0/`
directory must contain a nonempty `stats.txt`, and `gem5.log` must include
`end of short instruction test`.  A nonzero exit, `fatal`/`panic` in the log,
or a timeout is a failed restore test.  A timeout during checkpoint restore
only means that the chosen limit or machine load was insufficient; retry that
workload alone before treating it as unsupported.

To only generate the four graphs from existing simulation results, without
starting gem5, run:

```bash
./util/prefetch_reproduction/plots/03_diagnostics/plot_all.sh
```

Use `--figure fig12` (or `fig13`, `fig14`, `fig16`) for one graph. Add
`--continue-on-error` to generate the other graphs when one result directory
is incomplete.

To compare weighted L1 instruction-cache MPKI across the complete workload
matrix, run:

```bash
./util/prefetch_reproduction/plots/03_diagnostics/plot_icache_mpki.py
```

The default input is the completed 100M-warmup/100M-measurement matrix below
`/data1/GB/gem5-svr-bench`; use `--results` and `--output` to select another
matrix or destination. The command writes `icache-mpki.{csv,png,pdf}`.

generated files are:

* `fig12/fec-stall-reduction.{csv,png,pdf}`
* `fig13/pdip-table-sensitivity.{csv,png,pdf}`
* `fig14/btb-sensitivity.{csv,png,pdf}`
* `fig16/trigger-distribution.{csv,png,pdf}`

Per-workload `stats.txt`, `gem5.log`, `manifest.json`, and `run-summary.json`
remain in the corresponding figure directory for auditability. Figure 12
uses the monitor-only PDIP counter to count decode/FEC stalls without adding
prefetch requests. Figure 16 reports the two issued-target counters recorded
by the active PDIP instance.

For a completed Figure 12 root, inspect FEC attribution, PDIP training, and
prefetch traffic with:

```bash
python3 util/prefetch_reproduction/analyze_fec.py \
  results/fig12-quick-fec-stall
```
