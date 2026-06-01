---
name: layer3-bitcomp-performance
description: "Layer3 global_bitcomp architecture-performance experiment notes."
metadata:
  node_type: memory
  type: project
---

# Layer3 Global Bitcomp Performance

Layer3 is the system-level performance experiment. It is not a bound-tightness experiment.

## Question

Under the same `global_bitcomp` traffic, same packet/router parameters, and XY/DOR routing, how much extra end-to-end performance cost does the 4-chiplet architecture pay compared with a monolithic 4x4 mesh?

## Architectures

| Architecture | Meaning | Template |
|---|---|---|
| `monolithic_4x4` | one 4x4 mesh, 16 terminals | `testchiplet/configs/layer3_monolithic_global_bitcomp_template.cfg` |
| `chiplet_4x2x2` | four 2x2 chiplets connected as a 2x2 chiplet mesh | `testchiplet/configs/layer3_chiplet_global_bitcomp_template.cfg` |

Both now use two service classes:

```text
classes = 2
class 0 = HP
class 1 = BE
class_priority = {1,0}
traffic = {global_bitcomp, global_bitcomp}
packet_size = 8
flit_size = 8
router = iq
num_vcs = 4
vc_buf_size = 16
credit_delay = 1
routing_delay = 1
vc_allocator = separable_input_first
sw_allocator = separable_input_first
```

Chiplet UCIe mode:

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
ucie_unpack_delay = 1
ucie_unpack_delay_by_class = {1,1}
ucie_reinject_interval = 1
ucie_reinject_rate = 1.0
```

Ready-gated feedback is not part of Layer3.

## Script

```text
scripts/run_layer3_bitcomp_perf.py
```

Route/resource dump for the global bit-complement permutation:

```text
scripts/dump_layer3_bitcomp_routes.py
```

Run:

```bash
python3 scripts/dump_layer3_bitcomp_routes.py \
  --out-dir runs/layer3_bitcomp_twoclass/route_dump
```

Outputs:

```text
runs/layer3_bitcomp_twoclass/route_dump/flow_routes.csv
runs/layer3_bitcomp_twoclass/route_dump/tagged_resource_sharing.csv
runs/layer3_bitcomp_twoclass/route_dump/boundary_sharing.csv
```

The dump uses the current 4-chiplet topology and static XY/DOR rules:

```text
global_bitcomp flow: i -> 15-i
chiplet-level XY examples:
  C0 -> C3: C0 -> C1 -> C3, using B01 and B13
  C1 -> C2: C1 -> C0 -> C2, using B10 and B02
  C2 -> C1: C2 -> C3 -> C1, using B23 and B31
  C3 -> C0: C3 -> C2 -> C0, using B32 and B20
```

For tagged flow `0->15`, the route dump reports:

```text
C0.R(0,0).out_E
C0.R(1,0).out_S
B01
B13
C3.R(0,0).out_E
C3.R(1,0).out_S
C3.R(1,1).out_LOCAL_N15
```

and lists other flows sharing each resource. In particular, the directed
boundary resources `B01` and `B13` are shared by the other C0->C3 flows:

```text
1->14, 2->13, 3->12
```

for both HP and BE classes.

Smoke:

```bash
python3 scripts/run_layer3_bitcomp_perf.py \
  --rates 0.02,0.06 \
  --out-root runs/layer3_bitcomp_perf_smoke
```

Full:

```bash
python3 scripts/run_layer3_bitcomp_perf.py \
  --rates 0.02,0.04,0.06,0.08,0.10,0.12,0.14,0.16,0.18,0.20,0.22,0.24,0.26,0.28,0.30 \
  --out-root runs/layer3_bitcomp_twoclass
```

## Current Full Result

Final two-class result directory:

```text
runs/layer3_bitcomp_twoclass_final/
```

Final status:

```text
runs/layer3_bitcomp_twoclass_final/LAYER3_FINAL_STATUS.md
```

Older coarse two-class result directory:

```text
runs/layer3_bitcomp_twoclass/
```

Old single-class result directory:

```text
runs/layer3_bitcomp_perf/
```

Final outputs:

```text
runs/layer3_bitcomp_twoclass_final/layer3_bitcomp_summary.csv
runs/layer3_bitcomp_twoclass_final/layer3_stable_aggregate_summary.csv
runs/layer3_bitcomp_twoclass_final/layer3_knee_probe_summary.csv
runs/layer3_bitcomp_twoclass_final/fig_layer3_latency_vs_load_stable.svg
runs/layer3_bitcomp_twoclass_final/fig_layer3_max_latency_vs_load_stable.svg
runs/layer3_bitcomp_twoclass_final/fig_layer3_throughput_vs_load_stable.svg
runs/layer3_bitcomp_twoclass_final/fig_layer3_hp_latency_vs_load_stable.svg
runs/layer3_bitcomp_twoclass_final/fig_layer3_be_latency_vs_load_stable.svg
runs/layer3_bitcomp_twoclass_final/fig_layer3_hp_max_latency_vs_load_stable.svg
runs/layer3_bitcomp_twoclass_final/fig_layer3_be_max_latency_vs_load_stable.svg
runs/layer3_bitcomp_twoclass_final/fig_layer3_latency_with_knee_probe.svg
runs/layer3_bitcomp_twoclass_final/LAYER3_FINAL_STATUS.md
```

Stable aggregate rows (`sample_period=5000`, `max_samples=3`):

| Arch | Injection rate | Avg packet latency | Accepted packet rate | Saturated |
|---|---:|---:|---:|---:|
| monolithic_4x4 all | 0.005 | 34.66 | 0.0050 | 0 |
| monolithic_4x4 all | 0.010 | 35.22 | 0.0097 | 0 |
| monolithic_4x4 all | 0.015 | 36.12 | 0.0145 | 0 |
| monolithic_4x4 all | 0.020 | 37.77 | 0.0198 | 0 |
| monolithic_4x4 all | 0.025 | 39.33 | 0.0247 | 0 |
| monolithic_4x4 all | 0.030 | 41.40 | 0.0296 | 0 |
| chiplet_4x2x2 all | 0.005 | 73.50 | 0.0050 | 0 |
| chiplet_4x2x2 all | 0.010 | 76.15 | 0.0096 | 0 |
| chiplet_4x2x2 all | 0.015 | 80.68 | 0.0144 | 0 |
| chiplet_4x2x2 all | 0.020 | 88.47 | 0.0198 | 0 |
| chiplet_4x2x2 all | 0.025 | 103.74 | 0.0247 | 0 |
| chiplet_4x2x2 all | 0.030 | 177.97 | 0.0296 | 0 |

Stable aggregate maximum latency:

| Rate | Monolithic max latency | Chiplet max latency | Chiplet/Mono max ratio |
|---:|---:|---:|---:|
| 0.005 | 63 | 105 | 1.67 |
| 0.010 | 59 | 130 | 2.20 |
| 0.015 | 86 | 201 | 2.34 |
| 0.020 | 104 | 303 | 2.91 |
| 0.025 | 110 | 382 | 3.47 |
| 0.030 | 145 | 1202 | 8.29 |

Knee probe:

```text
chiplet_4x2x2:
  0.032 -> completed but high latency, avg = 504.13 cycles
  0.034 -> throughput knee / saturated
  0.036 -> unstable / invalid stats

monolithic_4x4:
  no saturation in 0.005..0.036 stability/knee sweep
```

## Interpretation

At low load, chiplet latency is already higher than monolithic latency because global bit-complement traffic frequently crosses chiplet boundaries and pays UCIe packetization/link/release cost. The maximum-latency gap grows faster than the average-latency gap, so Layer3 should report both average and maximum packet latency. Near saturation, the gap grows quickly: the chiplet system approaches its saturation onset around `0.032-0.034`, while the monolithic mesh remains stable in the same range. For paper figures, use `0.005..0.030` as the stable comparison range and use `0.032/0.034` only to discuss saturation onset.

Sanity check:

```text
The stable range has no aggregate saturation rows. Accepted throughput tracks
offered throughput for both architectures. The rate=0.030 chiplet point is
still valid, but it is already close to the knee and should be described as a
near-knee stable point rather than low-load behavior.
```

Paper wording:

```text
Layer3 is not a tightness experiment. It is an architecture-level performance study under a global permutation traffic pattern. Compared with the monolithic 4x4 mesh, the 4-chiplet system pays additional cross-die boundary cost under global_bitcomp traffic. This cost appears in both average latency and maximum latency, with the maximum-latency gap growing more sharply near saturation because long-distance bit-complement pairs frequently traverse UCIe boundaries.
```
