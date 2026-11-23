# Functional 默认固定配置与 FDIP/PDIP 参考

用户于 2026-11-23 指定：之后 functional（func）数据默认以本归档为准。

- 版本：`h2dv-functional25-fixed31-fdip-pdip-core1only-ptwoff-10m100m-20261123-archive`；25 个完整 workload，每个 31 固定配置及同二进制 FDIP/PDIP，共 825/825。
- 这是完整 workload 子集；源实验仍未全部完成。Hyadapt、TPCH 不在本参考范围。
- core1 测量，其他核仅 FDIP；10M 预热、100M 测量；PTW/DB 关闭，reverse/shared-tail。
- `baseline-fdip.csv`、`baseline-pdip.csv` 是本批 functional 分母；不能换用 11-workload SimPoint 分母。
- `fixed-configurations.csv` 保存 775 个固定点；`runs/` 保留 825 个原始结果；`binary/` 保留二进制。
- `commands.json` 与 `source-evidence/` 保留原始命令及路径，不伪装成已执行的归档路径命令。
- GeoMean：PDIP/FDIP +4.282%；逐 workload 最优/PDIP +6.771%；逐 workload 最优/FDIP +11.343%。
- Lusearch 的执行阶段显著不一致；Java 的大 IPC 增益不能直接解释为耗时或业务吞吐收益。
- 本参考归档实测值并保留上述限制，不认证所有性能差异均由预取导致。

## 验证与重绘

```sh
cd /data1/GB/gem5
python3 util/prefetch_reproduction/plots/01_baseline/archive_h2dv_functional_reference.py --verify-only --out results/prefetch_reproduction/01_baseline/h2dv-functional25-fixed31-fdip-pdip-core1only-ptwoff-10m100m-20261123-archive
```

详细配置、逐点哈希、范围及限制见 `registration.json` 和 `archive-validation.json`。
