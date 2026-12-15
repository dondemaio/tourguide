#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for file in data/switzerland-latest.osm.pbf data/config.yaml; do
    if [ ! -f "$file" ] || [ ! -s "$file" ] || [ ! -r "$file" ]; then
        echo "Missing, empty or unreadable input: $file" >&2
        exit 1
    fi
done
if [ -e data/tourguide.db ] && { [ ! -f data/tourguide.db ] || [ ! -r data/tourguide.db ] || [ ! -w data/tourguide.db ]; }; then
    echo "Application database must be a readable and writable file" >&2
    exit 1
fi
test -w data || { echo "Application data directory is not writable" >&2; exit 1; }
mkdir -p docker/git-ignored/cache
test -w docker/git-ignored/cache || { echo "Application cache directory is not writable" >&2; exit 1; }
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml config --quiet
