# Destination catalog

Open /destinations from the navigation bar. The full-width catalog loads existing records immediately and supports search by name, address, ID and tags. Refresh retries loading. New destination and pencil icons open the same dedicated editor view; trash icons delete after confirmation. Search remains intact when returning to the catalog. Escape, Back to catalog and Cancel confirm discarding unsaved edits. Opening hours support weekdays, week of month and specific dates. Advanced metadata uses JSON objects. IDs are immutable after creation.

Import/export UI is postponed; existing REST endpoints remain available. No new dependencies. The app remains local and single-user. Deletion can invalidate plans and warns accordingly.

QA: verify initial catalog loading, including HTTP access from another device; search, create/edit/delete a disposable record, verify metadata and opening hours persist, check Escape/Cancel and reload persistence. Verify error reporting and Refresh after a failed list request.

The editor replaces the catalog in the same page, retains navigation, and uses responsive columns and a sticky save/error footer. Verify search and scroll restoration on return.

Specific date exceptions accept an optional inclusive end date (`end_date`). Empty intervals close the entire period; nonempty intervals replace regular and recurring hours on every covered date. Overlapping specific exceptions are rejected, including single dates inside ranges. Existing single-date exceptions remain valid.

Date inputs display dd/mm/yyyy and support native calendar selection or manual shortcuts: DDMMYY, DDMMYYYY, or day/month/year separated by slashes, spaces, dots or hyphens. Separated day/month may be single digits; two-digit years map to 2000–2099. Normalize on blur or Enter.

## Coordinate verification

The editor displays copyable read-only latitude and longitude, source, optional matched address and a Leaflet map. Resolve checks the current unsaved address; saving a successful preview reuses it. Changing the address clears the preview. Cancel discards it. New and changed addresses are resolved on save; failure leaves the record saved and unresolved with a catalog notice. A matched address is not proof of correctness. Existing coordinates without a matched address can be checked using Resolve. Manual marker movement is deferred. Map tiles are external; coordinate editing remains usable without Leaflet.

## Import and export

Open Import / export from the catalog toolbar. Choose YAML or CSV and a file, review candidate statuses and record details, select new records and commit. Existing IDs, conflicts, possible duplicates and invalid records are not imported. Commit rechecks the current catalog; no existing records are overwritten. CSV imports are drafts and preserve raw hours; YAML is the lossless exchange format. Export the entire catalog or the current search/status filter. Review state is temporary, not a persistent inbox. Manual save checks normalized name, location and provider IDs against the current catalog and asks for confirmation for possible duplicates; existing unique-name constraints remain in force. Distinct destinations sharing an address can be saved manually after confirmation.

Import commits authenticate reviewed candidates using a process-local signature; restarting the server requires a fresh review. Selected records are committed individually, so successful records remain saved if later records are rejected. Manual duplicate confirmation is advisory and not atomic with saving. CSV is a summary, not a lossless backup.
