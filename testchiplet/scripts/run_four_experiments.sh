#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"

make -C "${ROOT_DIR}/src" -j1
python3 "${SCRIPT_DIR}/run_four_experiments.py"
