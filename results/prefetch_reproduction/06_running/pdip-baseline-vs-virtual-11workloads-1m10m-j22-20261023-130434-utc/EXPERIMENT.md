# Experiment record

## Identity and timing
- Experiment ID: pdip-baseline-vs-virtual-11workloads-1m10m-j22-20261023-130434-utc
- Status: planned; formal runner/gem5 not launched
- Purpose: 对比关闭buf trigger/target encoding及附加功能的PDIP baseline与当前虚拟化PDIP，全部11workload。
- Hypothesis or question: 测量当前虚拟化完整配置相对baseline的性能；不归因于单独虚拟化。
- Start time (ISO 8601 with timezone): 2026-10-23T13:04:34.510775+00:00（准备时间；用户执行时wrapper记录实际开始）
- End time (ISO 8601 with timezone): 待正式运行及验收后记录。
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
- Final status: planned，等待用户执行wrapper。
- Completed/total: 0/22 formal。
- Failed or retried workloads: 正式未启动。
- Evidence links: manifest.json、validation/launch-readiness.json、source-evidence。
- Interpretation: 用户要求的baseline单独重测；virtual保留当前功能。
- Causal/performance claims and limits: 正式数据尚无，不发布性能结论。
