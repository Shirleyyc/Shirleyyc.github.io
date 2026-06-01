#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEST_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

bash "${SCRIPT_DIR}/run_baseline_monolithic_fixedpair.sh"
bash "${SCRIPT_DIR}/run_baseline_chiplet_fixedpair.sh"

MONO_DIR="$(readlink -f "${TEST_ROOT}/latest_baseline_monolithic_fixedpair")"
CHIPLET_DIR="$(readlink -f "${TEST_ROOT}/latest_baseline_chiplet_fixedpair")"
OUT_DIR="${TEST_ROOT}/runs/baseline_comparison/$(date +%Y%m%d-%H%M%S)"
PLOTS_DIR="${OUT_DIR}/plots"
SUMMARY_DIR="${OUT_DIR}/summary"
LATEST_DIR="${TEST_ROOT}/latest_baseline_comparison"

mkdir -p "${PLOTS_DIR}" "${SUMMARY_DIR}"

python3 "${SCRIPT_DIR}/plot_baseline_comparison.py" \
  "${MONO_DIR}/summary/metrics.csv" \
  "${CHIPLET_DIR}/summary/metrics.csv" \
  "${PLOTS_DIR}"

cp "${MONO_DIR}/summary/metrics.csv" "${SUMMARY_DIR}/monolithic_metrics.csv"
cp "${CHIPLET_DIR}/summary/metrics.csv" "${SUMMARY_DIR}/chiplet_metrics.csv"

python3 "${SCRIPT_DIR}/summarize_baseline_comparison.py" \
  "${MONO_DIR}/summary/metrics.csv" \
  "${CHIPLET_DIR}/summary/metrics.csv" \
  "${SUMMARY_DIR}/comparison_summary.md" \
  "${SUMMARY_DIR}/comparison_table.csv"

rm -f "${LATEST_DIR}"
ln -s "${OUT_DIR}" "${LATEST_DIR}"

echo "Baseline comparison completed."
echo "Monolithic run: ${MONO_DIR}"
echo "Chiplet run: ${CHIPLET_DIR}"
echo "Comparison dir: ${OUT_DIR}"
echo "Plots dir: ${PLOTS_DIR}"
echo "Latest symlink: ${LATEST_DIR}"
