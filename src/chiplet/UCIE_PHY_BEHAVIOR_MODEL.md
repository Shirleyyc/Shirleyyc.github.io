# UCIe PHY Behavioral Model v1

这份文件定义的是当前 `booksim2/chiplet` 分支中，面向仿真的第一版 UCIe PHY 行为模型。

目标不是复刻完整 PHY 电路，而是把跨 die 数据路径拆成几个可以单独校准、单独替换的行为阶段。

---

## 1. 为什么先做 behavioral PHY

对当前仿真最重要的是：

- 区分打包、序列化、链路传播、接收解包这几段延迟
- 保持模块之间职责清晰，后续可以逐步替换成更细的速率 / lane / retry / training 模型
- 先把时延来源拆开，而不是把所有 PHY 影响都塞进一个 `link_latency`

因此 v1 只保留四段时间分量：

- `pack_delay`
- `serialization_cycles`
- `channel_latency`
- `unpack_delay`

当前代码已经扩展成五段，其中 RX 侧新增了一个轻量 `deserialization` 阶段：

- `pack_delay`
- `tx_serialization_cycles`
- `channel_latency`
- `rx_deserialization_cycles`
- `unpack_delay`

当前代码中的映射是：

```text
NoC flit(s)
  -> D2DTxEngine packet assembly + pack_delay
  -> UciePhyTxPipeline serialization_cycles
  -> split into ucie_serdes_ratio PHY beats
  -> UciePhyBeatChannel channel_latency
  -> beat reassembly
  -> D2DRxEngine deserialization_cycles
  -> D2DRxEngine unpack_delay
  -> local router delivery
```

---

## 2. 从 UCIe 2.0 里先抽哪些 PHY 概念

先只抽会影响行为建模的概念，不把模拟拉进完整电路细节。

### 2.1 Rate / data rate

UCIe 2.0 的链路速率是 PHY 行为建模的第一关键参数。

- UCIe 官方规格页说明 UCIe 3.0 的 48 GT/s 和 64 GT/s 是在 UCIe 2.0 的 32 GT/s 基础上提升而来
- 因此可以把 `32 GT/s` 视为 UCIe 2.0 的高性能速率目标

对仿真来说，`rate` 不一定要一开始就直接进代码；v1 可以先把它折算成：

- `serialization_cycles`

后续如果要更物理化，可以再引入：

- `ucie_phy_rate_gts`

并通过 `UcieFlit` 有效比特数和 lane 宽度推导出 `serialization_cycles`

### 2.2 Multi-lane / module width

UCIe PHY 不是单 lane 行为，宽度会直接影响吞吐和序列化时间。

公开官方问答里给出的典型概念包括：

- 标准封装常见 `x16`
- 高密度 advanced package 可见 `x64`
- 宽度与 overhead、时钟分发、lane skew 之间有折中

对仿真来说，`multi-lane` 最直接的表达不是先做每 lane 仿真，而是先做：

- `module_width_lanes`

然后通过它影响：

- 链路峰值带宽
- `serialization_cycles`

v1 仍然可以不把 `module_width_lanes` 放进代码路径，而是在设计上先把它定义成未来用于推导 `serialization_cycles` 的参数。

### 2.3 Logical lane vs physical lane

官方问答明确区分了：

- physical lane numbering
- logical lane numbering

它们和 lane reversal / mapping 相关。

这对 v1 behavioral 模型不是关键时延来源，所以当前建议：

- 记录为未来 lane repair / remap 阶段需要考虑的概念
- v1 不做 per-lane mapping

### 2.4 Spare lanes / repair

官方问答提到 advanced package 中存在 spare lane 机制。

这说明真实 PHY 会有：

- 降宽运行
- repair 后有效 lane 数变化

但这些属于链路训练 / 可靠性 / 降级运行范畴。v1 先不做，只保留接口上的扩展位：

- 未来允许 `effective_lane_count != nominal_lane_count`

### 2.5 Link initialization / negotiated width and frequency

官方问答说明初始化阶段会协商：

- width
- lane numbering
- frequency
- protocol support

所以仿真里最好从一开始就把这些看成“链路配置态”，即使第一版先静态指定。

v1 建议：

- 配置文件静态指定 `serialization_cycles` 与 `channel_latency`
- 暂不模拟训练过程

### 2.6 Deterministic latency

官方公开材料提到 UCIe 可支持确定性时延目标，并给出过 round-trip 延迟量级指导。

对当前仿真来说，这意味着我们应该：

- 保持 pipeline 分段清晰
- 不把所有时延揉在一起
- 允许后续在某一段加入固定补偿或抖动模型

---

## 3. v1 建议怎么表达

### 3.1 当前就落地的参数

- `ucie_pack_delay`
  - 从组好一个 `UcieFlit` 到进入 PHY 可发送队列前的等待
- `ucie_serialization_cycles`
  - 一个 `UcieFlit` 占用发送序列化器的周期数
- `ucie_link_latency`
  - 从发射端 PHY 推到接收端输入的传播延迟
- `ucie_rx_deserialization_cycles`
  - 接收端把完整到达的 `UcieFlit` 变成“可进入 RX unpack buffer”前的等待
- `ucie_unpack_delay`
  - 接收端在把 `UcieFlit` 内容重新释放给本地 router 前的等待

### 3.2 建议保留但先不强推入实现的参数

- `ucie_phy_rate_gts`
- `ucie_phy_module_lanes`
- `ucie_phy_flit_bits`
- `ucie_phy_encoding_efficiency`

这些参数的目标是未来支持：

```text
serialization_cycles =
  ceil(ucie_phy_flit_bits /
       (ucie_phy_module_lanes * effective_bits_per_lane_per_cycle))
```

但在 v1，为了减少改动和调参复杂度，可以先手工给定 `serialization_cycles`。

---

## 4. 当前代码里的模块职责

### 4.1 `D2DTxEngine`

负责：

- 本地 `Flit` ingress
- packet 重组
- pack 策略
- `pack_delay`

不负责：

- lane 速率细节
- channel 传播

### 4.2 `UciePhyTxPipeline`

负责：

- 发射端 behavioral PHY 序列化占用
- `serialization_cycles`

不负责：

- 远端窗口管理
- RX 解包

### 4.3 `UcieFlitChannel`

负责：

- die-to-die 传播延迟
- `channel_latency`

当前代码里，跨 die channel 上传输的已经不是完整 `UcieFlit`，而是：

- `UciePhyBeat`

也就是：

- TX fixed serialization delay
- `serdes_ratio` 个 beat 发到链路上
- RX 收齐 beat 后再进入 fixed deserialization delay

### 4.4 `D2DRxEngine`

负责：

- 接收端 behavioral PHY deserialization
- 接收端 buffer
- `unpack_delay`
- 回送本地 router

---

## 5. v1 明确不做什么

这一版先不模拟：

- per-lane 传输
- clock / track / valid 细节
- sideband 训练流量
- retry / replay / CRC 电气层后果
- lane repair 过程
- BER 驱动的错误注入
- FDI/RDI 寄存器级配置

这些都可以在当前模块边界上增量加入，不需要推翻 v1 架构。

---

## 6. 观测建议

为了能看清每个 `UcieFlit` 穿过 behavioral PHY 的延迟分布，建议至少记录这些时间点：

- `first_enqueue_time`
- `pack_start_time`
- `serialize_start_time`
- `serialize_done_time`
- `send_time`
- `channel_arrive_time`
- `deserialize_done_time`
- `unpack_done_time`

这样可以直接拆出：

- pack 等待
- serialization 占用
- channel 传播
- RX unpack

---

## 7. v1 之后的自然演进

下一步如果要从“行为级”往“参数可推导级”走，优先顺序建议是：

1. 引入 `rate` 和 `module_width_lanes`
2. 用它们推导 `serialization_cycles`
3. 再考虑有效 lane 数、降宽和 repair
4. 最后才碰 training / sideband / error handling

这样能保证模型复杂度和收益比较匹配。

---

## 8. 官方公开资料

以下几条来自 UCIe 官方公开页面，足够支撑 v1 behavioral 建模：

- UCIe 官方规格页：
  - https://www.uciexpress.org/specifications
- UCIe 官方问答回顾：
  - https://www.uciexpress.org/post/introduction-to-ucie-webinar-q-a-recap

这些公开材料能支持我们提炼出：

- 2.0/3.0 速率演进
- x16 / x64 这样的模块宽度概念
- negotiated width / frequency
- logical lane / physical lane
- spare lane / repair 的存在

但它们不包含你后续如果要做更细校准时需要的全部实现细节。到那一步，再对照完整规范补即可。
