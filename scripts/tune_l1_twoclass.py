#!/usr/bin/env python3
"""Layer-1 two-class tuning + sweep wrapper.

One driver for Layer1-A/B/C. For each tuning point it:
  1. Patches a temporary cfg with the chosen pack_timeout/H/L/T_fb/unpack/
     phase/period/burst.
  2. Computes the matching bound via compute_l1_twoclass_bounds.py.
  3. Runs run_l1_twoclass_validation.py to produce per-tagged trace + summary.
  4. Aggregates all points into one sweep summary CSV.

Sweep usage:
  --sweep-pack-timeout 8,12,16,24,32         (Layer1-B)
  --sweep-be-phase 0,4,8,10,12               (worst-case phase study)
  --rxq-cap 4 --h 1 --l 0 --t-fb 8           (Layer1-C ready-gate stress)
"""

from __future__ import annotations

import argparse
import csv
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Iterable


REPO = Path(__file__).resolve().parents[1]
TEMPLATE_CFG = REPO / "testchiplet" / "configs" / "ucie_l1_twoclass_boundary.cfg"


def parse_int_list(s: str | None) -> list[int]:
    if not s:
        return []
    return [int(x.strip()) for x in s.split(",") if x.strip()]


def patch_cfg(src: Path, dst: Path, overrides: dict[str, str]) -> None:
    text = src.read_text()
    for key, value in overrides.items():
        pat = rf"^({re.escape(key)}\s*=\s*)[^;]+;"
        new = rf"\g<1>{value};"
        if not re.search(pat, text, flags=re.MULTILINE):
            print(f"WARN: cfg patch missed {key} (value to be {value})")
            continue
        text = re.sub(pat, new, text, count=1, flags=re.MULTILINE)
    dst.write_text(text)


def compute_bound(out_csv: Path, p: dict[str, Any]) -> None:
    cmd = [
        "python3", str(REPO / "scripts" / "compute_l1_twoclass_bounds.py"),
        "--r-phy", str(p["r_phy"]),
        # Reinjection arbiter (paper §III.B.3.c) — NoC-flit domain inputs.
        "--r-inj-flit", str(p["r_inj_flit"]),
        "--t-inj-flit", str(p["t_inj_flit"]),
        "--b-inj-flit", str(p["b_inj_flit"]),
        "--payload-flits-per-unit", str(p["payload_flits_per_unit"]),
        "--rho-hp", str(p["rho_hp"]),
        "--rho-be", str(p["rho_be"]),
        "--sigma-hp", str(p["sigma_hp"]),
        "--sigma-be", str(p["sigma_be"]),
        "--unpack-hp", str(p["unpack_hp"]),
        "--unpack-be", str(p["unpack_be"]),
        "--h-watermark", str(p["h"]),
        "--l-watermark", str(p["l"]),
        "--t-fb", str(p["t_fb"]),
        "--t-pipe", str(p["t_pipe"]),
        "--f-c", str(p["pack_timeout"]),
        "--t-fmt", str(p["t_fmt"]),
        "--t-dest-extra-hp", str(p["t_dest_extra_hp"]),
        "--t-dest-extra-be", str(p["t_dest_extra_be"]),
        "--be-gate-mode", str(p["be_gate_mode"]),
        "--be-ready-observed", str(p.get("be_ready_observed", 0)),
        "--out", str(out_csv),
    ]
    if p.get("disable_ready_gate", False):
        cmd.insert(-2, "--disable-ready-gate")
    subprocess.run(cmd, cwd=REPO, check=True, stdout=subprocess.DEVNULL)


def run_validation(out_root: Path, cfg_name: str, bound_csv: Path, *, no_run: bool = False) -> None:
    cmd = [
        "python3", str(REPO / "scripts" / "run_l1_twoclass_validation.py"),
        "--out-root", str(out_root),
        "--cfg", cfg_name,
        "--bounds", str(bound_csv),
    ]
    if no_run:
        cmd.append("--no-run")
    subprocess.run(cmd, cwd=REPO, check=True, stdout=subprocess.DEVNULL)


def read_summary(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def be_ready_observed(point_dir: Path) -> int:
    """Return 1 if BE trace saw a ready deassert event, otherwise 0."""
    path = point_dir / "BE" / "ready_events.csv"
    rows = read_summary(path)
    for row in rows:
        if str(row.get("class", "")) == "1" and str(row.get("ready", "")) == "0":
            return 1
    return 0


def cfg_overrides_for_point(p: dict[str, Any]) -> dict[str, str]:
    inj = (
        f"{{periodic_burst({p['hp_period']},{p['hp_burst']},{{{p['hp_src']}}},{{{p['hp_phase']}}})"
        f",periodic_burst({p['be_period']},{p['be_burst']},{{{p['be_src']}}},{{{p['be_phase']}}})}}"
    )
    return {
        "ucie_pack_timeout": str(p["pack_timeout"]),
        "ucie_rx_buffer_size": str(p["rxq_cap"]),
        "ucie_rxq_high_watermark": str(p["h"]),
        "ucie_rxq_low_watermark": str(p["l"]),
        "ucie_ready_feedback_delay": str(p["t_fb"]),
        "ucie_unpack_delay_by_class": f"{{{p['unpack_hp']},{p['unpack_be']}}}",
        "injection_process": inj,
    }


def run_one_point(label: str, p: dict[str, Any], out_root: Path) -> dict[str, Any]:
    """Single tuning point: patch cfg, generate bound, run sim, return summary rows."""
    point_dir = out_root / label
    point_dir.mkdir(parents=True, exist_ok=True)
    cfg_name = f"ucie_l1_twoclass_{label}.cfg"
    cfg_path = REPO / "testchiplet" / "configs" / cfg_name
    bound_csv = REPO / "testchiplet" / "bounds" / f"l1_twoclass_{label}_bounds.csv"

    patch_cfg(TEMPLATE_CFG, cfg_path, cfg_overrides_for_point(p))
    compute_bound(bound_csv, p)
    run_validation(point_dir, cfg_name, bound_csv)

    # In observed mode, first run with the default "no BE ready observed" flag,
    # inspect the actual trace, then recompute the bound and re-summarize using
    # the existing trace. This changes only the analytical row, not simulation.
    if p["be_gate_mode"] == "observed":
        observed = be_ready_observed(point_dir)
        if int(p.get("be_ready_observed", 0)) != observed:
            p = p.copy()
            p["be_ready_observed"] = observed
            compute_bound(bound_csv, p)
            run_validation(point_dir, cfg_name, bound_csv, no_run=True)

    rows = read_summary(point_dir / "l1_twoclass_summary.csv")
    out = []
    for r in rows:
        out.append({
            "label": label,
            "pack_timeout": p["pack_timeout"],
            "be_phase": p["be_phase"],
            "rxq_cap": p["rxq_cap"], "h": p["h"], "l": p["l"], "t_fb": p["t_fb"],
            "unpack_hp": p["unpack_hp"], "unpack_be": p["unpack_be"],
            "flow": r["flow"],
            "D_bound": r["D_bound"],
            "D_sim_max": r["D_sim_max"],
            "tightness": r["tightness_ratio"],
            "violations": r["violation_count"],
        })
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out-root", default="runs/layer1_twoclass_tune")
    p.add_argument("--case-name", default="base")
    # Service / topology
    p.add_argument("--r-phy", type=float, default=0.25)
    p.add_argument("--t-pipe", type=float, default=4.0)
    p.add_argument("--t-fmt", type=float, default=1.0)
    # Reinjection arbiter (paper §III.B.3.c). r_inj_flit + payload_flits_per_unit
    # replace the old constant --r-reinj. Default P=8 matches the current sparse
    # single-packet regime (eta_eff = 0.25 = 8/32). Set P=32 for fully-packed
    # worst case (eta_eff = 1.0); see layer1_twoclass_config.md for the
    # eta_eff trade-off discussion.
    p.add_argument("--r-inj-flit", type=float, default=1.0,
                   help="Destination boundary router local injection rate (NoC flits/cy).")
    p.add_argument("--t-inj-flit", type=float, default=1.0,
                   help="Local injection arbitration latency (cy).")
    p.add_argument("--b-inj-flit", type=float, default=1.0,
                   help="Non-preemptive blocking budget at reinject arbiter (NoC flits).")
    p.add_argument("--payload-flits-per-unit", type=float, default=8.0,
                   help="P = effective NoC flits per UCIe unit. 8=sparse(current), 32=full.")
    # T_dest now defaults to 0 because reinject contention is symbolic via T_arb.
    p.add_argument("--t-dest-extra-hp", type=float, default=0.0,
                   help="Empirical extra HP dest-NoC overhead. Default 0 — reinject contention is now in T_arb.")
    p.add_argument("--t-dest-extra-be", type=float, default=0.0,
                   help="Same as --t-dest-extra-hp, for BE.")
    # Deprecated, kept for CLI back-compat (ignored by bound script).
    p.add_argument("--r-reinj", type=float, default=None,
                   help="DEPRECATED: ignored. Use --r-inj-flit / --payload-flits-per-unit.")
    # Source params
    p.add_argument("--hp-period", type=int, default=16)
    p.add_argument("--hp-burst",  type=int, default=1)
    p.add_argument("--hp-src",    type=int, default=0)
    p.add_argument("--hp-phase",  type=int, default=0)
    p.add_argument("--be-period", type=int, default=50)
    p.add_argument("--be-burst",  type=int, default=1)
    p.add_argument("--be-src",    type=int, default=3)
    p.add_argument("--be-phase",  type=int, default=8)
    # Bound rate args (must match the burst/period numerics)
    p.add_argument("--rho-hp", type=float, default=0.0625)  # 0.5 NoC / 8
    p.add_argument("--rho-be", type=float, default=0.02)    # 0.16 NoC / 8
    p.add_argument("--sigma-hp", type=float, default=1.0)
    p.add_argument("--sigma-be", type=float, default=1.0)
    # Boundary params
    p.add_argument("--pack-timeout", type=int, default=12)
    p.add_argument("--rxq-cap", type=int, default=64)
    p.add_argument("--h", type=int, default=60)
    p.add_argument("--l", type=int, default=32)
    p.add_argument("--t-fb", type=int, default=0)
    p.add_argument("--unpack-hp", type=int, default=1)
    p.add_argument("--unpack-be", type=int, default=2)
    p.add_argument("--be-gate-mode", choices=("full", "observed", "feedback_only"), default="feedback_only",
                   help="Passed to compute_l1_twoclass_bounds.py.")
    p.add_argument("--be-ready-observed", type=int, choices=(0, 1), default=0,
                   help="Usually left 0; observed mode updates it after the first run.")
    p.add_argument("--disable-ready-gate", action="store_true",
                   help="Layer1-A mode: set T_gate=0 in the analytical bound.")
    # Sweeps
    p.add_argument("--sweep-pack-timeout", default="", help="Comma list, e.g. 8,12,16,24,32")
    p.add_argument("--sweep-be-phase", default="", help="Comma list, e.g. 0,4,8,10,12")
    args = p.parse_args()

    out_root = REPO / args.out_root
    out_root.mkdir(parents=True, exist_ok=True)

    sweep_pt    = parse_int_list(args.sweep_pack_timeout)
    sweep_phase = parse_int_list(args.sweep_be_phase)

    points: list[tuple[str, dict[str, Any]]] = []
    base = vars(args).copy()
    if sweep_pt:
        for v in sweep_pt:
            d = base.copy(); d["pack_timeout"] = v
            points.append((f"{args.case_name}_pt{v}", d))
    elif sweep_phase:
        for v in sweep_phase:
            d = base.copy(); d["be_phase"] = v
            points.append((f"{args.case_name}_ph{v}", d))
    else:
        points.append((args.case_name, base))

    all_rows: list[dict[str, Any]] = []
    for label, point in points:
        print(f"=== {label} ===")
        rows = run_one_point(label, point, out_root)
        for r in rows:
            print(f"  {r['flow']:>2}: D_bound={r['D_bound']} D_sim_max={r['D_sim_max']} "
                  f"lambda={r['tightness']} viol={r['violations']}")
        all_rows.extend(rows)

    # Aggregate
    agg_path = out_root / "tune_summary.csv"
    if all_rows:
        with agg_path.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
            w.writeheader(); w.writerows(all_rows)
        print(f"\nWrote {agg_path}")


if __name__ == "__main__":
    main()
