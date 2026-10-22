# PDIP 表项利用率分析

## 验收范围

- 11/11 个固定 workload/SimPoint 完成，均有且仅有一个 `end of SimPoint interval`，进程退出码为 0，未超时。
- 每个 `stats.txt` 含两个完整 block：约 10M committed instructions 的 warmup block，以及约 100M committed instructions 的 ROI block。统计对象固定为 `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`。
- 11 个实际 `config.json` 均为 512 sets x 8 ways、10-bit tag、25% training、`unified-trigger`、event-trigger、virtual target、BTB8192，容量为 4096。
- 二进制 SHA256 为 `b05ed43514798c60868c8040a5fa65abba34c499390f18d292737b845f3e673e`；输入点 SHA256 为 `790b2da62e72df5e53ae3cbd6918915e8d213541d72f733b11c98d5300a69672`。
- `lookup=hit+miss`、表项计数嵌套、warmup 占用 + ROI insertions - ROI replacements = ROI 结束占用、request lifecycle accepted/refill 闭合均通过；11 个进程记录对应 PID 均不存在。

## 逐 workload 结果

`驻留`、`已用`、`Demand>3`、`Timely>3` 都是 ROI 最终 dump 时仍在表中的 generation。`Generation` 列覆盖 ROI 内用过但后来被替换的 generation。`Demand>3` 表示至少 4 次 demand use（timely 或 late）；`Timely>3` 表示至少 4 次 lifecycle resident-hit。

| workload | 驻留/4096 | ROI末仍驻留且用过 | Demand>3 | Timely>3 | Demand>3/已用 | ROI累计已用generation | 累计Demand>3 | 替换 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| verilator | 1547 (37.8%) | 1546 | 1410 | 1373 | 91.2% | 1546 | 1410 | 0 |
| kafka.final | 2158 (52.7%) | 2042 | 1331 | 1289 | 65.2% | 2075 | 1353 | 35 |
| tpcc2 | 4078 (99.6%) | 3945 | 2768 | 2692 | 70.2% | 9363 | 4956 | 5918 |
| tomcat | 1818 (44.4%) | 1591 | 1000 | 971 | 62.9% | 1594 | 1002 | 5 |
| ycsb | 450 (11.0%) | 445 | 386 | 381 | 86.7% | 445 | 386 | 0 |
| twitter | 466 (11.4%) | 461 | 405 | 400 | 87.9% | 461 | 405 | 0 |
| voter | 1666 (40.7%) | 1594 | 814 | 795 | 51.1% | 1598 | 815 | 4 |
| smallbank | 2184 (53.3%) | 2176 | 2065 | 2046 | 94.9% | 2342 | 2183 | 173 |
| tatp | 2220 (54.2%) | 2216 | 2038 | 1991 | 92.0% | 2300 | 2088 | 89 |
| sibench | 1020 (24.9%) | 1013 | 948 | 940 | 93.6% | 1013 | 948 | 0 |
| noop | 2347 (57.3%) | 2343 | 2257 | 2213 | 96.3% | 2898 | 2583 | 569 |

## 结论

按最初问题的全表分母 4096，ROI 末「用过」及「正确预取超过 3 次」的比例为：

精简图（每个 workload 和 GeoMean，仅保留这两个指标）：[PNG](entry-utilization-geomean.png) / [PDF](entry-utilization-geomean.pdf)。柱顶同时标出表项数和占 4096 的比例。

| workload | 用过/4096 | Demand>3/4096 | lifecycle Timely>3/4096 |
| --- | ---: | ---: | ---: |
| verilator | 37.7% | 34.4% | 33.5% |
| kafka.final | 49.9% | 32.5% | 31.5% |
| tpcc2 | 96.3% | 67.6% | 65.7% |
| tomcat | 38.8% | 24.4% | 23.7% |
| ycsb | 10.9% | 9.4% | 9.3% |
| twitter | 11.3% | 9.9% | 9.8% |
| voter | 38.9% | 19.9% | 19.4% |
| smallbank | 53.1% | 50.4% | 50.0% |
| tatp | 54.1% | 49.8% | 48.6% |
| sibench | 24.7% | 23.1% | 22.9% |
| noop | 57.2% | 55.1% | 54.0% |

这里的「用过」只要求 PDIP 查表命中，发生在资源过滤之前，不保证发出或成功完成预取。「Demand>3」要求至少 4 个预取请求被 demand 消费；每个请求计一次 outcome，不是同一条缓存行重复命中 4 次。

1. **TPCC2 构成最强容量压力。** ROI 结束时驻留 4078/4096（99.6%），3945 个驻留 generation 用过；ROI 中累计用过 9363 个 generation，并发生 5918 次替换。9363 不能除以 4096 作为物理槽位利用率，因为同一 `(set, way)` 被替换后会产生新的 generation。
2. **其他 workload 的最终驻留占用跨度很大。** 最低是 YCSB 的 11.0%，最高（除 TPCC2）是 Noop 的 57.3%。这是 ROI 结束快照，不是时间平均占用，也没有记录“区间内曾被访问过的不同物理 `(set, way)` 数量”。
3. **表项质量因 workload 差异明显。** 在最终仍驻留且用过的表项中，至少 4 次 demand use 的比例从 Voter 的 51.1%、Tomcat 的 62.9%、Kafka 的 65.2%，到 Noop 的 96.3%、Smallbank 的 94.9%、Sibench 的 93.6%。因此仅看“用过一次”会掩盖重复有用程度。
4. **低全局占用不等于没有组冲突。** Noop、Smallbank、TATP 在最终全局占用 54%--57% 时仍分别有 569、173、89 次替换，说明 set 分布不均或局部压力存在。现有数据没有 per-set 时间历史，不能据此推出安全的缩容幅度。
5. **Timely 阈值需按实现语义解释。** lifecycle 在预取行已 Resident 且 demand hit 时计为 Timely，不检查更严格的 `whenReady`；因此 `tableEntryGenerationsTimelyUsefulGt3` 表示至少 4 次 lifecycle resident-hit。它不能直接解释为至少 4 次 Metrics V2 ready-time timely。聚合计数无法重建每个表项的严格 V2 timely 阈值。

6. **TPCC2 的最终驻留结果存在明显的保留偏差。** 9363 个累计用过的 generation 中，5418 个已不驻留；4956 个累计 Demand>3 generation 中，2188 个已不驻留（对应生命周期 Timely>3 为 2125 个）。最终驻留表中 Demand>3/已用为 70.2%，累计 generation 中为 52.9%，说明两种分母回答不同问题。不能用最终快照代替整个 ROI 的历史。

7. **少数表项也可支撑大量动态预取。** YCSB 仅 445 个最终驻留表项被用过，但 ROI 有 1,402,425 个 lifecycle demand-use outcome；Twitter 为 461 个表项和 1,470,846 个 outcome。这说明静态表项数量与动态请求数量不能混用，也不能仅凭静态占用低推断预取贡献低。这些数量不是相对 FDIP 的新增收益。

这组实验回答了两个可直接测量的问题：ROI 结束时 4096 个槽位中仍驻留/用过/至少 4 次 demand use 的 generation 数，以及 ROI 内包含替换在内的累计 generation 数。它不测量独立物理槽位的区间并集，也不提供缩容后的性能影响；容量结论需要 per-set 历史或容量 sweep。

复核命令：

```bash
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_entry_utilization.py \
  --root results/prefetch_reproduction/03_diagnostics/pdip-entry-utilization-11point-10m100m-20261022-1024
```
