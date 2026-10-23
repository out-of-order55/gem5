# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: pdip-fill-identity-audit-20261023-090600-utc
- Status: complete
- Purpose: 定位生产代码中PDIP请求快照与L1I填入身份混用，以及恢复队列的训练准入行为。
- Hypothesis or question: A触发预取B，填入B是否错误登记并恢复A；满队列是否丢训练；负查询是否重复。
- Start time (ISO 8601 with timezone): 2026-10-23T09:05:02.523889+00:00
- End time (ISO 8601 with timezone): 2026-10-23T09:09:41.637122+00:00
- Replacement experiment, if rejected: 不适用

## Source and binary

- Repository branch: pdip
- Source commit: 895ce76ca9e06fb71a714e6adabf127a5ed97270；生产dirty源码以validation.json哈希和最新完成测量source-evidence对照为准。
- Binary path: 本目录fixture/fill-identity-fixture，测试中构建；不启动gem5。
- Binary SHA256: a4727e73057cb3c8b2ea6d429d5a3d5591355cbd92b1ffef1a350b6037795c34（fixture，不是gem5）
- Configuration file and relevant parameters: 真实PdipMetadataKey/PdipSourceAddress；原文constructor片段、sourceMetadataFill/restoreMetadata/serviceMetadata；缓存、时间、表存储和传输为stub。

## Scope and launch

- Workload/SimPoint list: 9个有界定向case，无workload/SimPoint。
- Warmup instructions: 不适用
- Measurement instructions: 不适用
- Per-workload timeout: 编译120s，执行60s
- Concurrency: 1
- Launch command: 测试，不适用正式wrapper；见Smoke command。

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| fixture case | standalone test | cases.csv | 缺陷复现或对照确认 | 9/9 confirmed=1；生产源hash等于已完成测量快照 |

### Smoke validation

- Smoke command: 实际执行命令（历史路径，禁止复用实验ID）：python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_fill_identity.py --out results/prefetch_reproduction/06_running/pdip-fill-identity-audit-20261023-090600-utc/fixture --reference results/prefetch_reproduction/06_running/pdip-nru-dirty-fixed-noop-smallbank-1m10m-20261023-082900-utc
- Expected completion marker: validation.json passed=true；test_exit=0；9/9 CSV confirmed=1；无sanitizer报告。
- Expected values, bounds, or closure relations: A->B登记A->pB；误恢复A；A本地项被保护；第二target覆盖residency；正确B/缺snapshot对照；64keys/64waiters拒绝训练且不重试；正常训练miss回调执行；连续负查询2读。
- Smoke result and evidence: 编译/执行exit0，9/9 case confirmed=1，ASan/UBSan无报告；三份生产源hash均与最近正式测量冻结源一致。

## Formal acceptance gate

- Required completion marker for every workload: 无正式workload，仅9/9 case通过。
- Required nonempty files: test.log/validation.json/cases.csv/cases.png/cases.pdf；build.log须存在，干净构建时允许为空。
- Required database integrity checks: 无DB
- Required residual-process check: subprocess.run执行终止，无gem5/runner。
- Required completed/total count: 9/9

## Analysis and outputs

- Completion-check command: python3 -m json.tool results/prefetch_reproduction/05_smoke_setup/pdip-fill-identity-audit-20261023-090600-utc/fixture/validation.json
- Analysis/CSV command: 与Smoke command相同；复现必须使用新的--out目录，已有证据禁止覆盖。
- Figure command: Smoke脚本自动产PNG/PDF。
- Expected per-workload tables/figures: 9个case逐项CSV与确认状态图，无workload性能指标。
- Normalization and GeoMean rule: 不适用，布尔诊断不计算GeoMean。
- Known limitations and `unknown_or_overlap` cases: 独立fixture不是全CPU时序；不统计真实benchmark错误登记或训练丢弃次数，不归因IPC。constructor仅抽取快照片段，其余三函数完整抽取；无生产修改。

## Final result

- Final status: complete；仅缺陷复现/对照诊断完成，未修生产代码、未开新测量。
- Completed/total: 9/9
- Failed or retried workloads: 不适用
- Evidence links: fixture/validation.json、fixture/cases.csv、fixture/cases.png/.pdf
- Interpretation: source/target身份混用复现；两种64上限会丢训练且不重试；负结果不缓存；正常准入训练在L2 miss后仍执行。
- Causal/performance claims and limits: 只能确认身份路由/队列准入缺陷，不证明性能主因。

## Final artifact location and read-only context

测试已终止，无活动runner/gem5；从`results/prefetch_reproduction/06_running/pdip-fill-identity-audit-20261023-090600-utc`移动至`results/prefetch_reproduction/05_smoke_setup/pdip-fill-identity-audit-20261023-090600-utc`。validation.json保留执行时原始编译argv，复现须使用新--out目录；无需原绝对路径即可运行fixture二进制。生产源码与统计定义均未修改。

只读分析：`python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_restore_pressure.py --root results/prefetch_reproduction/06_running/pdip-nru-dirty-fixed-noop-smallbank-1m10m-20261023-082900-utc --out <new-output-directory>`。该脚本以已4/4验收的最后ROI分析CSV为输入，输出逐点pressure.csv/PNG/PDF，检查reads=hits+misses。两图已目视检查；不计算跨workload聚合或IPC因果份额。
