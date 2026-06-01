# Layer3 Final Status: Two-Class Global Bitcomp Architecture Performance

This is the final paper-facing Layer3 run. Layer3 is not a bound-tightness experiment. It compares system-level performance of a monolithic 4x4 mesh and a 4-chiplet 2x2x2x2 system under the same two-class `global_bitcomp` traffic.

## Configuration

```text
classes = 2
class 0 = HP
class 1 = BE
traffic = {global_bitcomp, global_bitcomp}
hp_share = 0.5
routing = deterministic XY/DOR
packet_size = 8 flits
flit_size = 8 bytes
router = iq
num_vcs = 4
vc_buf_size = 16
```

Chiplet UCIe baseline:

```text
ucie_experiment_mode = rx_release
ucie_lane_width = 1.0
ucie_flit_payload = 8
ucie_pack_size = 8
ucie_pack_timeout = 16
ucie_link_latency = 3
ucie_serialization_cycles = 1
ucie_rx_deserialization_cycles = 1
ucie_rx_buffer_size = 64
ucie_rxq_high_watermark = 60
ucie_rxq_low_watermark = 32
ucie_ready_feedback_delay = 0
ucie_unpack_delay_by_class = {1,1}
ucie_reinject_interval = 1
ucie_reinject_rate = 1.0
```

## Run

```text
result dir = runs/layer3_bitcomp_twoclass_final
rates = {0.005,0.010,0.015,0.020,0.025,0.030,0.032,0.034}
sample_period = 5000
max_samples = 3
```

## Paper-Facing Stable Range

Use `0.005..0.030` for the main Layer3 latency/throughput figures. These points have no aggregate saturation and accepted throughput tracks offered throughput for both architectures.

| Rate | Monolithic latency | Chiplet latency | Chiplet/Mono | Monolithic accepted | Chiplet accepted |
|---:|---:|---:|---:|---:|---:|
| 0.005 | 34.66 | 73.50 | 2.12 | 0.0050 | 0.0050 |
| 0.010 | 35.22 | 76.15 | 2.16 | 0.0097 | 0.0096 |
| 0.015 | 36.12 | 80.68 | 2.23 | 0.0145 | 0.0144 |
| 0.020 | 37.77 | 88.47 | 2.34 | 0.0198 | 0.0198 |
| 0.025 | 39.33 | 103.74 | 2.64 | 0.0247 | 0.0247 |
| 0.030 | 41.40 | 177.97 | 4.30 | 0.0296 | 0.0296 |

Maximum packet latency in the same stable range:

| Rate | Monolithic max latency | Chiplet max latency | Chiplet/Mono max ratio |
|---:|---:|---:|---:|
| 0.005 | 63 | 105 | 1.67 |
| 0.010 | 59 | 130 | 2.20 |
| 0.015 | 86 | 201 | 2.34 |
| 0.020 | 104 | 303 | 2.91 |
| 0.025 | 110 | 382 | 3.47 |
| 0.030 | 145 | 1202 | 8.29 |

## Knee Probe

Use these only to discuss the saturation knee, not as low-load stable points.

| Arch | Rate | Avg packet latency | Accepted rate | Saturation |
|---|---:|---:|---:|---|
| monolithic_4x4 | 0.032 | 43.16 | 0.0317 | no |
| chiplet_4x2x2 | 0.032 | 504.13 | 0.0311 | near-knee but completed |
| monolithic_4x4 | 0.034 | 44.85 | 0.0335 | no |
| chiplet_4x2x2 | 0.034 | 1263.01 | 0.0311 | throughput knee |

## Figures

Main figures:

```text
fig_layer3_latency_vs_load_stable.svg
fig_layer3_max_latency_vs_load_stable.svg
fig_layer3_throughput_vs_load_stable.svg
```

Optional supporting figures:

```text
fig_layer3_hp_latency_vs_load_stable.svg
fig_layer3_be_latency_vs_load_stable.svg
fig_layer3_hp_max_latency_vs_load_stable.svg
fig_layer3_be_max_latency_vs_load_stable.svg
fig_layer3_latency_with_knee_probe.svg
```

Raw script figures:

```text
fig_layer3_latency_vs_load.svg
fig_layer3_throughput_vs_load.svg
```

## Interpretation

At the same offered global bit-complement load, the chiplet architecture has higher packet latency because many packets cross UCIe boundaries and pay packetization, cross-die transfer, scheduling, and RX release overheads. The gap is more visible in maximum latency than in average latency, showing that cross-die boundaries amplify tail delay before aggregate throughput collapses. The chiplet system approaches its throughput knee around `0.032-0.034`, while the monolithic 4x4 mesh remains stable in the same range.

Paper statement:

```text
Layer3 shows the system-level consequence of the boundary effects validated in Layer1 and isolated in Layer2. Under two-class global_bitcomp traffic, the 4-chiplet system has a consistently higher end-to-end latency than the monolithic 4x4 mesh and reaches its saturation knee earlier because long-distance bit-complement flows concentrate traffic on UCIe boundaries.
```
