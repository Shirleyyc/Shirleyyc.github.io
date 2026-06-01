#!/usr/bin/env python3
"""Compute Layer-1 two-class (HP + BE) analytical bounds.

Simplified from `compute_l1_threeflow_bounds.py` to the K=1 case
{HP, BE}. HP is the only higher-priority interferer; BE is the tagged
flow. Both bounds are computed and emitted (HP and BE rows) so the
paper table can show both flows.

Paper §III.B (eta_eff=1, B_fmt=0):
    sigma_hat_p = sigma_inj_p + rho_p * (T_src_p + Theta_pkt)        # per-flow formatted-domain burst
    sigma_hat_>c = sum over higher-priority p of sigma_hat_p
    R_sch_c = R_phy - rho_hat_>c
    T_sch_c = (R_phy*T_phy + sigma_hat_>c + B_np) / R_sch_c
    Delta_ov_c = R_open_c * (T_fb + T_pipe) + G
    T_gate_c = (H + Delta_ov_c - L) / R_rel_c + T_fb         (BE only)
    T_gate_HP = T_fb                                          (HP special case)
    R_cd_c  = min(R_open_c, R_rel_c)
    T_cd_c  = Theta_pkt + T_sch_c + T_rxfe + T_rel_c + T_gate_c
    D_f = T_src_f + T_cd_c + sigma_hat_f / R_cd_c + T_dest_f
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path


def noc_zero_load_latency(hops: int, per_hop: int = 5, fixed: int = 7) -> int:
    """iq_router zero-load latency: T = fixed + per_hop * hops."""
    return fixed + per_hop * hops


@dataclass(frozen=True)
class Flow:
    name: str
    cl: int
    sigma: float
    rho: float
    unpack_delay: float
    src: int
    dest: int
    hops_src: int
    hops_dest: int


def round_bound(x: float) -> object:
    """Return int(round(x)) when finite; -1 sentinel for inf (saturated reinject)."""
    import math
    if not math.isfinite(x):
        return -1
    return int(round(x))


def fmt(x: float) -> float:
    return round(x, 4)


def scheduler_residual(flow: Flow, flows: tuple[Flow, ...], *,
                       r_phy: float, t_phy: float, b_np: float,
                       theta_pkt: float, t_src_of) -> tuple[float, float, float, float]:
    """Strict-priority residual: subtract higher-priority sigma_hat / rho."""
    hp = [f for f in flows if f.cl < flow.cl]
    sigma_hat_sum = sum(f.sigma + f.rho * (t_src_of(f) + theta_pkt) for f in hp)
    rho_hat_sum = sum(f.rho for f in hp)
    r_sch = r_phy - rho_hat_sum
    if r_sch <= 0:
        return sigma_hat_sum, rho_hat_sum, r_sch, float("inf")
    t_sch = (r_phy * t_phy + sigma_hat_sum + b_np) / r_sch
    return sigma_hat_sum, rho_hat_sum, r_sch, t_sch


def release_terms(flow: Flow, flows: tuple[Flow, ...], *,
                  r_inj_flit: float, t_inj_flit: float, b_inj_flit: float,
                  payload_flits_per_unit: float,
                  theta_pkt: float, t_src_of) -> tuple[float, float, float, float, float, float]:
    """β^rel_c = β^unp_c ⊗ β^reinj_c (paper §III.B.3.b–d).

    Key fix vs the previous version: the reinjection arbiter operates in the
    NoC-flit domain (R_inj measured in NoC flits/cycle), while the unpack
    engine produces UCIe-unit consumption (R_unp = 1/T_unp in UCIe-unit/cy).
    To compose β^unp and β^reinj correctly, we either bring both to the
    NoC-flit domain or both to the UCIe-unit domain. Here we keep all
    "rate" quantities in UCIe-unit/cy by dividing the NoC-domain quantities
    by P = payload_flits_per_unit. Time quantities (T_*) are domain-free.

    Per paper §III.B.3.c with leaky-bucket higher-priority arrivals:
        σ̂^unp_>c^flit = (Σ_{p∈H(c)} σ̂_p^unit) · P
        ρ̂^unp_>c^flit = (Σ_{p∈H(c)} ρ_p^unit)  · P
        R^arb_c^flit  = R_inj^flit − ρ̂^unp_>c^flit
        T^arb_c       = (R_inj^flit · T_inj + σ̂^unp_>c^flit + B_inj) / R^arb_c^flit
        R^arb_c^unit  = R^arb_c^flit / P                       ← unit conversion
        R^rel_c       = min(R_unp_c^unit, R^arb_c^unit)        ← composition
        T^rel_c       = T_unp_c + T^arb_c                      (T_inj baked into T_arb)
    """
    hp = [f for f in flows if f.cl < flow.cl]
    # σ̂_p^unit per paper §III.B.2.a (NoC-flit unit because input rates are in
    # UCIe-unit/cy; multiply by P to bring back to NoC-flit domain).
    sigma_hat_unit_sum = sum(f.sigma + f.rho * (t_src_of(f) + theta_pkt) for f in hp)
    rho_unit_sum = sum(f.rho for f in hp)
    sigma_hat_flit_sum = sigma_hat_unit_sum * payload_flits_per_unit
    rho_flit_sum       = rho_unit_sum * payload_flits_per_unit

    r_arb_flit = r_inj_flit - rho_flit_sum
    if r_arb_flit <= 0:
        # Reinjection priority residual is non-positive — BE starves at reinject.
        r_arb_unit = 0.0
        t_arb = float("inf")
    else:
        t_arb = (r_inj_flit * t_inj_flit + sigma_hat_flit_sum + b_inj_flit) / r_arb_flit
        r_arb_unit = r_arb_flit / payload_flits_per_unit

    r_unp_unit = 1.0 / max(flow.unpack_delay, 1e-9)
    r_rel = min(r_unp_unit, r_arb_unit)
    t_rel = flow.unpack_delay + t_arb
    return r_unp_unit, r_arb_unit, r_rel, t_arb, t_rel, r_arb_flit


def boundary_terms(flow: Flow, flows: tuple[Flow, ...], args: argparse.Namespace, *,
                   t_src_for_burst: float, t_src_of) -> dict[str, float]:
    theta_pkt = args.f_c + args.t_fmt
    _, _, r_sch, t_sch = scheduler_residual(
        flow, flows,
        r_phy=args.r_phy, t_phy=args.t_phy, b_np=args.b_np,
        theta_pkt=theta_pkt, t_src_of=t_src_of)
    r_unp, r_arb, r_rel, t_arb, t_rel, r_arb_flit = release_terms(
        flow, flows,
        r_inj_flit=args.r_inj_flit,
        t_inj_flit=args.t_inj_flit,
        b_inj_flit=args.b_inj_flit,
        payload_flits_per_unit=args.payload_flits_per_unit,
        theta_pkt=theta_pkt, t_src_of=t_src_of)
    r_open = r_sch
    delta_ov = r_open * (args.t_fb + args.t_pipe) + args.g_np
    # Layer1-A can explicitly exclude ready-gate effects by using large RXQ
    # provisioning; Layer1-C still uses the full/observed modes below.
    if args.disable_ready_gate:
        t_gate = 0.0
    elif flow.cl == 0 and args.hp_gate_as_feedback_only:
        t_gate = args.t_fb
    elif flow.cl == 1 and args.be_gate_mode == "feedback_only":
        t_gate = args.t_fb
    elif flow.cl == 1 and args.be_gate_mode == "observed" and not args.be_ready_observed:
        t_gate = args.t_fb
    else:
        t_gate = (args.h_watermark + delta_ov - args.l_watermark) / max(r_rel, 1e-9) + args.t_fb
    sigma_hat_f = flow.sigma + flow.rho * (t_src_for_burst + theta_pkt)
    r_cd = min(r_open, r_rel)
    burst_term = sigma_hat_f / max(r_cd, 1e-9)
    t_cd = theta_pkt + t_sch + args.t_rxfe + t_rel + t_gate
    return {
        "Theta_pkt": theta_pkt,
        "T_sch": t_sch,
        "T_rxfe": args.t_rxfe,
        "T_arb": t_arb,
        "T_rel": t_rel,
        "T_gate": t_gate,
        "burst_term": burst_term,
        "T_cd": t_cd,
        "R_sch": r_sch,
        "R_unp": r_unp,
        "R_arb_flit": r_arb_flit,
        "R_arb_unit": r_arb,
        "R_rel": r_rel,
        "R_cd": r_cd,
        "delta_ov": delta_ov,
        "sigma_hat_f": sigma_hat_f,
    }


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


# Default 2-class topology assumptions for the L1 paper case (single boundary
# C0 -> C1 on a 4-chiplet 2x2 fabric).  HP src is far from boundary (node 0,
# 2 hops) so its inherited burst sigma_inh = sigma_inj + rho*T_src is visible.
# BE src is on the C0 boundary (node 3, 0 hops); BE dest is on the C1 boundary
# (node 4, 0 hops) since boundary node = 4 in C1.
DEFAULT_FLOWS = (
    Flow("HP", cl=0, sigma=2.0, rho=0.0625, unpack_delay=1.0,
         src=0, dest=7, hops_src=2, hops_dest=1),
    Flow("BE", cl=1, sigma=1.0, rho=0.02, unpack_delay=8.0,
         src=3, dest=4, hops_src=0, hops_dest=1),
)


def compute(args: argparse.Namespace) -> list[dict[str, object]]:
    def t_of(hops: int) -> float:
        return float(noc_zero_load_latency(hops, args.per_hop_cycles, args.fixed_noc_overhead))

    rho_ov   = {"HP": args.rho_hp,   "BE": args.rho_be}
    sigma_ov = {"HP": args.sigma_hp, "BE": args.sigma_be}
    unpk_ov  = {"HP": args.unpack_hp,"BE": args.unpack_be}
    hsrc_ov  = {"HP": args.hops_src_hp,  "BE": args.hops_src_be}
    hdst_ov  = {"HP": args.hops_dest_hp, "BE": args.hops_dest_be}
    src_ov   = {"HP": args.src_hp,   "BE": args.src_be}
    dst_ov   = {"HP": args.dest_hp,  "BE": args.dest_be}
    dest_extra = {"HP": args.t_dest_extra_hp, "BE": args.t_dest_extra_be}

    def with_ov(f: Flow) -> Flow:
        return Flow(
            f.name, f.cl,
            f.sigma if sigma_ov[f.name] is None else float(sigma_ov[f.name]),
            f.rho   if rho_ov[f.name]   is None else float(rho_ov[f.name]),
            f.unpack_delay if unpk_ov[f.name] is None else float(unpk_ov[f.name]),
            f.src  if src_ov[f.name]  is None else int(src_ov[f.name]),
            f.dest if dst_ov[f.name]  is None else int(dst_ov[f.name]),
            f.hops_src  if hsrc_ov[f.name] is None else int(hsrc_ov[f.name]),
            f.hops_dest if hdst_ov[f.name] is None else int(hdst_ov[f.name]),
        )

    flows = tuple(with_ov(f) for f in DEFAULT_FLOWS)

    def t_src_of(f: Flow) -> float:
        return t_of(f.hops_src)

    rows: list[dict[str, object]] = []
    for f in flows:
        t_src = t_of(f.hops_src)
        t_dest = t_of(f.hops_dest) + dest_extra[f.name]
        b = boundary_terms(f, flows, args, t_src_for_burst=t_src, t_src_of=t_src_of)
        d = t_src + b["T_cd"] + b["burst_term"] + t_dest
        rows.append({
            "flow": f.name,
            "class": f.cl,
            "src": f.src,
            "dest": f.dest,
            "T_src": fmt(t_src),
            "T_pkt": fmt(b["Theta_pkt"]),
            "T_sch": fmt(b["T_sch"]),
            "T_rxfe": fmt(b["T_rxfe"]),
            "T_arb": fmt(b["T_arb"]),
            "T_rel": fmt(b["T_rel"]),
            "T_gate": fmt(b["T_gate"]),
            "burst_term": fmt(b["burst_term"]),
            "T_dest": fmt(t_dest),
            "D_bound": round_bound(d),
            "R_sch": fmt(b["R_sch"]),
            "R_unp": fmt(b["R_unp"]),
            "R_arb_flit": fmt(b["R_arb_flit"]),
            "R_arb_unit": fmt(b["R_arb_unit"]),
            "R_rel": fmt(b["R_rel"]),
            "R_cd": fmt(b["R_cd"]),
            "sigma_hat_f": fmt(b["sigma_hat_f"]),
        })
    return rows


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="testchiplet/bounds/l1_twoclass_boundary_bounds.csv")
    # Service parameters
    p.add_argument("--r-phy", type=float, default=0.25)
    p.add_argument("--t-phy", type=float, default=5.0)
    p.add_argument("--b-np",  type=float, default=1.0)
    p.add_argument("--f-c",   type=float, default=12.0, help="ucie_pack_timeout in cfg")
    p.add_argument("--t-fmt", type=float, default=1.0)
    p.add_argument("--t-rxfe",type=float, default=1.0)
    # Reinjection arbiter (paper §III.B.3.c). Quantities below are in the
    # NoC-flit domain; release_terms() converts to UCIe-unit/cy via P.
    p.add_argument("--r-inj-flit", type=float, default=1.0,
                   help="Destination boundary router local injection rate (NoC flits/cy).")
    p.add_argument("--t-inj-flit", type=float, default=1.0,
                   help="Local injection arbitration latency (cy).")
    p.add_argument("--b-inj-flit", type=float, default=1.0,
                   help="Non-preemptive blocking budget at the reinject arbiter (NoC flits).")
    p.add_argument("--payload-flits-per-unit", type=float, default=8.0,
                   help=("Effective NoC flits carried per UCIe formatted unit (P). "
                         "P = 8 for sparse single-packet packing (η_eff = 0.25 with L_fmt=32). "
                         "P = 32 for fully-packed worst case (η_eff = 1.0). "
                         "Used to convert reinjection arbiter rate between NoC-flit and UCIe-unit domains."))
    # Kept for backward CLI compatibility but unused; bound now derives R_arb_c
    # per paper §III.B.3.c from --r-inj-flit and the higher-priority residual.
    p.add_argument("--r-reinj",type=float, default=None,
                   help="DEPRECATED: ignored. Use --r-inj-flit + --payload-flits-per-unit.")
    p.add_argument("--t-reinj",type=float, default=None,
                   help="DEPRECATED: ignored. T_arb is now derived from --t-inj-flit.")
    p.add_argument("--h-watermark",type=float, default=3.0)
    p.add_argument("--l-watermark",type=float, default=1.0)
    p.add_argument("--t-fb",  type=float, default=4.0)
    p.add_argument("--t-pipe",type=float, default=4.0)
    p.add_argument("--g-np",  type=float, default=1.0)
    p.add_argument("--per-hop-cycles",   type=int, default=5)
    p.add_argument("--fixed-noc-overhead",type=int, default=7)
    p.add_argument("--hp-gate-as-feedback-only", action="store_true", default=True)
    p.add_argument("--disable-ready-gate", action="store_true",
                   help="Set T_gate=0 for all classes; use for Layer1-A when RXQ is provisioned large enough that ready-off is outside the evaluated case.")
    p.add_argument("--be-gate-mode", choices=("full", "observed", "feedback_only"), default="full",
                   help=("BE ready-gate bound mode. full uses the complete ready-off recovery term; "
                         "observed uses the full term only when --be-ready-observed=1; "
                         "feedback_only is a diagnostic lower-bound-style comparison."))
    p.add_argument("--be-ready-observed", type=int, choices=(0, 1), default=0,
                   help="Set to 1 when the matching simulation run observed BE ready-off events.")
    # Per-flow overrides
    p.add_argument("--rho-hp",   type=float, default=None)
    p.add_argument("--rho-be",   type=float, default=None)
    p.add_argument("--sigma-hp", type=float, default=None)
    p.add_argument("--sigma-be", type=float, default=None)
    p.add_argument("--unpack-hp",type=float, default=None)
    p.add_argument("--unpack-be",type=float, default=None)
    p.add_argument("--hops-src-hp",  type=int, default=None)
    p.add_argument("--hops-src-be",  type=int, default=None)
    p.add_argument("--hops-dest-hp", type=int, default=None)
    p.add_argument("--hops-dest-be", type=int, default=None)
    p.add_argument("--src-hp",  type=int, default=None)
    p.add_argument("--src-be",  type=int, default=None)
    p.add_argument("--dest-hp", type=int, default=None)
    p.add_argument("--dest-be", type=int, default=None)
    p.add_argument("--t-dest-extra-hp", type=float, default=0.0,
                   help=("Empirical extra dest-NoC overhead for HP. Default 0: reinjection contention is "
                         "now symbolically derived via R_arb_c and T_arb_c. Set non-zero only if a residual "
                         "calibration is observed in the trace after the symbolic terms."))
    p.add_argument("--t-dest-extra-be", type=float, default=0.0,
                   help="Same as --t-dest-extra-hp, for BE.")
    args = p.parse_args()

    if args.r_reinj is not None or args.t_reinj is not None:
        print("[warn] --r-reinj / --t-reinj are deprecated and ignored. "
              "Use --r-inj-flit and --payload-flits-per-unit instead.")
    rows = compute(args)
    write_csv(Path(args.out), rows)
    print(f"Wrote {args.out}")
    for r in rows:
        print(f"  {r['flow']:>2}: cl={r['class']} {r['src']}->{r['dest']} "
              f"T_src={r['T_src']} Theta={r['T_pkt']} T_sch={r['T_sch']} "
              f"T_arb={r['T_arb']} T_rel={r['T_rel']} T_gate={r['T_gate']} "
              f"burst={r['burst_term']} T_dest={r['T_dest']} "
              f"=> D_bound={r['D_bound']}  "
              f"[R_arb_flit={r['R_arb_flit']} R_arb_unit={r['R_arb_unit']} "
              f"R_rel={r['R_rel']} R_cd={r['R_cd']}]")


if __name__ == "__main__":
    main()
