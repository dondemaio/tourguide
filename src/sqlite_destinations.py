import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from catalog_migrations import migrate
from destinations import validate_destination, validate_completeness, destination_name_key, replacement_record, validate_coordinates


class SqliteDestinationRepository:
    """Persistent catalog, independent of the disposable provider cache."""

    def __init__(self, path, legacy_repository=None, legacy_plan=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction(write=True, initialize=True) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            migrate(db, version, legacy_repository, self._insert, legacy_plan)

    @contextmanager
    def _transaction(self, write=False, initialize=False):
        uri = self.path.resolve().as_uri() + ('?mode=rwc' if initialize else '?mode=rw')
        db = sqlite3.connect(uri, uri=True, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _insert(self, db, record, replace=False):
        fields = ("location", "website", "notes", "draft")
        metadata = {k: v for k, v in record.items()
                    if k not in ("id", "name", *fields, "opening_hours")}
        metadata["_has_hours"] = "opening_hours" in record
        try:
            db.execute("INSERT INTO destinations VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                       + (" ON CONFLICT(id) DO UPDATE SET name=excluded.name, name_key=excluded.name_key,"
                          " location=excluded.location, website=excluded.website, notes=excluded.notes,"
                          " draft=excluded.draft, metadata=excluded.metadata" if replace else ""),
                       (record["id"], record["name"], destination_name_key(record["name"]),
                        *(record.get(k) for k in fields), json.dumps(metadata, allow_nan=False)))
            db.executemany("INSERT INTO opening_hours VALUES (?, ?, ?)",
                           [(record["id"], i, json.dumps(rule, allow_nan=False))
                            for i, rule in enumerate(record.get("opening_hours", []))])
        except sqlite3.IntegrityError as exc:
            raise ValueError("Destination ID or name already exists") from exc

    def _decode(self, db, row):
        record = json.loads(row["metadata"])
        has_hours = record.pop("_has_hours")
        record.update(id=row["id"], name=row["name"])
        for key in ("location", "website", "notes", "draft"):
            if row[key] is not None:
                record[key] = bool(row[key]) if key == "draft" else row[key]
        if has_hours:
            record["opening_hours"] = [json.loads(r[0]) for r in db.execute(
                "SELECT rule FROM opening_hours WHERE destination_id=? ORDER BY position", (row["id"],))]
        return record

    def list(self):
        with self._transaction() as db:
            return [self._decode(db, row) for row in db.execute("SELECT * FROM destinations ORDER BY rowid")]

    def get(self, destination_id):
        with self._transaction() as db:
            row = db.execute("SELECT * FROM destinations WHERE id=?", (destination_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown destination: {destination_id}")
            return self._decode(db, row)

    def add(self, record):
        record = validate_destination(record)
        validate_completeness(record)
        with self._transaction(write=True) as db:
            self._insert(db, record)

    def replace(self, destination_id, record):
        if not isinstance(record, dict) or record.get("id") != destination_id:
            raise ValueError("Destination ID cannot change")
        with self._transaction(write=True) as db:
            row = db.execute("SELECT * FROM destinations WHERE id=?", (destination_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown destination: {destination_id}")
            record = replacement_record(self._decode(db, row), record)
            validate_completeness(record)
            db.execute("DELETE FROM opening_hours WHERE destination_id=?", (destination_id,))
            self._insert(db, record, replace=True)

    def store_coordinates(self, destination_id, coordinates, expected=None):
        with self._transaction(write=True) as db:
            row = db.execute("SELECT * FROM destinations WHERE id=?", (destination_id,)).fetchone()
            if row is None or row["location"] != coordinates["location"]:
                return False
            metadata = json.loads(row["metadata"])
            if metadata.get("coordinates") != expected:
                return False
            validate_coordinates(coordinates, row["location"])
            metadata["coordinates"] = coordinates
            db.execute("UPDATE destinations SET metadata=? WHERE id=?",
                       (json.dumps(metadata, allow_nan=False), destination_id))
            return True

    def delete(self, destination_id):
        with self._transaction(write=True) as db:
            if db.execute("SELECT 1 FROM route_visits WHERE destination_id=?", (destination_id,)).fetchone():
                raise ValueError("Destination is referenced by a saved route plan")
            if not db.execute("DELETE FROM destinations WHERE id=?", (destination_id,)).rowcount:
                raise ValueError(f"Unknown destination: {destination_id}")
