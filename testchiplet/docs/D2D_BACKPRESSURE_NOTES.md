# D2D Backpressure Notes

## 当前代码里的两个关键单位

1. `network flit`
- BookSim 原生的 `Flit`
- 在实验里一个 packet 由多个 `network flit` 组成

2. `UcieFlit`
- 当前代码里的软件包装对象
- 不是按真实字节宽度建模
- 它能承载多少个 `network flit`，由 `ucie_flit_payload` 决定

在我们当前实验配置里：
- `packet_size = 10`
- `ucie_flit_payload = 10`
- `ucie_pack_size = 10`

所以当前语义是：

**1 个完整 packet = 10 个 network flit = 1 个 UcieFlit**

## 为什么之前 chiplet 看起来“没有数据”

核心原因是：

- `packet_size = 10`
- 但之前 `vc_buf_size = 4`

而当前 TX 侧逻辑是：

1. flit 先进 `D2DTxEngine` 的 ingress queue
2. 只有 packet 的 tail 到了，`packet->closed = true`
3. 只有 closed packet 才能进入 pack
4. local router 的 credit 不是每来一个 flit 就返还
5. 而是在 pack 时，flit 被打进 `UcieFlit` 后才返还

这意味着：

- router 只能先把前 4 个 flit 推进 adapter
- 但 packet 一共 10 个 flit
- tail 根本进不来
- packet 永远不 `closed`
- 不 `closed` 就不能 `pack`
- 不能 `pack` 就不会返还 local credit

于是形成卡死：

**前 4 个 flit 卡在 adapter 里，后 6 个 flit 永远进不来。**

## 代码对应

### TX 侧：只有 closed packet 才能 pack
- [d2d_tx_engine.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_tx_engine.cpp#L149)
- [d2d_tx_engine.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_tx_engine.cpp#L274)

### TX 侧：local credit 在 pack 时返回
- [d2d_tx_engine.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_tx_engine.cpp#L297)

### D2D send 受 remote window 限制
- [d2d_adapter.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_adapter.cpp#L295)

### RX 侧：收到完整 UcieFlit 后进入 RX buffer
- [d2d_rx_engine.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_rx_engine.cpp#L72)

### RX 侧：只有本地 router credit 允许时，才逐个吐回 flit
- [d2d_rx_engine.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_rx_engine.cpp#L101)

### RX 侧：window/free_slots 更新
- [d2d_adapter.cpp](/home/shirley/workspace/simulator/booksim2/src/chiplet/d2d_adapter.cpp#L274)

## 当前收敛后的基本理解

要让“整包后再 pack”这条语义能工作，至少要满足：

**`vc_buf_size >= packet_size`**

否则 packet 还没完整进入 adapter，就先被 local credit 卡住了。
