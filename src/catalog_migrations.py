from saved_plans import migrate_legacy_plan
import json


def migrate(db, version, legacy_repository, insert, legacy_plan=None):
    """Run ordered schema upgrades inside the caller's write transaction."""
    if version > 3 or version < 0:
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
        db.execute("PRAGMA user_version = 1")

    if version < 2:
        db.execute("""CREATE TABLE route_plans (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
            definition TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE route_visits (
            plan_id TEXT NOT NULL REFERENCES route_plans(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            destination_id TEXT NOT NULL REFERENCES destinations(id) ON DELETE RESTRICT,
            PRIMARY KEY(plan_id, position)
        )""")
        db.execute("PRAGMA user_version = 2")

    if version < 3:
        for row in db.execute("SELECT id, definition FROM route_plans").fetchall():
            plan = json.loads(row[1])
            if "date" not in plan:
                plan = migrate_legacy_plan(plan)
                db.execute("UPDATE route_plans SET definition=? WHERE id=?", (json.dumps(plan), row[0]))
        db.execute("PRAGMA user_version = 3")
