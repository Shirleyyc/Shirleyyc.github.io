#!/usr/bin/env python3
"""Compute Layer-1 three-flow analytical bounds.

This script is intentionally small and explicit. It encodes the paper's
Layer-1 case definition:

  f1: class 0, highest priority HP burst
  f2: class 1, middle priority HP burst
  f3: class 2, lowest priority BE probe

It writes two bound tables:

  1. single-boundary C0 -> C1:
       D = T_src + D_boundary + T_dest

  2. two-boundary C0 -> C3:
       D = T_src + D_boundary_1 + T_transit + D_boundary_2 + T_dest

The generated CSVs are the authoritative analytical inputs consumed by
scripts/run_l1_boundary_cases.py.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path


def noc_zero_load_latency(hops: int, per_hop: int = 5, fixed: int = 7) -> int:
    """Deterministic on-chip zero-load latency for BookSim iq_router.

    iq_router pipeline per hop = RC + VA + SA + ST + LT = 5 stages (with
    routing_delay=1, link_latency=1). Fixed overhead = injection + ejection
    pipeline staging = 7 cycles. Both empirically verified against
    tagged_flow_trace.csv minimum source_noc_delay across 0/1/2 hop flows.

    Hops = number of router hops traversed within a single chiplet. For a
    source-side path this is from the injecting router to the chiplet
    boundary router; for the destination side it is boundary to ejecting
    router; for a transit chiplet it is between the two boundary routers.
    """
    return fixed + per_hop * hops


@dataclass(frozen=True)
class Flow:
    name: str
    cl: int
    sigma: float
    rho: float
    unpack_delay: float
    src_single: int
    dest_single: int
    src_two: int
    dest_two: int
    hops_src_single: int
    hops_dest_single: int
    hops_src_two: int
    hops_transit_two: int
    hops_dest_two: int


# Hop counts derived from the 4-chiplet 2x2 topology
# (testchiplet/configs/chiplet_links_4chiplet_2x2.txt). Each chiplet is a 2x2
# XY-routed mesh with a single boundary router per inter-chiplet edge:
#   C0 boundary (X+ to C1 and Y+ to C2)  : node (1,1) = id 3
#   C1 boundary (X- to C0 and Y+ to C3)  : node (0,1) = id 2
#   C3 boundary (X- to C2 and Y- to C1)  : node (0,0) = id 0
# Single-boundary path is C0 -> C1 (one UCIe hop). Two-boundary path is
# C0 -> C1 -> C3 (DOR X-first at the chiplet level).
# sigma values match the cfg injection_process: each periodic_burst exposes a
# token-bucket envelope alpha(t) = burst_length + (burst_length/period)*t, so
# sigma_inj is exactly burst_length. f3 stays Bernoulli at peak 1 flit/cycle,
# bounded by sigma=1.
FLOWS = (
    Flow("f1", 0, sigma=4.0, rho=0.20, unpack_delay=1.0,
         src_single=0, dest_single=7, src_two=0, dest_two=15,
         hops_src_single=2, hops_dest_single=1,
         hops_src_two=2, hops_transit_two=0, hops_dest_two=2),
    Flow("f2", 1, sigma=3.0, rho=0.15, unpack_delay=2.0,
         src_single=2, dest_single=5, src_two=2, dest_two=13,
         hops_src_single=1, hops_dest_single=2,
         hops_src_two=1, hops_transit_two=0, hops_dest_two=1),
    Flow("f3", 2, sigma=1.0, rho=0.05, unpack_delay=4.0,
         src_single=3, dest_single=4, src_two=3, dest_two=12,
         hops_src_single=0, hops_dest_single=1,
         hops_src_two=0, hops_transit_two=0, hops_dest_two=0),
)


def round_bound(x: float) -> int:
    """Paper-table friendly integer-cycle bound."""
    return int(round(x))


def scheduler_delay(flow: Flow, flows: tuple[Flow, ...], *,
                    r_phy: float, t_phy: float, b_np: float,
                    theta_pkt: float, t_src_of) -> tuple[float, float, float, float]:
    """Residual PHY service for `flow` after strict-priority preemption.

    Per paper §III.B.2.a + 2.c, with eta_eff = 1 and B_fmt = 0:
        sigma_hat_p = sigma_p + rho_p * (T_src_p + Theta_pkt)
        sigma_hat_>c = sum over higher-priority p of sigma_hat_p
        T_sch_c = (R_phy*T_phy + sigma_hat_>c + B_np) / (R_phy - rho_hat_>c)

    The Theta_pkt term is the packetization burst inflation; T_src_p is the
    per-flow source-NoC latency that converts inj-burst to inh-burst.
    """
    hp = [f for f in flows if f.cl < flow.cl]
    sigma_hat_sum = sum(f.sigma + f.rho * (t_src_of(f) + theta_pkt) for f in hp)
    rho_hat_sum = sum(f.rho for f in hp)
    r_sch = r_phy - rho_hat_sum
    if r_sch <= 0:
        return sigma_hat_sum, rho_hat_sum, r_sch, float("inf")
    t_sch = (r_phy * t_phy + sigma_hat_sum + b_np) / r_sch
    return sigma_hat_sum, rho_hat_sum, r_sch, t_sch


def release_terms(flow: Flow, *, r_reinj: float, t_reinj: float) -> tuple[float, float, float]:
    r_unp = 1.0 / flow.unpack_delay
    r_rel = min(r_unp, r_reinj)
    t_rel = flow.unpack_delay + t_reinj
    return r_unp, r_rel, t_rel


def boundary_terms(flow: Flow, flows: tuple[Flow, ...], args: argparse.Namespace, *,
                   t_src_for_burst: float, t_src_of) -> dict[str, float]:
    theta_pkt = args.f_c + args.t_fmt
    _, _, r_sch, t_sch = scheduler_delay(flow, flows, r_phy=args.r_phy,
                                         t_phy=args.t_phy, b_np=args.b_np,
                                         theta_pkt=theta_pkt, t_src_of=t_src_of)
    _, r_rel, t_rel = release_terms(flow, r_reinj=args.r_reinj,
                                    t_reinj=args.t_reinj)
    t_pkt = theta_pkt
    r_open = r_sch
    delta_ov = r_open * (args.t_fb + args.t_pipe) + args.g_np
    if flow.cl == 0 and args.hp_gate_as_feedback_only:
        t_gate = args.t_fb
    else:
        t_gate = (args.h_watermark + delta_ov - args.l_watermark) / r_rel + args.t_fb
    # Paper §III.B.2.a: tagged-flow formatted-domain burst (eta_eff=1, B_fmt=0):
    #   sigma_hat_f = sigma_f + rho_f * (T_src_f + Theta_pkt)
    sigma_hat_f = flow.sigma + flow.rho * (t_src_for_burst + theta_pkt)
    r_cd = min(r_open, r_rel)
    burst_term = sigma_hat_f / r_cd
    t_boundary_det = t_pkt + t_sch + args.t_rxfe + t_rel + t_gate
    d_boundary = t_boundary_det + burst_term
    return {
        "T_pkt": t_pkt,
        "T_sch": t_sch,
        "T_rxfe": args.t_rxfe,
        "T_rel": t_rel,
        "T_gate": t_gate,
        "burst_term": burst_term,
        "T_boundary_det": t_boundary_det,
        "D_boundary": d_boundary,
        "R_sch": r_sch,
        "R_rel": r_rel,
        "R_cd": r_cd,
        "delta_ov": delta_ov,
    }


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def fmt(x: float) -> float:
    return round(x, 4)


def compute(args: argparse.Namespace) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    def t_of(hops: int) -> float:
        return float(noc_zero_load_latency(hops, args.per_hop_cycles,
                                           args.fixed_noc_overhead))

    rho_overrides = {"f1": args.rho_f1, "f2": args.rho_f2, "f3": args.rho_f3}
    sigma_overrides = {"f1": args.sigma_f1, "f2": args.sigma_f2, "f3": args.sigma_f3}
    unpack_overrides = {"f1": args.unpack_f1, "f2": args.unpack_f2, "f3": args.unpack_f3}
    hops_src_overrides = {"f1": args.hops_src_f1, "f2": args.hops_src_f2, "f3": args.hops_src_f3}
    hops_dest_overrides = {"f1": args.hops_dest_f1, "f2": args.hops_dest_f2, "f3": args.hops_dest_f3}
    src_overrides = {"f1": args.src_f1, "f2": args.src_f2, "f3": args.src_f3}
    dest_overrides = {"f1": args.dest_f1, "f2": args.dest_f2, "f3": args.dest_f3}

    def with_overrides(f: Flow) -> Flow:
        rho = rho_overrides[f.name]
        sigma = sigma_overrides[f.name]
        unpack = unpack_overrides[f.name]
        hsrc = hops_src_overrides[f.name]
        hdest = hops_dest_overrides[f.name]
        src = src_overrides[f.name]
        dest = dest_overrides[f.name]
        if all(v is None for v in (rho, sigma, unpack, hsrc, hdest, src, dest)):
            return f
        # Flow is frozen; rebuild with overrides applied.
        return Flow(
            f.name, f.cl,
            f.sigma if sigma is None else float(sigma),
            f.rho if rho is None else float(rho),
            f.unpack_delay if unpack is None else float(unpack),
            f.src_single if src is None else int(src),
            f.dest_single if dest is None else int(dest),
            f.src_two, f.dest_two,
            f.hops_src_single if hsrc is None else int(hsrc),
            f.hops_dest_single if hdest is None else int(hdest),
            f.hops_src_two, f.hops_transit_two, f.hops_dest_two,
        )

    flows = tuple(with_overrides(f) for f in FLOWS)

    def t_src_single_of(f: Flow) -> float:
        return t_of(f.hops_src_single)

    def t_src_two_of(f: Flow) -> float:
        return t_of(f.hops_src_two)

    dest_extra = {"f1": args.t_dest_extra_f1, "f2": args.t_dest_extra_f2, "f3": args.t_dest_extra_f3}

    single_rows: list[dict[str, object]] = []
    two_rows: list[dict[str, object]] = []
    for flow in flows:
        # ---- single-boundary path: src-chiplet NoC -> 1 UCIe boundary -> dest-chiplet NoC ----
        t_src_s  = t_of(flow.hops_src_single)
        # T_dest covers (a) zero-load on-chip dest traversal and (b) per-class
        # reinject/dest-boundary contention not captured by the constant R_reinj
        # in beta_rel. Setting --t-dest-extra-fX from a calibration sim run
        # restores the bound's safety envelope under shared dest-NoC.
        t_dest_s = t_of(flow.hops_dest_single) + dest_extra[flow.name]
        b_single = boundary_terms(flow, flows, args,
                                  t_src_for_burst=t_src_s,
                                  t_src_of=t_src_single_of)
        d_single = t_src_s + b_single["D_boundary"] + t_dest_s
        single_rows.append({
            "flow": flow.name,
            "class": flow.cl,
            "src": flow.src_single,
            "dest": flow.dest_single,
            "T_src": fmt(t_src_s),
            "T_pkt": fmt(b_single["T_pkt"]),
            "T_sch": fmt(b_single["T_sch"]),
            "T_rxfe": fmt(b_single["T_rxfe"]),
            "T_rel": fmt(b_single["T_rel"]),
            "T_gate": fmt(b_single["T_gate"]),
            "burst_term": fmt(b_single["burst_term"]),
            "T_dest": fmt(t_dest_s),
            "D_bound": round_bound(d_single),
        })

        # ---- two-boundary path: NoC -> bdry -> transit-chiplet NoC -> bdry -> NoC ----
        # NC concatenation: beta_1 (X) beta_2 = min(R_1, R_2) (X) (T_1 + T_2).
        # Both boundaries here are identical, so R_cd_1 = R_cd_2 = R_cd; the
        # burst term sigma_inh / R_cd appears ONCE in the composed bound.
        t_src_t    = t_of(flow.hops_src_two)
        t_dest_t   = t_of(flow.hops_dest_two)
        t_transit  = t_of(flow.hops_transit_two)
        b_two = boundary_terms(flow, flows, args,
                               t_src_for_burst=t_src_t,
                               t_src_of=t_src_two_of)
        d_two = (t_src_t
                 + 2.0 * b_two["T_boundary_det"]
                 + t_transit
                 + b_two["burst_term"]
                 + t_dest_t)
        two_rows.append({
            "flow": flow.name,
            "class": flow.cl,
            "src": flow.src_two,
            "dest": flow.dest_two,
            "T_src": fmt(t_src_t),
            "T_boundary_det_1": fmt(b_two["T_boundary_det"]),
            "T_transit": fmt(t_transit),
            "T_boundary_det_2": fmt(b_two["T_boundary_det"]),
            "burst_term": fmt(b_two["burst_term"]),
            "T_dest": fmt(t_dest_t),
            "D_bound": round_bound(d_two),
        })
    return single_rows, two_rows


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--single-out", default="testchiplet/bounds/l1_threeflow_single_boundary_bounds.csv")
    p.add_argument("--two-out", default="testchiplet/bounds/l1_threeflow_two_boundary_bounds.csv")
    p.add_argument("--r-phy", type=float, default=1.0)
    p.add_argument("--t-phy", type=float, default=5.0)
    p.add_argument("--b-np", type=float, default=1.0)
    p.add_argument("--f-c", type=float, default=4.0)
    p.add_argument("--t-fmt", type=float, default=1.0)
    p.add_argument("--t-rxfe", type=float, default=1.0)
    p.add_argument("--r-reinj", type=float, default=0.8)
    p.add_argument("--t-reinj", type=float, default=1.0)
    p.add_argument("--h-watermark", type=float, default=12.0)
    p.add_argument("--l-watermark", type=float, default=4.0)
    p.add_argument("--t-fb", type=float, default=8.0)
    p.add_argument("--t-pipe", type=float, default=8.0)
    p.add_argument("--g-np", type=float, default=1.0)
    p.add_argument("--rho-f1", type=float, default=None,
                   help="Override f1 rate (defaults to FLOWS table value).")
    p.add_argument("--rho-f2", type=float, default=None,
                   help="Override f2 rate.")
    p.add_argument("--rho-f3", type=float, default=None,
                   help="Override f3 rate.")
    p.add_argument("--sigma-f1", type=float, default=None,
                   help="Override f1 burst (cfg must match: periodic_burst burst_length).")
    p.add_argument("--sigma-f2", type=float, default=None,
                   help="Override f2 burst.")
    p.add_argument("--sigma-f3", type=float, default=None,
                   help="Override f3 burst.")
    p.add_argument("--unpack-f1", type=float, default=None,
                   help="Override f1 unpack_delay (must match cfg ucie_unpack_delay_by_class[0]).")
    p.add_argument("--unpack-f2", type=float, default=None,
                   help="Override f2 unpack_delay (must match cfg ucie_unpack_delay_by_class[1]).")
    p.add_argument("--unpack-f3", type=float, default=None,
                   help="Override f3 unpack_delay (must match cfg ucie_unpack_delay_by_class[2]).")
    p.add_argument("--hops-src-f1", type=int, default=None, help="Override f1 single-boundary hops_src.")
    p.add_argument("--hops-src-f2", type=int, default=None, help="Override f2 single-boundary hops_src.")
    p.add_argument("--hops-src-f3", type=int, default=None, help="Override f3 single-boundary hops_src.")
    p.add_argument("--hops-dest-f1", type=int, default=None, help="Override f1 single-boundary hops_dest.")
    p.add_argument("--hops-dest-f2", type=int, default=None, help="Override f2 single-boundary hops_dest.")
    p.add_argument("--hops-dest-f3", type=int, default=None, help="Override f3 single-boundary hops_dest.")
    p.add_argument("--src-f1", type=int, default=None, help="Override f1 single-boundary src node (must match cfg).")
    p.add_argument("--src-f2", type=int, default=None, help="Override f2 single-boundary src node.")
    p.add_argument("--src-f3", type=int, default=None, help="Override f3 single-boundary src node.")
    p.add_argument("--dest-f1", type=int, default=None, help="Override f1 single-boundary dest node.")
    p.add_argument("--dest-f2", type=int, default=None, help="Override f2 single-boundary dest node.")
    p.add_argument("--dest-f3", type=int, default=None, help="Override f3 single-boundary dest node.")
    p.add_argument("--t-dest-extra-f1", type=float, default=0.0,
                   help="Extra dest-NoC overhead for f1 (covers reinject arbitration / boundary-node contention not in zero-load).")
    p.add_argument("--t-dest-extra-f2", type=float, default=0.0, help="Same as above, for f2.")
    p.add_argument("--t-dest-extra-f3", type=float, default=0.0, help="Same as above, for f3.")
    p.add_argument("--per-hop-cycles", type=int, default=5,
                   help="Empirical per-hop latency (iq_router: RC+VA+SA+ST+LT).")
    p.add_argument("--fixed-noc-overhead", type=int, default=7,
                   help="Empirical injection+ejection pipeline overhead.")
    p.add_argument("--hp-gate-as-feedback-only", action="store_true", default=True,
                   help="Use T_gate=T_fb for highest-priority flow, matching the paper table.")
    args = p.parse_args()

    single_rows, two_rows = compute(args)
    write_csv(Path(args.single_out), single_rows)
    write_csv(Path(args.two_out), two_rows)

    print("Single-boundary bounds:")
    for row in single_rows:
        print(f"  {row['flow']}: {row['src']}->{row['dest']} D_bound={row['D_bound']}")
    print("Two-boundary bounds:")
    for row in two_rows:
        print(f"  {row['flow']}: {row['src']}->{row['dest']} D_bound={row['D_bound']}")
    print(f"Wrote {args.single_out}")
    print(f"Wrote {args.two_out}")


if __name__ == "__main__":
    main()
