MSHR provenance tracing is optional and defaults to disabled. Set a cache's
`mshr_trace_db` to a new SQLite file, or pass the full-system config
`--mshr-trace-db /absolute/new/output/mshr` to create one L1I DB per core
(`mshr.core0.sqlite`, etc.). The standard `run_prefetchers.py` runner accepts
the boolean `--mshr-trace-db` flag and selects a separate prefix under each
workload/arm/SimPoint output directory. The parent directory must exist. Existing DBs are
refused. This is separate from `--pdip-debug-db`.

The configured cache instance is in `metadata.cache`. `requests` records the
requestor, core, thread, FTQ, trigger, original target, full VA and PA, creation
and translation completion ticks. Missing metadata is SQL NULL. Demand FTQ
comes from the existing fetch request's FecLineEvidence; no nearest-tick/FTQ
inference is used. FDIP's trigger is its FTQ start VA. PDIP's trigger is its
actual table lookup key (VA for baseline/unified-trigger; `pdip_key` for other
key modes). `origin_target` is the unexpanded PDIP base target; `target_va`
includes the contiguous-line offset. Unknown prefetchers remain `unknown`.

`allocations.owner` never changes when requests merge. Each cache-wide
allocation ID is unique; `slot,generation` additionally exposes slot reuse.
`events` records allocate, merge, retire, cache_hit and mshr_hit. Hit stages are
`translation_snoop` (after successful translation, before PFQ), `admission`
(after PFQ dequeue), and `physical_snoop` for legacy physical PDIP candidates.
The original cache-before-MSHR priority is retained: if both match, a cache
hit is recorded. Canceled/uncacheable/failed requests do not generate these
hit events. TQ/PFQ candidate merging is outside this database's scope.

`boundaries` and `events.epoch` track statistics reset without deleting owner
records for outstanding MSHRs. The implicit initialization reset also creates
an epoch. Dumps flush transactions; exit closes the DB durably. At process
exit, gem5's exit callback can precede Python's final stats dump, so the exit
boundary (rather than a final dump row) closes that interval. Abrupt SIGKILL
may lose the final transaction (up to 4096 writes); check the exit boundary.
Pending MSHRs at a bounded stop are valid and have retired=NULL.

A direct query for the PDIP hit and its original MSHR creator:

```sql
SELECT stage, request_id, ftq, trigger, target_va, target_pa,
       allocation, generation, owner_origin, owner_ftq,
       owner_trigger, owner_target_va, demand_merged_before_hit
FROM mshr_hits
WHERE origin = 'pdip'
ORDER BY event_id
LIMIT 100;

SELECT stage, owner_origin, COUNT(*)
FROM mshr_hits
WHERE origin = 'pdip'
GROUP BY stage, owner_origin;
```

`mshr_hits.demand_merged_before_hit` joins earlier merge event IDs, not equal
simulation timestamps. It distinguishes a demand-created MSHR from an
FDIP/PDIP-created MSHR that later received demand. SQLite integers are signed;
canonical high-half virtual addresses retain their two's-complement bits.

The validation tool checks integrity, foreign keys, immutable ownership,
allocation/retirement closure, lifetime bounds, slot reuse, FTQ metadata and
64-byte physical-line consistency. It reconciles admission cache/MSHR drops
and accepted requests against the last ROI statistics block for the configured
FDIP and PDIP children. Optional control stats verify unchanged simulation
counters. These checks prove instrumentation behavior, not prefetch usefulness
or performance causality. A real workload smoke is needed to exercise PDIP
hit events; the nested-calls SE smoke alone mostly exercises FDIP hits.

```sh
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_mshr_trace.py \
  --db /absolute/output/mshr.core1.sqlite \
  --stats /absolute/output/stats.txt \
  --prefix board.cache_hierarchy.l1icaches1 \
  --require-all-origins --out /absolute/output/validation
```

Detailed DBs can be large: the 1M-instruction Twitter validation produced
about 252 MiB on core1. Use bounded diagnostics when event detail is needed.
Formal/non-test launches remain user-executed via run_experiment.sh with a
new experiment directory and preflight record.
