from destinations import validate_destination


def migrate(db, version, legacy_repository, insert):
    """Run ordered schema upgrades inside the caller's write transaction."""
    if version > 1 or version < 0:
        raise RuntimeError(f"Unsupported catalog schema version: {version}")
    if version == 0:
        db.execute("""CREATE TABLE destinations (
            id TEXT PRIMARY KEY, name TEXT NOT NULL,
            name_key TEXT NOT NULL UNIQUE, location TEXT,
            website TEXT, notes TEXT, draft INTEGER,
            metadata TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE opening_hours (
            destination_id TEXT NOT NULL REFERENCES destinations(id) ON DELETE CASCADE,
            position INTEGER NOT NULL, rule TEXT NOT NULL,
            PRIMARY KEY(destination_id, position)
        )""")
        if legacy_repository is not None:
            for record in legacy_repository.list():
                insert(db, validate_destination(record))
        db.execute("PRAGMA user_version = 1")
