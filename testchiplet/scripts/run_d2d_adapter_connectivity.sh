#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEST_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
CFG_FILE="${TEST_ROOT}/configs/verify_d2d_adapter_connectivity_4chiplet.cfg"
RUN_ROOT="${TEST_ROOT}/runs/d2d_adapter_connectivity"
RUN_ID="$(date +%Y%m%d-%H%M%S)"
RUN_DIR="${RUN_ROOT}/${RUN_ID}"
CONFIG_DIR="${RUN_DIR}/config"
RESULTS_DIR="${RUN_DIR}/results"
LATEST_DIR="${TEST_ROOT}/latest_d2d_adapter_connectivity"
STDOUT_FILE="${RESULTS_DIR}/d2d_adapter_connectivity_stdout.txt"
WATCH_FILE="${RESULTS_DIR}/d2d_adapter_connectivity_watch.log"
CFG_SNAPSHOT="${CONFIG_DIR}/verify_d2d_adapter_connectivity_4chiplet.cfg"
TEMP_WATCH_FILE="${TEST_ROOT}/configs/d2d_adapter_watch.log"

mkdir -p "${CONFIG_DIR}" "${RESULTS_DIR}"
cp "${CFG_FILE}" "${CFG_SNAPSHOT}"
rm -f "${TEMP_WATCH_FILE}"

pushd "${TEST_ROOT}/configs" >/dev/null
set +e
../../src/booksim "$(basename "${CFG_FILE}")" >"${STDOUT_FILE}" 2>&1
status=$?
set -e
popd >/dev/null

if [[ ${status} -ne 0 && ${status} -ne 255 ]]; then
  echo "BookSim run failed with exit code ${status}."
  echo "See ${STDOUT_FILE}"
  exit ${status}
fi

if [[ ! -f "${TEMP_WATCH_FILE}" ]]; then
  echo "Expected watch log was not generated: ${TEMP_WATCH_FILE}"
  exit 1
fi

mv "${TEMP_WATCH_FILE}" "${WATCH_FILE}"

rm -f "${LATEST_DIR}"
ln -s "${RUN_DIR}" "${LATEST_DIR}"

echo "D2D adapter connectivity test completed."
echo "Run dir: ${RUN_DIR}"
echo "Config dir: ${CONFIG_DIR}"
echo "Results dir: ${RESULTS_DIR}"
echo "Config snapshot: ${CFG_SNAPSHOT}"
echo "Stdout: ${STDOUT_FILE}"
echo "Watch log: ${WATCH_FILE}"
echo "Latest symlink: ${LATEST_DIR}"
exit 0
