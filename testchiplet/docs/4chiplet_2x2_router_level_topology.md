# 4-Chiplet 2x2 Router-Level Topology

对应配置：

- [explicit_chiplet_topology_4chiplet_2x2.cfg](/home/shirley/workspace/simulator/booksim2/testchiplet/explicit_chiplet_topology_4chiplet_2x2.cfg)
- [chiplet_links_4chiplet_2x2.txt](/home/shirley/workspace/simulator/booksim2/testchiplet/chiplet_links_4chiplet_2x2.txt)

记号：

- `R#`：global router id
- `[R#]`：gateway / boundary router
- `----` / `|`：chiplet 内部 mesh 链路
- `====`：跨 chiplet 链路

## 1. Chiplet 级布局

```text
  C0 -------- C1
  |           |
  |           |
  C2 -------- C3
```

## 2. 每个 Chiplet 内部的 Router 编号

每个 chiplet 都是一个 `2 x 2` mesh，router 编号按行优先：

```text
C0                        C1
(0,0) R0 ---- R1 (1,0)    (0,0) R4 ---- R5 (1,0)
       |       |                 |       |
       |       |                 |       |
(0,1) R2 ---- R3 (1,1)    (0,1) R6 ---- R7 (1,1)

C2                        C3
(0,0) R8 ---- R9 (1,0)    (0,0) R12 --- R13 (1,0)
       |       |                 |       |
       |       |                 |       |
(0,1) R10 --- R11 (1,1)   (0,1) R14 --- R15 (1,1)
```

gateway / boundary router 是：

- `C0`: `[R1]`, `[R3]`
- `C1`: `[R5]`, `[R6]`
- `C2`: `[R11]`
- `C3`: `[R14]`, `[R15]`

## 3. 完整 Router 级互联图

```text
top row

  Chiplet C0                                          Chiplet C1

  R0 -------- [R1]                               R4 -------- [R5]
  |            ||                                |            ||
  |            ||  C0 -> C2                      |            ||  C1 -> C3
  |            ||  [R1] ==== [R11]              |            ||  [R5] ==== [R15]
  |            ||                                |            ||
  R2 -------- [R3] ======== [R6] -------- R7
               C0 -> C1


bottom row

  Chiplet C2                                          Chiplet C3

  R8 -------- R9                                 R12 ------- R13
  |            |                                  |           |
  |            |                                  |           |
  |            [R11] ======== [R14] ------- [R15]
  |               C2 -> C3
  R10 ------- [R11]
```

## 4. 拆开看 4 条跨 Chiplet 链路

```text
1. C0 <-> C1
   [R3] ==== [R6]

2. C0 <-> C2
   [R1] ==== [R11]

3. C1 <-> C3
   [R5] ==== [R15]

4. C2 <-> C3
   [R11] ==== [R14]
```

## 5. 用 Router id 看跨片邻接关系

```text
R3  <-> R6
R1  <-> R11
R5  <-> R15
R11 <-> R14
```

其中：

- `R11` 是这个例子里唯一一个连了两个 chiplet 邻居的 router
- 所以 `R11` 同时承担：
  - `C2 -> C0`
  - `C2 -> C3`

## 6. 对照跨 Die 路由时最常见的 4 组路径

```text
C0 -> C3 : [R3] ==== [R6] ... [R5] ==== [R15]
C1 -> C2 : [R6] ==== [R3] ... [R1] ==== [R11]
C2 -> C1 : [R11] ==== [R14] ... [R15] ==== [R5]
C3 -> C0 : [R14] ==== [R11] ... [R11] ==== [R1]
```

这里中间的 `...` 表示在中转 chiplet 内部走本地 router-to-router mesh。

## 7. 和当前 boundary adapter 的关系

每一条 `====` 实际上在实现里不是 router 直接连 router，而是：

```text
router -> d2d_adapter -> UCIe flit / flow-control -> d2d_adapter -> router
```

例如：

```text
R3 -> boundary_r3_to_r6 -> UCIe -> boundary_r6_to_r3 -> R6
R1 -> boundary_r1_to_r11 -> UCIe -> boundary_r11_to_r1 -> R11
```

所以这张 router 级图可以理解为“逻辑拓扑图”，而 `d2d_adapter_watch.log` 里看到的是这些逻辑边在实现层的具体模块名。
