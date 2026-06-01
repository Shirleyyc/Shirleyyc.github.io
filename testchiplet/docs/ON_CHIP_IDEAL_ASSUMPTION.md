# On-Chip Ideal Assumption (paper-wide)

## 1. Statement

All experiments and analytical bounds in the paper are built on the
following **on-chip ideal** assumption:

> The source-die NoC and destination-die NoC each behave as a *zero-load*
> deterministic latency stage. On-chip credit / VC buffers never become a
> bottleneck for any tagged or interfering flow.

Concretely this means, for every router on the source/destination dies and
for every flow used in the experiments:

- VC buffers are sized so that backpressure from credit return cannot
  occur within the simulated time window.
- The source-side service curve degenerates to a constant latency:

  ```text
  beta_src(t) = R_src * (t - T_src)+,    R_src large enough.
  T_src is the deterministic zero-load latency for the on-chip path.
  ```

  The zero-load latency depends on the chosen router model:
  - `router = iq` (default BookSim input-queued, used in all paper
    experiments): per-hop pipeline = RC + VA + SA + ST + LT = 5 cycles
    (with `routing_delay = 1`, `link_latency = 1`), plus a 7-cycle
    injection/ejection overhead, giving `T = 7 + 5*hops`.
  - `router = simple`: `T = hops * (routing_delay + link_delay) + credit_delay`.

  Both forms can be derived empirically from `tagged_flow_trace.csv`'s
  minimum `source_noc_delay` column at zero load.
- The same holds for `beta_dest(t)`.
- The inherited arrival therefore reduces to `sigma_inh = sigma_inj +
  rho_inj * T_src`, and any burst inflation observed at the boundary is
  attributable to the UCIe stage, not to upstream NoC contention.
- `R_phy` everywhere in the model is expressed in **NoC-flit per cycle**,
  i.e. the PHY UcieFlit-per-cycle rate multiplied by the effective packed
  flits per UcieFlit (`F_c` if packs always fill). This keeps the units
  consistent with `sigma`, `rho`, and the upstream NoC service curves.

## 2. Why this assumption

The paper's contribution is the analytical model of the **UCIe boundary**.
Letting on-chip credit also become a bottleneck would (a) couple the
boundary service to NoC-internal effects already covered by prior work
[5]-[8] and (b) mask the boundary-specific delay components we want to
isolate (packetization, scheduler residual service, RXQ release, ready
gate). Holding the on-chip path ideal scopes the contribution exactly to
where the modeling novelty lives.

## 3. How it is enforced

| layer        | enforcement |
| ---          | --- |
| **Configs**  | All paper-experiment configs in `testchiplet/configs/ucie_*.cfg` set `vc_buf_size >= 32` (64 in the Layer-1 three-flow case to leave extra headroom under bursty injection). Internal-chiplet configs stay at the default since each chiplet has only 4 nodes and the bound flows hit each VC at most once. |
| **Bound calculator** | `compute_e2e_bound.py` and `compute_l1_threeflow_bounds.py` expose `noc_zero_load_latency(hops, per_hop, fixed)` for the iq-router pipeline (defaults `per_hop=5`, `fixed=7`). Use this for `T_src` / `T_dest`; do not feed in measured loaded latencies. |
| **Verification** | `scripts/verify_oncchip_ideal.py` runs the chiplet baseline at minimal load and asserts that the observed source-side and destination-side latencies match `noc_zero_load_latency` within a configurable tolerance. CI-style guard. |

## 4. When the assumption may break

The assumption stops holding if any of the following are violated:

- `vc_buf_size` is reduced below the bandwidth-delay product of the
  injection rate and the round-trip credit delay.
- A flow re-enters the same router multiple times (not currently used in
  any of the paper experiments).
- A new traffic pattern is introduced that pushes a non-tagged flow's
  load above the per-VC ceiling.

If any of these change, re-run `verify_oncchip_ideal.py` before trusting
the analytical bounds.

## 5. Where it is referenced in the paper

Section III.B.1 cites this assumption explicitly when reducing
`alpha_inh = alpha_inj (X) beta_src` to its closed-form leaky-bucket
expression. Section IV-A's tightness experiments and Section IV-B's
design-space sweeps both rely on it so that any tightness gap and any
design-space trend can be attributed to UCIe-side effects rather than to
on-chip contention.
