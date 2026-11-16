# 默认 H2DV 固定配置参考集

用户于 2026-11-16 指定：后续未特殊说明时，固定配置数据及扫描几何集合使用本归档。

- 5 种 sets、6 种 ways（4/6/8/12/16/18），加 L1-only，共 31 项；11 个 workload。
- 主表 341 点，其中 339 点验收通过；Smallbank 的 S128W16、S256W16 超时，保持缺失。
- 4/8/16-way 来自 E2DV 所有核扫描；6/12/18-way 及 L1-only 仅改变 core1，其他核固定 S256W12。
- 12-way 主表使用 H2DV 数据；另保留 55 点 E2DV 12-way 历史数据，不能静默去重替换。
- 本地表 256 entries / 8 ways，bit-reverse、shared-tail，10M warmup / 100M ROI，PTW cache off。
- 跨二进制、训练和核范围的历史逐点参考，不是完整受控矩阵；不计算整体排名或 GeoMean。
- 相对 Base PDIP 的分母继续由 registry/latest-pdip.json 选择；本次不替换 Base PDIP。
- CSV 的 run 指向独立归档副本，source_run 保留来源；原始命令和 config 原样保留其中的历史路径。
- runs/ 为完整点；incomplete-evidence/ 仅存超时证据；binary/ 按哈希保留三个版本，runtime/ 保留分析工具。

校验归档：

```sh
python3 util/prefetch_reproduction/plots/01_baseline/archive_h2dv_fixed_reference.py --verify-only --out results/prefetch_reproduction/01_baseline/latest-h2dv-fixed
```
