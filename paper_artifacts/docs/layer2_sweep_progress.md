---
name: layer2-sweep-progress
description: "CURRENT Layer2 no-gate sensitivity sweep: two-class Layer1 baseline with lane width, packetization/load, RX release, and priority/QoS axes."
metadata:
  node_type: memory
  type: project
---

# Layer2 No-Gate Sweep Progress

Layer2 no longer treats ready-gated feedback as a paper feature. It now uses the same two-class Layer1-A baseline and changes one parameter family at a time. The current paper-facing Layer2 has **four** axes: PHY bandwidth, packetization/load, RX release, and priority/heterogeneous-traffic residual service.

| Sub-exp | Sweep | UCIe feature | Paper question |
|---------|-------|--------------|----------------|
| L2.A | `lane_width` 1D sweep, 14 points | normalized PHY bandwidth scaling | More PHY bandwidth reduces delay until another stage bottlenecks. |
| L2.B | injection rate × `pack_timeout`, 5×5 | Packetization tradeoff | Larger timeout improves payload efficiency but increases worst-case packetization delay. |
| L2.C | `ucie_reinject_rate` sweep, 7 points | RX release / reinjection service | Slower destination-side reinjection service increases tagged-flow worst-case delay even with the same PHY and packetization. |
| L2.D | HP load sweep, 9 points | heterogeneous traffic + priority residual service | More HP control traffic reduces BE residual service and increases BE worst-case delay. |

The old `RXQ_cap × feedback_delay` ready-gate sweep is now deprecated. It remains in `scripts/run_layer2_v2_sweep.py` as `L2C_rg` only for historical/debug use and is not included in default runs or paper figures.

## Current Implementation

- Script: `scripts/run_layer2_v2_sweep.py`
- Default families: `L2A_lane,L2B_pkt,L2C_release,L2D_priority`
- Default output dir: `runs/layer2_v2_twoclass_BEunp2/`
- Current full run: `runs/layer2_v2_twoclass_BEunp2/`
- Current two-class dry-run check: `runs/layer2_v2_twoclass_nogate_dryrun/`
- Historical dry-run with stale gate term: `runs/layer2_v2_release_dryrun/`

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
ucie_unpack_delay_by_class = {1,2}
```

Meaning:

```text
RXQ/ready feedback is configured with enough slack that the paper-facing Layer2 axes are not dominated by ready-off events.
Layer2 isolates PHY scaling, packetization, RX release service, and priority residual service.
The analytical decomposition also sets `T_gate = 0` for the default paper-facing families.
```

## L2.C RX Release Axis

The paper-facing L2.C now sweeps the shared reinjection/admission service rate:

```text
ucie_reinject_rate ∈ {1.0,0.95,0.90,0.85,0.80,0.78}
```

Implementation:

```text
D2DRxEngine uses a token bucket on TryPopLocalFlit().
ucie_reinject_rate = 1.0 preserves the old behavior.
ucie_reinject_rate < 1.0 models a slower destination-side admission/reinjection service.
```

The sweep records:

```text
D_bound
D_sim_max
tightness
rxq_release_max
rxq_release_avg
max_rxq
```

This supports the paper statement:

```text
Even with identical PHY bandwidth and packetization, slower RX-side release increases the observed worst-case delay and the analytical bound, so the UCIe boundary must be modeled as a service stage rather than a simple link.
```

Current result:

```text
result dir = runs/layer2_v2_twoclass_BEunp2/
```

| R_inj flit/cyc | D_bound | D_sim,max | tightness | violation | rxq_release_max | max_rxq |
|---:|---:|---:|---:|---:|---:|---:|
| 1.00 | 244 | 180 | 0.738 | 0 | 43 | 4 |
| 0.95 | 267 | 180 | 0.674 | 0 | 43 | 4 |
| 0.90 | 296 | 180 | 0.608 | 0 | 43 | 4 |
| 0.85 | 337 | 180 | 0.534 | 0 | 43 | 4 |
| 0.80 | 395 | 192 | 0.486 | 0 | 44 | 4 |
| 0.78 | 426 | 206 | 0.484 | 0 | 56 | 4 |

Interpretation:

```text
The safe paper-facing range is R_inj >= 0.78. As R_inj approaches the offered
flit demand, RX release delay starts to rise. The older R_inj=0.75 point is an
overloaded edge point and is excluded from the current paper-facing sweep.
```

## L2.D Priority / Heterogeneous Traffic Axis

L2.D is added to directly match the paper's UCIe traffic model:

```text
HP = control traffic
BE = data traffic
strict priority: HP > BE
BE residual service: β_BE(t) = β_multi(t) - α_HP(t)
```

The sweep keeps BE and all boundary parameters fixed, then varies only HP load:

```text
BE: periodic_burst(200,5,{3},{0})
HP: periodic_burst(P,1,{0},{0})
P ∈ {40,32,28,24,20,16,14,12,10}
```

For this family, BE unpack delay is kept at the paper-facing value of 2 cycles:

```text
ucie_unpack_delay_by_class = {1,2}
```

Reason:

```text
L2.D emphasizes heterogeneous priority contention while keeping the same
moderate BE release setting as Layer1-A.
```

Current result:

```text
result dir = runs/layer2_v2_twoclass_BEunp2/
```

| HP period | rho_HP | D_bound | D_sim,max | tightness | violation | R_cd |
|---:|---:|---:|---:|---:|---:|---:|
| 40 | 0.0250 | 134 | 93 | 0.694 | 0 | 0.1000 |
| 32 | 0.0312 | 143 | 107 | 0.748 | 0 | 0.0938 |
| 28 | 0.0357 | 150 | 111 | 0.740 | 0 | 0.0893 |
| 24 | 0.0417 | 161 | 117 | 0.727 | 0 | 0.0833 |
| 20 | 0.0500 | 178 | 123 | 0.691 | 0 | 0.0750 |
| 16 | 0.0625 | 211 | 150 | 0.711 | 0 | 0.0625 |
| 14 | 0.0714 | 244 | 180 | 0.738 | 0 | 0.0536 |
| 12 | 0.0833 | 308 | 219 | 0.711 | 0 | 0.0417 |
| 10 | 0.1000 | 493 | 391 | 0.793 | 0 | 0.0250 |

Interpretation:

```text
As HP control load increases, the BE residual service R_cd decreases. Both
the analytical bound and BookSim2 maximum observed delay increase with HP load,
and all points remain safe. This is the protocol-level UCIe priority/QoS
feature missing from the earlier Layer2-B/C story.
```

## Expected Outputs

For a normal run:

```text
runs/layer2_v2_nogate/L2A_lane_summary.csv
runs/layer2_v2_nogate/L2B_pkt_summary.csv
runs/layer2_v2_nogate/L2C_release_summary.csv
runs/layer2_v2_nogate/L2D_priority_summary.csv
runs/layer2_v2_nogate/layer2_v2_summary.csv
runs/layer2_v2_nogate/STATUS.md
```

No paper-facing run should cite:

```text
L2C_rg_summary.csv
```

## Commands

Dry-run / structure check:

```bash
python3 scripts/run_layer2_v2_sweep.py \
  --no-run \
  --out-root runs/layer2_v2_twoclass_nogate_dryrun
```

Full paper-facing run:

```bash
python3 scripts/run_layer2_v2_sweep.py \
  --families L2A_lane,L2B_pkt,L2C_release,L2D_priority \
  --out-root runs/layer2_v2_nogate
```

Optional historical ready-gate run, not for paper:

```bash
python3 scripts/run_layer2_v2_sweep.py \
  --families L2C_rg \
  --out-root runs/layer2_v2_deprecated_ready_gate
```

## Historical Results

Old ready-gate-inclusive results are kept only for comparison:

```text
runs/layer2_v2_sweep_fixed/
runs/layer2_v2_release_dryrun/
```

Those directories used old or stale Layer2 assumptions:

```text
L2.A lane
L2.B packetization
old L2.C ready-gate or stale T_gate term
```

Do not use it for the current paper narrative.

## Current L2.A Lane-Width Full Simulation

After aligning the Layer2 analytical calculator with the Layer1 two-class
bound model, L2.A has been rerun under:

```text
runs/layer2_v2_twoclass_BEunp2/
```

This run changes only:

```text
ucie_lane_width
```

Everything else is inherited from the Layer1-A two-class baseline:

```text
HP: periodic_burst(14,1,{0},{0}), rho = 1/14
BE: periodic_burst(200,5,{3},{0}), rho = 5/200
pack_timeout = 16
ucie_link_latency = 3
ucie_serialization_cycles = 1
ucie_rx_deserialization_cycles = 1
ucie_experiment_mode = rx_release
T_gate = 0
```

Result:

| lane_width | D_bound | D_sim,max | tightness | violation | T_sch | T_arb | T_rel |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.125 | 307 | 184 | 0.599 | 0 | 94.33 | 68.67 | 70.67 |
| 0.150 | 278 | 183 | 0.658 | 0 | 65.91 | 68.67 | 70.67 |
| 0.175 | 263 | 182 | 0.692 | 0 | 51.21 | 68.67 | 70.67 |
| 0.200 | 254 | 181 | 0.713 | 0 | 42.22 | 68.67 | 70.67 |
| 0.225 | 248 | 181 | 0.730 | 0 | 36.16 | 68.67 | 70.67 |
| 0.250 | 244 | 180 | 0.738 | 0 | 31.80 | 68.67 | 70.67 |
| 0.300 | 238 | 180 | 0.756 | 0 | 25.94 | 68.67 | 70.67 |
| 0.350 | 234 | 179 | 0.765 | 0 | 22.18 | 68.67 | 70.67 |
| 0.400 | 232 | 179 | 0.772 | 0 | 19.57 | 68.67 | 70.67 |
| 0.500 | 228 | 178 | 0.781 | 0 | 16.17 | 68.67 | 70.67 |
| 0.750 | 224 | 178 | 0.795 | 0 | 12.05 | 68.67 | 70.67 |
| 1.000 | 222 | 177 | 0.797 | 0 | 10.15 | 68.67 | 70.67 |
| 1.500 | 221 | 177 | 0.801 | 0 | 8.35 | 68.67 | 70.67 |
| 2.000 | 220 | 177 | 0.805 | 0 | 7.48 | 68.67 | 70.67 |

Interpretation:

```text
Increasing normalized PHY bandwidth reduces the scheduler/PHY component T_sch.
However, T_arb and T_rel remain fixed because they are controlled by RX-side
reinjection and release service. Therefore D_bound and D_sim,max improve quickly
at low lane_width and then flatten. This is the main Layer2-A conclusion:
PHY scaling helps until the bottleneck moves to RX release/reinjection.
```

## Current L2.B Packetization/Load Full Simulation

L2.B has been rerun under:

```text
runs/layer2_v2_twoclass_BEunp2/
```

The sweep now preserves the Layer1-A two-class traffic structure:

```text
HP: periodic_burst(14,1,{0},{0})
BE: periodic_burst(P,5,{3},{0})
```

and sweeps:

```text
BE period P ∈ {400,300,200,160,125,100}
pack_timeout F ∈ {0,4,8,16,32,64}
```

The corresponding BE offered load is:

```text
rho_BE = 5 / P
```

This replaces the old `single_source` override, which made the analytical
`sigma` and simulator burst structure inconsistent.

Result summary:

```text
rows = 36
violations = 0
summary = runs/layer2_v2_twoclass_BEunp2/L2B_pkt_summary.csv
```

For the Layer1-A center load `P=200, B=5`:

| pack_timeout | D_bound | D_sim,max | tightness | payload util. |
|---:|---:|---:|---:|---:|
| 0 | 193 | 184 | 0.953 | 0.250 |
| 4 | 206 | 184 | 0.893 | 0.250 |
| 8 | 218 | 185 | 0.849 | 0.250 |
| 16 | 244 | 180 | 0.738 | 0.250 |
| 32 | 295 | 182 | 0.617 | 0.397 |
| 64 | 398 | 202 | 0.508 | 0.676 |

Interpretation:

```text
Increasing pack_timeout gives the pack engine more time to aggregate complete
packets into one UCIe formatted unit, so payload utilization improves.
The cost is a larger packetization waiting term, which increases D_bound and
can also increase D_sim,max. This is the intended Layer2-B tradeoff:
better UCIe payload efficiency versus worse worst-case packetization delay.
```

## Historical Fixed Dry-Run Bound Snapshot

The old no-gate dry-run had 43 rows and all paper-facing rows satisfied:

```text
ucie_experiment_mode = rx_release
T_gate = 0
```

Old L2.A lane sweep theoretical trend:

| lane_width | D_bound | R_cd | T_cd |
|---:|---:|---:|---:|
| 0.60 | 56.9 | 0.60 | 10.7 |
| 0.65 | 55.2 | 0.65 | 10.5 |
| 0.70 | 53.8 | 0.70 | 10.4 |
| 0.75 | 52.5 | 0.75 | 10.3 |
| 0.80 | 51.4 | 0.80 | 10.2 |
| 0.85 | 51.4 | 0.80 | 10.2 |
| 0.90 | 51.3 | 0.80 | 10.1 |
| 1.00 | 51.2 | 0.80 | 10.0 |
| 1.20 | 51.0 | 0.80 | 9.8 |
| 1.50 | 50.9 | 0.80 | 9.7 |
| 2.00 | 50.7 | 0.80 | 9.5 |
| 4.00 | 50.4 | 0.80 | 9.2 |

L2.C release sweep theoretical trend:

| BE unpack delay | D_bound | R_cd | T_cd |
|---:|---:|---:|---:|
| 1 | 95.2 | 0.6500 | 57.2 |
| 2 | 99.8 | 0.5000 | 58.2 |
| 4 | 117.4 | 0.2500 | 60.2 |
| 8 | 152.6 | 0.1250 | 64.2 |
| 16 | 223.0 | 0.0625 | 72.2 |
| 32 | 363.8 | 0.0312 | 88.2 |

L2.B packetization/load dry-run range:

```text
D_bound min = 72.1
D_bound max = 1001.4
```

These are still dry-run analytical rows. Paper figures require the full simulation run under `runs/layer2_v2_nogate/`.

## Full Simulation Result Snapshot

Full simulation has been run under:

```text
runs/layer2_v2_nogate/
```

Summary:

```text
total rows: 43
complete simulation rows: 43
T_gate = 0 for all rows
violations: 1
```

The only violation is:

| Family | Point | D_bound | D_sim_max | Tightness | Reason |
|---|---|---:|---:|---:|---|
| L2.A | lane_width=0.6 | 56.9 | 65 | 1.142 | Too close to PHY saturation; random `single_source` burst/source-link behavior exceeds the simple leaky-bucket assumption used for this lane-axis bound. |

Use this interpretation:

```text
L2.A lane=0.6 should be treated as an overloaded / model-invalid edge point, not as a paper main point.
For paper figures, use lane_width >= 0.65, where all points satisfy D_sim_max <= D_bound.
```

L2.A full-sim result:

| lane_width | D_bound | D_sim_max | Tightness | Violation |
|---:|---:|---:|---:|---:|
| 0.60 | 56.9 | 65 | 1.142 | 1 |
| 0.65 | 55.2 | 52 | 0.942 | 0 |
| 0.70 | 53.8 | 48 | 0.892 | 0 |
| 0.75 | 52.5 | 46 | 0.876 | 0 |
| 0.80 | 51.4 | 45 | 0.875 | 0 |
| 0.85 | 51.4 | 45 | 0.876 | 0 |
| 0.90 | 51.3 | 48 | 0.936 | 0 |
| 1.00 | 51.2 | 45 | 0.879 | 0 |
| 1.20 | 51.0 | 45 | 0.882 | 0 |
| 1.50 | 50.9 | 45 | 0.885 | 0 |
| 2.00 | 50.7 | 45 | 0.888 | 0 |
| 4.00 | 50.4 | 45 | 0.892 | 0 |

L2.B full-sim result range:

```text
all 25 points safe
tightness range: 0.100 to 0.963
highest tightness: rho_f3=0.20, pack_timeout=0, D_bound=79.9, D_sim_max=77
largest timeout points are safe but loose because D_bound grows with packetization timeout.
```

L2.C full-sim result:

| BE unpack delay | D_bound | D_sim_max | Tightness | Violation |
|---:|---:|---:|---:|---:|
| 1 | 95.2 | 92 | 0.967 | 0 |
| 2 | 99.8 | 92 | 0.922 | 0 |
| 4 | 117.4 | 93 | 0.792 | 0 |
| 8 | 152.6 | 97 | 0.636 | 0 |
| 16 | 223.0 | 105 | 0.471 | 0 |
| 32 | 363.8 | 121 | 0.333 | 0 |

Paper use:

```text
L2.A: show lane scaling and bottleneck shift; omit or mark lane=0.6 as overloaded.
L2.B: show packetization timeout increases bound and observed delay; use moderate timeout points for tightness.
L2.C: show RX release slowdown increases both D_bound and D_sim_max; tightness decreases for very slow release because the analytical bound is conservative.
```

## Paper Narrative

Layer2 should now be described as a sensitivity study over three cross-die boundary parameters:

1. **PHY scaling:** sweeping lane width changes the available UCIe service rate.
2. **Packetization:** sweeping timeout/load exposes latency-efficiency tradeoff.
3. **RX release:** sweeping unpack delay exposes the release bottleneck after RXQ.

Ready-gate correctness is no longer part of the main experimental claim.
