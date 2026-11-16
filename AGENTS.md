# gem5 project agent instructions

These instructions apply to the whole repository. A more specific `AGENTS.md`
may add stricter rules for a subdirectory, but it must not weaken these rules.

## Default H2DV fixed configuration reference

- User-selected 2026-11-16: unless explicitly overridden, use
  `results/prefetch_reproduction/01_baseline/latest-h2dv-fixed/` and
  `01_baseline/registry/latest-h2dv-fixed.json` for H2DV fixed-configuration
  data, comparisons, heatmaps, and the fixed geometry grid. Version:
  `h2dv-fixed-31config-ptwoff-10m100m-20261116-162500`.
- The grid uses sets 64/128/256/512/1024 and ways 4/6/8/12/16/18, plus
  L1-only: 31 configurations, 11 workloads. Local table is 256 entries,
  8 ways; bit-reverse mapping and shared-tail; PTW cache off; 10M warmup
  and 100M measurement on core1. Actual archived configs remain authoritative.
- Preserve source boundaries: 4/8/16-way points vary all cores in the historical
  E2DV sweep; 6/12/18-way and L1-only vary core1 with other cores fixed S256W12.
  The main table uses H2DV 12-way; the separate CSV retains E2DV 12-way results.
- The main grid contains 339 accepted points out of 341. Smallbank S128W16
  and S256W16 timed out and remain missing. Use completed per-point data only;
  do not present this mixed historical set as a complete controlled matrix or
  compute a partial aggregate. Retain binary/training/core-scope caveats.
- This selects the default fixed reference set, not a single winning geometry
  or an instruction to expand an online controller's action space. Base PDIP
  normalization continues to use `01_baseline/registry/latest-pdip.json`.

## Mathematical output

- Whenever a response contains a formula or mathematical notation, first invoke
  the `math-unicode` skill by reading
  `.agents/skills/math-unicode/SKILL.md` and follow its formatting rules.
  This is mandatory regardless of the display surface; it overrides the
  upstream skill's restriction to terminals without native math rendering.
- Use readable Unicode math without LaTeX delimiters or commands by default.
  Preserve raw LaTeX or code syntax when the user explicitly requests it or
  when writing to a file or tool that requires that syntax; still load the
  skill before preparing such output.

## Protect the worktree

- Before changing files, inspect the current branch, commit, and `git status`.
- Preserve unrelated tracked and untracked work. Do not use `git reset`, `git
  clean`, broad deletion, or overwrite existing results to make the worktree
  look uniform.
- A discussion, plan, or “是否理解” does not authorize source edits or a
  long-running experiment. Start an experiment only after explicit launch
  authorization and an exact scope are available.
- Keep source changes, build/static checks, and end-to-end experiment execution
  as separate acceptance steps.

## Experiment launch and monitoring

- Every formal or other non-test experiment must use
  `util/prefetch_reproduction/run_experiment.sh run` as its outer launcher.
  Put the complete runner command after `--`; the wrapper records the exact
  argv, output directory, workload scope, marker, timeout, and concurrency in
  `run-status.json`, `launch-command.sh`, and `EXPERIMENT.md`.
- The launcher validates the preflight document before creating a gem5
  process, starts the runner in its own process group, and continuously scans
  each `gem5.log` together with its `stats.txt`. It writes durable
  `launcher.log`, `progress.log`, and `run-status.json` files. Use
  `util/prefetch_reproduction/run_experiment.sh status --out <dir> --follow`
  to monitor a detached run.
- The wrapper, its runner/orchestrator, and every gem5 child process for a
  formal or other non-test experiment must be started by the user. The agent
  must prepare the completed `EXPERIMENT.md` and provide the exact, copyable
  wrapper command with its output directory, workload/SimPoint scope,
  configuration, timeout, and concurrency, then stop and wait for the user to
  execute it. A discussion or plan does not authorize an agent-side launch.
- Tests, smoke tests, builds, static checks, and read-only inspection do not
  require this user-executed wrapper and may be run by the agent as otherwise
  authorized.
  A command that launches a formal matrix or other non-test measurement must
  still go through the wrapper, even when it is called by another script.

## Unified PDIP baseline

- Default measured references (user-selected 2026-10-17): unless the user says
  otherwise, compare against the FDIP and PDIP pair at
  `results/prefetch_reproduction/01_baseline/latest-fdip-pdip/`, using
  `baseline-fdip.csv` and `baseline-pdip.csv`. The version is
  `fdip-pdip-l2tlb1536-ptwoff-10m100m-20261015-215014`: 11 fixed points,
  10M warmup / 100M measurement, L2 TLB 1536/8 cycles, PTW cache off;
  PDIP uses event-trigger/raw-VA, ignores Return, and disables buffering,
  encoding and repeat filtering. Registry: `01_baseline/registry/latest.json`.
  This selects the default comparison data; preserve historical definitions
  and disclose binary/configuration differences in cross-version comparisons.
- The common baseline for all subsequent experiments is FDIP+PDIP with
  `pdip_key_mode=unified-trigger` (T0): lookup uses the current FTQ start/end
  line; v3 training uses the event snapshot frozen at downstream FTQ insertion.
  PDIP is 512 sets x 8 ways, 10-bit tag, 25% training;
  primary BTB is 8192 entries. Source-relative encoding, timely-trigger,
  FEC-BTB, ideal FEC-BTB and victim-BTB are disabled.
- For subsequent experiments, use the versioned raw-VA baseline
  `fdip-pdip-event-trigger-raw-va-ptw32-v3`: event-trigger training enabled
  (latest committed taken branch or applied redirect, frozen at FTQ insertion),
  full virtual target lines
  (`virtual_targets=true`), source-relative encoding and encoded-target
  usefulness feedback disabled, buffered-trigger training disabled, and the
  existing per-core 32KiB physical page-table data MMUCache. Do not change the
  TLB or walker. The standard `run_prefetchers.py --pdip-profile baseline`
  selects this definition; `raw-va-ftq-v2` preserves historical FTQ-key training.
  `physical-targets-legacy` and the original baseline
  constants are retained for historical data and frozen runners only.
- Runner and analyzer share `util/prefetch_reproduction/pdip_baseline.py`.
  Validate actual `config.json`; a profile/directory name is not evidence.
  Extra comparison arms do not replace this normalization baseline.
- The baseline definition is fixed but measurements are versioned. Rerun it
  when source, binary, workload/SimPoint, or measurement intervals change.
  Reuse only fully validated baseline data with identical binary SHA256,
  frozen inputs, actual configuration and measurement scope. Historical
  baseline data must not be mixed into the online two-batch matrix.
- Register a reusable measurement version only after the complete experiment
  passes all gates, under `results/prefetch_reproduction/01_baseline/registry/`.

## Experiment preflight is mandatory

Every experiment must have a unique, timestamped directory below
`results/prefetch_reproduction/06_running/` while it is running. Before
launching gem5, create `<experiment-directory>/EXPERIMENT.md` from
`util/prefetch_reproduction/EXPERIMENT_TEMPLATE.md` and fill in:

- experiment ID, purpose, hypothesis, and start time with an explicit timezone;
- branch, source commit, actual binary path, and binary SHA256;
- configuration, command, workload/SimPoint scope, warmup, measurement,
  timeout, and concurrency;
- every new or changed statistic, its configured instance, source stat/DB
  field, expected meaning, and closure/invariant checks;
- the smoke test command and expected values or relationships;
- the formal completion gate, analysis commands, and expected output files.

Do not launch a formal matrix when this file is missing, incomplete, or has no
statistic validation plan.

## Statistics and instrumentation gate

Adding or changing statistics code requires a smoke or short validation run
before the formal experiment. The validation must demonstrate that the counter
is emitted by the intended object, is read from the intended stats block, has
the expected nonzero/zero behavior, and satisfies all applicable event/cycle,
database, or lifecycle closure relations.

If a statistic is wrong or ambiguous:

1. stop the old runner and all of its gem5 child process groups;
2. mark the old output invalid and exclude it from every aggregate;
3. fix the instrumentation and rebuild the binary actually used by the run,
   commonly `build/X86/gem5.fast`;
4. create a new timestamped experiment directory and `EXPERIMENT.md`;
5. rerun the smoke validation, then rerun the formal experiment from scratch.

Never mix artifacts produced before and after a statistics fix. A populated
`stats.txt` alone does not validate a statistic.

## Commit after validation

Once code is complete and its applicable checks pass, commit the verified
change promptly. A statistics implementation may be committed before the full
experiment matrix when its build, smoke run, counter semantics, configured
instance, and closure/invariant checks have all passed. A successful smoke
validation is evidence for committing the instrumentation; it is not evidence
for publishing the final performance result.

Before committing:

- run the relevant build, test, static check, or smoke command and record the
  result in the experiment document when the change belongs to an experiment;
- inspect the diff and stage only the intended files;
- use a commit message that identifies the verified change and its validation
  scope;
- keep unrelated dirty worktree changes out of the commit.

If validation fails, fix the code and repeat validation before committing. Do
not commit a known-broken statistic merely to preserve an intermediate state.

## Completion and evidence gates

An experiment is complete only when every requested workload passes the stated
completion marker (for SimPoint runs, `end of SimPoint interval`), has a
nonempty and correctly selected `stats.txt`, passes SQLite integrity checks
when a database is produced, and leaves no runner or gem5 process behind.
Record completion time, completed/total workload count, failures, retries, and
residual-process checks in `EXPERIMENT.md`.

Do not publish partial aggregate, speedup, GeoMean, coverage, or causal claims.
Provide per-workload values for every reported metric. Use GeoMean only for
appropriate normalized ratios; sum raw event/cycle counters. Keep observed
context labels, performance results, prefetch usefulness, and causal claims
separate, and state unknown or overlapping cases explicitly.

## Result lifecycle and cleanup

- Keep new or incomplete output under `06_running/`.
- Move a completed experiment to its final category only after all completion
  and analysis gates pass. Do not move or rename output while a runner or gem5
  child still uses it.
- Put analysis and plotting scripts under the matching
  `util/prefetch_reproduction/plots/<category>/` directory.
- Record the start/end timestamps and the final status in the experiment
  document.
- If an experiment used invalid code, invalid statistics, or an invalid
  configuration, mark it rejected, record the reason and replacement experiment
  in `results/prefetch_reproduction/EXPERIMENT_RESULTS.md`, then delete the
  rejected experiment artifacts. Never delete unrelated or valid results.

## Reproducibility record

The experiment document must retain copyable commands for launch, completion
checking, analysis, and figure generation. Every command must identify its
output directory and input scope. Changes to the workload set, binary,
measurement interval, statistic definition, or analysis definition require a
new experiment ID and a new output directory.
