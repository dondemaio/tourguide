#!/bin/sh
set -eu
source=/source/switzerland-latest.osm.pbf
base=/data/switzerland-latest
marker=/data/.tourguide-source.sha256
pending=/data/.tourguide-import-in-progress
test -s "$source" || { echo "Missing OSM extract: $source" >&2; exit 1; }
fingerprint=$(sha256sum "$source" | cut -d ' ' -f 1)
test ! -e "$pending" || { echo "Interrupted OSRM initialization; inspect data before retrying" >&2; exit 1; }
if [ -f "$marker" ]; then
    test "$(cat "$marker")" = "$fingerprint" || { echo "OSRM source changed; explicit rebuild required" >&2; exit 1; }
    test -s "$base.osrm.partition" && test -s "$base.osrm.cells"
    exit
fi
if [ -e "$base.osrm.partition" ]; then
    test "${TOURGUIDE_ADOPT_OSRM:-0}" = 1 || { echo "Verify existing OSRM graph and explicitly adopt with TOURGUIDE_ADOPT_OSRM=1" >&2; exit 1; }
    test -s "$base.osrm.cells"
else
    touch "$pending"
    cp "$source" "$base.osm.pbf"
    osrm-extract -p /opt/car.lua "$base.osm.pbf"
    osrm-partition "$base.osrm"
    osrm-customize "$base.osrm"
    rm "$base.osm.pbf"
fi
printf '%s\n' "$fingerprint" > "$marker.tmp"
mv "$marker.tmp" "$marker"
rm -f "$pending"
