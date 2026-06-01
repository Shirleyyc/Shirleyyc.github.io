---
name: ucie-parameter-semantics-memory
description: "Decisions and explanations for UCIe latency split, lane_width semantics, Layer2-A PHY isolation, RX release sweep, and Layer3 classes."
metadata:
  node_type: memory
  type: project
---

# UCIe Parameter Semantics Memory

This note records the current decisions after reviewing the simulator code and experiment setup.

## 1. PHY latency split

Old paper-facing setting:

```text
ucie_link_latency = 5
ucie_serialization_cycles = 0
ucie_rx_deserialization_cycles = 0
```

New desired setting:

```text
ucie_link_latency = 3
ucie_serialization_cycles = 1
ucie_rx_deserialization_cycles = 1
```

Meaning:

```text
TX serialization = 1 cycle
pure channel/link latency = 3 cycles
RX deserialization = 1 cycle
total PHY/front-end latency remains 5 cycles
```

This is better for paper explanation because the PHY path is decomposed instead of hiding all latency in `ucie_link_latency`.

Implementation reminder:

```text
Layer1/Layer2/Layer3 paper-facing cfg/templates have been updated.
Keep analytical T_phy/T_link total consistent at 5 unless the formula is explicitly decomposed.
```

## 2. `ucie_lane_width` physical meaning

In the current code, `ucie_lane_width` is not a literal number of physical UCIe lanes.

The implementation in `ChipletNet` is:

```text
beats_per_cycle = ucie_serdes_ratio * ucie_lane_width
```

And one `UcieFlit` is split into:

```text
ucie_serdes_ratio
```

PHY beats.

Therefore:

```text
ucie_lane_width = normalized PHY bandwidth scaling factor
```

Example with:

```text
ucie_serdes_ratio = 4
```

Then:

```text
lane_width = 1.0  -> 4 beats/cycle -> 1 UcieFlit/cycle
lane_width = 0.5  -> 2 beats/cycle -> 1 UcieFlit/2 cycles
lane_width = 0.25 -> 1 beat/cycle  -> 1 UcieFlit/4 cycles
lane_width = 2.0  -> 8 beats/cycle -> 2 UcieFlits/cycle
```

Paper wording should avoid saying "`ucie_lane_width` is the lane count" directly. Better:

```text
We model the number/effective rate of active UCIe lanes by a normalized PHY bandwidth factor.
```

If we want literal lane count later, add a clearer parameter such as:

```text
ucie_active_lanes
```

and map:

```text
ucie_lane_width = active_lanes / baseline_lanes
```

## 3. Layer2-A PHY bandwidth sweep setting

Old Layer2-A special setting, now deprecated:

```text
tagged = f1
rho_f1 = 0.55
rho_f2 = 0.0
rho_f3 = 0.0
pack_timeout = 0
T_pipe = 0
sample_period = 20000
```

Meaning:

```text
tagged = f1:
  Use the highest-priority flow as the tagged flow, so there is no higher-priority scheduler interference.

rho_f1 = 0.55:
  Give the tagged flow enough load to stress the PHY.

rho_f2 = rho_f3 = 0:
  Remove cross-class contention, so the measured trend mainly reflects PHY bandwidth.

pack_timeout = 0:
  Remove packetization waiting, so the sweep does not mix PHY effects with timeout effects.

T_pipe = 0:
  Remove ready-gate/pipeline overshoot terms from the analytical bound in this PHY-only axis.

sample_period = 20000:
  Use a longer measurement window because low-bandwidth PHY cases need more cycles to stabilize.
```

Why deprecated:

```text
The user wants Layer2-A to keep the same traffic/topology/packetization/release conditions as Layer1-A and change only PHY bandwidth.
```

Current Layer2-A setting:

```text
baseline cfg = testchiplet/configs/ucie_l1_twoclass_0005_sync_pt16_hpP14B1_beP200B5ph0_rxrelease.cfg
changed variable = ucie_lane_width only
sample_period = 20000
```

Recommended paper-facing interpretation:

```text
Treat lane_width as normalized PHY bandwidth, not literal lane count.
```

Current cleaner sweep:

```text
ucie_lane_width = {0.125, 0.15, 0.175, 0.20, 0.225, 0.25, 0.30, 0.35, 0.40, 0.50, 0.75, 1.0, 1.5, 2.0}
```

It is centered around the Layer1 baseline:

```text
Layer1 baseline lane_width = 0.25
```

Very low points may saturate and should be marked as model/saturation edge cases.

## 4. Layer2-C RX release sweep

Layer2-C should not be implemented by changing `pack_timeout`.

`pack_timeout` controls TX-side packetization waiting.

RX release is a different stage:

```text
RXQ -> unpack engine -> reinjection arbiter -> destination NoC admission
```

Better knobs for RX release:

```text
ucie_unpack_delay_by_class
ucie_unpack_delay
reinjection service / destination admission capacity
destination-side congestion traffic
```

Current Layer2-C uses:

```text
BE unpack delay = {1, 2, 4, 8, 16, 32}
```

This is the right minimal knob because it directly slows:

```text
RXQ dequeue / unpack output
```

without changing packetization or PHY.

Future option:

```text
Add ucie_reinject_rate or ucie_reinject_interval to D2DRxEngine.
```

This would throttle the reinjection arbiter directly and is physically cleaner
than changing BE unpack delay if the goal is to model destination-side admission
bandwidth.

## 5. Layer3 classes

Layer3 is an architecture-level performance experiment:

```text
monolithic 4x4 vs 4-chiplet 2x2x2x2
traffic = global_bitcomp
```

Old baseline:

```text
classes = 1
```

meaning all traffic belonged to one best-effort class.

Reason:

```text
Layer3 is not studying HP/BE QoS or strict-priority scheduling.
It studies the architecture-level cost of crossing UCIe boundaries under global_bitcomp.
```

Current requested baseline:

```text
classes = 2
class 0 = HP
class 1 = BE
traffic = {global_bitcomp, global_bitcomp}
injection_rate = {HP_share * total_rate, BE_share * total_rate}
```

This means every node can inject both HP and BE bit-complement traffic.
