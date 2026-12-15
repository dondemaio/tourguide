#!/bin/sh
set -eu
source=/data/region.osm.pbf
db=/data/database
marker="$db/.tourguide-source.sha256"
pending="$db/.tourguide-import-in-progress"
test -s "$source" || { echo "Missing OSM extract: $source" >&2; exit 1; }
fingerprint=$(sha256sum "$source")
fingerprint=${fingerprint%% *}
verify_database() {
    test -f "$db/planet-import-complete" || { echo "Missing upstream tile import completion marker" >&2; exit 1; }
}
mkdir -p /data/tiles
chown renderer: /data/tiles
if [ -f "$marker" ]; then
    test "$(cat "$marker")" = "$fingerprint" || { echo "Tile source changed; explicitly rebuild the tile database." >&2; exit 1; }
    verify_database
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
    touch "$pending"
    /run.sh import
fi
verify_database
printf '%s\n' "$fingerprint" > "$marker.tmp"
mv "$marker.tmp" "$marker"
rm -f "$pending"
