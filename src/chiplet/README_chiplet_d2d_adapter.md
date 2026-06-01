## 1. 这次新增模块要解决什么问题

原始的 BookSim 路由器之间通常是直接通过 `FlitChannel` 和 `CreditChannel` 相连的。  
对于 chiplet 场景，这种“router 直接连 router”的模型不够表达真实跨 die 链路中的几个关键行为：

- NoC flit 到 die-to-die flit 的打包
- 跨 die 链路带宽/延迟
- 接收端 buffer
- 独立于 NoC credit 的 die-to-die flow control
- RX 满时对 TX 的 backpressure

因此，这次新增的模块把一条跨 chiplet 逻辑边建模为：

```text
router -> boundary adapter -> UCIe link -> boundary adapter -> router
```

这样，跨 chiplet 传输就不再是“普通 channel”，而是“带协议语义和缓冲的边界适配器”。

## 2. 新模块包含哪些文件

核心文件：

- `src/chiplet/d2d_adapter.hpp`
- `src/chiplet/d2d_adapter.cpp`
- `src/chiplet/d2d_tx_engine.hpp`
- `src/chiplet/d2d_tx_engine.cpp`
- `src/chiplet/d2d_rx_engine.hpp`
- `src/chiplet/d2d_rx_engine.cpp`
- `src/chiplet/ucie.hpp`
- `src/chiplet/ucie.cpp`

接线入口：

- `src/networks/chipletnet.cpp`
- `src/networks/chipletnet.hpp`

验证用配置与脚本：

- `testchiplet/configs/verify_d2d_adapter_connectivity_4chiplet.cfg`
- `testchiplet/scripts/run_d2d_adapter_connectivity.sh`

验证输出：

- `testchiplet/latest_d2d_adapter_connectivity/results/d2d_adapter_connectivity_stdout.txt`
- `testchiplet/latest_d2d_adapter_connectivity/results/d2d_adapter_connectivity_watch.log`

## 3. 模块职责划分

### 3.1 D2DAdapter

`D2DAdapter` 是一个 `TimedModule`，放在跨 chiplet 边界上。

它的职责是：

1. 从本地 boundary router 接收 NoC flit
2. 按 VC 组织 packet FIFO
3. 把多个 NoC flit 打包成一个 `UcieFlit`
4. 进入 TX buffer，等待远端窗口允许发送
5. 通过 UCIe data channel 发往对端
6. 在对端 RX buffer 接收
7. 解包后把 NoC flit 重新送入目标 router
8. 向远端发送独立的 UCIe flow-control 信息

### 3.2 UcieFlit

`UcieFlit` 是跨 die 传输单元，不等同于原生 `Flit`。

它内部携带：

- `vector<Flit *> payload`
- `source_router`
- `dest_router`
- `first_enqueue_time`
- `pack_start_time`
- `send_time`

因此现在的跨 die 模型是：

- NoC 内部传的是 `Flit`
- die-to-die 链路上传的是 `UcieFlit`

### 3.3 UcieFlowControl

`UcieFlowControl` 是独立于 NoC credit 的控制消息。

当前语义是：

- `valid_window = true` 且 `free_slots > 0`
  - TX 可以继续发送新的 `UcieFlit`
- `valid_window = false`
  - 远端 RX buffer 已满，TX 必须暂停

这就是现在的 window/backpressure 机制。

## 4. 当前实现的数据路径

每个跨 chiplet 输出方向都有一个 adapter。

适配器内部的路径如下：

```text
NoC flit
  -> ingress packet FIFO
  -> pack pipeline
  -> TX buffer
  -> PHY serialization
  -> split into PHY beats
  -> UCIe beat channel
  -> beat reassembly
  -> RX deserialization
  -> RX buffer
  -> unpack / local delivery
  -> NoC flit
```

更细一点：

### 4.1 Ingress

- 从本地 router 接收 `Flit`
- 按 `VC` 分类
- 按 packet 聚合
- 记录首个 flit 的进入时间

### 4.2 Pack
 ！！！TO do next：
- round-robin 在可发送 VC 间选择
- 满足任一条件时触发打包：
  - `payload >= ucie_pack_size`
  - 等待时间达到 `ucie_pack_timeout`
- 每个 `UcieFlit` 最多装 `ucie_flit_payload` 个 NoC flit



### 4.3 TX Buffer

- 已打包好的 `UcieFlit` 进入发送缓冲
- 只有远端窗口允许时才真正发出

当前 `serialization` 建模语义是：

- `ucie_serialization_cycles` 表示单个 `UcieFlit` 的序列化周期
- 序列化完成后，1 个 `UcieFlit` 会被拆成 `ucie_serdes_ratio` 个 PHY beat
- beat 在跨 die channel 上按 1 beat / cycle 发送

### 4.4 RX Buffer

- RX 先收齐同一个 `UcieFlit` 的全部 PHY beat
- 收齐后才进入固定的 RX deserialization stage
- deserialization 时延由 `ucie_rx_deserialization_cycles` 控制
- 接收到的 `UcieFlit` 先进入 RX buffer
- 经过 `ucie_unpack_delay` 后才能向本地 router 继续交付

### 4.5 Local Delivery

- 适配器逐个取出解包后的 flit
- 检查目标 router 的 VC credit
- 可接收时再送回本地 router

## 5. Flow Control 如何分层

当前实现里有两套不同的流控，不要混淆：

### 5.1 NoC Credit

用于：

- `router -> boundary adapter`
- `boundary adapter -> router`

作用：

- 保持 BookSim 原生 router/VC buffer 语义

### 5.2 UCIe Flow Control

用于：

- `boundary adapter -> boundary adapter`

作用：

- 表示远端 RX buffer 是否还有 window
- 当 RX 满时，直接阻止新的 `UcieFlit` 发出

这就是“本地 NoC credit”和“跨 die window credit”解耦的关键。

## 6. 在 chipletnet 里是怎么接线的

在 `chipletnet.cpp` 里，一条跨 chiplet 边不再直接连两个 router，而是被拆成四条逻辑路径：

### 6.1 NoC flit path

```text
router -> adapter
adapter -> router
```

### 6.2 NoC credit path

```text
adapter -> router
router -> adapter
```

### 6.3 UCIe flit path

```text
adapter -> adapter
```

### 6.4 UCIe flow-control path

```text
adapter -> adapter
```

所以从逻辑上说，跨 chiplet link 还是一条边；  
从实现上说，已经被拆成 data path 和 control path。

## 7. 目前支持的关键配置参数

当前 adapter 相关配置包括：

- `ucie_flit_payload`
- `ucie_pack_size`
- `ucie_pack_timeout`
- `ucie_tx_buffer_size`
- `ucie_rx_buffer_size`
- `ucie_link_latency`
- `ucie_pack_delay`
- `ucie_rx_deserialization_cycles`
- `ucie_unpack_delay`

推荐理解：

- `ucie_flit_payload`
  - 一个 `UcieFlit` 最多装多少个 NoC flit
- `ucie_pack_size`
  - 打包触发门限
- `ucie_pack_timeout`
  - 不满时的最长等待时间
- `ucie_tx_buffer_size`
  - 已打包待发的 `UcieFlit` 数量上限
- `ucie_rx_buffer_size`
  - 接收端可缓存的 `UcieFlit` 数量上限
- `ucie_link_latency`
  - 跨 die 通道延迟
- `ucie_pack_delay`
  - sender 侧打包处理延迟
- `ucie_unpack_delay`
  - receiver 侧解包处理延迟

## 8. 当前已支持的统计和可观察性

### 8.1 Adapter 内部统计

当前 `D2DAdapter::Display` 已预留这些统计：

- adapter ingress occupancy
- tx buffer occupancy
- rx buffer occupancy
- average pack size
- pack timeout count
- boundary queueing latency
- UCIe link utilization

### 8.2 Watch Log

验证配置中可以通过：

```text
watch_packets = {...};
watch_out = d2d_adapter_watch.log;
```

打开细粒度路径跟踪。

当前 boundary adapter 会打印这些关键阶段：

- `ingress`
- `pack_ucie`
- `send_ucie`
- `receive_ucie`
- `deliver_local`
- `flow_control_update`

这可以直接用于验证一个包是否真的穿过了 boundary adapter 和 UCIe 链路。

## 9. 当前模型的边界

这版实现是“协议级抽象模型”，不是完整的物理 UCIe PHY 模型。

当前没有展开的内容包括：

- bit-level serialization
- lane striping
- CRC / retry
- mixed-VC packing
- 更复杂的 window recovery 策略

也就是说，这一版的目标是：

- 把跨 die 路径独立建模出来
- 能研究打包、buffer、flow control、链路延迟的影响

而不是精确复刻真实 UCIe 物理层。

## 10. 当前验证结论

通过 `testchiplet/verify_d2d_adapter_connectivity_4chiplet.cfg` 的验证可以确认：

- 跨 chiplet 链路已不是 router 直接连 router
- watched packet 会经过 `boundary adapter -> UcieFlit -> flow control -> remote adapter`
- 在 `d2d_adapter_watch.log` 中可以观察到：
  - ingress
  - pack
  - send
  - receive
  - local delivery

因此，这个模块已经具备“跨 die 边界协议适配器”的基本功能

## 11. TO do next

如果后续继续做研究，最自然的下一步通常是：

1. 把 adapter 统计挂到最终仿真总输出中
2. 修改 pack policy
 flit transformation format



这也是当前模块设计成“与 chiplet routing 解耦”的原因。
