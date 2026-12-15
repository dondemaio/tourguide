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
node --check src/web/app.js
node --test tests/route-editor.test.cjs
```

CI runs these checks alongside pytest. The tests evaluate actual editor functions with a minimal DOM stub; they do not replace browser integration or visual testing.

## Infrastructure integration

The infrastructure-smoke job runs the startup helper with a small real OSM extract, an existing seeded SQLite database and local configuration. It verifies the application, map assets and tiles, local geocoding, routing and Overpass, then recreates the containers on an internal network and tests changed-extract rejection. The job requires Docker and external access during initial provisioning. It is destructive only in its disposable CI checkout; do not run the smoke script against your own application data. See [local-first deployment](docs/LOCAL_FIRST.md).
