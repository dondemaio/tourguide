import pytest

from destinations import YamlDestinationRepository
from sqlite_destinations import SqliteDestinationRepository


def test_round_trip(tmp_path):
    path = tmp_path / "catalog.db"
    repo = SqliteDestinationRepository(path)
    record = {"id": "a", "name": "Museum", "draft": True, "notes": "",
              "opening_hours": [], "tags": [], "provenance": {"candidate": {"notes": "old"}}}
    repo.add(record)
    assert SqliteDestinationRepository(path).list() == [record]
    repo.add({"id": "b", "name": "Other", "draft": True})
    with pytest.raises(ValueError):
        repo.replace("a", {**record, "name": " OTHER "})
    assert repo.get("a") == record
    repo.replace("a", {**record, "name": "Updated"})
    assert repo.list()[0]["name"] == "Updated"
    repo.delete("a")
    assert len(repo.list()) == 1


def test_migration_once(tmp_path):
    legacy = YamlDestinationRepository(tmp_path / "destinations.yaml")
    record = {"id": "a", "name": "Museum", "draft": True}
    legacy.add(record)
    path = tmp_path / "catalog.db"
    repo = SqliteDestinationRepository(path, legacy)
    assert repo.list() == [record]
    repo.delete("a")
    assert SqliteDestinationRepository(path, legacy).list() == []


def test_failed_migration_rolls_back(tmp_path):
    legacy = YamlDestinationRepository(tmp_path / "destinations.yaml")
    legacy.path.write_text("- {id: a, name: Museum}\n- {id: b, name: museum}\n")
    path = tmp_path / "catalog.db"
    with pytest.raises(ValueError):
        SqliteDestinationRepository(path, legacy)
    legacy.path.write_text("- {id: a, name: Museum}\n")
    assert SqliteDestinationRepository(path, legacy).list() == [{"id": "a", "name": "Museum"}]
