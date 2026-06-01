---
name: layer1-twoclass-config
description: "Layer 1 two-class paper case. Current mainline: sync pt=16, BE unpack delay = 2, ready-gating disabled."
metadata:
  node_type: memory
  type: project
  originSessionId: 0474a651-b484-4929-afb6-4ef08bc72f07
---

# Layer1 Two-Class Paper Case

Layer1 is now a two-class HP+BE case. It is the paper’s clean end-to-end bound validation case:

```text
class 0 = HP
class 1 = BE
priority: HP > BE
ready-gating: disabled in paper-facing rerun
```

The goal is not to describe every simulator knob. The goal is to show:

```text
D_sim_max <= D_bound for both HP and BE,
and both flows have reasonably high tightness.
```

## Current Main Result

Use this as the Layer1-A paper result:

```text
case: 0005_sync_pt16_hpP14B1_beP200B5ph0
result dir: runs/layer1_twoclass_BEunp2/
bound CSV:  testchiplet/bounds/l1_twoclass_0005_sync_pt16_hpP14B1_beP200B5ph0_bounds.csv
summary:    runs/layer1_twoclass_BEunp2/l1_twoclass_summary.csv
cfg:        testchiplet/configs/ucie_l1_twoclass_0005_sync_pt16_hpP14B1_beP200B5ph0_rxrelease.cfg
```

This result was rerun with `ucie_experiment_mode = rx_release`, which disables ready-gated scheduler masking while retaining packetization, strict-priority scheduling, and RX release/reinjection. The current paper-facing rerun uses the decomposed PHY latency model `serialization=1`, `link=3`, `deserialization=1`, and a modest BE unpack delay of 2 cycles.

## Traffic

The case uses two cross-die flows over the same C0 -> C1 UCIe boundary:

```text
HP: class 0, src 0 -> dest 7, periodic_burst(14,1,{0},{0})
BE: class 1, src 3 -> dest 4, periodic_burst(200,5,{3},{0})
```

Important injection-rate semantics:

```text
injection_rate = {1.0,1.0}
```

does not mean each source injects a random packet every cycle. For `periodic_burst`, the code intentionally ignores the inherited `_rate`; the deterministic load is controlled entirely by:

```text
period
burst_length
phase
active source set
```

So the Layer1 offered load used in the paper comes from `burst_length / period`, not from the scalar `injection_rate`.

Interpretation:

```text
HP is the high-priority interferer.
BE is the lower-priority tagged flow.
The BE burst is aligned with the HP stream so that the BE delay record is much tighter than the old sparse BE case.
```

## Boundary Setting

Paper-facing Layer1-A uses:

```text
pack_timeout = 16
RXQ capacity C = 64
high watermark H = 56
low watermark L = 16
T_gate = 0
ucie_experiment_mode = rx_release
```

Why:

```text
Large RXQ slack prevents ready-off from becoming the main story.
The paper-facing Layer1-A validates packetization, strict-priority shared PHY service, RX release/reinjection, inherited burst, and source/destination NoC latency.
Ready-gated feedback is not part of the current paper mainline.
```

## Result Table

| Flow | D_bound | D_sim_max | D_sim_avg | D_sim_p99 | Tightness | Violations | Tagged packets |
|---|---:|---:|---:|---:|---:|---:|---:|
| HP | 86 | 70 | 65.26 | 69 | 0.814 | 0 | 1143 |
| BE | 244 | 180 | 131.19 | 180 | 0.738 | 0 | 401 |

This is the current best Layer1-A result because both flows are tight and both have zero violations.

## Bound Decomposition

| Flow | T_src | T_pkt | T_sch | T_rxfe | T_arb | T_rel | T_gate | burst | T_dest | D_bound |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| HP | 17 | 17 | 9.0 | 1 | 2.0 | 3.0 | 0 | 27.43 | 12 | 86 |
| BE | 7 | 17 | 31.8 | 1 | 68.67 | 70.67 | 0 | 104.53 | 12 | 244 |

Paper wording:

```text
For both HP and BE, the maximum observed delay is below the analytical bound. The BE flow has a larger bound because it receives residual shared-PHY service after HP traffic and is also constrained by the reinjection/release stage. The tightness ratios, 0.814 for HP and 0.738 for BE, show that the analytical model is safe and reasonably tight in this controlled case.
```

## Figures to Use

Use:

```text
runs/layer1_twoclass_BEunp2/fig_l1_twoclass_delay_record.svg
runs/layer1_twoclass_BEunp2/fig_l1_twoclass_decomposition.svg
```

Figure interpretation:

```text
Delay record: each point is one tagged packet delay; the horizontal line is D_bound.
Decomposition: explains why BE has a larger bound: scheduler residual service + release/reinjection dominate.
```

## Current Paper Narrative

Use this structure in the paper:

```text
1. Define a controlled two-class single-boundary case.
2. Compute D_bound for HP and BE using the proposed service decomposition.
3. Run BookSim2 and record tagged-flow maximum delay.
4. Show D_sim_max <= D_bound for both flows.
5. Use the decomposition to explain why BE is slower and why the bound remains safe.
```

Do not foreground ready-gate behavior in Layer1-A. If ready-gate is discussed later, keep it as a separate optional/debug experiment, not as part of the main Layer1 validation.

## Historical / Supporting Results

Older no-gate packetization sweep:

```text
result dir: runs/layer1_twoclass_layerB_nogate/
summary:    runs/layer1_twoclass_layerB_nogate/tune_summary.csv
```

| pack_timeout | HP D_bound | HP λ | BE D_bound | BE λ | Violations |
|---:|---:|---:|---:|---:|---:|
| 8 | 72 | 0.764 | 130 | 0.523 | 0 |
| 12 | 78 | 0.795 | 141 | 0.496 | 0 |
| 16 | 84 | 0.774 | 151 | 0.490 | 0 |
| 24 | 96 | 0.760 | 173 | 0.520 | 0 |
| 32 | 108 | 0.750 | 194 | 0.505 | 0 |

This sweep is useful for explaining packetization trends, but the main paper-facing Layer1-A result is the sync case above.

Deprecated ready-gate probe:

```text
runs/layer1_twoclass_layerC/
```

Keep only as historical/debug evidence.

## Reproduction Notes

Check the current result:

```bash
cd /home/shirley/workspace/simulator/booksim2
cat runs/layer1_twoclass_BEunp2/STATUS.md
cat runs/layer1_twoclass_BEunp2/l1_twoclass_summary.csv
cat testchiplet/bounds/l1_twoclass_0005_sync_pt16_hpP14B1_beP200B5ph0_bounds.csv
```

The edited scripts that support this no-gate recomputation flow are:

```text
scripts/compute_l1_twoclass_bounds.py
scripts/tune_l1_twoclass.py
scripts/run_l1_twoclass_validation.py
```

## Related

- Old 3-class baseline: `tmpdoc/layer1_worstcase_config.md`
- Overall progress: `tmpdoc/experiment_progress_summary.md`
- Layer2 sweeps: `tmpdoc/layer2_sweep_progress.md`
