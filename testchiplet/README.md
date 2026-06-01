# testchiplet 说明

这个目录用于放置 `chipletnet + D2DAdapter` 的测试配置、脚本、结果和文档。

## 目录结构

- `configs/`
  - 测试配置和 chiplet 拓扑配置
- `scripts/`
  - 运行脚本和分析脚本
- `docs/`
  - 拓扑说明文档和生成图片
- `runs/`
  - 每次测试的独立运行结果
- `latest_d2d_adapter_connectivity`
  - 最新一次连通性测试结果
- `latest_d2d_adapter_stage_trace`
  - 最新一次分阶段打点测试结果

## 常用脚本

- 连通性测试：
  - `bash testchiplet/scripts/run_d2d_adapter_connectivity.sh`
- 分阶段打点测试：
  - `bash testchiplet/scripts/run_d2d_adapter_stage_trace.sh`
- 项目级验证：
  - `bash scripts/validate_d2d_adapter.sh`

## 常用配置

- 连通性测试配置：
  - `testchiplet/configs/verify_d2d_adapter_connectivity_4chiplet.cfg`
- 分阶段打点测试配置：
  - `testchiplet/configs/verify_d2d_adapter_stage_trace_4chiplet.cfg`

## 如何查看结果

### 1. 连通性测试

看最新结果：

- `testchiplet/latest_d2d_adapter_connectivity/results/d2d_adapter_connectivity_stdout.txt`
- `testchiplet/latest_d2d_adapter_connectivity/results/d2d_adapter_connectivity_watch.log`

### 2. 分阶段打点测试

看最新结果：

- `testchiplet/latest_d2d_adapter_stage_trace/results/d2d_adapter_stage_trace_stdout.txt`
- `testchiplet/latest_d2d_adapter_stage_trace/results/d2d_adapter_stage_trace_watch.log`
- `testchiplet/latest_d2d_adapter_stage_trace/analysis/d2d_adapter_stage_trace_summary.txt`
- `testchiplet/latest_d2d_adapter_stage_trace/analysis/d2d_adapter_stage_trace_filtered.log`

## 结果目录说明

每次运行都会生成一个时间戳目录，例如：

- `runs/d2d_adapter_connectivity/<timestamp>/`
- `runs/d2d_adapter_stage_trace/<timestamp>/`

其中：

- `config/`
  - 本次运行的配置快照
- `results/`
  - 原始标准输出和 watch log
- `analysis/`
  - 仅分阶段测试会有，保存分析摘要和过滤日志

## 建议用法

平时优先看：

- `latest_d2d_adapter_connectivity`
- `latest_d2d_adapter_stage_trace`

这样不用手动找最新时间戳目录。
