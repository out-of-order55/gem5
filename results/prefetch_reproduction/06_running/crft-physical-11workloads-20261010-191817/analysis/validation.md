# CRFT Physical Validation

The wrapper completed all 11 runs with exit code 0 and the `end of SimPoint interval` marker. The final measurement block was selected from each `stats.txt`.

The CRFT child is `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; `prefetchers0` is FDIP. Across the 11 runs:

- `translationRequests = 0`, `translationSuccess = 0`, and `translationFailures = 0` for CRFT.
- `physicalMapMisses = 0` for every workload.
- `physicalMapHits = 151,911,228`; `physicalRequests = 151,911,221`.
- `dataPrefetches + targetPrefetches = physicalRequests` for every workload.
- Metrics V2 closure holds for every workload: `dequeued = accepted + duplicateDropped` and `accepted = timelyUseful + lateUseful + unused + pending`.
- Aggregate physical CRFT values are `accuracy` arithmetic mean 84.80%, strict `timelyRate` 96.28%, `timelyYield` 81.69%, and `timelyCoverage` arithmetic mean 16.30% (unweighted over the 11 fixed representatives).

The complete per-workload data is in `crft-physical.csv`. Raw counters are summed only where explicitly stated; ratios are arithmetic means or fixed-representative GeoMeans as labeled.

## Reference Against Earlier Virtual CRFT

The earlier 11-point virtual CRFT matrix is retained only as directional context because it used binary SHA256 `58984cfc...`, while this physical run used `0e4ca836...`. It is therefore not a clean single-variable experiment.

- Physical IPC GeoMean is `0.600830`; earlier virtual CRFT was `0.597706`, a directional `+0.523%`.
- Physical core1 `itlbWait` sums to `238,364,597` cycles versus `250,295,130` earlier virtual cycles, directional `-4.77%`.
- Physical CRFT PFQ wait is `121,246,009,471` ticks versus `219,924,694,382`, directional `-44.87%`.
- Physical accepted CRFT requests are `14,225,741` versus `13,329,272`, `+6.73%`; duplicate drops are `448,714` versus `587,413`, `-23.61%`.

For the previously problematic workloads, physical versus earlier virtual `itlbWait` and IPC changes are: sibench `-15.75%` / `+3.63%`, tatp `-13.77%` / `+2.74%`, smallbank `-5.06%` / `+1.03%`, and tpcc2 `-4.43%` / `+0.10%`. These comparisons motivate the physical-path explanation but require a matched virtual rerun with the physical binary before being called causal.
