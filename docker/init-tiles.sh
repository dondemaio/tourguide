#!/bin/sh
set -eu
source=${1:-/data/region.osm.pbf}
db=${2:-/data/database}
cache=${3:-/data/tiles}
marker="$db/.tourguide-source.sha256"
pending="$db/.tourguide-import-in-progress"
cache_marker="$cache/.tourguide-source.sha256"
test -s "$source" || { echo "Missing OSM extract: $source" >&2; exit 1; }
fingerprint=$(sha256sum "$source")
fingerprint=${fingerprint%% *}
verify_database() {
    test -f "$db/planet-import-complete" || { echo "Missing upstream tile import completion marker" >&2; exit 1; }
}
mkdir -p "$cache"
chown renderer: "$cache"
if [ -f "$cache_marker" ]; then
    test "$(cat "$cache_marker")" = "$fingerprint" || { echo "Tile cache source changed; move the tile cache before rebuilding." >&2; exit 1; }
fi
track_cache() {
    # Existing caches from older Tourguide versions are associated with the
    # already verified/adopted database without deleting the current tiles.
    if [ ! -f "$cache_marker" ]; then
        printf '%s\n' "$fingerprint" > "$cache_marker.tmp"
        mv "$cache_marker.tmp" "$cache_marker"
    fi
}
if [ -f "$marker" ]; then
    test "$(cat "$marker")" = "$fingerprint" || { echo "Tile source changed; explicitly rebuild the tile database." >&2; exit 1; }
    verify_database
    track_cache
    rm -f "$pending"
    exit 0
fi
if [ -f "$pending" ]; then
    echo "Previous tile import did not complete; inspect and restore or move the database before retrying." >&2
    exit 1
fi
if [ -n "$(ls -A "$db")" ]; then
    test "${TOURGUIDE_ADOPT_TILES:-0}" = 1 || { echo "Existing untracked tile database; verify it and explicitly adopt with TOURGUIDE_ADOPT_TILES=1." >&2; exit 1; }
else
    test -z "$(ls -A "$cache")" || { echo "Existing tile cache without a database; move the tile cache before importing." >&2; exit 1; }
    touch "$pending"
    /run.sh import
fi
verify_database
printf '%s\n' "$fingerprint" > "$marker.tmp"
mv "$marker.tmp" "$marker"
track_cache
rm -f "$pending"
