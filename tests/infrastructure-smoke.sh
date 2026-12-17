#!/bin/bash
# Destructive only in a disposable CI checkout.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "${CI:-}" == true ]] || { echo "Run in a disposable CI checkout only" >&2; exit 1; }
export TOURGUIDE_UID="$(id -u)" TOURGUIDE_GID="$(id -g)"
export TOURGUIDE_OSRM_HEALTH_COORDINATES="7.425,43.738"
export TOURGUIDE_TILE_HEALTH_PATH="12/2132/1493.png"
export TOURGUIDE_IMPORT_GRACE_PERIOD="5m"
compose=(docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml)
offline=("${compose[@]}" -f tests/compose-offline.yml)
rm -rf data docker/git-ignored
mkdir -p data docker/git-ignored/cache
curl --fail --location --retry 3 --output data/switzerland-latest.osm.pbf \
    https://download.geofabrik.de/europe/monaco-latest.osm.pbf
cat > data/config.yaml <<'YAML'
geocoder:
  backend: nominatim
  nominatim:
    delay: 0
cost_provider:
  backend: osrm
  osrm:
    base_url: http://osrm:5000
route_renderer:
  backend: geojson
solver:
  time_limit_seconds: 5
cache:
  enabled: false
map:
  pre_render:
    enabled: true
    max_zoom: 15
    threads: 2
    min_free_gib: 1
YAML
"${compose[@]}" build tourguide
"${compose[@]}" run --rm --no-deps --entrypoint python tourguide -c '
from application import Application
app = Application.from_files("config.yaml", "data/destinations.yaml", "data/waypoints.yaml")
app.repository.add({"id": "existing", "name": "Existing destination", "location": "7.425,43.738", "opening_hours": [{"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], "times": ["00:00-24:00"]}]})
'
test -s data/tourguide.db
test "$(find data -maxdepth 1 -type f | wc -l)" -eq 3
timeout 30m bash docker/compose-up-build.sh
curl --fail --silent --show-error http://127.0.0.1:8000/api/health
wait_for_pre_render() {
    local logs
    for ((i=0; i<120; i++)); do
        logs=$("$@" logs --no-color tiles)
        if grep -Fq "Tile pre-render complete through zoom 15" <<< "$logs"; then
            return
        fi
        if grep -Fq "Tile pre-render stopped:" <<< "$logs"; then
            printf '%s\n' "$logs" >&2
            return 1
        fi
        sleep 5
    done
    echo "Timed out waiting for Monaco tile pre-rendering" >&2
    return 1
}
wait_for_pre_render "${compose[@]}"
"${compose[@]}" exec -T tourguide python - < tests/infrastructure_probe.py
markers=(
    docker/git-ignored/osrm/.tourguide-source.sha256
    docker/git-ignored/tiles/database/.tourguide-source.sha256
    docker/git-ignored/tiles/cache/.tourguide-source.sha256
    docker/git-ignored/nominatim-state/source.sha256
    docker/git-ignored/overpass-state/source.sha256
)
fingerprint=$(sha256sum data/switzerland-latest.osm.pbf | cut -d ' ' -f1)
for marker in "${markers[@]}"; do
    test "$(cat "$marker")" = "$fingerprint"
done
before=$(stat -c '%n %i %Y %Z' "${markers[@]}")
tile_snapshot() {
    find docker/git-ignored/tiles/cache/default -name '*.meta' -printf '%P %s %T@\n' | sort
}
tiles_before=$(tile_snapshot)
test -n "$tiles_before"
test -n "$(find docker/git-ignored/tiles/cache/default/15 -name '*.meta' -print -quit)"
# Recreate all containers on an internal Docker network with no external route.
"${compose[@]}" down
"${offline[@]}" up --no-build --pull never --wait --wait-timeout 600
wait_for_pre_render "${offline[@]}"
test "$tiles_before" = "$(tile_snapshot)"
"${offline[@]}" exec -T tourguide python - --offline < tests/infrastructure_probe.py
test "$before" = "$(stat -c '%n %i %Y %Z' "${markers[@]}")"
"${offline[@]}" down
# Every initializer must reject a changed source without touching the databases.
printf 'changed' >> data/switzerland-latest.osm.pbf
for service in osrm-init tiles-init nominatim-source overpass-source; do
    if "${compose[@]}" run --rm --no-deps "$service"; then
        echo "Initializer accepted a mismatched source: $service" >&2
        exit 1
    fi
done
truncate -s -7 data/switzerland-latest.osm.pbf
test "$before" = "$(stat -c '%n %i %Y %Z' "${markers[@]}")"
test "$(sha256sum data/switzerland-latest.osm.pbf | cut -d ' ' -f1)" = "$fingerprint"
