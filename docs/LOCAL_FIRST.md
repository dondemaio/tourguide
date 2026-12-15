# Local-first infrastructure

Normal operation must not require internet access. External providers are explicit opt-in alternatives, never automatic fallbacks. Installation and deliberate data updates may require internet access.

## Initial audit

| Dependency | Observed implementation | Required action |
|---|---|---|
| Leaflet 1.9.4 | unpkg CDN in both HTML pages | Package assets in application image |
| MarkerCluster 1.5.3 | unpkg CDN in planner | Package assets in application image |
| Map tiles | Public OSM endpoint in planner | Local tile service and configurable endpoint |
| Geocoding | Nominatim defaults to public endpoint | Local Nominatim and explicit endpoint |
| Routing | OSRM or optional Google provider | Keep local OSRM baseline |
| Route rendering | OSRM or optional Google renderer | Keep local renderer baseline |
| Discovery (draft PR 23) | Public Overpass | Local Overpass before discovery merge |
| Solver and catalog | OR-Tools and SQLite | Retain local execution |

This is an initial audit, not a complete repository inventory. Inspect deployment configuration, all frontend assets and provider calls before declaring offline readiness.

## Acceptance criteria

- Provision services from a shared regional OSM extract, with independent persistent processed databases.
- Explicit initialization and update procedures; no automatic downloads at runtime.
- No public endpoint fallback.
- Verify planner, catalog, map, geocoding and discovery with external network access blocked.
- Document resource requirements, service health and recovery.
- Keep PR 23 draft until local discovery is available.


## Development deployment

Use the existing docker/tourguide.yml and docker/tourguide-dev.yml. Compose is development infrastructure, not a production deployment specification. Existing application data and configuration mounts remain unchanged.

Reuse the existing data/switzerland-latest.osm.pbf extract. Tiles, Nominatim and Overpass mount this file read-only; OSRM also mounts the extract read-only in its initialization service. No second download is needed. Do not overwrite existing processed data while services are running.

The existing development startup script now starts the OSRM and tile initialization services automatically. They fingerprint the shared extract and refuse to overwrite untracked or interrupted databases.

For existing successfully initialized data, stop the relevant runtime service, verify the database was created from the current extract, and adopt explicitly:

```sh
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml run --rm --no-deps -e TOURGUIDE_ADOPT_OSRM=1 osrm-init
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml run --rm --no-deps -e TOURGUIDE_ADOPT_TILES=1 tiles-init
```

For a deliberate rebuild, stop the service and move its processed directory to a backup location before restarting. Never remove completion markers alone to force a rebuild.

Nominatim and Overpass are configured to initialize from the local extract on first startup. Their image-specific import behavior still requires runtime verification.

All new persistent service storage is bind-mounted below docker/git-ignored. Docker volume pruning does not delete those directories. Do not delete them to troubleshoot startup without first backing up the data.

The existing data/config.yaml remains the application configuration. Set geocoder.nominatim.base_url to http://nominatim:8080 when using that backend. The default tile proxy targets http://tiles:80/tile/{z}/{x}/{y}.png. Discovery must use http://overpass/api/interpreter when PR 23 is integrated.

## Acceptance

Verify image availability, first import, restart without reimport, map tiles, uncached geocoding and routing. Block external access after provisioning and repeat. Verify discovery after PR 23 is integrated. The development network is not an enforced egress boundary; offline testing remains necessary. No public fallback is intended.

The image versions, import options and service readiness remain subject to real container validation. Kubernetes deployment is deliberately deferred.
