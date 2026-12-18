#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
declare -r SCRIPT_DIR

cd "${SCRIPT_DIR}/../"

export TOURGUIDE_UID="$(id -u)"
export TOURGUIDE_GID="$(id -g)"

# Serialize startup requests for this checkout, including first-time imports.
mkdir -p "${SCRIPT_DIR}/git-ignored"
exec 9>"${SCRIPT_DIR}/git-ignored/startup.lock"
flock -n 9 || { echo "Another Tourguide startup is in progress" >&2; exit 1; }

sh "${SCRIPT_DIR}/verify-inputs.sh"
docker compose -f "${SCRIPT_DIR}/tourguide.yml" -f "${SCRIPT_DIR}/tourguide-dev.yml" up --build --wait
