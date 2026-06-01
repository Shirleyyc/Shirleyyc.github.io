#!/usr/bin/env python3
"""Layer 2 unit tests (no BookSim2 needed).

Fast pure-Python invariant checks for the analytical bound model and the
plotting pipeline. Run before any booksim sweep — if these fail, the whole
Layer 2 design-space conclusion is unreliable regardless of simulation
results.

Categories:
  [math]     monotonicity invariants the model must respect
  [contract] keys + types the sweep/plot scripts consume
  [edge]     pathological inputs do not crash and degrade sensibly
  [plot]     plot_dominance_breakdown renders synthetic data correctly

Usage:
  python3 scripts/test_layer2_unit.py
  echo $?      # 0 = all PASS, 1 = at least one FAIL
"""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if not spec or not spec.loader:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bound_mod = _load("compute_e2e_bound", SCRIPTS / "compute_e2e_bound.py")
sweep_mod = _load("run_design_space_sweep", SCRIPTS / "run_design_space_sweep.py")


def _fresh_params(**overrides) -> dict[str, float]:
    p = dict(bound_mod.DEFAULTS)
    p.update(overrides)
    return p


# --------------------------------------------------------------------- [math]


def test_default_bound_finite() -> tuple[bool, str]:
    out = bound_mod.compute_bound(_fresh_params())
    keys = ("D_bound", "R_cd", "T_gate", "T_cd", "delta_ov")
    bad = [k for k in keys if not math.isfinite(out[k])]
    return (not bad, f"non-finite: {bad}" if bad else
            f"D_bound={out['D_bound']:.2f}  R_cd={out['R_cd']:.3f}")


def test_lane_has_interior_minimum() -> tuple[bool, str]:
    """Layer 2 finding: D_bound is U-shaped in lane width. Too low is
    PHY-limited (T_sch dominates); too high inflates ready-gate overshoot
    (Δ_ov ∝ R_open). The minimum should sit in the interior — this is the
    paper claim that lane scaling has diminishing/negative returns past a
    sweet spot, not a monotone improvement. Test passes iff the minimum
    is *not* at either endpoint of the swept range."""
    bounds = []
    for lw in (0.5, 1.0, 2.0, 4.0, 8.0):
        b = bound_mod.compute_bound(_fresh_params(R_phy=lw, R_open=lw, R_rxfe=lw))
        bounds.append((lw, b["D_bound"]))
    finite = [(lw, d) for lw, d in bounds if math.isfinite(d)]
    if len(finite) < 3:
        return False, f"too few finite points: {bounds}"
    min_idx = min(range(len(finite)), key=lambda i: finite[i][1])
    interior = 0 < min_idx < len(finite) - 1
    desc = ", ".join(f"{lw}->{d:.1f}" for lw, d in bounds)
    return (interior,
            f"D_bound vs lane: {desc}  (min at lane={finite[min_idx][0]})")


def test_feedback_delay_increases_overshoot_and_gate() -> tuple[bool, str]:
    rows = []
    for fb in (0, 4, 8, 16, 32):
        b = bound_mod.compute_bound(_fresh_params(T_fb_down=fb, T_fb_up=fb))
        rows.append((fb, b["delta_ov"], b["T_gate"]))
    ov_mono = all(rows[i][1] <= rows[i + 1][1] + 1e-6 for i in range(len(rows) - 1))
    gt_mono = all(rows[i][2] <= rows[i + 1][2] + 1e-6 for i in range(len(rows) - 1))
    return (ov_mono and gt_mono,
            f"Δ_ov: {[round(r[1],2) for r in rows]}  T_gate: {[round(r[2],2) for r in rows]}")


def test_unpack_delay_increases_T_rel() -> tuple[bool, str]:
    rows = []
    for unp in (1, 2, 4, 8, 16):
        b = bound_mod.compute_bound(_fresh_params(R_unp=1.0 / unp, T_unp=1.0))
        rows.append((unp, b["T_rel"], b["R_cd"]))
    # R_rel = min(R_unp, R_reinj) — when R_unp dominates, larger unp → smaller R_cd.
    rel_mono = all(rows[i][1] <= rows[i + 1][1] + 1e-6 for i in range(len(rows) - 1))
    rcd_mono = all(rows[i][2] >= rows[i + 1][2] - 1e-6 for i in range(len(rows) - 1))
    return (rel_mono and rcd_mono,
            f"T_rel: {[round(r[1],2) for r in rows]}  R_cd: {[round(r[2],3) for r in rows]}")


def test_F_c_increases_theta_pkt() -> tuple[bool, str]:
    rows = []
    for f in (0, 1, 4, 16, 64):
        b = bound_mod.compute_bound(_fresh_params(F_c=f, T_fmt=1, eta_eff=1.0))
        rows.append((f, b["theta_pkt"]))
    mono = all(rows[i][1] <= rows[i + 1][1] + 1e-6 for i in range(len(rows) - 1))
    return (mono, f"theta_pkt: {[round(r[1],2) for r in rows]}")


def test_rho_hp_saturation_yields_inf() -> tuple[bool, str]:
    R_phy = 1.0
    safe = bound_mod.compute_bound(_fresh_params(R_phy=R_phy, rho_hp=0.4))
    saturated = bound_mod.compute_bound(_fresh_params(R_phy=R_phy, rho_hp=R_phy + 0.01))
    ok = math.isfinite(safe["D_bound"]) and math.isinf(saturated["D_bound"])
    return (ok, f"safe D_bound={safe['D_bound']:.1f}  saturated={'inf' if math.isinf(saturated['D_bound']) else saturated['D_bound']}")


# ----------------------------------------------------------------- [contract]


SWEEP_KEYS_CONSUMED = (
    "D_bound", "R_cd", "delta_ov", "T_gate",
    "source_noc_bound", "packetization_bound", "scheduler_bound",
    "link_rx_bound", "rxq_release_bound", "destination_noc_bound",
)


def test_compute_bound_returns_all_sweep_keys() -> tuple[bool, str]:
    out = bound_mod.compute_bound(_fresh_params())
    missing = [k for k in SWEEP_KEYS_CONSUMED if k not in out]
    return (not missing, f"missing: {missing}" if missing else
            f"all {len(SWEEP_KEYS_CONSUMED)} keys present")


def test_compute_bound_deterministic() -> tuple[bool, str]:
    p = _fresh_params()
    a = bound_mod.compute_bound(p)
    b = bound_mod.compute_bound(p)
    diff = [k for k in a if not (math.isnan(a[k]) and math.isnan(b[k])
                                  or a[k] == b[k])]
    return (not diff, f"non-deterministic keys: {diff}" if diff else "OK")


def test_noc_zero_load_latency_monotonic() -> tuple[bool, str]:
    seq = [bound_mod.noc_zero_load_latency(h) for h in (0, 1, 2, 4, 8)]
    mono = all(seq[i] <= seq[i + 1] for i in range(len(seq) - 1))
    return (mono, f"noc_zero_load_latency hops 0..8: {seq}")


def test_DEFAULTS_match_oncchip_ideal() -> tuple[bool, str]:
    """T_src and T_dest must be the deterministic helper output for the
    chiplet 4x2x2 layout's worst diagonal pair (5 hops each)."""
    expected = bound_mod.noc_zero_load_latency(5, 1, 1, 1)  # = 11
    p = bound_mod.DEFAULTS
    ok = p["T_src"] == expected and p["T_dest"] == expected
    return (ok,
            f"DEFAULTS T_src={p['T_src']} T_dest={p['T_dest']} expected={expected}")


# -------------------------------------------------------------------- [edge]


def test_zero_injection_finite_bound() -> tuple[bool, str]:
    out = bound_mod.compute_bound(_fresh_params(rho_inj=0.0, sigma_inj=0.0))
    return (math.isfinite(out["D_bound"]),
            f"D_bound at zero inj = {out['D_bound']:.2f}")


def test_eta_eff_clamped_below_one() -> tuple[bool, str]:
    out = bound_mod.compute_bound(_fresh_params(eta_eff=1e-12))
    finite = math.isfinite(out["D_bound"]) or math.isinf(out["D_bound"])
    return (finite, f"D_bound at eta_eff~0 = {out['D_bound']}")


def test_tagged_max_e2e_empty_dir() -> tuple[bool, str]:
    with tempfile.TemporaryDirectory() as td:
        result = sweep_mod.tagged_max_e2e(Path(td))
    return (result == -1, f"empty dir returned {result} (want -1)")


# -------------------------------------------------------------------- [plot]


_SYNTH_CSV = """family,label,D_sim,D_bound,T_src,T_pkt,T_sch,T_rxfe,T_rel,T_gate,T_dest,R_cd,delta_ov,tightness_ratio,trace_dir
A_phy,lane=0.5,180,200,11,5,18,1,4,90,11,0.5,8,0.9,/tmp
A_phy,lane=1.0,140,160,11,5,16,1,4,82,11,1.0,10,0.875,/tmp
A_phy,lane=2.0,110,128,11,5,12,1,4,72,11,2.0,12,0.86,/tmp
B_pack,F=0,150,170,11,1,18,1,4,82,11,1.0,8,0.88,/tmp
B_pack,F=4,160,182,11,5,18,1,4,82,11,1.0,8,0.88,/tmp
"""


def _render_synthetic(dst: Path) -> Path:
    csv_path = dst / "synth.csv"
    csv_path.write_text(_SYNTH_CSV)
    out = subprocess.run(
        [sys.executable, str(SCRIPTS / "plot_dominance_breakdown.py"),
         "--summary", str(csv_path), "--out-dir", str(dst)],
        check=False, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"plot failed: {out.stderr}")
    return dst


def test_plot_renders_two_families() -> tuple[bool, str]:
    with tempfile.TemporaryDirectory() as td:
        d = _render_synthetic(Path(td))
        figs = sorted(p.name for p in d.glob("fig_layer2_*.svg"))
    expected = ["fig_layer2_A_phy.svg", "fig_layer2_B_pack.svg"]
    ok = figs == expected
    return (ok, f"figs={figs}  expected={expected}")


def test_plot_includes_all_component_legends() -> tuple[bool, str]:
    with tempfile.TemporaryDirectory() as td:
        d = _render_synthetic(Path(td))
        svg = (d / "fig_layer2_A_phy.svg").read_text()
    needed = ("T_src", "T_pkt", "T_sch", "T_rxfe", "T_rel", "T_gate", "T_dest",
              "D_sim", "D_bound")
    missing = [t for t in needed if t not in svg]
    return (not missing, f"missing legends: {missing}" if missing else "all 9 labels present")


# -------------------------------------------------------------------- runner


TESTS = [
    ("[math]     default_bound_finite",                test_default_bound_finite),
    ("[math]     lane sweep is U-shaped (interior min)", test_lane_has_interior_minimum),
    ("[math]     fb↑ ⇒ Δ_ov↑ & T_gate↑",               test_feedback_delay_increases_overshoot_and_gate),
    ("[math]     unp↑ ⇒ T_rel↑ & R_cd↓",               test_unpack_delay_increases_T_rel),
    ("[math]     F_c↑ ⇒ θ_pkt↑",                       test_F_c_increases_theta_pkt),
    ("[math]     ρ_hp ≥ R_phy ⇒ D_bound = ∞",          test_rho_hp_saturation_yields_inf),
    ("[contract] compute_bound returns sweep keys",    test_compute_bound_returns_all_sweep_keys),
    ("[contract] compute_bound deterministic",         test_compute_bound_deterministic),
    ("[contract] noc_zero_load_latency monotonic",     test_noc_zero_load_latency_monotonic),
    ("[contract] DEFAULTS match on-chip ideal helper", test_DEFAULTS_match_oncchip_ideal),
    ("[edge]     zero injection finite",               test_zero_injection_finite_bound),
    ("[edge]     eta_eff~0 does not crash",            test_eta_eff_clamped_below_one),
    ("[edge]     empty trace dir → -1",                test_tagged_max_e2e_empty_dir),
    ("[plot]     two-family CSV renders 2 SVGs",       test_plot_renders_two_families),
    ("[plot]     all 9 legends present in SVG",        test_plot_includes_all_component_legends),
]


def main() -> None:
    results = []
    for label, fn in TESTS:
        try:
            ok, detail = fn()
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"EXCEPTION {type(e).__name__}: {e}"
        results.append((label, ok, detail))

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    for label, ok, detail in results:
        tag = "PASS" if ok else "FAIL"
        print(f"  {tag}  {label:<46s}  {detail}")
    print(f"\n{passed}/{total} tests passed.")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
