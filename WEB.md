# Web UI

Start using docker/compose-up-build.sh and open http://localhost:8000/.
Saved plans are loaded from SQLite. Create, edit, duplicate, save or delete plans in the route editor. Click Calculate route to calculate the current definition, including unsaved changes, inspect the itinerary, totals, omitted visits and map. Click a visit name to focus its marker.

The API retains the configured rendering output. For OSRM cost calculations it additionally supplies GeoJSON road geometry (reusing the configured rendering if already GeoJSON). Other cost providers currently show markers only when coordinates are available. Geometry failures are reported without discarding the itinerary when the configured renderer succeeds. No straight lines are presented as road geometry.

Leaflet 1.9.4 is loaded from unpkg with integrity checks; OpenStreetMap tiles are requested from the browser. Internet access is required for the map library and basemap, and tile requests disclose the viewed map area to the tile service. The itinerary works without Leaflet. No separate frontend build or container is required.

Destination management is available on the Destinations page. The route editor supports a shared date, timezone, linked endpoint locations, visit durations, optional priorities and date-specific opening-hour overrides. Preliminary checks run without routing providers; warnings do not block optional visits. Save and Calculate remain visible in a sticky toolbar. This is a trusted local application, not a public deployment.

The editable visit table lists destinations in input order. Identical coordinates share a marker; Leaflet.markercluster 1.5.3 (also loaded from unpkg) groups nearby markers and spiderfies at maximum zoom. Visible labels are filtered for collisions, prioritizing the selected marker. If the cluster plugin fails to load, individual markers and collision filtering remain available.

Google Maps directions queries include destination names and addresses for named intermediate visits. Endpoint labels remain address-only to avoid ambiguous private labels. Google Place IDs use `provider_ids.google`; intermediate IDs are sent only when every intermediate visit has one, as required by Google Maps URLs. Google controls the final displayed name and location resolution. The embedded map remains authoritative for the calculated itinerary.

## Planning map

Saved regular destinations with valid persisted coordinates appear before route calculation, independently of the calculated route layer. Drafts are excluded and unresolved destinations are counted; opening the map does not geocode. Click a marker to inspect its name, address, date-specific hours and default visit duration, then Add to route or Remove from route. These actions immediately update the working visit list. Destinations with multiple planned visits must be removed individually in the route editor. Gold markers are selected, teal markers are already in the working plan, and gray markers are available. The pending candidate controls are reserved for the upcoming lasso workflow and remain disabled when no candidates exist. Add selected appends new visits without duplicates or changing existing visit settings. Clear selection discards pending candidates; switching plans clears selection. Fit destinations restores the catalog extent and Show saved destinations toggles the catalog layer without clearing selection. Existing manual visit entry remains unchanged. Lasso selection and geographic buffers are deferred to subsequent increments.
