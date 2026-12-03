#!/bin/bash

set -eu -o pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
declare -r SCRIPT_DIR

export PYTHONPATH=src
source "${SCRIPT_DIR}/.venv/bin/activate"
cd "${SCRIPT_DIR}"
exec python -m uvicorn api:app --host 127.0.0.1 --port 8000
