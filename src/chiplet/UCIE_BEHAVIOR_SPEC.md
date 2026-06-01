# UCIe D2DAdapter Current Behavior Spec

这份文件描述的是**当前代码已经实现的行为**，不是下一版目标模型。

如果后续实现发生变化，这份文件应同步更新；在当前阶段，它的作用是：

- 帮你快速理解 `D2DAdapter`
- 明确当前模型已经支持什么
- 明确当前模型还**没有**支持什么

---

## 1. 当前模型的定位

当前 `D2DAdapter` 是一个位于 chiplet 边界的协议适配层，用于把：

- BookSim 内部的 `Flit`

转换成：

- 跨 die 传输用的 `UcieFlit`

并提供：

- packet 完整重组
- streaming 聚合打包
- TX/RX buffer
- 独立于 NoC credit 的 UCIe window flow control
- RX 侧解包并重新投递到本地 router

当前模型**不**包含：

- control / CXL bypass
- QoS 优先级策略
- 连续多周期序列化发送
- PHY / lane 级建模
- retry / CRC / replay

---

## 2. 基本建模单位

### 2.1 BookSim Flit

- 内部 NoC 的基础单位仍然是 BookSim 原生 `Flit`
- 当前实现没有额外定义新的 NoC 基础粒度

### 2.2 BookSim Packet

- 一个 packet 由多个 `Flit` 组成
- 当前实现通过 `head / tail` 判断 packet 边界
- 只有完整 packet 才允许进入打包阶段

### 2.3 UcieFlit

- `UcieFlit` 是显式的跨 die 传输对象
- 它内部包含多个 `Flit * payload`
- 一个 `UcieFlit` 最多可装 `ucie_flit_payload` 个 BookSim flit

### 2.4 当前聚合关系

当前模型中：

- `1 个 UcieFlit = 最多 N 个 BookSim flit`
- 其中 `N = ucie_flit_payload`

这是一种**flit 个数级**聚合，不是 byte 级或 lane 级建模。

---

## 3. 顶层模块与内部拆分

当前命名统一采用：

- `D2DAdapter`

内部文件拆分如下：

- `d2d_adapter.*`
  - 顶层调度、外部 channel 接线、flow-control 状态、统计
- `d2d_tx_engine.*`
  - TX 侧 ingress / packet reassembly / pack pipeline / tx buffer / local credit return
- `d2d_rx_engine.*`
  - RX 侧 remote receive / unpack delay / local delivery
- `ucie.*`
  - `UcieFlit` 和 `UcieFlowControl`

---

## 4. 当前 TX 行为

### 4.1 输入

TX 端输入是来自本地 router 的 BookSim `Flit`。

这些 flit：

- 按 VC 分开处理
- 按 `head / tail` 聚成 packet

### 4.2 Reassembly 规则

当前实现中：

- flit 进入后先进入 `per-VC packet assembly queue`
- 只有当 packet 的 `tail` 到达后，packet 才被视为 `closed`
- `closed packet` 才允许进入打包选择

因此当前模型**不允许**：

- packet 未完整时提前打包
- 因 timeout 把半个 packet 提前发出

### 4.3 当前没有 Classification

当前实现里没有：

- control traffic
- streaming traffic 之外的单独类别
- CXL bypass

也就是说，当前所有进入 `D2DAdapter` 的 packet 都按同一套 **streaming** 规则处理。

### 4.4 Packing 规则

当前打包策略是：

- 先按 VC 看队头开始的连续 `closed packet`
- 只有这些连续已完整对象才可参与打包
- `D2DTxEngine` 按 round-robin 在各 VC 之间选一个可发送 VC

一个 VC 可被选中的条件是：

1. 从队头开始累计的 `closed flit` 数达到 `ucie_pack_size`
2. 或者这些 `closed flit` 虽未达到 `ucie_pack_size`，但等待时间达到 `ucie_pack_timeout`

一旦选中某个 VC：

- 最多取 `ucie_flit_payload` 个 flit
- 形成 1 个 `UcieFlit`
- 如果一个 packet 大于 `ucie_flit_payload`
  - 会被自然拆成多个连续发送的 segment
- 如果多个完整小 packet 排在前面
  - 可以被聚合到同一个 `UcieFlit`

### 4.5 当前 pack_timeout 语义

`ucie_pack_timeout` 当前只作用于：

- 已经完整但还没凑满 `ucie_pack_size` 的 streaming 聚合等待

它当前**不**作用于：

- 未完整 packet

如果一个 `underfilled UcieFlit` 是因为 timeout 触发形成的：

- 会增加 `pack timeout count`

### 4.6 Local Credit 返回时机

当前 TX 侧对本地 router 的 NoC credit 返回时机是：

- flit 被从 adapter ingress packet queue 中取出
- 并加入 `UcieFlit payload`

也就是说，当前 credit 返回点是：

- `进入 UcieFlit` 时返还

而不是：

- `真正跨 die 发送后返还`
- 或 `远端接收后返还`

这是当前实现的一个明确语义。

### 4.7 Pack Delay 与 TX Buffer

一个 `UcieFlit` 形成后，不会立即进入可发送状态。

当前路径是：

```text
closed packet(s)
  -> pack decision
  -> pack pipeline
  -> tx buffer
  -> remote send
```

其中：

- `ucie_pack_delay` 决定从 pack 完成到进入 `tx buffer` 的等待时间
- `ucie_tx_buffer_size` 限制可缓存的 `UcieFlit` 数量

---

## 5. 当前跨 Die 发送行为

### 5.1 当前发送对象

当前跨 die 发送对象是：

- `1 个完整 UcieFlit`

### 5.2 当前发送模型

当前实现中：

- 只要 `tx buffer` 非空
- 且远端 window 允许
- 就发送一个 `UcieFlit`

发送后：

- 本地记录 `send_time`
- 本地远端窗口视图 `remote_free_slots` 减 1

### 5.3 当前**没有**实现的部分

当前实现**没有**引入：

- lane 宽度驱动的变速发送
- retry / replay / CRC

当前跨 die 发送已经包含：

- 固定的 TX serialization delay
- 把 1 个 `UcieFlit` 拆成 `ucie_serdes_ratio` 个连续 PHY beat
- beat 级 channel 传播
- 收齐 beat 后的固定 RX deserialization delay

但当前仍然不是：

- per-lane / variable-rate 物理层建模

### 5.4 当前链路延迟来源

当前跨 die 延迟主要来自：

- 发送端 `ucie_serialization_cycles`
- beat 级 channel latency
- 接收端 `ucie_rx_deserialization_cycles`

---

## 6. 当前 RX 行为

### 6.1 RX 接收

远端传来的不是完整 `UcieFlit`，而是同一 `UcieFlit` 对应的一串 PHY beat。

当前限制：

- RX 侧需要先收齐 `ucie_serdes_ratio` 个 beat 才能恢复成 1 个 `UcieFlit`
- RX buffer 的容量由 `ucie_rx_buffer_size` 控制
- 若超出容量会报错

### 6.2 Unpack Delay

收齐 beat 并完成 RX deserialization 后，进入 RX buffer：

- `UcieFlit` 还不能立即向本地 router 释放
- 必须等待 `ucie_unpack_delay`

### 6.3 Local Delivery

当 `ucie_unpack_delay` 满足后：

- `D2DRxEngine` 每次尝试从 RX buffer 队头取 1 个 flit
- 只有当本地 router 对应 VC credit 可用时，才会送出

当前释放顺序是：

- 同一 `UcieFlit` 内按 payload 顺序逐个释放

因此当前模型**不允许**：

- 在 RX 侧重新排序
- 同一 `UcieFlit` 内乱序释放

### 6.4 RX buffer 释放点

当一个 `UcieFlit` 内所有 payload flit 都被送出后：

- 该 `UcieFlit` 才从 RX buffer 中删除

这也是当前 RX 侧 window 恢复的基础。

---

## 7. 当前 Flow Control 语义

### 7.1 两层流控

当前实现里存在两套独立流控：

1. `NoC Credit`
   - router 与 adapter 之间
   - 维持 BookSim 原生 VC / buffer 语义

2. `UcieFlowControl`
   - adapter 与 adapter 之间
   - 维持远端 RX buffer 的 window 状态

### 7.2 Remote Window 视图

当前 TX 侧维护：

- `remote_window_valid`
- `remote_free_slots`

只有在以下条件满足时才允许发送新的 `UcieFlit`：

- `remote_window_valid == true`
- `remote_free_slots > 0`

### 7.3 RX 侧广告规则

当前 RX 侧不会返回“每个内部 flit 一个 credit”。

它返回的是：

- `UcieFlit slot` 级别的 window 信息

当 RX occupancy 变化后：

- 计算 `free_slots = ucie_rx_buffer_size - rx_buffer_occupancy`
- 若与上次广告值不同，则发送新的 `UcieFlowControl`

广告内容包括：

- `valid_window`
- `free_slots`

### 7.4 当前 credit/window 恢复语义

当前实现的远端 window 恢复点是：

- RX buffer occupancy 变化时

更具体地说：

- 一个 `UcieFlit` 完全离开 RX buffer 后
- `free_slots` 增加
- 再通过 `UcieFlowControl` 广告给 TX

---

## 8. 当前未实现的 QoS / Bypass

以下内容当前都**没有**实现：

- control traffic 单独分类
- underfilled control bypass
- CXL 特权绕过
- control 优先级仲裁
- streaming / control 混合流仲裁
- 反饥饿约束

因此当前模型应理解为：

- **只有一种 streaming 流量**

而不是：

- 已经支持多协议 QoS

---

## 9. 当前状态机理解

虽然代码没有显式写成一个统一 FSM，但当前行为可以这样理解。

### 9.1 TX 侧

- `ACCUMULATE`
  - 收集 flit 并等待 packet 完整
- `PACK_ELIGIBLE`
  - 队头连续 closed packet 已满足阈值或 timeout
- `PACK_PIPELINE`
  - 已形成 `UcieFlit`，等待 `ucie_pack_delay`
- `WAIT_REMOTE_WINDOW`
  - `tx buffer` 中已有 `UcieFlit`，但远端窗口不可用
- `SEND`
  - 将一个 `UcieFlit` 提交到 remote channel

### 9.2 RX 侧

- `BUFFERED`
  - `UcieFlit` 已进入 RX buffer
- `WAIT_UNPACK_DELAY`
  - 尚未到可释放时间
- `DELIVER_TO_ROUTER`
  - 按本地 VC credit 情况逐个送出 payload flit
- `RELEASE_SLOT`
  - 整个 `UcieFlit` 释放完，恢复 RX free slot

---

## 10. 当前代码与模型的一致性结论

当前代码已经支持：

1. 完整 packet 后再 pack
2. 按 VC round-robin 选择可打包流
3. small packet 聚合与大 packet 分段
4. `pack_timeout` 仅作用于完整 packet 聚合等待
5. 独立的 UCIe window flow control
6. RX buffer + unpack delay + local delivery
7. 统计与 watch log

当前代码明确**还没有**支持：

1. control / bypass / CXL
2. 多周期连续序列化发送
3. PHY 级 beat / lane 建模
4. 更复杂的 QoS 策略

---

## 11. 当前推荐阅读顺序

如果你要对照代码看，建议顺序是：

1. `src/chiplet/d2d_adapter.hpp`
2. `src/chiplet/d2d_tx_engine.hpp`
3. `src/chiplet/d2d_rx_engine.hpp`
4. `src/chiplet/ucie.hpp`
5. `src/networks/chipletnet.cpp`

---

## 12. 当前默认立场

如果你现在不继续改模型，这份实现应按下面这些假设理解：

1. `D2DAdapter` 当前只处理 streaming 流量
2. packet 必须完整后才能打包
3. `UcieFlit` 是显式的跨 die 包装对象
4. pack 依据是 flit 个数，不是 byte 数
5. channel latency 存在，但没有多周期 serialization occupancy
6. RX free slot 通过独立 `UcieFlowControl` 广告给 TX

---

## 13. 修改约定

如果后续你继续改代码，这份文件应该优先保持与实现一致。

建议修改方式：

- 如果你实现了新行为，就把“当前未实现”小节同步删掉
- 如果你决定放弃某个方向，也把相关目标描述删掉
- 不要同时保留“目标行为”和“当前行为”而不标注区别
