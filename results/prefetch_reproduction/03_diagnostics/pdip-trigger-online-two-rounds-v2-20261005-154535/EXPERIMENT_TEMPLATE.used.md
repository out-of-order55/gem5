# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID:
- Status: `planned | smoke | running | complete | rejected`
- Purpose:
- Hypothesis or question:
- Start time (ISO 8601 with timezone):
- End time (ISO 8601 with timezone):
- Replacement experiment, if rejected:

## Source and binary

- Repository branch:
- Source commit:
- Binary path:
- Binary SHA256:
- Configuration file and relevant parameters:

## Scope and launch

- Workload/SimPoint list:
- Warmup instructions:
- Measurement instructions:
- Per-workload timeout:
- Concurrency:
- Launch command:

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
|  |  |  |  |  |

### Smoke validation

- Smoke command:
- Expected completion marker:
- Expected values, bounds, or closure relations:
- Smoke result and evidence:

## Formal acceptance gate

- Required completion marker for every workload:
- Required nonempty files:
- Required database integrity checks:
- Required residual-process check:
- Required completed/total count:

## Analysis and outputs

- Completion-check command:
- Analysis/CSV command:
- Figure command:
- Expected per-workload tables/figures:
- Normalization and GeoMean rule:
- Known limitations and `unknown_or_overlap` cases:

## Final result

- Final status:
- Completed/total:
- Failed or retried workloads:
- Evidence links:
- Interpretation:
- Causal/performance claims and limits:
