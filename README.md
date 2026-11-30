# ATK CPU Golden 优化

`cpu-golden-optimize` 是一个智能体技能，用于优化 ATK 算子测试中 CPU 参考实现的耗时和峰值内存。它从用户平时运行的 ATK 命令出发，在实际 CPU 工作进程中定位输入生成、计算和校验开销，再根据当前算子的依赖、精度和可用资源选择改法。

## 安装与使用

在算子的项目目录运行：

```sh
npx skills add ZhenuYang/cpu-golden-optimize
```

安装后，把执行器、用例 JSON、CPU 节点 YAML 和日常 ATK 命令提供给智能体。在 Codex 中可以这样发起任务：

> 用 `$cpu-golden-optimize` 优化这个算子的 CPU Golden。请从原始用例文件里选一个中等用例，对比优化前后的耗时和峰值内存，并核对数值结果。

## 测试方式

原版与优化版分别放在独立插件目录，使用相同的原始用例文件、白名单和 CPU 节点配置，运行同一条 ATK 命令。以下取自 PoolKeyIndexer 的用法，实际项目填写自己的文件名、代表性用例编号和超时时间。

```sh
atk task -n node_pyaclnn_cpu_acc.yaml -p ./ -c all_pool_key_indexer_Accu.json -wl '[998]' -to 3600
```

默认仅测试 CPU。优化期间使用中等规模用例，保留整份原始 JSON，用 `-wl` 选择要运行的编号。最大 shape 的测试在交付后另行估算时间、内存，并由用户决定是否执行。

完整工作流见[技能入口](SKILL.md)。命令和判定口径见[ATK 命令与验收](references/ATK命令与验收.md)。
