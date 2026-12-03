# Persistence

The authoritative catalog is data/tourguide.db (override TOURGUIDE_DATABASE).
The existing provider cache remains independent at cache/providers.sqlite3 by default.
Docker already bind mounts ../data to /app/data and a separate cache directory.
Keep the database and its journal files on a local writable filesystem.

## Architecture

Use standard-library sqlite3 consistently with the existing cache. The catalog has explicit
transactions, foreign keys, a unique normalized name key, and ordered opening-hours child
records. Flexible rule and metadata payloads use JSON; normalize further when query or
referential-integrity requirements justify it. Saved plans reference destination IDs
with foreign keys. Updates preserve destination identity.

Schema upgrades are centralized in src/catalog_migrations.py and tracked with PRAGMA user_version.
Each upgrade runs in a write transaction. Future upgrades must preserve existing records and
increment the version only after success. Unknown versions are rejected.

## Migration

On first startup only, the catalog imports data/destinations.yaml (TOURGUIDE_DESTINATIONS).
The source remains unchanged. Duplicate IDs or names abort the transaction; correct the source
and retry. Subsequent starts never reimport the source. Schema version 2 imports the existing waypoints.yaml once as Imported route.
Subsequent starts read saved plans from SQLite. Missing destination references abort migration.
TOURGUIDE_PLAN selects the legacy migration source only.
Route definitions are JSON with relational destination references; deletion of referenced destinations is blocked. YAML and CSV exchange remain supported.

## Backup and recovery

Stop the application before copying or replacing the database. Alternatively use
SQLite's online backup API for a consistent live snapshot. Store backups outside the data
directory and protect them as private data. To restore, stop all writers, retain the current
database and journal files separately, then restore a consistent backup and restart.
Do not delete the catalog to clear provider caches.

## Manual verification

Back up existing data, start the container, check the imported catalog, edit a draft, restart
the container and verify the edit persists. Check that saved plans and destination edits survive restart.
The application remains intended for trusted local use; database transactions do not provide
authentication or optimistic concurrency control.

## Container file ownership

The compose-up-build.sh launcher exports the invoking user's numeric UID and GID.
The TourGuide service runs with those IDs; OSRM is unchanged. Direct Compose invocations
can set TOURGUIDE_UID and TOURGUIDE_GID explicitly (defaults are 1000:1000).
Existing root-owned database and cache files are not automatically changed. Stop the
application and correct ownership of the affected files and directories before restarting.

## Schema version 3

Existing route definitions are converted transactionally to a shared date, fixed departure_time and latest_arrival_time. The earliest old start and latest old end are converted to the plan timezone and truncated to minute precision; the other bounds are discarded. IDs, names, visits and references remain unchanged. Back up before upgrading. Invalid or ambiguous migrated definitions abort the upgrade rather than silently changing dates.
