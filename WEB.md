# Web UI

Start using docker/compose-up-build.sh and open http://localhost:8000/.
Saved plans are loaded from SQLite. Create, edit, duplicate, save or delete plans in the route editor. Click Calculate route to calculate the current definition, including unsaved changes, inspect the itinerary, totals, omitted visits and map. Click a visit name to focus its marker.

The API retains the configured rendering output. For OSRM cost calculations it additionally supplies GeoJSON road geometry (reusing the configured rendering if already GeoJSON). Other cost providers currently show markers only when coordinates are available. Geometry failures are reported without discarding the itinerary when the configured renderer succeeds. No straight lines are presented as road geometry.

Leaflet 1.9.4 and its assets are packaged in the application image (or provisioned for native development as described below) and served with integrity checks. By default the browser requests same-origin tiles from the application proxy, which uses the local tile service. Local operation does not require browser internet access after provisioning. Alternative tile endpoints are explicit configuration choices. The itinerary works without Leaflet. See [local-first deployment](docs/LOCAL_FIRST.md).

Destination management is available on the Destinations page. The route editor supports a shared date, timezone, linked endpoint locations, visit durations, optional priorities and date-specific opening-hour overrides. Preliminary checks run without routing providers; warnings do not block optional visits. The shared navigation header remains sticky on both pages; Save and Calculate remain visible in a second sticky toolbar on the planner, and the catalog search, status filter, Refresh and New destination controls remain sticky on the Destinations page (except on very short screens). API documentation remains available at /docs. This is a trusted local application, not a public deployment.

The editable visit table lists destinations in input order. Identical coordinates share a marker; Leaflet.markercluster 1.5.3 (also packaged locally) groups nearby markers and spiderfies at maximum zoom. Visible labels are filtered for collisions, prioritizing the selected marker. If the cluster plugin fails to load, individual markers and collision filtering remain available.

Google Maps directions queries include destination names and addresses for named intermediate visits. Endpoint labels remain address-only to avoid ambiguous private labels. Google Place IDs use `provider_ids.google`; intermediate IDs are sent only when every intermediate visit has one, as required by Google Maps URLs. Google controls the final displayed name and location resolution. The embedded map remains authoritative for the calculated itinerary.

## Native development (without the application container)

The recommended full local stack is Docker Compose. To start just the Python
application directly, use Python 3.11 and Node.js 22/npm. From the repository
root, with the Python virtual environment active:

```sh
python -m pip install -r requirements.txt
npm run provision-assets
TOURGUIDE_CONFIG=data/config.yaml python -m uvicorn api:app --app-dir src
```

The provisioning command downloads the same pinned Leaflet, MarkerCluster,
Swagger UI and ReDoc distributions as the Docker build into
`src/web/vendor/` (generated and Git-ignored). Repeat it after changes to
the asset versions. Once provisioned, Uvicorn serves them locally without
Node.js or internet access at runtime. Docker Compose executes the same
provisioning script during the application image build; no separate npm
command is needed there.

Native startup does not launch the routing, tile, geocoding or Overpass
services. Configure provider URLs reachable from the host; Compose service
names such as `http://tiles:80` are normally only resolvable inside the
Compose network. Use Compose for the automatically initialized full stack.
See [local-first deployment](docs/LOCAL_FIRST.md).

## Planning map

Saved regular destinations with valid persisted coordinates appear before route calculation, independently of the calculated route layer. Drafts are excluded and unresolved destinations are counted; opening the map does not geocode. Click a marker to inspect its name, address, date-specific hours and default visit duration, then Select or Deselect to manage pending candidates, or Add to route or Remove from route for immediate editing. These actions immediately update the working visit list. Destinations with multiple planned visits must be removed individually in the route editor. Gold markers are selected, teal markers are already in the working plan, and gray markers are available. Manual selection and the lasso workflow share the same candidate set. Pending candidate controls remain disabled when no candidates exist. Add selected appends new visits without duplicates or changing existing visit settings. Clear selection discards pending candidates; saving the current plan preserves selection; switching, creating or duplicating plans clears selection. Fit destinations restores the filtered catalog extent and Show saved destinations toggles the catalog layer without clearing selection. Existing manual visit entry remains unchanged. Geographic buffers are deferred.

Catalog markers and their clusters sit above calculated route markers so planning remains accessible after calculation. Hide the catalog or use the itinerary to inspect underlying route markers. Cluster rings show the proportions of available, selected and planned destinations; their center shows the total. Individual markers also distinguish selected destinations by shape and planned destinations by a check mark. The status counts unique planned destinations, including those without mapped coordinates. Editing visits does not refit the map; explicit fit and route calculation retain their existing behavior.

### Freehand selection
Choose Draw selection, then press and drag on the map and release. The outline closes automatically; invalid, tiny or self-crossing outlines leave the selection unchanged. Escape or Cancel drawing restores normal navigation. Drawing adds eligible destinations inside or on the boundary to the existing pending selection, using their persisted positions rather than cluster centers. The outline is temporary. Changing the map view, date, filters or plan cancels drawing. The selection panel lists only selected destinations, with tags, date-specific hours, default duration and individual Add and Deselect actions. Map filters cover name/address, tag, opening on the planning date and planned membership. Lasso respects map filters; hidden selections remain pending and Add selected transfers all pending candidates. Clicking a selected name reveals its map marker, clearing map filters if necessary and displaying a notification. Geographic buffers are optional future work.


## Discover destinations

Enter a search term (for example, bakery, Hofladen, or a shop name) in **Search
OpenStreetMap** and click **Search area**. The search uses the visible map area,
including country-wide views. A search returning more than 500 provider matches
shows a partial result with a persistent warning. Use a more specific term or
search smaller areas to find additional places; a timed-out search may also need
a narrower query. To search a custom area, click **Draw search area**, draw a non-crossing closed outline as for catalog
selection, then click Search area. The purple outline remains until Clear area
is clicked; it is independent of catalog selection.

Successful searches with the same normalized term accumulate unique OSM objects,
including across overlapping areas. A successful search with a different term
replaces the previous results and selection. Failed searches preserve them.
Clear results resets the discoveries and their selection without changing the
search area or saved destinations. Purple discovery markers are new, gold
markers are selected for import, and gray markers cannot be imported. Click a
marker or result name to inspect a place; select or deselect it using the popup
or the result checkbox below the map.

The result list shows addresses or coordinates, available opening hours,
website and duplicate status. The search covers named OSM objects with usable
positions in the local extract. User testing found that a substantial number of
previously visited shops were missing and some shop details were years out of date,
even though address and street lookup was satisfactory. OSM discovery is therefore
an optional source of leads, not a comprehensive or authoritative business
directory. An updated extract can improve recency but cannot fill unmapped shops.
Use external discovery tools for better coverage as needed, verify the current
business information, and add destinations manually or through the existing YAML
import workflow. Way and relation locations are their reported centers, not
necessarily entrances.

Select new results and click **Import selected discoveries**. The catalog uses
the shared duplicate review and rechecks current data on import; no existing
record is overwritten. Discoveries are drafts by default. After reviewing the
available schedules, you may explicitly check **I reviewed the OSM opening
hours; use supported schedules for planning** to import selected records with
supported hours as regular destinations. The conversion supports basic weekly
schedules, split and overnight intervals, closed days and 24/7; holidays,
seasonal schedules, solar times, overriding rules and other unsupported syntax
are kept as raw metadata, not guessed. Records without supported hours remain
drafts. Review and complete drafts on the Destinations page before using them
for planning.


## Website enrichment (initial increment)

Open or create a destination, enter its name and public HTTP(S) website URL,
then click **Retrieve information** under Website information. This explicitly
contacts the entered website (and safely checked redirects and robots.txt);
nothing is fetched when opening a destination or starting the application.

The initial implementation looks for named Schema.org business entities in
JSON-LD on the entered page. Supply the exact shop or branch page rather than
a chain homepage when possible. It proposes a complete street/locality address
and individual weekly opening-hour changes where supported. It does not replace
the destination name, website, tags, draft status or date/recurring exceptions.
Unsupported, conflicting or missing hours do not imply that the shop is closed.
An unavailable website never confirms business closure.

Review the source URL, retrieved business name, timestamp, warnings, and source
metadata. Select only the changes you trust, then choose **Apply selected to
editor**. Suggestions start unchecked. Applying updates the unsaved editor;
normal Save, duplicate checks, opening-hours validation and coordinate
invalidation still apply. Cancel discards the changes. If you change the
destination name, website, address or weekly schedule before applying, repeat
the review. Accepted source evidence and the accepted value are stored under
`provenance.website_enrichment` on save, even if the user later edits that value.

This first increment deliberately does not crawl linked pages, execute website
JavaScript, parse arbitrary prose/PDFs, automatically update the catalog, or
use a hosted AI service. Some sites provide no usable JSON-LD, require cookies
or JavaScript, deny automated retrieval, or publish obsolete information.
Only supported weekly schedules are proposed; seasonal, holiday and ambiguous
rules require manual review. A recent retrieval timestamp is not proof that
the website's own information is current.
