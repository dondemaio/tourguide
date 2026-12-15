#!/bin/sh
set -eu
source=/source/region.osm.pbf
state=/state
complete=${IMPORT_COMPLETE:?Missing upstream completion marker path}
test -s "$source" || { echo "Missing source extract" >&2; exit 1; }
fingerprint=$(sha256sum "$source")
fingerprint=${fingerprint%% *}
if [ -f "$state/source.sha256" ]; then
    test "$(cat "$state/source.sha256")" = "$fingerprint" || { echo "Source changed; rebuild explicitly" >&2; exit 1; }
    test -f "$complete" || { echo "Database completion marker missing; inspect data" >&2; exit 1; }
    exit 0
fi
if [ -f "$state/pending.sha256" ]; then
    test "$(cat "$state/pending.sha256")" = "$fingerprint" || { echo "Interrupted import with different source; inspect database" >&2; exit 1; }
    if [ -f "$complete" ]; then
        # The health probe will finalize the fingerprint after checking the service.
        exit 0
    fi
elif [ -n "$(ls -A /database)" ]; then
    echo "Untracked database; move it to a backup location before importing" >&2
    exit 1
fi
test -z "$(ls -A /database)" || { echo "Interrupted import; inspect database before restarting" >&2; exit 1; }
printf '%s\n' "$fingerprint" > "$state/pending.tmp"
mv "$state/pending.tmp" "$state/pending.sha256"
