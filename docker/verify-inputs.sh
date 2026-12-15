#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for file in data/switzerland-latest.osm.pbf data/config.yaml; do
    if [ ! -f "$file" ] || [ ! -s "$file" ] || [ ! -r "$file" ]; then
        echo "Missing, empty or unreadable input: $file" >&2
        exit 1
    fi
done
if [ -e data/tourguide.db ] && [ ! -w data/tourguide.db ]; then
    echo "Application database is not writable" >&2
    exit 1
fi
mkdir -p docker/git-ignored/cache
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml config --quiet
