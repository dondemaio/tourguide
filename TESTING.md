# Testing

From the repository root, using Python 3.11 in a virtual environment:

```sh
python -m pip install -r requirements-dev.txt
python -m pytest
```

The baseline suite uses synthetic matrices and mocked HTTP responses. No map data, credentials, running OSRM instance or external network requests are needed during tests. Dependency installation requires package access. GitHub Actions runs the same suite on pull requests to and pushes to develop. Separate Docker jobs verify application packaging and local infrastructure integration.

These tests cover existing supported behavior, not all desired constraints. Mandatory disjunction enforcement, unreachable legs and input validation are addressed in PR #4; opening-hours exceptions, clipping and timezone semantics in PR #5. Add regression tests with those fixes rather than treating current defects as expected behavior.

## Frontend regression tests

With Node.js 22 installed, run from the repository root:

```sh
npm ci --ignore-scripts --no-audit --no-fund
node --check src/web/app.js
node --check src/web/destinations.js
node --test tests/*.test.cjs
```

CI runs these checks alongside pytest. The tests evaluate actual editor and discovery functions with a minimal DOM stub, including search accumulation, marker selection, polygon submissions and batch imports; they do not replace browser integration or visual testing.

## Native Uvicorn web asset integration

After installing Python dependencies and with Node.js 22/npm installed:

```sh
npm run provision-assets
python tests/native_web_assets_probe.py
```

The probe starts a real Uvicorn process without the Docker vendor-directory
override, uses an isolated temporary application database/configuration,
requests the planner, destinations, Swagger UI and ReDoc pages, and verifies
that every referenced vendor asset is served locally (including Leaflet
integrity hashes and image files). No OSRM extract or running providers are
needed. Asset provisioning requires npm package access; the probe itself
uses only localhost. CI runs both this native probe and the Docker
infrastructure probe.

## Infrastructure integration

The infrastructure-smoke job runs the startup helper with a small real OSM extract, an existing seeded SQLite database and local configuration. It verifies the application, map assets and tiles, local geocoding, routing, Overpass and discovery search/import, then recreates the containers on an internal network and tests changed-extract rejection. The job requires Docker and external access during initial provisioning. It is destructive only in its disposable CI checkout; do not run the smoke script against your own application data. See [local-first deployment](docs/LOCAL_FIRST.md).
