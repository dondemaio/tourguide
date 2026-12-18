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
| POST | /api/destinations/preview-enrichment | Read-only website address and weekday proposals |
| PUT | /api/destinations/{key} | Replace destination (ID unchanged) |
| DELETE | /api/destinations/{key} | Delete destination |
| POST | /api/discovery/search | Search OSM within a viewport or polygon and review candidates |
| POST | /api/discovery/import | Import selected signed discovery candidates |
| POST | /api/import/review | Review YAML content |
| POST | /api/import/commit | Commit selected reviewed candidates |
| POST | /api/export | Export YAML, optionally selected IDs |

Route responses contain route and rendering; rendering is provider-specific. The saved-plan schema is used. Destination IDs must match [A-Za-z0-9_-][A-Za-z0-9_.-]*; this applies equally to API writes and imports. Import review accepts content and format; commit accepts candidates and selected_indices. Commit revalidates against current repository contents. Candidate payloads are not authorization tokens.

## Deployment limitations

Trusted local single-user use only. No authentication, authorization, request quotas or optimistic concurrency control. Run one server worker; writes through one application instance are serialized, but external file edits and separate CLI writers are not coordinated. Deleting referenced destinations is blocked. Do not expose this API publicly. The development host API port listens on all interfaces; restrict access to trusted networks. Provider configuration and credentials are not exposed by an endpoint. Configuration is loaded at startup; restart after changing it. Provider failures are returned without raw upstream exception details.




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


## Destination discovery

`POST /api/discovery/search` accepts `{"query":"bakery","bounds":[47.4,8.6,47.5,8.7],"polygon":null}`.
Bounds are south, west, north, east; optional polygon vertices are [latitude, longitude].
Searches use literal names, brands, operators, supported OSM category aliases and exact
category values. The default provider is the Compose-local Overpass endpoint
(`http://overpass/api/interpreter`); override it explicitly using `discovery.endpoint`
in the configuration. There is no automatic public fallback.

Country-wide and other large non-wrapped areas are supported without a fixed
geographic span limit. Invalid polygons and incomplete provider responses are
rejected. Each query has a 60-second Overpass execution budget and returns up to
500 provider objects for review. The response body remains a candidate array with
OSM provider identity and metadata. The `X-Tourguide-Discovery-Truncated` response
header is `true` if more provider objects matched than the limit, otherwise `false`.
Invalid or out-of-area objects are filtered, so the array can contain fewer than
500 candidates even when truncated. Searching smaller areas or more specific terms
can reveal additional matches. A non-truncated result is not a guarantee of
complete or current business coverage in the imported OSM extract.

`POST /api/discovery/import` accepts `{"candidates":[...],"use_opening_hours":false}`.
Send originally signed selected candidates from one or more searches (indices may
repeat across searches). The server verifies signatures, assigns new batch indices
and rechecks duplicates before writing. Discovery and file-review signatures are
not interchangeable. Results have `added` or `rejected` status with a message on
rejection; match results to the original candidates by `record.provider_ids.osm`.
Duplicates are never overwritten. By default, discoveries are drafts, even when
OSM hours can be converted; explicitly setting `use_opening_hours` to true accepts
supported schedules for planning while leaving missing or unsupported schedules
as drafts. The original hours and tags remain recorded.


## Website enrichment preview

`POST /api/destinations/preview-enrichment` accepts the unsaved editor values:

```json
{
  "name": "Example Bakery",
  "website": "https://example.org/shop",
  "location": "Old address",
  "opening_hours": [{"days":["Mon"],"times":["09:00-18:00"]}]
}
```

Only ordinary weekly rules are accepted in this request; date and week-of-month
exceptions remain in the editor and are not modified. The response contains
`source_url` (final validated page URL), `retrieved_at` (UTC timestamp),
`entity_name`, `warnings` and `proposals`. Each proposal contains `field`
(`location` or `opening_hours`), `current`, `proposed` and bounded
`evidence` text. Hours proposals additionally contain a weekday code (`mon`
through `sun`); their current/proposed values are arrays of intervals.

The preview operates without catalog access or writes. The browser applies only
explicitly selected proposals to its unsaved editor and persists using the
existing validated destination CRUD endpoints. Invalid request data or forbidden
network targets return 422; unavailable websites or policy/download failures
return 502. Neither error implies closure. A successful empty proposal list
does not imply that current catalog values have been verified.

The server allows HTTP(S) on standard ports only, with no URL credentials,
private/non-public destinations, proxy use, cookies or JavaScript. DNS results
are checked and connections pinned to public IPs, with TLS hostname verification
and redirects rechecked. A basic robots.txt policy check is performed for each
page origin, and denied/unavailable policy stops retrieval (404/410 means no
robots policy). Retrieval is bounded by timeouts, a 2 MiB HTML cap, a 64 KiB
robots.txt cap, and at most three redirects per document. The configured local
routing, geocoding, tile and discovery providers are not used for this operation.
An explicit website preview requires outbound internet availability.
