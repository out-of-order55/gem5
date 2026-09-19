---
name: gem5-experiment-results
description: Organize, run, and report gem5 experiments under results/prefetch_reproduction. Use for PDIP, FDIP, Bloom, FEC, BTB, and related prefetch experiments that need classified artifacts, bounded parallelism, analysis, plots, and a unified Chinese result log.
---

# Gem5 Experiment Results

Use this skill for experiments whose artifacts belong in `results/prefetch_reproduction/` in `/data1/GB/gem5`.

## Result placement

Choose the result category before launching an experiment. Put the experiment output in a unique child directory, never directly under `results/prefetch_reproduction/`.

- `01_baseline/`: common baselines and workload/SimPoint definitions.
- `02_final_pdip_bloom/`: completed PDIP capacity, tiered-Bloom, and replacement studies used for current conclusions.
- `03_diagnostics/`: intermediate, attribution, event-breakdown, and historical diagnostic runs.
- `04_btb_fec_btb/`: primary-BTB, victim-BTB, FEC-BTB, and PDIP-BTB studies.
- `05_smoke_setup/`: smoke tests and workload/setup validation.
- `06_running/`: active or incomplete experiments.

Start new experiments under `06_running/<experiment-name>/`. Only move the output to its final category after every requested workload passes the completion criterion. Do not rename or move an output directory while its runner or gem5 children still use that path. If a category does not fit, create a clearly named peer category and document it in `RESULTS_LAYOUT.md`.

Preserve existing data. Do not delete, overwrite, or reclassify unrelated experiments merely to make the tree look uniform.

## Parallelism and completion

- A single experiment defaults to 16 concurrent workload jobs and may run at most 16. Pass `--jobs 16` unless the user explicitly requests a smaller value or a measured resource constraint requires one; apply the same default and cap to custom launchers.
- Record the actual command, configuration, workload/SimPoint input, and output directory when launching.
- Treat an experiment as complete only after every requested workload's `gem5.log` contains `end of SimPoint interval`. A populated `stats.txt`, a running process exit, or a partial workload set is insufficient.
- If a run is incomplete or failed, leave it in `06_running/`, report the completed/total count and failure evidence, and do not present partial aggregate results as final.

## Required analysis and unified documentation

Use exactly one running experiment report: `results/prefetch_reproduction/EXPERIMENT_RESULTS.md`. Do not create a per-experiment handoff or dated result report for new experiments.

When launching, add or update a Chinese entry in that file with:

- experiment name, category, status, purpose, output path, command/configuration, and workload scope;
- the expected metric and its source stats path or parser;
- the completion criterion.

After a completed run, update that same entry with:

- completed/total workload count and the `gem5.log` evidence rule;
- aggregate and per-workload numerical results, including baseline and normalization where relevant;
- a per-workload table or figure for every reported metric family; the table/figure must include all workloads, and normalized performance metrics must include a `GeoMean` row/bar;
- a concise Chinese interpretation plus limitations; distinguish observation from performance, causality, or prefetch-usefulness claims;
- links to raw results, derived CSV, and at least one generated figure.

Generate a simple, legible plot for every completed experiment. Place the plot and derived CSV in that experiment's result directory. The plot must show each workload individually and add a `GeoMean` bar/point for normalized performance metrics. Use a metric-appropriate bar chart, distribution, or completion/status chart; write PNG and PDF when the plotting tool supports both. If the requested metric cannot be aggregated, still generate a workload completion/status figure and state why a metric plot is unavailable. A per-workload CSV or Markdown table is required even when a plot is also provided.

Put each new experiment's plotting and analysis scripts under `util/prefetch_reproduction/plots/<result-category>/`, alongside scripts for the same result class. Do not add a new `plot_*.py` at `util/prefetch_reproduction/` root. The script must accept explicit input/output paths when practical; otherwise it must use the classified result directory as its only fixed default.

Each experiment entry must include copyable commands, run from `/data1/GB/gem5`, for all applicable stages: launch, completion check, analysis/CSV generation, and figure generation. Commands must use the categorized output directory and set `--jobs 16` by default, never above 16. When a command is not applicable, state why rather than omitting the stage silently.

Keep Markdown links relative to `EXPERIMENT_RESULTS.md` valid after the experiment moves from `06_running/` to its final category. Update `RESULTS_LAYOUT.md` only when the directory taxonomy changes.

## Domain safeguards

- For workload IPC, use the configured target core, commonly `board.processor.cores1.core.ipc`; verify the config rather than assuming core0.
- For FEC monitor statistics, identify the configured monitor instance before parsing, commonly `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1.*`.
- Do not relabel a `(trigger,target)` correlation interval as a physical FEC-line recurrence. Raw FEC-line recurrence requires the FDIP monitor and physical-line keyed counters.
