---
name: experiment-progress-summary
description: "Current Layer1/Layer2 experiment progress summary for the UCIe boundary paper."
metadata:
  node_type: memory
  type: project
---

# Experiment Progress Summary

This document records the current paper-facing experiment status. The current story is:

```text
Ready-gated feedback is not a main paper feature.
Layer1 validates the two-class end-to-end bound with ready-gating disabled.
Layer2 studies cross-die PHY bandwidth, packetization, and RX release sensitivity using the same two-class Layer1-A baseline.
Layer3 compares monolithic vs chiplet system-level performance under two-class global_bitcomp.
```

## Layer1: Two-Class End-to-End Bound Validation

Layer1 now uses a clean two-class single-boundary case:

```text
class 0 = HP
class 1 = BE
priority: HP > BE
boundary: C0 -> C1
```

Purpose:

```text
Show that the analytical end-to-end bound safely upper-bounds the maximum observed tagged-flow delay, while keeping both HP and BE tight enough for the paper.
```

Main files:

```text
cfg template:  testchiplet/configs/ucie_l1_twoclass_boundary.cfg
bound script:  scripts/compute_l1_twoclass_bounds.py
runner:        scripts/run_l1_twoclass_validation.py
tuner:         scripts/tune_l1_twoclass.py
doc:           tmpdoc/layer1_twoclass_config.md
```

### Layer1-A: Current Paper Main Case

Use this result for the paper’s Layer1-A table and delay-record figure after the BE-unpack=2 rerun:

```text
case: 0005_sync_pt16_hpP14B1_beP200B5ph0
result dir: runs/layer1_twoclass_large_rxq_e2e_sync/0005_sync_pt16_hpP14B1_beP200B5ph0/
paper rerun: runs/layer1_twoclass_large_rxq_e2e_sync_rxrelease/0005_sync_pt16_hpP14B1_beP200B5ph0/
BE-unpack=2 rerun: runs/layer1_twoclass_BEunp2/
bound:      testchiplet/bounds/l1_twoclass_0005_sync_pt16_hpP14B1_beP200B5ph0_bounds.csv
summary:    runs/layer1_twoclass_BEunp2/l1_twoclass_summary.csv
Qian-style delay record: runs/layer1_twoclass_BEunp2/fig_l1_twoclass_qian_delay_record.svg
cfg:        testchiplet/configs/ucie_l1_twoclass_0005_sync_pt16_hpP14B1_beP200B5ph0_rxrelease.cfg
```

Traffic:

```text
HP: class 0, 0 -> 7, periodic_burst(14,1,{0},{0})
BE: class 1, 3 -> 4, periodic_burst(200,5,{3},{0})
```

Boundary:

```text
pack_timeout = 16
ucie_link_latency = 3
ucie_serialization_cycles = 1
ucie_rx_deserialization_cycles = 1
RXQ: C=64, H=56, L=16
ucie_experiment_mode = rx_release
ucie_unpack_delay_by_class = {1,2}
T_gate = 0
```

Main result:

| Flow | D_bound | D_sim_max | Tightness | Violations |
|---|---:|---:|---:|---:|
| HP | 86 | 70 | 0.814 | 0 |
| BE | 244 | 180 | 0.738 | 0 |

Interpretation:

```text
Both HP and BE satisfy D_sim_max <= D_bound.
Both tightness ratios are usable for the paper. This case uses `ucie_experiment_mode = rx_release`, so ready-gated scheduler masking is disabled in the simulator. The current rerun uses the decomposed PHY timing `1 + 3 + 1` and BE unpack delay = 2 cycles.
```

Bound decomposition:

| Flow | T_src | T_pkt | T_sch | T_rxfe | T_rel | T_gate | burst | T_dest | D_bound |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| HP | 17 | 17 | 9.0 | 1 | 3.0 | 0 | 27.43 | 12 | 86 |
| BE | 7 | 17 | 31.8 | 1 | 70.67 | 0 | 104.53 | 12 | 244 |

### Layer1-B: Packetization Sweep

Layer1-B is supporting evidence, not the main case. It explains how `pack_timeout` changes the bound and observed delay. The older no-gate sweep remains useful for trend discussion, but the paper-facing Layer1-A number above should be used for the main correctness/tightness claim.

Historical sweep:

```text
result dir: runs/layer1_twoclass_layerB_nogate/
summary:    runs/layer1_twoclass_layerB_nogate/tune_summary.csv
pack_timeout = {8,12,16,24,32}
```

| pack_timeout | HP bound | HP λ | BE bound | BE λ | Violations |
|---:|---:|---:|---:|---:|---:|
| 8 | 72 | 0.764 | 130 | 0.523 | 0 |
| 12 | 78 | 0.795 | 141 | 0.496 | 0 |
| 16 | 84 | 0.774 | 151 | 0.490 | 0 |
| 24 | 96 | 0.760 | 173 | 0.520 | 0 |
| 32 | 108 | 0.750 | 194 | 0.505 | 0 |

### Deprecated Layer1-C: Ready-Gate Probe

Ready-gate probe results are historical/debug only:

```text
result dir: runs/layer1_twoclass_layerC/
```

Do not use Layer1-C as a main paper result unless the paper reintroduces ready-gated feedback as a feature.

## Layer2: Two-Class No-Gate Sensitivity Sweeps

Layer2 keeps four paper-facing axes and no ready-gate axis. It now starts from the current Layer1-A cfg, so each axis changes one cross-die parameter under the same traffic/topology baseline:

```text
L2.A lane_width sweep
L2.B packetization/load sweep
L2.C RX release sweep
L2.D HP priority-load sweep
```

Main files:

```text
sweep script: scripts/run_layer2_v2_sweep.py
doc:          tmpdoc/layer2_sweep_progress.md
```

Default no-gate baseline:

```text
baseline cfg = testchiplet/configs/ucie_l1_twoclass_0005_sync_pt16_hpP14B1_beP200B5ph0_rxrelease.cfg
classes = 2
HP: 0 -> 7, periodic_burst(14,1,{0},{0})
BE: 3 -> 4, periodic_burst(200,5,{3},{0})
ucie_link_latency = 3
ucie_serialization_cycles = 1
ucie_rx_deserialization_cycles = 1
ucie_rx_buffer_size = 64
ucie_rxq_high_watermark = 56
ucie_rxq_low_watermark = 16
ucie_ready_feedback_delay = 0
```

Layer2 question:

```text
How do cross-die PHY rate, packetization timeout, RX release service, and
heterogeneous priority traffic affect D_sim_max and D_bound?
```

Current L2.A full run:

```text
result dir: runs/layer2_v2_twoclass_BEunp2/
summary:    runs/layer2_v2_twoclass_BEunp2/L2A_lane_summary.csv
L2A rows: 14
T_gate: 0 for all paper-facing rows
mode: ucie_experiment_mode = rx_release
```

L2.A result range:

```text
lane_width = 0.125 -> D_bound = 307, D_sim_max = 184, tightness = 0.599
lane_width = 0.250 -> D_bound = 244, D_sim_max = 180, tightness = 0.738
lane_width = 2.000 -> D_bound = 220, D_sim_max = 177, tightness = 0.805
violations = 0
```

Interpretation:

```text
Increasing normalized PHY bandwidth reduces the scheduler/PHY term, but the
benefit flattens once RX-side reinjection/release becomes dominant.
```

Historical full simulation before the two-class bound fix:

```text
result dir: runs/layer2_v2_nogate/
status: historical only; do not use for current paper figures
```

Current L2.B full run:

```text
result dir: runs/layer2_v2_twoclass_BEunp2/
summary:    runs/layer2_v2_twoclass_BEunp2/L2B_pkt_summary.csv
rows:       36
violations: 0
```

L2.B now keeps the two-class Layer1-A structure and sweeps:

```text
HP: fixed periodic_burst(14,1)
BE: periodic_burst(P,5), P = {400,300,200,160,125,100}
pack_timeout = {0,4,8,16,32,64}
```

At the Layer1-A center load `P=200`:

| pack_timeout | D_bound | D_sim_max | Tightness | Payload util. |
|---:|---:|---:|---:|---:|
| 0 | 193 | 184 | 0.953 | 0.250 |
| 4 | 205 | 184 | 0.898 | 0.250 |
| 8 | 216 | 185 | 0.856 | 0.250 |
| 16 | 244 | 180 | 0.738 | 0.250 |
| 32 | 297 | 184 | 0.620 | 0.397 |
| 64 | 400 | 206 | 0.515 | 0.676 |

Interpretation:

```text
Larger pack_timeout improves UCIe payload utilization because more complete
packets can be aggregated before flush. The price is larger packetization
waiting, so D_bound increases and observed delay can rise.
```

Current L2.D full run:

```text
result dir: runs/layer2_v2_twoclass_BEunp2/
summary:    runs/layer2_v2_twoclass_BEunp2/L2D_priority_summary.csv
rows:       9
violations: 0
```

L2.D keeps BE traffic fixed and sweeps HP control load:

```text
BE: periodic_burst(200,5)
HP: periodic_burst(P,1), P = {40,32,28,24,20,16,14,12,10}
ucie_unpack_delay_by_class = {1,2}
```

Result range:

```text
rho_HP = 0.025 -> D_bound = 134, D_sim_max = 93,  tightness = 0.694
rho_HP = 0.071 -> D_bound = 244, D_sim_max = 180, tightness = 0.738
rho_HP = 0.100 -> D_bound = 493, D_sim_max = 391, tightness = 0.793
```

Interpretation:

```text
Increasing HP control load reduces the residual service available to BE data
traffic. This directly validates the UCIe priority/QoS model
β_BE(t) = β_multi(t) - α_HP(t).
```

Current L2.C full run:

```text
result dir: runs/layer2_v2_twoclass_BEunp2/
summary:    runs/layer2_v2_twoclass_BEunp2/L2C_release_summary.csv
```

L2.C now sweeps destination-side reinjection service rate instead of BE unpack
delay:

```text
ucie_reinject_rate = {1.0,0.95,0.90,0.85,0.80,0.78}
```

Result:

| R_inj flit/cyc | D_bound | D_sim_max | Tightness | Violation | RXQ release max | Max RXQ |
|---:|---:|---:|---:|---:|---:|---:|
| 1.00 | 244 | 180 | 0.738 | 0 | 43 | 4 |
| 0.95 | 267 | 180 | 0.674 | 0 | 43 | 4 |
| 0.90 | 296 | 180 | 0.608 | 0 | 43 | 4 |
| 0.85 | 337 | 180 | 0.534 | 0 | 43 | 4 |
| 0.80 | 395 | 192 | 0.486 | 0 | 44 | 4 |
| 0.78 | 426 | 206 | 0.484 | 0 | 56 | 4 |

Interpretation:

```text
For R_inj >= 0.78, the bound remains safe. As R_inj decreases, the analytical
release/reinjection terms increase and observed delay begins to rise near the
bottleneck. The older R_inj=0.75 edge point is excluded from the paper-facing
sweep because it enters overload.
```

## Layer3: Global Bitcomp Architecture Performance

Layer3 is not a tightness experiment. It compares architecture-level performance under the same two-class global permutation traffic.

Main files:

```text
script:              scripts/run_layer3_bitcomp_perf.py
monolithic template: testchiplet/configs/layer3_monolithic_global_bitcomp_template.cfg
chiplet template:    testchiplet/configs/layer3_chiplet_global_bitcomp_template.cfg
doc:                 tmpdoc/layer3_bitcomp_perf.md
```

Current two-class full run:

```text
final result dir: runs/layer3_bitcomp_twoclass_final/
traffic:    global_bitcomp
stable rates: 0.005,0.010,0.015,0.020,0.025,0.030
knee rates: 0.032,0.034
classes:    2, HP + BE
arches:     monolithic_4x4, chiplet_4x2x2
hp_share:   0.5
```

Layer3 stable aggregate rows:

| Arch | Rate | Avg packet latency | Accepted packet rate | Saturated |
|---|---:|---:|---:|---:|
| monolithic_4x4 | 0.005 | 34.66 | 0.0050 | 0 |
| monolithic_4x4 | 0.010 | 35.22 | 0.0097 | 0 |
| monolithic_4x4 | 0.015 | 36.12 | 0.0145 | 0 |
| monolithic_4x4 | 0.020 | 37.77 | 0.0198 | 0 |
| monolithic_4x4 | 0.025 | 39.33 | 0.0247 | 0 |
| monolithic_4x4 | 0.030 | 41.40 | 0.0296 | 0 |
| chiplet_4x2x2 | 0.005 | 73.50 | 0.0050 | 0 |
| chiplet_4x2x2 | 0.010 | 76.15 | 0.0096 | 0 |
| chiplet_4x2x2 | 0.015 | 80.68 | 0.0144 | 0 |
| chiplet_4x2x2 | 0.020 | 88.47 | 0.0198 | 0 |
| chiplet_4x2x2 | 0.025 | 103.74 | 0.0247 | 0 |
| chiplet_4x2x2 | 0.030 | 177.97 | 0.0296 | 0 |

Knee probe:

```text
chiplet_4x2x2:
  rate 0.032 -> completed, but latency already high (504.13 cycles)
  rate 0.034 -> throughput knee / saturated
  rate 0.036 -> unstable
monolithic_4x4:
  still stable through 0.036 in this probe
```

Paper-facing stable range:

```text
Use 0.005..0.030 for the main latency/throughput comparison.
Use 0.032/0.034 only to discuss chiplet saturation knee.
```

Old single-class result kept for history:

```text
runs/layer3_bitcomp_perf/
```

Outputs:

```text
runs/layer3_bitcomp_twoclass/layer3_bitcomp_summary.csv
runs/layer3_bitcomp_twoclass/fig_layer3_latency_vs_load.svg
runs/layer3_bitcomp_twoclass/fig_layer3_throughput_vs_load.svg
runs/layer3_bitcomp_twoclass/STATUS.md
```

Key result:

| Arch | First saturation rate | Low-load latency at 0.02 |
|---|---:|---:|
| monolithic_4x4 all | 0.08 | 37.80 |
| chiplet_4x2x2 all | 0.04 | 89.94 |

Interpretation:

```text
The chiplet system pays extra UCIe boundary cost under global_bitcomp and saturates earlier. This complements Layer1/Layer2: Layer1 validates the local boundary model, Layer2 isolates boundary parameters, and Layer3 shows the system-level performance impact.
```

## Immediate Paper Use

Use the following Layer1 numbers in the paper draft:

| Flow | D_bound | D_sim_max | Tightness | Violations |
|---|---:|---:|---:|---:|
| HP | 86 | 70 | 0.814 | 0 |
| BE | 244 | 180 | 0.738 | 0 |

Use these Layer1 artifacts:

```text
runs/layer1_twoclass_BEunp2/STATUS.md
runs/layer1_twoclass_BEunp2/l1_twoclass_summary.csv
runs/layer1_twoclass_BEunp2/fig_l1_twoclass_qian_delay_record.svg
runs/layer1_twoclass_BEunp2/fig_l1_twoclass_delay_record.svg
runs/layer1_twoclass_BEunp2/fig_l1_twoclass_decomposition.svg
testchiplet/bounds/l1_twoclass_0005_sync_pt16_hpP14B1_beP200B5ph0_bounds.csv
```

Use these Layer3 artifacts for the architecture-performance subsection:

```text
runs/layer3_bitcomp_perf/layer3_bitcomp_summary.csv
runs/layer3_bitcomp_perf/fig_layer3_latency_vs_load.svg
runs/layer3_bitcomp_perf/fig_layer3_max_latency_vs_load.svg
runs/layer3_bitcomp_perf/fig_layer3_throughput_vs_load.svg
tmpdoc/layer3_bitcomp_perf.md
```
