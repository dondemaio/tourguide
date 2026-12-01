# Destination storage and exchange

The SQLite catalog is the authoritative destination store. Records retain stable IDs and names, and visits reference destination_id. Regular destinations require location and at least one opening interval; drafts are excluded from planning.

The CLI and API share the same database. See PERSISTENCE.md for configuration, migration and backups.

YAML exchange accepts structured lists with stable IDs and preserves nested fields. CSV is a human-readable candidate collection format, not a lossless exchange format. Supported headers (case-insensitive) are Name, Address, Website, Opening hours and Notes; any subset is allowed, but each row needs at least a name, address or website. Comma and semicolon delimiters and UTF-8 BOM are supported. IDs are generated internally. If name is absent, address or website is used as a provisional display name. Raw submitted fields are retained in provenance.candidate; free-text hours are not interpreted as verified opening_hours. CSV exports readable hours and notes, omit internal IDs and nested metadata, and prefix formula-like cells with an apostrophe for spreadsheet safety.

Review returns per-record statuses. Commit adds selected new records only and rechecks against current storage. Existing IDs, potential duplicates and conflicting records are not overwritten. Field-level merge and explicit duplicate resolution are deferred to the import review UI. YAML requires IDs; CSV generates them. A persistent candidate inbox, direct XLSX imports, contribution forms and shared links are deferred (see ROADMAP.md). Import size is limited to 2 MB; malformed documents can fail as a whole.

Docker mounts the entire data directory for persistent SQLite storage.

The repository is intended for trusted local use. Do not expose import or concurrent writes to untrusted users until API-level resource limits, schema validation and transactional safeguards are implemented.
