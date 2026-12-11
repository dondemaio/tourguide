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
