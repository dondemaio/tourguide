#!/bin/sh
set -eu
source=/source/switzerland-latest.osm.pbf
base=/data/switzerland-latest
marker=/data/.tourguide-source.sha256
pending=/data/.tourguide-import-in-progress
test -s "$source" || { echo "Missing OSM extract: $source" >&2; exit 1; }
fingerprint=$(sha256sum "$source")
fingerprint=${fingerprint%% *}
verify_graph() {
    for suffix in partition cells cell_metrics mldgr; do
        test -s "$base.osrm.$suffix" || { echo "Incomplete OSRM graph: $suffix" >&2; exit 1; }
    done
}
if [ -f "$marker" ]; then
    test "$(cat "$marker")" = "$fingerprint" || { echo "OSRM source changed; explicit rebuild required" >&2; exit 1; }
    verify_graph
    rm -f "$pending"
    exit 0
fi
test ! -e "$pending" || { echo "Interrupted OSRM initialization; inspect data before retrying" >&2; exit 1; }
if [ -n "$(ls -A /data)" ]; then
    test "${TOURGUIDE_ADOPT_OSRM:-0}" = 1 || { echo "Verify existing OSRM graph and explicitly adopt with TOURGUIDE_ADOPT_OSRM=1" >&2; exit 1; }
    verify_graph
else
    touch "$pending"
    cp "$source" "$base.osm.pbf"
    osrm-extract -p /opt/car.lua "$base.osm.pbf"
    osrm-partition "$base.osrm"
    osrm-customize "$base.osrm"
    verify_graph
    rm "$base.osm.pbf"
fi
printf '%s\n' "$fingerprint" > "$marker.tmp"
mv "$marker.tmp" "$marker"
rm -f "$pending"
