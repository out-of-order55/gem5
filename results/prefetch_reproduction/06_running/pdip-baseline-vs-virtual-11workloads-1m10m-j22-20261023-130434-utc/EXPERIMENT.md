# Experiment record

## Identity and timing
- Experiment ID: pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc
- Status: complete; 22/22 accepted
- Purpose: 对比关闭buf trigger/target encoding及附加功能的PDIP baseline与当前虚拟化PDIP，全部11workload。
- Hypothesis or question: 测量当前虚拟化完整配置相对baseline的性能；不归因于单独虚拟化。
- Start time (ISO 8601 with timezone): 2026-10-23T13:04:34.510775+00:00（准备时间；用户执行时wrapper记录实际开始）
- End time (ISO 8601 with timezone): 2026-10-23T13:26:42+00:00
- Replacement experiment, if rejected: 无；不覆盖原目录。

## Source and binary
- Repository branch: pdip
- Source commit: 7b912d3606f9101e7577992da798e876651f6e3d，含当前dirty生产依赖，已冻结source-evidence；任务代码7b912d3606对应反馈关闭/准入修复。
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc/binary/gem5.fast
- Binary SHA256: a93da8c65d2d069e094c26db8384d019a9fa2ba48084edfa1188053c3aba60a6
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc/configuration/svr-simpoint-run-x86.py；manifest.expected_pdip_by_arm逐项验收。
- Baseline: 统一fdip-pdip-event-trigger-raw-va-ptw32-v3，FDIP+PDIP 512x8/10bit/25%；buf trigger=false、encoding=false、feedback=false、repeat/timely/dictionary/FEC-BTB/ideal/victim关闭；event训练/完整VA是baseline定义。
- Virtual: local512/8way、40KiB backing；buf6/encoding60bit开启、feedback关闭；直接查询不回填、只本地表驱逐写回。
- 两组共同BTB8192、L2TLB1536/8cycle、32KiB PTW；本次重新测baseline，不复用旧10M+100M数据。

## Scope and launch
- Workload/SimPoint list: [{"workload": "verilator", "sid": "0"}, {"workload": "kafka.final", "sid": "2"}, {"workload": "benchbase-tpcc2.no_security_features", "sid": "2"}, {"workload": "tomcat.dacapo-new", "sid": "1"}, {"workload": "benchbase-ycsb", "sid": "3"}, {"workload": "benchbase-twitter", "sid": "3"}, {"workload": "benchbase-voter", "sid": "3"}, {"workload": "benchbase-smallbank", "sid": "1"}, {"workload": "benchbase-tatp", "sid": "0"}, {"workload": "benchbase-sibench", "sid": "0"}, {"workload": "benchbase-noop", "sid": "0"}]
- Warmup instructions: 1000000
- Measurement instructions: 10000000
- Per-workload timeout: 24000 seconds；outer wall-timeout 28800 seconds。
- Concurrency: 22，沿用用户明确指定并行度，覆盖skill默认16。
- Launch command: `bash /data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc --expected-runs 22 --jobs 22 --wall-timeout 28800 -- python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc/runtime/run_pdip_virtual_matrix.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc --jobs 22`
- Quick checkpoint: 沿用manifest路径，不重新hash外部disk/checkpoint；外部内容未冻结hash，记录此复现限制。

## Statistics to validate
| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| numInsts/numCycles/ipc | board.processor.cores1.core | 最后完整ROI stats | 目标核性能 | numInsts=10M±100；ipc=inst/cycles |
| buffered_trigger_training/source_relative_target_encoding | core1 PDIP | config.json | 两组实际功能配置 | baseline=false/false；virtual=true/true；feedback都false |
| directResponses/Hits/Misses/Issued/Packets/Fills | core1 PDIP virtualMetadata | 最后完整ROI stats | 直接L2预取 | responses=hits+misses；hits=issued+squashed+contextChanged；virtual发包/fill>0 |
| retryAtReset/Enqueued/Dequeued/AtDump | 同上 | 同上 | 更新重试 | reset+enqueue=dequeue+dump |
| targetEncodingConfidenceIncrements/Decrements/Invalidations/staleFeedback | 同上 | 同上 | 反馈关闭 | 两组全0 |
| reads/hits/misses/reservedBytes | core1 L2 pdipMetadata | 同上 | backing读/容量 | reads=hits+misses；virtual预留40960B，baseline0 |
| accepted/outcomes | core1 PDIP和multi-prefetcher | prefetchMetricsV2 | 生命周期 | accepted=timely+late+unused+other+unknown+pending |

### Smoke validation
- Smoke command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/pdip_direct_issue_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-config-smoke-20261023-130434-utc/fs-smoke --experiment /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-config-smoke-20261023-130434-utc --instructions 1000000`
- Expected completion marker: 四组end of short instruction test；最新二进制修复验证已有29+5 sanitizer通过。
- Expected values, bounds, or closure relations: 精确核对expected_pdip_by_arm、baseline无encoding/buffer、两组feedback=0，virtual directFills>0；retry与读请求闭合。
- Smoke result and evidence: 四组1M正确性测试通过；config-smoke.json精确验收baseline/virtual参数与反馈归零、收支闭合；没有新增统计代码。

## Formal acceptance gate
- Required completion marker for every workload: end of SimPoint interval，22/22，唯一marker且exit0。
- Required nonempty files: 各任务gem5.log/stats.txt/config.json/exit.json/command.json；wrapper run-status/progress/launcher.log。
- Required database integrity checks: 若生成DB逐个PRAGMA integrity_check=ok；默认不生成DB。
- Required residual-process check: 相关runner/gem5残留0；全部退出后分析。
- Required completed/total count: 22/22。

## Analysis and outputs
- Completion-check command: bash util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc --follow
- Analysis/CSV command: `python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc/runtime/analyze_pdip_baseline_virtual.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc`
- Figure command: 同分析命令，生成analysis/speedup.png及pdf。
- Expected per-workload tables/figures: performance.csv、speedup.csv、metadata.csv、validation.json、speedup.png/pdf；11workload分别列出，全部通过才计算GeoMean。
- Normalization and GeoMean rule: virtual IPC / fresh baseline IPC，11固定点无权重GeoMean；事件计数求和。
- Known limitations and unknown_or_overlap cases: virtual同时有buf/encoding、训练source语义及容量变化，是完整配置比较；非strict exclusive；retry无界、L2普通访问优先未改；不可作单独虚拟化因果。

## Final result
- Final status: complete，22/22通过。
- Completed/total: 22/22 formal。
- Failed or retried workloads: 0失败/超时/重试。
- Evidence links: manifest.json、validation/launch-readiness.json、source-evidence。
- Interpretation: 用户要求的baseline单独重测；virtual保留当前功能。
- Causal/performance claims and limits: 见下方全部结果，不作单独虚拟化因果结论。


## Accepted results 2026-10-23T13:41:56.412299+00:00

22/22通过：binary/冻结配置/唯一完成marker/exit0/10M ROI/配置/统计闭合/无相关残留；无DB。失败/超时/正式重试0。实际开始 2026-10-23T13:10:11+00:00，结束 2026-10-23T13:26:42+00:00，分析 2026-10-23T13:41:56.412299+00:00。baseline buf/encode/feedback关闭；virtual buf/encode开启、feedback关闭，local512/backing40KiB。

IPC GeoMean=0.9918501437（−0.814986%），10降1升；tomcat+0.16148%仅单次观测。此为完整配置比较，训练source、buf、encoding、local容量均不同，不能隔离虚拟化因果。

原始事件求和：L1I misses1646787→1641317（−0.3322%）；CPU取指L2 misses37399→41433（+10.7864%）、数据382336→392147（+2.5661%）；I-cache stalls58322542→58798740（+0.8165%）。PDIP accepted2210984→1771536（−19.8757%）、timelyUseful1513615→1262153（−16.6133%）；FDIP+PDIP timelyUseful5251699→5253836（+0.0407%），单独PDIP归属不能当总收益。

metadata reads17086808，miss12697876（74.3139%），writes18096，backing evictions75；ycsb/twitter/voter读命中率<1%，大量空查询，但没有隔离性能因果。负缓存85429294次。direct hits9725216，其中squash3556637（36.5713%）；directIssued6168579计回调而非发包，实际packets801108/fills433988，fills不等于有用。lookupDropped126278/fallback116157536=0.108713%；training retry180入/180出/末尾0，无训练积压证据。normalPriorityWaits25547733计仲裁延后，不能当CPU停顿。已完成metadata响应均值23.47–41.65cycle，有ROI边界影响。

noop：取指L2 miss12915→14827、data+10.469%，L1I miss−1.250%但平均等待42.97→45.81cycle；smallbank取指4711→6163、data+7.159%，L1I miss−2.963%但等待20.51→22.93cycle。更慢miss服务与退化并存，不足以全归于预留way。tpcc2 PDIP及时有用−36.373%，全体−0.543%，I-cache stall+1.750%；训练/编码/容量尚未隔离。

后续定位建议：先保持buf/encode/训练语义相同再隔离容量和虚拟化；空查询过滤值得检查，但需额外对照。当前不改生产代码、不启动新测量。

| workload | baseline IPC | virtual IPC | IPC change |
| --- | --- | --- | --- |
| verilator | 0.999078 | 0.993759 | -0.5325% |
| kafka | 0.587054 | 0.586546 | -0.0866% |
| tpcc2 | 0.651097 | 0.637390 | -2.1052% |
| tomcat | 0.650448 | 0.651498 | +0.1615% |
| ycsb | 0.857019 | 0.851264 | -0.6715% |
| twitter | 0.854193 | 0.845453 | -1.0233% |
| voter | 0.848312 | 0.844665 | -0.4299% |
| smallbank | 0.496761 | 0.490973 | -1.1652% |
| tatp | 0.559390 | 0.555583 | -0.6806% |
| sibench | 0.574089 | 0.572039 | -0.3571% |
| noop | 0.522356 | 0.511659 | -2.0477% |
| GeoMean | — | — | -0.8150% |

| workload | L1I miss Δ | CPU I L2 miss Δ | CPU D L2 miss Δ | I-cache stall Δ | PDIP timely Δ | FDIP+PDIP timely Δ |
| --- | --- | --- | --- | --- | --- | --- |
| verilator | +9.413% | +9.409% | +13.883% | +1.253% | +6.416% | -0.630% |
| kafka | +2.241% | +1.572% | +0.242% | +0.498% | -26.114% | -2.735% |
| tpcc2 | +1.828% | +1.563% | -0.174% | +1.750% | -36.373% | -0.543% |
| tomcat | -3.037% | +1.852% | +0.191% | -0.371% | -31.273% | -5.226% |
| ycsb | +2.957% | +5.319% | +0.022% | +0.810% | -13.493% | -0.446% |
| twitter | +1.595% | +4.348% | -0.261% | +2.767% | -14.829% | +1.024% |
| voter | -0.808% | +0.000% | -0.439% | +1.055% | -26.537% | -1.908% |
| smallbank | -2.963% | +30.821% | +7.159% | +0.743% | -13.720% | +0.855% |
| tatp | -1.805% | +10.034% | +1.198% | +0.262% | -18.847% | +1.120% |
| sibench | +0.440% | +2.609% | +0.052% | +0.004% | -14.708% | +0.224% |
| noop | -1.250% | +14.804% | +10.469% | +0.887% | -13.743% | +1.977% |

| workload | metadata reads | read hit rate | response cycles | lookup drop rate | direct L1I fills |
| --- | --- | --- | --- | --- | --- |
| verilator | 910094 | 7.128% | 23.47 | 0.0087% | 4985 |
| kafka | 483890 | 10.934% | 29.74 | 0.0166% | 2025 |
| tpcc2 | 1039630 | 39.533% | 27.65 | 0.0382% | 16014 |
| tomcat | 477152 | 10.860% | 30.23 | 0.0213% | 2160 |
| ycsb | 788347 | 0.927% | 36.90 | 0.0096% | 29 |
| twitter | 731505 | 0.646% | 33.07 | 0.0050% | 271 |
| voter | 794027 | 0.203% | 31.24 | 0.0033% | 649 |
| smallbank | 3569019 | 38.848% | 41.31 | 0.2738% | 160494 |
| tatp | 2815373 | 25.202% | 41.65 | 0.2308% | 103718 |
| sibench | 2429526 | 13.953% | 41.45 | 0.0981% | 46076 |
| noop | 3048245 | 44.605% | 36.46 | 0.2072% | 97567 |

分析复现：`python3 results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc/runtime/analyze_pdip_baseline_virtual.py --root results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc`；诊断/CSV/PNG/PDF：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_baseline_virtual_details.py --root results/prefetch_reproduction/06_running/pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc`。完成检查沿用EXPERIMENT.md中wrapper status。现有目录禁止复用启动。冻结绝对命令/输入路径保留，完成后目录暂不迁移。
