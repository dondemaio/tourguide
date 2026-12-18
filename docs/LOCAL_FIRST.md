# Local-first infrastructure

Normal operation is designed to work without internet access. External providers are explicit opt-in alternatives, never automatic fallbacks. Installation, auxiliary cartographic data provisioning and deliberate data updates may require internet access.

## Runtime dependency inventory

| Capability | Local implementation |
|---|---|
| Browser map and clustering | Leaflet 1.9.4 and MarkerCluster 1.5.3, packaged in the application image |
| API documentation | Local Swagger UI and ReDoc assets |
| Map tiles | Application tile proxy and local OpenStreetMap tile server |
| Geocoding | Local Nominatim |
| Travel costs and route geometry | Local OSRM |
| Discovery infrastructure | Local Overpass, including destination discovery |
| Solver and catalog | OR-Tools and SQLite |

Google cost/rendering, Google Maps links, public geocoding and alternative tile endpoints remain deliberate configuration choices. They are not required by the local setup. Attribution links and destination website links are not automatically fetched by the application.

## Clean development startup

Prerequisites: Docker Engine with Compose v2 supporting `up --wait`, Bash, flock (util-linux), a writable checkout, and sufficient disk space and RAM. First provisioning needs network access to obtain container images, build dependencies and auxiliary cartographic datasets (the tile image downloads those during import). It does not download another regional OSM extract.

Retain these files:

- `data/switzerland-latest.osm.pbf` (nonempty, readable regional extract)
- `data/config.yaml` (existing application configuration)
- `data/tourguide.db` (existing writable application database; if absent, SQLite creates one)

Run from the repository root:

```sh
bash docker/compose-up-build.sh
```

This validates inputs and Compose configuration, builds images, starts four independent imports from the same read-only OSM extract as needed, waits for all provider health checks, then waits for application readiness. Open http://127.0.0.1:8000 once startup succeeds, or access the web UI at `http://<host-ip>:8000` from another device on the network. The web UI and application API are published on all host interfaces by default; restrict access to trusted networks using the host firewall. OSRM remains bound to localhost and the other provider services are not published. First imports are resource-intensive; do not interrupt them merely because the application port is not open yet. The helper scripts are invoked automatically via a shell and need not be run separately.

The OSRM and tile initialization containers exit successfully after importing. Nominatim and Overpass perform their own imports in their runtime containers. The source-check containers exit successfully after checking the fingerprints. These exited initialization containers are expected.

## Native application development

Docker Compose is the recommended way to initialize and operate the complete
local infrastructure. For direct Uvicorn startup outside the application
container, follow the [native development instructions](../WEB.md#native-development-without-the-application-container).
Run `npm run provision-assets` once before starting the application. The
same pinned asset provisioning script is used by the Docker build.
Native assets live in `src/web/vendor/` by default; to use a different
directory, pass it to `npm run provision-assets -- /path/to/vendor` and set
`TOURGUIDE_VENDOR_DIR` to that directory when starting Uvicorn.
Provisioning requires npm package access, but serving these assets requires
no internet connection. Configure provider URLs reachable from the native
application; this mode does not start the map provider containers.

## Local configuration

Existing configuration is not silently rewritten. For a fully local setup, ensure these settings select the local services; merge them into the existing configuration rather than replacing unrelated settings.

```yaml
geocoder:
  backend: nominatim
  nominatim:
    base_url: http://nominatim:8080
    delay: 0
cost_provider:
  backend: osrm
  osrm:
    base_url: http://osrm:5000
route_renderer:
  backend: geojson
map:
  tile_url: /tiles/{z}/{x}/{y}.png
  tile_upstream: http://tiles:80/tile/{z}/{x}/{y}.png
  max_zoom: 19
  pre_render:
    enabled: true
    max_zoom: 16
    threads: 4
    min_free_gib: 5
```

Keep the existing solver settings. Explicit public provider URLs, if present, remain explicit opt-ins. Destination discovery defaults to `http://overpass/api/interpreter`; explicitly configure `discovery.endpoint` only when a different endpoint is required. No public fallback is used.

## Pre-rendering map tiles

The tile server normally generates missing PNG tiles on demand. A cold cache
can therefore be visibly slow while zooming or panning. The tile container
automatically starts a background cache warmer after the native renderer becomes
available. Application readiness does **not** wait for the warmer to finish.

The defaults above also apply when an existing configuration omits
`map.pre_render`. This setting is independent of the frontend's `map.max_zoom`:
higher zoom levels remain available on demand up to the frontend limit.
Set `enabled: false` to disable warming (for example when using another
tile provider). Restart the tiles service after configuration changes.

The warmer reads the bounds from the existing PBF header, falling back to a
node scan if the header omits them. It processes only the corresponding
Web Mercator metatiles, lowest zoom first, using the tile server's native
`render_list` bulk renderer and no outside network access. The bounding
rectangles can include some neighbouring territory. Existing current metatiles
are reused, including those rendered during ordinary map use. There is no
separate progress database: interruption, restart, or a missing cached
metatile is handled by checking the cache itself. Rendering does not modify
the original PBF or the provider databases.

`threads` (1–32, default 4) limits parallel bulk requests; the server's
own renderer thread count is a separate cap. The worker checks available
space on the cache filesystem before each small batch of missing metatiles
and stops if less than `min_free_gib` (1–1024, default 5) remains.
This is a reserve check, not a hard disk quota: rendering and other services
can still consume space after a check. Reduce the zoom or thread count if
warming interferes with interactive use. `max_zoom` accepts 0–19.
Every additional zoom level approximately quadruples the area tile count;
for a Switzerland-sized bounding box, zoom 16 may consume many GB and take
hours, while zoom 17+ can be significantly more expensive. Measure on the
target host before increasing the limit.

Monitor progress (the native renderer may also emit its own logs):

```sh
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml logs -f tiles
sudo du -sh docker/git-ignored/tiles/cache
```

Each completed zoom logs the number of metatiles checked and newly filled;
`Tile pre-render complete through zoom 16` indicates the target was reached.
If warming stops due to low disk space, configuration or rendering errors,
ordinary on-demand rendering remains available. Correct the problem and
restart only the tiles service to resume. Re-running the normal startup
helper also starts warming after a container recreation:

```sh
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml restart tiles
```

Upgrading an already initialized installation associates its existing cache
with the verified tile database without another import. The cache records
the regional source fingerprint; inconsistent or orphaned cache data is
rejected rather than silently served. When deliberately changing the extract,
move **both** the tile database and cache as documented below.

## Storage, health and recovery

Generated service data is not part of the build context or Git. All processed databases are persisted under `docker/git-ignored`:

| Service | Persistent directories |
|---|---|
| OSRM | osrm |
| Tiles | tiles/database, tiles/cache |
| Nominatim | nominatim, nominatim-state |
| Overpass | overpass, overpass-state |
| Application provider cache | cache |

These are independent of `data/tourguide.db`. Do not remove the application database when rebuilding OSM data. Docker volume pruning does not remove bind-mounted data.

Allow substantial free disk space beyond the extract itself: OSRM temporarily copies the PBF, Overpass converts it to compressed XML, and both PostgreSQL services create spatial indexes. Peak disk and RAM depend on extract size and import concurrency. The Monaco integration test is not a benchmark for Switzerland. Monitor `df -h`, `docker stats` and the import logs; if memory is insufficient, provision imports separately using Compose and then run the normal startup script. No exact Switzerland resource requirement has yet been measured.

For diagnostics:

```sh
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml ps -a
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml logs -f osrm-init tiles-init nominatim overpass
```

A normal restart reuses matching fingerprints. A changed extract, missing completion marker, or incomplete database causes initialization to fail instead of silently overwriting data.

To recover from an interrupted import or deliberately replace an extract, stop the stack and move the affected processed directories (including associated state directories and tile cache) to a backup location outside `docker/git-ignored`. Do not remove just fingerprint files. Restart with the desired extract and the original application files. For a changed extract, rebuild all four providers together to avoid inconsistent regional versions.

Existing OSRM and tile imports may be explicitly adopted after verifying that their artifacts came from the current extract. Stop the stack first:

```sh
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml run --rm --no-deps -e TOURGUIDE_ADOPT_OSRM=1 osrm-init
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml run --rm --no-deps -e TOURGUIDE_ADOPT_TILES=1 tiles-init
```

Nominatim and Overpass untracked or incomplete databases must be backed up and rebuilt; no implicit adoption is supported.

## Automated acceptance

GitHub Actions also provisions the same assets for a direct native Uvicorn startup and requests the Web UI and documentation assets, including verifying Leaflet integrity hashes. GitHub Actions includes an infrastructure-smoke job using a disposable Monaco extract and an existing seeded SQLite database. It executes the actual startup helper, probes the application and all local providers, recreates services with an internal network and checks unchanged import markers, and verifies changed-extract rejection. The smoke test also waits for the native tile cache warmer and verifies that its cached metatiles are unchanged during the offline restart. Target-host Switzerland pre-rendering time and cache size still need measurement. The standard development network is not an enforced egress boundary; the CI offline override is used to demonstrate that local providers do not require an external route after provisioning.

Kubernetes deployment remains outside the local Compose setup.
