#!/usr/bin/env python3
"""EXP7 helper: analytical end-to-end delay/backlog bound calculator.

Computes:
  beta_c^cd = forward_to_RXQ  (X)  beta_c^rel  (optionally with ready-gate penalty T_gate)
  D_bound   = T_src + T_pkt + T_sch + T_rxfe + T_unp + T_reinj + T_gate
              + (sigma_inh / R_cd)        # leaky-bucket worst-case service
              + T_dest

PAPER-WIDE ASSUMPTION (see testchiplet/docs/ON_CHIP_IDEAL_ASSUMPTION.md):
  T_src and T_dest are *zero-load deterministic* latencies, NOT measured
  loaded latencies. Use noc_zero_load_latency(hops, ...) as the canonical
  source for these values. The bound is only meaningful when the on-chip
  ideal assumption holds (verify with scripts/verify_oncchip_ideal.py).

Usage:
    python3 compute_e2e_bound.py --params params.csv --out bounds.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Any


def noc_zero_load_latency(hops: int, routing_delay: int = 1,
                          link_delay: int = 1, credit_delay: int = 1) -> int:
    """Deterministic on-chip latency under the paper-wide ideal assumption.

    No contention, no credit-induced backpressure, just per-hop pipeline.
    Use this for T_src and T_dest in compute_bound(). Loaded latency must
    not be substituted, otherwise the bound conflates UCIe boundary delay
    with on-chip contention which the paper assumes away.
    """
    return hops * (routing_delay + link_delay) + credit_delay


def rate_latency_compose(stages: list[tuple[float, float]]) -> tuple[float, float]:
    """Min-plus convolution of rate-latency curves.
    Returns (R, T) where R = min(R_i) and T = sum(T_i)."""
    R = min(r for r, _ in stages)
    T = sum(t for _, t in stages)
    return R, T


def packetization_delay(F_c: float, T_fmt: float) -> float:
    return F_c + T_fmt


def burst_inflation(sigma_bd: float, rho_bd: float, theta_pkt: float,
                    eta_eff: float, B_fmt: float) -> float:
    return (sigma_bd + rho_bd * theta_pkt) / max(eta_eff, 1e-9) + B_fmt


def scheduler_delay(R_phy: float, T_phy: float, sigma_hp: float,
                    rho_hp: float, B_np: float) -> float:
    if rho_hp >= R_phy:
        return float("inf")
    return (R_phy * T_phy + sigma_hp + B_np) / (R_phy - rho_hp)


def overshoot_bound(R_open: float, T_fb_down: float, T_pipe: float, G: float) -> float:
    return R_open * (T_fb_down + T_pipe) + G


def gate_off_duration(H: float, delta_ov: float, L: float, R_rel: float,
                      T_fb_up: float) -> float:
    drain_term = max(0.0, H + delta_ov - L) / max(R_rel, 1e-9)
    return drain_term + T_fb_up


def compute_bound(p: dict[str, float]) -> dict[str, float]:
    # 1. Inherited arrival at the boundary.
    sigma_inh = p["sigma_inj"] + p["rho_inj"] * p["T_src"]
    rho_inh = p["rho_inj"]

    # 2. Open-loop forward service: pkt -> sched -> rx_front_end.
    theta_pkt = packetization_delay(p["F_c"], p["T_fmt"])
    sigma_bd = sigma_inh
    sigma_hat = burst_inflation(sigma_bd, rho_inh, theta_pkt, p["eta_eff"], p["B_fmt"])
    rho_hat = rho_inh / max(p["eta_eff"], 1e-9)

    R_phy = p["R_phy"]
    T_phy = p["T_phy"]
    T_sch = scheduler_delay(R_phy, T_phy, p["sigma_hp"], p["rho_hp"], p["B_np"])
    R_sch = R_phy - p["rho_hp"]
    R_rxfe = p["R_rxfe"]
    T_rxfe = p["T_rxfe"]
    R_open, T_open_minus_pkt = rate_latency_compose([(R_sch, T_sch), (R_rxfe, T_rxfe)])
    T_open = theta_pkt + T_open_minus_pkt

    # 3. Receive-side release.
    R_unp = p["R_unp"]
    T_unp = p["T_unp"]
    R_reinj = p["R_reinj"]
    T_reinj = p["T_reinj"]
    R_rel, T_rel = rate_latency_compose([(R_unp, T_unp), (R_reinj, T_reinj)])

    # 4. Optional closed-loop ready-gated boundary service.
    #
    # Paper-facing no-gate experiments set ready_gate_enabled=0. In that case
    # the boundary still includes packetization, strict-priority shared PHY,
    # RX front-end, and RX release/reinjection, but it does not charge a
    # ready-off recovery term in the analytical decomposition.
    ready_gate_enabled = p.get("ready_gate_enabled", 1.0) != 0
    if ready_gate_enabled:
        delta_ov = overshoot_bound(R_open, p["T_fb_down"], p["T_pipe"], p["G"])
        T_gate = gate_off_duration(p["H"], delta_ov, p["L"], R_rel, p["T_fb_up"])
    else:
        delta_ov = 0.0
        T_gate = 0.0
    R_cd = min(R_open, R_rel)
    T_cd = T_open + T_rel + T_gate

    # 5. End-to-end delay bound for tagged class-c flow.
    # leaky-bucket delay through cross-die rate-latency = T_cd + sigma_hat / R_cd.
    boundary_burst_delay = sigma_hat / max(R_cd, 1e-9)
    T_dest = p["T_dest"]
    D_bound = p["T_src"] + T_cd + boundary_burst_delay + T_dest

    # Backlog upper bound at the boundary.
    B_bound = sigma_hat + rho_hat * T_cd

    return {
        "sigma_inh": sigma_inh,
        "rho_inh": rho_inh,
        "theta_pkt": theta_pkt,
        "sigma_hat": sigma_hat,
        "rho_hat": rho_hat,
        "R_sch": R_sch,
        "T_sch": T_sch,
        "R_open": R_open,
        "T_open": T_open,
        "R_rel": R_rel,
        "T_rel": T_rel,
        "delta_ov": delta_ov,
        "T_gate": T_gate,
        "R_cd": R_cd,
        "T_cd": T_cd,
        "boundary_burst_delay": boundary_burst_delay,
        "D_bound": D_bound,
        "B_bound": B_bound,
        # decomposition columns consumed by run_e2e_tightness.py
        "source_noc_bound": p["T_src"],
        "packetization_bound": theta_pkt,
        "scheduler_bound": T_sch,
        "link_rx_bound": T_rxfe,
        "rxq_release_bound": T_rel,
        "destination_noc_bound": T_dest,
    }


DEFAULTS: dict[str, float] = {
    # Source NoC service. Under the on-chip ideal assumption,
    # T_src = noc_zero_load_latency(hops_src, routing_delay, link_delay,
    #                               credit_delay).
    # The default below assumes hops_src = 5 with routing_delay = link_delay
    # = credit_delay = 1, i.e. T_src = 5*(1+1) + 1 = 11. Tune per-scenario.
    "T_src": 11, "sigma_inj": 1, "rho_inj": 0.05,
    # Packetization.
    "F_c": 4, "T_fmt": 1, "eta_eff": 1.0, "B_fmt": 1,
    # PHY + scheduler.
    "R_phy": 1.0, "T_phy": 5,
    "sigma_hp": 4, "rho_hp": 0.4, "B_np": 1,
    # RX front end.
    "R_rxfe": 1.0, "T_rxfe": 1,
    # RX release.
    "R_unp": 0.25, "T_unp": 1,
    "R_reinj": 0.8, "T_reinj": 2,
    # Ready-gate.
    "H": 12, "L": 4,
    "T_fb_down": 8, "T_fb_up": 8, "T_pipe": 8, "G": 1,
    "ready_gate_enabled": 1,
    # Destination NoC (same on-chip ideal assumption as T_src).
    "T_dest": 11,
}


def read_params_csv(path: Path) -> list[tuple[str, dict[str, float]]]:
    """CSV with one row per scenario; first column is 'scenario'."""
    out: list[tuple[str, dict[str, float]]] = []
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            scenario = row.get("scenario") or row.get("name") or ""
            if not scenario:
                continue
            params = dict(DEFAULTS)
            for k, v in row.items():
                if k in ("scenario", "name") or v == "":
                    continue
                try:
                    params[k] = float(v)
                except ValueError:
                    pass
            out.append((scenario, params))
    return out


def write_bounds_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    fields = list(rows[0].keys())
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--params", default="",
                        help="CSV listing scenarios & parameter overrides")
    parser.add_argument("--out", default="bounds.csv")
    parser.add_argument("--print-defaults", action="store_true")
    parser.add_argument("--scenario", default="default",
                        help="Used when --params is omitted")
    args = parser.parse_args()

    if args.print_defaults:
        print(json.dumps(DEFAULTS, indent=2))
        return

    if args.params:
        scenarios = read_params_csv(Path(args.params))
    else:
        scenarios = [(args.scenario, dict(DEFAULTS))]

    rows: list[dict[str, Any]] = []
    for name, p in scenarios:
        result = compute_bound(p)
        row: dict[str, Any] = {"scenario": name}
        row.update({k: round(v, 4) if isinstance(v, float) and math.isfinite(v) else v
                    for k, v in result.items()})
        rows.append(row)

    write_bounds_csv(Path(args.out), rows)
    for row in rows:
        print(f"{row['scenario']:<20s} D_bound={row['D_bound']}  "
              f"R_cd={row['R_cd']}  T_cd={row['T_cd']}  Δ_ov={row['delta_ov']}")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
