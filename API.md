# REST API

Run from the repository root:

```sh
docker compose -f docker/tourguide.yml up --build --wait
```

Open http://localhost:8000/docs for interactive OpenAPI documentation or /redoc for the alternative view. Both use locally packaged assets.

For development, prefer docker/compose-up-build.sh, which also validates the inputs and prevents concurrent startup. Its underlying Compose command is:

```sh
docker compose -f docker/tourguide.yml -f docker/tourguide-dev.yml up --build --wait
```

The default image contains its source. The development override mounts src and enables reload. Data, configuration and cache remain mounted. The calculation CLI is retired.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | /api/health | Process health |
| GET | /api/map-config | Browser tile endpoint and maximum zoom |
| GET | /tiles/{z}/{x}/{y}.png | Local tile proxy |
| GET | /api/plans/default | First saved plan |
| POST | /api/routes | Calculate and render submitted plan |
| GET | /api/destinations | List destinations |
| GET | /api/destinations/{key} | Retrieve destination |
| POST | /api/destinations | Create destination |
| PUT | /api/destinations/{key} | Replace destination (ID unchanged) |
| DELETE | /api/destinations/{key} | Delete destination |
| POST | /api/import/review | Review YAML or CSV content |
| POST | /api/import/commit | Commit selected reviewed candidates |
| POST | /api/export | Export YAML or CSV, optionally selected IDs |

Route responses contain route and rendering; rendering is provider-specific. The saved-plan schema is used. Destination IDs must match [A-Za-z0-9_-][A-Za-z0-9_.-]*; this applies equally to API writes and imports. Import review accepts content and format; commit accepts candidates and selected_indices. Commit revalidates against current repository contents. Candidate payloads are not authorization tokens.

## Deployment limitations

Trusted local single-user use only. No authentication, authorization, request quotas or optimistic concurrency control. Run one server worker; writes through one application instance are serialized, but external file edits and separate CLI writers are not coordinated. Deleting referenced destinations is blocked. Do not expose this API publicly. The host API port is bound to loopback. Provider configuration and credentials are not exposed by an endpoint. Configuration is loaded at startup; restart after changing it. Provider failures are returned without raw upstream exception details.




## Saved plans and preliminary validation

GET /api/plans lists saved definitions with id, name and plan.
POST /api/plans creates a definition from {name, plan}; PUT /api/plans/{id}
replaces it; DELETE /api/plans/{id} removes it. GET /api/timezones lists
server-supported IANA timezone identifiers.

POST /api/plans/validate accepts the same definition as POST /api/routes.
It checks individual visit opening windows without contacting travel providers
or invoking the solver. The response contains feasible and issues. Each issue
has code, field (for example stops.0), message and severity. Optional visits
produce warnings; required visits produce errors. Feasible here means only
that the preliminary checks passed, not that a complete route exists.
Structurally valid but infeasible definitions can still be saved.
The same_start_location flag resolves the effective end location from start
without overwriting the independently stored end location.

## Single-day plan definition

```yaml
date: "2026-12-03"
timezone: Europe/Zurich
start: {location: Example, departure_time: "10:00"}
end: {location: Example, latest_arrival_time: "18:00"}
stops: []
```

Times are local HH:mm, with fixed departure and a hard arrival deadline. Earlier completion is allowed. Ambiguous or nonexistent local times are rejected. Legacy time_window fields are migration inputs only, not accepted by the public API.


## Coordinate maintenance

POST /api/destinations/resolve-coordinates accepts an optional JSON body with mode: missing (default), refresh (including missing, preserving manual coordinates), or all (including manual coordinates). Drafts with locations are included. The synchronous response contains mode, total, resolved, skipped, failed and failures (destination_id, name, location and sanitized reason). Each success is committed independently; failed refreshes preserve old coordinates. Concurrent changes are skipped rather than overwritten. A second concurrent maintenance request returns HTTP 409 within the single application process. Explicit refresh bypasses cached results for existing coordinates. The request can take minutes; a disconnected client does not guarantee cancellation. Respect provider bulk usage limits; use a suitable local geocoder for large catalogs.

```bash
curl --fail-with-body -sS -X POST 'http://localhost:8000/api/destinations/resolve-coordinates' \
  -H 'Content-Type: application/json' -d '{"mode":"missing"}' | jq .
```

## Address verification

POST /api/destinations/preview-coordinates with {"location":"address"} returns address-bound coordinates and optional matched_address without writing the catalog. No match returns 422 with a sanitized message. POST/PUT destination returns the actual stored record; new or changed locations are resolved automatically when no valid coordinates are supplied. Provider failure does not undo the save. A successful preview may be supplied as coordinates to avoid another lookup. Existing records without matched_address remain valid.
