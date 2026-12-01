import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from destinations import validate_destination, validate_completeness, destination_name_key


class SqliteDestinationRepository:
    """Persistent catalog, independent of the disposable provider cache."""

    def __init__(self, path, legacy_repository=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._transaction(write=True) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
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
                        self._insert(db, validate_destination(record))
                db.execute("PRAGMA user_version = 1")
            elif version != 1:
                raise RuntimeError(f"Unsupported catalog schema version: {version}")

    @contextmanager
    def _transaction(self, write=False):
        db = sqlite3.connect(self.path, timeout=30)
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

    def _insert(self, db, record):
        fields = ("location", "website", "notes", "draft")
        metadata = {k: v for k, v in record.items()
                    if k not in ("id", "name", *fields, "opening_hours")}
        metadata["_has_hours"] = "opening_hours" in record
        try:
            db.execute("INSERT INTO destinations VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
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
        record = validate_destination(record)
        validate_completeness(record)
        if record["id"] != destination_id:
            raise ValueError("Destination ID cannot change")
        with self._transaction(write=True) as db:
            row = db.execute("SELECT rowid FROM destinations WHERE id=?", (destination_id,)).fetchone()
            if row is None:
                raise ValueError(f"Unknown destination: {destination_id}")
            db.execute("DELETE FROM destinations WHERE id=?", (destination_id,))
            self._insert(db, record)
            db.execute("UPDATE destinations SET rowid=? WHERE id=?", (row[0], destination_id))

    def delete(self, destination_id):
        with self._transaction(write=True) as db:
            if not db.execute("DELETE FROM destinations WHERE id=?", (destination_id,)).rowcount:
                raise ValueError(f"Unknown destination: {destination_id}")
