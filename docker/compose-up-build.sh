#!/bin/bash

SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
declare -r SCRIPT_DIR

cd "${SCRIPT_DIR}/../" || exit 123

export TOURGUIDE_UID="$(id -u)"
export TOURGUIDE_GID="$(id -g)"
mkdir -p "${SCRIPT_DIR}/git-ignored/cache" || exit 1

docker compose -f "${SCRIPT_DIR}/tourguide.yml" -f "${SCRIPT_DIR}/tourguide-dev.yml" up --build -d
