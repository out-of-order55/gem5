# 默认固定配置与 Base PDIP baseline

用户于 2026-11-17 指定本归档为新的固定配置和 PDIP 默认 baseline。

- 固定配置 31 项、11 个 workload，共 341/341；同批 Base PDIP 11/11；合计 352/352。
- 仅 core1 开启 PDIP，其他核仅 FDIP；PTW cache 关闭；10M 预热、100M 测量。
- 固定表：sets 64/128/256/512/1024，ways 4/6/8/12/16/18，加 L1-only；本地表 256 entries / 8 ways；bit-reverse、shared-tail。
- Base PDIP 为同二进制下的 event-trigger signed delta34，512 sets / 8 ways，10-bit tag，25% training。
- 原始 stats/config/log/commands 原样保存；CSV 的 run 指向归档，source_run 指向来源。每个 run 新增 command.json 保存原始 argv，供 runner 复用。
- 原始目录保留；归档中的 binary 符号链接已改为归档内部链接。原始 config/argv 中的绝对路径作为历史证据保留。
- Sibench S256W12 的约 39.06% IPC 下降原因未定位，保留该点；未做重复试验，不宣称微小排名差异稳定。
- 历史 FDIP 和旧 baseline 不变；FDIP 图表仍是跨二进制描述性比较。
- runtime/ 冻结本次验收/归档脚本，不代表其源码重建了测量二进制；binary/gem5.fast 和原始 source_commit 为测量证据。

校验：

```sh
python3 util/prefetch_reproduction/plots/01_baseline/archive_h2dv_core1_baselines.py --verify-only --out results/prefetch_reproduction/01_baseline/latest-h2dv-fixed
```
