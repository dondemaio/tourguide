#!/bin/sh
set -eu
source=/data/region.osm.pbf
db=/data/database
marker="$db/.tourguide-source.sha256"
pending="$db/.tourguide-import-in-progress"
test -s "$source" || { echo "Missing OSM extract: $source" >&2; exit 1; }
fingerprint=$(sha256sum "$source" | cut -d ' ' -f 1)
if [ -f "$pending" ]; then
    echo "Previous tile import did not complete; inspect and restore or move the database before retrying." >&2
    exit 1
fi
if [ -f "$marker" ]; then
    test "$(cat "$marker")" = "$fingerprint" || { echo "Tile source changed; explicitly rebuild the tile database." >&2; exit 1; }
    exit 0
fi
if [ -n "$(ls -A "$db")" ]; then
    if [ "${TOURGUIDE_ADOPT_TILES:-0}" = 1 ]; then
        echo "Adopting existing tile database; operator confirms successful import from this extract."
    else
        echo "Existing untracked tile database; verify it and explicitly adopt with TOURGUIDE_ADOPT_TILES=1." >&2
        exit 1
    fi
else
    touch "$pending"
    /run.sh import
    rm -f "$pending"
fi
printf '%s\n' "$fingerprint" > "$marker.tmp"
mv "$marker.tmp" "$marker"
