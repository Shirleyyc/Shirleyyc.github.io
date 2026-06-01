#!/usr/bin/env python3
"""Layer 2 v2 cross-die parameter sweep (two-class, no ready-gate paper path).

Replaces the earlier Layer 2 sweep which had two issues:
  (i)  treated ucie_flit_payload (P^fmt) as a design variable, violating
       UCIe spec where the formatted unit is a protocol constant;
  (ii) used an inline bound formula that diverged when rho_HP >= R_phy.

The paper-facing axes are:

  L2.A  lane_width sweep                                (PHY axis)
        Validates Eq. R_phy = N_act * R_lane and the diminishing-return
        crossover predicted by min(R_phy, R_unp, R_reinj).

  L2.B  injection_rate x pack_timeout (F_c) 2D sweep   (adapter axis)
        Validates timeout-aware packetization: D = T_pkt + ...
        with Theta^pkt = F_c + T_fmt, and traces the latency-efficiency
        Pareto frontier over the (rho, F_c) plane. P^fmt is held fixed
        at its protocol-realistic value (8 NoC flits ~ 256B / 32B).

  L2.C  reinjection interval sweep                     (RX release axis)
        Validates the receive-side release service: even with identical PHY
        and packetization, slower reinjection/admission release increases the
        tagged-flow worst-case delay.

  L2.D  HP load / priority-contention sweep            (QoS axis)
        Validates the heterogeneous-traffic residual service model
        β_BE(t) = β_multi(t) - α_HP(t) under strict priority.

All paper-facing sweeps now use the Layer-1 two-class / single-boundary
scenario as the baseline. L2.A changes only normalized PHY bandwidth.
D_bound is computed via compute_e2e_bound.compute_bound().
"""

from __future__ import annotations

import argparse
import csv
import html
import importlib.util
import math
import subprocess
import sys
from pathlib import Path
from typing import Any


# ---------- Baseline two-flow scenario (matches Layer1-A cfg) ----------

FLOWS = {
    "f1": {"cl": 0, "sigma": 1.0, "src": 0, "dst": 7},  # HP interferer
    "f3": {"cl": 1, "sigma": 5.0, "src": 3, "dst": 4},  # BE tagged flow
}

# Default normalized UCIe-unit rates used by the analytical calculator.
# The cfg itself keeps the Layer1-A periodic_burst traffic unless a family
# explicitly overrides it.
DEFAULT_RHO = {"f1": 1.0 / 14.0, "f3": 5.0 / 200.0}

# Strict-priority class priorities (higher = served first).
# Matches Layer1 cfg class_priority = {1,0}.
CLASS_PRIO = {"f1": 1, "f3": 0}
CLASS_ID   = {"f1": 0, "f3": 1}

# Baseline UCIe parameters (overridden per family).
BASE_LANE = 0.25
BASE_PACK_TIMEOUT = 16
BASE_FLIT_PAYLOAD = 32      # 256 B formatted unit / 8 B NoC flit
# Paper-facing Layer2 disables ready-gate effects by giving the RXQ ample
# slack and zero feedback delay. These values should keep ready_off events
# out of L2.A/L2.B so those sweeps isolate PHY and packetization.
BASE_RXQ = 64
BASE_RXQ_H = 56
BASE_RXQ_L = 16
BASE_FB = 0

# Hop counts and on-chip ideal latencies (cycles).
BASE_T_SRC = 7
BASE_T_DEST = 12
T_PHY = 5
T_FMT = 1
T_UNP = 4
T_REINJ = 1
T_RXFE = 1

# Per-tagged-flow unpack delay (matches L1 cfg ucie_unpack_delay_by_class).
T_UNP_BY_FLOW = {"f1": 1, "f3": 2}


# ---------- 3-family sweep grid ----------

LANE_POINTS = [0.125, 0.15, 0.175, 0.20, 0.225, 0.25, 0.30, 0.35, 0.40, 0.50, 0.75, 1.0, 1.5, 2.0]

PKT_BE_PERIODS = [400, 300, 200, 160, 125, 100]
PKT_BE_BURST = 5
PKT_TIMEOUTS = [0, 4, 8, 16, 32, 64]

RXQ_CAPS  = [8, 16, 32, 64]
FB_DELAYS = [0, 4, 8, 16, 32]
REINJECT_RATES = [1.0, 0.95, 0.9, 0.85, 0.8, 0.78]
HP_PRIORITY_PERIODS = [40, 32, 28, 24, 20, 16, 14, 12, 10]


# ---------- Utilities ----------

def safe_int(value: object, default: int = -1) -> int:
    try:
        return int(float(str(value)))
    except (TypeError, ValueError):
        return default


def safe_float(value: object, default: float = float("nan")) -> float:
    try:
        v = float(str(value))
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    seen: set[str] = set()
    for r in rows:
        for k in r:
            if k not in seen:
                seen.add(k)
                fields.append(k)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def replace_line(text: str, prefix: str, new_line: str) -> str:
    out: list[str] = []
    done = False
    for line in text.splitlines():
        if line.strip().startswith(prefix):
            out.append(new_line); done = True
        else:
            out.append(line)
    if not done:
        out.append(new_line)
    return "\n".join(out) + "\n"


def onoff_for_rho(rho: float, beta: float = 0.20) -> tuple[float, float]:
    alpha = max(0.001, min(0.95, rho * beta / max(1e-9, 1.0 - rho)))
    return alpha, beta


def slug(s: str) -> str:
    return s.replace(".", "p").replace("/", "_").replace(" ", "_")


def load_bound_module(repo: Path):
    spec = importlib.util.spec_from_file_location(
        "compute_l1_twoclass_bounds", repo / "scripts" / "compute_l1_twoclass_bounds.py")
    if not spec or not spec.loader:
        raise RuntimeError("cannot import compute_e2e_bound.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------- Per-family parameter rendering ----------

def baseline_params() -> dict[str, Any]:
    """Common knobs (the cfg-level overrides each family will further patch)."""
    return {
        "lane": BASE_LANE,
        "pack_timeout": BASE_PACK_TIMEOUT,
        "flit_payload": BASE_FLIT_PAYLOAD,
        "rxq_cap": BASE_RXQ,
        "rxq_high": BASE_RXQ_H,
        "rxq_low": BASE_RXQ_L,
        "feedback_delay": BASE_FB,
        "rho_f1": DEFAULT_RHO["f1"],
        "rho_f3": DEFAULT_RHO["f3"],
        "sigma_f1": FLOWS["f1"]["sigma"],
        "sigma_f3": FLOWS["f3"]["sigma"],
        "ready_gate_enabled": 0,
        "reinject_interval": 1,
        "reinject_rate": 1.0,
    }


def render_cfg(template: str, family: str, point: dict[str, Any]) -> str:
    p = baseline_params() | point
    cfg = template
    mode = "ready_gated" if int(p.get("ready_gate_enabled", 0)) else "rx_release"
    cfg = replace_line(cfg, "ucie_experiment_mode =", f"ucie_experiment_mode = {mode};")
    if ("hp_period" in p or "hp_burst" in p or
            "be_period" in p or "be_burst" in p):
        hp_period = int(p.get("hp_period", 14))
        hp_burst = int(p.get("hp_burst", 1))
        be_period = int(p.get("be_period", 200))
        be_burst = int(p.get("be_burst", PKT_BE_BURST))
        cfg = replace_line(cfg, "injection_process =",
            f"injection_process = {{periodic_burst({hp_period},{hp_burst},{{0}},{{0}}),periodic_burst({be_period},{be_burst},{{3}},{{0}})}};")
        cfg = replace_line(cfg, "injection_rate =", "injection_rate = {1.0,1.0};")
    elif p.get("override_be_single_source", False):
        cfg = replace_line(cfg, "injection_process =",
            "injection_process = {periodic_burst(14,1,{0},{0}),single_source(3)};")
        cfg = replace_line(cfg, "injection_rate =",
            f"injection_rate = {{1.0,{p['rho_f3']:.4f}}};")

    tagged = str(p.get("tagged", "f3"))
    if tagged != "f3":
        cl = CLASS_ID[tagged]
        src = FLOWS[tagged]["src"]
        dst = FLOWS[tagged]["dst"]
        cfg = replace_line(cfg, "ucie_tagged_flow_class =", f"ucie_tagged_flow_class = {cl};")
        cfg = replace_line(cfg, "ucie_tagged_flow_src =",   f"ucie_tagged_flow_src = {src};")
        cfg = replace_line(cfg, "ucie_tagged_flow_dest =",  f"ucie_tagged_flow_dest = {dst};")

    cfg = replace_line(cfg, "ucie_lane_width =", f"ucie_lane_width = {p['lane']};")
    cfg = replace_line(cfg, "ucie_serdes_ratio =", "ucie_serdes_ratio = 4;")
    cfg = replace_line(cfg, "ucie_link_latency =", "ucie_link_latency = 3;")
    cfg = replace_line(cfg, "ucie_serialization_cycles =", "ucie_serialization_cycles = 1;")
    cfg = replace_line(cfg, "ucie_rx_deserialization_cycles =", "ucie_rx_deserialization_cycles = 1;")

    fp = int(p["flit_payload"])
    cfg = replace_line(cfg, "ucie_flit_payload =", f"ucie_flit_payload = {fp};")
    cfg = replace_line(cfg, "ucie_pack_size =",    f"ucie_pack_size = {fp};")
    cfg = replace_line(cfg, "ucie_pack_timeout =", f"ucie_pack_timeout = {int(p['pack_timeout'])};")

    c = int(p["rxq_cap"])
    h = int(p.get("rxq_high", max(1, int(0.75 * c))))
    l = int(p.get("rxq_low", max(0, int(0.25 * c))))
    cfg = replace_line(cfg, "ucie_rx_buffer_size =",     f"ucie_rx_buffer_size = {c};")
    cfg = replace_line(cfg, "ucie_rxq_high_watermark =", f"ucie_rxq_high_watermark = {h};")
    cfg = replace_line(cfg, "ucie_rxq_low_watermark =",  f"ucie_rxq_low_watermark = {l};")
    cfg = replace_line(cfg, "ucie_ready_feedback_delay =",
                       f"ucie_ready_feedback_delay = {int(p['feedback_delay'])};")
    cfg = replace_line(cfg, "ucie_reinject_interval =",
                       f"ucie_reinject_interval = {int(p.get('reinject_interval', 1))};")
    cfg = replace_line(cfg, "ucie_reinject_rate =",
                       f"ucie_reinject_rate = {float(p.get('reinject_rate', 1.0))};")
    if "be_unpack_delay" in p:
        cfg = replace_line(cfg, "ucie_unpack_delay_by_class =",
                           f"ucie_unpack_delay_by_class = {{1,{int(p['be_unpack_delay'])}}};")
    if "sample_period" in p:
        cfg = replace_line(cfg, "sample_period =", f"sample_period = {int(p['sample_period'])};")
        cfg = replace_line(cfg, "latency_thres =", f"latency_thres = {int(p['sample_period'])}.0;")

    tag = f"{family}_{slug(point['label'])}"
    cfg = replace_line(cfg, "ucie_tightness_scenario =", f"ucie_tightness_scenario = {tag};")
    cfg = replace_line(cfg, "ucie_trace_dir =", f"ucie_trace_dir = layer2v2_{tag};")
    return cfg


# ---------- Analytical bound (consistent with compute_e2e_bound) ----------

def analytical_bound(bound_mod, p: dict[str, Any], tagged: str = "f3") -> dict[str, float]:
    """Compute D_bound with the paper-faithful Layer1 two-class calculator.

    This keeps Layer2 aligned with the Layer1-A bound, including the explicit
    reinjection-arbiter residual service. The default tagged flow is BE (f3).
    """
    import argparse
    tagged = str(p.get("tagged", tagged))
    args = argparse.Namespace(
        r_phy=float(p["lane"]),
        t_phy=T_PHY,
        b_np=1.0,
        f_c=float(p["pack_timeout"]),
        t_fmt=T_FMT,
        t_rxfe=T_RXFE,
        r_inj_flit=float(p.get("reinject_rate", 1.0)) / max(1.0, float(p.get("reinject_interval", 1))),
        t_inj_flit=1.0,
        b_inj_flit=1.0,
        payload_flits_per_unit=8.0,
        r_reinj=None,
        t_reinj=None,
        h_watermark=float(p.get("rxq_high", BASE_RXQ_H)),
        l_watermark=float(p.get("rxq_low", BASE_RXQ_L)),
        t_fb=float(p.get("feedback_delay", BASE_FB)),
        t_pipe=0.0,
        g_np=1.0,
        per_hop_cycles=5,
        fixed_noc_overhead=7,
        hp_gate_as_feedback_only=True,
        disable_ready_gate=True,
        be_gate_mode="full",
        be_ready_observed=0,
        rho_hp=float(p.get("rho_f1", DEFAULT_RHO["f1"])),
        rho_be=float(p.get("rho_f3", DEFAULT_RHO["f3"])),
        sigma_hp=float(p.get("sigma_f1", FLOWS["f1"]["sigma"])),
        sigma_be=float(p.get("sigma_f3", FLOWS["f3"]["sigma"])),
        unpack_hp=None,
        unpack_be=float(p.get("be_unpack_delay", T_UNP_BY_FLOW["f3"])),
        hops_src_hp=None,
        hops_src_be=None,
        hops_dest_hp=None,
        hops_dest_be=None,
        src_hp=None,
        src_be=None,
        dest_hp=None,
        dest_be=None,
        t_dest_extra_hp=0.0,
        t_dest_extra_be=0.0,
    )
    rows = bound_mod.compute(args)
    flow_name = "HP" if tagged == "f1" else "BE"
    row = next(r for r in rows if r["flow"] == flow_name)
    d_bound = float(row["D_bound"])
    return {
        "D_bound": d_bound,
        "R_cd": float(row["R_cd"]),
        "T_cd": (float(row["T_pkt"]) + float(row["T_sch"]) + float(row["T_rxfe"]) +
                 float(row["T_rel"]) + float(row["T_gate"])),
        "T_gate": float(row["T_gate"]),
        "delta_ov": float(row.get("delta_ov", 0.0) or 0.0),
        "R_rel": float(row["R_rel"]),
        "T_rel": float(row["T_rel"]),
        "T_sch": float(row["T_sch"]),
        "T_arb": float(row["T_arb"]),
        "valid": int(d_bound >= 0),
    }


# ---------- Per-case runner ----------

def run_case(booksim: Path, cfg_path: Path, trace_dir: Path, log_path: Path,
             d_bound_int: int) -> None:
    trace_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(booksim), cfg_path.name,
           f"ucie_trace_dir={trace_dir}", "ucie_trace_enable=1",
           f"ucie_e2e_bound_cycles={d_bound_int}"]
    # booksim returns -1 (255) on successful completion and 0 on internal
    # failure ("Simulation unstable, ending..."). Don't rely on exit code;
    # verify by checking that tagged_flow_trace.csv was produced.
    with log_path.open("w") as fh:
        subprocess.run(cmd, cwd=cfg_path.parent, check=False,
                       stdout=fh, stderr=subprocess.STDOUT)
    if not (trace_dir / "tagged_flow_trace.csv").exists():
        raise subprocess.CalledProcessError(1, cmd,
            output=f"no tagged_flow_trace.csv at {trace_dir}; see {log_path}")


def collect_sim(trace_dir: Path) -> dict[str, Any]:
    rows = read_rows(trace_dir / "tagged_flow_trace.csv")
    complete = [r for r in rows if safe_int(r.get("end_to_end_delay", "")) >= 0]
    if not complete:
        return {"D_sim_max": -1, "D_sim_p99": -1, "n_complete": 0,
                "max_rxq": -1, "pkt_avg": -1, "eta_eff": float("nan"),
                "rxq_release_max": -1, "rxq_release_avg": -1,
                "scheduler_delay_max": -1, "scheduler_delay_avg": -1}
    delays = sorted(safe_int(r["end_to_end_delay"]) for r in complete)
    pkt = [safe_int(r.get("packetization_delay", "0")) for r in complete]
    pkt = [v for v in pkt if v >= 0]
    summary = {r.get("metric", ""): r.get("value", "") for r in
               read_rows(trace_dir / "summary_metrics.csv")}
    pkt_trace = read_rows(trace_dir / "tagged_flow_trace.csv")
    rxq_release = [
        safe_int(r.get("rxq_release_delay", "-1"))
        for r in pkt_trace
        if safe_int(r.get("rxq_release_delay", "-1")) >= 0
    ]
    scheduler_delay = [
        safe_int(r.get("scheduler_delay", "-1"))
        for r in pkt_trace
        if safe_int(r.get("scheduler_delay", "-1")) >= 0
    ]
    units = read_rows(trace_dir / "formatted_unit_trace.csv")
    eff = float("nan")
    if units:
        tot = max(1, len(units))
        payload_sum = sum(safe_int(r.get("payload_flits", "0")) for r in units)
        cap = int(BASE_FLIT_PAYLOAD) * tot
        eff = payload_sum / cap if cap > 0 else float("nan")
    return {
        "D_sim_max": delays[-1],
        "D_sim_p99": delays[max(0, int(len(delays) * 0.99) - 1)],
        "n_complete": len(complete),
        "max_rxq": safe_int(summary.get("max_rxq_occupancy", "-1")),
        "pkt_avg": sum(pkt) / max(1, len(pkt)),
        "eta_eff": eff,
        "rxq_release_max": max(rxq_release) if rxq_release else -1,
        "rxq_release_avg": sum(rxq_release) / max(1, len(rxq_release)),
        "scheduler_delay_max": max(scheduler_delay) if scheduler_delay else -1,
        "scheduler_delay_avg": sum(scheduler_delay) / max(1, len(scheduler_delay)),
    }


# ---------- Family generators ----------

def family_lane() -> list[dict[str, Any]]:
    # PHY axis: keep Layer1-A traffic and all boundary parameters fixed;
    # change only normalized PHY bandwidth. This is the cleanest paper story.
    pts = []
    for lw in LANE_POINTS:
        pts.append({
            "label": f"lane{lw:g}",
            "lane": lw,
            "rxq_cap": BASE_RXQ, "rxq_high": BASE_RXQ_H, "rxq_low": BASE_RXQ_L,
            "feedback_delay": 0,
            "pack_timeout": BASE_PACK_TIMEOUT,
            "sample_period": 20000,
        })
    return pts


def family_pkt() -> list[dict[str, Any]]:
    pts = []
    for period in PKT_BE_PERIODS:
        rho = PKT_BE_BURST / period
        for f in PKT_TIMEOUTS:
            pts.append({
                "label": f"beP{period}B{PKT_BE_BURST}_F{f}",
                "rho_f3": rho,
                "sigma_f3": float(PKT_BE_BURST),
                "be_period": period,
                "be_burst": PKT_BE_BURST,
                "pack_timeout": f,
                "rxq_cap": BASE_RXQ,
                "rxq_high": BASE_RXQ_H,
                "rxq_low": BASE_RXQ_L,
                "feedback_delay": BASE_FB,
                "sample_period": 20000,
            })
    return pts


def family_release() -> list[dict[str, Any]]:
    # RX release axis. Keep no-gate RXQ settings fixed and sweep the shared
    # reinjection/admission rate. This isolates β^arb / β^rel from PHY and
    # packetization effects without inventing class-specific unpack hardware.
    pts = []
    for rate in REINJECT_RATES:
        pts.append({
            "label": f"rrate{rate:g}",
            "reinject_rate": rate,
            "reinject_interval": 1,
            "be_unpack_delay": T_UNP_BY_FLOW["f3"],
            "rho_f3": DEFAULT_RHO["f3"],
            "sigma_f3": FLOWS["f3"]["sigma"],
            "be_period": 200,
            "be_burst": 5,
            "pack_timeout": BASE_PACK_TIMEOUT,
            "rxq_cap": BASE_RXQ,
            "rxq_high": BASE_RXQ_H,
            "rxq_low": BASE_RXQ_L,
            "feedback_delay": BASE_FB,
            "sample_period": 20000,
        })
    return pts


def family_priority() -> list[dict[str, Any]]:
    # Priority/QoS axis. Keep BE tagged traffic and all boundary parameters
    # fixed, then vary only HP control-flow load. This directly exercises the
    # residual service β_BE(t) = β_multi(t) - α_HP(t).
    pts = []
    for hp_period in HP_PRIORITY_PERIODS:
        hp_burst = 1
        rho_hp = hp_burst / hp_period
        pts.append({
            "label": f"hpP{hp_period}B{hp_burst}",
            "hp_period": hp_period,
            "hp_burst": hp_burst,
            "rho_f1": rho_hp,
            "sigma_f1": float(hp_burst),
            "be_period": 200,
            "be_burst": 5,
            "rho_f3": DEFAULT_RHO["f3"],
            "sigma_f3": FLOWS["f3"]["sigma"],
            "be_unpack_delay": T_UNP_BY_FLOW["f3"],
            "pack_timeout": BASE_PACK_TIMEOUT,
            "lane": BASE_LANE,
            "rxq_cap": BASE_RXQ,
            "rxq_high": BASE_RXQ_H,
            "rxq_low": BASE_RXQ_L,
            "feedback_delay": BASE_FB,
            "sample_period": 20000,
        })
    return pts


def family_rg() -> list[dict[str, Any]]:
    # Deprecated historical ready-gate stress axis. Not selected by default.
    pts = []
    for c in RXQ_CAPS:
        for fb in FB_DELAYS:
            pts.append({"label": f"C{c}_fb{fb}",
                        "rxq_cap": c, "feedback_delay": fb,
                        "rxq_high": max(1, int(0.75 * c)),
                        "rxq_low": max(0, int(0.25 * c)),
                        "ready_gate_enabled": 1,
                        "rho_f3": 0.20,
                        "f3_bursty": (0.0005, 0.002),
                        "be_unpack_delay": 32,
                        "sample_period": 20000})
    return pts


FAMILIES = {
    "L2A_lane": family_lane,
    "L2B_pkt":  family_pkt,
    "L2C_release": family_release,
    "L2D_priority": family_priority,
    "L2C_rg":   family_rg,  # deprecated: not in default paper-facing sweep
}


DEFAULT_FAMILIES = ("L2A_lane", "L2B_pkt", "L2C_release", "L2D_priority")


def write_status(path: Path, rows: list[dict[str, Any]], selected: list[str]) -> None:
    fams = {f: [r for r in rows if r["family"] == f] for f in selected}
    lines = [
        "# Layer2 v2 No-Gate Sweep Status",
        "",
        "Paper-facing Layer2 now excludes ready-gated feedback. The default sweep keeps RXQ/feedback fixed",
        f"at C={BASE_RXQ}, H={BASE_RXQ_H}, L={BASE_RXQ_L}, T_fb={BASE_FB}, so the axes isolate PHY, packetization, RX release, and priority residual service.",
        "",
        f"- selected families: {','.join(selected)}",
        f"- total rows: {len(rows)}",
        f"- violation rows: {sum(safe_int(r.get('violation', 0), 0) for r in rows)}",
        "",
        "## Families",
        "",
    ]
    for fam, fam_rows in fams.items():
        if not fam_rows:
            continue
        lines.append(f"- {fam}: {len(fam_rows)} points")
    if "L2C_rg" in selected:
        lines.extend([
            "",
            "## Warning",
            "",
            "`L2C_rg` is deprecated and kept only for historical/debug use. Use `L2C_release` for the paper-facing third axis.",
        ])
    path.write_text("\n".join(lines) + "\n")


# ---------- Main ----------

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out-root", default="/home/shirley/workspace/simulator/booksim2/runs/layer2_v2_nogate")
    parser.add_argument("--families", default=",".join(DEFAULT_FAMILIES))
    parser.add_argument("--no-run", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    out_root = Path(args.out_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    booksim = repo / "src/booksim"
    cfg_dir = repo / "testchiplet/configs"
    # Use the current Layer1-A paper cfg as the baseline so Layer2 changes
    # one cross-die parameter at a time under the same traffic/topology.
    template = (cfg_dir / "ucie_l1_twoclass_0005_sync_pt16_hpP14B1_beP200B5ph0_rxrelease.cfg").read_text()
    bound_mod = load_bound_module(repo)

    selected = [x.strip() for x in args.families.split(",") if x.strip()]
    summary: list[dict[str, Any]] = []

    for family in selected:
        points = FAMILIES[family]()
        for point in points:
            p = baseline_params() | point
            sl = slug(f"{family}_{point['label']}")
            cfg_path = cfg_dir / f"ucie_layer2v2_{sl}.cfg"
            trace_dir = out_root / sl
            log_path = out_root / f"{sl}.log"

            cfg_text = render_cfg(template, family, point)
            cfg_path.write_text(cfg_text)

            bound = analytical_bound(bound_mod, p)
            d_bound = bound.get("D_bound", float("nan"))
            d_bound_int = int(round(d_bound)) if math.isfinite(d_bound) and d_bound > 0 \
                          else 9999

            if not args.no_run:
                try:
                    run_case(booksim, cfg_path, trace_dir, log_path, d_bound_int)
                except subprocess.CalledProcessError as exc:
                    print(f"[FAIL] {sl}: {exc}")
                    continue

            sim = collect_sim(trace_dir)
            row = {"family": family, "label": point["label"],
                   "lane": float(p["lane"]),
                   "pack_timeout": int(p["pack_timeout"]),
                   "flit_payload": int(p["flit_payload"]),
                   "rxq_cap": int(p["rxq_cap"]),
                   "feedback_delay": int(p["feedback_delay"]),
                   "rho_f1": float(p["rho_f1"]),
                   "sigma_f1": float(p.get("sigma_f1", FLOWS["f1"]["sigma"])),
                   "hp_period": int(p.get("hp_period", -1)),
                   "hp_burst": int(p.get("hp_burst", -1)),
                   "rho_f3": float(p["rho_f3"]),
                   "sigma_f3": float(p.get("sigma_f3", FLOWS["f3"]["sigma"])),
                   "be_period": int(p.get("be_period", -1)),
                   "be_burst": int(p.get("be_burst", -1)),
                   "D_bound": d_bound, "D_sim_max": sim["D_sim_max"],
                   "D_sim_p99": sim["D_sim_p99"], "n_complete": sim["n_complete"],
                   "tightness": (sim["D_sim_max"] / d_bound) if (math.isfinite(d_bound) and d_bound > 0 and sim["D_sim_max"] >= 0) else float("nan"),
                   "violation": int(math.isfinite(d_bound) and d_bound > 0 and sim["D_sim_max"] > d_bound),
                   "max_rxq": sim["max_rxq"], "pkt_avg": sim["pkt_avg"],
                   "eta_eff": sim["eta_eff"],
                   "be_unpack_delay": int(p.get("be_unpack_delay", T_UNP_BY_FLOW["f3"])),
                   "reinject_interval": int(p.get("reinject_interval", 1)),
                   "reinject_rate": float(p.get("reinject_rate", 1.0)),
                   "r_inj_flit": float(p.get("reinject_rate", 1.0)) / max(1.0, float(p.get("reinject_interval", 1))),
                   "rxq_release_max": sim["rxq_release_max"],
                   "rxq_release_avg": sim["rxq_release_avg"],
                   "scheduler_delay_max": sim["scheduler_delay_max"],
                   "scheduler_delay_avg": sim["scheduler_delay_avg"],
                   "R_cd": bound.get("R_cd", float("nan")),
                   "T_cd": bound.get("T_cd", float("nan")),
                   "T_gate": bound.get("T_gate", float("nan")),
                   "T_sch": bound.get("T_sch", float("nan")),
                   "T_arb": bound.get("T_arb", float("nan")),
                   "T_rel": bound.get("T_rel", float("nan")),
                   "R_rel": bound.get("R_rel", float("nan")),
                   "delta_ov": bound.get("delta_ov", float("nan")),
                   "bound_valid": bound.get("valid", 0),
                   "trace_dir": str(trace_dir)}
            summary.append(row)

        # Per-family CSV.
        fam_rows = [r for r in summary if r["family"] == family]
        write_csv(out_root / f"{family}_summary.csv", fam_rows)
        print(f"[{family}] {len(fam_rows)} points -> {out_root / f'{family}_summary.csv'}")

    write_csv(out_root / "layer2_v2_summary.csv", summary)
    write_status(out_root / "STATUS.md", summary, selected)
    print(f"\nWrote {out_root / 'layer2_v2_summary.csv'} ({len(summary)} rows)")
    print(f"Wrote {out_root / 'STATUS.md'}")


if __name__ == "__main__":
    main()
