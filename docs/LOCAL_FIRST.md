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


## Local deployment (candidate configuration)

Use `docker/compose.local.yaml` and `docker/config.local.yaml`. The stack uses an internal Docker network; only the application port is published to localhost. The configuration is not yet validated against a live deployment.

1. Obtain a regional OSM PBF extract (for Switzerland, Geofabrik's Switzerland extract) and save it as `data/osm/region.osm.pbf`. Record the extract date and checksum. Do not replace a live dataset during service operation.
2. Build the application and pull service images while connected:
   ```sh
   docker compose -f docker/compose.local.yaml --profile init pull --ignore-buildable
   docker compose -f docker/compose.local.yaml build
   ```
3. Initialize routing and raster tiles:
   ```sh
   docker compose -f docker/compose.local.yaml run --rm osrm-init
   docker compose -f docker/compose.local.yaml run --rm tiles-init
   ```
4. Start runtime services with `docker compose -f docker/compose.local.yaml up -d`. Nominatim and Overpass initialize their databases from the same local extract. Monitor logs; initialization can take considerable time and disk space.
5. Open the planner at localhost port 8000. Verify map tiles, address lookup, route calculation and destination management. Discovery remains on PR 23 and must consume the configured local endpoint when rebased.

### Updates

Stop the stack and back up the application database and service volumes. Use a new Compose project name to build a replacement set of geographical volumes from a new extract, without deleting the previous volumes. Do not use down -v against a deployment containing data you need. Switch only after acceptance tests pass. No replication or automatic external downloads are intended.

### Offline acceptance

After provisioning, disconnect external network access while retaining localhost and Docker networking. Verify both pages load all scripts, styles and marker images; pan and zoom; resolve an uncached address; calculate a route; restart services and repeat. Inspect browser network requests and service logs for external requests. Verify discovery after PR 23 is rebased. A successful mocked unit test is not a substitute for this procedure.

### Outstanding validation

Confirm upstream image tags, import entrypoints, local file support, database paths, startup behavior, health checks and tile coverage with real containers. In particular, the Overpass image must accept a local extract without downloading or enabling replication. The candidate stack must not be treated as production-ready until these checks pass.
