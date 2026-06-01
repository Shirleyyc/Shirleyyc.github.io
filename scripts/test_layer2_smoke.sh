#!/usr/bin/env bash
# Layer 2 end-to-end smoke test.
#
# Exercises the full pipeline (booksim run -> sweep CSV -> figure) on the
# smallest meaningful subset (single family, single config). Goal: catch
# integration breakage that the pure-Python unit tests cannot see, while
# staying under ~2 minutes total.
#
# Usage:
#   bash scripts/test_layer2_smoke.sh [out_dir]
# Exit codes:
#   0  all stages passed
#   1  unit tests failed (no booksim invoked)
#   2  booksim build failed
#   3  sweep run failed
#   4  plot rendering failed or expected outputs missing

set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT="${1:-/tmp/ucie_layer2_smoke}"

echo "== Layer 2 smoke test =="
echo "repo: $REPO"
echo "out:  $OUT"
mkdir -p "$OUT"

echo
echo "[1/5] unit tests (pure Python)"
if ! python3 "$SCRIPT_DIR/test_layer2_unit.py"; then
    echo "FAIL: unit tests"
    exit 1
fi

echo
echo "[2/5] booksim build (incremental)"
if ! make -C "$REPO/src" -j2 >"$OUT/build.log" 2>&1; then
    echo "FAIL: build (see $OUT/build.log)"
    tail -20 "$OUT/build.log"
    exit 2
fi
echo "build OK"

echo
echo "[3/5] preflight: on-chip ideal assumption"
if ! python3 "$SCRIPT_DIR/verify_oncchip_ideal.py" \
        --repo "$REPO" --out-root "$OUT/ideal" >"$OUT/ideal.log" 2>&1; then
    echo "WARN: on-chip ideal verification did not pass — continuing smoke,"
    echo "      but Layer 2 results will not be trustworthy until this is fixed."
    tail -8 "$OUT/ideal.log"
fi

echo
echo "[4/5] design-space sweep (family A_phy only, 6 lane points)"
if ! python3 "$SCRIPT_DIR/run_design_space_sweep.py" \
        --repo "$REPO" --out-root "$OUT/sweep" \
        --families A_phy >"$OUT/sweep.log" 2>&1; then
    echo "FAIL: sweep (see $OUT/sweep.log)"
    tail -20 "$OUT/sweep.log"
    exit 3
fi
SUMMARY="$OUT/sweep/design_space_summary.csv"
if [ ! -s "$SUMMARY" ]; then
    echo "FAIL: $SUMMARY missing or empty"
    exit 3
fi
ROWS=$(($(wc -l <"$SUMMARY") - 1))
echo "sweep rows: $ROWS"
echo "first lines:"
head -2 "$SUMMARY"

echo
echo "[5/5] plot dominance breakdown"
if ! python3 "$SCRIPT_DIR/plot_dominance_breakdown.py" \
        --summary "$SUMMARY" --out-dir "$OUT/sweep" >"$OUT/plot.log" 2>&1; then
    echo "FAIL: plot (see $OUT/plot.log)"
    tail -10 "$OUT/plot.log"
    exit 4
fi
FIG="$OUT/sweep/fig_layer2_A_phy.svg"
if [ ! -s "$FIG" ]; then
    echo "FAIL: figure not produced: $FIG"
    exit 4
fi

echo
echo "----- summary -----"
echo "PASS unit tests"
echo "PASS booksim build"
echo "PASS sweep ($ROWS rows in $SUMMARY)"
echo "PASS plot     ($FIG)"
echo
echo "Inspect:"
echo "  cat $SUMMARY"
echo "  xdg-open $FIG"
