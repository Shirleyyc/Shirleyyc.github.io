#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LATEST_DIR="${ROOT_DIR}/testchiplet/latest_d2d_adapter_connectivity"
STDOUT_FILE="${LATEST_DIR}/results/d2d_adapter_connectivity_stdout.txt"
WATCH_FILE="${LATEST_DIR}/results/d2d_adapter_connectivity_watch.log"

echo "[validate_d2d_adapter] clean build"
make -C "${ROOT_DIR}/src" clean
make -C "${ROOT_DIR}/src" -j2

echo "[validate_d2d_adapter] run connectivity check"
"${ROOT_DIR}/testchiplet/scripts/run_d2d_adapter_connectivity.sh"

echo "[validate_d2d_adapter] outputs"
echo "  stdout: ${STDOUT_FILE}"
echo "  watch:  ${WATCH_FILE}"
