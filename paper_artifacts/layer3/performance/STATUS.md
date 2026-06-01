# Layer3 Global Bitcomp Performance Status

Layer3 is an architecture-level performance study, not a bound-tightness experiment.
It compares monolithic 4x4 mesh and 4-chiplet 2x2x2x2 under the same global_bitcomp traffic and XY/DOR routing.

- rates: 0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.032, 0.034
- sample_period: 5000
- max_samples: 3
- rows: 48
- saturated/invalid rows: 2

## Outputs

- layer3_bitcomp_summary.csv
- fig_layer3_latency_vs_load.svg
- fig_layer3_throughput_vs_load.svg

## First Saturation Point

- monolithic_4x4: none in this sweep
- chiplet_4x2x2: rate=0.034 (throughput_knee)
