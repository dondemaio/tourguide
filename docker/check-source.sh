#!/bin/sh
set -eu
source=/source/region.osm.pbf
state=/state
test -s "$source" || { echo "Missing source extract" >&2; exit 1; }
fingerprint=$(sha256sum "$source" | cut -d ' ' -f 1)
if [ -f "$state/source.sha256" ]; then
    test "$(cat "$state/source.sha256")" = "$fingerprint" || { echo "Source changed; rebuild explicitly" >&2; exit 1; }
elif [ -f "$state/pending.sha256" ]; then
    test "$(cat "$state/pending.sha256")" = "$fingerprint" || { echo "Interrupted import with different source; inspect database" >&2; exit 1; }
else
    printf '%s\n' "$fingerprint" > "$state/pending.sha256"
fi
