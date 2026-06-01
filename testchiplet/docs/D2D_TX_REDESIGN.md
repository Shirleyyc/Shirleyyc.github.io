# D2D TX Redesign Notes

## 背景

当前实现里，TX 侧的 local credit 返回时机绑定在：

- flit 被打进 `UcieFlit`

也就是说，router 不是在“adapter 收下 flit”时拿回 credit，而是在“adapter 完成 packetization”时才拿回 credit。

这会在以下场景里变得不合理：

- `ucie_flit_payload` 很大，例如 64
- 单个 packet 很小，例如 10
- 或 packet 需要先在 adapter 里积累多个 packet 才能凑成一个 `UcieFlit`

在这种情况下，如果 local credit 仍然等到 `UcieFlit` 形成后再返回，就会出现：

1. router 先送进一部分 flits
2. adapter 还没凑够一个 `UcieFlit`
3. local credit 不返回
4. tail / 后续 packet 进不来
5. aggregation 反而永远也凑不满

## 建议的新分层

### 1. Ingress Buffer
- 只负责接收来自 router 的 network flits
- local router credit 与这个层的可用空间绑定

### 2. Packet Assembly Buffer
- 按 VC / packet 聚合完整 packet
- 这是 network-flit 级别的长期驻留层
- packet 需要在这里变成 “ready packet / ready segment”

### 3. Aggregation / Format Transform
- 从 assembly buffer 中挑选 ready 数据
- 聚合成一个或多个 `UcieFlit`
- 这里才处理：
  - `ucie_flit_payload`
  - `pack_size`
  - `pack_timeout`

### 4. TX Buffer
- 只存已经形成好的 `UcieFlit`
- 等 remote window / free slots 允许后发送

## 两套流控应该分开

### A. local credit
- `router <-> D2DAdapter`
- 语义：adapter 还能不能再收更多 network flits
- 依赖：ingress / assembly 的空位

### B. remote flow control
- `D2DAdapter <-> remote D2DAdapter`
- 语义：remote 还能不能再收更多 `UcieFlit`
- 依赖：remote RX buffer / remote free_slots

## 为什么这比当前实现更合理

因为这样一来：

- `UcieFlit = 64 network flits`
- `packet_size = 10`

时也不会卡死。

可能的行为会变成：

1. 多个 packet 先被吸收到 assembly buffer
2. router 只要看到 assembly 还有空位，就继续收到 local credit
3. aggregator 从多个 ready packet 中凑 64 个 flits，形成一个 `UcieFlit`
4. 如果凑不满，再由 `timeout` 或 underfilled policy 决定何时发送

## 当前实现和建议实现的关键差别

### 当前实现
- local credit returned on `pack`
- assembly 和 packetization 绑定太紧
- `vc_buf_size < packet_size` 时很容易半包卡死

### 建议实现
- local credit returned on `admission / assembly release`
- assembly 是独立层
- packetization 只影响 UcieFlit 形成，不影响 router 能否继续把 flits 送进 adapter

## 这和 boundary router 的关系

boundary router 不应该直接“等待 UcieFlit 完成”。

它真正该看到的是：

- 这个 D2D 边界还能不能继续吸收 network flits

所以 boundary router 与：

- ingress buffer
- packet assembly buffer

是强关联的；

而与：

- `tx buffer`
- remote window

是间接关联的。

## 当前代码里已经能对上的地方

### TX 侧 packet assembly
- [d2d_tx_engine.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_tx_engine.cpp#L189)

### TX 侧 current local credit return
- [d2d_tx_engine.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_tx_engine.cpp#L297)

### TX 侧 send 受 remote window 限制
- [d2d_adapter.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_adapter.cpp#L295)

### RX 侧 current free_slots update
- [d2d_adapter.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_adapter.cpp#L274)

## 建议的下一步实现顺序

1. 先重新定义 local credit 语义
2. 再把 assembly 从 “pack 前暂存” 提升成真正的独立缓冲层
3. 最后再重构 `pack_timeout / underfilled UcieFlit` 的策略
